"""First-party, privacy-friendly visit tracking.

- No third party, no fingerprinting, no IP stored: device and browser are coarse categories
  derived from the User-Agent, country only from a trusted proxy header (e.g. Cloudflare).
- Two first-party cookies with random values: a visitor id (6 months) and a session id
  (30 minutes, renewed while browsing) that also remembers where the visit came from.
- Browsers sending Global Privacy Control or Do Not Track get no cookies and no ids; their
  page views are still counted anonymously.
- Managers browsing the shop are not counted.
"""

import re
import secrets
from urllib.parse import urlsplit

from django.conf import settings

from .models import AnalyticsEvent

VISITOR_COOKIE = "_v"
SESSION_COOKIE = "_s"
VISITOR_MAX_AGE = 180 * 24 * 3600
SESSION_MAX_AGE = 30 * 60

BOT_RE = re.compile(
    r"bot|crawl|spider|slurp|preview|scan|monitor|curl|wget|python|httpx|java/|go-http|"
    r"headless|lighthouse|facebookexternalhit|whatsapp|telegram",
    re.I,
)

# Order matters: in-app browsers and Edge/Samsung announce Chrome/Safari too.
BROWSERS = [
    ("Facebook", r"FBAN|FBAV|FB_IAB"),
    ("Instagram", r"Instagram"),
    ("TikTok", r"musical_ly|TikTok|BytedanceWebview"),
    ("Edge", r"Edg/|EdgA/|EdgiOS"),
    ("Samsung", r"SamsungBrowser"),
    ("Opera", r"OPR/|Opera"),
    ("Firefox", r"Firefox/|FxiOS"),
    ("Chrome", r"Chrome/|CriOS"),
    ("Safari", r"Safari/"),
]
OSES = [
    ("Android", r"Android"),
    ("iOS", r"iPhone|iPad|iPod"),
    ("Windows", r"Windows"),
    ("macOS", r"Macintosh|Mac OS X"),
    ("Linux", r"Linux"),
]
SOURCES = [
    ("Facebook", ("facebook.com", "fb.com", "fb.me", "messenger.com")),
    ("Instagram", ("instagram.com",)),
    ("TikTok", ("tiktok.com",)),
    ("Google", ("google.",)),
    ("YouTube", ("youtube.com", "youtu.be")),
    ("WhatsApp", ("whatsapp.com", "wa.me")),
    ("Bing", ("bing.com",)),
]


def classify_user_agent(ua: str):
    """(device, browser, os) as coarse categories."""
    browser = next((name for name, pat in BROWSERS if re.search(pat, ua)), "Autre")
    os_name = next((name for name, pat in OSES if re.search(pat, ua)), "Autre")
    if re.search(r"iPad|Tablet", ua) or ("Android" in ua and "Mobile" not in ua):
        device = "tablette"
    elif re.search(r"Mobi|iPhone|Android", ua):
        device = "mobile"
    else:
        device = "ordinateur"
    return device, browser, os_name


def is_bot(ua: str) -> bool:
    return not ua or bool(BOT_RE.search(ua))


def classify_source(referrer: str, own_host: str, utm_source: str = "") -> str:
    """Where a visit comes from: the UTM source if tagged, else the referrer's site, else direct."""
    if utm_source:
        return utm_source.strip().lower()[:60]
    host = (urlsplit(referrer).hostname or "").lower()
    if not host:
        return "direct"
    if host == own_host or host.endswith("." + own_host):
        return ""  # internal navigation: keep the session's source
    for name, domains in SOURCES:
        if any(d in host for d in domains):
            return name.lower()
    return host.removeprefix("www.")[:60]


def opted_out(request) -> bool:
    return request.headers.get("Sec-GPC") == "1" or request.headers.get("DNT") == "1"


def should_ignore(request) -> bool:
    user = getattr(request, "user", None)
    return (
        is_bot(request.headers.get("User-Agent", ""))
        or bool(user and user.is_staff)
        or bool(user and user.is_authenticated and user.has_perm("accounts.access_dashboard"))
    )


def read_session(request):
    """(visitor_id, session_id, source) from the cookies; empty strings when absent."""
    visitor = request.COOKIES.get(VISITOR_COOKIE, "")
    session, _, source = request.COOKIES.get(SESSION_COOKIE, "").partition(":")
    valid = re.compile(r"^[0-9a-f]{32}$")
    return (
        visitor if valid.match(visitor) else "",
        session if valid.match(session) else "",
        source[:60] if valid.match(session) else "",
    )


def device_fields(request):
    device, browser, os_name = classify_user_agent(request.headers.get("User-Agent", ""))
    country = ""
    if header := getattr(settings, "ANALYTICS_COUNTRY_HEADER", ""):
        value = request.META.get(header, "")
        country = value.upper() if re.fullmatch(r"[A-Za-z]{2}", value) else ""
    return {"device": device, "browser": browser, "os": os_name, "country": country}


def record(request, event_type, **fields):
    """Server-side event (search, cart, checkout, order) for the current visit."""
    if should_ignore(request):
        return None
    visitor, session, source = ("", "", "") if opted_out(request) else read_session(request)
    return AnalyticsEvent.objects.create(
        event_type=event_type,
        visitor_id=visitor,
        session_id=session,
        source=source,
        path=request.path[:200],
        **device_fields(request),
        **fields,
    )


def new_id() -> str:
    return secrets.token_hex(16)

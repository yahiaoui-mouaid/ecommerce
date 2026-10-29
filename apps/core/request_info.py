import hashlib
import hmac
from urllib.parse import urlsplit

from django.conf import settings

SESSION_ATTRIBUTION = "attribution"
UTM_KEYS = ("utm_source", "utm_medium", "utm_campaign")


def client_ip(request) -> str:
    """The visitor's IP: behind N trusted proxies, the Nth X-Forwarded-For entry from the right."""
    count = settings.TRUSTED_PROXY_COUNT
    if count:
        forwarded = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")]
        forwarded = [p for p in forwarded if p]
        if len(forwarded) >= count:
            return forwarded[-count]
    return request.META.get("REMOTE_ADDR", "")


def ip_hash(request) -> str:
    """Keyed hash of the IP: enough to count orders per connection, useless without the key."""
    ip = client_ip(request)
    if not ip:
        return ""
    return hmac.new(settings.SECRET_KEY.encode(), ip.encode(), hashlib.sha256).hexdigest()


class AttributionMiddleware:
    """Remember where a visitor first came from (UTM tags or an external referrer).

    Stored in the session only when there is something to store, so plain visits create no
    session. Only campaign names and a domain are kept, never full URLs.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == "GET" and SESSION_ATTRIBUTION not in request.session:
            data = {k: request.GET[k][:100] for k in UTM_KEYS if request.GET.get(k)}
            referrer = urlsplit(request.META.get("HTTP_REFERER", "")).hostname or ""
            if referrer and referrer != request.get_host().split(":")[0]:
                data["referrer_domain"] = referrer[:200]
            if data:
                request.session[SESSION_ATTRIBUTION] = data
        return self.get_response(request)

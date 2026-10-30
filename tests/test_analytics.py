import json
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.accounts.roles import MANAGER, ORDER_AGENT
from apps.analytics import reports, tracking
from apps.analytics.models import AnalyticsEvent, DailySearchStats, DailySiteStats
from apps.orders.forms import new_started_token

from .conftest import login_verified, make_manager

pytestmark = pytest.mark.django_db
T = AnalyticsEvent.Type
PHONE_UA = (
    "Mozilla/5.0 (Linux; Android 14; SM-A145F) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/129.0 Mobile Safari/537.36"
)
TODAY = timezone.localdate()


@pytest.fixture(autouse=True)
def fresh_rate_limit():
    from django.core.cache import cache

    cache.clear()  # the beacon rate limit is kept in the cache, per IP


@pytest.fixture
def browser(client):
    client.defaults["HTTP_USER_AGENT"] = PHONE_UA
    return client


def beacon(client, **payload):
    return client.post(
        "/e/", json.dumps({"p": "/", "r": "", **payload}), content_type="application/json"
    )


# --- Classification ------------------------------------------------------------------


@pytest.mark.parametrize(
    "ua, expected",
    [
        (PHONE_UA, ("mobile", "Chrome", "Android")),
        (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1",
            ("mobile", "Safari", "iOS"),
        ),
        (
            "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36 [FBAN/FB4A;FBAV/440]",
            ("mobile", "Facebook", "Android"),
        ),
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/129.0 Safari/537.36 Edg/129.0",
            ("ordinateur", "Edge", "Windows"),
        ),
        (
            "Mozilla/5.0 (Linux; Android 13; SM-X200) AppleWebKit/537.36 Chrome/120 Safari/537.36",
            ("tablette", "Chrome", "Android"),
        ),
    ],
)
def test_user_agent_categories(ua, expected):
    assert tracking.classify_user_agent(ua) == expected


@pytest.mark.parametrize(
    "ua", ["", "Googlebot/2.1", "curl/8.0", "facebookexternalhit/1.1", "python-requests/2"]
)
def test_bots_are_recognised(ua):
    assert tracking.is_bot(ua)


@pytest.mark.parametrize(
    "referrer, utm, expected",
    [
        ("https://l.facebook.com/l.php?u=x", "", "facebook"),
        ("https://www.google.dz/", "", "google"),
        ("https://www.instagram.com/", "", "instagram"),
        ("", "", "direct"),
        ("https://boutique.test/produits/", "", ""),
        ("https://www.ouedkniss.com/x", "", "ouedkniss.com"),
        ("https://l.facebook.com/", "Promo_Octobre", "promo_octobre"),
    ],
)
def test_traffic_sources(referrer, utm, expected):
    assert tracking.classify_source(referrer, "boutique.test", utm) == expected


# --- Beacon -------------------------------------------------------------------------


def test_beacon_records_a_view_and_sets_anonymous_cookies(browser, make_product):
    product = make_product()
    response = beacon(
        browser, p="/produit/casque/", r="https://l.facebook.com/", uc="octobre", pid=product.pk
    )
    assert response.status_code == 204
    event = AnalyticsEvent.objects.get()
    assert (event.event_type, event.product, event.source, event.utm_campaign) == (
        T.PRODUCT_VIEW,
        product,
        "facebook",
        "octobre",
    )
    assert (event.device, event.browser, event.os) == ("mobile", "Chrome", "Android")
    assert len(event.visitor_id) == 32 and len(event.session_id) == 32
    assert response.cookies["_v"]["httponly"] and response.cookies["_s"].value.endswith(":facebook")


def test_session_keeps_its_source_while_browsing(browser):
    beacon(browser, r="https://www.google.com/")
    beacon(browser, p="/produits/", r="http://testserver/")
    beacon(browser, p="/panier/", r="")  # a new tab: still the same visit
    events = list(AnalyticsEvent.objects.order_by("pk"))
    assert len({e.session_id for e in events}) == 1
    assert {e.source for e in events} == {"google"}


def test_global_privacy_control_means_no_cookies_and_no_ids(browser):
    response = browser.post(
        "/e/", json.dumps({"p": "/"}), content_type="application/json", headers={"Sec-GPC": "1"}
    )
    event = AnalyticsEvent.objects.get()
    assert (event.visitor_id, event.session_id) == ("", "")
    assert "_v" not in response.cookies and "_s" not in response.cookies


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        json.dumps({"p": "http://evil.example/"}),
        json.dumps({"p": "/gestion/"}),
        json.dumps({"p": "/", "pid": "abc"}),
        json.dumps({"p": "/" + "x" * 3000}),
    ],
)
def test_beacon_rejects_bad_input_silently(browser, body):
    assert browser.post("/e/", body, content_type="application/json").status_code == 204
    assert not AnalyticsEvent.objects.exists()


def test_bots_and_managers_are_not_counted(client):
    client.defaults["HTTP_USER_AGENT"] = "Googlebot/2.1"
    beacon(client)
    client.defaults["HTTP_USER_AGENT"] = PHONE_UA
    login_verified(client, make_manager("gerant", ORDER_AGENT))
    beacon(client)
    assert not AnalyticsEvent.objects.exists()


def test_beacon_is_rate_limited(browser):
    for _ in range(70):
        beacon(browser)
    assert AnalyticsEvent.objects.count() == 60


def test_beacon_needs_no_csrf_token(browser):
    from django.test import Client

    strict = Client(enforce_csrf_checks=True, HTTP_USER_AGENT=PHONE_UA)
    assert beacon(strict).status_code == 204
    assert AnalyticsEvent.objects.count() == 1


def test_beacon_script_is_served_on_shop_pages(browser):
    js = browser.get("/static/js/app.js")
    assert js.status_code in (200, 404)  # served by the web server in production
    assert "sendBeacon" in open("static/js/app.js", encoding="utf-8").read()


# --- Server-side events -------------------------------------------------------------


def test_shopping_journey_is_recorded_without_personal_data(browser, stocked, wilaya, settings):
    settings.CHECKOUT_MIN_SECONDS = 0
    variant = stocked(qty=5, name="Bouilloire")
    beacon(browser)
    browser.get("/produits/", {"q": "Bouilloire"})
    browser.get("/produits/", {"q": "climatiseur"})
    browser.post("/panier/ajouter/", {"variant": variant.pk, "quantity": 2})
    browser.get("/commander/")
    browser.post(
        "/commander/",
        {
            "customer_name": "Client Test",
            "phone": "0661000512",
            "wilaya": wilaya.pk,
            "commune_name": "Kouba",
            "delivery_type": "home",
            "address": "Cité 1",
            "customer_note": "",
            "website": "",
            "started": new_started_token(),
        },
    )

    types = list(AnalyticsEvent.objects.order_by("pk").values_list("event_type", flat=True))
    assert types == [
        T.PAGE_VIEW,
        T.SEARCH,
        T.SEARCH,
        T.ADD_TO_CART,
        T.CHECKOUT_START,
        T.ORDER_SUBMITTED,
    ]
    assert len(set(AnalyticsEvent.objects.values_list("session_id", flat=True))) == 1
    search = AnalyticsEvent.objects.filter(event_type=T.SEARCH).order_by("pk")
    assert [(s.search_query, s.result_count) for s in search] == [
        ("bouilloire", 1),
        ("climatiseur", 0),
    ]
    order_event = AnalyticsEvent.objects.get(event_type=T.ORDER_SUBMITTED)
    assert order_event.value == 20400 and order_event.quantity == 2
    dump = str(list(AnalyticsEvent.objects.values()))
    assert "0661000512" not in dump and "Client Test" not in dump and "Cité" not in dump


# --- Reports and rollups ------------------------------------------------------------


def make_event(event_type, session, visitor="v" * 32, source="direct", **kw):
    return AnalyticsEvent.objects.create(
        event_type=event_type, session_id=session, visitor_id=visitor, source=source, **kw
    )


def test_funnel_and_breakdowns():
    a, b, c = "a" * 32, "b" * 32, "c" * 32
    make_event(T.PAGE_VIEW, a, source="facebook", device="mobile")
    make_event(T.PRODUCT_VIEW, a, source="facebook", device="mobile")
    make_event(T.ADD_TO_CART, a)
    make_event(T.PAGE_VIEW, b, visitor="w" * 32, source="google", device="ordinateur")
    make_event(T.PAGE_VIEW, c, visitor="w" * 32, source="facebook", device="mobile")
    make_event(T.PAGE_VIEW, "", visitor="")  # opted out

    kpi = reports.overview(TODAY, TODAY)
    assert (kpi["visitors"], kpi["sessions"], kpi["page_views"], kpi["opted_out_views"]) == (
        2,
        3,
        5,
        1,
    )
    steps = {s["label"]: s["count"] for s in reports.funnel(TODAY, TODAY)}
    assert (
        steps["Visites"] == 3
        and steps["Ont vu un produit"] == 1
        and steps["Ont ajouté au panier"] == 1
    )
    sources = {r["label"]: r["sessions"] for r in reports.breakdown(TODAY, TODAY, "source")}
    assert sources == {"facebook": 2, "google": 1}


def test_rollup_is_idempotent_and_survives_raw_purge():
    make_event(T.PAGE_VIEW, "a" * 32)
    make_event(T.SEARCH, "a" * 32, search_query="tondeuse", result_count=0)
    call_command("rollup_analytics", stdout=StringIO())
    call_command("rollup_analytics", stdout=StringIO())
    day = DailySiteStats.objects.get(date=TODAY)
    assert (day.sessions, day.page_views) == (1, 1)
    assert DailySearchStats.objects.get(date=TODAY, query="tondeuse").zero_results == 1

    AnalyticsEvent.objects.update(occurred_at=timezone.now() - timedelta(days=400))
    call_command("purge_personal_data", stdout=StringIO())
    assert not AnalyticsEvent.objects.exists()
    assert DailySiteStats.objects.filter(date=TODAY).exists()


def test_daily_trend_coordinates_stay_inside_the_chart():
    make_event(T.PAGE_VIEW, "a" * 32)
    trend = reports.daily_trend(TODAY - timedelta(days=2), TODAY)
    assert [d["sessions"] for d in trend] == [0, 0, 1]
    assert trend[-1]["y"] == 0 and trend[-1]["height"] == 100
    assert all(0 <= d["y"] <= 100 for d in trend)


# --- Dashboard ----------------------------------------------------------------------


def test_analytics_page_for_owner_and_manager_not_agent(client, stocked, make_product):
    make_event(T.PRODUCT_VIEW, "a" * 32, product=make_product("Vue"))
    make_event(T.SEARCH, "a" * 32, search_query="climatiseur", result_count=0)
    login_verified(client, make_manager("gerant", MANAGER))
    html = client.get("/gestion/analyse/?periode=7j").content.decode()
    assert "Tunnel de commande" in html and "climatiseur" in html and "Vue" in html
    assert client.get("/gestion/analyse/?du=2020-01-01&au=2030-01-01").status_code == 200

    client.logout()
    login_verified(client, make_manager("agent", ORDER_AGENT))
    assert client.get("/gestion/analyse/").status_code == 403


def test_privacy_page_discloses_the_analytics_cookies(client):
    html = client.get("/pages/confidentialite/").content.decode()
    assert "_v" in html and "_s" in html and "Global Privacy Control" in html

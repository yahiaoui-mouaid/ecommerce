from datetime import timedelta
from io import StringIO

import pytest
from django.core.checks import run_checks
from django.core.management import call_command
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.core.sentry import before_send
from apps.orders import privacy
from apps.orders import services as orders
from apps.orders.models import Order

pytestmark = pytest.mark.django_db
Status = Order.Status


# --- Legal pages and identity -----------------------------------------------------


@pytest.mark.parametrize(
    "slug", ["confidentialite", "conditions-de-vente", "livraison-et-retours", "mentions-legales"]
)
@pytest.mark.parametrize("prefix", ["", "/ar"])
def test_legal_pages_exist_in_both_languages(client, settings, slug, prefix):
    settings.SHOP = {**settings.SHOP, "legal_name": "Ma Boutique SARL", "phone": "0555123456"}
    response = client.get(f"{prefix}/pages/{slug}/")
    html = response.content.decode()
    assert response.status_code == 200
    assert ('dir="rtl"' in html) == (prefix == "/ar")
    if slug != "livraison-et-retours":
        assert "Ma Boutique SARL" in html or "0555123456" in html


def test_privacy_page_states_the_configured_retention(client, settings):
    settings.RETENTION_CANCELLED_ORDER_DAYS = 45
    assert "45 jours" in client.get("/pages/confidentialite/").content.decode()


def test_delivery_page_lists_only_open_wilayas(client, wilaya):
    html = client.get("/pages/livraison-et-retours/").content.decode()
    assert "Alger" in html and "Oran" not in html


def test_unknown_page_is_404(client):
    assert client.get("/pages/nimporte-quoi/").status_code == 404


def test_footer_links_the_legal_pages(client):
    html = client.get("/").content.decode()
    for slug in ("confidentialite", "conditions-de-vente", "mentions-legales"):
        assert f"/pages/{slug}/" in html


def test_deploy_check_refuses_placeholder_shop_details(settings):
    ids = {m.id for m in run_checks(include_deployment_checks=True)}
    assert "core.W001" in ids
    settings.SHOP = {k: "rempli" for k in settings.SHOP}
    ids = {m.id for m in run_checks(include_deployment_checks=True)}
    assert "core.W001" not in ids


def test_security_headers(client):
    response = client.get("/")
    assert "camera=()" in response["Permissions-Policy"]
    assert response["Cross-Origin-Resource-Policy"] == "same-origin"
    assert response["Cross-Origin-Opener-Policy"] == "same-origin"


# --- Retention ---------------------------------------------------------------------


@pytest.fixture
def old_orders(stocked, customer):
    variant = stocked(qty=10)
    made = {}
    for key, path in {
        "cancelled": [Status.CANCELLED],
        "delivered": [Status.CONFIRMED, Status.SHIPPED, Status.DELIVERED],
        "open": [],
    }.items():
        order, _ = orders.place_order(
            lines=[(variant.pk, 1)],
            customer={**customer, "phone": f"077000000{len(made)}"},
            ip_hash="h",
        )
        for step in path:
            order = orders.change_status(order, step, note="Client Karim au 0661234567")
        made[key] = order
    long_ago = timezone.now() - timedelta(days=800)
    Order.objects.update(created_at=long_ago, cancelled_at=long_ago, delivered_at=long_ago)
    return made


def test_purge_anonymizes_old_closed_orders_only(old_orders):
    out = StringIO()
    call_command("purge_personal_data", stdout=out)

    for key in ("cancelled", "delivered"):
        order = Order.objects.get(pk=old_orders[key].pk)
        assert order.customer_name == privacy.ANONYMOUS
        assert (order.phone, order.address, order.ip_hash, order.cancel_reason) == ("", "", "", "")
        assert order.anonymized_at is not None
        assert order.total > 0 and order.items.exists()  # accounting data kept
        assert not order.history.exclude(note="").exists()

    open_order = Order.objects.get(pk=old_orders["open"].pk)
    assert open_order.phone and open_order.customer_name != privacy.ANONYMOUS
    assert open_order.ip_hash == ""  # IP hashes go after 30 days whatever the status
    assert AuditLog.objects.filter(action="purge des données").exists()


def test_purge_dry_run_changes_nothing(old_orders):
    out = StringIO()
    call_command("purge_personal_data", "--dry-run", stdout=out)
    assert "[simulation] commandes cancelled : 1" in out.getvalue()
    assert not Order.objects.filter(anonymized_at__isnull=False).exists()


def test_recent_orders_are_kept(stocked, customer):
    order, _ = orders.place_order(lines=[(stocked().pk, 1)], customer=customer)
    orders.change_status(order, Status.CANCELLED, note="test")
    call_command("purge_personal_data", stdout=StringIO())
    assert Order.objects.get(pk=order.pk).anonymized_at is None


def test_customer_request_lists_then_erases(old_orders):
    phone = old_orders["delivered"].phone
    out = StringIO()
    call_command("anonymize_customer", phone, stdout=out)
    assert old_orders["delivered"].public_ref in out.getvalue()
    assert Order.objects.get(pk=old_orders["delivered"].pk).anonymized_at is None

    call_command("anonymize_customer", phone, "--erase", stdout=StringIO())
    assert Order.objects.get(pk=old_orders["delivered"].pk).phone == ""


def test_open_orders_survive_an_erasure_request(old_orders):
    phone = old_orders["open"].phone
    out = StringIO()
    call_command("anonymize_customer", phone, "--erase", stdout=out)
    assert old_orders["open"].public_ref in out.getvalue()
    assert Order.objects.get(pk=old_orders["open"].pk).phone == phone


def test_anonymized_order_still_displays_in_the_dashboard(client, owner, old_orders):
    call_command("purge_personal_data", stdout=StringIO())
    ref = old_orders["delivered"].public_ref
    html = client.get(f"/gestion/commandes/{ref}/").content.decode()
    assert "Coordonnées effacées" in html


# --- Error tracking ------------------------------------------------------------------


def test_sentry_events_carry_no_personal_data():
    event = {
        "request": {
            "url": "https://x.dz/commander/",
            "data": {"phone": "0661234567", "address": "Cité 5"},
            "cookies": {"sessionid": "abc"},
            "query_string": "q=0661234567",
            "headers": {
                "User-Agent": "Mozilla",
                "Cookie": "sessionid=abc",
                "X-Forwarded-For": "1.2.3.4",
            },
        },
        "user": {"ip_address": "1.2.3.4"},
        "exception": {
            "values": [
                {
                    "value": "Client 0661234567 introuvable",
                    "stacktrace": {"frames": [{"vars": {"phone": "0661234567"}}]},
                }
            ]
        },
        "breadcrumbs": {"values": [{"message": "appel 06 61 23 45 67", "data": {"x": 1}}]},
    }
    cleaned = before_send(event, {})
    text = str(cleaned)
    assert "0661234567" not in text and "06 61 23 45 67" not in text
    assert "1.2.3.4" not in text and "sessionid" not in text and "Cité 5" not in text
    assert cleaned["request"]["headers"] == {"User-Agent": "Mozilla"}

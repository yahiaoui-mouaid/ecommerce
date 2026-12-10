from datetime import timedelta

import pytest
from django.utils import timezone

from apps.locations.models import Commune
from apps.orders.forms import new_started_token
from apps.orders.models import Order

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def no_min_delay(settings):
    settings.CHECKOUT_MIN_SECONDS = 0


def add(client, variant, qty=1, **headers):
    return client.post(
        "/panier/ajouter/", {"variant": variant.pk, "quantity": qty}, headers=headers
    )


def checkout_data(w, **overrides):
    data = {
        "customer_name": "Client Test",
        "phone": "06 61 00 05 12",
        "wilaya": w.pk,
        "commune": Commune.objects.get(wilaya=w, name_fr="Kouba").pk,
        "delivery_type": "home",
        "payment_method": "cod",
        "address": "Cité test, bâtiment 1",
        "customer_note": "",
        "website": "",
        "started": new_started_token(),
    }
    data.update(overrides)
    return data


# --- Cart -------------------------------------------------------------------


def test_add_update_and_remove_cart_lines(client, stocked):
    variant = stocked(qty=5)
    assert add(client, variant, 2).url == "/panier/"
    assert client.session["cart"] == {str(variant.pk): 2}

    client.post("/panier/modifier/", {"variant": variant.pk, "quantity": 3})
    assert client.session["cart"] == {str(variant.pk): 3}

    client.post("/panier/modifier/", {"variant": variant.pk, "quantity": 0})
    assert client.session["cart"] == {}


def test_cannot_add_more_than_stock_or_unpublished_products(client, stocked):
    variant = stocked(qty=2)
    add(client, variant, 3)
    assert "cart" not in client.session or client.session["cart"] == {}

    variant.product.status = "draft"
    variant.product.save()
    add(client, variant, 1)
    assert client.session.get("cart", {}) == {}


def test_quantity_is_capped(client, stocked, settings):
    variant = stocked(qty=50)
    response = client.post("/panier/ajouter/", {"variant": variant.pk, "quantity": 99})
    assert response.status_code == 302
    assert client.session.get("cart", {}) == {}  # 99 fails validation outright


def test_htmx_add_updates_the_header_count(client, stocked):
    html = add(client, stocked(qty=5), 2, **{"HX-Request": "true"}).content.decode()
    assert 'id="cart-count" hx-swap-oob="true"' in html
    assert ">2</span>" in html


def test_cart_page_shows_live_prices(client, stocked):
    variant = stocked(qty=5, price=10000)
    add(client, variant)
    variant.price = 9000
    variant.save()
    assert "9 000 DA" in client.get("/panier/").content.decode()


# --- Checkout ---------------------------------------------------------------


def test_checkout_with_empty_cart_goes_back_to_cart(client):
    assert client.get("/commander/").url == "/panier/"


def test_successful_checkout(client, stocked, wilaya):
    variant = stocked(qty=5, price=10000)
    add(client, variant, 2)

    response = client.post("/commander/", checkout_data(wilaya))

    order = Order.objects.get()
    assert response.status_code == 302
    assert response.url.startswith("/commande/")
    assert (order.phone, order.total, order.commune_name) == ("0661000512", 20400, "Kouba")
    assert client.session["cart"] == {}
    variant.refresh_from_db()
    assert variant.qty_reserved == 2

    html = client.get(response.url).content.decode()
    assert order.public_ref in html
    assert "06 •• •• •5 12" in html
    assert "0661000512" not in html and "Cité test" not in html


def test_resubmitting_after_success_shows_the_same_order(client, stocked, wilaya):
    add(client, stocked(qty=5))
    first = client.post("/commander/", checkout_data(wilaya))
    second = client.post("/commander/", checkout_data(wilaya))
    assert second.url == first.url
    assert Order.objects.count() == 1


def test_price_is_taken_at_checkout_time_not_when_added(client, stocked, wilaya):
    variant = stocked(qty=5, price=10000)
    add(client, variant)
    variant.price = 12000
    variant.save()
    client.post("/commander/", {**checkout_data(wilaya), "total": "1", "price": "1"})
    assert Order.objects.get().subtotal == 12000


@pytest.mark.parametrize(
    "overrides, field",
    [
        ({"phone": "12345"}, "phone"),
        ({"address": ""}, "address"),
        ({"commune": ""}, "commune"),
        ({"wilaya": "999"}, "wilaya"),
    ],
)
def test_invalid_checkout_shows_errors_and_creates_nothing(
    client, stocked, wilaya, overrides, field
):
    add(client, stocked(qty=5))
    response = client.post("/commander/", checkout_data(wilaya, **overrides))
    assert response.status_code == 200
    assert field in response.context["form"].errors
    assert not Order.objects.exists()


@pytest.mark.parametrize("overrides", [{"website": "http://spam"}, {"started": "forged"}])
def test_bots_are_refused(client, stocked, wilaya, overrides):
    add(client, stocked(qty=5))
    response = client.post("/commander/", checkout_data(wilaya, **overrides))
    assert response.status_code == 200
    assert response.context["form"].non_field_errors()
    assert not Order.objects.exists()


def test_too_fast_submission_is_refused(client, stocked, wilaya, settings):
    settings.CHECKOUT_MIN_SECONDS = 60
    add(client, stocked(qty=5))
    client.post("/commander/", checkout_data(wilaya))
    assert not Order.objects.exists()


def test_commune_must_come_from_the_list_when_the_wilaya_has_communes(client, stocked, wilaya):
    kouba = Commune.objects.get(wilaya=wilaya, name_fr="Kouba")
    add(client, stocked(qty=5))
    response = client.post("/commander/", checkout_data(wilaya, commune="", commune_name="X"))
    assert "commune" in response.context["form"].errors

    other_wilaya = Commune.objects.exclude(wilaya=wilaya).first()
    response = client.post("/commander/", checkout_data(wilaya, commune=other_wilaya.pk))
    assert "commune" in response.context["form"].errors

    client.post("/commander/", checkout_data(wilaya, commune=kouba.pk))
    order = Order.objects.get()
    assert (order.commune, order.commune_name) == (kouba, "Kouba")


def test_free_text_commune_when_the_wilaya_has_none(client, stocked, wilaya):
    Commune.objects.filter(wilaya=wilaya).update(is_active=False)
    add(client, stocked(qty=5))
    response = client.post("/commander/", checkout_data(wilaya, commune="", commune_name=""))
    assert "commune_name" in response.context["form"].errors

    client.post("/commander/", checkout_data(wilaya, commune="", commune_name="Kouba"))
    assert Order.objects.get().commune_name == "Kouba"


def test_commune_list_follows_the_wilaya_and_the_language(client, stocked, wilaya):
    add(client, stocked(qty=5))
    html = client.get("/commander/livraison/", {"wilaya": wilaya.pk}).content.decode()
    assert html.count("<option") == 1 + Commune.objects.filter(wilaya=wilaya).count()
    assert "Kouba" in html and "Bab El Oued" in html and "Oran" not in html
    html = client.get("/ar/commander/livraison/", {"wilaya": wilaya.pk}).content.decode()
    assert "القبة" in html


def test_sold_out_at_checkout_sends_customer_back_to_cart(client, stocked, wilaya):
    variant = stocked(qty=1)
    add(client, variant)
    from apps.inventory.services import adjust

    adjust(variant.pk, -1, "loss", user=None, note="casse")
    response = client.post("/commander/", checkout_data(wilaya))
    assert response.url == "/panier/"
    assert not Order.objects.exists()


def test_delivery_fragment_lists_available_modes_without_errors(client, stocked, wilaya):
    wilaya.stopdesk_fee = None
    wilaya.save()
    add(client, stocked(qty=5, price=1000))
    html = client.get("/commander/livraison/", {"wilaya": wilaya.pk}).content.decode()
    assert "À domicile" in html and "Point relais" not in html
    assert "1 400 DA" in html
    assert "text-sale" not in html


# --- Confirmation link --------------------------------------------------------


def test_confirmation_needs_the_right_token_and_expires(client, stocked, wilaya, settings):
    add(client, stocked(qty=5))
    url = client.post("/commander/", checkout_data(wilaya)).url
    assert client.get("/commande/wrong-token/").status_code == 404

    Order.objects.update(
        created_at=timezone.now() - timedelta(days=settings.ORDER_CONFIRMATION_LINK_DAYS + 1)
    )
    assert client.get(url).status_code == 404


# --- Attribution and IP ---------------------------------------------------------


def test_utm_and_referrer_are_attached_to_the_order(client, stocked, wilaya):
    client.get(
        "/?utm_source=facebook&utm_campaign=octobre",
        headers={"Referer": "https://m.facebook.com/some/path?x=1"},
    )
    add(client, stocked(qty=5))
    client.post("/commander/", checkout_data(wilaya))
    order = Order.objects.get()
    assert (order.utm_source, order.utm_campaign) == ("facebook", "octobre")
    assert order.referrer_domain == "m.facebook.com"


def test_client_ip_trusts_only_the_configured_proxy(rf, settings):
    from apps.core.request_info import client_ip

    request = rf.get("/", HTTP_X_FORWARDED_FOR="6.6.6.6, 1.2.3.4", REMOTE_ADDR="10.0.0.2")
    assert client_ip(request) == "10.0.0.2"
    settings.TRUSTED_PROXY_COUNT = 1
    assert client_ip(request) == "1.2.3.4"


# --- Admin ----------------------------------------------------------------------


def test_admin_stock_adjustment_goes_through_the_ledger(client, stocked, settings, superadmin):
    admin = superadmin
    variant = stocked(qty=0)
    url = f"/{settings.ADMIN_URL}inventory/stockmovement/add/"
    response = client.post(
        url, {"variant": variant.pk, "reason": "receipt", "quantity": 7, "note": "Fournisseur"}
    )
    assert response.status_code == 302
    variant.refresh_from_db()
    assert variant.qty_on_hand == 7
    assert variant.movements.get().created_by == admin

    response = client.post(
        url, {"variant": variant.pk, "reason": "loss", "quantity": -9, "note": "casse"}
    )
    assert response.status_code == 200  # refused: would go negative
    variant.refresh_from_db()
    assert variant.qty_on_hand == 7


def test_admin_order_actions_use_the_workflow(client, stocked, wilaya, settings, superadmin):
    admin = superadmin
    add(client, stocked(qty=5))
    client.post("/commander/", checkout_data(wilaya))
    order = Order.objects.get()
    client.post(
        f"/{settings.ADMIN_URL}orders/order/",
        {"action": "confirm", "_selected_action": [order.pk]},
    )
    order.refresh_from_db()
    assert order.status == Order.Status.CONFIRMED
    assert order.history.last().changed_by == admin


def test_checkout_and_confirmation_in_arabic(client, stocked, wilaya):
    add(client, stocked(qty=5))
    assert "إتمام الطلب" in client.get("/ar/commander/").content.decode()
    url = client.post("/ar/commander/", checkout_data(wilaya)).url
    html = client.get(url, headers={"Accept-Language": "ar"}).content.decode()
    assert url.startswith("/ar/commande/")
    assert "جديدة" in html  # status label

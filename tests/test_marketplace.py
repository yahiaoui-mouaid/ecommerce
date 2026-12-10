"""Multi-owner marketplace, anonymous seller IDs, tenant isolation, ratings & leaderboard tests."""

import re
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.utils import timezone, translation
from django_otp.oath import TOTP
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.accounts.models import SELLER_CODE_ALPHABET
from apps.accounts.roles import MANAGER, ORDER_AGENT, OWNER
from apps.audit.models import AuditLog
from apps.catalog.models import Product, ProductImage
from apps.inventory import services as stock
from apps.locations.models import Commune
from apps.orders import privacy
from apps.orders import services as order_services
from apps.orders.forms import new_started_token
from apps.orders.models import Order
from apps.ratings import services as rating_services
from apps.ratings.models import SellerRating

from .conftest import image_upload, login_verified, make_manager
from .test_dashboard_workflows import product_post

pytestmark = pytest.mark.django_db
User = get_user_model()


@pytest.fixture
def owner_a(db):
    return make_manager(
        "secret_owner_alpha",
        OWNER,
        email="alpha-private@example.com",
        first_name="KarimSecretA",
        last_name="BenSecretA",
    )


@pytest.fixture
def owner_b(db):
    return make_manager(
        "secret_owner_beta",
        OWNER,
        email="beta-private@example.com",
        first_name="NadiaSecretB",
        last_name="MerSecretB",
    )


def deliver(order: Order) -> Order:
    """Transition a new order cleanly through CONFIRMED -> SHIPPED -> DELIVERED."""
    order = order_services.change_status(order, Order.Status.CONFIRMED)
    order = order_services.change_status(order, Order.Status.SHIPPED)
    return order_services.change_status(order, Order.Status.DELIVERED)


def checkout_payload(wilaya, **overrides):
    data = {
        "customer_name": "Client Marketplace",
        "phone": "06 61 00 05 12",
        "wilaya": wilaya.pk,
        "commune": Commune.objects.get(wilaya=wilaya, name_fr="Kouba").pk,
        "delivery_type": "home",
        "payment_method": "cod",
        "address": "Cité des tests, bloc 4",
        "customer_note": "",
        "website": "",
        "started": new_started_token(),
    }
    data.update(overrides)
    return data


# --- Phase 1 & 2: Seller IDs & Owner Self-Signup ---------------------------------


def test_owner_self_signup_enrolls_2fa_and_enters_dashboard(client):
    response = client.post(
        "/gestion/inscription/",
        {
            "username": "nouveau_vendeur",
            "email": "nouveau@example.com",
            "first_name": "Amine",
            "last_name": "Haddad",
            "password1": "mot-de-passe-super-solide",
            "password2": "mot-de-passe-super-solide",
            "website": "",
        },
    )
    assert response.status_code == 302
    assert response.url == "/gestion/connexion/activer-2fa/"

    user = User.objects.get(username="nouveau_vendeur")
    assert user.is_active
    assert user.role == OWNER
    assert user.parent_owner is None
    assert user.tenant_owner == user
    assert len(user.seller_code) == 5
    assert set(user.seller_code) <= set(SELLER_CODE_ALPHABET)
    assert AuditLog.objects.filter(action="inscription propriétaire", actor=user).exists()

    # Cannot enter /gestion/ before completing 2FA enrollment.
    assert client.get("/gestion/").status_code == 302

    # Complete mandatory 2FA setup.
    assert client.get("/gestion/connexion/activer-2fa/").status_code == 200
    device = TOTPDevice.objects.get(user=user, confirmed=False)
    token = TOTP(device.bin_key, device.step, device.t0, device.digits, device.drift).token()
    enrolled = client.post("/gestion/connexion/activer-2fa/", {"token": str(token).zfill(6)})
    assert enrolled.url == "/gestion/connexion/codes-de-secours/"
    assert client.get(enrolled.url).status_code == 200

    # Now inside /gestion/, owner sees their own Seller ID.
    home_html = client.get("/gestion/").content.decode()
    assert user.seller_code in home_html
    account_html = client.get("/gestion/compte/").content.decode()
    assert user.seller_code in account_html


def test_signup_honeypot_and_rate_limit(client, settings):
    settings.SIGNUP_MAX_PER_IP_PER_HOUR = 2
    base = {
        "first_name": "Test",
        "last_name": "Bot",
        "password1": "mot-de-passe-super-solide",
        "password2": "mot-de-passe-super-solide",
    }
    # Honeypot catches bots.
    bot = client.post(
        "/gestion/inscription/",
        {**base, "username": "bot1", "email": "bot1@example.com", "website": "http://spam"},
    )
    assert bot.status_code == 200
    assert not User.objects.filter(username="bot1").exists()

    # Rate limit triggers after configured threshold.
    for i in range(2):
        client.post("/gestion/deconnexion/")
        r = client.post(
            "/gestion/inscription/",
            {**base, "username": f"ok_{i}", "email": f"ok_{i}@example.com", "website": ""},
        )
        assert r.status_code == 302
    client.post("/gestion/deconnexion/")
    blocked = client.post(
        "/gestion/inscription/",
        {**base, "username": "ok_2", "email": "ok_2@example.com", "website": ""},
    )
    assert blocked.status_code == 200
    assert not User.objects.filter(username="ok_2").exists()


# --- Phase 3: Duplicate Products & Per-Owner SKU Scoping -------------------------


def test_two_owners_can_list_identical_products_and_skus(client, owner_a, owner_b, category):
    login_verified(client, owner_a)
    r1 = client.post(
        "/gestion/produits/nouveau/",
        product_post(
            category,
            name="iPhone 17 White",
            **{"variants-0-sku": "IPH17-WHT", "variants-0-price": "219000"},
        ),
    )
    assert r1.status_code == 302

    # Same owner cannot reuse their own SKU.
    dup = client.post(
        "/gestion/produits/nouveau/",
        product_post(
            category,
            name="iPhone 17 White Bis",
            **{"variants-0-sku": "IPH17-WHT", "variants-0-price": "220000"},
        ),
    )
    assert dup.status_code == 200
    assert Product.objects.filter(owner=owner_a).count() == 1

    # Owner B CAN list the exact same name AND exact same SKU!
    login_verified(client, owner_b)
    r2 = client.post(
        "/gestion/produits/nouveau/",
        product_post(
            category,
            name="iPhone 17 White",
            **{"variants-0-sku": "IPH17-WHT", "variants-0-price": "214500"},
        ),
    )
    assert r2.status_code == 302

    p_a = Product.objects.get(owner=owner_a)
    p_b = Product.objects.get(owner=owner_b)
    assert p_a.slug == "iphone-17-white"
    assert p_b.slug == "iphone-17-white-2"
    assert p_a.variants.get().sku == p_b.variants.get().sku == "IPH17-WHT"

    # Both appear on /produits/ with their respective anonymous seller IDs.
    client.post("/gestion/deconnexion/")
    html = client.get("/produits/").content.decode()
    assert f"ID: {owner_a.seller_code}" in html
    assert f"ID: {owner_b.seller_code}" in html
    assert html.count("iPhone 17 White") >= 2


# --- Phase 4: Multi-Owner Checkout Splitting -------------------------------------


def test_multi_owner_checkout_splits_orders_atomically(
    client, owner_a, owner_b, stocked, wilaya, settings, django_capture_on_commit_callbacks
):
    settings.CHECKOUT_MIN_SECONDS = 0
    v_a = stocked(qty=5, price=10000, name="Produit Alpha", slug="prod-alpha", owner=owner_a)
    v_b = stocked(qty=4, price=6000, name="Produit Beta", slug="prod-beta", owner=owner_b)

    client.post("/panier/ajouter/", {"variant": v_a.pk, "quantity": 2})
    client.post("/panier/ajouter/", {"variant": v_b.pk, "quantity": 1})

    cart_html = client.get("/panier/").content.decode()
    assert owner_a.seller_code in cart_html and owner_b.seller_code in cart_html
    assert "2 vendeurs" in cart_html

    # Delivery fragment doubles the delivery fee (2 sellers * 400 DA = 800 DA; subtotal 26000 -> total 26800).
    delivery_html = client.get("/commander/livraison/", {"wilaya": wilaya.pk}).content.decode()
    assert "26\xa0800\xa0DA" in delivery_html

    with django_capture_on_commit_callbacks(execute=True):
        response = client.post("/commander/", checkout_payload(wilaya))

    assert response.status_code == 302
    orders = list(Order.objects.order_by("pk"))
    assert len(orders) == 2
    assert {o.owner_id for o in orders} == {owner_a.pk, owner_b.pk}
    assert orders[0].checkout_group is not None
    assert orders[0].checkout_group == orders[1].checkout_group

    order_a = Order.objects.get(owner=owner_a)
    order_b = Order.objects.get(owner=owner_b)
    assert (order_a.subtotal, order_a.delivery_fee, order_a.total) == (20000, 400, 20400)
    assert (order_b.subtotal, order_b.delivery_fee, order_b.total) == (6000, 400, 6400)
    assert not order_a.is_flagged and not order_b.is_flagged

    v_a.refresh_from_db()
    v_b.refresh_from_db()
    assert v_a.qty_reserved == 2 and v_b.qty_reserved == 1

    # Each owner received their own notification email.
    assert len(mail.outbox) == 2
    recipients = {tuple(m.to) for m in mail.outbox}
    assert (owner_a.email,) in recipients and (owner_b.email,) in recipients

    # Confirmation page displays both orders, locked rating messages before delivery,
    # and unlocks rating links once delivered.
    confirm_html = client.get(response.url).content.decode()
    assert order_a.public_ref in confirm_html and order_b.public_ref in confirm_html
    assert owner_a.seller_code in confirm_html and owner_b.seller_code in confirm_html
    assert "evaluer/" not in confirm_html

    deliver(order_a)
    deliver(order_b)
    confirm_delivered = client.get(response.url).content.decode()
    assert "evaluer/" in confirm_delivered


def test_multi_owner_checkout_rolls_back_all_on_shortage(owner_a, owner_b, stocked, customer):
    v_a = stocked(qty=10, name="A", slug="roll-a", owner=owner_a)
    v_b = stocked(qty=1, name="B", slug="roll-b", owner=owner_b)
    with pytest.raises(stock.InsufficientStock):
        order_services.place_orders(lines=[(v_a.pk, 2), (v_b.pk, 2)], customer=customer)
    assert not Order.objects.exists()
    v_a.refresh_from_db()
    assert v_a.qty_reserved == 0


# --- Phase 5: Strict Tenant Isolation Across the Entire Dashboard ----------------


def test_strict_tenant_isolation_across_dashboard(
    client, owner_a, owner_b, stocked, customer, category, brand
):
    v_a = stocked(qty=5, name="Alpha Phone", slug="alpha-phone", owner=owner_a)
    v_b = stocked(qty=2, name="Beta Phone", slug="beta-phone", owner=owner_b)
    p_b = v_b.product
    order_a, _ = order_services.place_order(lines=[(v_a.pk, 1)], customer=customer)
    order_b, _ = order_services.place_order(
        lines=[(v_b.pk, 1)], customer={**customer, "phone": "0770000123"}
    )

    # Owner B uploads a photo and creates a team member.
    login_verified(client, owner_b)
    client.post(f"/gestion/produits/{p_b.pk}/photos/", {"photos": [image_upload()]})
    photo_b = ProductImage.objects.get(product=p_b)
    team_b = make_manager("team_b", ORDER_AGENT, parent_owner=owner_b)
    # Create a superuser to test Owner A cannot touch them either.
    superuser = User.objects.create_superuser("platform_root", password="x" * 20)

    # Now sign in as Owner A and probe every Owner B resource.
    login_verified(client, owner_a)

    # Products & photos
    prod_list_html = client.get("/gestion/produits/").content.decode()
    assert "Alpha Phone" in prod_list_html and "Beta Phone" not in prod_list_html
    assert client.get(f"/gestion/produits/{p_b.pk}/").status_code == 404
    assert (
        client.post(f"/gestion/produits/{p_b.pk}/photos/", {"photos": [image_upload()]}).status_code
        == 404
    )
    assert (
        client.post(
            f"/gestion/produits/{p_b.pk}/photos/{photo_b.pk}/", {"action": "delete"}
        ).status_code
        == 404
    )
    assert ProductImage.objects.filter(pk=photo_b.pk).exists()

    # Draft preview on storefront is also tenant-scoped: Owner A cannot preview Owner B's draft.
    p_b.status = Product.Status.DRAFT
    p_b.save()
    assert client.get(p_b.get_absolute_url()).status_code == 404
    p_b.status = Product.Status.PUBLISHED
    p_b.save()

    # Orders, slips, actions, CSV export
    orders_html = client.get("/gestion/commandes/").content.decode()
    assert order_a.public_ref in orders_html and order_b.public_ref not in orders_html
    assert client.get(f"/gestion/commandes/{order_b.public_ref}/").status_code == 404
    assert (
        client.post(
            f"/gestion/commandes/{order_b.public_ref}/action/", {"action": "confirm"}
        ).status_code
        == 404
    )
    assert client.get(f"/gestion/commandes/{order_b.public_ref}/bon/").status_code == 404
    csv_text = client.get("/gestion/commandes/export.csv").content.decode("utf-8-sig")
    assert order_a.public_ref in csv_text and order_b.public_ref not in csv_text

    # Stock & stock adjustment & movements
    stock_html = client.get("/gestion/stock/").content.decode()
    assert v_a.sku in stock_html and v_b.sku not in stock_html
    adj_resp = client.post(
        "/gestion/stock/ajuster/",
        {"variant": v_b.pk, "reason": "receipt", "quantity": 10, "note": "hack"},
    )
    assert adj_resp.status_code == 200
    v_b.refresh_from_db()
    assert v_b.qty_on_hand == 2  # untouched
    mov_html = client.get("/gestion/stock/mouvements/").content.decode()
    assert v_a.sku in mov_html and v_b.sku not in mov_html

    # Team & audit log
    team_html = client.get("/gestion/equipe/").content.decode()
    assert owner_a.username in team_html
    assert owner_b.username not in team_html and team_b.username not in team_html
    assert superuser.username not in team_html
    assert client.get(f"/gestion/equipe/{owner_b.pk}/").status_code == 404
    assert client.get(f"/gestion/equipe/{team_b.pk}/").status_code == 404
    assert client.get(f"/gestion/equipe/{superuser.pk}/").status_code == 404
    assert client.post(f"/gestion/equipe/{owner_b.pk}/reinitialiser-2fa/").status_code == 404

    audit_html = client.get("/gestion/journal/").content.decode()
    assert owner_b.username not in audit_html

    # Platform settings blocked for non-superuser owner
    assert client.get("/gestion/livraison/").status_code == 403
    assert client.get(f"/gestion/categories/{category.pk}/").status_code == 403
    assert client.get(f"/gestion/marques/{brand.pk}/").status_code == 403

    # Team member of Owner A is also strictly scoped to Owner A.
    mgr_a = make_manager("mgr_a", MANAGER, parent_owner=owner_a)
    login_verified(client, mgr_a)
    assert client.get(f"/gestion/commandes/{order_a.public_ref}/").status_code == 200
    assert client.get(f"/gestion/commandes/{order_b.public_ref}/").status_code == 404
    assert client.get(f"/gestion/produits/{p_b.pk}/").status_code == 404

    # Superuser retains global visibility across all tenants.
    login_verified(client, superuser)
    assert client.get(f"/gestion/produits/{p_b.pk}/").status_code == 200
    assert client.get(f"/gestion/commandes/{order_a.public_ref}/").status_code == 200
    assert client.get(f"/gestion/commandes/{order_b.public_ref}/").status_code == 200
    assert client.get("/gestion/livraison/").status_code == 200


def test_low_stock_digest_is_scoped_per_owner(owner_a, owner_b, stocked):
    v_a = stocked(qty=1, name="Alpha Low", slug="alpha-low", owner=owner_a)
    v_b = stocked(qty=1, name="Beta Low", slug="beta-low", owner=owner_b)

    call_command("send_low_stock_digest")

    assert len(mail.outbox) == 2
    by_to = {tuple(m.to): m.body for m in mail.outbox}
    assert v_a.sku in by_to[(owner_a.email,)] and v_b.sku not in by_to[(owner_a.email,)]
    assert v_b.sku in by_to[(owner_b.email,)] and v_a.sku not in by_to[(owner_b.email,)]


# --- Phase 6: Post-Purchase Ratings & Security -----------------------------------


def test_rating_flow_tamper_resistance_duplicates_and_cancelled(
    client, owner_a, owner_b, stocked, customer
):
    v_a = stocked(qty=5, name="Watch A", slug="watch-a", owner=owner_a)
    order, token = order_services.place_order(lines=[(v_a.pk, 1)], customer=customer)
    deliver(order)

    # GET rating page shows anonymous seller ID and CSP-safe Alpine star picker once delivered.
    rate_url = f"/commande/{token}/evaluer/"
    html = client.get(rate_url).content.decode()
    assert f"ID: {owner_a.seller_code}" in html
    assert 'x-data="starPicker"' in html

    # POST with forged owner/seller_code parameters: backend MUST credit order.owner (owner_a).
    post_resp = client.post(
        rate_url,
        {
            "score": "5",
            "comment": "Livraison rapide et emballage soigné.",
            "owner": str(owner_b.pk),
            "seller_code": owner_b.seller_code,
        },
    )
    assert post_resp.status_code == 302
    rating = SellerRating.objects.get(order=order)
    assert rating.owner == owner_a
    assert rating.score == 5

    owner_a.refresh_from_db()
    owner_b.refresh_from_db()
    assert (owner_a.rating_avg, owner_a.rating_count) == (Decimal("5.00"), 1)
    assert (owner_b.rating_avg, owner_b.rating_count) == (Decimal("0.00"), 0)

    # Revisiting shows thank-you / already-rated read-only view, and duplicate POST is blocked (403).
    thanks = client.get(post_resp.url).content.decode()
    assert "Merci pour votre évaluation" in thanks
    dup = client.post(rate_url, {"score": "1", "comment": "spam"})
    assert dup.status_code == 403
    assert SellerRating.objects.filter(order=order).count() == 1
    owner_a.refresh_from_db()
    assert (owner_a.rating_avg, owner_a.rating_count) == (Decimal("5.00"), 1)

    # Cancelled order cannot be rated (403).
    cancelled_order, cancelled_token = order_services.place_order(
        lines=[(v_a.pk, 1)], customer={**customer, "phone": "0770111222"}
    )
    order_services.change_status(cancelled_order, Order.Status.CANCELLED, note="Annulé")
    c_resp = client.post(f"/commande/{cancelled_token}/evaluer/", {"score": "4"})
    assert c_resp.status_code == 403
    assert not SellerRating.objects.filter(order=cancelled_order).exists()

    # Expired rating link (delivered > ORDER_RATING_WINDOW_DAYS ago) returns 404.
    Order.objects.filter(pk=order.pk).update(delivered_at=timezone.now() - timedelta(days=40))
    assert client.get(rate_url).status_code == 404


def test_rating_db_constraint_and_privacy_anonymization(owner_a, stocked, customer):
    v = stocked(qty=5, name="Item P", slug="item-p", owner=owner_a)
    order, _ = order_services.place_order(lines=[(v.pk, 1)], customer=customer)
    deliver(order)
    with pytest.raises(IntegrityError), transaction.atomic():
        SellerRating.objects.create(order=order, owner=owner_a, score=6)

    rating = rating_services.submit_rating(order=order, score=4, comment="Très bien")
    assert privacy.anonymize(Order.objects.filter(pk=order.pk)) == 1
    # SellerRating survives anonymization and contains zero buyer PII.
    rating.refresh_from_db()
    assert rating.score == 4 and customer["phone"] not in rating.comment


def test_multi_owner_confirmation_sibling_rating_links(client, owner_a, owner_b, stocked, customer):
    v_a = stocked(qty=5, name="S A", slug="s-a", owner=owner_a)
    v_b = stocked(qty=5, name="S B", slug="s-b", owner=owner_b)
    created = order_services.place_orders(lines=[(v_a.pk, 1), (v_b.pk, 1)], customer=customer)
    primary_order, primary_token = created[0]
    sibling_order, _ = created[1]
    deliver(sibling_order)

    # Rate delivered sibling using primary token + ?commande=<sibling_ref>.
    resp = client.post(
        f"/commande/{primary_token}/evaluer/?commande={sibling_order.public_ref}",
        {"score": "4", "comment": "Bon vendeur B"},
    )
    assert resp.status_code == 302
    assert SellerRating.objects.get(order=sibling_order).owner == sibling_order.owner
    assert not SellerRating.objects.filter(order=primary_order).exists()


@pytest.mark.parametrize(
    "target_status",
    [
        Order.Status.NEW,
        Order.Status.CONFIRMED,
        Order.Status.SHIPPED,
        Order.Status.CANCELLED,
        Order.Status.RETURNED,
    ],
)
def test_rating_is_strictly_gated_until_delivered(
    client, owner_a, stocked, customer, target_status
):
    v = stocked(qty=5, name="Gated", slug=f"gated-{target_status}", owner=owner_a)
    order, token = order_services.place_order(lines=[(v.pk, 1)], customer=customer)
    if target_status == Order.Status.CONFIRMED:
        order = order_services.change_status(order, Order.Status.CONFIRMED)
    elif target_status == Order.Status.SHIPPED:
        order = order_services.change_status(order, Order.Status.CONFIRMED)
        order = order_services.change_status(order, Order.Status.SHIPPED)
    elif target_status == Order.Status.CANCELLED:
        order = order_services.change_status(order, Order.Status.CANCELLED, note="test")
    elif target_status == Order.Status.RETURNED:
        order = order_services.change_status(order, Order.Status.CONFIRMED)
        order = order_services.change_status(order, Order.Status.SHIPPED)
        order = order_services.change_status(order, Order.Status.RETURNED, restock=True)

    rate_url = f"/commande/{token}/evaluer/"
    get_html = client.get(rate_url).content.decode()
    assert 'name="score"' not in get_html
    assert 'x-data="starPicker"' not in get_html

    post_resp = client.post(rate_url, {"score": "5", "comment": "Too early"})
    assert post_resp.status_code == 403
    assert not SellerRating.objects.filter(order=order).exists()

    with pytest.raises(rating_services.RatingNotAllowed):
        rating_services.submit_rating(order=order, score=5)


def test_confirmation_unlocks_rating_and_triggers_delivery_hook(
    client, owner_a, stocked, customer, django_capture_on_commit_callbacks
):
    v = stocked(qty=5, name="Track Item", slug="track-item", owner=owner_a)
    order, token = order_services.place_order(lines=[(v.pk, 1)], customer=customer)
    confirm_url = f"/commande/{token}/"

    # NEW / CONFIRMED / SHIPPED: rating CTA is hidden, locked callout is shown.
    for next_status in (None, Order.Status.CONFIRMED, Order.Status.SHIPPED):
        if next_status is not None:
            order = order_services.change_status(order, next_status)
        html = client.get(confirm_url).content.decode()
        assert "/evaluer/" not in html
        assert "dès réception de votre colis" in html

    # Transition to DELIVERED triggers post-commit hook and unlocks CTA on confirmation page.
    with (
        mock.patch("apps.orders.services.on_order_delivered") as hook,
        django_capture_on_commit_callbacks(execute=True),
    ):
        order_services.change_status(order, Order.Status.DELIVERED)
    hook.assert_called_once_with(order.pk)

    delivered_html = client.get(confirm_url).content.decode()
    assert f"/commande/{token}/evaluer/" in delivered_html
    assert f"Évaluer le vendeur ID: {owner_a.seller_code}" in delivered_html


def test_order_link_expiry_before_and_after_delivery(client, owner_a, stocked, customer, settings):
    settings.ORDER_CONFIRMATION_LINK_DAYS = 45
    settings.ORDER_RATING_WINDOW_DAYS = 30
    v = stocked(qty=5, name="Expiry", slug="expiry-item", owner=owner_a)

    # Undelivered order: valid at 44 days, 404 at 46 days.
    order_open, token_open = order_services.place_order(lines=[(v.pk, 1)], customer=customer)
    Order.objects.filter(pk=order_open.pk).update(created_at=timezone.now() - timedelta(days=44))
    assert client.get(f"/commande/{token_open}/").status_code == 200
    Order.objects.filter(pk=order_open.pk).update(created_at=timezone.now() - timedelta(days=46))
    assert client.get(f"/commande/{token_open}/").status_code == 404
    assert client.get(f"/commande/{token_open}/evaluer/").status_code == 404

    # Delivered order created 60 days ago (> 45d) but delivered 10 days ago (<= 30d): still valid!
    order_deliv, token_deliv = order_services.place_order(
        lines=[(v.pk, 1)], customer={**customer, "phone": "0770999888"}
    )
    deliver(order_deliv)
    Order.objects.filter(pk=order_deliv.pk).update(
        created_at=timezone.now() - timedelta(days=60),
        delivered_at=timezone.now() - timedelta(days=10),
    )
    assert client.get(f"/commande/{token_deliv}/").status_code == 200
    assert client.get(f"/commande/{token_deliv}/evaluer/").status_code == 200

    # Past ORDER_RATING_WINDOW_DAYS (delivered 31 days ago): 404 and service refuses rating.
    Order.objects.filter(pk=order_deliv.pk).update(delivered_at=timezone.now() - timedelta(days=31))
    assert client.get(f"/commande/{token_deliv}/").status_code == 404
    assert client.get(f"/commande/{token_deliv}/evaluer/").status_code == 404
    order_deliv.refresh_from_db()
    with pytest.raises(rating_services.RatingNotAllowed):
        rating_services.submit_rating(order=order_deliv, score=5)


def test_anti_self_rating_blocks_seller_team_and_repeat_phone(
    client, owner_a, owner_b, stocked, customer
):
    v_a = stocked(qty=10, name="Self A", slug="self-a", owner=owner_a)
    v_b = stocked(qty=10, name="Self B", slug="self-b", owner=owner_b)

    order_1, token_1 = order_services.place_order(lines=[(v_a.pk, 1)], customer=customer)
    deliver(order_1)
    rate_url_1 = f"/commande/{token_1}/evaluer/"

    # Logged-in owner_a cannot rate their own delivered order.
    login_verified(client, owner_a)
    r_owner = client.post(rate_url_1, {"score": "5", "comment": "Self rating"})
    assert r_owner.status_code == 403
    assert not SellerRating.objects.filter(order=order_1).exists()

    # Logged-in team member of owner_a also cannot rate owner_a's order.
    team_a = make_manager("team_self_a", MANAGER, parent_owner=owner_a)
    login_verified(client, team_a)
    r_team = client.post(rate_url_1, {"score": "5", "comment": "Team self rating"})
    assert r_team.status_code == 403
    assert not SellerRating.objects.filter(order=order_1).exists()

    # Anonymous guest customer CAN rate order_1.
    client.post("/gestion/deconnexion/")
    assert client.post(rate_url_1, {"score": "5"}).status_code == 302
    assert SellerRating.objects.filter(order=order_1).exists()

    # Same phone rating owner_a again within 14 days is blocked.
    order_2, token_2 = order_services.place_order(lines=[(v_a.pk, 1)], customer=customer)
    deliver(order_2)
    r_repeat = client.post(f"/commande/{token_2}/evaluer/", {"score": "5"})
    assert r_repeat.status_code == 403
    assert not SellerRating.objects.filter(order=order_2).exists()

    # Same phone rating a DIFFERENT owner (owner_b) succeeds.
    order_b, token_b = order_services.place_order(lines=[(v_b.pk, 1)], customer=customer)
    deliver(order_b)
    assert client.post(f"/commande/{token_b}/evaluer/", {"score": "4"}).status_code == 302

    # Once the prior rating is > 14 days old, the same phone can rate owner_a again.
    SellerRating.objects.filter(order=order_1).update(
        created_at=timezone.now() - timedelta(days=15)
    )
    assert client.post(f"/commande/{token_2}/evaluer/", {"score": "4"}).status_code == 302
    assert SellerRating.objects.filter(order=order_2).exists()


def test_confirmation_save_link_whatsapp_and_localstorage_are_csp_and_privacy_safe(
    client, owner_a, stocked, customer
):
    v = stocked(qty=5, name="Safe Link", slug="safe-link", owner=owner_a)
    order, token = order_services.place_order(lines=[(v.pk, 1)], customer=customer)
    html = client.get(f"/commande/{token}/").content.decode()

    assert 'x-data="copyLink"' in html
    assert 'x-data="savedOrders"' in html
    assert "https://wa.me/?text=" in html
    assert order.public_ref in html
    assert "data-save-order" in html
    assert f'data-order-ref="{order.public_ref}"' in html
    assert f'data-order-url="/commande/{token}/"' in html
    assert f'data-seller-code="{owner_a.seller_code}"' in html

    # Zero inline scripts or event handlers.
    inline_scripts = re.findall(r"<script(?![^>]*\bsrc=)(?![^>]*application/json)[^>]*>", html)
    assert inline_scripts == []
    assert not re.search(r"\bon(?:click|change|submit)=", html, re.I)

    # Zero customer PII or seller real identity leaked in page/share markup.
    for secret in (
        customer["phone"],
        customer["address"],
        owner_a.username,
        owner_a.first_name,
        owner_a.last_name,
        owner_a.email,
    ):
        assert secret not in html


# --- Phase 7: Strict Anonymity, Storefront Display & Public Leaderboard ----------


def test_strict_seller_anonymity_across_all_public_pages(
    client, owner_a, stocked, wilaya, settings
):
    settings.CHECKOUT_MIN_SECONDS = 0
    v = stocked(qty=5, price=15000, name="Montre Anonyme", slug="montre-anonyme", owner=owner_a)
    product = v.product

    # Place an order, deliver it, and submit a rating so the seller appears everywhere.
    client.post("/panier/ajouter/", {"variant": v.pk, "quantity": 1})
    cart_html = client.get("/panier/").content.decode()
    checkout_html = client.get("/commander/").content.decode()
    confirm_url = client.post("/commander/", checkout_payload(wilaya)).url
    token = confirm_url.strip("/").split("/")[-1]
    order = Order.objects.get()
    deliver(order)
    confirm_html = client.get(confirm_url).content.decode()
    rate_url = f"/commande/{token}/evaluer/"
    rate_before_html = client.get(rate_url).content.decode()
    assert client.post(rate_url, {"score": "5", "comment": "Top"}).status_code == 302
    rate_after_html = client.get(rate_url).content.decode()

    pages = {
        "home": client.get("/").content.decode(),
        "list": client.get("/produits/").content.decode(),
        "seller_filter": client.get(f"/produits/?vendeur={owner_a.seller_code}").content.decode(),
        "detail": client.get(product.get_absolute_url()).content.decode(),
        "detail_ar": client.get("/ar" + product.get_absolute_url()).content.decode(),
        "cart": cart_html,
        "checkout": checkout_html,
        "confirmation": confirm_html,
        "rate_before": rate_before_html,
        "rate_after": rate_after_html,
        "leaderboard": client.get("/classement/").content.decode(),
        "leaderboard_ar": client.get("/ar/classement/").content.decode(),
    }

    private_values = [
        owner_a.username,
        owner_a.first_name,
        owner_a.last_name,
        owner_a.email,
    ]
    for name, html in pages.items():
        assert owner_a.seller_code in html, f"{name} should show seller_code"
        for secret in private_values:
            assert secret not in html, f"LEAK: {secret!r} found in {name}"

    # Product detail displays seller ID and rating before checkout.
    assert "5,0/5" in pages["detail"] or "5.0/5" in pages["detail"]
    # Leaderboard page context has ZERO User ORM instances or private fields.
    lb_resp = client.get("/classement/")
    for entry in lb_resp.context["entries"]:
        assert set(entry.keys()) <= {
            "seller_code",
            "rating_avg",
            "rating_count",
            "published_products",
            "bayesian_score",
            "rank",
        }


def test_leaderboard_bayesian_ranking_and_seller_filter(
    client, owner_a, owner_b, stocked, customer
):
    v_a = stocked(qty=50, name="Prod A", slug="prod-a", owner=owner_a)
    v_b = stocked(qty=50, name="Prod B", slug="prod-b", owner=owner_b)

    # Owner A: 1 single 5-star rating.
    o1, _ = order_services.place_order(
        lines=[(v_a.pk, 1)], customer={**customer, "phone": "0661110001"}
    )
    deliver(o1)
    rating_services.submit_rating(order=o1, score=5)

    # Owner B: 10 ratings (nine 5-star + one 4-star -> 4.90 avg).
    for i in range(10):
        o, _ = order_services.place_order(
            lines=[(v_b.pk, 1)], customer={**customer, "phone": f"066122{i:04d}"}
        )
        deliver(o)
        rating_services.submit_rating(order=o, score=4 if i == 0 else 5)

    # Bayesian ranking places Owner B (#1) ahead of Owner A (#2).
    resp = client.get("/classement/")
    assert resp.status_code == 200
    entries = resp.context["entries"]
    assert [e["seller_code"] for e in entries] == [owner_b.seller_code, owner_a.seller_code]
    assert [e["rank"] for e in entries] == [1, 2]
    assert entries[0]["published_products"] == 1

    # Filtering storefront by ?vendeur=<seller_code> shows only that seller's products.
    filtered = client.get(f"/produits/?vendeur={owner_b.seller_code}")
    assert [p.name for p in filtered.context["page_obj"].object_list] == ["Prod B"]

    # Dashboard home shows the owner their own rating and leaderboard rank.
    login_verified(client, owner_b)
    dash = client.get("/gestion/").content.decode()
    assert owner_b.seller_code in dash
    assert "#1" in dash


def test_new_marketplace_pages_render_in_arabic(client, owner_a, stocked, customer):
    v = stocked(qty=5, name="Montre", slug="montre-ar", owner=owner_a)
    order, token = order_services.place_order(lines=[(v.pk, 1)], customer=customer)

    try:
        # Owner signup page in Arabic
        client.cookies["dashboard_lang"] = "ar"
        signup_html = client.get("/gestion/inscription/").content.decode()
        assert 'lang="ar" dir="rtl"' in signup_html
        assert "إنشاء حساب بائع" in signup_html

        # Rating page in Arabic
        rate_html = client.get(f"/ar/commande/{token}/evaluer/").content.decode()
        assert 'lang="ar" dir="rtl"' in rate_html
        assert "تقييم البائع" in rate_html
        assert owner_a.seller_code in rate_html

        # Submit rating after delivery and check leaderboard in Arabic
        deliver(order)
        rating_services.submit_rating(order=order, score=5)
        lb_html = client.get("/ar/classement/").content.decode()
        assert 'lang="ar" dir="rtl"' in lb_html
        assert "أفضل البائعين" in lb_html
        assert owner_a.seller_code in lb_html
    finally:
        translation.activate("fr")


def test_seed_demo_catalog_creates_multi_owner_duplicate_products(settings):
    settings.DEBUG = True
    call_command("seed_demo_catalog")
    iphones = list(Product.objects.filter(name="iPhone 17 White").select_related("owner"))
    assert len(iphones) == 2
    assert iphones[0].owner_id != iphones[1].owner_id
    assert iphones[0].slug != iphones[1].slug
    assert iphones[0].variants.get().sku == iphones[1].variants.get().sku == "IPH17-WHT-256"


def test_rating_page_optional_photo_dropzone_ui_only(client, owner_a, stocked, customer):
    from django.core.files.uploadedfile import SimpleUploadedFile

    v = stocked(qty=5, name="Casque Photo", slug="casque-photo", owner=owner_a)
    order, token = order_services.place_order(lines=[(v.pk, 1)], customer=customer)
    rate_url = f"/commande/{token}/evaluer/"

    # Not yet delivered: dropzone must NOT render.
    locked_html = client.get(rate_url).content.decode()
    assert 'name="photo_preview"' not in locked_html
    assert 'x-data="ratingPhoto"' not in locked_html

    # Delivered & unrated: optional dropzone renders cleanly in FR and AR with strict CSP.
    deliver(order)
    open_html = client.get(rate_url).content.decode()
    assert 'x-data="ratingPhoto"' in open_html
    assert 'name="photo_preview"' in open_html
    assert 'accept="image/jpeg,image/png,image/webp"' in open_html
    assert "Photo du produit reçu" in open_html
    assert "Cliquez pour choisir une photo" in open_html
    assert "Retirer" in open_html
    assert "blob:" not in open_html
    # Strict CSP: zero inline scripts, zero inline event handlers, zero inline style attributes.
    for script_tag in re.findall(r"<script\b[^>]*>", open_html, flags=re.IGNORECASE):
        assert "src=" in script_tag
    assert not re.search(r"\son[a-z]+\s*=", open_html, flags=re.IGNORECASE)
    assert not re.search(r"\sstyle\s*=", open_html, flags=re.IGNORECASE)

    try:
        ar_html = client.get(f"/ar/commande/{token}/evaluer/").content.decode()
        assert 'dir="rtl"' in ar_html
        assert "صورة المنتج المستلَم" in ar_html
        assert "اضغط لاختيار صورة" in ar_html
    finally:
        translation.activate("fr")

    # Submitting with an attached photo succeeds cleanly (UI-only, no backend error).
    dummy_photo = SimpleUploadedFile(
        "produit.jpg", b"\xff\xd8\xff\xe0demo", content_type="image/jpeg"
    )
    resp = client.post(
        rate_url,
        {"score": "5", "comment": "Très bon produit", "photo_preview": dummy_photo},
    )
    assert resp.status_code == 302
    assert SellerRating.objects.filter(order=order, score=5).exists()

    # Already rated: dropzone must NOT render.
    rated_html = client.get(rate_url).content.decode()
    assert 'name="photo_preview"' not in rated_html
    assert 'x-data="ratingPhoto"' not in rated_html

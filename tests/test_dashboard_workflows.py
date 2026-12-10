from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.accounts.roles import MANAGER, ORDER_AGENT
from apps.audit.models import AuditLog
from apps.catalog.models import Brand, Category, Product, ProductImage
from apps.inventory.models import StockMovement
from apps.locations.models import Wilaya
from apps.orders import services
from apps.orders.models import Order

from .conftest import image_upload, login_verified, make_manager

pytestmark = pytest.mark.django_db


@pytest.fixture
def order(stocked, customer):
    variant = stocked(qty=5)
    created, _ = services.place_order(lines=[(variant.pk, 2)], customer=customer)
    return created


def act(client, order, action, **data):
    return client.post(f"/gestion/commandes/{order.public_ref}/action/", {"action": action, **data})


# --- Orders ---------------------------------------------------------------------


def test_order_list_filters_and_masks_phones(client, owner, order):
    html = client.get("/gestion/commandes/?statut=new").content.decode()
    assert order.public_ref in html
    assert "06 •• •• •5 12" in html and "0661000512" not in html
    assert order.public_ref in client.get("/gestion/commandes/?q=0661000512").content.decode()
    assert order.public_ref not in client.get("/gestion/commandes/?statut=shipped").content.decode()


def test_order_workflow_from_the_dashboard(client, owner, order):
    detail = client.get(f"/gestion/commandes/{order.public_ref}/").content.decode()
    assert "0661000512" in detail  # full phone on the detail page, to call the customer

    act(client, order, "failed_call")
    act(client, order, "confirm")
    act(client, order, "ship", tracking_number="YAL-123")
    order.refresh_from_db()
    assert (order.status, order.tracking_number, order.call_attempts) == ("shipped", "YAL-123", 1)
    variant = order.items.get().variant
    variant.refresh_from_db()
    assert (variant.qty_on_hand, variant.qty_reserved) == (3, 0)

    act(client, order, "return", restock="non", note="Écran cassé")
    order.refresh_from_db()
    variant.refresh_from_db()
    assert order.status == "returned" and variant.qty_on_hand == 3
    actions = list(
        AuditLog.objects.filter(object_id=str(order.pk)).values_list("action", flat=True)
    )
    assert "commande : ship" in actions and "commande : return" in actions
    assert order.history.last().changed_by == owner


def test_cancel_needs_a_reason(client, owner, order):
    act(client, order, "cancel")
    order.refresh_from_db()
    assert order.status == "new"
    act(client, order, "cancel", note="Client injoignable")
    order.refresh_from_db()
    assert order.status == "cancelled" and order.cancel_reason == "Client injoignable"


def test_stale_action_is_refused_politely(client, owner, order):
    act(client, order, "deliver")  # not shipped yet
    order.refresh_from_db()
    assert order.status == "new"


def test_order_agent_can_process_orders(client, order):
    login_verified(client, make_manager("agent", ORDER_AGENT, parent_owner=order.owner))
    act(client, order, "confirm")
    order.refresh_from_db()
    assert order.status == "confirmed"


def test_csv_export_hides_contacts_by_default_and_blocks_formulas(client, owner, order):
    Order.objects.filter(pk=order.pk).update(customer_name='=HYPERLINK("http://x")')
    plain = client.get("/gestion/commandes/export.csv").content.decode("utf-8-sig")
    assert order.public_ref in plain and "0661000512" not in plain

    full = client.get("/gestion/commandes/export.csv?contact=oui").content.decode("utf-8-sig")
    assert "0661000512" in full
    assert "'=HYPERLINK" in full
    entry = AuditLog.objects.filter(action="export des commandes").latest("pk")
    assert entry.changes["coordonnees"] is True and entry.changes["lignes"] == 1


def test_delivery_slip(client, owner, order):
    html = client.get(f"/gestion/commandes/{order.public_ref}/bon/").content.decode()
    assert order.public_ref in html and "0661000512" in html


# --- Catalog --------------------------------------------------------------------


def product_post(category, **overrides):
    data = {
        "name": "Mixeur 800 W",
        "slug": "",
        "category": category.pk,
        "brand": "",
        "status": "published",
        "short_description": "",
        "description": "",
        "variants-TOTAL_FORMS": "1",
        "variants-INITIAL_FORMS": "0",
        "variants-MIN_NUM_FORMS": "1",
        "variants-MAX_NUM_FORMS": "1000",
        "variants-0-sku": "MIX-800",
        "variants-0-label": "",
        "variants-0-price": "6200",
        "variants-0-sale_price": "",
        "variants-0-cost_price": "4000",
        "variants-0-low_stock_threshold": "3",
        "variants-0-position": "0",
        "variants-0-is_active": "on",
        "variants-0-initial_stock": "12",
        "specs-TOTAL_FORMS": "1",
        "specs-INITIAL_FORMS": "0",
        "specs-MIN_NUM_FORMS": "0",
        "specs-MAX_NUM_FORMS": "1000",
        "specs-0-label": "Puissance",
        "specs-0-value": "800 W",
        "specs-0-position": "0",
    }
    data.update(overrides)
    return data


def test_create_product_with_initial_stock(client, owner, category):
    response = client.post("/gestion/produits/nouveau/", product_post(category))
    product = Product.objects.get()
    assert response.url == f"/gestion/produits/{product.pk}/"
    assert product.slug == "mixeur-800-w"
    variant = product.variants.get()
    assert (variant.qty_on_hand, variant.cost_price) == (12, Decimal(4000))
    movement = StockMovement.objects.get(variant=variant)
    assert (movement.reason, movement.created_by) == ("receipt", owner)
    assert product.specifications.get().value == "800 W"
    assert AuditLog.objects.filter(action="produit créé").exists()


def test_price_changes_are_audited(client, owner, category):
    client.post("/gestion/produits/nouveau/", product_post(category))
    product = Product.objects.get()
    variant = product.variants.get()
    data = product_post(
        category,
        **{
            "slug": product.slug,
            "variants-INITIAL_FORMS": "1",
            "variants-0-id": str(variant.pk),
            "variants-0-product": str(product.pk),
            "variants-0-price": "5900",
            "specs-INITIAL_FORMS": "0",
        },
    )
    data.pop("variants-0-initial_stock")
    client.post(f"/gestion/produits/{product.pk}/", data)
    variant.refresh_from_db()
    assert variant.price == Decimal(5900)
    entry = AuditLog.objects.filter(action="produit modifié").latest("pk")
    assert entry.changes["prix"]["MIX-800"]["price"] == ["6200.00", "5900.00"]


def test_manager_never_sees_or_sets_cost_prices(client, category):
    login_verified(client, make_manager("gerant", MANAGER))
    page = client.get("/gestion/produits/nouveau/").content.decode()
    assert "cost_price" not in page
    client.post("/gestion/produits/nouveau/", product_post(category))
    assert Product.objects.get().variants.get().cost_price is None


def test_invalid_sale_price_is_rejected(client, owner, category):
    response = client.post(
        "/gestion/produits/nouveau/", product_post(category, **{"variants-0-sale_price": "9000"})
    )
    assert response.status_code == 200
    assert not Product.objects.exists()


def test_photo_upload_and_delete(client, owner, make_product, django_capture_on_commit_callbacks):
    product = make_product()
    url = f"/gestion/produits/{product.pk}/photos/"
    from django.core.files.uploadedfile import SimpleUploadedFile

    client.post(url, {"photos": [image_upload(), SimpleUploadedFile("x.jpg", b"not an image")]})
    photo = ProductImage.objects.get(product=product)
    with django_capture_on_commit_callbacks(execute=True):
        client.post(f"{url}{photo.pk}/", {"action": "delete"})
    assert not ProductImage.objects.exists()


def test_categories_and_brands_get_unique_slugs(client, owner, category):
    client.post(
        "/gestion/categories/nouvelle/",
        {"name": "Audio", "slug": "", "sort_order": 0, "is_active": "on"},
    )
    assert Category.objects.filter(slug="audio-2").exists()
    client.post("/gestion/marques/nouvelle/", {"name": "Marque Z", "slug": "", "is_active": "on"})
    assert Brand.objects.filter(slug="marque-z").exists()


# --- Stock ----------------------------------------------------------------------


def test_stock_page_and_adjustment(client, owner, stocked):
    variant = stocked(qty=2)
    html = client.get("/gestion/stock/?filtre=bas").content.decode()
    assert variant.sku in html

    client.post(
        "/gestion/stock/ajuster/",
        {"variant": variant.pk, "reason": "receipt", "quantity": 10, "note": "Facture F-1"},
    )
    variant.refresh_from_db()
    assert variant.qty_on_hand == 12
    assert AuditLog.objects.filter(action="stock ajusté").exists()

    response = client.post(
        "/gestion/stock/ajuster/",
        {"variant": variant.pk, "reason": "loss", "quantity": -20, "note": "casse"},
    )
    assert response.status_code == 200 and "réservée" in response.content.decode()
    assert "Facture F-1" in client.get("/gestion/stock/mouvements/").content.decode()


def test_low_stock_digest_email(owner, stocked):
    stocked(qty=1)
    call_command("send_low_stock_digest")
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["proprio@example.com"]
    assert "1 disponible" in mail.outbox[0].body


# --- Settings -------------------------------------------------------------------


def fee_post(changes):
    data = {
        "form-TOTAL_FORMS": "58",
        "form-INITIAL_FORMS": "58",
        "form-MIN_NUM_FORMS": "0",
        "form-MAX_NUM_FORMS": "1000",
    }
    for i, w in enumerate(Wilaya.objects.order_by("code")):
        data[f"form-{i}-id"] = str(w.pk)
        for key, value in changes.get(w.code, {}).items():
            data[f"form-{i}-{key}"] = value
    return data


def test_delivery_fees(client, superadmin):
    response = client.post("/gestion/livraison/", fee_post({31: {"is_deliverable": "on"}}))
    assert response.status_code == 200  # deliverable without any fee is refused
    client.post("/gestion/livraison/", fee_post({31: {"is_deliverable": "on", "home_fee": "700"}}))
    oran = Wilaya.objects.get(code=31)
    assert oran.is_deliverable and oran.home_fee == 700
    assert AuditLog.objects.filter(action="tarifs de livraison modifiés").exists()


def test_delivery_fees_page_has_the_bulk_tools(client, superadmin):
    html = client.get("/gestion/livraison/").content.decode()
    assert 'x-data="wilayaBulk"' in html and 'x-ref="all"' in html
    assert html.count('data-bulk="check"') == Wilaya.objects.count() == 58
    assert html.count('data-bulk="home"') == 58


def test_all_wilayas_can_be_enabled_in_one_save(client, superadmin):
    every = {w.code: {"is_deliverable": "on", "home_fee": "600"} for w in Wilaya.objects.all()}
    client.post("/gestion/livraison/", fee_post(every))
    assert Wilaya.objects.filter(is_deliverable=True, home_fee=600).count() == 58


def test_owner_manages_team(client, owner):
    base = {
        "username": "agent1",
        "first_name": "",
        "last_name": "",
        "email": "",
        "is_active": "on",
        "role": ORDER_AGENT,
    }
    weak = client.post("/gestion/equipe/nouveau/", {**base, "password1": "123", "password2": "123"})
    assert weak.status_code == 200
    assert not get_user_model().objects.filter(username="agent1").exists()

    strong = "cheval-batterie-agrafe"
    client.post("/gestion/equipe/nouveau/", {**base, "password1": strong, "password2": strong})
    agent = get_user_model().objects.get(username="agent1")
    assert agent.role == ORDER_AGENT and agent.check_password(strong)
    assert agent.parent_owner == owner

    TOTPDevice.objects.create(user=agent, name="x", confirmed=True)
    client.post(f"/gestion/equipe/{agent.pk}/reinitialiser-2fa/")
    assert not TOTPDevice.objects.filter(user=agent).exists()


def test_owner_cannot_lock_themselves_out(client, owner):
    data = {
        "username": owner.username,
        "first_name": "",
        "last_name": "",
        "email": owner.email,
        "role": "Gérant",
        "password1": "",
        "password2": "",
    }
    response = client.post(f"/gestion/equipe/{owner.pk}/", data)
    assert response.status_code == 200
    owner.refresh_from_db()
    assert owner.is_active and owner.role == "Propriétaire"


def test_change_password_and_backup_codes(client, owner):
    client.post(
        "/gestion/compte/",
        {
            "old_password": "un-mot-de-passe-solide",
            "new_password1": "nouveau-mot-de-passe-long",
            "new_password2": "nouveau-mot-de-passe-long",
        },
    )
    owner.refresh_from_db()
    assert owner.check_password("nouveau-mot-de-passe-long")
    assert client.get("/gestion/").status_code == 200  # still signed in

    response = client.post("/gestion/compte/codes-de-secours/")
    assert response.url == "/gestion/connexion/codes-de-secours/"
    assert client.get(response.url).content.decode().count('class="select-all"') == 10


def test_audit_log_page(client, owner):
    html = client.get("/gestion/journal/").content.decode()
    assert "connexion" in html and owner.username in html
    assert client.get("/gestion/journal/?q=export").status_code == 200


def test_new_product_form_starts_with_one_variant(client, owner):
    html = client.get("/gestion/produits/nouveau/").content.decode()
    assert 'name="variants-TOTAL_FORMS" value="1"' in html
    assert 'name="variants-0-sku"' in html and 'name="variants-1-sku"' not in html

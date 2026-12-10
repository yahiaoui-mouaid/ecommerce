import io
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from apps.catalog.models import Brand, Category, Product, ProductVariant


@pytest.fixture(autouse=True)
def media_in_tmp(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"


@pytest.fixture
def category(db):
    return Category.objects.create(name="Audio", slug="audio")


@pytest.fixture
def brand(db):
    return Brand.objects.create(name="Marque A", slug="marque-a")


@pytest.fixture
def make_product(category, brand):
    """Create a product with one variant per (price, sale_price, qty) tuple."""
    from django.contrib.auth import get_user_model

    def make(name="Casque", variants=((10000, None, 10),), status=Product.Status.PUBLISHED, **kw):
        kw.setdefault("category", category)
        kw.setdefault("brand", brand)
        if "owner" not in kw:
            User = get_user_model()
            default_owner = (
                User.objects.filter(parent_owner__isnull=True, is_superuser=False)
                .order_by("pk")
                .first()
                or User.objects.filter(parent_owner__isnull=True).order_by("pk").first()
            )
            if default_owner is None:
                from apps.accounts.roles import OWNER

                default_owner = make_manager(
                    "vendeur_defaut", OWNER, email="vendeur-defaut@example.com"
                )
            kw["owner"] = default_owner
        sku_override = kw.pop("sku", None)
        product = Product.objects.create(
            name=name, slug=kw.pop("slug", name.lower().replace(" ", "-")), status=status, **kw
        )
        for i, (price, sale, qty) in enumerate(variants):
            ProductVariant.objects.create(
                product=product,
                owner=product.owner,
                sku=sku_override or f"{product.slug}-{i}",
                label=f"V{i}" if len(variants) > 1 else "",
                price=Decimal(price),
                sale_price=Decimal(sale) if sale else None,
                qty_on_hand=qty,
            )
        return product

    return make


def image_upload(fmt="JPEG", size=(800, 600), exif=None, name="photo.jpg"):
    img = Image.new("RGB", size, "#336699")
    buf = io.BytesIO()
    kwargs = {"exif": exif} if exif is not None else {}
    img.save(buf, fmt, **kwargs)
    return SimpleUploadedFile(name, buf.getvalue(), content_type=f"image/{fmt.lower()}")


@pytest.fixture
def wilaya(db):
    from apps.locations.models import Wilaya

    w = Wilaya.objects.get(code=16)
    w.is_deliverable, w.home_fee, w.stopdesk_fee = True, Decimal(400), Decimal(250)
    w.save()
    return w


@pytest.fixture
def stocked(make_product):
    """A published product with one variant and stock recorded through the ledger."""
    from apps.inventory.services import adjust

    def make(qty=5, price=10000, sale=None, name="Casque", **kw):
        product = make_product(name, variants=((price, sale, 0),), **kw)
        variant = product.variants.get()
        if qty:
            adjust(variant.pk, qty, "receipt", user=None, note="test")
        variant.refresh_from_db()
        return variant

    return make


@pytest.fixture
def customer(wilaya):
    return {
        "customer_name": "Client Test",
        "phone": "0661000512",
        "wilaya": wilaya,
        "commune": None,
        "commune_name": "Kouba",
        "address": "Cité test, bâtiment 1",
        "delivery_type": "home",
        "payment_method": "cod",
        "customer_note": "",
    }


def make_manager(username, role=None, **kwargs):
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group

    user = get_user_model().objects.create_user(
        username, password="un-mot-de-passe-solide", **kwargs
    )
    if role:
        user.groups.add(Group.objects.get(name=role))
    return user


def login_verified(client, user):
    """Log in with a confirmed TOTP device, as if the 2FA step had been passed."""
    import time

    from django_otp import DEVICE_ID_SESSION_KEY
    from django_otp.plugins.otp_totp.models import TOTPDevice

    device = TOTPDevice.objects.create(user=user, name="test", confirmed=True)
    client.force_login(user)
    session = client.session
    session[DEVICE_ID_SESSION_KEY] = device.persistent_id
    session["dashboard_started"] = session["dashboard_last_seen"] = time.time()
    session.save()
    return device


@pytest.fixture
def owner(db, client):
    from apps.accounts.roles import OWNER

    user = make_manager("proprio", OWNER, email="proprio@example.com")
    login_verified(client, user)
    return user


@pytest.fixture
def superadmin(db, client):
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.create_superuser("admin", password="x" * 20)
    login_verified(client, user)
    return user

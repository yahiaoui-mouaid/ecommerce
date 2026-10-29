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

    def make(name="Casque", variants=((10000, None, 10),), status=Product.Status.PUBLISHED, **kw):
        kw.setdefault("category", category)
        kw.setdefault("brand", brand)
        product = Product.objects.create(
            name=name, slug=kw.pop("slug", name.lower().replace(" ", "-")), status=status, **kw
        )
        for i, (price, sale, qty) in enumerate(variants):
            ProductVariant.objects.create(
                product=product,
                sku=f"{product.slug}-{i}",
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

    def make(qty=5, price=10000, sale=None, name="Casque"):
        product = make_product(name, variants=((price, sale, 0),))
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
        "customer_note": "",
    }

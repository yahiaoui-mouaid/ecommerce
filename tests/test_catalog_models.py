from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.catalog.models import Category, Product, ProductVariant
from apps.catalog.templatetags.money import dzd

pytestmark = pytest.mark.django_db


def listing(**filters):
    return Product.objects.published().with_listing_data().filter(**filters)


def test_sale_price_applies_only_inside_its_window(make_product):
    variant = make_product(variants=((10000, 8000, 5),)).variants.get()
    now = timezone.now()
    assert variant.current_price() == Decimal(8000)

    variant.sale_starts_at = now + timedelta(days=1)
    assert variant.current_price() == Decimal(10000)

    variant.sale_starts_at, variant.sale_ends_at = now - timedelta(days=2), now - timedelta(days=1)
    assert variant.current_price() == Decimal(10000)


def test_database_rejects_a_sale_price_not_below_the_price(make_product):
    variant = make_product().variants.get()
    variant.sale_price = variant.price
    with pytest.raises(IntegrityError), transaction.atomic():
        variant.save()


def test_database_rejects_reserving_more_than_on_hand(make_product):
    variant = make_product(variants=((10000, None, 2),)).variants.get()
    with pytest.raises(IntegrityError), transaction.atomic():
        ProductVariant.objects.filter(pk=variant.pk).update(qty_reserved=3)


def test_listing_price_uses_cheapest_active_variant_and_running_sales(make_product):
    product = make_product(variants=((12000, None, 1), (11000, 9000, 1), (5000, None, 1)))
    product.variants.filter(price=5000).update(is_active=False)

    row = listing().get(pk=product.pk)
    assert row.min_price == Decimal(9000)
    assert row.min_regular == Decimal(11000)
    assert row.is_on_sale
    assert row.discount_percent == 18


def test_expired_sale_is_ignored_in_listing(make_product):
    product = make_product(variants=((10000, 8000, 3),))
    product.variants.update(sale_ends_at=timezone.now() - timedelta(hours=1))
    row = listing().get(pk=product.pk)
    assert row.min_price == Decimal(10000)
    assert not row.is_on_sale
    assert row.discount_percent == 0


def test_stock_status_uses_available_quantity(make_product):
    assert listing().get(pk=make_product("A", variants=((100, None, 10),)).pk).stock_status == "in"
    assert listing().get(pk=make_product("B", variants=((100, None, 2),)).pk).stock_status == "low"
    out = make_product("C", variants=((100, None, 4),))
    out.variants.update(qty_reserved=4)
    assert listing().get(pk=out.pk).stock_status == "out"


def test_only_published_products_in_active_categories_with_variants_are_listed(
    make_product, category
):
    visible = make_product("Visible")
    make_product("Draft", status=Product.Status.DRAFT)
    make_product("Archived", status=Product.Status.ARCHIVED)
    make_product("No variant", variants=())
    hidden_category = Category.objects.create(name="Off", slug="off", is_active=False)
    make_product("Hidden category", category=hidden_category)

    assert list(listing()) == [visible]


def test_publishing_sets_published_at_once(make_product):
    product = make_product(status=Product.Status.DRAFT)
    assert product.published_at is None
    product.status = Product.Status.PUBLISHED
    product.save()
    first = product.published_at
    product.save()
    assert first is not None and product.published_at == first


@pytest.mark.parametrize(
    "value, expected",
    [(Decimal("8900"), "8 900 DA"), (Decimal("1234567.50"), "1 234 568 DA")],
)
def test_dinar_formatting(value, expected):
    assert dzd(value) == expected

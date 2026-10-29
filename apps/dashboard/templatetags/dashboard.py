from django import template
from django.db.models import F

from apps.catalog.models import Product, ProductVariant
from apps.orders.models import Order

register = template.Library()


def low_stock_variants():
    """Active variants of non-archived products at or below their low-stock threshold."""
    return (
        ProductVariant.objects.filter(is_active=True)
        .exclude(product__status=Product.Status.ARCHIVED)
        .annotate(avail=F("qty_on_hand") - F("qty_reserved"))
        .filter(avail__lte=F("low_stock_threshold"))
    )


@register.simple_tag
def nav_counts():
    return {
        "new_orders": Order.objects.filter(status=Order.Status.NEW).count(),
        "low_stock": low_stock_variants().count(),
    }


STATUS_BADGES = {
    "new": "bg-info-soft text-info",
    "confirmed": "bg-warn-soft text-warn",
    "shipped": "bg-[#efe9f8] text-[#5b3a99]",
    "delivered": "bg-brand-soft text-brand",
    "returned": "bg-sale-soft text-sale",
    "cancelled": "bg-placeholder text-muted",
}


@register.filter
def status_badge(status):
    return STATUS_BADGES.get(status, "bg-placeholder text-muted")

"""Session cart: variant ids and quantities only. Prices always come from the database."""

from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.db.models import Prefetch

from apps.catalog.models import Product, ProductImage, ProductVariant

SESSION_KEY = "cart"


@dataclass
class CartLine:
    variant: ProductVariant
    quantity: int
    unit_price: Decimal
    available: bool  # published, active and enough stock for the requested quantity

    @property
    def line_total(self):
        return self.unit_price * self.quantity

    @property
    def product(self):
        return self.variant.product


class Cart:
    def __init__(self, session):
        self.session = session
        raw = session.get(SESSION_KEY, {})
        # Keys are strings in the JSON session; drop anything malformed.
        self.items = {k: v for k, v in raw.items() if k.isdigit() and isinstance(v, int) and v > 0}

    def _save(self):
        self.session[SESSION_KEY] = self.items
        self.session.modified = True

    def __len__(self):
        return sum(self.items.values())

    def quantity_of(self, variant_id) -> int:
        return self.items.get(str(variant_id), 0)

    def set(self, variant_id, quantity):
        """Set a line's quantity (0 removes it). Returns the quantity actually kept."""
        key = str(variant_id)
        quantity = max(0, min(int(quantity), settings.CART_MAX_QTY_PER_LINE))
        if quantity == 0:
            self.items.pop(key, None)
        elif key in self.items or len(self.items) < settings.CART_MAX_LINES:
            self.items[key] = quantity
        else:
            return 0
        self._save()
        return quantity

    def add(self, variant_id, quantity=1):
        return self.set(variant_id, self.quantity_of(variant_id) + quantity)

    def clear(self):
        self.items = {}
        self._save()

    def lines(self):
        """Current lines with live prices. Lines whose variant vanished are dropped."""
        if not self.items:
            return []
        variants = (
            ProductVariant.objects.filter(pk__in=[int(k) for k in self.items])
            .select_related("product__category", "product__brand", "product__owner")
            .prefetch_related(
                Prefetch(
                    "product__images", queryset=ProductImage.objects.order_by("position", "pk")
                )
            )
        )
        by_id = {v.pk: v for v in variants}
        result = []
        for key, qty in self.items.items():
            v = by_id.get(int(key))
            if v is None:
                continue
            sellable = (
                v.is_active
                and v.product.status == Product.Status.PUBLISHED
                and v.product.category.is_active
                and v.product.owner.is_active
            )
            result.append(
                CartLine(v, qty, v.current_price(), available=sellable and v.available >= qty)
            )
        if len(result) != len(self.items):
            self.items = {str(line.variant.pk): line.quantity for line in result}
            self._save()
        return result

    @staticmethod
    def subtotal(lines):
        return sum((line.line_total for line in lines if line.available), Decimal(0))

    @staticmethod
    def seller_count(lines):
        return len({line.product.owner_id for line in lines})

    def as_order_lines(self):
        return [(int(k), v) for k, v in self.items.items()]

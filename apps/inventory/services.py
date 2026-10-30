"""The only code allowed to change stock quantities.

Every change locks the variant rows (SELECT ... FOR UPDATE, always in primary-key order to
avoid deadlocks), updates the quantities and writes a StockMovement in the same transaction.
Together with the database CHECK constraints this makes overselling impossible, even when
two customers check out the last unit at the same moment.
"""

from collections import Counter

from django.db import transaction
from django.utils.translation import gettext as _

from apps.catalog.models import ProductVariant

from .models import StockMovement

Reason = StockMovement.Reason

MANUAL_REASONS = {Reason.RECEIPT, Reason.CORRECTION, Reason.LOSS}


class InsufficientStock(Exception):
    def __init__(self, variants):
        self.variants = variants  # the variants that could not cover the request
        super().__init__(", ".join(v.sku for v in variants))


class StockError(Exception):
    pass


def _lock(variant_ids):
    variants = ProductVariant.objects.select_for_update().filter(pk__in=set(variant_ids))
    return {v.pk: v for v in variants.order_by("pk")}


def _apply(variant, d_on_hand, d_reserved, reason, *, order=None, user=None, note=""):
    variant.qty_on_hand += d_on_hand
    variant.qty_reserved += d_reserved
    if variant.qty_on_hand < 0 or variant.qty_reserved < 0:
        raise StockError(f"Stock négatif pour {variant.sku}")
    if variant.qty_reserved > variant.qty_on_hand:
        raise StockError(f"Plus de réservé que de stock pour {variant.sku}")
    variant.save(update_fields=["qty_on_hand", "qty_reserved"])
    return StockMovement.objects.create(
        variant=variant,
        reason=reason,
        delta_on_hand=d_on_hand,
        delta_reserved=d_reserved,
        on_hand_after=variant.qty_on_hand,
        reserved_after=variant.qty_reserved,
        order=order,
        created_by=user,
        note=note,
    )


def _order_quantities(order):
    quantities = Counter()
    for item in order.items.all():
        quantities[item.variant_id] += item.quantity
    return quantities


@transaction.atomic
def reserve(quantities: dict[int, int], *, order, user=None):
    """Reserve stock for a new order, all lines or none. Raises InsufficientStock."""
    locked = _lock(quantities)
    short = [
        locked.get(vid) or ProductVariant(pk=vid, sku=str(vid))
        for vid, qty in quantities.items()
        if vid not in locked or locked[vid].available < qty
    ]
    if short:
        raise InsufficientStock(short)
    for vid in sorted(quantities):
        _apply(locked[vid], 0, quantities[vid], Reason.ORDER_RESERVED, order=order, user=user)


@transaction.atomic
def release(order, *, user=None, note=""):
    """Give back the stock reserved by an order cancelled before shipping."""
    quantities = _order_quantities(order)
    locked = _lock(quantities)
    for vid in sorted(quantities):
        _apply(
            locked[vid],
            0,
            -quantities[vid],
            Reason.ORDER_RELEASED,
            order=order,
            user=user,
            note=note,
        )


@transaction.atomic
def ship(order, *, user=None):
    """Goods leave the shop: deduct them from stock and from the reservation."""
    quantities = _order_quantities(order)
    locked = _lock(quantities)
    for vid in sorted(quantities):
        q = quantities[vid]
        _apply(locked[vid], -q, -q, Reason.ORDER_SHIPPED, order=order, user=user)


@transaction.atomic
def receive_return(order, *, restock: bool, user=None, note=""):
    """A returned parcel is back. Resellable goods go back on the shelf; damaged ones are logged."""
    quantities = _order_quantities(order)
    locked = _lock(quantities)
    for vid in sorted(quantities):
        if restock:
            _apply(
                locked[vid],
                quantities[vid],
                0,
                Reason.RETURN_RESTOCKED,
                order=order,
                user=user,
                note=note,
            )
        else:
            _apply(locked[vid], 0, 0, Reason.RETURN_DAMAGED, order=order, user=user, note=note)


@transaction.atomic
def adjust(variant_id: int, delta: int, reason: str, *, user, note: str):
    """Manual change by a manager: receipt (+), loss (−) or correction (±). A note is required."""
    if reason not in MANUAL_REASONS:
        raise StockError(_("Motif non autorisé pour un ajustement manuel."))
    if not note.strip():
        raise StockError(_("Indiquez le motif de l'ajustement."))
    if delta == 0:
        raise StockError(_("La quantité doit être différente de 0."))
    if reason == Reason.RECEIPT and delta < 0 or reason == Reason.LOSS and delta > 0:
        raise StockError(_("Le sens de la quantité ne correspond pas au motif."))
    variant = _lock([variant_id])[variant_id]
    if variant.qty_on_hand + delta < variant.qty_reserved:
        raise StockError(
            _("Impossible : %(n)s unité(s) réservée(s) par des commandes en cours.")
            % {"n": variant.qty_reserved}
        )
    return _apply(variant, delta, 0, reason, user=user, note=note.strip())

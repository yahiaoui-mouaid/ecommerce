"""Money figures for the dashboard. Every number here has one definition, used everywhere.

Stages, each counted in the period by its own date:
  submitted   orders created (created_at)
  confirmed   orders confirmed (confirmed_at)
  delivered   orders delivered (delivered_at): revenue actually earned
  collected   money received from couriers (settlement received_on)
Estimated profit = delivered revenue − cost of goods − courier fees − return fees − expenses.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, F, Max, Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.orders.models import Order, OrderItem

from .models import Courier, CourierSettlement, Expense, SettlementLine

ZERO = Decimal(0)
Status = Order.Status


def _bounds(start: date, end: date):
    tz = timezone.get_current_timezone()
    return datetime.combine(start, time.min, tz), datetime.combine(end, time.max, tz)


def _sum(qs, expr="total"):
    return qs.aggregate(v=Sum(expr))["v"] or ZERO


@dataclass
class Summary:
    start: date
    end: date
    stages: list = field(default_factory=list)
    revenue: Decimal = ZERO
    discounts: Decimal = ZERO
    cogs: Decimal = ZERO
    items_without_cost: int = 0
    courier_fees: Decimal = ZERO
    unsettled_delivered: int = 0
    return_fees: Decimal = ZERO
    expenses: Decimal = ZERO
    expenses_by_category: list = field(default_factory=list)
    collected_net: Decimal = ZERO

    @property
    def profit(self):
        return self.revenue - self.cogs - self.courier_fees - self.return_fees - self.expenses

    @property
    def is_complete(self):
        return not self.items_without_cost and not self.unsettled_delivered


def summary(start: date, end: date) -> Summary:
    lo, hi = _bounds(start, end)
    s = Summary(start, end)

    submitted = Order.objects.filter(created_at__range=(lo, hi))
    confirmed = Order.objects.filter(confirmed_at__range=(lo, hi))
    delivered = Order.objects.filter(status=Status.DELIVERED, delivered_at__range=(lo, hi))
    returned = Order.objects.filter(status=Status.RETURNED, returned_at__range=(lo, hi))
    settlements = CourierSettlement.objects.filter(received_on__range=(start, end))

    s.revenue = _sum(delivered)
    s.discounts = _sum(delivered, "discount_total")
    s.collected_net = _sum(settlements, "net_received")
    s.stages = [
        {
            "key": "submitted",
            "label": _("Soumises"),
            "count": submitted.count(),
            "total": _sum(submitted),
        },
        {
            "key": "confirmed",
            "label": _("Confirmées"),
            "count": confirmed.count(),
            "total": _sum(confirmed),
        },
        {"key": "delivered", "label": _("Livrées"), "count": delivered.count(), "total": s.revenue},
        {
            "key": "collected",
            "label": _("Encaissé (net)"),
            "count": settlements.count(),
            "total": s.collected_net,
        },
    ]

    items = OrderItem.objects.filter(order__in=delivered)
    s.cogs = _sum(items.filter(unit_cost__isnull=False), F("unit_cost") * F("quantity"))
    s.items_without_cost = items.filter(unit_cost__isnull=True).count()

    s.courier_fees = _sum(SettlementLine.objects.filter(order__in=delivered), "delivery_fee")
    s.unsettled_delivered = delivered.filter(settlement_line__isnull=True).count()
    s.return_fees = _sum(
        SettlementLine.objects.filter(order__in=returned), F("delivery_fee") + F("return_fee")
    )

    expenses = Expense.objects.filter(spent_on__range=(start, end))
    s.expenses = _sum(expenses, "amount")
    labels = dict(Expense.Category.choices)
    s.expenses_by_category = [
        {"label": labels[row["category"]], "total": row["total"]}
        for row in expenses.values("category").annotate(total=Sum("amount")).order_by("-total")
    ]
    return s


def unsettled_orders(courier=None):
    """Delivered or returned parcels whose money/fees the courier has not yet settled."""
    qs = Order.objects.filter(
        status__in=[Status.DELIVERED, Status.RETURNED], settlement_line__isnull=True
    ).select_related("courier", "wilaya")
    if courier is not None:
        qs = qs.filter(courier=courier)
    return qs.order_by("delivered_at", "returned_at", "pk")


def money_with_couriers():
    """Cash collected by couriers but not yet handed over, per courier (point in time)."""
    rows = (
        Order.objects.filter(status=Status.DELIVERED, settlement_line__isnull=True)
        .values("courier", "courier__name")
        .annotate(parcels=Count("pk"), total=Sum("total"))
        .order_by("-total")
    )
    last = {c.pk: c.last for c in Courier.objects.annotate(last=Max("settlements__received_on"))}
    return [
        {
            "courier_id": r["courier"],
            "name": r["courier__name"] or "Sans livreur indiqué",
            "parcels": r["parcels"],
            "total": r["total"] or ZERO,
            "last_settlement": last.get(r["courier"]),
        }
        for r in rows
    ]


class SettlementError(Exception):
    pass


@transaction.atomic
def record_settlement(*, courier, received_on, net_received, reference, note, lines, user):
    """lines: [(order, amount_collected, delivery_fee, return_fee)] for orders of this courier."""
    if not lines:
        raise SettlementError(_("Sélectionnez au moins un colis."))
    order_ids = [order.pk for order, *_ in lines]
    locked = {
        o.pk: o
        for o in Order.objects.select_for_update(of=("self",)).filter(
            pk__in=order_ids,
            courier=courier,
            status__in=[Status.DELIVERED, Status.RETURNED],
            settlement_line__isnull=True,
        )
    }
    if len(locked) != len(order_ids):
        raise SettlementError(_("Certains colis ont déjà été réglés ou ne sont plus éligibles."))
    settlement = CourierSettlement.objects.create(
        courier=courier,
        received_on=received_on,
        net_received=net_received,
        reference=reference,
        note=note,
        recorded_by=user,
    )
    SettlementLine.objects.bulk_create(
        SettlementLine(
            settlement=settlement,
            order=locked[order.pk],
            amount_collected=amount if order.status == Status.DELIVERED else ZERO,
            delivery_fee=delivery_fee,
            return_fee=return_fee if order.status == Status.RETURNED else ZERO,
        )
        for order, amount, delivery_fee, return_fee in lines
    )
    return settlement


def period_presets(today: date):
    first = today.replace(day=1)
    prev_end = first - timedelta(days=1)
    return {
        "mois": (_("Ce mois-ci"), first, today),
        "mois-precedent": (_("Mois précédent"), prev_end.replace(day=1), prev_end),
        "30j": (_("30 derniers jours"), today - timedelta(days=29), today),
        "7j": (_("7 derniers jours"), today - timedelta(days=6), today),
    }

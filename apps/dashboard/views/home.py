from datetime import timedelta

from django.db.models import Count, Q, Sum
from django.shortcuts import render
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.finance.services import money_with_couriers
from apps.orders.models import Order

from ..access import dashboard_view
from ..templatetags.dashboard import low_stock_variants

Status = Order.Status


@dashboard_view()
def home(request):
    now = timezone.now()
    week = Order.objects.filter(created_at__gte=now - timedelta(days=7))
    stages = [
        (_("Soumises"), week),
        (
            _("Confirmées"),
            week.filter(status__in=[Status.CONFIRMED, Status.SHIPPED, Status.DELIVERED]),
        ),
        (_("Expédiées"), week.filter(status__in=[Status.SHIPPED, Status.DELIVERED])),
        (_("Livrées"), week.filter(status=Status.DELIVERED)),
    ]
    funnel = []
    for label, qs in stages:
        agg = qs.aggregate(n=Count("pk"), total=Sum("total"))
        funnel.append({"label": label, "count": agg["n"], "total": agg["total"] or 0})
    top = funnel[0]["total"] or 1
    for stage in funnel:
        stage["pct"] = round(stage["total"] * 100 / top)

    month = Order.objects.filter(created_at__gte=now - timedelta(days=30))
    outcome = month.aggregate(
        decided=Count("pk", filter=Q(status__in=[Status.DELIVERED, Status.RETURNED])),
        delivered=Count("pk", filter=Q(status=Status.DELIVERED)),
        confirmed=Count("pk", filter=~Q(status__in=[Status.NEW, Status.CANCELLED])),
        all=Count("pk", filter=~Q(status=Status.NEW)),
    )

    new_orders = Order.objects.filter(status=Status.NEW).select_related("wilaya")
    oldest = new_orders.order_by("created_at").first()
    low_qs = low_stock_variants()
    low = list(low_qs.select_related("product").order_by("avail")[:8])
    out_count = low_qs.filter(avail__lte=0).count()
    return render(
        request,
        "dashboard/home.html",
        {
            "new_count": new_orders.count(),
            "oldest_new": oldest,
            "to_ship": Order.objects.filter(status=Status.CONFIRMED).count(),
            "queue": new_orders.order_by("created_at")[:8],
            "low_stock": low,
            "low_count": low_qs.count() - out_count,
            "out_count": out_count,
            "funnel": funnel,
            "with_couriers": (
                sum(r["total"] for r in money_with_couriers())
                if request.user.has_perm("finance.view_finances")
                else None
            ),
            "delivery_rate": pct(outcome["delivered"], outcome["decided"]),
            "confirmation_rate": pct(outcome["confirmed"], outcome["all"]),
        },
    )


def pct(part, whole):
    return round(part * 100 / whole) if whole else None

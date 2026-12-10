from datetime import timedelta

from django.db.models import Count, Q, Sum
from django.shortcuts import render
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.orders.models import Order
from apps.ratings.services import seller_rank

from ..access import dashboard_view
from ..scoping import scope_orders
from ..templatetags.dashboard import low_stock_variants

Status = Order.Status


@dashboard_view()
def home(request):
    now = timezone.now()
    orders_qs = scope_orders(Order.objects.all(), request.user)
    week = orders_qs.filter(created_at__gte=now - timedelta(days=7))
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

    month = orders_qs.filter(created_at__gte=now - timedelta(days=30))
    outcome = month.aggregate(
        decided=Count("pk", filter=Q(status__in=[Status.DELIVERED, Status.RETURNED])),
        delivered=Count("pk", filter=Q(status=Status.DELIVERED)),
        confirmed=Count("pk", filter=~Q(status__in=[Status.NEW, Status.CANCELLED])),
        all=Count("pk", filter=~Q(status=Status.NEW)),
    )

    new_orders = orders_qs.filter(status=Status.NEW).select_related("wilaya")
    oldest = new_orders.order_by("created_at").first()
    low_qs = low_stock_variants(request.user)
    low = list(low_qs.select_related("product").order_by("avail")[:8])
    out_count = low_qs.filter(avail__lte=0).count()
    seller = request.user.tenant_owner
    return render(
        request,
        "dashboard/home.html",
        {
            "seller_owner": seller,
            "seller_rank": seller_rank(seller),
            "new_count": new_orders.count(),
            "oldest_new": oldest,
            "to_ship": orders_qs.filter(status=Status.CONFIRMED).count(),
            "queue": new_orders.order_by("created_at")[:8],
            "low_stock": low,
            "low_count": low_qs.count() - out_count,
            "out_count": out_count,
            "funnel": funnel,
            "delivery_rate": pct(outcome["delivered"], outcome["decided"]),
            "confirmation_rate": pct(outcome["confirmed"], outcome["all"]),
        },
    )


def pct(part, whole):
    return round(part * 100 / whole) if whole else None

"""Analytics figures for the dashboard and the daily rollup. One definition per number.

Visitors and sessions only count browsers that accepted the anonymous cookies; page views also
include visitors who opted out (Global Privacy Control / Do Not Track). Orders and revenue come
from the orders themselves, not from events, so they are exact.
"""

from datetime import date, datetime, time, timedelta

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.orders.models import Order, OrderItem

from .models import AnalyticsEvent, DailyProductStats, DailySearchStats, DailySiteStats

T = AnalyticsEvent.Type


def bounds(start: date, end: date):
    tz = timezone.get_current_timezone()
    return datetime.combine(start, time.min, tz), datetime.combine(end, time.max, tz)


def events_between(start, end):
    return AnalyticsEvent.objects.filter(occurred_at__range=bounds(start, end))


def orders_between(start, end):
    return Order.objects.filter(created_at__range=bounds(start, end))


def _distinct(qs, field):
    return qs.exclude(**{field: ""}).values(field).distinct().count()


def sessions_with(events, event_type):
    return _distinct(events.filter(event_type=event_type), "session_id")


def overview(start, end):
    events = events_between(start, end)
    views = events.filter(event_type__in=AnalyticsEvent.VIEW_TYPES)
    orders = orders_between(start, end)
    sessions = _distinct(views, "session_id")
    order_count = orders.count()
    return {
        "visitors": _distinct(views, "visitor_id"),
        "sessions": sessions,
        "page_views": views.count(),
        "opted_out_views": views.filter(session_id="").count(),
        "product_views": events.filter(event_type=T.PRODUCT_VIEW).count(),
        "orders": order_count,
        "orders_value": orders.aggregate(v=Sum("total"))["v"] or 0,
        "conversion": round(order_count * 100 / sessions, 2) if sessions else None,
    }


def funnel(start, end):
    events = events_between(start, end)
    views = events.filter(event_type__in=AnalyticsEvent.VIEW_TYPES)
    steps = [
        (_("Visites"), _distinct(views, "session_id")),
        (_("Ont vu un produit"), sessions_with(events, T.PRODUCT_VIEW)),
        (_("Ont ajouté au panier"), sessions_with(events, T.ADD_TO_CART)),
        (_("Ont commencé la commande"), sessions_with(events, T.CHECKOUT_START)),
        (_("Ont envoyé une commande"), sessions_with(events, T.ORDER_SUBMITTED)),
    ]
    top = steps[0][1] or 1
    return [{"label": label, "count": n, "pct": round(n * 100 / top)} for label, n in steps]


def breakdown(start, end, field, limit=8):
    """Sessions per value of `field` (source, device, browser, os, country)."""
    views = events_between(start, end).filter(event_type__in=AnalyticsEvent.VIEW_TYPES)
    rows = list(
        views.exclude(session_id="")
        .values(field)
        .annotate(sessions=Count("session_id", distinct=True))
        .order_by("-sessions")
    )
    total = sum(r["sessions"] for r in rows) or 1
    head, tail = rows[:limit], rows[limit:]
    result = [{"label": r[field] or "—", "sessions": r["sessions"]} for r in head]
    if tail:
        result.append({"label": "Autres", "sessions": sum(r["sessions"] for r in tail)})
    for r in result:
        r["pct"] = round(r["sessions"] * 100 / total)
    return result


def daily_trend(start, end):
    tz = timezone.get_current_timezone()
    views = events_between(start, end).filter(event_type__in=AnalyticsEvent.VIEW_TYPES)
    sessions = dict(
        views.exclude(session_id="")
        .annotate(day=TruncDate("occurred_at", tzinfo=tz))
        .values("day")
        .annotate(n=Count("session_id", distinct=True))
        .values_list("day", "n")
    )
    orders = dict(
        orders_between(start, end)
        .annotate(day=TruncDate("created_at", tzinfo=tz))
        .values("day")
        .annotate(n=Count("pk"))
        .values_list("day", "n")
    )
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    top = max([sessions.get(d, 0) for d in days] + [1])
    top_orders = max([orders.get(d, 0) for d in days] + [1])
    rows = []
    for i, d in enumerate(days):
        s_pct = round(sessions.get(d, 0) * 100 / top)
        o_pct = round(orders.get(d, 0) * 100 / top_orders)
        rows.append(
            {
                "day": d,
                "sessions": sessions.get(d, 0),
                "orders": orders.get(d, 0),
                # SVG coordinates for a 10-unit-wide slot per day in a 100-unit-high chart.
                "x": i * 10 + 1,
                "cx": i * 10 + 5,
                "height": s_pct,
                "y": 100 - s_pct,
                "cy": max(3, 100 - o_pct),
            }
        )
    return rows


def products(start, end, limit=20):
    events = events_between(start, end)
    views = dict(
        events.filter(event_type=T.PRODUCT_VIEW, product__isnull=False)
        .values("product")
        .annotate(n=Count("pk"))
        .values_list("product", "n")
    )
    carts = dict(
        events.filter(event_type=T.ADD_TO_CART, product__isnull=False)
        .values("product")
        .annotate(n=Count("pk"))
        .values_list("product", "n")
    )
    sold = {
        r["variant__product"]: r
        for r in OrderItem.objects.filter(order__created_at__range=bounds(start, end))
        .values("variant__product", "variant__product__name")
        .annotate(qty=Sum("quantity"), value=Sum("line_total"))
    }
    from apps.catalog.models import Product

    ids = set(views) | set(carts) | set(sold)
    names = dict(Product.objects.filter(pk__in=ids).values_list("pk", "name"))
    stock = {p.pk: p.max_available for p in Product.objects.filter(pk__in=ids).annotate_listing()}
    rows = []
    for pid in ids:
        v, c = views.get(pid, 0), carts.get(pid, 0)
        q = sold.get(pid, {}).get("qty") or 0
        rows.append(
            {
                "product_id": pid,
                "name": names.get(pid, _("Produit supprimé")),
                "views": v,
                "add_to_cart": c,
                "ordered": q,
                "value": sold.get(pid, {}).get("value") or 0,
                "conversion": round(q * 100 / v, 1) if v else None,
                "out_of_stock": (stock.get(pid) or 0) <= 0,
            }
        )
    rows.sort(key=lambda r: (r["views"], r["ordered"]), reverse=True)
    return rows[:limit]


def searches(start, end, limit=15):
    qs = events_between(start, end).filter(event_type=T.SEARCH).exclude(search_query="")
    rows = qs.values("search_query").annotate(
        n=Count("pk"), zero=Count("pk", filter=Q(result_count=0))
    )
    top = sorted(rows, key=lambda r: r["n"], reverse=True)[:limit]
    missing = sorted((r for r in rows if r["zero"]), key=lambda r: r["zero"], reverse=True)[:limit]
    return top, missing


def wilayas(start, end):
    """Customer geography from orders (exact), with the delivery outcome per wilaya."""
    S = Order.Status
    rows = (
        orders_between(start, end)
        .values("wilaya__code", "wilaya__name_fr")
        .annotate(
            orders=Count("pk"),
            delivered=Count("pk", filter=Q(status=S.DELIVERED)),
            returned=Count("pk", filter=Q(status=S.RETURNED)),
            revenue=Sum("total", filter=Q(status=S.DELIVERED)),
        )
        .order_by("-orders")
    )
    result = []
    for r in rows:
        decided = r["delivered"] + r["returned"]
        result.append(
            {
                "label": f"{r['wilaya__code']:02d} — {r['wilaya__name_fr']}",
                "orders": r["orders"],
                "revenue": r["revenue"] or 0,
                "success": round(r["delivered"] * 100 / decided) if decided else None,
                "refusal": round(r["returned"] * 100 / decided) if decided else None,
            }
        )
    return result


def monthly_history(months=12):
    """Long-term trend from the daily totals (survives the deletion of raw events)."""
    since = timezone.localdate().replace(day=1) - timedelta(days=31 * (months - 1))
    rows = {}
    for d in DailySiteStats.objects.filter(date__gte=since.replace(day=1)):
        key = d.date.replace(day=1)
        row = rows.setdefault(
            key, {"month": key, "visitors": 0, "sessions": 0, "orders": 0, "value": 0}
        )
        row["visitors"] += (
            d.visitors
        )  # sum of daily visitors (a returning visitor counts once a day)
        row["sessions"] += d.sessions
        row["orders"] += d.orders
        row["value"] += d.orders_value
    return [rows[k] for k in sorted(rows)]


def rollup_day(day: date):
    """Store the day's totals (idempotent: re-running replaces the day)."""
    events = events_between(day, day)
    views = events.filter(event_type__in=AnalyticsEvent.VIEW_TYPES)
    orders = orders_between(day, day)
    DailySiteStats.objects.update_or_create(
        date=day,
        defaults={
            "visitors": _distinct(views, "visitor_id"),
            "sessions": _distinct(views, "session_id"),
            "page_views": views.count(),
            "product_views": events.filter(event_type=T.PRODUCT_VIEW).count(),
            "add_to_cart": events.filter(event_type=T.ADD_TO_CART).count(),
            "checkout_starts": events.filter(event_type=T.CHECKOUT_START).count(),
            "orders": orders.count(),
            "orders_value": orders.aggregate(v=Sum("total"))["v"] or 0,
        },
    )
    DailyProductStats.objects.filter(date=day).delete()
    per_product = (
        events.filter(product__isnull=False)
        .values("product")
        .annotate(
            views=Count("pk", filter=Q(event_type=T.PRODUCT_VIEW)),
            carts=Count("pk", filter=Q(event_type=T.ADD_TO_CART)),
        )
    )
    DailyProductStats.objects.bulk_create(
        DailyProductStats(
            date=day, product_id=r["product"], views=r["views"], add_to_cart=r["carts"]
        )
        for r in per_product
    )
    DailySearchStats.objects.filter(date=day).delete()
    per_query = (
        events.filter(event_type=T.SEARCH)
        .exclude(search_query="")
        .values("search_query")
        .annotate(n=Count("pk"), zero=Count("pk", filter=Q(result_count=0)))
    )
    DailySearchStats.objects.bulk_create(
        DailySearchStats(date=day, query=r["search_query"], searches=r["n"], zero_results=r["zero"])
        for r in per_query
    )

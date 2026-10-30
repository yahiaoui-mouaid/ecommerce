from datetime import date, timedelta

from django.conf import settings
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from apps.analytics import reports

from ..access import dashboard_view

PRESETS = {"7j": 7, "30j": 30, "90j": 90}


def _period(request):
    today = timezone.localdate()
    oldest = today - timedelta(days=settings.RETENTION_ANALYTICS_DAYS - 1)
    try:
        start = max(date.fromisoformat(request.GET["du"]), oldest)
        end = min(date.fromisoformat(request.GET["au"]), today)
        key = ""
    except (KeyError, ValueError):
        key = request.GET.get("periode", "30j")
        key = key if key in PRESETS else "30j"
        start, end = today - timedelta(days=PRESETS[key] - 1), today
    if end < start:
        start, end = end, start
    return key, start, end, oldest


@dashboard_view("analytics.view_analytics")
@require_GET
def analytics(request):
    key, start, end, oldest = _period(request)
    top_searches, missing_searches = reports.searches(start, end)
    return render(
        request,
        "dashboard/analytics/overview.html",
        {
            "period_key": key,
            "start": start,
            "end": end,
            "oldest": oldest,
            "retention_days": settings.RETENTION_ANALYTICS_DAYS,
            "presets": PRESETS,
            "kpi": reports.overview(start, end),
            "funnel": reports.funnel(start, end),
            "trend": reports.daily_trend(start, end),
            "sources": reports.breakdown(start, end, "source"),
            "devices": reports.breakdown(start, end, "device", limit=3),
            "browsers": reports.breakdown(start, end, "browser", limit=6),
            "countries": reports.breakdown(start, end, "country", limit=6)
            if settings.ANALYTICS_COUNTRY_HEADER
            else None,
            "products": reports.products(start, end),
            "top_searches": top_searches,
            "missing_searches": missing_searches,
            "wilayas": reports.wilayas(start, end),
            "history": reports.monthly_history(),
        },
    )

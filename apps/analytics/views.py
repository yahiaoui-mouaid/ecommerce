import hashlib
import json

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.catalog.models import Product
from apps.core.request_info import client_ip

from . import tracking
from .models import AnalyticsEvent

MAX_BODY = 2048
RATE_LIMIT_PER_MINUTE = 60


def _rate_limited(request) -> bool:
    key = (
        "beacon:"
        + hashlib.sha256((settings.SECRET_KEY + client_ip(request)).encode()).hexdigest()[:32]
    )
    count = cache.get_or_set(key, 0, timeout=60)
    if count >= RATE_LIMIT_PER_MINUTE:
        return True
    cache.incr(key)
    return False


# The beacon only writes an anonymous event and returns nothing, so it needs no CSRF token
# (sendBeacon cannot send one). Input is strictly validated and size-limited.
@csrf_exempt
@require_POST
def beacon(request):
    response = HttpResponse(status=204)
    if len(request.body) > MAX_BODY or tracking.should_ignore(request) or _rate_limited(request):
        return response
    try:
        data = json.loads(request.body)
        path = str(data.get("p", ""))[:200]
        referrer = str(data.get("r", ""))[:500]
        utm_source = str(data.get("us", ""))[:60]
        utm_campaign = str(data.get("uc", ""))[:100]
        product_id = int(data["pid"]) if data.get("pid") else None
    except (ValueError, TypeError, KeyError, AttributeError):
        return response
    if not path.startswith("/") or path.startswith(settings.DASHBOARD_PREFIX):
        return response

    product = Product.objects.filter(pk=product_id).first() if product_id else None
    own_host = request.get_host().split(":")[0]
    landing_source = tracking.classify_source(referrer, own_host, utm_source)

    if tracking.opted_out(request):
        visitor = session = ""
        source = landing_source or "direct"
    else:
        visitor, session, source = tracking.read_session(request)
        visitor = visitor or tracking.new_id()
        if not session or landing_source not in ("", "direct"):
            # New visit, or arrival from another site/campaign: start a new session.
            session, source = tracking.new_id(), landing_source or "direct"
        secure = not settings.DEBUG
        response.set_cookie(
            tracking.VISITOR_COOKIE,
            visitor,
            max_age=tracking.VISITOR_MAX_AGE,
            secure=secure,
            httponly=True,
            samesite="Lax",
        )
        response.set_cookie(
            tracking.SESSION_COOKIE,
            f"{session}:{source}",
            max_age=tracking.SESSION_MAX_AGE,
            secure=secure,
            httponly=True,
            samesite="Lax",
        )

    AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.Type.PRODUCT_VIEW if product else AnalyticsEvent.Type.PAGE_VIEW,
        visitor_id=visitor,
        session_id=session,
        source=source,
        path=path,
        product=product,
        utm_campaign=utm_campaign if landing_source else "",
        **tracking.device_fields(request),
    )
    return response

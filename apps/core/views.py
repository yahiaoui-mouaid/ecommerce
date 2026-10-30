from django.conf import settings
from django.db import connection
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.utils import translation
from django.utils.translation import get_language
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.orders.forms import orderable_wilayas


@never_cache
@require_GET
def healthz(request):
    """Uptime check: "ok" when the app can reach the database. Reveals nothing else."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        return HttpResponse("unavailable", status=503, content_type="text/plain")
    return HttpResponse("ok", content_type="text/plain")


PAGES = {
    "confidentialite": "privacy",
    "conditions-de-vente": "terms",
    "livraison-et-retours": "delivery",
    "mentions-legales": "legal",
}


@require_GET
def page(request, slug):
    """Legal and information pages, one template per language."""
    name = PAGES.get(slug)
    if name is None:
        raise Http404
    lang = "ar" if get_language() == "ar" else "fr"
    context = {
        "retention": {
            "ip": settings.RETENTION_IP_HASH_DAYS,
            "cancelled": settings.RETENTION_CANCELLED_ORDER_DAYS,
            "completed_months": settings.RETENTION_COMPLETED_ORDER_DAYS // 30,
        },
        "link_days": settings.ORDER_CONFIRMATION_LINK_DAYS,
        "expiry_hours": settings.ORDER_UNCONFIRMED_EXPIRY_HOURS,
    }
    if name == "delivery":
        context["wilayas"] = orderable_wilayas().order_by("code")
    return render(request, f"pages/{name}_{lang}.html", context)


@require_POST
def set_language(request):
    """Django's set_language, reading the `next` URL in its own language.

    Django resolves `next` in the current language (taken from the cookie), so "/ar/…" could not
    be translated back to French and the shop stayed in Arabic.
    """
    from django.views.i18n import set_language as django_set_language

    next_url = request.POST.get("next", "")
    with translation.override(translation.get_language_from_path(next_url) or "fr"):
        return django_set_language(request)

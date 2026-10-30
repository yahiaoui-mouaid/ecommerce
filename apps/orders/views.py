from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.analytics import tracking
from apps.analytics.models import AnalyticsEvent
from apps.cart.cart import Cart
from apps.core.request_info import SESSION_ATTRIBUTION, ip_hash
from apps.inventory.services import InsufficientStock

from . import services
from .forms import CheckoutForm, new_started_token, orderable_wilayas
from .models import Order, hash_token

LAST_ORDER_KEY = "last_order"
DUPLICATE_WINDOW_SECONDS = 120


def delivery_context(form, subtotal):
    """Delivery options and totals for the wilaya currently selected in the form."""
    wilaya = form.selected_wilaya
    chosen = form.data.get("delivery_type") or Order.DeliveryType.HOME
    options = []
    if wilaya:
        for value, label, fee in (
            (Order.DeliveryType.HOME, _("À domicile"), wilaya.home_fee),
            (Order.DeliveryType.STOPDESK, _("Point relais (stop-desk)"), wilaya.stopdesk_fee),
        ):
            if fee is not None:
                options.append({"value": value, "label": label, "fee": fee})
        if options and chosen not in {o["value"] for o in options}:
            chosen = options[0]["value"]
    fee = next((o["fee"] for o in options if o["value"] == chosen), None)
    return {
        "delivery_options": options,
        "delivery_chosen": chosen,
        "delivery_fee": fee,
        "total": subtotal + fee if fee is not None else None,
        "subtotal": subtotal,
    }


@never_cache
@require_http_methods(["GET", "POST"])
def checkout(request):
    cart = Cart(request.session)
    lines = cart.lines()

    if not lines:
        last = request.session.get(LAST_ORDER_KEY)
        if last and timezone.now().timestamp() - last["at"] < DUPLICATE_WINDOW_SECONDS:
            return redirect(last["url"])  # double submit: show the order already placed
        return redirect("cart:detail")
    if any(not line.available for line in lines):
        messages.error(request, _("Certains articles ne sont plus disponibles."))
        return redirect("cart:detail")

    subtotal = Cart.subtotal(lines)
    if request.method == "POST":
        form = CheckoutForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            try:
                order, token = services.place_order(
                    lines=cart.as_order_lines(),
                    customer=data,
                    attribution=request.session.get(SESSION_ATTRIBUTION),
                    ip_hash=ip_hash(request),
                )
            except services.OrderRejected as exc:
                form.add_error(None, str(exc))
            except (services.UnavailableItems, InsufficientStock):
                messages.error(
                    request,
                    _("Un article vient d'être épuisé. Vérifiez votre panier avant de commander."),
                )
                return redirect("cart:detail")
            else:
                url = order.confirmation_url(token)
                # Anonymous: the event carries the amount, never the order or the customer.
                tracking.record(
                    request,
                    AnalyticsEvent.Type.ORDER_SUBMITTED,
                    value=order.total,
                    quantity=sum(qty for _, qty in cart.as_order_lines()),
                )
                cart.clear()
                request.session[LAST_ORDER_KEY] = {"url": url, "at": timezone.now().timestamp()}
                return redirect(url)
        # Re-display with a fresh timestamp so the customer can resubmit at once.
        form.data = form.data.copy()
        form.data["started"] = new_started_token()
    else:
        form = CheckoutForm(initial={"started": new_started_token()})
        tracking.record(request, AnalyticsEvent.Type.CHECKOUT_START, value=subtotal)

    return render(
        request,
        "orders/checkout.html",
        {
            "form": form,
            "lines": lines,
            "wilayas": orderable_wilayas(),
            "started": form.data.get("started") or form.initial["started"],
            **delivery_context(form, subtotal),
        },
    )


@require_GET
def delivery_options(request):
    """HTMX fragment: communes, delivery modes and totals after the wilaya or mode changes."""
    lines = Cart(request.session).lines()
    form = CheckoutForm(request.GET)
    return render(
        request,
        "orders/_delivery.html",
        {"form": form, "hide_errors": True, **delivery_context(form, Cart.subtotal(lines))},
    )


@never_cache
@require_GET
def confirmation(request, token):
    cutoff = timezone.now() - timedelta(days=settings.ORDER_CONFIRMATION_LINK_DAYS)
    order = (
        Order.objects.select_related("wilaya")
        .prefetch_related("items")
        .filter(token_hash=hash_token(token), created_at__gte=cutoff)
        .first()
    )
    if order is None:
        raise Http404
    return render(request, "orders/confirmation.html", {"order": order})

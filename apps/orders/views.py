from decimal import Decimal
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.cart.cart import Cart
from apps.core.request_info import SESSION_ATTRIBUTION, ip_hash
from apps.escrow import otp as escrow_otp
from apps.escrow.models import EscrowTransaction
from apps.inventory.services import InsufficientStock
from apps.ratings.models import SellerRating

from . import services
from .forms import CheckoutForm, new_started_token, orderable_wilayas
from .models import Order

LAST_ORDER_KEY = "last_order"
DUPLICATE_WINDOW_SECONDS = 120


def delivery_context(form, subtotal, seller_count=1):
    """Delivery options and totals for the wilaya currently selected in the form."""
    seller_count = max(1, seller_count)
    wilaya = form.selected_wilaya
    chosen = form.data.get("delivery_type") or Order.DeliveryType.HOME
    options = []
    if wilaya:
        for value, label, fee in (
            (Order.DeliveryType.HOME, _("À domicile"), wilaya.home_fee),
            (Order.DeliveryType.STOPDESK, _("Point relais (stop-desk)"), wilaya.stopdesk_fee),
        ):
            if fee is not None:
                options.append(
                    {
                        "value": value,
                        "label": label,
                        "fee": fee,
                        "total_fee": fee * seller_count,
                    }
                )
        if options and chosen not in {o["value"] for o in options}:
            chosen = options[0]["value"]
    per_seller_fee = next((o["fee"] for o in options if o["value"] == chosen), None)
    total_fee = per_seller_fee * seller_count if per_seller_fee is not None else None
    return {
        "seller_count": seller_count,
        "delivery_options": options,
        "delivery_chosen": chosen,
        "delivery_fee_per_seller": per_seller_fee,
        "delivery_fee": total_fee,
        "total": subtotal + total_fee if total_fee is not None else None,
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
    seller_count = Cart.seller_count(lines)
    verified_phone = escrow_otp.get_verified_session_phone(request.session)
    if request.method == "POST":
        form = CheckoutForm(request.POST, verified_phone=verified_phone)
        if form.is_valid():
            data = form.cleaned_data
            try:
                created = services.place_orders(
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
                order, token = created[0]
                url = order.confirmation_url(token)
                cart.clear()
                escrow_otp.clear_verified_session_phone(request.session)
                request.session[LAST_ORDER_KEY] = {"url": url, "at": timezone.now().timestamp()}
                return redirect(url)
        # Re-display with a fresh timestamp so the customer can resubmit at once.
        form.data = form.data.copy()
        form.data["started"] = new_started_token()
    else:
        form = CheckoutForm(
            initial={
                "started": new_started_token(),
                "payment_method": Order.PaymentMethod.ESCROW,
            },
            verified_phone=verified_phone,
        )

    payment_method_chosen = form.data.get("payment_method") or Order.PaymentMethod.ESCROW
    return render(
        request,
        "orders/checkout.html",
        {
            "form": form,
            "lines": lines,
            "wilayas": orderable_wilayas(),
            "started": form.data.get("started") or form.initial["started"],
            "verified_phone": verified_phone,
            "phone_value": form.data.get("phone", ""),
            "payment_method_chosen": payment_method_chosen,
            "payment_methods": Order.PaymentMethod.choices,
            "commission_pct": int(settings.ESCROW_COMMISSION_RATE * 100),
            **delivery_context(form, subtotal, seller_count=seller_count),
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
        {
            "form": form,
            "hide_errors": True,
            **delivery_context(form, Cart.subtotal(lines), seller_count=Cart.seller_count(lines)),
        },
    )


def _status_steps(order: Order) -> tuple[list[dict], bool]:
    """Return progress stepper entries for normal statuses, or ([], True) for cancelled/returned."""
    pipeline = [
        (Order.Status.NEW, _("Nouvelle")),
        (Order.Status.CONFIRMED, _("Confirmée")),
        (Order.Status.SHIPPED, _("Expédiée")),
        (Order.Status.DELIVERED, _("Livrée")),
    ]
    codes = [code for code, _label in pipeline]
    if order.status not in codes:
        return [], True
    current_idx = codes.index(order.status)
    steps = [
        {
            "label": label,
            "done": idx < current_idx,
            "current": idx == current_idx,
            "reached": idx <= current_idx,
        }
        for idx, (_code, label) in enumerate(pipeline)
    ]
    return steps, False


@never_cache
@require_GET
def confirmation(request, token):
    order = services.get_order_by_token(token)
    if order is None:
        raise Http404
    if order.checkout_group:
        orders = list(
            Order.objects.select_related("wilaya", "owner", "escrow")
            .prefetch_related("items")
            .filter(checkout_group=order.checkout_group)
            .order_by("pk")
        )
    else:
        orders = [order]
    rating_by_order = {
        r.order_id: r for r in SellerRating.objects.filter(order_id__in=[o.pk for o in orders])
    }
    order_entries = []
    for o in orders:
        rating = rating_by_order.get(o.pk)
        steps, is_terminal_negative = _status_steps(o)
        escrow = getattr(o, "escrow", None)
        can_confirm_escrow = (
            escrow is not None
            and escrow.status == EscrowTransaction.Status.FUNDS_HELD
            and o.status in (Order.Status.SHIPPED, Order.Status.DELIVERED)
        )
        can_open_dispute = (
            escrow is not None and escrow.status == EscrowTransaction.Status.FUNDS_HELD
        )
        escrow_released = escrow is None or escrow.status in (
            EscrowTransaction.Status.RELEASED,
            EscrowTransaction.Status.PAID_OUT,
        )
        can_rate = o.status == Order.Status.DELIVERED and rating is None and escrow_released
        rating_locked = (
            not is_terminal_negative
            and rating is None
            and not can_rate
            and (
                escrow is None
                or escrow.status
                not in (EscrowTransaction.Status.REFUNDED, EscrowTransaction.Status.CANCELLED)
            )
        )
        order_entries.append(
            {
                "order": o,
                "escrow": escrow,
                "seller_code": o.owner.seller_code,
                "rating": rating,
                "steps": steps,
                "is_terminal_negative": is_terminal_negative,
                "can_confirm_escrow": can_confirm_escrow,
                "can_open_dispute": can_open_dispute,
                "can_rate": can_rate,
                "rating_locked": rating_locked,
            }
        )
    combined_total = sum((o.total for o in orders), Decimal(0))
    confirmation_path = reverse("orders:confirmation", args=[token])
    absolute_url = request.build_absolute_uri(confirmation_path)
    wa_message = _("Suivi de ma commande %(ref)s sur %(shop)s : %(url)s") % {
        "ref": order.public_ref,
        "shop": settings.SHOP_NAME,
        "url": absolute_url,
    }
    whatsapp_url = f"https://wa.me/?{urlencode({'text': wa_message})}"
    return render(
        request,
        "orders/confirmation.html",
        {
            "order": order,
            "primary_escrow": getattr(order, "escrow", None),
            "primary_seller_code": order.owner.seller_code,
            "order_entries": order_entries,
            "token": token,
            "combined_total": combined_total,
            "confirmation_path": confirmation_path,
            "absolute_confirmation_url": absolute_url,
            "whatsapp_url": whatsapp_url,
            "confirm_link_days": settings.ORDER_CONFIRMATION_LINK_DAYS,
            "rating_window_days": settings.ORDER_RATING_WINDOW_DAYS,
            "escrow_instructions": settings.ESCROW_PAYMENT_INSTRUCTIONS,
            "is_debug": settings.DEBUG,
        },
    )

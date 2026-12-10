from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from apps.core.request_info import ip_hash
from apps.escrow.models import EscrowTransaction
from apps.orders.models import Order
from apps.orders.services import get_order_by_token, is_order_link_valid

from . import services
from .forms import RatingForm
from .models import SellerRating

LEADERBOARD_PAGE_SIZE = 25


def _resolve_order_for_rating(token: str, ref: str = "") -> Order:
    primary = get_order_by_token(token)
    if primary is None:
        raise Http404

    if not ref or ref == primary.public_ref:
        return primary

    if not primary.checkout_group:
        raise Http404

    sibling = (
        Order.objects.select_related("owner", "escrow")
        .prefetch_related("items")
        .filter(checkout_group=primary.checkout_group, public_ref=ref)
        .first()
    )
    if sibling is None or not is_order_link_valid(sibling):
        raise Http404
    return sibling


def _rating_state(order: Order, existing: SellerRating | None, escrow=None) -> str:
    if existing is not None:
        return "rated"
    if order.status in (Order.Status.CANCELLED, Order.Status.RETURNED):
        return "closed"
    if escrow is not None:
        if escrow.status in (
            EscrowTransaction.Status.REFUNDED,
            EscrowTransaction.Status.CANCELLED,
        ):
            return "closed"
        if escrow.status == EscrowTransaction.Status.DISPUTED:
            return "disputed"
        if escrow.status == EscrowTransaction.Status.FUNDS_HELD and order.status in (
            Order.Status.SHIPPED,
            Order.Status.DELIVERED,
        ):
            return "awaiting_buyer_confirm"
        if escrow.status not in (
            EscrowTransaction.Status.RELEASED,
            EscrowTransaction.Status.PAID_OUT,
        ):
            return "pending_delivery"
    if order.status == Order.Status.DELIVERED:
        return "open"
    return "pending_delivery"


@never_cache
@require_http_methods(["GET", "POST"])
def rate_order(request, token):
    ref = (request.GET.get("commande") or request.POST.get("commande") or "").strip().upper()
    order = _resolve_order_for_rating(token, ref=ref)
    escrow = getattr(order, "escrow", None)
    existing = SellerRating.objects.filter(order=order).first()
    state = _rating_state(order, existing, escrow)

    form = RatingForm(request.POST or None)
    blocked_message = ""
    status_code = 200

    if request.method == "POST":
        if state != "open":
            status_code = 403
        elif form.is_valid():
            try:
                services.submit_rating(
                    order=order,
                    score=form.cleaned_data["score"],
                    comment=form.cleaned_data["comment"],
                    acting_user=request.user,
                    rater_ip_hash=ip_hash(request),
                )
            except services.AlreadyRated:
                existing = SellerRating.objects.filter(order=order).first()
                state = _rating_state(order, existing, escrow)
                status_code = 403
            except services.RatingNotAllowed as exc:
                blocked_message = str(exc)
                form.add_error(None, blocked_message)
                status_code = 403
            except services.RatingError as exc:
                form.add_error(None, str(exc))
            else:
                params = {"rated": "1"}
                if ref:
                    params["commande"] = ref
                url = reverse("ratings:rate_order", args=[token])
                return redirect(f"{url}?{urlencode(params)}")

    # Pass strictly anonymous seller details; never expose personal owner fields.
    seller = {
        "code": order.owner.seller_code,
        "rating_avg": order.owner.rating_avg,
        "rating_count": order.owner.rating_count,
    }
    can_confirm_escrow = (
        escrow is not None
        and escrow.status == EscrowTransaction.Status.FUNDS_HELD
        and order.status in (Order.Status.SHIPPED, Order.Status.DELIVERED)
    )
    can_open_dispute = escrow is not None and escrow.status == EscrowTransaction.Status.FUNDS_HELD
    return render(
        request,
        "ratings/rate_order.html",
        {
            "order_ref": order.public_ref,
            "order_status": order.status,
            "order_status_display": order.get_status_display(),
            "order_items": list(order.items.all()),
            "escrow": escrow,
            "can_confirm_escrow": can_confirm_escrow,
            "can_open_dispute": can_open_dispute,
            "seller": seller,
            "existing_rating": existing,
            "rating_state": state,
            "just_rated": request.GET.get("rated") == "1" and existing is not None,
            "blocked_message": blocked_message,
            "form": form,
            "token": token,
            "confirmation_url": reverse("orders:confirmation", args=[token]),
            "commande_ref": ref,
            "stars": range(1, 6),
        },
        status=status_code,
    )


@require_GET
def leaderboard(request):
    qs = services.ranked_sellers_queryset()
    page = Paginator(qs, LEADERBOARD_PAGE_SIZE).get_page(request.GET.get("page"))
    start_rank = page.start_index() if page.object_list else 1
    entries = [{**row, "rank": start_rank + idx} for idx, row in enumerate(page.object_list)]
    podium = entries[:3] if page.number == 1 and entries else []
    return render(
        request,
        "ratings/leaderboard.html",
        {
            "page_obj": page,
            "entries": entries,
            "podium": podium,
        },
    )

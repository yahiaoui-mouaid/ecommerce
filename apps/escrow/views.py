from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.core.request_info import ip_hash
from apps.orders.forms import normalize_phone
from apps.orders.models import Order
from apps.orders.services import get_order_by_token, is_order_link_valid

from . import otp, services


def _resolve_order_by_token(token: str, ref: str = "") -> Order:
    primary = get_order_by_token(token)
    if primary is None:
        raise Http404
    if not ref or ref == primary.public_ref:
        return primary
    if not primary.checkout_group:
        raise Http404
    sibling = (
        Order.objects.select_related("owner", "wilaya", "escrow")
        .prefetch_related("items")
        .filter(checkout_group=primary.checkout_group, public_ref=ref)
        .first()
    )
    if sibling is None or not is_order_link_valid(sibling):
        raise Http404
    return sibling


@never_cache
@require_POST
def otp_send(request):
    """HTMX endpoint: send a 6-digit WhatsApp OTP to the customer's Algerian phone."""
    raw_phone = (request.POST.get("phone") or "").strip()
    normalized = normalize_phone(raw_phone)
    verified_phone = otp.get_verified_session_phone(request.session)
    context = {
        "phone_value": raw_phone,
        "normalized_phone": normalized or "",
        "verified_phone": verified_phone,
        "otp_sent": False,
        "dev_otp_code": None,
        "otp_error": "",
    }
    try:
        _record, dev_code = otp.request_otp(raw_phone, ip_hash=ip_hash(request))
    except otp.OTPError as exc:
        context["otp_error"] = str(exc)
    else:
        context["otp_sent"] = True
        context["dev_otp_code"] = dev_code
    return render(request, "escrow/_otp_box.html", context)


@never_cache
@require_POST
def otp_verify(request):
    """HTMX endpoint: verify the 6-digit WhatsApp OTP and bind the phone to the session."""
    raw_phone = (request.POST.get("phone") or "").strip()
    raw_code = (request.POST.get("otp_code") or "").strip()
    normalized = normalize_phone(raw_phone)
    context = {
        "phone_value": raw_phone,
        "normalized_phone": normalized or "",
        "verified_phone": otp.get_verified_session_phone(request.session),
        "otp_sent": True,
        "dev_otp_code": None,
        "otp_error": "",
    }
    try:
        otp.verify_otp(raw_phone, raw_code, session=request.session)
    except otp.OTPError as exc:
        context["otp_error"] = str(exc)
    else:
        context["verified_phone"] = otp.get_verified_session_phone(request.session)
        context["otp_sent"] = False
    return render(request, "escrow/_otp_box.html", context)


@never_cache
@require_POST
def upload_payment_receipt(request, token):
    """Allow the buyer to upload their PDF payment receipt while awaiting deposit confirmation."""
    ref = (request.POST.get("commande") or "").strip().upper()
    order = _resolve_order_by_token(token, ref=ref)
    if not hasattr(order, "escrow"):
        raise Http404
    receipt_file = request.FILES.get("payment_receipt")
    try:
        services.record_buyer_payment_receipt(order, receipt_file=receipt_file)
    except services.EscrowError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            _(
                "Reçu de paiement PDF envoyé. Dès validation par la plateforme, "
                "vous recevrez une confirmation sur WhatsApp."
            ),
        )
    return redirect("orders:confirmation", token=token)


@never_cache
@require_GET
def view_payment_receipt(request, token):
    """Token-authenticated PDF view for the buyer who uploaded the payment receipt."""
    ref = (request.GET.get("commande") or "").strip().upper()
    order = _resolve_order_by_token(token, ref=ref)
    escrow = getattr(order, "escrow", None)
    if escrow is None or not escrow.payment_receipt:
        raise Http404
    try:
        file_handle = escrow.payment_receipt.open("rb")
    except FileNotFoundError as exc:
        raise Http404 from exc
    response = FileResponse(file_handle, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="recu-{order.public_ref}.pdf"'
    response["Cache-Control"] = "no-store, private"
    return response


@never_cache
@require_POST
def submit_payment_reference(request, token):
    """Allow the buyer to submit their BaridiMob/CCP transfer reference on awaiting deposits."""
    ref = (request.POST.get("commande") or "").strip().upper()
    order = _resolve_order_by_token(token, ref=ref)
    if not hasattr(order, "escrow"):
        raise Http404
    payment_ref = request.POST.get("payment_reference", "")
    try:
        services.record_buyer_payment_reference(order, payment_reference=payment_ref)
    except services.EscrowError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            _(
                "Référence enregistrée. Dès validation par la plateforme, "
                "vous recevrez une confirmation sur WhatsApp."
            ),
        )
    return redirect("orders:confirmation", token=token)


@never_cache
@require_POST
def dev_simulate_deposit(request, token):
    """Localhost-only helper to simulate platform deposit confirmation when DEBUG=True."""
    if not settings.DEBUG:
        raise Http404
    ref = (request.POST.get("commande") or "").strip().upper()
    order = _resolve_order_by_token(token, ref=ref)
    if not hasattr(order, "escrow"):
        raise Http404
    try:
        services.confirm_deposit_received(
            order.escrow,
            allow_dev_simulation=True,
            request=request,
        )
    except services.EscrowError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            _(
                "Dépôt confirmé (simulation locale) : les fonds sont sécurisés et le message "
                "« Paiement reçu » a été envoyé sur WhatsApp."
            ),
        )
    return redirect("orders:confirmation", token=token)


@never_cache
@require_POST
def buyer_confirm_reception(request, token):
    """Buyer-only escrow release: IF AND ONLY IF buyer confirms satisfaction."""
    ref = (request.POST.get("commande") or "").strip().upper()
    order = _resolve_order_by_token(token, ref=ref)
    if not hasattr(order, "escrow"):
        raise Http404
    try:
        services.buyer_confirm_and_release(order)
    except services.EscrowInvalidState as exc:
        return HttpResponse(str(exc), status=403, content_type="text/plain; charset=utf-8")
    except services.EscrowError as exc:
        messages.error(request, str(exc))
        return redirect("orders:confirmation", token=token)

    messages.success(
        request,
        _(
            "Opération confirmée ! Le paiement a été libéré au vendeur ID: %(code)s. "
            "Vous pouvez maintenant évaluer ce vendeur."
        )
        % {"code": order.owner.seller_code},
    )
    rate_url = reverse("ratings:rate_order", args=[token])
    if ref:
        return redirect(f"{rate_url}?{urlencode({'commande': ref})}")
    return redirect(rate_url)


@never_cache
@require_POST
def buyer_open_dispute(request, token):
    """Freeze held escrow funds when the buyer reports an issue."""
    ref = (request.POST.get("commande") or "").strip().upper()
    order = _resolve_order_by_token(token, ref=ref)
    if not hasattr(order, "escrow"):
        raise Http404
    reason = request.POST.get("dispute_reason", "")
    try:
        services.buyer_open_dispute(order, reason=reason)
    except services.EscrowInvalidState as exc:
        return HttpResponse(str(exc), status=403, content_type="text/plain; charset=utf-8")
    except services.EscrowError as exc:
        messages.error(request, str(exc))
    else:
        messages.warning(
            request,
            _(
                "Litige enregistré. Vos fonds restent bloqués en séquestre pendant "
                "la vérification par notre équipe."
            ),
        )
    return redirect("orders:confirmation", token=token)

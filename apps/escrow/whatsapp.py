"""Pluggable WhatsApp notification layer (console for dev/test, Meta Cloud API for prod)."""

import json
import logging
import urllib.error
import urllib.request

from django.conf import settings

from .models import WhatsAppNotification

log = logging.getLogger(__name__)
CLOUD_API_BASE = "https://graph.facebook.com/v21.0"


def mask_phone(phone: str) -> str:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(digits) == 10:
        return f"{digits[:2]} •• •• •{digits[7]} {digits[8:]}"
    return "••"


def _to_algeria_e164(phone: str) -> str:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if digits.startswith("0") and len(digits) == 10:
        return "213" + digits[1:]
    return digits


def _send_via_cloud_api(phone: str, body: str) -> bool:
    token = settings.WHATSAPP_API_TOKEN
    phone_number_id = settings.WHATSAPP_PHONE_NUMBER_ID
    if not token or not phone_number_id:
        log.error("WhatsApp Cloud API activée mais jeton ou phone_number_id manquant.")
        return False

    url = f"{CLOUD_API_BASE}/{phone_number_id}/messages"
    payload = json.dumps(
        {
            "messaging_product": "whatsapp",
            "to": _to_algeria_e164(phone),
            "type": "text",
            "text": {"preview_url": False, "body": body},
        }
    ).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310 — fixed HTTPS Meta Graph API endpoint
        url,
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
            return 200 <= resp.status < 300
    except (urllib.error.URLError, TimeoutError, OSError):
        log.exception("Échec de l'envoi WhatsApp Cloud API.")
        return False


def _dispatch(
    *,
    phone: str,
    message_type: str,
    body: str,
    preview_body: str,
    order=None,
) -> WhatsAppNotification:
    provider = getattr(settings, "WHATSAPP_PROVIDER", "console") or "console"
    masked = mask_phone(phone)

    if provider == "cloud_api":
        ok = _send_via_cloud_api(phone, body)
        status = WhatsAppNotification.Status.SENT if ok else WhatsAppNotification.Status.FAILED
    else:
        provider = "console"
        status = WhatsAppNotification.Status.LOGGED
        if settings.DEBUG:
            log.info("[WhatsApp console | %s] %s", message_type, preview_body)

    return WhatsAppNotification.objects.create(
        phone_masked=masked,
        order=order,
        message_type=message_type,
        provider=provider,
        status=status,
        preview_body=preview_body[:500],
    )


def send_otp(phone: str, code: str) -> WhatsAppNotification:
    """Send a 6-digit verification code via WhatsApp. Never persists the raw code in DB."""
    shop = settings.SHOP_NAME
    body = (
        f"{shop} — Votre code de vérification WhatsApp : {code} (valable 5 min). "
        f"/ رمز التحقق الخاص بك على {shop}: {code} (صالح لمدة 5 دقائق)."
    )
    preview = (
        f"{shop} — Code de vérification WhatsApp : •••••• (valable 5 min). / رمز التحقق: ••••••."
    )
    return _dispatch(
        phone=phone,
        message_type=WhatsAppNotification.MessageType.OTP,
        body=body,
        preview_body=preview,
    )


def send_payment_received(order, escrow) -> WhatsAppNotification:
    """Confirm to the buyer on WhatsApp that their deposit is safely held in escrow."""
    seller_code = order.owner.seller_code
    amount = f"{escrow.gross_amount:.0f}"
    body = (
        f"Paiement reçu ! Votre dépôt de {amount} DA pour la commande {order.public_ref} "
        f"(vendeur ID: {seller_code}) est sécurisé par la plateforme. "
        f"Les fonds ne seront libérés qu'après votre confirmation de réception.\n"
        f"تم استلام الدفع! مبلغ {amount} د.ج للطلب {order.public_ref} "
        f"(البائع ID: {seller_code}) محمي في الضمان حتى تؤكد استلامك."
    )
    return _dispatch(
        phone=order.phone,
        message_type=WhatsAppNotification.MessageType.PAYMENT_RECEIVED,
        body=body,
        preview_body=body,
        order=order,
    )


def send_escrow_released(order, escrow) -> WhatsAppNotification:
    """Notify the buyer on WhatsApp after they confirm satisfaction and release funds."""
    seller_code = order.owner.seller_code
    body = (
        f"Confirmation enregistrée pour la commande {order.public_ref}. "
        f"Le paiement a été libéré au vendeur ID: {seller_code}. Merci pour votre confiance !\n"
        f"تم تأكيد الاستلام للطلب {order.public_ref} وتحرير المبلغ للبائع ID: {seller_code}."
    )
    return _dispatch(
        phone=order.phone,
        message_type=WhatsAppNotification.MessageType.ESCROW_RELEASED,
        body=body,
        preview_body=body,
        order=order,
    )


def send_dispute_opened(order, escrow) -> WhatsAppNotification:
    """Confirm to the buyer on WhatsApp that escrow funds are frozen during dispute review."""
    seller_code = order.owner.seller_code
    body = (
        f"Litige enregistré pour la commande {order.public_ref} (vendeur ID: {seller_code}). "
        f"Vos fonds restent bloqués en séquestre pendant la vérification par notre équipe.\n"
        f"تم فتح نزاع للطلب {order.public_ref} (البائع ID: {seller_code}). "
        f"أموالك تبقى مجمدة في الضمان حتى انتهاء المراجعة."
    )
    return _dispatch(
        phone=order.phone,
        message_type=WhatsAppNotification.MessageType.DISPUTE_OPENED,
        body=body,
        preview_body=body,
        order=order,
    )

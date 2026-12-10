"""Atomic Upwork-style escrow state machine, commission calculation, and immutable ledger."""

from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.audit.services import record as audit_record
from apps.orders.models import Order

from . import whatsapp
from .models import EscrowLedgerEntry, EscrowTransaction

Status = EscrowTransaction.Status
EventType = EscrowLedgerEntry.EventType
ActorType = EscrowLedgerEntry.ActorType
MAX_RECEIPT_PDF_BYTES = 5 * 1024 * 1024


class EscrowError(Exception):
    """Base error for escrow workflow violations (message is safe for user display)."""


class EscrowPermissionDenied(EscrowError):
    """Raised when an unauthorized actor attempts a privileged escrow transition."""


class EscrowInvalidState(EscrowError):
    """Raised when an escrow transition is illegal from the current status."""


def validate_receipt_pdf(uploaded_file) -> None:
    """Validate that an uploaded receipt is a real PDF document under 5 MB."""
    if uploaded_file is None:
        raise EscrowError(_("Veuillez sélectionner votre reçu de paiement au format PDF."))

    name = (getattr(uploaded_file, "name", "") or "").lower()
    if not name.endswith(".pdf"):
        raise EscrowError(_("Seuls les documents PDF (.pdf) sont acceptés pour le reçu."))

    size = getattr(uploaded_file, "size", None)
    if size is None or size <= 0:
        raise EscrowError(_("Le fichier PDF envoyé est vide."))
    if size > MAX_RECEIPT_PDF_BYTES:
        raise EscrowError(_("Le fichier PDF dépasse la limite autorisée de 5 Mo."))

    pos = uploaded_file.tell() if hasattr(uploaded_file, "tell") else 0
    try:
        uploaded_file.seek(0)
        header = uploaded_file.read(5)
    finally:
        uploaded_file.seek(pos)
    if header != b"%PDF-":
        raise EscrowError(_("Le fichier envoyé n'est pas un document PDF valide."))


def calculate_commission(
    gross_amount: Decimal, rate: Decimal | None = None
) -> tuple[Decimal, Decimal, Decimal]:
    """Split gross_amount into (rate, platform_fee, seller_net_amount) with exact sum."""
    rate = settings.ESCROW_COMMISSION_RATE if rate is None else Decimal(rate)
    if rate < 0 or rate >= 1:
        raise EscrowError(_("Taux de commission invalide."))
    platform_fee = (gross_amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    seller_net = gross_amount - platform_fee
    return rate, platform_fee, seller_net


@transaction.atomic
def create_escrow_for_order(order: Order) -> EscrowTransaction:
    """Create the initial AWAITING_DEPOSIT escrow record for an escrow order."""
    rate, platform_fee, seller_net = calculate_commission(order.total)
    return EscrowTransaction.objects.create(
        order=order,
        owner=order.owner,
        status=Status.AWAITING_DEPOSIT,
        gross_amount=order.total,
        commission_rate=rate,
        platform_fee=platform_fee,
        seller_net_amount=seller_net,
    )


@transaction.atomic
def record_buyer_payment_receipt(order: Order, *, receipt_file) -> EscrowTransaction:
    """Attach the buyer's PDF payment receipt while keeping escrow in AWAITING_DEPOSIT."""
    validate_receipt_pdf(receipt_file)
    escrow = EscrowTransaction.objects.select_for_update().select_related("order").get(order=order)
    if escrow.status != Status.AWAITING_DEPOSIT:
        raise EscrowInvalidState(_("Le paiement de cette commande a déjà été confirmé."))

    old_storage = escrow.payment_receipt.storage if escrow.payment_receipt else None
    old_name = escrow.payment_receipt.name if escrow.payment_receipt else ""

    escrow.payment_receipt.save(f"{order.public_ref}.pdf", receipt_file, save=False)
    escrow.payment_receipt_uploaded_at = timezone.now()
    escrow.save(update_fields=["payment_receipt", "payment_receipt_uploaded_at"])

    if old_storage and old_name and old_name != escrow.payment_receipt.name:
        transaction.on_commit(lambda s=old_storage, n=old_name: s.delete(n))
    return escrow


@transaction.atomic
def record_buyer_payment_reference(order: Order, *, payment_reference: str) -> EscrowTransaction:
    """Store an optional text transfer reference without changing escrow status."""
    ref = (payment_reference or "").strip()[:120]
    if len(ref) < 3:
        raise EscrowError(_("Indiquez la référence de votre virement ou reçu BaridiMob/CCP."))
    escrow = EscrowTransaction.objects.select_for_update().get(order=order)
    if escrow.status != Status.AWAITING_DEPOSIT:
        raise EscrowInvalidState(_("Le paiement de cette commande a déjà été enregistré."))
    escrow.payment_reference = ref
    escrow.save(update_fields=["payment_reference"])
    return escrow


def _notify_deposit_received(order_id: int, escrow_id: int) -> None:
    order = Order.objects.select_related("owner").filter(pk=order_id).first()
    escrow = EscrowTransaction.objects.filter(pk=escrow_id).first()
    if order and escrow:
        whatsapp.send_payment_received(order, escrow)


def _notify_escrow_released(order_id: int, escrow_id: int) -> None:
    order = Order.objects.select_related("owner").filter(pk=order_id).first()
    escrow = EscrowTransaction.objects.filter(pk=escrow_id).first()
    if order and escrow:
        whatsapp.send_escrow_released(order, escrow)


def _notify_dispute_opened(order_id: int, escrow_id: int) -> None:
    order = Order.objects.select_related("owner").filter(pk=order_id).first()
    escrow = EscrowTransaction.objects.filter(pk=escrow_id).first()
    if order and escrow:
        whatsapp.send_dispute_opened(order, escrow)


@transaction.atomic
def confirm_deposit_received(
    escrow: EscrowTransaction,
    *,
    admin_user=None,
    allow_dev_simulation: bool = False,
    payment_reference: str = "",
    note: str = "",
    request=None,
) -> EscrowTransaction:
    """Confirm buyer deposit reached the platform escrow account and notify buyer on WhatsApp.

    Strictly restricted to platform superusers (or localhost DEBUG simulation).
    """
    is_super = admin_user is not None and getattr(admin_user, "is_superuser", False)
    is_dev_sim = allow_dev_simulation and settings.DEBUG
    if not is_super and not is_dev_sim:
        raise EscrowPermissionDenied(
            _("Seul l'administrateur de la plateforme peut confirmer la réception d'un dépôt.")
        )

    from apps.orders import services as order_services

    locked_order = Order.objects.select_for_update().get(pk=escrow.order_id)
    escrow = EscrowTransaction.objects.select_for_update().select_related("order").get(pk=escrow.pk)
    if escrow.status != Status.AWAITING_DEPOSIT:
        raise EscrowInvalidState(_("Ce séquestre n'est plus en attente de dépôt."))
    if locked_order.status in (Order.Status.CANCELLED, Order.Status.RETURNED):
        raise EscrowInvalidState(_("Impossible de confirmer un dépôt sur une commande annulée."))

    ref = (payment_reference or "").strip()[:120]
    if ref:
        escrow.payment_reference = ref
    elif is_dev_sim and not escrow.payment_reference:
        escrow.payment_reference = f"DEV-{locked_order.public_ref}"

    escrow.status = Status.FUNDS_HELD
    escrow.funded_at = timezone.now()
    escrow.save(update_fields=["status", "funded_at", "payment_reference"])

    # Unblock shipping immediately once the organisation confirms the customer's deposit.
    if locked_order.status == Order.Status.NEW:
        order_services.change_status(
            locked_order,
            Order.Status.CONFIRMED,
            user=admin_user if is_super else None,
            note="Paiement confirmé en séquestre — prêt à expédier",
        )

    EscrowLedgerEntry.objects.create(
        escrow=escrow,
        event_type=EventType.DEPOSIT_RECEIVED,
        amount=escrow.gross_amount,
        actor_type=ActorType.PLATFORM_ADMIN if is_super else ActorType.SYSTEM,
        actor_user=admin_user if is_super else None,
        note=(note or ("Simulation locale (DEBUG)" if is_dev_sim else "Dépôt confirmé"))[:300],
    )
    audit_record(
        request,
        "séquestre : dépôt confirmé",
        escrow,
        changes={
            "order_ref": escrow.order.public_ref,
            "gross_amount": escrow.gross_amount,
            "payment_reference": escrow.payment_reference,
        },
        user=admin_user if is_super else None,
    )
    transaction.on_commit(
        lambda oid=escrow.order_id, eid=escrow.pk: _notify_deposit_received(oid, eid)
    )
    return escrow


@transaction.atomic
def buyer_confirm_and_release(order: Order, *, note: str = "") -> EscrowTransaction:
    """Release held funds to the seller IF AND ONLY IF the buyer confirms satisfaction.

    Callable only from token-authenticated buyer views. Sellers can never invoke this path.
    """
    from apps.orders import services as order_services

    locked_order = Order.objects.select_for_update().get(pk=order.pk)
    escrow = EscrowTransaction.objects.select_for_update().get(order=locked_order)

    if escrow.status != Status.FUNDS_HELD:
        raise EscrowInvalidState(
            _("Les fonds de cette commande ne peuvent pas être libérés dans l'état actuel.")
        )
    if locked_order.status in (Order.Status.CANCELLED, Order.Status.RETURNED):
        raise EscrowInvalidState(_("Une commande annulée ou retournée ne peut pas être libérée."))
    if locked_order.status not in (Order.Status.SHIPPED, Order.Status.DELIVERED):
        raise EscrowInvalidState(
            _("La confirmation n'est possible qu'après l'expédition de votre commande.")
        )

    now = timezone.now()
    escrow.status = Status.RELEASED
    escrow.buyer_confirmed_at = now
    escrow.released_at = now
    escrow.save(update_fields=["status", "buyer_confirmed_at", "released_at"])

    # If the order was SHIPPED and the buyer confirms satisfaction, mark it DELIVERED so
    # delivery timestamps and post-delivery rating eligibility stay synchronized.
    if locked_order.status == Order.Status.SHIPPED:
        order_services.change_status(
            locked_order,
            Order.Status.DELIVERED,
            user=None,
            note="Réception confirmée par le client",
        )

    EscrowLedgerEntry.objects.create(
        escrow=escrow,
        event_type=EventType.BUYER_CONFIRMED_RELEASE,
        amount=escrow.seller_net_amount,
        actor_type=ActorType.BUYER,
        note=(note or "L'acheteur a confirmé la réception et sa satisfaction")[:300],
    )
    EscrowLedgerEntry.objects.create(
        escrow=escrow,
        event_type=EventType.COMMISSION_DEDUCTED,
        amount=escrow.platform_fee,
        actor_type=ActorType.SYSTEM,
        note=f"Commission plateforme ({escrow.commission_pct:.2f}%)",
    )
    transaction.on_commit(
        lambda oid=locked_order.pk, eid=escrow.pk: _notify_escrow_released(oid, eid)
    )
    return escrow


@transaction.atomic
def buyer_open_dispute(order: Order, *, reason: str) -> EscrowTransaction:
    """Freeze held escrow funds when the buyer reports an issue with the order."""
    clean_reason = (reason or "").strip()[:1000]
    if len(clean_reason) < 5:
        raise EscrowError(_("Décrivez brièvement le problème rencontré (au moins 5 caractères)."))

    locked_order = Order.objects.select_for_update().get(pk=order.pk)
    escrow = EscrowTransaction.objects.select_for_update().get(order=locked_order)
    if escrow.status != Status.FUNDS_HELD:
        raise EscrowInvalidState(
            _("Un litige ne peut être ouvert que lorsque les fonds sont sécurisés en séquestre.")
        )

    escrow.status = Status.DISPUTED
    escrow.dispute_reason = clean_reason
    escrow.disputed_at = timezone.now()
    escrow.save(update_fields=["status", "dispute_reason", "disputed_at"])

    EscrowLedgerEntry.objects.create(
        escrow=escrow,
        event_type=EventType.DISPUTE_OPENED,
        amount=escrow.gross_amount,
        actor_type=ActorType.BUYER,
        note=clean_reason[:300],
    )
    transaction.on_commit(
        lambda oid=locked_order.pk, eid=escrow.pk: _notify_dispute_opened(oid, eid)
    )
    return escrow


@transaction.atomic
def admin_resolve_dispute(
    escrow: EscrowTransaction,
    *,
    decision: str,
    admin_user,
    note: str,
    request=None,
) -> EscrowTransaction:
    """Platform superuser resolution of a DISPUTED escrow (refund buyer or release to seller)."""
    if not admin_user or not getattr(admin_user, "is_superuser", False):
        raise EscrowPermissionDenied(
            _("Seul l'administrateur de la plateforme peut résoudre un litige.")
        )
    clean_note = (note or "").strip()[:300]
    if not clean_note:
        raise EscrowError(_("Indiquez une note de décision pour résoudre le litige."))
    if decision not in ("refund", "release"):
        raise EscrowError(_("Décision invalide."))

    escrow = EscrowTransaction.objects.select_for_update().select_related("order").get(pk=escrow.pk)
    if escrow.status != Status.DISPUTED:
        raise EscrowInvalidState(_("Ce séquestre n'est pas en litige."))

    now = timezone.now()
    if decision == "refund":
        escrow.status = Status.REFUNDED
        escrow.refunded_at = now
        escrow.save(update_fields=["status", "refunded_at"])
        EscrowLedgerEntry.objects.create(
            escrow=escrow,
            event_type=EventType.REFUND_ISSUED,
            amount=escrow.gross_amount,
            actor_type=ActorType.PLATFORM_ADMIN,
            actor_user=admin_user,
            note=clean_note,
        )
    else:
        escrow.status = Status.RELEASED
        escrow.released_at = now
        escrow.save(update_fields=["status", "released_at"])
        EscrowLedgerEntry.objects.create(
            escrow=escrow,
            event_type=EventType.BUYER_CONFIRMED_RELEASE,
            amount=escrow.seller_net_amount,
            actor_type=ActorType.PLATFORM_ADMIN,
            actor_user=admin_user,
            note=clean_note,
        )
        EscrowLedgerEntry.objects.create(
            escrow=escrow,
            event_type=EventType.COMMISSION_DEDUCTED,
            amount=escrow.platform_fee,
            actor_type=ActorType.SYSTEM,
            note=f"Commission plateforme ({escrow.commission_pct:.2f}%)",
        )

    audit_record(
        request,
        "séquestre : litige résolu",
        escrow,
        changes={
            "order_ref": escrow.order.public_ref,
            "decision": decision,
            "note": clean_note,
        },
        user=admin_user,
    )
    return escrow


@transaction.atomic
def admin_mark_paid_out(
    escrow: EscrowTransaction,
    *,
    admin_user,
    payout_reference: str = "",
    note: str = "",
    request=None,
) -> EscrowTransaction:
    """Platform superuser records physical payout of seller_net_amount after buyer release."""
    if not admin_user or not getattr(admin_user, "is_superuser", False):
        raise EscrowPermissionDenied(
            _("Seul l'administrateur de la plateforme peut enregistrer un versement vendeur.")
        )

    escrow = EscrowTransaction.objects.select_for_update().select_related("order").get(pk=escrow.pk)
    if escrow.status != Status.RELEASED:
        raise EscrowInvalidState(
            _("Seuls les fonds déjà libérés par l'acheteur peuvent être marqués comme versés.")
        )

    ref = (payout_reference or "").strip()[:120]
    escrow.status = Status.PAID_OUT
    escrow.paid_out_at = timezone.now()
    escrow.payout_reference = ref
    escrow.save(update_fields=["status", "paid_out_at", "payout_reference"])

    EscrowLedgerEntry.objects.create(
        escrow=escrow,
        event_type=EventType.SELLER_PAYOUT_SENT,
        amount=escrow.seller_net_amount,
        actor_type=ActorType.PLATFORM_ADMIN,
        actor_user=admin_user,
        note=(note or ref or "Versement envoyé au vendeur")[:300],
    )
    audit_record(
        request,
        "séquestre : versement vendeur",
        escrow,
        changes={
            "order_ref": escrow.order.public_ref,
            "seller_net_amount": escrow.seller_net_amount,
            "payout_reference": ref,
        },
        user=admin_user,
    )
    return escrow


@transaction.atomic
def cancel_unfunded_escrow(order: Order, *, user=None, note: str = "") -> None:
    """Cancel an AWAITING_DEPOSIT escrow when its parent order is cancelled."""
    escrow = (
        EscrowTransaction.objects.select_for_update()
        .filter(order=order, status=Status.AWAITING_DEPOSIT)
        .first()
    )
    if escrow is None:
        return
    escrow.status = Status.CANCELLED
    escrow.save(update_fields=["status"])
    EscrowLedgerEntry.objects.create(
        escrow=escrow,
        event_type=EventType.CANCELLED,
        amount=Decimal("0.00"),
        actor_type=ActorType.PLATFORM_ADMIN if user else ActorType.SYSTEM,
        actor_user=user,
        note=(note or "Commande annulée avant dépôt")[:300],
    )

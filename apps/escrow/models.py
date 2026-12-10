import secrets
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils.translation import gettext_lazy as _


class PhoneOTPVerification(models.Model):
    """Short-lived WhatsApp OTP verification record storing ONLY an HMAC-SHA256 hash of the code."""

    phone = models.CharField(_("téléphone"), max_length=10, db_index=True)
    code_hash = models.CharField(max_length=64, editable=False)
    attempts = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField()
    verified_at = models.DateTimeField(null=True, blank=True)
    ip_hash = models.CharField(max_length=64, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [
            models.Index(fields=["phone", "created_at"]),
            models.Index(fields=["ip_hash", "created_at"]),
        ]
        verbose_name = _("vérification OTP WhatsApp")
        verbose_name_plural = _("vérifications OTP WhatsApp")

    def __str__(self):
        return f"OTP {self.masked_phone} ({'vérifié' if self.verified_at else 'en attente'})"

    @property
    def masked_phone(self) -> str:
        p = self.phone
        return f"{p[:2]} •• •• •{p[7]} {p[8:]}" if len(p) == 10 else "••"


def receipt_upload_path(instance, filename: str) -> str:
    """Store buyer payment receipt PDFs under an unguessable filename."""
    return f"escrow/receipts/{instance.order.public_ref}_{secrets.token_hex(8)}.pdf"


class EscrowTransaction(models.Model):
    """Upwork-style escrow holding buyer funds until the buyer explicitly confirms satisfaction."""

    class Status(models.TextChoices):
        AWAITING_DEPOSIT = "awaiting_deposit", _("En attente de paiement")
        FUNDS_HELD = "funds_held", _("Fonds sécurisés")
        RELEASED = "released", _("Libéré au vendeur")
        PAID_OUT = "paid_out", _("Versé au vendeur")
        DISPUTED = "disputed", _("Litige en cours")
        REFUNDED = "refunded", _("Remboursé au client")
        CANCELLED = "cancelled", _("Annulé")

    order = models.OneToOneField(
        "orders.Order",
        on_delete=models.PROTECT,
        related_name="escrow",
        verbose_name=_("commande"),
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="escrow_transactions",
        verbose_name=_("vendeur"),
        db_index=True,
    )
    status = models.CharField(
        _("statut séquestre"),
        max_length=20,
        choices=Status.choices,
        default=Status.AWAITING_DEPOSIT,
        db_index=True,
    )
    gross_amount = models.DecimalField(_("montant total"), max_digits=12, decimal_places=2)
    commission_rate = models.DecimalField(_("taux de commission"), max_digits=5, decimal_places=4)
    platform_fee = models.DecimalField(_("commission plateforme"), max_digits=12, decimal_places=2)
    seller_net_amount = models.DecimalField(_("net vendeur"), max_digits=12, decimal_places=2)
    payment_reference = models.CharField(_("référence de paiement"), max_length=120, blank=True)
    payment_receipt = models.FileField(
        _("reçu de paiement (PDF)"),
        upload_to=receipt_upload_path,
        blank=True,
    )
    payment_receipt_uploaded_at = models.DateTimeField(null=True, blank=True)
    payout_reference = models.CharField(_("référence de versement"), max_length=120, blank=True)
    dispute_reason = models.TextField(_("motif du litige"), blank=True)

    created_at = models.DateTimeField(_("créé le"), auto_now_add=True, db_index=True)
    funded_at = models.DateTimeField(null=True, blank=True)
    buyer_confirmed_at = models.DateTimeField(null=True, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)
    paid_out_at = models.DateTimeField(null=True, blank=True)
    disputed_at = models.DateTimeField(null=True, blank=True)
    refunded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        verbose_name = _("transaction séquestre")
        verbose_name_plural = _("transactions séquestre")
        constraints = [
            models.CheckConstraint(
                condition=Q(gross_amount__gt=0)
                & Q(platform_fee__gte=0)
                & Q(seller_net_amount__gte=0),
                name="escrow_amounts_valid",
            ),
            models.CheckConstraint(
                condition=Q(gross_amount=F("platform_fee") + F("seller_net_amount")),
                name="escrow_gross_equals_fee_plus_net",
            ),
            models.CheckConstraint(
                condition=Q(commission_rate__gte=0) & Q(commission_rate__lt=1),
                name="escrow_commission_rate_range",
            ),
        ]

    def __str__(self):
        return f"Séquestre {self.order.public_ref} ({self.get_status_display()})"

    @property
    def commission_pct(self) -> Decimal:
        return (self.commission_rate * Decimal("100")).quantize(Decimal("0.01"))


class EscrowLedgerEntry(models.Model):
    """Immutable append-only financial journal for every escrow money movement."""

    class EventType(models.TextChoices):
        DEPOSIT_RECEIVED = "deposit_received", _("Dépôt reçu en séquestre")
        BUYER_CONFIRMED_RELEASE = (
            "buyer_confirmed_release",
            _("Libération confirmée par l'acheteur"),
        )
        COMMISSION_DEDUCTED = "commission_deducted", _("Commission plateforme prélevée")
        SELLER_PAYOUT_SENT = "seller_payout_sent", _("Versement envoyé au vendeur")
        DISPUTE_OPENED = "dispute_opened", _("Litige ouvert")
        REFUND_ISSUED = "refund_issued", _("Remboursement effectué")
        CANCELLED = "cancelled", _("Séquestre annulé")

    class ActorType(models.TextChoices):
        BUYER = "buyer", _("Client")
        PLATFORM_ADMIN = "platform_admin", _("Administrateur plateforme")
        SYSTEM = "system", _("Système")

    SINGLETON_EVENTS = (
        EventType.DEPOSIT_RECEIVED,
        EventType.BUYER_CONFIRMED_RELEASE,
        EventType.COMMISSION_DEDUCTED,
        EventType.SELLER_PAYOUT_SENT,
        EventType.REFUND_ISSUED,
    )

    escrow = models.ForeignKey(
        EscrowTransaction,
        on_delete=models.PROTECT,
        related_name="ledger_entries",
        verbose_name=_("séquestre"),
    )
    event_type = models.CharField(
        _("événement"), max_length=32, choices=EventType.choices, db_index=True
    )
    amount = models.DecimalField(_("montant"), max_digits=12, decimal_places=2)
    actor_type = models.CharField(_("acteur"), max_length=20, choices=ActorType.choices)
    actor_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    note = models.CharField(_("note"), max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["created_at", "pk"]
        verbose_name = _("écriture séquestre")
        verbose_name_plural = _("écritures séquestre")
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gte=0), name="escrow_ledger_amount_non_negative"
            ),
            models.UniqueConstraint(
                fields=["escrow", "event_type"],
                condition=Q(
                    event_type__in=[
                        "deposit_received",
                        "buyer_confirmed_release",
                        "commission_deducted",
                        "seller_payout_sent",
                        "refund_issued",
                    ]
                ),
                name="escrow_ledger_no_duplicate_settlement_events",
            ),
        ]

    def __str__(self):
        return f"{self.escrow.order.public_ref} · {self.get_event_type_display()} ({self.amount})"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError("Les écritures du grand livre séquestre sont immuables.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Les écritures du grand livre séquestre ne peuvent pas être supprimées.")


class WhatsAppNotification(models.Model):
    """Audit log of outgoing WhatsApp notifications (never stores raw OTP codes)."""

    class MessageType(models.TextChoices):
        OTP = "otp", _("Code OTP")
        PAYMENT_RECEIVED = "payment_received", _("Paiement reçu")
        ESCROW_RELEASED = "escrow_released", _("Paiement libéré")
        DISPUTE_OPENED = "dispute_opened", _("Litige ouvert")

    class Status(models.TextChoices):
        SENT = "sent", _("Envoyé")
        LOGGED = "logged", _("Journalisé (console)")
        FAILED = "failed", _("Échec")

    phone_masked = models.CharField(_("téléphone masqué"), max_length=30)
    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="whatsapp_notifications",
    )
    message_type = models.CharField(
        _("type"), max_length=24, choices=MessageType.choices, db_index=True
    )
    provider = models.CharField(_("fournisseur"), max_length=24, default="console")
    status = models.CharField(
        _("statut"), max_length=16, choices=Status.choices, default=Status.LOGGED
    )
    preview_body = models.CharField(_("aperçu"), max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        verbose_name = _("notification WhatsApp")
        verbose_name_plural = _("notifications WhatsApp")

    def __str__(self):
        return f"WhatsApp {self.get_message_type_display()} → {self.phone_masked}"

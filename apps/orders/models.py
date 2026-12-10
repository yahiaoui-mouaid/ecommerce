import hashlib
import secrets

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

# No 0/O, 1/I/L: references are read out over the phone.
REF_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


def new_public_ref():
    chars = "".join(secrets.choice(REF_ALPHABET) for _ in range(7))
    return f"{chars[:3]}-{chars[3:]}"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Order(models.Model):
    class Status(models.TextChoices):
        NEW = "new", _("Nouvelle")
        CONFIRMED = "confirmed", _("Confirmée")
        SHIPPED = "shipped", _("Expédiée")
        DELIVERED = "delivered", _("Livrée")
        RETURNED = "returned", _("Retournée")
        CANCELLED = "cancelled", _("Annulée")

    class DeliveryType(models.TextChoices):
        HOME = "home", _("À domicile")
        STOPDESK = "stopdesk", _("Point relais")

    class PaymentMethod(models.TextChoices):
        ESCROW = "escrow", _("Paiement sécurisé (séquestre)")
        COD = "cod", _("Paiement à la livraison")

    OPEN_STATUSES = (Status.NEW, Status.CONFIRMED)

    public_ref = models.CharField(
        "référence", max_length=8, unique=True, default=new_public_ref, editable=False
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders",
        verbose_name="vendeur",
        db_index=True,
    )
    checkout_group = models.UUIDField(null=True, blank=True, db_index=True, editable=False)
    # Only a hash is stored; the raw token lives in the customer's confirmation link.
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    status = models.CharField(
        "statut", max_length=12, choices=Status.choices, default=Status.NEW, db_index=True
    )

    customer_name = models.CharField("client", max_length=120)
    phone = models.CharField("téléphone", max_length=10, db_index=True)
    wilaya = models.ForeignKey("locations.Wilaya", on_delete=models.PROTECT, related_name="orders")
    commune = models.ForeignKey(
        "locations.Commune", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    commune_name = models.CharField("commune", max_length=100)
    address = models.CharField("adresse", max_length=300)
    delivery_type = models.CharField("livraison", max_length=10, choices=DeliveryType.choices)
    payment_method = models.CharField(
        _("mode de paiement"),
        max_length=12,
        choices=PaymentMethod.choices,
        default=PaymentMethod.ESCROW,
        db_index=True,
    )
    phone_verified_at = models.DateTimeField(null=True, blank=True)
    customer_note = models.CharField("remarque du client", max_length=300, blank=True)

    subtotal = models.DecimalField("sous-total", max_digits=12, decimal_places=2)
    discount_total = models.DecimalField("remises", max_digits=12, decimal_places=2, default=0)
    delivery_fee = models.DecimalField("frais de livraison", max_digits=10, decimal_places=2)
    total = models.DecimalField("total à encaisser", max_digits=12, decimal_places=2)

    tracking_number = models.CharField("n° de suivi", max_length=60, blank=True)
    call_attempts = models.PositiveSmallIntegerField("appels sans réponse", default=0)
    cancel_reason = models.CharField("motif d'annulation", max_length=300, blank=True)
    internal_note = models.TextField("note interne", blank=True)
    is_flagged = models.BooleanField("à vérifier", default=False)
    flag_reason = models.CharField("raison", max_length=200, blank=True)

    utm_source = models.CharField(max_length=100, blank=True)
    utm_medium = models.CharField(max_length=100, blank=True)
    utm_campaign = models.CharField(max_length=100, blank=True)
    referrer_domain = models.CharField(max_length=200, blank=True)
    # Keyed hash of the client IP for spam limits; erased after a short period (Phase 5).
    ip_hash = models.CharField(max_length=64, blank=True, db_index=True)

    created_at = models.DateTimeField("reçue le", auto_now_add=True, db_index=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    shipped_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    returned_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    # Set when the customer's personal details were erased (retention rules or on request).
    anonymized_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "commande"
        verbose_name_plural = "commandes"
        permissions = [("export_order", "Exporter les commandes")]
        constraints = [
            models.CheckConstraint(
                condition=Q(total=F("subtotal") + F("delivery_fee")), name="order_total_adds_up"
            ),
            models.CheckConstraint(
                condition=Q(subtotal__gte=0) & Q(delivery_fee__gte=0) & Q(discount_total__gte=0),
                name="order_amounts_not_negative",
            ),
        ]

    def __str__(self):
        return self.public_ref

    def set_token(self) -> str:
        token = secrets.token_urlsafe(32)
        self.token_hash = hash_token(token)
        return token

    def confirmation_url(self, token: str) -> str:
        return reverse("orders:confirmation", args=[token])

    @property
    def is_open(self):
        return self.status in self.OPEN_STATUSES

    @property
    def masked_phone(self):
        p = self.phone
        return f"{p[:2]} •• •• •{p[7]} {p[8:]}" if len(p) == 10 else "••"


class OrderItem(models.Model):
    """A line of an order. Names and prices are copied so later catalog edits never change it."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.PROTECT, related_name="order_items"
    )
    product_name = models.CharField(max_length=200)
    variant_label = models.CharField(max_length=120, blank=True)
    sku = models.CharField(max_length=64)
    unit_price = models.DecimalField("prix unitaire payé", max_digits=12, decimal_places=2)
    unit_regular_price = models.DecimalField(
        "prix unitaire normal", max_digits=12, decimal_places=2
    )
    unit_cost = models.DecimalField(
        "coût unitaire", max_digits=12, decimal_places=2, null=True, blank=True
    )
    quantity = models.PositiveSmallIntegerField("quantité")
    line_total = models.DecimalField("total ligne", max_digits=12, decimal_places=2)

    class Meta:
        ordering = ["pk"]
        verbose_name = "article"
        verbose_name_plural = "articles"
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="item_quantity_positive"),
            models.CheckConstraint(
                condition=Q(line_total=F("unit_price") * F("quantity")),
                name="item_line_total_adds_up",
            ),
        ]

    def __str__(self):
        label = f" · {self.variant_label}" if self.variant_label else ""
        return f"{self.quantity} × {self.product_name}{label}"


class OrderStatusHistory(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="history")
    from_status = models.CharField(max_length=12, choices=Order.Status.choices, blank=True)
    to_status = models.CharField(max_length=12, choices=Order.Status.choices, blank=True)
    note = models.CharField(max_length=300, blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]
        verbose_name = "historique"
        verbose_name_plural = "historique"

    def __str__(self):
        return f"{self.order} {self.from_status or '—'} → {self.to_status or '—'}"

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q, Sum
from django.utils.translation import gettext_lazy as _


class Courier(models.Model):
    """A delivery company (or person) that carries parcels and collects the cash."""

    name = models.CharField(_("nom"), max_length=100, unique=True)
    is_active = models.BooleanField(_("actif"), default=True)
    default_return_fee = models.DecimalField(
        _("frais de retour habituels (DA)"),
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_("Proposé par défaut pour un colis refusé lors d'un versement."),
    )
    notes = models.CharField(_("notes"), max_length=300, blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name = _("livreur")
        verbose_name_plural = _("livreurs")
        permissions = [("view_finances", _("Voir les finances"))]

    def __str__(self):
        return self.name


class CourierSettlement(models.Model):
    """Money handed over by a courier for a batch of parcels (a "versement")."""

    courier = models.ForeignKey(Courier, on_delete=models.PROTECT, related_name="settlements")
    reference = models.CharField(_("référence"), max_length=60, blank=True)
    received_on = models.DateField(_("reçu le"))
    net_received = models.DecimalField(
        _("montant net reçu (DA)"),
        max_digits=12,
        decimal_places=2,
        help_text=_("Ce qui a réellement été reçu (espèces ou virement)."),
    )
    note = models.CharField(_("note"), max_length=300, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_on", "-pk"]
        verbose_name = _("versement")
        verbose_name_plural = _("versements")
        constraints = [
            models.CheckConstraint(
                condition=Q(net_received__gte=0), name="settlement_net_not_negative"
            ),
        ]

    def __str__(self):
        return f"{self.courier} · {self.received_on:%d/%m/%Y}" + (
            f" · {self.reference}" if self.reference else ""
        )

    def totals(self):
        agg = self.lines.aggregate(
            gross=Sum("amount_collected"), fees=Sum(F("delivery_fee") + F("return_fee"))
        )
        gross, fees = agg["gross"] or Decimal(0), agg["fees"] or Decimal(0)
        return {
            "gross": gross,
            "fees": fees,
            "expected_net": gross - fees,
            "gap": self.net_received - (gross - fees),
        }


class SettlementLine(models.Model):
    """One parcel in a settlement. An order can be settled only once."""

    settlement = models.ForeignKey(
        CourierSettlement, on_delete=models.CASCADE, related_name="lines"
    )
    order = models.OneToOneField(
        "orders.Order", on_delete=models.PROTECT, related_name="settlement_line"
    )
    amount_collected = models.DecimalField(_("encaissé (DA)"), max_digits=12, decimal_places=2)
    delivery_fee = models.DecimalField(
        _("frais de livraison (DA)"), max_digits=10, decimal_places=2, default=0
    )
    return_fee = models.DecimalField(
        _("frais de retour (DA)"), max_digits=10, decimal_places=2, default=0
    )

    class Meta:
        ordering = ["pk"]
        verbose_name = _("ligne de versement")
        verbose_name_plural = _("lignes de versement")
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_collected__gte=0)
                & Q(delivery_fee__gte=0)
                & Q(return_fee__gte=0),
                name="settlement_line_amounts_not_negative",
            ),
        ]

    def __str__(self):
        return f"{self.order} · {self.amount_collected}"


class Expense(models.Model):
    class Category(models.TextChoices):
        DELIVERY = "delivery", _("Livraison (hors versements)")
        PACKAGING = "packaging", _("Emballage")
        ADS = "ads", _("Publicité")
        RENT = "rent", _("Loyer et charges")
        SALARIES = "salaries", _("Salaires")
        OTHER = "other", _("Autre")

    spent_on = models.DateField(_("date"))
    category = models.CharField(_("catégorie"), max_length=20, choices=Category.choices)
    amount = models.DecimalField(_("montant (DA)"), max_digits=12, decimal_places=2)
    label = models.CharField(_("libellé"), max_length=150)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-spent_on", "-pk"]
        verbose_name = _("dépense")
        verbose_name_plural = _("dépenses")
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="expense_amount_positive"),
        ]

    def __str__(self):
        return f"{self.spent_on:%d/%m/%Y} · {self.label}"

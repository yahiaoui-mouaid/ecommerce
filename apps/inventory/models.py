from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class StockMovement(models.Model):
    """One change to a variant's stock. Rows are never edited or deleted: this is the ledger."""

    class Reason(models.TextChoices):
        RECEIPT = "receipt", _("Réception")
        ORDER_RESERVED = "order_reserved", _("Réservation (commande)")
        ORDER_RELEASED = "order_released", _("Libération (annulation)")
        ORDER_SHIPPED = "order_shipped", _("Expédition")
        RETURN_RESTOCKED = "return_restocked", _("Retour remis en stock")
        RETURN_DAMAGED = "return_damaged", _("Retour endommagé")
        CORRECTION = "correction", _("Correction d'inventaire")
        LOSS = "loss", _("Perte / casse")

    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.PROTECT, related_name="movements"
    )
    reason = models.CharField(_("motif"), max_length=20, choices=Reason.choices)
    delta_on_hand = models.IntegerField(_("Δ en stock"))
    delta_reserved = models.IntegerField(_("Δ réservé"))
    on_hand_after = models.PositiveIntegerField(_("en stock après"))
    reserved_after = models.PositiveIntegerField(_("réservé après"))
    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="stock_movements",
        verbose_name=_("commande"),
    )
    note = models.CharField(_("note"), max_length=300, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("par"),
    )
    created_at = models.DateTimeField(_("date"), auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        verbose_name = _("mouvement de stock")
        verbose_name_plural = _("mouvements de stock")

    def __str__(self):
        return f"{self.get_reason_display()} {self.variant.sku} ({self.delta_on_hand:+d})"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Un mouvement de stock ne peut pas être modifié.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Un mouvement de stock ne peut pas être supprimé.")

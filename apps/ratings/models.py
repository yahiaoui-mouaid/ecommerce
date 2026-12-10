from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _


class SellerRating(models.Model):
    """Customer rating for a seller linked to a specific order. Stores zero buyer PII."""

    order = models.OneToOneField(
        "orders.Order",
        on_delete=models.CASCADE,
        related_name="rating",
        verbose_name=_("commande"),
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="ratings_received",
        db_index=True,
        verbose_name=_("vendeur"),
    )
    score = models.PositiveSmallIntegerField(_("note"))
    comment = models.CharField(_("commentaire"), max_length=400, blank=True)
    created_at = models.DateTimeField(_("date"), auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        verbose_name = _("évaluation vendeur")
        verbose_name_plural = _("évaluations vendeurs")
        constraints = [
            models.CheckConstraint(
                condition=Q(score__gte=1, score__lte=5),
                name="seller_rating_score_1_to_5",
            ),
        ]

    def __str__(self):
        return f"ID: {self.owner.seller_code} · {self.score}/5 ({self.order.public_ref})"

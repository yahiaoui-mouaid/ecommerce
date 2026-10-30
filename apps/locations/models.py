from django.db import models
from django.db.models import Q
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _


class Wilaya(models.Model):
    """A delivery region. Stored as editable data: the official list has changed before."""

    code = models.PositiveSmallIntegerField(_("code"), unique=True)
    name_fr = models.CharField(_("nom (français)"), max_length=80)
    name_ar = models.CharField(_("nom (arabe)"), max_length=80)
    home_fee = models.DecimalField(
        _("frais à domicile (DA)"), max_digits=10, decimal_places=2, null=True, blank=True
    )
    stopdesk_fee = models.DecimalField(
        _("frais point relais (DA)"), max_digits=10, decimal_places=2, null=True, blank=True
    )
    is_deliverable = models.BooleanField(_("livrable"), default=False)
    estimated_days = models.PositiveSmallIntegerField(
        _("délai estimé (jours)"), null=True, blank=True
    )

    class Meta:
        ordering = ["code"]
        verbose_name = _("wilaya")
        verbose_name_plural = _("wilayas")
        constraints = [
            models.CheckConstraint(
                condition=Q(home_fee__isnull=True) | Q(home_fee__gte=0),
                name="wilaya_home_fee_not_negative",
            ),
            models.CheckConstraint(
                condition=Q(stopdesk_fee__isnull=True) | Q(stopdesk_fee__gte=0),
                name="wilaya_stopdesk_fee_not_negative",
            ),
        ]

    def __str__(self):
        return f"{self.code:02d} — {self.name_fr}"

    @property
    def name(self):
        return self.name_ar if get_language() == "ar" else self.name_fr

    @property
    def is_orderable(self):
        """Customers can pick this wilaya only once it is enabled and has at least one fee."""
        return self.is_deliverable and (self.home_fee is not None or self.stopdesk_fee is not None)


class Commune(models.Model):
    wilaya = models.ForeignKey(Wilaya, on_delete=models.PROTECT, related_name="communes")
    name_fr = models.CharField(_("nom (français)"), max_length=100)
    name_ar = models.CharField(_("nom (arabe)"), max_length=100, blank=True)
    is_active = models.BooleanField(_("active"), default=True)

    class Meta:
        ordering = ["wilaya__code", "name_fr"]
        verbose_name = _("commune")
        verbose_name_plural = _("communes")
        constraints = [
            models.UniqueConstraint(fields=["wilaya", "name_fr"], name="commune_unique_per_wilaya"),
        ]

    def __str__(self):
        return f"{self.name_fr} ({self.wilaya.code:02d})"

    @property
    def name(self):
        return self.name_ar if get_language() == "ar" and self.name_ar else self.name_fr

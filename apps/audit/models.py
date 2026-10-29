from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    """Who did what in the dashboard. Rows are never edited or deleted from the application."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="par",
    )
    actor_name = models.CharField("utilisateur", max_length=150, blank=True)
    action = models.CharField("action", max_length=60, db_index=True)
    object_type = models.CharField("type", max_length=60, blank=True)
    object_id = models.CharField("identifiant", max_length=64, blank=True)
    object_repr = models.CharField("objet", max_length=200, blank=True)
    changes = models.JSONField("détails", default=dict, blank=True)
    ip = models.GenericIPAddressField("adresse IP", null=True, blank=True)
    created_at = models.DateTimeField("date", auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        verbose_name = "entrée du journal"
        verbose_name_plural = "journal d'audit"

    def __str__(self):
        return f"{self.created_at:%d/%m %H:%M} {self.actor_name} {self.action} {self.object_repr}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Le journal d'audit ne peut pas être modifié.")
        super().save(*args, **kwargs)

import secrets
from decimal import Decimal

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.translation import gettext_lazy as _

from .roles import ROLES

# Lowercase alphanumeric excluding ambiguous characters (0/o/1/l/i).
SELLER_CODE_ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"
SELLER_CODE_LENGTH = 5


def generate_seller_code(length: int = SELLER_CODE_LENGTH) -> str:
    return "".join(secrets.choice(SELLER_CODE_ALPHABET) for _ in range(length))


class User(AbstractUser):
    """A marketplace owner or team member. Customers never get accounts."""

    seller_code = models.CharField(
        _("identifiant vendeur"),
        max_length=12,
        unique=True,
        db_index=True,
        editable=False,
    )
    parent_owner = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="team_members",
        verbose_name=_("propriétaire principal"),
    )
    rating_avg = models.DecimalField(
        _("note moyenne"), max_digits=3, decimal_places=2, default=Decimal("0.00")
    )
    rating_count = models.PositiveIntegerField(_("nombre d'avis"), default=0)

    class Meta:
        verbose_name = "gérant"
        verbose_name_plural = "gérants"
        permissions = [
            ("access_dashboard", "Accéder au tableau de bord"),
            ("manage_team", "Gérer l'équipe et les rôles"),
        ]

    def save(self, *args, **kwargs):
        if not self.seller_code:
            for _ in range(20):
                code = generate_seller_code()
                if not type(self).objects.filter(seller_code=code).exists():
                    self.seller_code = code
                    break
            else:
                raise RuntimeError("Impossible de générer un identifiant vendeur unique.")
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = list({*update_fields, "seller_code"})
        super().save(*args, **kwargs)

    @property
    def role(self):
        """The role name, from the first role group the user belongs to."""
        if self.is_superuser:
            return "Propriétaire"
        names = [g.name for g in self.groups.all()]
        return next((r for r in ROLES if r in names), "")

    @property
    def tenant_owner(self):
        """The owning seller account for this user (self for owners, parent_owner for team)."""
        return self.parent_owner or self

    @property
    def tenant_owner_id(self):
        return self.parent_owner_id or self.pk

    @property
    def is_platform_admin(self):
        return bool(self.is_superuser)

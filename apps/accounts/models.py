from django.contrib.auth.models import AbstractUser

from .roles import ROLES


class User(AbstractUser):
    """A shop manager. Customers never get accounts; a manager's role is their group."""

    class Meta:
        verbose_name = "gérant"
        verbose_name_plural = "gérants"
        permissions = [
            ("access_dashboard", "Accéder au tableau de bord"),
            ("manage_team", "Gérer l'équipe et les rôles"),
        ]

    @property
    def role(self):
        """The role name, from the first role group the user belongs to."""
        if self.is_superuser:
            return "Propriétaire"
        names = [g.name for g in self.groups.all()]
        return next((r for r in ROLES if r in names), "")

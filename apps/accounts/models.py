from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """A shop manager. Customers never get accounts; roles come from groups (Phase 3)."""

    class Meta:
        verbose_name = "gérant"
        verbose_name_plural = "gérants"

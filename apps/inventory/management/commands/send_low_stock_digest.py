from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.db.models import Q

from apps.dashboard.templatetags.dashboard import low_stock_variants


class Command(BaseCommand):
    help = "Email managers who handle stock the list of low and out-of-stock variants. Run daily."

    def handle(self, *args, **options):
        if not settings.LOW_STOCK_EMAIL_ENABLED:
            return
        variants = list(low_stock_variants().select_related("product").order_by("avail"))
        if not variants:
            self.stdout.write("Aucun stock bas.")
            return

        perm = Q(user_permissions__codename="view_stockmovement") | Q(
            groups__permissions__codename="view_stockmovement"
        )
        recipients = sorted(
            set(
                get_user_model()
                .objects.filter(is_active=True)
                .exclude(email="")
                .filter(perm | Q(is_superuser=True))
                .values_list("email", flat=True)
            )
        )
        if not recipients:
            self.stdout.write("Aucun destinataire avec une adresse e-mail.")
            return

        lines = [
            f"- {v.sku} · {v} : {'RUPTURE' if v.avail <= 0 else f'{v.avail} disponible(s)'}"
            f" (seuil {v.low_stock_threshold})"
            for v in variants
        ]
        send_mail(
            subject=f"Stock bas : {len(variants)} référence(s)",
            message="Références à réapprovisionner :\n\n" + "\n".join(lines),
            from_email=None,
            recipient_list=recipients,
        )
        self.stdout.write(f"E-mail envoyé à {len(recipients)} destinataire(s).")

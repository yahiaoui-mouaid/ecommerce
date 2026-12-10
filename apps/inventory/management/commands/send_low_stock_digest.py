from collections import defaultdict

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.db.models import Q

from apps.dashboard.templatetags.dashboard import low_stock_variants


class Command(BaseCommand):
    help = "Email each seller's stock managers only their own low and out-of-stock variants."

    def handle(self, *args, **options):
        if not settings.LOW_STOCK_EMAIL_ENABLED:
            return
        variants = list(
            low_stock_variants().select_related("product", "product__owner").order_by("avail")
        )
        if not variants:
            self.stdout.write("Aucun stock bas.")
            return

        by_owner = defaultdict(list)
        for v in variants:
            by_owner[v.product.owner_id].append(v)

        perm = Q(user_permissions__codename="view_stockmovement") | Q(
            groups__permissions__codename="view_stockmovement"
        )
        User = get_user_model()
        sent_total = 0

        for owner_id, owner_variants in by_owner.items():
            tenant_users = Q(pk=owner_id) | Q(parent_owner_id=owner_id)
            recipients = sorted(
                set(
                    User.objects.filter(tenant_users, is_active=True)
                    .exclude(email="")
                    .filter(perm | Q(is_superuser=True))
                    .values_list("email", flat=True)
                )
            )
            if not recipients:
                continue

            lines = [
                f"- {v.sku} · {v} : {'RUPTURE' if v.avail <= 0 else f'{v.avail} disponible(s)'}"
                f" (seuil {v.low_stock_threshold})"
                for v in owner_variants
            ]
            send_mail(
                subject=f"Stock bas : {len(owner_variants)} référence(s)",
                message="Références à réapprovisionner :\n\n" + "\n".join(lines),
                from_email=None,
                recipient_list=recipients,
            )
            sent_total += len(recipients)

        if sent_total == 0:
            self.stdout.write("Aucun destinataire avec une adresse e-mail.")
        else:
            self.stdout.write(f"E-mail envoyé à {sent_total} destinataire(s).")

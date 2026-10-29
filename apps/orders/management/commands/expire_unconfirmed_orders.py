from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.orders.services import expire_unconfirmed


class Command(BaseCommand):
    help = (
        "Cancel orders still unconfirmed after ORDER_UNCONFIRMED_EXPIRY_HOURS and release their "
        "stock. Run hourly from cron."
    )

    def handle(self, *args, **options):
        hours = settings.ORDER_UNCONFIRMED_EXPIRY_HOURS
        count = expire_unconfirmed(older_than=timedelta(hours=hours))
        self.stdout.write(f"{count} commande(s) expirée(s) (> {hours} h sans confirmation).")

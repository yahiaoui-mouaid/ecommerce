from django.core.management.base import BaseCommand, CommandError

from apps.audit.services import record
from apps.orders import privacy
from apps.orders.forms import normalize_phone
from apps.orders.models import Order


class Command(BaseCommand):
    help = (
        "Handle a customer's request about their data, identified by phone number. Without "
        "--erase, lists what we hold (right of access). With --erase, anonymizes their closed "
        "orders (right to erasure). Open orders are kept until they are delivered or cancelled."
    )

    def add_arguments(self, parser):
        parser.add_argument("phone")
        parser.add_argument("--erase", action="store_true")

    def handle(self, *args, phone, erase=False, **options):
        normalized = normalize_phone(phone)
        if not normalized:
            raise CommandError("Numéro de téléphone invalide.")
        orders = Order.objects.filter(phone=normalized).select_related("wilaya")
        if not orders.exists():
            self.stdout.write("Aucune donnée pour ce numéro.")
            return

        for o in orders.prefetch_related("items"):
            items = ", ".join(f"{i.quantity} × {i.product_name}" for i in o.items.all())
            self.stdout.write(
                f"{o.public_ref} · {o.created_at:%d/%m/%Y} · {o.get_status_display()} · "
                f"{o.customer_name} · {o.wilaya}, {o.commune_name}, {o.address} · {items}"
            )

        if erase:
            open_refs = list(
                orders.filter(status__in=Order.OPEN_STATUSES).values_list("public_ref", flat=True)
            )
            done = privacy.anonymize(orders)
            record(None, "données client effacées sur demande", changes={"commandes": done})
            self.stdout.write(self.style.SUCCESS(f"{done} commande(s) anonymisée(s)."))
            if open_refs:
                self.stdout.write(
                    "Commandes en cours conservées (à annuler ou livrer d'abord) : "
                    + ", ".join(open_refs)
                )

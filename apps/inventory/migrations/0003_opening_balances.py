"""Record stock entered before the ledger existed (Phase 1) as opening-balance movements."""

from django.db import migrations


def opening_balances(apps, schema_editor):
    ProductVariant = apps.get_model("catalog", "ProductVariant")
    StockMovement = apps.get_model("inventory", "StockMovement")
    for variant in ProductVariant.objects.filter(qty_on_hand__gt=0, movements__isnull=True):
        StockMovement.objects.create(
            variant=variant,
            reason="correction",
            delta_on_hand=variant.qty_on_hand,
            delta_reserved=0,
            on_hand_after=variant.qty_on_hand,
            reserved_after=variant.qty_reserved,
            note="Stock initial (avant le registre)",
        )


class Migration(migrations.Migration):
    dependencies = [
        ("inventory", "0002_initial"),
        ("catalog", "0001_initial"),
    ]

    operations = [migrations.RunPython(opening_balances, migrations.RunPython.noop)]

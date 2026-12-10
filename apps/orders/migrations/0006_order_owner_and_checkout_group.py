import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def backfill_order_owners(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    Order = apps.get_model("orders", "Order")
    OrderItem = apps.get_model("orders", "OrderItem")

    fallback = None
    for order in Order.objects.filter(owner__isnull=True):
        item = (
            OrderItem.objects.filter(order=order)
            .select_related("variant__product")
            .order_by("pk")
            .first()
        )
        if item is not None:
            order.owner_id = item.variant.product.owner_id
        else:
            if fallback is None:
                fallback = (
                    User.objects.filter(is_superuser=True).order_by("pk").first()
                    or User.objects.order_by("pk").first()
                )
            if fallback is None:
                continue
            order.owner_id = fallback.pk
        order.save(update_fields=["owner"])


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_user_marketplace_fields"),
        ("catalog", "0004_product_owner_and_variant_sku_scope"),
        ("orders", "0005_remove_finance_and_analytics"),
    ]

    operations = [
        migrations.AddField(
            model_name="order",
            name="checkout_group",
            field=models.UUIDField(blank=True, db_index=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name="order",
            name="owner",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="orders",
                to=settings.AUTH_USER_MODEL,
                verbose_name="vendeur",
            ),
        ),
        migrations.RunPython(backfill_order_owners, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="order",
            name="owner",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="orders",
                to=settings.AUTH_USER_MODEL,
                verbose_name="vendeur",
            ),
        ),
    ]

import secrets

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

SELLER_CODE_ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"


def backfill_catalog_owners(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    Product = apps.get_model("catalog", "Product")
    ProductVariant = apps.get_model("catalog", "ProductVariant")

    if Product.objects.filter(owner__isnull=True).exists():
        owner = (
            User.objects.filter(is_superuser=True).order_by("pk").first()
            or User.objects.order_by("pk").first()
        )
        if owner is None:
            code = "".join(secrets.choice(SELLER_CODE_ALPHABET) for _ in range(5))
            owner = User.objects.create(
                username="system_owner",
                is_active=False,
                seller_code=code,
            )
        Product.objects.filter(owner__isnull=True).update(owner=owner)

    for variant in ProductVariant.objects.filter(owner__isnull=True).select_related("product"):
        variant.owner_id = variant.product.owner_id
        variant.save(update_fields=["owner"])


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_user_marketplace_fields"),
        ("catalog", "0003_category_description_label"),
    ]

    operations = [
        migrations.AddField(
            model_name="product",
            name="owner",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="products",
                to=settings.AUTH_USER_MODEL,
                verbose_name="vendeur",
            ),
        ),
        migrations.AddField(
            model_name="productvariant",
            name="owner",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="variants",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name="productvariant",
            name="sku",
            field=models.CharField(
                db_index=True, max_length=64, verbose_name="référence (SKU)"
            ),
        ),
        migrations.RunPython(backfill_catalog_owners, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="product",
            name="owner",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="products",
                to=settings.AUTH_USER_MODEL,
                verbose_name="vendeur",
            ),
        ),
        migrations.AlterField(
            model_name="productvariant",
            name="owner",
            field=models.ForeignKey(
                editable=False,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="variants",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddConstraint(
            model_name="productvariant",
            constraint=models.UniqueConstraint(
                fields=("owner", "sku"), name="variant_unique_sku_per_owner"
            ),
        ),
    ]

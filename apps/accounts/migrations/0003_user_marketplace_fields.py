from decimal import Decimal
import secrets

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

SELLER_CODE_ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"


def backfill_seller_codes(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    existing = set(
        User.objects.exclude(seller_code__isnull=True)
        .exclude(seller_code="")
        .values_list("seller_code", flat=True)
    )
    for user in User.objects.filter(models.Q(seller_code__isnull=True) | models.Q(seller_code="")):
        while True:
            code = "".join(secrets.choice(SELLER_CODE_ALPHABET) for _ in range(5))
            if code not in existing:
                existing.add(code)
                user.seller_code = code
                user.save(update_fields=["seller_code"])
                break


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0002_alter_user_options"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="parent_owner",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="team_members",
                to=settings.AUTH_USER_MODEL,
                verbose_name="propriétaire principal",
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="rating_avg",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0.00"),
                max_digits=3,
                verbose_name="note moyenne",
            ),
        ),
        migrations.AddField(
            model_name="user",
            name="rating_count",
            field=models.PositiveIntegerField(default=0, verbose_name="nombre d'avis"),
        ),
        migrations.AddField(
            model_name="user",
            name="seller_code",
            field=models.CharField(
                blank=True,
                editable=False,
                max_length=12,
                null=True,
                verbose_name="identifiant vendeur",
            ),
        ),
        migrations.RunPython(backfill_seller_codes, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="user",
            name="seller_code",
            field=models.CharField(
                db_index=True,
                editable=False,
                max_length=12,
                unique=True,
                verbose_name="identifiant vendeur",
            ),
        ),
    ]

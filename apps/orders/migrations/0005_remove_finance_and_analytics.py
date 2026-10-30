# The finance (couriers, settlements, expenses) and analytics (visit statistics) sections were
# removed. Drop their tables and records on databases that still have them; on a new
# database nothing exists and every statement is a no-op.

from django.db import migrations

DROP = """
ALTER TABLE orders_order DROP COLUMN IF EXISTS courier_id;
DROP TABLE IF EXISTS finance_settlementline, finance_couriersettlement, finance_expense,
    finance_courier CASCADE;
DROP TABLE IF EXISTS analytics_analyticsevent, analytics_dailysitestats,
    analytics_dailyproductstats, analytics_dailysearchstats CASCADE;
DELETE FROM django_migrations WHERE app IN ('finance', 'analytics');
"""


def delete_content_types(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    # Cascades to their permissions and to the groups' links to them.
    ContentType.objects.filter(app_label__in=["finance", "analytics"]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("orders", "0004_order_anonymized_at"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunSQL(DROP, migrations.RunSQL.noop),
        migrations.RunPython(delete_content_types, migrations.RunPython.noop),
    ]

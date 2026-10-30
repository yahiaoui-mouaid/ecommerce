# Originally added Order.courier (a link to the finance app, since removed). Kept as an empty
# step so databases that already applied it stay consistent; 0005 drops the column.

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("orders", "0002_alter_order_options"),
    ]

    operations = []

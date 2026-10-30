# The 1,541 communes of the 58 wilayas, in French and Arabic, from data/communes.csv
# (source: github.com/othmanus/algeria-cities). Communes already present are updated, none
# are deleted, so running it on a database with hand-imported communes is safe.

import csv
from pathlib import Path

from django.db import migrations

CSV_PATH = Path(__file__).resolve().parent.parent / "data" / "communes.csv"


def load_communes(apps, schema_editor):
    Wilaya = apps.get_model("locations", "Wilaya")
    Commune = apps.get_model("locations", "Commune")
    wilayas = {w.code: w for w in Wilaya.objects.all()}
    with CSV_PATH.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            wilaya = wilayas.get(int(row["wilaya_code"]))
            if wilaya is None:
                continue
            Commune.objects.update_or_create(
                wilaya=wilaya, name_fr=row["name_fr"], defaults={"name_ar": row["name_ar"]}
            )


class Migration(migrations.Migration):
    dependencies = [
        ("locations", "0002_seed_wilayas"),
    ]

    operations = [
        migrations.RunPython(load_communes, migrations.RunPython.noop),
    ]

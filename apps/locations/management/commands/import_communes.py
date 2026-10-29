import csv
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.locations.models import Commune, Wilaya

REQUIRED_COLUMNS = {"wilaya_code", "name_fr", "name_ar"}


class Command(BaseCommand):
    help = (
        "Import communes from a UTF-8 CSV with columns wilaya_code,name_fr,name_ar. "
        "Safe to run again: existing communes are updated, none are deleted."
    )

    def add_arguments(self, parser):
        parser.add_argument("csv_path", type=Path)

    def handle(self, *args, csv_path, **options):
        if not csv_path.is_file():
            raise CommandError(f"Fichier introuvable : {csv_path}")

        wilayas = {w.code: w for w in Wilaya.objects.all()}
        created = updated = 0

        with csv_path.open(encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
            if missing:
                raise CommandError(f"Colonnes manquantes : {', '.join(sorted(missing))}")

            # All or nothing: a bad row leaves the database unchanged.
            with transaction.atomic():
                for line, row in enumerate(reader, start=2):
                    try:
                        wilaya = wilayas[int(row["wilaya_code"])]
                    except (KeyError, ValueError):
                        raise CommandError(
                            f"Ligne {line} : wilaya inconnue « {row['wilaya_code']} »"
                        ) from None
                    name_fr = row["name_fr"].strip()
                    if not name_fr:
                        raise CommandError(f"Ligne {line} : nom français vide")
                    _, was_created = Commune.objects.update_or_create(
                        wilaya=wilaya,
                        name_fr=name_fr,
                        defaults={"name_ar": row["name_ar"].strip()},
                    )
                    created += was_created
                    updated += not was_created

        self.stdout.write(self.style.SUCCESS(f"{created} communes créées, {updated} mises à jour."))

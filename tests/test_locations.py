from decimal import Decimal

import pytest
from django.core.management import CommandError, call_command
from django.utils import translation

from apps.locations.models import Commune, Wilaya

pytestmark = pytest.mark.django_db


def test_all_58_wilayas_are_seeded_and_not_yet_deliverable():
    assert list(Wilaya.objects.values_list("code", flat=True)) == list(range(1, 59))
    assert not Wilaya.objects.filter(is_deliverable=True).exists()


def test_wilaya_name_follows_the_active_language():
    alger = Wilaya.objects.get(code=16)
    with translation.override("ar"):
        assert alger.name == "الجزائر"
    with translation.override("fr"):
        assert alger.name == "Alger"


def test_wilaya_is_orderable_only_when_enabled_with_a_fee():
    oran = Wilaya.objects.get(code=31)
    assert not oran.is_orderable
    oran.is_deliverable = True
    assert not oran.is_orderable
    oran.stopdesk_fee = Decimal("450")
    assert oran.is_orderable


def write_csv(tmp_path, rows):
    path = tmp_path / "communes.csv"
    path.write_text("wilaya_code,name_fr,name_ar\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return path


def test_all_communes_are_loaded_in_both_languages():
    assert Commune.objects.count() == 1541
    assert not Wilaya.objects.filter(communes__isnull=True).exists()
    assert not Commune.objects.filter(name_ar="").exists()
    assert Commune.objects.get(wilaya__code=16, name_fr="Kouba").name_ar == "القبة"
    assert Commune.objects.filter(wilaya__code=58).count() == 3  # El Meniaa, a newer wilaya


def test_import_communes_creates_then_updates(tmp_path):
    before = Commune.objects.count()
    path = write_csv(tmp_path, ["16,Nouvelle Ville,", "16,Kouba,القبة الجديدة"])
    call_command("import_communes", path)
    assert Commune.objects.count() == before + 1
    assert Commune.objects.get(wilaya__code=16, name_fr="Kouba").name_ar == "القبة الجديدة"

    path = write_csv(tmp_path, ["16,Nouvelle Ville,مدينة جديدة"])
    call_command("import_communes", path)
    assert Commune.objects.get(name_fr="Nouvelle Ville").name_ar == "مدينة جديدة"
    assert Commune.objects.count() == before + 1


def test_import_communes_rejects_unknown_wilaya_and_saves_nothing(tmp_path):
    before = Commune.objects.count()
    path = write_csv(tmp_path, ["16,Nouvelle Ville,", "99,Nulle part,"])
    with pytest.raises(CommandError, match="Ligne 3"):
        call_command("import_communes", path)
    assert Commune.objects.count() == before

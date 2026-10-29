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


def test_import_communes_creates_then_updates(tmp_path):
    path = write_csv(tmp_path, ["16,Bab Ezzouar,", "16,Hydra,حيدرة"])
    call_command("import_communes", path)
    assert Commune.objects.filter(wilaya__code=16).count() == 2

    path = write_csv(tmp_path, ["16,Bab Ezzouar,باب الزوار"])
    call_command("import_communes", path)
    assert Commune.objects.get(name_fr="Bab Ezzouar").name_ar == "باب الزوار"
    assert Commune.objects.count() == 2


def test_import_communes_rejects_unknown_wilaya_and_saves_nothing(tmp_path):
    path = write_csv(tmp_path, ["16,Kouba,القبة", "99,Nulle part,"])
    with pytest.raises(CommandError, match="Ligne 3"):
        call_command("import_communes", path)
    assert not Commune.objects.exists()

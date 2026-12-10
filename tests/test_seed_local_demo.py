import re
from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.files.storage import default_storage
from django.core.management import CommandError, call_command

from apps.accounts.roles import MANAGER, ORDER_AGENT, OWNER
from apps.catalog import images
from apps.catalog.models import Product, ProductImage, ProductVariant
from apps.escrow.models import EscrowTransaction, WhatsAppNotification
from apps.inventory.models import StockMovement
from apps.locations.models import Wilaya
from apps.orders.models import Order
from apps.ratings.models import SellerRating
from apps.ratings.services import ranked_sellers_queryset

pytestmark = pytest.mark.django_db
User = get_user_model()


def test_seed_local_demo_refuses_when_debug_is_false(settings):
    settings.DEBUG = False
    with pytest.raises(CommandError, match="DEBUG=True"):
        call_command("seed_local_demo")
    with pytest.raises(CommandError, match="DEBUG=True"):
        call_command("seed_local_demo", "--reset")
    assert not Product.objects.exists()
    assert not Order.objects.exists()


def test_seed_local_demo_populates_all_entities_and_is_idempotent(
    client, settings, django_capture_on_commit_callbacks
):
    settings.DEBUG = True
    out = StringIO()
    with django_capture_on_commit_callbacks(execute=True):
        call_command("seed_local_demo", stdout=out)
    output = out.getvalue()

    # Wilayas
    assert Wilaya.objects.filter(is_deliverable=True).count() >= 10

    # Users, roles, team scoping, seller codes
    admin = User.objects.get(username="admin")
    assert admin.is_superuser
    owners = {f"owner{i}": User.objects.get(username=f"owner{i}") for i in range(1, 5)}
    for u in owners.values():
        assert u.role == OWNER
        assert len(u.seller_code) >= 5
    manager1 = User.objects.get(username="manager1")
    agent1 = User.objects.get(username="agent1")
    assert manager1.role == MANAGER and manager1.parent_owner == owners["owner1"]
    assert agent1.role == ORDER_AGENT and agent1.parent_owner == owners["owner1"]

    # Products, duplicate listings across owners, statuses, stock states, WebP images
    assert Product.objects.count() == 15
    assert Product.objects.filter(status=Product.Status.DRAFT).count() >= 1
    assert Product.objects.filter(status=Product.Status.ARCHIVED).count() >= 1

    iphones = list(Product.objects.filter(name="iPhone 17 White").select_related("owner"))
    assert len(iphones) == 3
    assert len({p.owner_id for p in iphones}) == 3
    assert {p.variants.order_by("position").first().sku for p in iphones} == {"IPH17-WHT-256"}

    # Normal, low-stock, and out-of-stock variants all exist; stock ledger matches.
    variants = list(ProductVariant.objects.all())
    assert any(v.available > v.low_stock_threshold for v in variants)
    assert any(0 < v.available <= v.low_stock_threshold for v in variants)
    assert any(v.available == 0 for v in variants)
    assert StockMovement.objects.filter(reason=StockMovement.Reason.RECEIPT).exists()
    first_photo = ProductImage.objects.first()
    assert first_photo is not None
    assert default_storage.exists(images.path_for(first_photo.key, 640))

    # Orders cover every single status, failed call, flagged duplicate phone, and both return types
    statuses = set(Order.objects.values_list("status", flat=True))
    assert statuses == set(Order.Status.values)
    assert Order.objects.filter(status=Order.Status.NEW, call_attempts__gt=0).exists()
    assert Order.objects.filter(status=Order.Status.NEW, is_flagged=True).exists()
    assert Order.objects.filter(status=Order.Status.SHIPPED).exclude(tracking_number="").exists()
    assert StockMovement.objects.filter(reason=StockMovement.Reason.RETURN_RESTOCKED).exists()
    assert StockMovement.objects.filter(reason=StockMovement.Reason.RETURN_DAMAGED).exists()

    # Escrow transactions cover awaiting_deposit, funds_held, released, paid_out, disputed, cancelled
    escrow_statuses = set(EscrowTransaction.objects.values_list("status", flat=True))
    assert {
        EscrowTransaction.Status.AWAITING_DEPOSIT,
        EscrowTransaction.Status.FUNDS_HELD,
        EscrowTransaction.Status.RELEASED,
        EscrowTransaction.Status.PAID_OUT,
        EscrowTransaction.Status.DISPUTED,
        EscrowTransaction.Status.CANCELLED,
    } <= escrow_statuses
    assert WhatsAppNotification.objects.exists()

    # Ratings & leaderboard ranking (owner1 #1 > owner2 #2 > owner3 #3; owner4 unrated)
    assert SellerRating.objects.count() == 9
    ranked_codes = [row["seller_code"] for row in ranked_sellers_queryset()]
    assert ranked_codes == [
        owners["owner1"].seller_code,
        owners["owner2"].seller_code,
        owners["owner3"].seller_code,
    ]
    owners["owner4"].refresh_from_db()
    assert owners["owner4"].rating_count == 0

    # Printed sample confirmation & rating URLs work live (both locked and delivered unrated)
    assert "évaluation verrouillée avant livraison" in output
    assert "prête à évaluer" in output
    confirm_paths = re.findall(r"http://127\.0\.0\.1:8000(/commande/[^\s/]+/)", output)
    rate_paths = re.findall(r"http://127\.0\.0\.1:8000(/commande/[^\s/]+/evaluer/)", output)
    assert len(confirm_paths) >= 3 and len(rate_paths) >= 3
    for path in [*confirm_paths, *rate_paths]:
        assert client.get(path).status_code == 200, path

    # Running a second time is completely idempotent
    snapshot = (
        User.objects.count(),
        Product.objects.count(),
        ProductVariant.objects.count(),
        ProductImage.objects.count(),
        Order.objects.count(),
        SellerRating.objects.count(),
        StockMovement.objects.count(),
    )
    call_command("seed_local_demo", stdout=StringIO())
    after = (
        User.objects.count(),
        Product.objects.count(),
        ProductVariant.objects.count(),
        ProductImage.objects.count(),
        Order.objects.count(),
        SellerRating.objects.count(),
        StockMovement.objects.count(),
    )
    assert after == snapshot


def test_seed_local_demo_reset_rebuilds_cleanly(settings, django_capture_on_commit_callbacks):
    settings.DEBUG = True
    call_command("seed_local_demo", stdout=StringIO())
    first_order_refs = set(Order.objects.values_list("public_ref", flat=True))
    first_photo_keys = list(ProductImage.objects.values_list("key", flat=True))

    with django_capture_on_commit_callbacks(execute=True):
        call_command("seed_local_demo", "--reset", stdout=StringIO())

    second_order_refs = set(Order.objects.values_list("public_ref", flat=True))
    assert len(second_order_refs) == len(first_order_refs) == 18
    assert second_order_refs != first_order_refs
    assert Product.objects.count() == 15
    assert SellerRating.objects.count() == 9
    # Old image files were cleaned up on commit during reset.
    assert not default_storage.exists(images.path_for(first_photo_keys[0], 640))


def test_seed_local_demo_loads_demo_photos_and_falls_back_when_missing(
    settings, tmp_path, monkeypatch
):
    from PIL import Image

    from apps.core.management.commands import seed_local_demo as cmd_mod

    settings.DEBUG = True
    # Provide one custom non-square JPEG photo and one corrupt file; leave others missing.
    photos_dir = tmp_path / "demo_photos"
    photos_dir.mkdir()
    img = Image.new("RGB", (600, 300), "#112233")
    img.save(photos_dir / "iphone-17-white.jpg", "JPEG")
    (photos_dir / "galaxy-s26-ultra.jpg").write_bytes(b"not-a-valid-image")

    monkeypatch.setattr(cmd_mod, "DEMO_PHOTOS_DIR", photos_dir)
    out = StringIO()
    call_command("seed_local_demo", stdout=out)

    iphone_img = ProductImage.objects.get(product__slug="iphone-17-white")
    galaxy_img = ProductImage.objects.get(product__slug="galaxy-s26-ultra")
    # Real photo preserved its 2:1 aspect ratio (600x300); invalid file fell back to 1200x1200.
    assert (iphone_img.width, iphone_img.height) == (600, 300)
    assert (galaxy_img.width, galaxy_img.height) == (1200, 1200)
    assert "1 depuis demo_photos/" in out.getvalue()

import io
import re

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from apps.catalog import images
from apps.catalog.admin import ProductImageForm
from apps.catalog.models import ProductImage

from .conftest import image_upload

pytestmark = pytest.mark.django_db


def gps_exif():
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # Make
    exif[0x8825] = {1: "N", 2: (36.0, 45.0, 0.0)}  # GPSInfo
    return exif.tobytes()


def test_ingest_stores_webp_at_every_width_without_metadata():
    key, width, height = images.ingest(image_upload(size=(2000, 1500), exif=gps_exif()))
    assert (width, height) == (1600, 1200)
    for w in images.WIDTHS:
        with default_storage.open(images.path_for(key, w)) as fh:
            stored = Image.open(fh)
            assert stored.format == "WEBP"
            assert stored.width == w
            assert not stored.getexif()
            assert "exif" not in stored.info and "icc_profile" not in stored.info


def test_small_images_are_not_upscaled():
    _, width, height = images.ingest(image_upload(size=(500, 400)))
    assert (width, height) == (500, 400)


def test_png_with_transparency_is_kept():
    img = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    key, *_ = images.ingest(SimpleUploadedFile("a.png", buf.getvalue()))
    with default_storage.open(images.path_for(key, 320)) as fh:
        assert Image.open(fh).mode == "RGBA"


@pytest.mark.parametrize(
    "upload, message",
    [
        (SimpleUploadedFile("x.jpg", b"<?php echo 1; ?>"), "pas une image"),
        (
            SimpleUploadedFile("x.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>'),
            "pas une image",
        ),
        (image_upload("GIF", name="x.gif"), "Format non accepté"),
        (image_upload(size=(100, 100)), "trop petite"),
    ],
)
def test_bad_uploads_are_rejected(upload, message):
    with pytest.raises(ValidationError, match=message):
        images.validate_upload(upload)


def test_oversized_file_is_rejected():
    upload = image_upload()
    upload.size = images.MAX_UPLOAD_BYTES + 1
    with pytest.raises(ValidationError, match="trop lourde"):
        images.validate_upload(upload)


def test_admin_form_processes_upload_and_replacement_deletes_old_files(
    make_product, django_capture_on_commit_callbacks
):
    product = make_product()
    form = ProductImageForm(data={"position": 0, "alt_text": ""}, files={"upload": image_upload()})
    form.instance.product = product
    assert form.is_valid(), form.errors
    photo = form.save()
    old_key = photo.key
    assert default_storage.exists(images.path_for(old_key, 640))

    form = ProductImageForm(
        data={"position": 0, "alt_text": ""}, files={"upload": image_upload()}, instance=photo
    )
    assert form.is_valid(), form.errors
    with django_capture_on_commit_callbacks(execute=True):
        photo = form.save()
    assert photo.key != old_key
    assert not default_storage.exists(images.path_for(old_key, 640))


def test_deleting_a_photo_removes_its_files(make_product, django_capture_on_commit_callbacks):
    key, w, h = images.ingest(image_upload())
    photo = ProductImage.objects.create(product=make_product(), key=key, width=w, height=h)
    with django_capture_on_commit_callbacks(execute=True):
        photo.delete()
    assert not default_storage.exists(images.path_for(key, 320))


def test_admin_product_page_has_no_inline_scripts(client, make_product):
    admin = get_user_model().objects.create_superuser("admin", password="x" * 20)
    client.force_login(admin)
    from django.conf import settings

    html = client.get(f"/{settings.ADMIN_URL}catalog/product/{make_product().pk}/change/").content
    html = html.decode()
    assert "Variantes" in html or "variante" in html
    inline = re.findall(r"<script(?![^>]*\bsrc=)(?![^>]*application/json)[^>]*>", html)
    assert inline == []

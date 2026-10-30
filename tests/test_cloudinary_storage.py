from unittest import mock

import cloudinary

from apps.core.storage import CloudinaryStorage


def make_storage():
    cloudinary.config(cloud_name="demo-cloud", api_key="1", api_secret="x")
    return CloudinaryStorage()


def test_url_is_https_on_the_cdn_without_transformation():
    url = make_storage().url("products/abc/640.webp")
    assert (
        url
        == "https://res.cloudinary.com/demo-cloud/image/upload/v1/boutique/products/abc/640.webp"
    )


def test_save_uploads_the_file_unchanged_under_its_name():
    from django.core.files.base import ContentFile

    with mock.patch("cloudinary.uploader.upload") as upload:
        name = make_storage().save("products/abc/320.webp", ContentFile(b"webp-bytes"))
    assert name == "products/abc/320.webp"
    assert upload.call_args.args[0] == ("320.webp", b"webp-bytes")
    kwargs = upload.call_args.kwargs
    assert kwargs["public_id"] == "boutique/products/abc/320"
    assert kwargs["overwrite"] is False


def test_delete_destroys_the_image():
    with mock.patch("cloudinary.uploader.destroy") as destroy:
        make_storage().delete("products/abc/320.webp")
    destroy.assert_called_once_with(
        "boutique/products/abc/320", resource_type="image", invalidate=True
    )


def test_the_file_really_reaches_the_request():
    """Cloudinary drops falsy files; a nameless ContentFile is falsy. Check the real encoding."""
    from cloudinary.utils import handle_file_parameter
    from django.core.files.base import ContentFile

    with mock.patch("cloudinary.uploader.call_cacheable_api") as call_api:
        make_storage().save("products/abc/320.webp", ContentFile(b"webp-bytes"))
    file = call_api.call_args.kwargs["file"]
    assert handle_file_parameter(file, None) == ("320.webp", b"webp-bytes")

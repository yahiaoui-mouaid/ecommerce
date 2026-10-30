"""Product photo pipeline.

Every upload is opened with Pillow, checked, rotated upright, stripped of all metadata
(EXIF, GPS, ICC) by re-encoding, and saved as WebP at a few fixed widths under a random
name. The original file is never stored or served.
"""

import io
import uuid

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.utils.translation import gettext as _
from PIL import Image, ImageOps, UnidentifiedImageError

WIDTHS = (320, 640, 1024, 1600)
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 40_000_000  # ~ 8000 x 5000
MIN_SIDE = 200
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
WEBP_QUALITY = 82


def path_for(key, width) -> str:
    return f"products/{key}/{width}.webp"


def url_for(key, width) -> str:
    return default_storage.url(path_for(key, width))


def srcset_for(key) -> str:
    return ", ".join(f"{url_for(key, w)} {w}w" for w in WIDTHS)


def validate_upload(upload) -> None:
    """Reject files that are too big or are not a real JPEG/PNG/WebP image."""
    if upload.size > MAX_UPLOAD_BYTES:
        raise ValidationError(_("Image trop lourde (8 Mo maximum)."))
    with _open(upload) as img:
        if img.format not in ALLOWED_FORMATS:
            raise ValidationError(_("Format non accepté. Utilisez JPEG, PNG ou WebP."))
        if img.width * img.height > MAX_PIXELS:
            raise ValidationError(_("Image trop grande (40 mégapixels maximum)."))
        if min(img.size) < MIN_SIDE:
            raise ValidationError(
                _("Image trop petite (%(n)s px minimum par côté).") % {"n": MIN_SIDE}
            )


def ingest(upload) -> tuple[uuid.UUID, int, int]:
    """Validate and store an upload. Returns (key, width, height) of the largest stored size."""
    validate_upload(upload)
    key = uuid.uuid4()
    with _open(upload) as img:
        img.load()
        img = ImageOps.exif_transpose(img)
        img = img.convert("RGBA" if _has_alpha(img) else "RGB")
        largest = None
        for width in WIDTHS:
            copy = img.copy()
            copy.thumbnail((width, width * 4), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            # No exif/icc_profile arguments: nothing from the original metadata is written.
            copy.save(buf, "WEBP", quality=WEBP_QUALITY, method=4)
            default_storage.save(path_for(key, width), ContentFile(buf.getvalue()))
            largest = copy.size
    return key, *largest


def delete(key) -> None:
    for width in WIDTHS:
        default_storage.delete(path_for(key, width))


def _open(upload):
    upload.seek(0)
    try:
        img = Image.open(upload)
        img.verify()  # detects truncated or malformed files
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError):
        raise ValidationError(_("Ce fichier n'est pas une image valide.")) from None
    upload.seek(0)
    return Image.open(upload)  # verify() leaves the image unusable; reopen


def _has_alpha(img) -> bool:
    return img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)

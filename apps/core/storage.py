"""Product photos on Cloudinary, for hosts without a persistent disk (Render, Fly, …).

The photo pipeline already strips metadata and writes WebP files under random names; this
storage uploads those files unchanged and serves them from Cloudinary's CDN without any
transformation. Configured by the CLOUDINARY_URL environment variable.
"""

from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class CloudinaryStorage(Storage):
    def __init__(self, folder="boutique"):
        import cloudinary  # imported here so dev and tests don't need the package configured

        cloudinary.config(secure=True)
        self.folder = folder.strip("/")

    def _public_id(self, name):
        stem = name.rsplit(".", 1)[0] if "." in name.rsplit("/", 1)[-1] else name
        return f"{self.folder}/{stem}"

    def _format(self, name):
        return name.rsplit(".", 1)[-1] if "." in name.rsplit("/", 1)[-1] else None

    def _save(self, name, content):
        import cloudinary.uploader

        content.seek(0)
        # Sent as (filename, bytes): Cloudinary skips a Django File without a name as "empty".
        cloudinary.uploader.upload(
            (name.rsplit("/", 1)[-1], content.read()),
            public_id=self._public_id(name),
            resource_type="image",
            overwrite=False,
            invalidate=True,
        )
        return name

    def delete(self, name):
        import cloudinary.uploader

        cloudinary.uploader.destroy(self._public_id(name), resource_type="image", invalidate=True)

    def exists(self, name):
        # Names are random UUIDs: never reused, so no need for a network call.
        return False

    def url(self, name):
        from cloudinary.utils import cloudinary_url

        url, _options = cloudinary_url(
            self._public_id(name), format=self._format(name), resource_type="image", secure=True
        )
        return url

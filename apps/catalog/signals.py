from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from . import images
from .models import ProductImage


@receiver(post_delete, sender=ProductImage)
def delete_image_files(sender, instance, **kwargs):
    # Only remove files once the deletion is committed, so a rollback never loses photos.
    transaction.on_commit(lambda: images.delete(instance.key))

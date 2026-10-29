from django.utils.functional import SimpleLazyObject

from .models import Category


def navigation(request):
    """Top-level categories for the header, queried only if a template uses them."""
    return {
        "nav_categories": SimpleLazyObject(
            lambda: list(Category.objects.filter(is_active=True, parent__isnull=True))
        )
    }

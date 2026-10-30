from django.conf import settings
from django.core.checks import Tags, Warning, register


@register(Tags.security, deploy=True)
def shop_identity_filled(app_configs, **kwargs):
    """Legal pages and slips show these values: launching with placeholders is not allowed."""
    missing = [key for key, value in settings.SHOP.items() if str(value).startswith("[")]
    if not missing:
        return []
    return [
        Warning(
            f"Shop details still contain placeholders: {', '.join(missing)}.",
            hint="Set the SHOP_* environment variables (see deploy/.env.prod.example).",
            id="core.W001",
        )
    ]

from decimal import ROUND_HALF_UP, Decimal

from django import template
from django.utils.translation import gettext as _

register = template.Library()

NBSP = " "


@register.filter
def dzd(value):
    """Format a dinar amount the way Algerian shops write it: "12 500 DA" (no centimes)."""
    if value is None or value == "":
        return ""
    amount = Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    digits = f"{int(amount):,}".replace(",", NBSP)
    return f"{digits}{NBSP}{_('DA')}"

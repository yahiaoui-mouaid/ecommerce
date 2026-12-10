from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class MarketplaceUserAdmin(UserAdmin):
    list_display = [
        *UserAdmin.list_display,
        "seller_code",
        "parent_owner",
        "rating_avg",
        "rating_count",
    ]
    readonly_fields = ["seller_code", "rating_avg", "rating_count"]
    fieldsets = [
        *UserAdmin.fieldsets,
        (
            "Vendeur",
            {"fields": ["seller_code", "parent_owner", "rating_avg", "rating_count"]},
        ),
    ]

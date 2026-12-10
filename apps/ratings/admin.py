from django.contrib import admin

from .models import SellerRating


@admin.register(SellerRating)
class SellerRatingAdmin(admin.ModelAdmin):
    list_display = ["order", "seller_code", "score", "created_at"]
    list_filter = ["score", "created_at"]
    search_fields = ["order__public_ref", "owner__seller_code"]
    list_select_related = ["order", "owner"]
    readonly_fields = ["order", "owner", "score", "comment", "created_at"]

    @admin.display(description="ID vendeur")
    def seller_code(self, obj):
        return obj.owner.seller_code

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

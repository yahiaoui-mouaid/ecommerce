from django.contrib import admin

from .models import Commune, Wilaya


@admin.register(Wilaya)
class WilayaAdmin(admin.ModelAdmin):
    list_display = ["code", "name_fr", "name_ar", "is_deliverable", "home_fee", "stopdesk_fee"]
    list_editable = ["is_deliverable", "home_fee", "stopdesk_fee"]
    list_filter = ["is_deliverable"]
    search_fields = ["name_fr", "name_ar"]


@admin.register(Commune)
class CommuneAdmin(admin.ModelAdmin):
    list_display = ["name_fr", "name_ar", "wilaya", "is_active"]
    list_filter = ["is_active", "wilaya"]
    search_fields = ["name_fr", "name_ar"]
    list_select_related = ["wilaya"]

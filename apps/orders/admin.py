"""Read-only order view with workflow actions, until the dashboard arrives (Phase 3).

Orders are never edited directly: every status change goes through services.change_status
so stock stays consistent and the history is recorded.
"""

from django.contrib import admin, messages

from . import services
from .models import Order, OrderItem, OrderStatusHistory

Status = Order.Status


class ItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False
    fields = ["product_name", "variant_label", "sku", "quantity", "unit_price", "line_total"]
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


class HistoryInline(admin.TabularInline):
    model = OrderStatusHistory
    extra = 0
    can_delete = False
    fields = ["created_at", "from_status", "to_status", "note", "changed_by"]
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = [
        "public_ref",
        "owner",
        "created_at",
        "customer_name",
        "wilaya",
        "total",
        "status",
        "call_attempts",
        "is_flagged",
    ]
    list_filter = ["status", "is_flagged", "delivery_type", "wilaya"]
    search_fields = ["public_ref", "phone", "owner__seller_code"]
    date_hierarchy = "created_at"
    list_select_related = ["wilaya", "owner"]
    inlines = [ItemInline, HistoryInline]
    actions = ["confirm", "failed_call", "ship", "deliver", "return_restock", "cancel"]
    exclude = ["token_hash", "ip_hash", "commune"]

    def get_readonly_fields(self, request, obj=None):
        editable = {"internal_note", "tracking_number"}
        return [f.name for f in Order._meta.fields if f.name not in editable]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def _apply(self, request, queryset, to_status, **kwargs):
        done = 0
        for order in queryset:
            try:
                services.change_status(order, to_status, user=request.user, **kwargs)
                done += 1
            except services.InvalidTransition as exc:
                self.message_user(request, f"{order.public_ref} : {exc}", messages.WARNING)
        if done:
            self.message_user(request, f"{done} commande(s) mise(s) à jour.")

    @admin.action(description="Confirmée par téléphone")
    def confirm(self, request, queryset):
        self._apply(request, queryset, Status.CONFIRMED, note="Confirmée par téléphone")

    @admin.action(description="Appel sans réponse")
    def failed_call(self, request, queryset):
        for order in queryset:
            services.record_failed_call(order, user=request.user)

    @admin.action(description="Remise au livreur (expédiée)")
    def ship(self, request, queryset):
        self._apply(request, queryset, Status.SHIPPED)

    @admin.action(description="Livrée")
    def deliver(self, request, queryset):
        self._apply(request, queryset, Status.DELIVERED)

    @admin.action(description="Retournée — remise en stock")
    def return_restock(self, request, queryset):
        self._apply(request, queryset, Status.RETURNED, restock=True, note="Retour remis en stock")

    @admin.action(description="Annuler (libère le stock)")
    def cancel(self, request, queryset):
        self._apply(request, queryset, Status.CANCELLED, note="Annulée par le gérant")

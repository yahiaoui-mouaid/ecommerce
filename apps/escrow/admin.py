from django.contrib import admin

from .models import (
    EscrowLedgerEntry,
    EscrowTransaction,
    PhoneOTPVerification,
    WhatsAppNotification,
)


class EscrowLedgerInline(admin.TabularInline):
    model = EscrowLedgerEntry
    extra = 0
    can_delete = False
    readonly_fields = ["event_type", "amount", "actor_type", "actor_user", "note", "created_at"]

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(EscrowTransaction)
class EscrowTransactionAdmin(admin.ModelAdmin):
    list_display = [
        "order",
        "seller_code",
        "status",
        "gross_amount",
        "platform_fee",
        "seller_net_amount",
        "funded_at",
        "buyer_confirmed_at",
        "paid_out_at",
    ]
    list_filter = ["status", "created_at"]
    search_fields = ["order__public_ref", "owner__seller_code", "payment_reference"]
    list_select_related = ["order", "owner"]
    readonly_fields = [
        "order",
        "owner",
        "status",
        "gross_amount",
        "commission_rate",
        "platform_fee",
        "seller_net_amount",
        "payment_receipt",
        "payment_receipt_uploaded_at",
        "created_at",
        "funded_at",
        "buyer_confirmed_at",
        "released_at",
        "paid_out_at",
        "disputed_at",
        "refunded_at",
    ]
    inlines = [EscrowLedgerInline]

    @admin.display(description="ID vendeur")
    def seller_code(self, obj):
        return obj.owner.seller_code

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(EscrowLedgerEntry)
class EscrowLedgerEntryAdmin(admin.ModelAdmin):
    list_display = ["escrow", "event_type", "amount", "actor_type", "actor_user", "created_at"]
    list_filter = ["event_type", "actor_type", "created_at"]
    readonly_fields = [
        "escrow",
        "event_type",
        "amount",
        "actor_type",
        "actor_user",
        "note",
        "created_at",
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PhoneOTPVerification)
class PhoneOTPVerificationAdmin(admin.ModelAdmin):
    list_display = ["masked_phone", "attempts", "expires_at", "verified_at", "created_at"]
    readonly_fields = ["phone", "attempts", "expires_at", "verified_at", "ip_hash", "created_at"]
    exclude = ["code_hash"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(WhatsAppNotification)
class WhatsAppNotificationAdmin(admin.ModelAdmin):
    list_display = ["message_type", "phone_masked", "order", "provider", "status", "created_at"]
    list_filter = ["message_type", "provider", "status", "created_at"]
    readonly_fields = [
        "phone_masked",
        "order",
        "message_type",
        "provider",
        "status",
        "preview_body",
        "created_at",
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

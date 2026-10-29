"""Stock ledger: read-only list, and an "add" form that records a manual adjustment."""

from django import forms
from django.contrib import admin

from apps.catalog.models import ProductVariant

from . import services
from .models import StockMovement

Reason = StockMovement.Reason


class AdjustmentForm(forms.ModelForm):
    variant = forms.ModelChoiceField(
        label="Variante", queryset=ProductVariant.objects.select_related("product")
    )
    reason = forms.ChoiceField(
        label="Motif",
        choices=[(r.value, r.label) for r in (Reason.RECEIPT, Reason.CORRECTION, Reason.LOSS)],
    )
    quantity = forms.IntegerField(
        label="Quantité",
        help_text="Réception : positive. Perte : négative. Correction : positive ou négative.",
    )
    note = forms.CharField(label="Motif détaillé (obligatoire)", max_length=300)

    class Meta:
        model = StockMovement
        fields = []

    def clean(self):
        cleaned = super().clean()
        if self.errors:
            return cleaned
        try:
            self.instance = services.adjust(
                cleaned["variant"].pk,
                cleaned["quantity"],
                cleaned["reason"],
                user=self.user,
                note=cleaned["note"],
            )
        except services.StockError as exc:
            raise forms.ValidationError(str(exc)) from None
        return cleaned

    def save(self, commit=True):
        self.save_m2m = lambda: None
        return self.instance  # already saved by services.adjust


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = [
        "created_at",
        "variant",
        "reason",
        "delta_on_hand",
        "delta_reserved",
        "on_hand_after",
        "reserved_after",
        "order",
        "created_by",
        "note",
    ]
    list_filter = ["reason"]
    search_fields = ["variant__sku", "variant__product__name", "order__public_ref"]
    list_select_related = ["variant__product", "order", "created_by"]
    date_hierarchy = "created_at"

    def get_form(self, request, obj=None, **kwargs):
        if obj is None:
            # A subclass per request, so the user never leaks between requests.
            return type("AdjustmentFormForUser", (AdjustmentForm,), {"user": request.user})
        return super().get_form(request, obj, **kwargs)

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in StockMovement._meta.fields] if obj else []

    def has_change_permission(self, request, obj=None):
        return obj is None and super().has_change_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        pass  # services.adjust already wrote the movement during validation

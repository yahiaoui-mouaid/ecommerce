"""Catalog management through the admin until the manager dashboard arrives (Phase 3)."""

from django import forms
from django.contrib import admin, messages
from django.db import transaction
from django.utils.html import format_html

from . import images
from .models import Brand, Category, Product, ProductImage, ProductSpecification, ProductVariant
from .templatetags.money import dzd


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "parent", "sort_order", "is_active"]
    list_editable = ["sort_order", "is_active"]
    list_filter = ["is_active", "parent"]
    search_fields = ["name"]
    prepopulated_fields = {"slug": ["name"]}


@admin.register(Brand)
class BrandAdmin(admin.ModelAdmin):
    list_display = ["name", "is_active"]
    list_editable = ["is_active"]
    search_fields = ["name"]
    prepopulated_fields = {"slug": ["name"]}


class VariantInline(admin.StackedInline):
    model = ProductVariant
    extra = 0
    min_num = 1
    # Stock changes only through the ledger (Inventaire › Mouvements de stock).
    readonly_fields = ["qty_on_hand", "qty_reserved"]
    fields = [
        ("sku", "label", "is_active", "position"),
        ("price", "sale_price", "sale_starts_at", "sale_ends_at"),
        ("cost_price",),
        ("qty_on_hand", "qty_reserved", "low_stock_threshold"),
    ]


class SpecificationInline(admin.TabularInline):
    model = ProductSpecification
    extra = 1


class ProductImageForm(forms.ModelForm):
    upload = forms.FileField(
        label="Fichier",
        required=False,
        help_text="JPEG, PNG ou WebP, 8 Mo maximum. Convertie en WebP, métadonnées supprimées.",
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
    )

    class Meta:
        model = ProductImage
        fields = ["upload", "alt_text", "position"]

    def clean(self):
        cleaned = super().clean()
        upload = cleaned.get("upload")
        if upload:
            images.validate_upload(upload)
        elif not self.instance.pk:
            raise forms.ValidationError("Choisissez une image.")
        return cleaned

    def save(self, commit=True):
        upload = self.cleaned_data.get("upload")
        if upload:
            old_key = self.instance.key if self.instance.pk else None
            key, width, height = images.ingest(upload)
            self.instance.key, self.instance.width, self.instance.height = key, width, height
            if old_key:
                transaction.on_commit(lambda: images.delete(old_key))
        return super().save(commit)


class ImageInline(admin.TabularInline):
    model = ProductImage
    form = ProductImageForm
    extra = 1
    readonly_fields = ["preview"]
    fields = ["preview", "upload", "alt_text", "position"]

    @admin.display(description="Aperçu")
    def preview(self, obj):
        if not obj.pk:
            return "—"
        return format_html(
            '<img src="{}" alt="" width="80" height="80" loading="lazy">', obj.url(320)
        )


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ["name", "owner", "category", "brand", "status", "is_featured", "price", "stock"]
    list_filter = ["status", "is_featured", "category", "brand"]
    search_fields = ["name", "variants__sku", "owner__seller_code"]
    prepopulated_fields = {"slug": ["name"]}
    readonly_fields = ["published_at", "created_at", "updated_at"]
    fieldsets = [
        (
            None,
            {"fields": ["owner", "name", "slug", "category", "brand", "status", "is_featured"]},
        ),
        ("Textes", {"fields": ["short_description", "description"]}),
        (
            "Dates",
            {"fields": ["published_at", "created_at", "updated_at"], "classes": ["collapse"]},
        ),
    ]
    inlines = [VariantInline, ImageInline, SpecificationInline]
    actions = ["publish", "archive", "unpublish"]
    list_select_related = ["owner", "category", "brand"]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate_listing()

    @admin.display(description="Prix", ordering="min_price")
    def price(self, obj):
        return dzd(obj.min_price)

    @admin.display(description="Disponible", ordering="max_available")
    def stock(self, obj):
        return obj.max_available

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        product = form.instance
        if (
            product.status == Product.Status.PUBLISHED
            and not product.variants.filter(is_active=True).exists()
        ):
            product.status = Product.Status.DRAFT
            product.save(update_fields=["status"])
            self.message_user(
                request,
                "Produit remis en brouillon : il faut au moins une variante active pour publier.",
                messages.WARNING,
            )

    @admin.action(description="Publier")
    def publish(self, request, queryset):
        ready = queryset.filter(variants__is_active=True).distinct()
        for product in ready:
            product.status = Product.Status.PUBLISHED
            product.save()
        skipped = queryset.count() - ready.count()
        if skipped:
            self.message_user(
                request, f"{skipped} produit(s) sans variante active non publiés.", messages.WARNING
            )

    @admin.action(description="Archiver")
    def archive(self, request, queryset):
        queryset.update(status=Product.Status.ARCHIVED)

    @admin.action(description="Remettre en brouillon")
    def unpublish(self, request, queryset):
        queryset.update(status=Product.Status.DRAFT)

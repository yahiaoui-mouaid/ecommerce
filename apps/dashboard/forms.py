from django import forms
from django.forms import BaseInlineFormSet, inlineformset_factory
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from apps.catalog.models import (
    Brand,
    Category,
    Product,
    ProductSpecification,
    ProductVariant,
)

DATETIME = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")


class StyledMixin:
    """Give every widget the dashboard's input styles."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs.setdefault("class", "size-4 accent-brand")
            elif isinstance(widget, forms.Textarea):
                widget.attrs.setdefault("class", "field h-auto py-2")
                widget.attrs.setdefault("rows", 4)
            elif not isinstance(widget, forms.HiddenInput):
                widget.attrs.setdefault("class", "field h-10")


def unique_slug(model, value, exclude_pk=None):
    base = slugify(value)[:120] or "element"
    slug, n = base, 2
    while model.objects.filter(slug=slug).exclude(pk=exclude_pk).exists():
        slug, n = f"{base}-{n}", n + 1
    return slug


class SlugMixin:
    """Fill an empty slug from the name, keeping it unique."""

    def clean_slug(self):
        slug = self.cleaned_data.get("slug") or ""
        source = slug or self.cleaned_data.get("name") or self.data.get(self.add_prefix("name"), "")
        model = self._meta.model
        if slug and model.objects.filter(slug=slug).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_("Cette adresse est déjà utilisée."))
        return slug or unique_slug(model, source, self.instance.pk)


class ProductForm(SlugMixin, StyledMixin, forms.ModelForm):
    class Meta:
        model = Product
        fields = [
            "name",
            "slug",
            "category",
            "brand",
            "status",
            "is_featured",
            "short_description",
            "description",
        ]
        labels = {"slug": _l("Adresse (laisser vide pour la générer)")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["slug"].required = False
        self.fields["category"].queryset = Category.objects.filter(is_active=True)
        self.fields["brand"].queryset = Brand.objects.filter(is_active=True)


class VariantForm(StyledMixin, forms.ModelForm):
    initial_stock = forms.IntegerField(
        label=_l("Stock initial"),
        min_value=0,
        required=False,
        help_text=_l("Enregistré comme réception."),
    )

    class Meta:
        model = ProductVariant
        fields = [
            "sku",
            "label",
            "price",
            "sale_price",
            "sale_starts_at",
            "sale_ends_at",
            "cost_price",
            "low_stock_threshold",
            "position",
            "is_active",
        ]
        widgets = {"sale_starts_at": DATETIME, "sale_ends_at": DATETIME}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            del self.fields["initial_stock"]

    def clean(self):
        cleaned = super().clean()
        if self.instance.product_id and self.instance.owner_id is None:
            self.instance.owner_id = self.instance.product.owner_id
        price, sale = cleaned.get("price"), cleaned.get("sale_price")
        if price is not None and price <= 0:
            self.add_error("price", _("Le prix doit être positif."))
        if sale is not None and price is not None and not 0 < sale < price:
            self.add_error("sale_price", _("Le prix promo doit être inférieur au prix."))
        start, end = cleaned.get("sale_starts_at"), cleaned.get("sale_ends_at")
        if start and end and end <= start:
            self.add_error("sale_ends_at", _("La fin doit être après le début."))
        return cleaned


class BaseVariantFormSet(BaseInlineFormSet):
    def _construct_form(self, i, **kwargs):
        form = super()._construct_form(i, **kwargs)
        if self.instance and self.instance.owner_id and form.instance.owner_id is None:
            form.instance.owner_id = self.instance.owner_id
        return form

    def clean(self):
        super().clean()
        if not self.instance or not self.instance.owner_id:
            return
        seen_skus = set()
        for form in self.forms:
            if not getattr(form, "cleaned_data", None) or form.cleaned_data.get("DELETE"):
                continue
            sku = form.cleaned_data.get("sku")
            if not sku:
                continue
            form.instance.owner_id = self.instance.owner_id
            if sku in seen_skus:
                form.add_error(
                    "sku",
                    _("Cette référence (SKU) apparaît en double dans ce produit."),
                )
                continue
            seen_skus.add(sku)
            conflict = (
                ProductVariant.objects.filter(owner_id=self.instance.owner_id, sku=sku)
                .exclude(pk=form.instance.pk)
                .exists()
            )
            if conflict:
                form.add_error(
                    "sku",
                    _("Cette référence (SKU) est déjà utilisée par un de vos produits."),
                )


def variant_formset_class(can_see_cost: bool):
    fields = [f for f in VariantForm.Meta.fields if can_see_cost or f != "cost_price"]
    return inlineformset_factory(
        Product,
        ProductVariant,
        form=VariantForm,
        formset=BaseVariantFormSet,
        fields=fields,
        extra=0,
        min_num=1,  # a new product starts with exactly one variant form
        validate_min=True,
        can_delete=False,  # variants with orders cannot be deleted; deactivate them instead
    )


class SpecificationForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = ProductSpecification
        fields = ["label", "value", "position"]


SpecificationFormSet = inlineformset_factory(
    Product, ProductSpecification, form=SpecificationForm, extra=1, can_delete=True
)


class CategoryForm(SlugMixin, StyledMixin, forms.ModelForm):
    class Meta:
        model = Category
        fields = ["name", "slug", "parent", "description", "sort_order", "is_active"]
        labels = {"slug": _l("Adresse (laisser vide pour la générer)")}

    def __init__(self, *args, allow_deactivate=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.allow_deactivate = allow_deactivate
        self.fields["slug"].required = False
        parents = Category.objects.filter(parent__isnull=True, is_active=True)
        if self.instance.pk:
            parents = Category.objects.filter(parent__isnull=True).exclude(pk=self.instance.pk)
            if self.instance.children.exists():
                # A category with sub-categories must stay at the top level.
                parents = parents.none()
        self.fields["parent"].queryset = parents
        if not allow_deactivate:
            self.fields.pop("is_active", None)

    def save(self, commit=True):
        obj = super().save(commit=False)
        if not self.allow_deactivate:
            obj.is_active = True
        if commit:
            obj.save()
        return obj


class BrandForm(SlugMixin, StyledMixin, forms.ModelForm):
    class Meta:
        model = Brand
        fields = ["name", "slug", "is_active"]
        labels = {"slug": _l("Adresse (laisser vide pour la générer)")}

    def __init__(self, *args, allow_deactivate=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.allow_deactivate = allow_deactivate
        self.fields["slug"].required = False
        if not allow_deactivate:
            self.fields.pop("is_active", None)

    def save(self, commit=True):
        obj = super().save(commit=False)
        if not self.allow_deactivate:
            obj.is_active = True
        if commit:
            obj.save()
        return obj

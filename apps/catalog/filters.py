import re

from django import forms
from django.contrib.postgres.search import TrigramWordSimilarity
from django.db.models import Exists, OuterRef, Q
from django.utils.translation import gettext_lazy as _

from .models import Brand, Category, ProductVariant

MAX_QUERY_LENGTH = 100
MAX_PRICE = 100_000_000
SELLER_CODE_RE = re.compile(r"^[a-z0-9]{3,12}$")


class ProductFilterForm(forms.Form):
    """Validates the listing's query string. Invalid values are ignored, never echoed back raw."""

    SORT_CHOICES = [
        ("", _("Nouveautés")),
        ("prix_asc", _("Prix croissant")),
        ("prix_desc", _("Prix décroissant")),
    ]

    q = forms.CharField(label=_("Rechercher"), max_length=MAX_QUERY_LENGTH, required=False)
    categorie = forms.ModelMultipleChoiceField(
        label=_("Catégorie"),
        queryset=Category.objects.filter(is_active=True),
        to_field_name="slug",
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    marque = forms.ModelMultipleChoiceField(
        label=_("Marque"),
        queryset=Brand.objects.filter(is_active=True),
        to_field_name="slug",
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    prix_min = forms.IntegerField(label=_("Min"), min_value=0, max_value=MAX_PRICE, required=False)
    prix_max = forms.IntegerField(label=_("Max"), min_value=0, max_value=MAX_PRICE, required=False)
    en_stock = forms.BooleanField(label=_("En stock uniquement"), required=False)
    promo = forms.BooleanField(label=_("En promotion"), required=False)
    vendeur = forms.CharField(label=_("Vendeur"), max_length=12, required=False)
    tri = forms.ChoiceField(label=_("Trier par"), choices=SORT_CHOICES, required=False)

    def clean_vendeur(self):
        code = self.cleaned_data.get("vendeur", "").strip().lower()
        if code and not SELLER_CODE_RE.match(code):
            return ""
        return code

    def values(self):
        """Cleaned values of the fields that validated; the others are dropped."""
        self.is_valid()
        return {name: value for name, value in self.cleaned_data.items() if value not in (None, "")}


def normalize_query(q: str) -> str:
    return " ".join(q.split())[:MAX_QUERY_LENGTH]


def apply_filters(qs, values: dict):
    """Filter and order a queryset built with Product.objects...with_listing_data()."""
    q = normalize_query(values.get("q", ""))
    if q:
        sku_match = ProductVariant.objects.filter(
            product=OuterRef("pk"), is_active=True, sku__iexact=q
        )
        qs = qs.filter(
            Q(name__unaccent__icontains=q)
            | Q(name__unaccent__trigram_word_similar=q)
            | Q(brand__name__unaccent__icontains=q)
            | Q(category__name__unaccent__icontains=q)
            | Exists(sku_match)
        ).annotate(rank=TrigramWordSimilarity(q, "name"))

    if categories := values.get("categorie"):
        ids = {pk for category in categories for pk in category.descendant_ids()}
        qs = qs.filter(category_id__in=ids)
    if brands := values.get("marque"):
        qs = qs.filter(brand__in=brands)
    if (low := values.get("prix_min")) is not None:
        qs = qs.filter(min_price__gte=low)
    if (high := values.get("prix_max")) is not None:
        qs = qs.filter(min_price__lte=high)
    if values.get("en_stock"):
        qs = qs.filter(max_available__gt=0)
    if values.get("promo"):
        qs = qs.filter(sale_count__gt=0)
    if seller_code := values.get("vendeur"):
        qs = qs.filter(owner__seller_code__iexact=seller_code)

    sort = values.get("tri", "")
    if sort == "prix_asc":
        return qs.order_by("min_price", "pk")
    if sort == "prix_desc":
        return qs.order_by("-min_price", "pk")
    if q:
        return qs.order_by("-rank", "-published_at", "pk")
    return qs.order_by("-published_at", "pk")

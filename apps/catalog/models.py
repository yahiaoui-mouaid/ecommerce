import uuid

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import Case, Count, F, Max, Min, Q, When
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from . import images


def sale_active_q(prefix: str = "", at=None) -> Q:
    """Q for "this variant's sale price applies now". `prefix` is e.g. "variants__"."""
    at = at or timezone.now()
    return (
        Q(**{f"{prefix}sale_price__isnull": False})
        & (
            Q(**{f"{prefix}sale_starts_at__isnull": True})
            | Q(**{f"{prefix}sale_starts_at__lte": at})
        )
        & (Q(**{f"{prefix}sale_ends_at__isnull": True}) | Q(**{f"{prefix}sale_ends_at__gt": at}))
    )


class Category(models.Model):
    name = models.CharField(_("nom"), max_length=120)
    slug = models.SlugField(max_length=140, unique=True)
    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="children",
        verbose_name=_("catégorie parente"),
        limit_choices_to={"parent__isnull": True},
    )
    description = models.TextField(_("description"), blank=True)
    sort_order = models.PositiveSmallIntegerField(_("ordre"), default=0)
    is_active = models.BooleanField(_("active"), default=True)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name = _("catégorie")
        verbose_name_plural = _("catégories")

    def __str__(self):
        return f"{self.parent.name} › {self.name}" if self.parent_id else self.name

    def get_absolute_url(self):
        return reverse("catalog:category", args=[self.slug])

    def descendant_ids(self):
        """This category and its direct children (one level of nesting is allowed)."""
        return [self.pk, *self.children.values_list("pk", flat=True)]


class Brand(models.Model):
    name = models.CharField(_("nom"), max_length=120, unique=True)
    slug = models.SlugField(max_length=140, unique=True)
    is_active = models.BooleanField(_("active"), default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = _("marque")
        verbose_name_plural = _("marques")

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("catalog:brand", args=[self.slug])


class ProductQuerySet(models.QuerySet):
    def published(self):
        return self.filter(
            status=Product.Status.PUBLISHED,
            category__is_active=True,
            owner__is_active=True,
        ).filter(Q(brand__isnull=True) | Q(brand__is_active=True))

    def annotate_listing(self, at=None):
        """Annotate prices and stock computed over active variants.

        min_price      lowest price a customer pays right now
        min_regular    lowest price before discounts
        max_available  best stock among variants (on hand minus reserved)
        low_threshold  highest low-stock threshold among variants
        sale_count     number of variants with a sale running now
        """
        active = Q(variants__is_active=True)
        on_sale = active & sale_active_q("variants__", at)
        return self.annotate(
            min_price=Min(
                Case(
                    When(on_sale, then=F("variants__sale_price")),
                    When(active, then=F("variants__price")),
                )
            ),
            min_regular=Min("variants__price", filter=active),
            max_available=Max(
                F("variants__qty_on_hand") - F("variants__qty_reserved"), filter=active
            ),
            low_threshold=Max("variants__low_stock_threshold", filter=active),
            sale_count=Count("variants", filter=on_sale),
        )

    def with_listing_data(self, at=None):
        """Everything a product card needs. Products without an active variant are left out."""
        return (
            self.annotate_listing(at)
            .filter(min_price__isnull=False)
            .select_related("owner", "brand", "category")
            .prefetch_related(
                models.Prefetch("images", queryset=ProductImage.objects.order_by("position", "pk"))
            )
        )


class Product(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", _("Brouillon")
        PUBLISHED = "published", _("Publié")
        ARCHIVED = "archived", _("Archivé")

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="products",
        verbose_name=_("vendeur"),
        db_index=True,
    )
    name = models.CharField(_("nom"), max_length=200)
    slug = models.SlugField(max_length=220, unique=True)
    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name="products", verbose_name=_("catégorie")
    )
    brand = models.ForeignKey(
        Brand,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="products",
        verbose_name=_("marque"),
    )
    short_description = models.CharField(_("résumé"), max_length=300, blank=True)
    description = models.TextField(
        _("description"),
        blank=True,
        help_text=_("Texte simple. Les retours à la ligne sont conservés."),
    )
    status = models.CharField(
        _("statut"), max_length=12, choices=Status.choices, default=Status.DRAFT, db_index=True
    )
    is_featured = models.BooleanField(_("mis en avant"), default=False)
    published_at = models.DateTimeField(_("publié le"), null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ProductQuerySet.as_manager()

    class Meta:
        ordering = ["-published_at", "-created_at"]
        verbose_name = _("produit")
        verbose_name_plural = _("produits")
        indexes = [
            GinIndex(fields=["name"], name="product_name_trgm", opclasses=["gin_trgm_ops"]),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        creating = self._state.adding
        if self.status == self.Status.PUBLISHED and self.published_at is None:
            self.published_at = timezone.now()
        super().save(*args, **kwargs)
        update_fields = kwargs.get("update_fields")
        if not creating and (
            update_fields is None or "owner" in update_fields or "owner_id" in update_fields
        ):
            self.variants.exclude(owner_id=self.owner_id).update(owner_id=self.owner_id)

    def get_absolute_url(self):
        return reverse("catalog:product", args=[self.slug])

    def get_dashboard_url(self):
        return reverse("dashboard:product_edit", args=[self.pk])

    @property
    def is_on_sale(self):
        return bool(getattr(self, "sale_count", 0))

    @property
    def discount_percent(self):
        regular, price = getattr(self, "min_regular", None), getattr(self, "min_price", None)
        if not regular or price is None or price >= regular:
            return 0
        return round((regular - price) * 100 / regular)

    @property
    def stock_status(self):
        return stock_status(
            getattr(self, "max_available", 0) or 0, getattr(self, "low_threshold", 0) or 0
        )

    @property
    def main_image(self):
        imgs = list(self.images.all())
        return imgs[0] if imgs else None


def stock_status(available: int, threshold: int) -> str:
    if available <= 0:
        return "out"
    if available <= threshold:
        return "low"
    return "in"


class ProductVariant(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="variants",
        editable=False,
        db_index=True,
    )
    sku = models.CharField(_("référence (SKU)"), max_length=64, db_index=True)
    label = models.CharField(
        _("variante"), max_length=120, blank=True, help_text=_("Ex. « 42 / Noir ». Vide si unique.")
    )
    price = models.DecimalField(_("prix (DA)"), max_digits=12, decimal_places=2)
    sale_price = models.DecimalField(
        _("prix promo (DA)"), max_digits=12, decimal_places=2, null=True, blank=True
    )
    sale_starts_at = models.DateTimeField(_("début promo"), null=True, blank=True)
    sale_ends_at = models.DateTimeField(_("fin promo"), null=True, blank=True)
    cost_price = models.DecimalField(
        _("coût d'achat (DA)"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_("Visible uniquement par le propriétaire. Sert au calcul du bénéfice."),
    )
    qty_on_hand = models.PositiveIntegerField(_("en stock"), default=0)
    qty_reserved = models.PositiveIntegerField(_("réservé"), default=0, editable=False)
    low_stock_threshold = models.PositiveSmallIntegerField(_("seuil stock bas"), default=3)
    is_active = models.BooleanField(_("active"), default=True)
    position = models.PositiveSmallIntegerField(_("ordre"), default=0)

    class Meta:
        ordering = ["position", "pk"]
        verbose_name = _("variante")
        verbose_name_plural = _("variantes")
        permissions = [("view_cost_price", _("Voir les coûts d'achat et la valeur du stock"))]
        constraints = [
            models.CheckConstraint(condition=Q(price__gt=0), name="variant_price_positive"),
            models.CheckConstraint(
                condition=Q(sale_price__isnull=True)
                | (Q(sale_price__gt=0) & Q(sale_price__lt=F("price"))),
                name="variant_sale_price_below_price",
            ),
            models.CheckConstraint(
                condition=Q(sale_starts_at__isnull=True)
                | Q(sale_ends_at__isnull=True)
                | Q(sale_ends_at__gt=F("sale_starts_at")),
                name="variant_sale_window_ordered",
            ),
            models.CheckConstraint(
                condition=Q(qty_reserved__lte=F("qty_on_hand")),
                name="variant_reserved_within_on_hand",
            ),
            models.UniqueConstraint(
                fields=["owner", "sku"],
                name="variant_unique_sku_per_owner",
            ),
        ]

    def __str__(self):
        return f"{self.product.name} · {self.label}" if self.label else self.product.name

    def save(self, *args, **kwargs):
        if self.product_id and self.owner_id is None:
            self.owner_id = self.product.owner_id
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = list({*update_fields, "owner"})
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if self.product_id and self.owner_id is None and self.product.owner_id:
            self.owner_id = self.product.owner_id

    @property
    def available(self):
        return self.qty_on_hand - self.qty_reserved

    def sale_is_active(self, at=None):
        at = at or timezone.now()
        return (
            self.sale_price is not None
            and (self.sale_starts_at is None or self.sale_starts_at <= at)
            and (self.sale_ends_at is None or self.sale_ends_at > at)
        )

    def current_price(self, at=None):
        return self.sale_price if self.sale_is_active(at) else self.price

    @property
    def stock_status(self):
        return stock_status(self.available, self.low_stock_threshold)


class ProductSpecification(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="specifications")
    label = models.CharField(_("caractéristique"), max_length=80)
    value = models.CharField(_("valeur"), max_length=200)
    position = models.PositiveSmallIntegerField(_("ordre"), default=0)

    class Meta:
        ordering = ["position", "pk"]
        verbose_name = _("caractéristique")
        verbose_name_plural = _("caractéristiques")

    def __str__(self):
        return f"{self.label}: {self.value}"


class ProductImage(models.Model):
    """A processed product photo. Files live at products/<key>/<width>.webp (see images.py)."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images")
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="images",
        verbose_name=_("variante"),
    )
    key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    width = models.PositiveIntegerField(editable=False)
    height = models.PositiveIntegerField(editable=False)
    alt_text = models.CharField(_("texte alternatif"), max_length=200, blank=True)
    position = models.PositiveSmallIntegerField(_("ordre"), default=0)

    class Meta:
        ordering = ["position", "pk"]
        verbose_name = _("photo")
        verbose_name_plural = _("photos")

    def __str__(self):
        return f"Photo {self.position} — {self.product}"

    def url(self, width=640):
        return images.url_for(self.key, width)

    @property
    def srcset(self):
        return images.srcset_for(self.key)

    @property
    def src(self):
        return self.url(640)

    @property
    def src_large(self):
        return self.url(1600)

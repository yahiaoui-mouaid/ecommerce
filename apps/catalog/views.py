from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Prefetch
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.utils.cache import patch_vary_headers
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_GET

from .filters import ProductFilterForm, apply_filters
from .models import Brand, Category, Product, ProductImage, ProductVariant
from .templatetags.money import dzd

PAGE_SIZE = 24


def listing_queryset():
    return Product.objects.published().with_listing_data()


@require_GET
def home(request):
    products = listing_queryset()
    return render(
        request,
        "catalog/home.html",
        {
            "featured": products.filter(is_featured=True).order_by("-published_at")[:8],
            "latest": products.order_by("-published_at")[:8],
        },
    )


@require_GET
def product_list(request, category_slug=None, brand_slug=None):
    category = brand = None
    products = listing_queryset()
    if category_slug:
        category = get_object_or_404(Category, slug=category_slug, is_active=True)
        products = products.filter(category_id__in=category.descendant_ids())
    if brand_slug:
        brand = get_object_or_404(Brand, slug=brand_slug, is_active=True)
        products = products.filter(brand=brand)

    form = ProductFilterForm(request.GET)
    values = form.values()
    products = apply_filters(products, values)
    page = Paginator(products, PAGE_SIZE).get_page(request.GET.get("page"))

    seller_code = values.get("vendeur", "")
    seller = None
    if seller_code:
        # Project only anonymous seller fields; never pass personal owner fields to templates.
        seller = (
            get_user_model()
            .objects.filter(
                is_active=True, parent_owner__isnull=True, seller_code__iexact=seller_code
            )
            .values("seller_code", "rating_avg", "rating_count")
            .first()
        )

    context = {
        "form": form,
        "page_obj": page,
        "category": category,
        "brand": brand,
        "query": values.get("q", ""),
        "seller_code": seller_code,
        "seller": seller,
    }
    # HTMX filter changes only need the results block.
    is_htmx = request.headers.get("HX-Request") == "true"
    template = "catalog/_results.html" if is_htmx else "catalog/product_list.html"
    response = render(request, template, context)
    patch_vary_headers(response, ["HX-Request"])
    return response


@require_GET
def product_detail(request, slug):
    queryset = (
        Product.objects.annotate_listing()
        .select_related("owner", "category__parent", "brand")
        .prefetch_related(
            Prefetch("images", queryset=ProductImage.objects.order_by("position", "pk")),
            "specifications",
            Prefetch("variants", queryset=ProductVariant.objects.filter(is_active=True)),
        )
    )
    product = get_object_or_404(queryset, slug=slug)

    # Drafts and archived products are visible only to their owner/team or platform staff.
    is_public = (
        product.status == Product.Status.PUBLISHED
        and product.min_price is not None
        and product.owner.is_active
    )
    can_preview = request.user.is_authenticated and (
        request.user.is_superuser
        or request.user.is_staff
        or (
            request.user.has_perm("accounts.access_dashboard")
            and product.owner_id == request.user.tenant_owner_id
        )
    )
    if not is_public and not can_preview:
        raise Http404

    variants = list(product.variants.all())
    variant_data = [variant_payload(v) for v in variants]
    default = next(
        (d for d in variant_data if d["stock"] != "out"), variant_data[0] if variant_data else None
    )

    related = (
        listing_queryset()
        .filter(category=product.category)
        .exclude(pk=product.pk)
        .order_by("-published_at")[:4]
    )
    return render(
        request,
        "catalog/product_detail.html",
        {
            "product": product,
            "variants": variants,
            "variant_data": variant_data,
            "default": default,
            "is_preview": not is_public,
            "related": related,
            "max_qty": range(1, settings.CART_MAX_QTY_PER_LINE + 1),
        },
    )


def variant_payload(variant):
    """What the variant picker shows. Exact stock is only revealed when it is low."""
    price = variant.current_price()
    on_sale = price != variant.price
    status = variant.stock_status
    if status == "out":
        stock_text = _("Rupture de stock")
    elif status == "low":
        n = variant.available
        stock_text = ngettext("Plus que %(n)s en stock", "Plus que %(n)s en stock", n) % {"n": n}
    else:
        stock_text = _("En stock")
    return {
        "id": str(variant.pk),
        "label": variant.label,
        "price": dzd(price),
        "regular": dzd(variant.price) if on_sale else "",
        "saving": _("Économisez %(amount)s") % {"amount": dzd(variant.price - price)}
        if on_sale
        else "",
        "stock": status,
        "stock_text": stock_text,
    }

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Max, Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST

from apps.audit.services import diff, record
from apps.catalog import images
from apps.catalog.models import Brand, Category, Product, ProductImage
from apps.inventory.services import adjust

from ..access import dashboard_view
from ..forms import (
    BrandForm,
    CategoryForm,
    ProductForm,
    SpecificationFormSet,
    variant_formset_class,
)
from ..scoping import scope_products

MAX_PHOTOS_PER_UPLOAD = 10
PRICE_FIELDS = ("price", "sale_price", "sale_starts_at", "sale_ends_at", "cost_price")


# --- Products -------------------------------------------------------------------


@dashboard_view("catalog.change_product")
def product_list(request):
    qs = (
        scope_products(Product.objects.all(), request.user)
        .annotate_listing()
        .select_related("category", "brand")
        .prefetch_related(
            Prefetch("images", queryset=ProductImage.objects.order_by("position", "pk"))
        )
        .order_by("-updated_at")
    )
    q = request.GET.get("q", "").strip()[:100]
    if q:
        qs = qs.filter(Q(name__unaccent__icontains=q) | Q(variants__sku__iexact=q)).distinct()
    status = request.GET.get("statut", "")
    if status in Product.Status.values:
        qs = qs.filter(status=status)
    category = request.GET.get("categorie", "")
    if category.isdigit():
        qs = qs.filter(Q(category_id=category) | Q(category__parent_id=category))
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(
        request,
        "dashboard/catalog/product_list.html",
        {
            "page_obj": page,
            "q": q,
            "status": status,
            "category": category,
            "statuses": Product.Status.choices,
            "categories": Category.objects.filter(parent__isnull=True),
        },
    )


def _variant_snapshot(product):
    return (
        {v.sku: {f: getattr(v, f) for f in PRICE_FIELDS} for v in product.variants.all()}
        if product.pk
        else {}
    )


@dashboard_view("catalog.change_product")
@require_http_methods(["GET", "POST"])
def product_edit(request, pk=None):
    if pk:
        product = get_object_or_404(scope_products(Product.objects.all(), request.user), pk=pk)
    else:
        if not request.user.has_perm("catalog.add_product"):
            return redirect("dashboard:products")
        product = Product(owner=request.user.tenant_owner)
    can_see_cost = request.user.has_perm("catalog.view_cost_price")
    VariantFormSet = variant_formset_class(can_see_cost)

    # Snapshot before validation: a valid ModelForm already writes into the instance.
    before = {f: str(getattr(product, f)) for f in ProductForm.Meta.fields} if pk else {}
    data = request.POST if request.method == "POST" else None
    initial = {}
    if pk is None and request.method == "GET":
        prefill_name = request.GET.get("nom", "").strip()[:200]
        if prefill_name:
            initial["name"] = prefill_name
    form = ProductForm(data, instance=product, initial=initial)
    variants = VariantFormSet(data, instance=product, prefix="variants")
    specs = SpecificationFormSet(data, instance=product, prefix="specs")

    if request.method == "POST" and form.is_valid() and variants.is_valid() and specs.is_valid():
        prices_before = _variant_snapshot(product)
        with transaction.atomic():
            product = form.save(commit=False)
            if pk is None:
                product.owner = request.user.tenant_owner
            product.save()
            saved = variants.save()
            specs.save()
            for vform in variants.forms:
                qty = vform.cleaned_data.get("initial_stock") if vform.cleaned_data else None
                if qty and vform.instance in saved:
                    adjust(
                        vform.instance.pk, qty, "receipt", user=request.user, note="Stock initial"
                    )
            if (
                product.status == Product.Status.PUBLISHED
                and not product.variants.filter(is_active=True).exists()
            ):
                product.status = Product.Status.DRAFT
                product.save(update_fields=["status"])
                messages.warning(
                    request, _("Remis en brouillon : il faut une variante active pour publier.")
                )

        after = {f: str(getattr(product, f)) for f in ProductForm.Meta.fields}
        prices_after = _variant_snapshot(product)
        price_changes = {
            sku: diff(prices_before.get(sku, {}), values)
            for sku, values in prices_after.items()
            if diff(prices_before.get(sku, {}), values)
        }
        record(
            request,
            "produit modifié" if pk else "produit créé",
            product,
            changes={"champs": diff(before, after), "prix": price_changes},
        )
        messages.success(request, _("Produit enregistré."))
        return redirect("dashboard:product_edit", product.pk)

    photos = product.images.order_by("position", "pk") if product.pk else []
    return render(
        request,
        "dashboard/catalog/product_form.html",
        {
            "product": product,
            "form": form,
            "variants": variants,
            "specs": specs,
            "photos": photos,
            "can_see_cost": can_see_cost,
        },
    )


@dashboard_view("catalog.change_product")
@require_POST
def product_photos_upload(request, pk):
    product = get_object_or_404(scope_products(Product.objects.all(), request.user), pk=pk)
    files = request.FILES.getlist("photos")[:MAX_PHOTOS_PER_UPLOAD]
    position = (product.images.aggregate(m=Max("position"))["m"] or 0) + 1
    added = 0
    for upload in files:
        try:
            key, width, height = images.ingest(upload)
        except ValidationError as exc:
            messages.error(request, f"{upload.name[:60]} : {exc.messages[0]}")
            continue
        ProductImage.objects.create(
            product=product, key=key, width=width, height=height, position=position
        )
        position += 1
        added += 1
    if added:
        record(request, "photos ajoutées", product, changes={"nombre": added})
        messages.success(request, _("%(n)s photo(s) ajoutée(s).") % {"n": added})
    return redirect(f"{product.get_dashboard_url()}#photos")


@dashboard_view("catalog.change_product")
@require_POST
def product_photo_action(request, pk, photo_pk):
    product = get_object_or_404(scope_products(Product.objects.all(), request.user), pk=pk)
    photo = get_object_or_404(ProductImage, pk=photo_pk, product=product)
    if request.POST.get("action") == "delete":
        photo.delete()  # files are removed after commit (catalog.signals)
        record(request, "photo supprimée", photo.product)
        messages.success(request, _("Photo supprimée."))
    else:
        photo.alt_text = request.POST.get("alt_text", "")[:200]
        try:
            photo.position = max(0, min(int(request.POST.get("position", 0)), 999))
        except ValueError:
            pass
        photo.save(update_fields=["alt_text", "position"])
        messages.success(request, _("Photo mise à jour."))
    return redirect(f"{photo.product.get_dashboard_url()}#photos")


# --- Categories and brands --------------------------------------------------------


@dashboard_view("catalog.add_category")
def category_list(request):
    categories = Category.objects.filter(parent__isnull=True).prefetch_related("children")
    brands = Brand.objects.all()
    if not request.user.has_perm("catalog.change_category"):
        categories = categories.filter(is_active=True)
    if not request.user.has_perm("catalog.change_brand"):
        brands = brands.filter(is_active=True)
    return render(
        request,
        "dashboard/catalog/category_list.html",
        {
            "categories": categories,
            "brands": brands,
        },
    )


def _simple_edit(request, model, form_class, pk, list_url, title, *, allow_deactivate=True):
    obj = get_object_or_404(model, pk=pk) if pk else model()
    form = form_class(request.POST or None, instance=obj, allow_deactivate=allow_deactivate)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        record(
            request,
            f"{model._meta.verbose_name} {'modifiée' if pk else 'créée'}",
            obj,
            changes={"champs": form.changed_data},
        )
        messages.success(request, _("Enregistré."))
        return redirect(list_url)
    return render(
        request,
        "dashboard/catalog/simple_form.html",
        {"form": form, "title": title, "obj": obj, "back": list_url},
    )


@dashboard_view("catalog.add_category")
@require_http_methods(["GET", "POST"])
def category_new(request):
    return _simple_edit(
        request,
        Category,
        CategoryForm,
        None,
        "dashboard:categories",
        _("Nouvelle catégorie"),
        allow_deactivate=request.user.has_perm("catalog.change_category"),
    )


@dashboard_view("catalog.change_category")
@require_http_methods(["GET", "POST"])
def category_edit(request, pk):
    return _simple_edit(
        request,
        Category,
        CategoryForm,
        pk,
        "dashboard:categories",
        _("Modifier la catégorie"),
        allow_deactivate=True,
    )


@dashboard_view("catalog.add_brand")
@require_http_methods(["GET", "POST"])
def brand_new(request):
    return _simple_edit(
        request,
        Brand,
        BrandForm,
        None,
        "dashboard:categories",
        _("Nouvelle marque"),
        allow_deactivate=request.user.has_perm("catalog.change_brand"),
    )


@dashboard_view("catalog.change_brand")
@require_http_methods(["GET", "POST"])
def brand_edit(request, pk):
    return _simple_edit(
        request,
        Brand,
        BrandForm,
        pk,
        "dashboard:categories",
        _("Modifier la marque"),
        allow_deactivate=True,
    )

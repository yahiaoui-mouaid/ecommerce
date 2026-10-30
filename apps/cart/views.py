from django import forms
from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST

from apps.analytics import tracking
from apps.analytics.models import AnalyticsEvent
from apps.catalog.models import Product, ProductVariant

from .cart import Cart


class CartLineForm(forms.Form):
    variant = forms.IntegerField(min_value=1)
    quantity = forms.IntegerField(min_value=0, max_value=settings.CART_MAX_QTY_PER_LINE)


def is_htmx(request):
    return request.headers.get("HX-Request") == "true"


@require_GET
def cart_detail(request):
    cart = Cart(request.session)
    lines = cart.lines()
    return render(
        request,
        "cart/cart.html",
        {
            "lines": lines,
            "subtotal": Cart.subtotal(lines),
            "has_unavailable": any(not line.available for line in lines),
            "max_qty": range(1, settings.CART_MAX_QTY_PER_LINE + 1),
        },
    )


@require_POST
def cart_add(request):
    form = CartLineForm(request.POST)
    variant = None
    if form.is_valid() and form.cleaned_data["quantity"] > 0:
        variant = (
            ProductVariant.objects.filter(
                pk=form.cleaned_data["variant"],
                is_active=True,
                product__status=Product.Status.PUBLISHED,
                product__category__is_active=True,
            )
            .select_related("product")
            .first()
        )

    cart = Cart(request.session)
    if variant is None:
        error = _("Ce produit n'est pas disponible.")
    else:
        wanted = cart.quantity_of(variant.pk) + form.cleaned_data["quantity"]
        if variant.available < wanted:
            error = _("Stock insuffisant pour cette quantité.")
        elif cart.add(variant.pk, form.cleaned_data["quantity"]) == 0:
            error = _("Votre panier est plein.")
        else:
            error = None
            tracking.record(
                request,
                AnalyticsEvent.Type.ADD_TO_CART,
                product=variant.product,
                quantity=form.cleaned_data["quantity"],
            )

    if is_htmx(request):
        return render(
            request,
            "cart/_added.html",
            {"error": error, "variant": variant, "cart_count": len(cart)},
            status=200,
        )
    if error:
        messages.error(request, error)
        return redirect(variant.product.get_absolute_url() if variant else "cart:detail")
    messages.success(request, _("Ajouté au panier."))
    return redirect("cart:detail")


@require_POST
def cart_update(request):
    form = CartLineForm(request.POST)
    if form.is_valid():
        Cart(request.session).set(form.cleaned_data["variant"], form.cleaned_data["quantity"])
    return redirect("cart:detail")

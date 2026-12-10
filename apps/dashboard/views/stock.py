from datetime import datetime, time

from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.http import require_GET, require_http_methods

from apps.audit.services import record
from apps.catalog.models import Product, ProductVariant
from apps.inventory import services
from apps.inventory.models import StockMovement

from ..access import dashboard_view
from ..forms import StyledMixin
from ..scoping import scope_stock_movements, scope_variants

Reason = StockMovement.Reason


@dashboard_view("inventory.view_stockmovement")
@require_GET
def stock(request):
    base = (
        scope_variants(
            ProductVariant.objects.exclude(product__status=Product.Status.ARCHIVED),
            request.user,
        )
        .select_related("product")
        .annotate(avail=F("qty_on_hand") - F("qty_reserved"))
    )
    active = base.filter(is_active=True)
    money = DecimalField(max_digits=16, decimal_places=2)
    totals = active.aggregate(
        skus=Count("pk"),
        low=Count("pk", filter=Q(avail__gt=0, avail__lte=F("low_stock_threshold"))),
        out=Count("pk", filter=Q(avail__lte=0)),
        retail=Sum(ExpressionWrapper(F("qty_on_hand") * F("price"), output_field=money)),
        cost=Sum(ExpressionWrapper(F("qty_on_hand") * F("cost_price"), output_field=money)),
        missing_cost=Count("pk", filter=Q(cost_price__isnull=True, qty_on_hand__gt=0)),
    )

    view = request.GET.get("filtre", "")
    qs = {
        "bas": active.filter(avail__lte=F("low_stock_threshold")),
        "rupture": active.filter(avail__lte=0),
        "inactifs": base.filter(is_active=False),
    }.get(view, active)
    q = request.GET.get("q", "").strip()[:100]
    if q:
        qs = qs.filter(Q(sku__icontains=q) | Q(product__name__unaccent__icontains=q))
    page = Paginator(qs.order_by("avail", "product__name", "pk"), 50).get_page(
        request.GET.get("page")
    )
    return render(
        request,
        "dashboard/stock/list.html",
        {
            "page_obj": page,
            "totals": totals,
            "view": view,
            "q": q,
            "can_see_cost": request.user.has_perm("catalog.view_cost_price"),
        },
    )


class AdjustmentForm(StyledMixin, forms.Form):
    variant = forms.ModelChoiceField(
        label=_l("Variante"),
        queryset=ProductVariant.objects.none(),
    )
    reason = forms.ChoiceField(
        label=_l("Type de mouvement"),
        choices=[
            (Reason.RECEIPT, _l("Réception de marchandise (+)")),
            (Reason.CORRECTION, _l("Correction après comptage (±)")),
            (Reason.LOSS, _l("Perte ou casse (−)")),
        ],
    )
    quantity = forms.IntegerField(
        label=_l("Quantité"),
        help_text=_l(
            "Positive pour une réception, négative pour une perte, ± pour une correction."
        ),
    )
    note = forms.CharField(
        label=_l("Motif"),
        max_length=300,
        help_text=_l("Obligatoire. Ex. « Facture F-123 »."),
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        qs = ProductVariant.objects.select_related("product").order_by("product__name", "position")
        if user is not None:
            qs = scope_variants(qs, user)
        self.fields["variant"].queryset = qs


@dashboard_view("inventory.add_stockmovement")
@require_http_methods(["GET", "POST"])
def stock_adjust(request):
    initial = {}
    if request.GET.get("variante", "").isdigit():
        vid = int(request.GET["variante"])
        if scope_variants(ProductVariant.objects.all(), request.user).filter(pk=vid).exists():
            initial["variant"] = vid
    form = AdjustmentForm(request.POST or None, initial=initial, user=request.user)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            movement = services.adjust(
                data["variant"].pk,
                data["quantity"],
                data["reason"],
                user=request.user,
                note=data["note"],
            )
        except services.StockError as exc:
            form.add_error(None, str(exc))
        else:
            record(
                request,
                "stock ajusté",
                data["variant"],
                changes={
                    "motif": data["reason"],
                    "quantite": data["quantity"],
                    "note": data["note"],
                    "stock_apres": movement.on_hand_after,
                },
            )
            messages.success(
                request,
                _("Stock de %(sku)s : %(n)s en stock.")
                % {"sku": data["variant"].sku, "n": movement.on_hand_after},
            )
            return redirect("dashboard:stock")
    return render(request, "dashboard/stock/adjust.html", {"form": form})


@dashboard_view("inventory.view_stockmovement")
@require_GET
def stock_movements(request):
    qs = scope_stock_movements(
        StockMovement.objects.select_related("variant__product", "order", "created_by"),
        request.user,
    )
    reason = request.GET.get("motif", "")
    if reason in Reason.values:
        qs = qs.filter(reason=reason)
    q = request.GET.get("q", "").strip()[:100]
    if q:
        qs = qs.filter(
            Q(variant__sku__icontains=q)
            | Q(variant__product__name__unaccent__icontains=q)
            | Q(order__public_ref__iexact=q.upper())
        )
    tz = timezone.get_current_timezone()
    for param, lookup, bound in (("du", "gte", time.min), ("au", "lte", time.max)):
        try:
            day = datetime.strptime(request.GET.get(param, ""), "%Y-%m-%d").date()
        except ValueError:
            continue
        qs = qs.filter(**{f"created_at__{lookup}": datetime.combine(day, bound, tz)})
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(
        request,
        "dashboard/stock/movements.html",
        {
            "page_obj": page,
            "reasons": Reason.choices,
            "reason": reason,
            "q": q,
            "du": request.GET.get("du", ""),
            "au": request.GET.get("au", ""),
        },
    )

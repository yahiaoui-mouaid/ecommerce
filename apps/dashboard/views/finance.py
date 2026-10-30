from datetime import date
from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.audit.services import record
from apps.finance import services
from apps.finance.models import Courier, CourierSettlement, Expense
from apps.orders.models import Order

from ..access import dashboard_view
from ..forms import StyledMixin

VIEW = "finance.view_finances"
MAX_AMOUNT = Decimal("100000000")


def _period(request):
    today = timezone.localdate()
    presets = services.period_presets(today)
    key = request.GET.get("periode", "mois")
    try:
        start = date.fromisoformat(request.GET["du"])
        end = date.fromisoformat(request.GET["au"])
        key, label = (
            "",
            _("Du %(start)s au %(end)s")
            % {
                "start": f"{start:%d/%m/%Y}",
                "end": f"{end:%d/%m/%Y}",
            },
        )
    except (KeyError, ValueError):
        key = key if key in presets else "mois"
        label, start, end = presets[key]
    if end < start:
        start, end = end, start
    return key, label, start, end, presets


@dashboard_view(VIEW)
@require_GET
def finance_summary(request):
    key, label, start, end, presets = _period(request)
    return render(
        request,
        "dashboard/finance/summary.html",
        {
            "s": services.summary(start, end),
            "period_key": key,
            "period_label": label,
            "presets": presets,
            "with_couriers": services.money_with_couriers(),
            "recent": CourierSettlement.objects.select_related("courier")[:5],
        },
    )


# --- Couriers ---------------------------------------------------------------------


class CourierForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Courier
        fields = ["name", "default_return_fee", "notes", "is_active"]


@dashboard_view(VIEW)
@require_GET
def couriers(request):
    return render(
        request,
        "dashboard/finance/couriers.html",
        {"couriers": Courier.objects.all(), "with_couriers": services.money_with_couriers()},
    )


@dashboard_view("finance.change_courier")
@require_http_methods(["GET", "POST"])
def courier_edit(request, pk=None):
    courier = get_object_or_404(Courier, pk=pk) if pk else Courier()
    form = CourierForm(request.POST or None, instance=courier)
    if request.method == "POST" and form.is_valid():
        courier = form.save()
        record(
            request,
            "livreur modifié" if pk else "livreur créé",
            courier,
            changes={"champs": form.changed_data},
        )
        messages.success(request, _("Livreur enregistré."))
        return redirect("dashboard:couriers")
    title = _("Modifier le livreur") if pk else _("Nouveau livreur")
    return render(
        request,
        "dashboard/catalog/simple_form.html",
        {"form": form, "title": title, "back": "dashboard:couriers"},
    )


# --- Settlements ------------------------------------------------------------------


class SettlementForm(StyledMixin, forms.Form):
    received_on = forms.DateField(
        label=_l("Reçu le"), widget=forms.DateInput(attrs={"type": "date"})
    )
    reference = forms.CharField(label=_l("Référence du versement"), max_length=60, required=False)
    net_received = forms.DecimalField(
        label=_l("Montant net réellement reçu (DA)"), min_value=0, max_digits=12, decimal_places=2
    )
    note = forms.CharField(label=_l("Note"), max_length=300, required=False)


def _amount(raw):
    try:
        value = Decimal((raw or "0").replace(" ", "").replace(",", "."))
    except InvalidOperation:
        return None
    return value if 0 <= value < MAX_AMOUNT else None


@dashboard_view(VIEW)
@require_GET
def settlements(request):
    qs = CourierSettlement.objects.select_related("courier", "recorded_by")
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    rows = [(s, s.totals()) for s in page.object_list]
    return render(request, "dashboard/finance/settlements.html", {"page_obj": page, "rows": rows})


@dashboard_view("finance.add_couriersettlement")
@require_http_methods(["GET", "POST"])
def settlement_new(request):
    courier = Courier.objects.filter(
        pk=request.GET.get("livreur") or request.POST.get("livreur") or 0
    ).first()
    pending = list(services.unsettled_orders(courier)) if courier else []
    form = SettlementForm(request.POST or None, initial={"received_on": timezone.localdate()})
    errors = []

    if request.method == "POST" and courier and form.is_valid():
        lines = []
        for order in pending:
            prefix = f"o-{order.pk}-"
            if request.POST.get(prefix + "include") != "on":
                continue
            values = [
                _amount(request.POST.get(prefix + f)) for f in ("amount", "fee", "return_fee")
            ]
            if None in values:
                errors.append(f"{order.public_ref} : " + _("montant invalide."))
                continue
            lines.append((order, *values))
        if not errors:
            data = form.cleaned_data
            try:
                settlement = services.record_settlement(
                    courier=courier,
                    received_on=data["received_on"],
                    net_received=data["net_received"],
                    reference=data["reference"],
                    note=data["note"],
                    lines=lines,
                    user=request.user,
                )
            except services.SettlementError as exc:
                errors.append(str(exc))
            else:
                totals = settlement.totals()
                record(
                    request,
                    "versement enregistré",
                    settlement,
                    changes={
                        "colis": len(lines),
                        "net_recu": data["net_received"],
                        "ecart": totals["gap"],
                    },
                )
                if totals["gap"]:
                    messages.warning(
                        request,
                        _("Écart de %(gap)s DA entre le montant reçu et le détail des colis.")
                        % {"gap": f"{totals['gap']:.0f}"},
                    )
                messages.success(request, _("Versement enregistré."))
                return redirect("dashboard:settlement_detail", settlement.pk)

    rows = []
    for order in pending:
        delivered = order.status == Order.Status.DELIVERED
        prefix = f"o-{order.pk}-"
        posted = request.method == "POST"
        rows.append(
            {
                "order": order,
                "delivered": delivered,
                "include": request.POST.get(prefix + "include") == "on" if posted else True,
                "amount": request.POST.get(prefix + "amount")
                if posted
                else (order.total if delivered else 0),
                "fee": request.POST.get(prefix + "fee") if posted else order.delivery_fee,
                "return_fee": request.POST.get(prefix + "return_fee")
                if posted
                else (0 if delivered else (courier.default_return_fee or 0)),
            }
        )
    return render(
        request,
        "dashboard/finance/settlement_new.html",
        {
            "form": form,
            "courier": courier,
            "couriers": Courier.objects.all(),
            "rows": rows,
            "errors": errors,
        },
    )


@dashboard_view(VIEW)
@require_GET
def settlement_detail(request, pk):
    settlement = get_object_or_404(
        CourierSettlement.objects.select_related("courier", "recorded_by"), pk=pk
    )
    lines = settlement.lines.select_related("order__wilaya")
    return render(
        request,
        "dashboard/finance/settlement_detail.html",
        {"settlement": settlement, "lines": lines, "totals": settlement.totals()},
    )


# --- Expenses ---------------------------------------------------------------------


class ExpenseForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Expense
        fields = ["spent_on", "category", "label", "amount"]
        widgets = {"spent_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}


@dashboard_view(VIEW)
@require_GET
def expenses(request):
    key, label, start, end, presets = _period(request)
    qs = Expense.objects.filter(spent_on__range=(start, end)).select_related("recorded_by")
    return render(
        request,
        "dashboard/finance/expenses.html",
        {
            "expenses": qs,
            "total": sum(e.amount for e in qs),
            "period_key": key,
            "period_label": label,
            "presets": presets,
        },
    )


@dashboard_view("finance.add_expense")
@require_http_methods(["GET", "POST"])
def expense_edit(request, pk=None):
    if pk and not request.user.has_perm("finance.change_expense"):
        return redirect("dashboard:expenses")
    expense = get_object_or_404(Expense, pk=pk) if pk else Expense(spent_on=timezone.localdate())
    form = ExpenseForm(request.POST or None, instance=expense)
    if request.method == "POST" and form.is_valid():
        expense = form.save(commit=False)
        if not pk:
            expense.recorded_by = request.user
        expense.save()
        record(
            request,
            "dépense modifiée" if pk else "dépense ajoutée",
            expense,
            changes={"montant": expense.amount, "categorie": expense.category},
        )
        messages.success(request, _("Dépense enregistrée."))
        return redirect("dashboard:expenses")
    title = _("Modifier la dépense") if pk else _("Nouvelle dépense")
    return render(
        request,
        "dashboard/catalog/simple_form.html",
        {"form": form, "title": title, "back": "dashboard:expenses"},
    )


@dashboard_view("finance.delete_expense")
@require_POST
def expense_delete(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    record(
        request,
        "dépense supprimée",
        expense,
        changes={"montant": expense.amount, "libelle": expense.label},
    )
    expense.delete()
    messages.success(request, _("Dépense supprimée."))
    return redirect("dashboard:expenses")

import csv
import re
from datetime import datetime, time

from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.http import require_GET, require_POST

from apps.audit.services import record
from apps.finance.models import Courier
from apps.locations.models import Wilaya
from apps.orders import services
from apps.orders.models import Order

from ..access import dashboard_view

Status = Order.Status
PAGE_SIZE = 30


class OrderFilterForm(forms.Form):
    statut = forms.ChoiceField(choices=[("", _l("Toutes")), *Status.choices], required=False)
    q = forms.CharField(max_length=40, required=False)
    wilaya = forms.ModelChoiceField(queryset=Wilaya.objects.all(), required=False)
    du = forms.DateField(required=False)
    au = forms.DateField(required=False)
    a_verifier = forms.BooleanField(required=False)


def filtered_orders(params):
    form = OrderFilterForm(params)
    form.is_valid()
    data = form.cleaned_data
    qs = Order.objects.select_related("wilaya")
    if q := data.get("q", "").strip():
        digits = re.sub(r"\D", "", q)
        match = Q(public_ref__iexact=q.upper()) | Q(customer_name__icontains=q)
        if len(digits) >= 4:
            match |= Q(phone__contains=digits[-9:])
        qs = qs.filter(match)
    if wilaya := data.get("wilaya"):
        qs = qs.filter(wilaya=wilaya)
    tz = timezone.get_current_timezone()
    if start := data.get("du"):
        qs = qs.filter(created_at__gte=datetime.combine(start, time.min, tz))
    if end := data.get("au"):
        qs = qs.filter(created_at__lte=datetime.combine(end, time.max, tz))
    if data.get("a_verifier"):
        qs = qs.filter(is_flagged=True)
    return form, qs, data.get("statut", "")


@dashboard_view("orders.view_order")
@require_GET
def order_list(request):
    form, qs, status = filtered_orders(request.GET)
    counts = dict(qs.values_list("status").annotate(n=Count("pk")).values_list("status", "n"))
    tabs = [
        {"value": value, "label": label, "count": counts.get(value, 0)}
        for value, label in Status.choices
    ]
    if status:
        qs = qs.filter(status=status)
    # Oldest first while waiting for action, newest first otherwise.
    qs = qs.order_by("created_at" if status in (Status.NEW, Status.CONFIRMED) else "-created_at")
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(
        request,
        "dashboard/orders/list.html",
        {
            "form": form,
            "page_obj": page,
            "tabs": tabs,
            "status": status,
            "all_count": sum(counts.values()),
            "wilayas": Wilaya.objects.filter(orders__isnull=False).distinct(),
        },
    )


@dashboard_view("orders.view_order")
@require_GET
def order_detail(request, ref):
    order = get_object_or_404(
        Order.objects.select_related(
            "wilaya", "courier", "settlement_line__settlement"
        ).prefetch_related("items__variant__product", "history__changed_by"),
        public_ref=ref,
    )
    return render(
        request,
        "dashboard/orders/detail.html",
        {
            "order": order,
            "can_change": request.user.has_perm("orders.change_order"),
            "couriers": Courier.objects.filter(is_active=True),
        },
    )


@dashboard_view("orders.change_order")
@require_POST
def order_action(request, ref):
    order = get_object_or_404(Order, public_ref=ref)
    action = request.POST.get("action", "")
    note = request.POST.get("note", "").strip()[:300]
    user = request.user
    try:
        if action == "confirm":
            services.change_status(
                order, Status.CONFIRMED, user=user, note=note or "Confirmée par téléphone"
            )
        elif action == "failed_call":
            services.record_failed_call(order, user=user, note=note)
        elif action == "cancel":
            if not note:
                messages.error(request, _("Indiquez le motif de l'annulation."))
                return redirect("dashboard:order_detail", ref)
            services.change_status(order, Status.CANCELLED, user=user, note=note)
        elif action == "ship":
            tracking = request.POST.get("tracking_number", "").strip()[:60]
            couriers = Courier.objects.filter(is_active=True)
            courier = couriers.filter(pk=request.POST.get("courier") or 0).first()
            if courier is None and couriers.exists():
                messages.error(request, _("Choisissez le livreur."))
                return redirect("dashboard:order_detail", ref)
            services.change_status(
                order,
                Status.SHIPPED,
                user=user,
                note=note,
                tracking_number=tracking,
                courier=courier,
            )
        elif action == "deliver":
            services.change_status(order, Status.DELIVERED, user=user, note=note)
        elif action == "return":
            restock = request.POST.get("restock") == "oui"
            services.change_status(
                order,
                Status.RETURNED,
                user=user,
                restock=restock,
                note=note or ("Retour remis en stock" if restock else "Retour endommagé"),
            )
        elif action == "note":
            Order.objects.filter(pk=order.pk).update(
                internal_note=request.POST.get("internal_note", "")[:2000]
            )
        else:
            messages.error(request, _("Action inconnue."))
            return redirect("dashboard:order_detail", ref)
    except services.InvalidTransition:
        messages.error(
            request, _("Cette action n'est plus possible : la commande a changé de statut.")
        )
        return redirect("dashboard:order_detail", ref)

    record(request, f"commande : {action}", order, changes={"note": note} if note else None)
    messages.success(request, _("Commande mise à jour."))
    return redirect("dashboard:order_detail", ref)


@dashboard_view("orders.view_order")
@require_GET
def order_slip(request, ref):
    order = get_object_or_404(
        Order.objects.select_related(
            "wilaya", "courier", "settlement_line__settlement"
        ).prefetch_related("items"),
        public_ref=ref,
    )
    record(request, "bon de livraison imprimé", order)
    return render(request, "dashboard/orders/slip.html", {"order": order})


def csv_safe(value):
    """Stop spreadsheet formula injection: a cell must never start with = + - @ or a tab."""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@dashboard_view("orders.export_order")
@require_GET
def order_export(request):
    _, qs, status = filtered_orders(request.GET)
    if status:
        qs = qs.filter(status=status)
    with_contact = request.GET.get("contact") == "oui"

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    response["Content-Disposition"] = f'attachment; filename="commandes-{stamp}.csv"'
    response.write("﻿")  # BOM so Excel reads UTF-8
    writer = csv.writer(response, delimiter=";")
    header = [
        "reference",
        "date",
        "statut",
        "wilaya",
        "commune",
        "livraison",
        "articles",
        "sous_total",
        "remises",
        "frais_livraison",
        "total",
        "source",
    ]
    if with_contact:
        header[3:3] = ["client", "telephone", "adresse"]
    writer.writerow(header)
    count = 0
    for o in qs.order_by("created_at").annotate(n_items=Count("items")):
        row = [
            o.public_ref,
            timezone.localtime(o.created_at).strftime("%Y-%m-%d %H:%M"),
            o.get_status_display(),
            o.wilaya.name_fr,
            o.commune_name,
            o.get_delivery_type_display(),
            o.n_items,
            o.subtotal,
            o.discount_total,
            o.delivery_fee,
            o.total,
            o.utm_source or o.referrer_domain,
        ]
        if with_contact:
            row[3:3] = [o.customer_name, o.phone, o.address]
        writer.writerow([csv_safe(v) for v in row])
        count += 1
    record(
        request,
        "export des commandes",
        changes={"lignes": count, "coordonnees": with_contact, "filtres": request.GET.dict()},
    )
    return response

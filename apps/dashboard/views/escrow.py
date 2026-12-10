from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST

from apps.escrow import services as escrow_services
from apps.escrow.models import EscrowTransaction, WhatsAppNotification

from ..access import dashboard_view
from ..scoping import scope_escrow

PAGE_SIZE = 30
EStatus = EscrowTransaction.Status


@dashboard_view("orders.view_order")
@require_GET
def escrow_wallet(request):
    """Tenant-scoped read-only escrow summary for sellers (totals per status category only)."""
    base_qs = scope_escrow(EscrowTransaction.objects.all(), request.user)

    zero = Decimal("0.00")
    by_status = {
        row["status"]: row
        for row in base_qs.values("status").annotate(
            count=Count("pk"),
            gross=Sum("gross_amount"),
            fee=Sum("platform_fee"),
            net=Sum("seller_net_amount"),
        )
    }

    status_rows = []
    total_count = 0
    total_gross = zero
    total_fee = zero
    total_net = zero
    for value, label in EStatus.choices:
        agg = by_status.get(value)
        count = agg["count"] if agg else 0
        gross = (agg["gross"] if agg else None) or zero
        fee = (agg["fee"] if agg else None) or zero
        net = (agg["net"] if agg else None) or zero
        status_rows.append(
            {
                "value": value,
                "label": label,
                "count": count,
                "gross": gross,
                "fee": fee,
                "net": net,
            }
        )
        total_count += count
        total_gross += gross
        total_fee += fee
        total_net += net

    def _net(status_val):
        agg = by_status.get(status_val)
        return (agg["net"] if agg else None) or zero

    def _count(status_val):
        agg = by_status.get(status_val)
        return agg["count"] if agg else 0

    platform_fees = ((by_status.get(EStatus.RELEASED) or {}).get("fee") or zero) + (
        (by_status.get(EStatus.PAID_OUT) or {}).get("fee") or zero
    )

    return render(
        request,
        "dashboard/escrow/wallet.html",
        {
            "status_rows": status_rows,
            "total_count": total_count,
            "total_gross": total_gross,
            "total_fee": total_fee,
            "total_net": total_net,
            "awaiting_net": _net(EStatus.AWAITING_DEPOSIT),
            "awaiting_count": _count(EStatus.AWAITING_DEPOSIT),
            "held_net": _net(EStatus.FUNDS_HELD),
            "held_count": _count(EStatus.FUNDS_HELD),
            "released_net": _net(EStatus.RELEASED),
            "released_count": _count(EStatus.RELEASED),
            "paid_out_net": _net(EStatus.PAID_OUT),
            "paid_out_count": _count(EStatus.PAID_OUT),
            "platform_fees": platform_fees,
            "commission_pct": (settings.ESCROW_COMMISSION_RATE * Decimal("100")).quantize(
                Decimal("0.1")
            ),
        },
    )


@dashboard_view("accounts.manage_team")
@require_GET
def escrow_admin(request):
    """Superuser-only platform escrow console: confirm deposits, resolve disputes, pay sellers."""
    if not request.user.is_superuser:
        raise PermissionDenied

    base_qs = EscrowTransaction.objects.select_related("order", "owner")
    status_filter = request.GET.get("statut", "")
    if status_filter not in EStatus.values:
        status_filter = ""
    q = request.GET.get("q", "").strip()[:80]

    counts = dict(base_qs.values_list("status").annotate(n=Count("pk")).values_list("status", "n"))
    tabs = [
        {"value": value, "label": label, "count": counts.get(value, 0)}
        for value, label in EStatus.choices
    ]

    qs = base_qs
    if status_filter:
        qs = qs.filter(status=status_filter)
    if q:
        qs = qs.filter(
            Q(order__public_ref__iexact=q.upper())
            | Q(owner__seller_code__iexact=q)
            | Q(payment_reference__icontains=q)
            | Q(payout_reference__icontains=q)
        )

    totals = base_qs.aggregate(
        awaiting_gross=Sum("gross_amount", filter=Q(status=EStatus.AWAITING_DEPOSIT)),
        held_gross=Sum("gross_amount", filter=Q(status=EStatus.FUNDS_HELD)),
        to_payout_net=Sum("seller_net_amount", filter=Q(status=EStatus.RELEASED)),
        fees_earned=Sum("platform_fee", filter=Q(status__in=[EStatus.RELEASED, EStatus.PAID_OUT])),
    )

    page = Paginator(qs.order_by("-created_at", "-pk"), PAGE_SIZE).get_page(request.GET.get("page"))
    whatsapp_logs = WhatsAppNotification.objects.select_related("order")[:20]

    return render(
        request,
        "dashboard/escrow/admin_list.html",
        {
            "page_obj": page,
            "tabs": tabs,
            "status_filter": status_filter,
            "q": q,
            "all_count": sum(counts.values()),
            "awaiting_gross": totals["awaiting_gross"] or Decimal("0.00"),
            "held_gross": totals["held_gross"] or Decimal("0.00"),
            "to_payout_net": totals["to_payout_net"] or Decimal("0.00"),
            "fees_earned": totals["fees_earned"] or Decimal("0.00"),
            "whatsapp_logs": whatsapp_logs,
        },
    )


@dashboard_view("accounts.manage_team")
@require_POST
def escrow_admin_action(request, pk):
    """Superuser-only state transitions on platform escrow transactions."""
    if not request.user.is_superuser:
        raise PermissionDenied

    escrow = get_object_or_404(EscrowTransaction.objects.select_related("order", "owner"), pk=pk)
    action = request.POST.get("action", "")
    note = request.POST.get("note", "").strip()[:300]
    ref = request.POST.get("reference", "").strip()[:120]

    try:
        if action == "confirm_deposit":
            escrow_services.confirm_deposit_received(
                escrow,
                admin_user=request.user,
                payment_reference=ref,
                note=note,
                request=request,
            )
            messages.success(
                request,
                _(
                    "Dépôt confirmé pour %(ref)s. Les fonds sont sécurisés, la commande est "
                    "prête à expédier et le client a reçu la confirmation sur WhatsApp."
                )
                % {"ref": escrow.order.public_ref},
            )
        elif action == "resolve_refund":
            escrow_services.admin_resolve_dispute(
                escrow,
                decision="refund",
                admin_user=request.user,
                note=note,
                request=request,
            )
            messages.success(
                request,
                _("Litige résolu : remboursement enregistré pour %(ref)s.")
                % {"ref": escrow.order.public_ref},
            )
        elif action == "resolve_release":
            escrow_services.admin_resolve_dispute(
                escrow,
                decision="release",
                admin_user=request.user,
                note=note,
                request=request,
            )
            messages.success(
                request,
                _("Litige résolu : fonds libérés au vendeur pour %(ref)s.")
                % {"ref": escrow.order.public_ref},
            )
        elif action == "mark_paid_out":
            escrow_services.admin_mark_paid_out(
                escrow,
                admin_user=request.user,
                payout_reference=ref,
                note=note,
                request=request,
            )
            messages.success(
                request,
                _("Versement vendeur enregistré pour %(ref)s.") % {"ref": escrow.order.public_ref},
            )
        else:
            messages.error(request, _("Action inconnue."))
    except escrow_services.EscrowError as exc:
        messages.error(request, str(exc))

    return redirect("dashboard:escrow_admin")


@dashboard_view("accounts.manage_team")
@require_GET
def escrow_receipt_download(request, pk):
    """Superuser-only viewer for a buyer's uploaded payment receipt PDF."""
    if not request.user.is_superuser:
        raise PermissionDenied
    escrow = get_object_or_404(EscrowTransaction.objects.select_related("order"), pk=pk)
    if not escrow.payment_receipt:
        raise Http404
    try:
        file_handle = escrow.payment_receipt.open("rb")
    except FileNotFoundError as exc:
        raise Http404 from exc
    response = FileResponse(file_handle, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="recu-{escrow.order.public_ref}.pdf"'
    response["Cache-Control"] = "no-store, private"
    return response

"""Erasing customer details: by retention rules (purge_personal_data) or on request
(anonymize_customer). Amounts, items, wilaya and commune stay for accounting and statistics."""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Order, OrderStatusHistory

ANONYMOUS = "Client anonymisé"
Status = Order.Status


@transaction.atomic
def anonymize(orders):
    """Erase the personal details of the given orders. Open orders are never touched."""
    orders = orders.exclude(status__in=Order.OPEN_STATUSES).filter(anonymized_at__isnull=True)
    ids = list(orders.values_list("pk", flat=True))
    if not ids:
        return 0
    Order.objects.filter(pk__in=ids).update(
        customer_name=ANONYMOUS,
        phone="",
        address="",
        customer_note="",
        internal_note="",
        cancel_reason="",
        flag_reason="",
        ip_hash="",
        anonymized_at=timezone.now(),
    )
    # Manager notes in the history may quote the customer: drop them too.
    OrderStatusHistory.objects.filter(order_id__in=ids).update(note="")
    return len(ids)


def due_for_anonymization(now=None):
    now = now or timezone.now()
    cancelled_before = now - timedelta(days=settings.RETENTION_CANCELLED_ORDER_DAYS)
    completed_before = now - timedelta(days=settings.RETENTION_COMPLETED_ORDER_DAYS)
    pending = Order.objects.filter(anonymized_at__isnull=True)
    return {
        "cancelled": pending.filter(status=Status.CANCELLED, cancelled_at__lt=cancelled_before),
        "delivered": pending.filter(status=Status.DELIVERED, delivered_at__lt=completed_before),
        "returned": pending.filter(status=Status.RETURNED, returned_at__lt=completed_before),
    }


def stale_ip_hashes(now=None):
    cutoff = (now or timezone.now()) - timedelta(days=settings.RETENTION_IP_HASH_DAYS)
    return Order.objects.filter(created_at__lt=cutoff).exclude(ip_hash="")

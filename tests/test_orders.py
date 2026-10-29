from datetime import timedelta
from decimal import Decimal

import pytest
from django.core import mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.orders import services
from apps.orders.forms import normalize_phone
from apps.orders.models import REF_ALPHABET, Order, hash_token

pytestmark = pytest.mark.django_db
Status = Order.Status


def test_order_uses_database_prices_and_snapshots_the_lines(stocked, customer):
    variant = stocked(qty=5, price=11500, sale=8900)
    variant.cost_price = Decimal(6000)
    variant.save()

    order, token = services.place_order(lines=[(variant.pk, 2)], customer=customer)

    item = order.items.get()
    assert (item.unit_price, item.unit_regular_price, item.unit_cost) == (8900, 11500, 6000)
    assert (item.product_name, item.sku, item.line_total) == ("Casque", variant.sku, 17800)
    assert (order.subtotal, order.discount_total, order.delivery_fee, order.total) == (
        17800,
        5200,
        400,
        18200,
    )
    assert order.token_hash == hash_token(token) and token not in order.token_hash
    assert set(order.public_ref.replace("-", "")) <= set(REF_ALPHABET)
    assert [h.to_status for h in order.history.all()] == [Status.NEW]

    # Later catalog edits never change the order.
    variant.product.name, variant.price, variant.sale_price = "Renamed", 99999, None
    variant.product.save()
    variant.save()
    item.refresh_from_db()
    assert (item.product_name, item.unit_price) == ("Casque", 8900)


def test_stopdesk_fee_is_used_when_chosen(stocked, customer):
    order, _ = services.place_order(
        lines=[(stocked().pk, 1)], customer={**customer, "delivery_type": "stopdesk"}
    )
    assert order.delivery_fee == 250


def test_undeliverable_wilaya_or_missing_fee_is_rejected(stocked, customer, wilaya):
    wilaya.stopdesk_fee = None
    wilaya.save()
    with pytest.raises(services.OrderRejected):
        services.place_order(
            lines=[(stocked().pk, 1)], customer={**customer, "delivery_type": "stopdesk"}
        )


def test_unpublished_product_cannot_be_ordered(stocked, customer):
    variant = stocked()
    variant.product.status = "draft"
    variant.product.save()
    with pytest.raises(services.UnavailableItems):
        services.place_order(lines=[(variant.pk, 1)], customer=customer)


def test_second_open_order_from_same_phone_is_flagged(stocked, customer):
    variant = stocked(qty=10)
    first, _ = services.place_order(lines=[(variant.pk, 1)], customer=customer)
    second, _ = services.place_order(lines=[(variant.pk, 1)], customer=customer)
    assert not first.is_flagged
    assert second.is_flagged and "téléphone" in second.flag_reason


def test_too_many_open_orders_per_phone_are_refused(stocked, customer, settings):
    settings.ORDER_MAX_OPEN_PER_PHONE = 2
    variant = stocked(qty=10)
    for _ in range(2):
        services.place_order(lines=[(variant.pk, 1)], customer=customer)
    with pytest.raises(services.OrderRejected, match="déjà des commandes"):
        services.place_order(lines=[(variant.pk, 1)], customer=customer)


def test_too_many_orders_per_ip_are_refused(stocked, customer, settings):
    settings.ORDER_MAX_PER_IP_PER_HOUR = 2
    variant = stocked(qty=10)
    for i in range(2):
        services.place_order(
            lines=[(variant.pk, 1)], customer={**customer, "phone": f"066100000{i}"}, ip_hash="h"
        )
    with pytest.raises(services.OrderRejected, match="connexion"):
        services.place_order(
            lines=[(variant.pk, 1)], customer={**customer, "phone": "0770000000"}, ip_hash="h"
        )


@pytest.mark.parametrize(
    "start, target",
    [
        (Status.NEW, Status.SHIPPED),
        (Status.NEW, Status.DELIVERED),
        (Status.CONFIRMED, Status.DELIVERED),
        (Status.CANCELLED, Status.CONFIRMED),
        (Status.DELIVERED, Status.CANCELLED),
    ],
)
def test_invalid_transitions_are_refused(stocked, customer, start, target):
    order, _ = services.place_order(lines=[(stocked().pk, 1)], customer=customer)
    Order.objects.filter(pk=order.pk).update(status=start)
    with pytest.raises(services.InvalidTransition):
        services.change_status(order, target)


def test_transitions_set_timestamps_and_history(stocked, customer):
    order, _ = services.place_order(lines=[(stocked().pk, 1)], customer=customer)
    order = services.change_status(order, Status.CONFIRMED, note="OK au téléphone")
    order = services.record_failed_call(order)
    assert order.confirmed_at is not None
    assert order.call_attempts == 1
    notes = list(order.history.values_list("note", flat=True))
    assert notes == ["Commande reçue", "OK au téléphone", "Appel sans réponse"]


def test_unconfirmed_orders_expire_and_release_stock(stocked, customer):
    variant = stocked(qty=2)
    old, _ = services.place_order(lines=[(variant.pk, 1)], customer=customer)
    confirmed, _ = services.place_order(
        lines=[(variant.pk, 1)], customer={**customer, "phone": "0770000000"}
    )
    services.change_status(confirmed, Status.CONFIRMED)
    Order.objects.update(created_at=timezone.now() - timedelta(hours=100))

    assert services.expire_unconfirmed(older_than=timedelta(hours=72)) == 1
    old.refresh_from_db()
    variant.refresh_from_db()
    assert old.status == Status.CANCELLED
    assert variant.qty_reserved == 1


def test_manager_email_contains_no_customer_details(
    stocked, customer, settings, django_capture_on_commit_callbacks
):
    settings.ORDER_NOTIFICATION_EMAILS = ["gerant@example.com"]
    with django_capture_on_commit_callbacks(execute=True):
        order, _ = services.place_order(lines=[(stocked().pk, 1)], customer=customer)
    assert len(mail.outbox) == 1
    body = mail.outbox[0].subject + mail.outbox[0].body
    assert order.public_ref in body
    for private in (customer["phone"], customer["customer_name"], customer["address"]):
        assert private not in body


def test_database_rejects_totals_that_do_not_add_up(stocked, customer):
    order, _ = services.place_order(lines=[(stocked().pk, 1)], customer=customer)
    with pytest.raises(IntegrityError), transaction.atomic():
        Order.objects.filter(pk=order.pk).update(total=1)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("0661000512", "0661000512"),
        ("06 61 00 05 12", "0661000512"),
        ("+213 661 00 05 12", "0661000512"),
        ("00213-770-11-22-33", "0770112233"),
        ("0561.12.34.56", "0561123456"),
        ("021 23 45 67", None),
        ("0861000512", None),
        ("066100051", None),
        ("abc", None),
    ],
)
def test_phone_normalization(raw, expected):
    assert normalize_phone(raw) == expected


def test_masked_phone():
    assert Order(phone="0661000512").masked_phone == "06 •• •• •5 12"

import threading

import pytest
from django.contrib.auth import get_user_model
from django.db import connection

from apps.inventory import services as stock
from apps.inventory.models import StockMovement
from apps.orders import services as orders
from apps.orders.models import Order

pytestmark = pytest.mark.django_db
Reason = StockMovement.Reason


def place(variant, customer, qty=1):
    order, _ = orders.place_order(lines=[(variant.pk, qty)], customer=customer)
    return order


def test_reserve_is_all_or_nothing(stocked, customer):
    plenty, scarce = stocked(qty=10, name="A"), stocked(qty=1, name="B")
    with pytest.raises(stock.InsufficientStock):
        orders.place_order(lines=[(plenty.pk, 2), (scarce.pk, 2)], customer=customer)

    plenty.refresh_from_db()
    assert plenty.qty_reserved == 0
    assert not Order.objects.exists()
    assert not StockMovement.objects.filter(reason=Reason.ORDER_RESERVED).exists()


def test_order_lifecycle_moves_stock_and_writes_the_ledger(stocked, customer):
    variant = stocked(qty=5)
    order = place(variant, customer, qty=2)
    variant.refresh_from_db()
    assert (variant.qty_on_hand, variant.qty_reserved, variant.available) == (5, 2, 3)

    orders.change_status(order, Order.Status.CONFIRMED)
    orders.change_status(order, Order.Status.SHIPPED, tracking_number="T-1")
    variant.refresh_from_db()
    assert (variant.qty_on_hand, variant.qty_reserved) == (3, 0)

    orders.change_status(order, Order.Status.RETURNED, restock=True)
    variant.refresh_from_db()
    assert variant.qty_on_hand == 5

    reasons = list(variant.movements.order_by("pk").values_list("reason", flat=True))
    assert reasons == [
        Reason.RECEIPT,
        Reason.ORDER_RESERVED,
        Reason.ORDER_SHIPPED,
        Reason.RETURN_RESTOCKED,
    ]
    last = variant.movements.order_by("-pk").first()
    assert (last.on_hand_after, last.reserved_after, last.order) == (5, 0, order)


def test_cancelling_releases_the_reservation(stocked, customer):
    variant = stocked(qty=3)
    order = place(variant, customer, qty=3)
    orders.change_status(order, Order.Status.CANCELLED, note="Client injoignable")
    variant.refresh_from_db()
    assert (variant.qty_on_hand, variant.qty_reserved) == (3, 0)


def test_damaged_return_is_logged_without_restocking(stocked, customer):
    variant = stocked(qty=2)
    order = place(variant, customer)
    orders.change_status(order, Order.Status.CONFIRMED)
    orders.change_status(order, Order.Status.SHIPPED)
    orders.change_status(order, Order.Status.RETURNED, restock=False, note="Écran cassé")
    variant.refresh_from_db()
    assert variant.qty_on_hand == 1
    assert variant.movements.filter(reason=Reason.RETURN_DAMAGED, delta_on_hand=0).exists()


@pytest.mark.parametrize(
    "delta, reason, note, message",
    [
        (5, "correction", " ", "motif"),
        (0, "receipt", "x", "différente de 0"),
        (-1, "receipt", "x", "sens"),
        (1, "loss", "x", "sens"),
        (5, "order_reserved", "x", "non autorisé"),
    ],
)
def test_manual_adjustments_are_validated(stocked, delta, reason, note, message):
    variant = stocked(qty=5)
    with pytest.raises(stock.StockError, match=message):
        stock.adjust(variant.pk, delta, reason, user=None, note=note)


def test_adjustment_cannot_remove_reserved_stock(stocked, customer):
    variant = stocked(qty=3)
    place(variant, customer, qty=2)
    with pytest.raises(stock.StockError, match="réservée"):
        stock.adjust(variant.pk, -2, "loss", user=None, note="casse")
    stock.adjust(variant.pk, -1, "loss", user=None, note="casse")
    variant.refresh_from_db()
    assert (variant.qty_on_hand, variant.qty_reserved) == (2, 2)


def test_adjustment_records_who_did_it(stocked):
    user = get_user_model().objects.create_user("gerant")
    variant = stocked(qty=0)
    movement = stock.adjust(variant.pk, 12, "receipt", user=user, note="Fournisseur X")
    assert (movement.created_by, movement.on_hand_after, movement.note) == (
        user,
        12,
        "Fournisseur X",
    )


def test_movements_cannot_be_edited_or_deleted(stocked):
    movement = stocked(qty=1).movements.get()
    movement.note = "changed"
    with pytest.raises(ValueError):
        movement.save()
    with pytest.raises(ValueError):
        movement.delete()


@pytest.mark.django_db(transaction=True)
def test_two_customers_racing_for_the_last_unit_cannot_both_get_it(stocked, customer):
    variant = stocked(qty=1)
    barrier = threading.Barrier(2)
    results = []

    def buy(phone):
        try:
            barrier.wait()
            orders.place_order(lines=[(variant.pk, 1)], customer={**customer, "phone": phone})
            results.append("ok")
        except stock.InsufficientStock:
            results.append("sold out")
        finally:
            connection.close()

    threads = [threading.Thread(target=buy, args=(p,)) for p in ("0661000001", "0661000002")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(results) == ["ok", "sold out"]
    variant.refresh_from_db()
    assert (variant.qty_on_hand, variant.qty_reserved) == (1, 1)
    assert Order.objects.count() == 1

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.roles import MANAGER
from apps.audit.models import AuditLog
from apps.finance import services as finance
from apps.finance.models import Courier, CourierSettlement, Expense
from apps.orders import services as orders
from apps.orders.models import Order

from .conftest import login_verified, make_manager

pytestmark = pytest.mark.django_db
Status = Order.Status
TODAY = timezone.localdate()


@pytest.fixture
def courier(db):
    return Courier.objects.create(name="Livreur A", default_return_fee=Decimal(200))


@pytest.fixture
def make_order(stocked, customer, courier):
    """Create an order and walk it to `status` through the real workflow."""
    counter = iter(range(10, 99))

    def make(status=Status.NEW, price=10000, cost=6000, qty=1, via=courier):
        variant = stocked(qty=10, price=price, name=f"P{next(counter)}")
        variant.cost_price = Decimal(cost) if cost is not None else None
        variant.save()
        order, _ = orders.place_order(
            lines=[(variant.pk, qty)], customer={**customer, "phone": f"06610000{next(counter)}"}
        )
        path = {
            Status.CONFIRMED: [Status.CONFIRMED],
            Status.SHIPPED: [Status.CONFIRMED, Status.SHIPPED],
            Status.DELIVERED: [Status.CONFIRMED, Status.SHIPPED, Status.DELIVERED],
            Status.RETURNED: [Status.CONFIRMED, Status.SHIPPED, Status.RETURNED],
        }.get(status, [])
        for step in path:
            order = orders.change_status(order, step, courier=via)
        return order

    return make


def settle(courier, lines, net):
    return finance.record_settlement(
        courier=courier,
        received_on=TODAY,
        net_received=Decimal(net),
        reference="V-1",
        note="",
        lines=lines,
        user=None,
    )


def test_money_stages_and_estimated_profit(make_order, courier):
    delivered = make_order(Status.DELIVERED, price=10000, cost=6000)  # total 10 400
    returned = make_order(Status.RETURNED)
    make_order(Status.NEW)
    Expense.objects.create(spent_on=TODAY, category="ads", amount=Decimal(1000), label="Pub")

    s = finance.summary(TODAY.replace(day=1), TODAY)
    stages = {st["key"]: st for st in s.stages}
    assert stages["submitted"]["count"] == 3
    assert stages["confirmed"]["count"] == 2
    assert (stages["delivered"]["count"], s.revenue) == (1, Decimal(10400))
    assert s.cogs == Decimal(6000)
    assert s.unsettled_delivered == 1 and not s.is_complete
    assert s.collected_net == 0

    settle(
        courier,
        [(delivered, Decimal(10400), Decimal(400), 0), (returned, 0, Decimal(300), Decimal(200))],
        9500,
    )
    s = finance.summary(TODAY.replace(day=1), TODAY)
    assert s.courier_fees == Decimal(400)
    assert s.return_fees == Decimal(500)
    assert s.collected_net == Decimal(9500)
    assert s.expenses == Decimal(1000)
    assert s.profit == Decimal(10400 - 6000 - 400 - 500 - 1000)
    assert s.is_complete


def test_missing_costs_make_the_estimate_incomplete(make_order):
    make_order(Status.DELIVERED, cost=None)
    s = finance.summary(TODAY.replace(day=1), TODAY)
    assert s.items_without_cost == 1 and not s.is_complete


def test_orders_outside_the_period_are_not_counted(make_order):
    order = make_order(Status.DELIVERED)
    Order.objects.filter(pk=order.pk).update(delivered_at=timezone.now() - timedelta(days=70))
    assert finance.summary(TODAY - timedelta(days=6), TODAY).revenue == 0


def test_money_with_couriers_lists_unsettled_deliveries(make_order, courier):
    other = Courier.objects.create(name="Livreur B")
    a1 = make_order(Status.DELIVERED)
    make_order(Status.DELIVERED, via=other)
    make_order(Status.RETURNED)  # returned parcels carry no cash
    rows = {r["name"]: r for r in finance.money_with_couriers()}
    assert rows["Livreur A"]["parcels"] == 1 and rows["Livreur B"]["parcels"] == 1

    settle(courier, [(a1, a1.total, 0, 0)], a1.total)
    assert "Livreur A" not in {r["name"] for r in finance.money_with_couriers()}


def test_settlement_rules(make_order, courier):
    other = Courier.objects.create(name="Livreur B")
    delivered = make_order(Status.DELIVERED)
    returned = make_order(Status.RETURNED)
    foreign = make_order(Status.DELIVERED, via=other)
    pending = make_order(Status.SHIPPED)

    with pytest.raises(finance.SettlementError):
        settle(courier, [], 0)
    for bad in (foreign, pending):
        with pytest.raises(finance.SettlementError):
            settle(courier, [(bad, bad.total, 0, 0)], 0)

    # Returned parcels never count as cash; delivered ones never carry a return fee.
    st = settle(courier, [(delivered, delivered.total, 400, 999), (returned, 5000, 300, 200)], 0)
    lines = {line.order_id: line for line in st.lines.all()}
    assert lines[delivered.pk].return_fee == 0
    assert lines[returned.pk].amount_collected == 0
    assert st.totals()["expected_net"] == delivered.total - 900

    with pytest.raises(finance.SettlementError):
        settle(courier, [(delivered, delivered.total, 0, 0)], 0)


def test_previous_month_preset():
    presets = finance.period_presets(date(2026, 3, 15))
    assert presets["mois-precedent"][1:] == (date(2026, 2, 1), date(2026, 2, 28))
    assert presets["mois"][1:] == (date(2026, 3, 1), date(2026, 3, 15))


# --- Screens -----------------------------------------------------------------------


def test_finance_pages_are_owner_only(client, courier):
    login_verified(client, make_manager("gerant", MANAGER))
    for path in (
        "/gestion/finances/",
        "/gestion/finances/versements/",
        "/gestion/finances/depenses/",
        "/gestion/finances/livreurs/",
        "/gestion/finances/versements/nouveau/",
    ):
        assert client.get(path).status_code == 403, path


def test_summary_page(client, owner, make_order):
    make_order(Status.DELIVERED)
    html = client.get("/gestion/finances/?periode=30j").content.decode()
    assert "Bénéfice estimé" in html and "Livreur A" in html
    assert client.get("/gestion/finances/?du=2026-01-01&au=2026-01-31").status_code == 200
    assert client.get("/gestion/finances/?du=nope&au=x").status_code == 200


def test_record_settlement_from_the_dashboard(client, owner, make_order, courier):
    delivered = make_order(Status.DELIVERED)
    returned = make_order(Status.RETURNED)
    page = client.get(
        f"/gestion/finances/versements/nouveau/?livreur={courier.pk}"
    ).content.decode()
    assert delivered.public_ref in page and returned.public_ref in page
    assert 'value="200' in page  # default return fee proposed

    data = {
        "livreur": courier.pk,
        "received_on": TODAY.isoformat(),
        "reference": "V-77",
        "net_received": "9000",
        "note": "",
        f"o-{delivered.pk}-include": "on",
        f"o-{delivered.pk}-amount": str(delivered.total),
        f"o-{delivered.pk}-fee": "400",
        f"o-{delivered.pk}-return_fee": "0",
        f"o-{returned.pk}-include": "on",
        f"o-{returned.pk}-amount": "0",
        f"o-{returned.pk}-fee": "300",
        f"o-{returned.pk}-return_fee": "200",
    }
    response = client.post("/gestion/finances/versements/nouveau/", data)
    settlement = CourierSettlement.objects.get()
    assert response.url == f"/gestion/finances/versements/{settlement.pk}/"
    assert settlement.lines.count() == 2
    assert settlement.totals()["gap"] == Decimal(9000) - (delivered.total - 900)
    assert AuditLog.objects.filter(action="versement enregistré").exists()

    detail = client.get(response.url).content.decode()
    assert "V-77" in detail and delivered.public_ref in detail


def test_settlement_rejects_invalid_amounts(client, owner, make_order, courier):
    delivered = make_order(Status.DELIVERED)
    data = {
        "livreur": courier.pk,
        "received_on": TODAY.isoformat(),
        "net_received": "1",
        f"o-{delivered.pk}-include": "on",
        f"o-{delivered.pk}-amount": "-5",
        f"o-{delivered.pk}-fee": "abc",
        f"o-{delivered.pk}-return_fee": "0",
    }
    response = client.post("/gestion/finances/versements/nouveau/", data)
    assert response.status_code == 200 and "invalide" in response.content.decode()
    assert not CourierSettlement.objects.exists()


def test_shipping_requires_a_courier_once_couriers_exist(client, owner, make_order, courier):
    order = make_order(Status.CONFIRMED)
    url = f"/gestion/commandes/{order.public_ref}/action/"
    client.post(url, {"action": "ship"})
    order.refresh_from_db()
    assert order.status == Status.CONFIRMED
    client.post(url, {"action": "ship", "courier": courier.pk, "tracking_number": "T1"})
    order.refresh_from_db()
    assert (order.status, order.courier) == (Status.SHIPPED, courier)


def test_expenses_crud_is_audited(client, owner):
    client.post(
        "/gestion/finances/depenses/nouvelle/",
        {
            "spent_on": TODAY.isoformat(),
            "category": "ads",
            "label": "Pub Facebook",
            "amount": "3500",
        },
    )
    expense = Expense.objects.get()
    assert expense.recorded_by == owner
    client.post(
        f"/gestion/finances/depenses/{expense.pk}/",
        {
            "spent_on": TODAY.isoformat(),
            "category": "ads",
            "label": "Pub Facebook",
            "amount": "4000",
        },
    )
    expense.refresh_from_db()
    assert expense.amount == 4000
    rejected = client.post(
        "/gestion/finances/depenses/nouvelle/",
        {"spent_on": TODAY.isoformat(), "category": "ads", "label": "x", "amount": "-1"},
    )
    assert rejected.status_code == 200
    client.post(f"/gestion/finances/depenses/{expense.pk}/supprimer/")
    assert not Expense.objects.exists()
    actions = set(AuditLog.objects.values_list("action", flat=True))
    assert {"dépense ajoutée", "dépense modifiée", "dépense supprimée"} <= actions


def test_courier_management(client, owner):
    client.post(
        "/gestion/finances/livreurs/nouveau/",
        {"name": "Livreur C", "default_return_fee": "", "notes": "", "is_active": "on"},
    )
    assert Courier.objects.filter(name="Livreur C").exists()

import pytest
from django.urls import reverse

from apps.accounts.roles import OWNER
from apps.dashboard import urls as dashboard_urls

from .conftest import login_verified, make_manager

pytestmark = pytest.mark.django_db

# Labels that must never appear untranslated in the Arabic dashboard (menu and common words).
FRENCH_LEFTOVERS = ["Accueil", "Commandes</a>", "Se déconnecter", "Mon compte", "Enregistrer<"]


def switch(client, language, next_url="/gestion/"):
    return client.post("/gestion/langue/", {"language": language, "next": next_url})


def test_switch_sets_the_cookie_and_returns_to_the_page(client):
    response = switch(client, "ar", "/gestion/commandes/?statut=new")
    assert response.url == "/gestion/commandes/?statut=new"
    cookie = response.cookies["dashboard_lang"]
    assert cookie.value == "ar" and cookie["httponly"]


def test_switch_ignores_unknown_languages_and_foreign_redirects(client):
    response = switch(client, "xx", "https://evil.example/")
    assert response.url == reverse("dashboard:home")
    assert "dashboard_lang" not in response.cookies


def test_sign_in_page_in_arabic(client):
    client.cookies["dashboard_lang"] = "ar"
    html = client.get("/gestion/connexion/").content.decode()
    assert 'lang="ar" dir="rtl"' in html
    assert "تسجيل الدخول" in html and "كلمة السر" in html
    assert "Français" in html  # the switch back


def test_every_dashboard_page_renders_in_arabic(client, stocked, customer):
    from apps.finance.models import Courier, CourierSettlement, Expense
    from apps.orders import services

    order, _token = services.place_order(lines=[(stocked(qty=5).pk, 1)], customer=customer)
    courier = Courier.objects.create(name="Livreur A")
    settlement = CourierSettlement.objects.create(
        courier=courier, received_on="2026-10-01", net_received=0
    )
    expense = Expense.objects.create(spent_on="2026-10-01", category="ads", amount=100, label="Pub")
    owner = make_manager("proprio", OWNER)
    login_verified(client, owner)
    client.cookies["dashboard_lang"] = "ar"

    for pattern in dashboard_urls.urlpatterns:
        if getattr(pattern.callback, "dashboard_auth", False) or pattern.name in {
            "order_action",
            "order_export",
            "product_photos",
            "product_photo",
            "team_reset_2fa",
            "account_backup_codes",
            "expense_delete",
        }:
            continue
        kwargs = {}
        for name in pattern.pattern.converters:
            if name == "ref":
                kwargs[name] = order.public_ref
            elif pattern.name == "settlement_detail":
                kwargs[name] = settlement.pk
            elif pattern.name == "expense_edit":
                kwargs[name] = expense.pk
            elif pattern.name == "courier_edit":
                kwargs[name] = courier.pk
            elif pattern.name == "team_edit":
                kwargs[name] = owner.pk
            elif pattern.name in {"product_edit"}:
                kwargs[name] = order.items.get().variant.product_id
            elif pattern.name in {"category_edit"}:
                kwargs[name] = order.items.get().variant.product.category_id
            elif pattern.name in {"brand_edit"}:
                kwargs[name] = order.items.get().variant.product.brand_id
            else:
                kwargs[name] = 1
        path = reverse(f"dashboard:{pattern.name}", kwargs=kwargs)
        response = client.get(path)
        assert response.status_code == 200, path
        html = response.content.decode()
        if pattern.name != "order_slip":
            assert 'dir="rtl"' in html, path
            for word in FRENCH_LEFTOVERS:
                assert word not in html, f"{path}: « {word} » not translated"


def test_order_page_translates_statuses_and_system_notes(client, stocked, customer):
    from apps.orders import services

    order, _token = services.place_order(lines=[(stocked().pk, 1)], customer=customer)
    login_verified(client, make_manager("proprio", OWNER))
    client.cookies["dashboard_lang"] = "ar"
    html = client.get(f"/gestion/commandes/{order.public_ref}/").content.decode()
    assert "جديدة" in html  # status "Nouvelle"
    assert "تم استلام الطلب" in html  # history note "Commande reçue"
    assert "Commande reçue" not in html


def test_dashboard_language_does_not_change_the_shop(client):
    client.cookies["dashboard_lang"] = "ar"
    assert 'lang="fr"' in client.get("/").content.decode()


def test_french_remains_the_default(client):
    login_verified(client, make_manager("proprio", OWNER))
    html = client.get("/gestion/").content.decode()
    assert 'lang="fr" dir="ltr"' in html and "Accueil" in html and "العربية" in html

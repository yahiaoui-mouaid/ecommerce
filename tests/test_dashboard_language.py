import pytest
from django.urls import reverse

from apps.accounts.roles import OWNER
from apps.dashboard import urls as dashboard_urls

from .conftest import login_verified, make_manager

pytestmark = pytest.mark.django_db

# Labels that must never appear untranslated in the Arabic dashboard (menu and common words).
FRENCH_LEFTOVERS = ["Accueil", "Commandes</a>", "Se déconnecter", "Mon compte", "Enregistrer<"]
# Labels and help texts of the forms (these were once missed by makemessages: `_l` strings).
FRENCH_LEFTOVERS += [
    "Variante",
    "Type de mouvement",
    "laisser vide",
    "Enregistré comme",
    "Obligatoire.",
]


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


def test_every_dashboard_page_renders_in_arabic(client, superadmin, stocked, customer):
    from django.utils import timezone

    from apps.orders import services
    from apps.trends.models import SocialMediaComment, SocialMediaPost, WinningProduct

    order, _token = services.place_order(lines=[(stocked(qty=5).pk, 1)], customer=customer)
    trend = WinningProduct.objects.create(
        slug="produit-tendance-ar", name="Produit Tendance", category_name="Tech"
    )
    trend_post = SocialMediaPost.objects.create(
        product=trend,
        platform=SocialMediaPost.Platform.TIKTOK,
        page_name="Page DZ",
        page_subscribers=5000,
        caption_excerpt="Extrait",
        likes_count=500,
        comments_count=80,
        is_cleaned=True,
        published_at=timezone.now(),
    )
    SocialMediaComment.objects.create(
        post=trend_post,
        author_handle="@amine_dz16",
        body="بشحال خويا؟",
        intent=SocialMediaComment.Intent.BUYING_INTENT,
        likes_count=5,
        is_cleaned=True,
        posted_at=timezone.now(),
    )
    client.cookies["dashboard_lang"] = "ar"

    for pattern in dashboard_urls.urlpatterns:
        if getattr(pattern.callback, "dashboard_auth", False) or pattern.name in {
            "order_action",
            "order_export",
            "escrow_admin_action",
            "escrow_receipt_download",
            "product_photos",
            "product_photo",
            "team_reset_2fa",
            "account_backup_codes",
        }:
            continue
        kwargs = {}
        for name in pattern.pattern.converters:
            if name == "ref":
                kwargs[name] = order.public_ref
            elif pattern.name == "team_edit":
                kwargs[name] = superadmin.pk
            elif pattern.name in {"product_edit"}:
                kwargs[name] = order.items.get().variant.product_id
            elif pattern.name in {"category_edit"}:
                kwargs[name] = order.items.get().variant.product.category_id
            elif pattern.name in {"brand_edit"}:
                kwargs[name] = order.items.get().variant.product.brand_id
            elif pattern.name in {"trend_detail", "trend_product_comments"}:
                kwargs[name] = trend.slug
            elif pattern.name == "trend_post_comments":
                kwargs[name] = trend.slug if name == "slug" else trend_post.pk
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

    owner = make_manager("proprio", OWNER)
    order, _token = services.place_order(lines=[(stocked(owner=owner).pk, 1)], customer=customer)
    login_verified(client, owner)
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


def test_stock_adjustment_form_in_arabic(client, stocked):
    owner = make_manager("proprio", OWNER)
    stocked(owner=owner)
    login_verified(client, owner)
    client.cookies["dashboard_lang"] = "ar"
    html = client.get(reverse("dashboard:stock_adjust")).content.decode()
    assert "نوع الحركة" in html and "استلام بضاعة (+)" in html and "Réception" not in html


def test_wilaya_names_follow_the_dashboard_language(client, stocked, customer):
    from apps.orders import services

    owner = make_manager("proprio", OWNER)
    services.place_order(lines=[(stocked(owner=owner).pk, 1)], customer=customer)
    login_verified(client, owner)
    client.cookies["dashboard_lang"] = "ar"
    html = client.get(reverse("dashboard:orders")).content.decode()
    assert "الجزائر" in html

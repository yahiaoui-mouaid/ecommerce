import html as html_lib
import re
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone, translation

from apps.accounts.roles import MANAGER, ORDER_AGENT, OWNER
from apps.trends import services as trend_services
from apps.trends.models import SocialMediaComment, SocialMediaPost, WholesaleOffer, WinningProduct

from .conftest import login_verified, make_manager

pytestmark = pytest.mark.django_db


def _make_product(slug="produit-test", name="Produit Test", category="Tech & Audio", **kwargs):
    defaults = {
        "summary": "Tendance locale test.",
        "estimated_price_min": Decimal("3500"),
        "estimated_price_max": Decimal("5000"),
        "raw_posts_scraped": 20,
        "spam_or_duplicate_removed": 12,
    }
    defaults.update(kwargs)
    return WinningProduct.objects.create(slug=slug, name=name, category_name=category, **defaults)


def _make_post(
    product,
    *,
    platform=SocialMediaPost.Platform.TIKTOK,
    page_name="Page DZ",
    subs=5000,
    likes=1000,
    comments=200,
    intent=120,
    days_ago=2,
    is_cleaned=True,
    caption="Offre disponible 58 wilayas.",
    post_url="https://example.invalid/demo/post/1",
):
    return SocialMediaPost.objects.create(
        product=product,
        platform=platform,
        page_name=page_name,
        page_handle="@pagedz",
        page_subscribers=subs,
        caption_excerpt=caption,
        likes_count=likes,
        comments_count=comments,
        buying_intent_comments=intent,
        is_cleaned=is_cleaned,
        published_at=timezone.now() - timedelta(days=days_ago),
        post_url=post_url,
    )


def test_trends_access_control(client):
    product = _make_product()
    _make_post(product)
    list_url = "/gestion/tendances/"
    detail_url = f"/gestion/tendances/{product.slug}/"

    # Unauthenticated visitors redirect to login.
    for url in (list_url, detail_url):
        resp = client.get(url)
        assert resp.status_code == 302
        assert resp.url.startswith("/gestion/connexion/")

    # Agent commandes lacks catalog.view_product -> 403.
    agent = make_manager("agent_trends", ORDER_AGENT)
    login_verified(client, agent)
    assert client.get(list_url).status_code == 403
    assert client.get(detail_url).status_code == 403

    # Manager and Owner (2FA-verified) both have access.
    manager = make_manager("manager_trends", MANAGER)
    login_verified(client, manager)
    assert client.get(list_url).status_code == 200
    assert client.get(detail_url).status_code == 200

    owner = make_manager("owner_trends", OWNER)
    login_verified(client, owner)
    list_resp = client.get(list_url)
    detail_resp = client.get(detail_url)
    assert list_resp.status_code == 200
    assert detail_resp.status_code == 200
    assert "Produits gagnants" in list_resp.content.decode()

    # "Ajouter à mon catalogue" pre-fills the product name on product_new.
    prefill = client.get("/gestion/produits/nouveau/?nom=Produit+Test")
    assert prefill.status_code == 200
    assert 'value="Produit Test"' in prefill.content.decode()


def test_exact_transparent_ratio_formula_and_uncleaned_exclusion(client, owner):
    viral_small = _make_product(slug="viral-small", name="Imprimante Poche Virale")
    huge_weak = _make_product(slug="huge-weak", name="Montre Grande Page")

    # Product 1: 2 posts -> total_likes=2500, total_comments=500, total_subs=5000
    # Product engagement = (2500 + 500) / 5000 * 100 = 60.0%
    p1 = _make_post(
        viral_small,
        page_name="Petite Page A",
        subs=2000,
        likes=1200,
        comments=200,  # Post 1 = (1200 + 200) / 2000 * 100 = 70.0%
        intent=140,
        days_ago=3,
        caption="Extrait propre petite page A",
    )
    p2 = _make_post(
        viral_small,
        page_name="Petite Page B",
        subs=3000,
        likes=1300,
        comments=300,  # Post 2 = (1300 + 300) / 3000 * 100 = 53.33%
        intent=160,
        days_ago=14,
        caption="Extrait propre petite page B",
    )

    # Product 2: huge page with more raw likes, weak ratio: (2600 + 400) / 200000 * 100 = 1.5%
    _make_post(
        huge_weak,
        page_name="Grande Page Généraliste",
        subs=200000,
        likes=2600,
        comments=400,
        intent=90,
        days_ago=4,
        caption="Extrait propre grande page",
    )
    # Uncleaned spam/giveaway post must be excluded everywhere.
    _make_post(
        huge_weak,
        page_name="Spam Bot Concours",
        subs=500,
        likes=9000,
        comments=5000,
        intent=0,
        is_cleaned=False,
        caption="CONCOURS SPAM EXCLU",
    )

    assert p1.engagement_vs_subs_pct == 70.0
    assert p2.engagement_vs_subs_pct == 53.33

    overview = trend_services.winning_products_overview(period="30j")
    assert [row["product"].slug for row in overview["ranked"]] == ["viral-small", "huge-weak"]
    top = overview["ranked"][0]
    assert top["total_likes"] == 2500
    assert top["total_comments"] == 500
    assert top["total_interactions"] == 3000
    assert top["total_subs"] == 5000
    assert top["product_engagement_pct"] == 60.0

    second = overview["ranked"][1]
    assert second["product_engagement_pct"] == 1.5
    assert second["post_count"] == 1

    # Detail analytics for viral_small verifies formula box, KPIs, and post period details.
    detail_html = client.get(f"/gestion/tendances/{viral_small.slug}/").content.decode()
    assert "Comment ce score est calculé" in detail_html
    assert "2\u00a0500" in detail_html  # total likes
    assert "500" in detail_html  # total comments
    assert "5\u00a0000" in detail_html  # total subs
    assert "60,0 %" in detail_html or "60.0 %" in detail_html
    assert "70,0 %" in detail_html or "70.0 %" in detail_html
    assert "53,3 %" in detail_html or "53.3 %" in detail_html
    assert "7 jours" in detail_html and "30 jours" in detail_html
    assert "Il y a " in detail_html
    assert "Publication nettoyée" in detail_html
    assert "Extrait propre petite page A" in detail_html
    assert "Extrait propre petite page B" in detail_html
    assert "https://example.invalid/demo/post/1" in detail_html

    # Uncleaned post never leaks onto huge_weak detail page.
    weak_detail = client.get(f"/gestion/tendances/{huge_weak.slug}/").content.decode()
    assert "Extrait propre grande page" in weak_detail
    assert "CONCOURS SPAM EXCLU" not in weak_detail
    assert "Spam Bot Concours" not in weak_detail


def test_overview_renders_every_product_as_clickable_card_without_table(client, owner, settings):
    settings.DEBUG = True
    call_command("seed_demo_trends", "--reset")

    resp = client.get("/gestion/tendances/?periode=30j")
    assert resp.status_code == 200
    html = resp.content.decode()

    # Unified clickable card grid — no secondary <table>.
    assert "<table" not in html.lower()
    cards = re.findall(r'data-product-card="([^"]+)"', html)
    expected_slugs = set(WinningProduct.objects.values_list("slug", flat=True))
    assert set(cards) == expected_slugs

    for slug in expected_slugs:
        assert f'href="/gestion/tendances/{slug}/?periode=30j"' in html
    assert "Voir les détails" in html
    assert "Total abonnés" in html


def test_period_platform_filtering_and_htmx_partials(client, owner, settings):
    settings.DEBUG = True
    call_command("seed_demo_trends", "--reset")

    top_7 = [
        r["product"].slug
        for r in trend_services.winning_products_overview(period="7j")["top_three"]
    ]
    top_30 = [
        r["product"].slug
        for r in trend_services.winning_products_overview(period="30j")["top_three"]
    ]
    top_90 = [
        r["product"].slug
        for r in trend_services.winning_products_overview(period="90j")["top_three"]
    ]
    assert len(top_7) == 3 and len(top_30) == 3 and len(top_90) == 3
    # Switching periods visibly changes the #1 winning product.
    assert top_7[0] != top_30[0]
    assert top_30[0] != top_90[0]

    # Platform filtering restricts posts & metrics to TikTok only.
    tt_overview = trend_services.winning_products_overview(period="30j", platform="tiktok")
    assert tt_overview["ranked"]
    for row in tt_overview["ranked"]:
        assert [p["code"] for p in row["platforms_present"]] == ["tiktok"]

    # HTMX partial on overview page omits full layout shell and sets Vary: HX-Request.
    hx_list = client.get(
        "/gestion/tendances/?periode=7j&plateforme=tiktok",
        headers={"HX-Request": "true"},
    )
    assert hx_list.status_code == 200
    assert "HX-Request" in hx_list["Vary"]
    hx_html = hx_list.content.decode()
    assert "<!doctype html>" not in hx_html.lower()
    assert "Classement des produits gagnants" in hx_html
    assert "data-product-card=" in hx_html

    # Detail page platform filter, sort, and HTMX partial.
    slug = top_7[0]
    hx_detail = client.get(
        f"/gestion/tendances/{slug}/?periode=90j&plateforme=tiktok&tri=likes",
        headers={"HX-Request": "true"},
    )
    assert hx_detail.status_code == 200
    assert "HX-Request" in hx_detail["Vary"]
    detail_html = hx_detail.content.decode()
    assert "<!doctype html>" not in detail_html.lower()
    assert "Comment ce score est calculé" in detail_html
    assert "TikTok" in detail_html

    # Sort order verification on detail analytics.
    product = WinningProduct.objects.get(slug=slug)
    by_likes = trend_services.winning_product_analytics(product=product, period="90j", sort="likes")
    like_counts = [r["post"].likes_count for r in by_likes["post_rows"]]
    assert like_counts == sorted(like_counts, reverse=True)

    by_comments = trend_services.winning_product_analytics(
        product=product, period="90j", sort="comments"
    )
    comment_counts = [r["post"].comments_count for r in by_comments["post_rows"]]
    assert comment_counts == sorted(comment_counts, reverse=True)


def test_seed_demo_trends_debug_guard_and_idempotency(settings):
    settings.DEBUG = False
    with pytest.raises(CommandError):
        call_command("seed_demo_trends")
    with pytest.raises(CommandError):
        call_command("seed_demo_trends", "--reset")
    assert WinningProduct.objects.count() == 0

    settings.DEBUG = True
    call_command("seed_demo_trends")
    product_count = WinningProduct.objects.count()
    post_count = SocialMediaPost.objects.count()
    comment_count = SocialMediaComment.objects.count()
    offer_count = WholesaleOffer.objects.count()
    assert product_count >= 8
    assert post_count >= 50
    assert comment_count >= post_count * 14
    assert offer_count == product_count * 10
    assert SocialMediaPost.objects.filter(is_cleaned=False).exists()
    assert SocialMediaComment.objects.filter(is_cleaned=False).exists()

    # Running a second time is idempotent.
    call_command("seed_demo_trends")
    assert WinningProduct.objects.count() == product_count
    assert SocialMediaPost.objects.count() == post_count
    assert SocialMediaComment.objects.count() == comment_count
    assert WholesaleOffer.objects.count() == offer_count

    # --reset rebuilds cleanly.
    call_command("seed_demo_trends", "--reset")
    assert WinningProduct.objects.count() == product_count
    assert SocialMediaPost.objects.count() == post_count
    assert SocialMediaComment.objects.count() == comment_count
    assert WholesaleOffer.objects.count() == offer_count


def test_trends_templates_comply_with_strict_csp_and_arabic_rtl(client, owner, settings):
    settings.DEBUG = True
    call_command("seed_demo_trends", "--reset")
    first = WinningProduct.objects.first()

    for url in ("/gestion/tendances/", f"/gestion/tendances/{first.slug}/"):
        resp = client.get(url)
        assert resp.status_code == 200
        html = resp.content.decode()
        # No inline scripts (only <script src="..."> external self-hosted scripts allowed).
        for script_tag in re.findall(r"<script\b[^>]*>", html, flags=re.IGNORECASE):
            assert "src=" in script_tag, f"Inline script found in {url}: {script_tag}"
        # No inline JS event handlers or inline style="" attributes (blocked by style-src 'self').
        assert not re.search(r"\son[a-z]+\s*=", html, flags=re.IGNORECASE), url
        assert not re.search(r"\sstyle\s*=", html, flags=re.IGNORECASE), url
        # No external CDN chart/icon libraries.
        for forbidden_cdn in ("cdn.jsdelivr", "unpkg.com", "cdnjs.cloudflare", "chart.js"):
            assert forbidden_cdn not in html.lower()

    # Arabic dashboard language renders translated RTL UI cleanly on both overview and detail.
    try:
        client.post("/gestion/langue/", {"language": "ar", "next": "/gestion/tendances/"})
        ar_list = client.get("/gestion/tendances/").content.decode()
        assert 'dir="rtl"' in ar_list
        assert "المنتجات الرابحة" in ar_list
        assert "عرض التفاصيل" in ar_list

        ar_detail = client.get(f"/gestion/tendances/{first.slug}/").content.decode()
        assert 'dir="rtl"' in ar_detail
        assert "كيف تُحسب هذه النتيجة" in ar_detail

        first_post = first.posts.filter(is_cleaned=True).first()
        for url in (
            f"/gestion/tendances/{first.slug}/commentaires/",
            f"/gestion/tendances/{first.slug}/publications/{first_post.pk}/commentaires/",
        ):
            ar_comments = client.get(url).content.decode()
            assert 'dir="rtl"' in ar_comments
            assert 'dir="auto"' in ar_comments
            assert "قائمة التعليقات المنقّحة" in ar_comments
    finally:
        translation.activate("fr")


def _make_comment(
    post,
    *,
    author="@amine_dz16",
    body="Chhal prix khouya ?",
    intent=SocialMediaComment.Intent.BUYING_INTENT,
    likes=5,
    is_cleaned=True,
    hours_after=2,
):
    return SocialMediaComment.objects.create(
        post=post,
        author_handle=author,
        body=body,
        intent=intent,
        likes_count=likes,
        is_cleaned=is_cleaned,
        posted_at=post.published_at + timedelta(hours=hours_after),
    )


def test_comments_access_control_and_clickable_counts_on_detail(client):
    product = _make_product(slug="prod-comm", name="Produit Commentaires")
    post = _make_post(product, comments=185)
    _make_comment(post)

    prod_comments_url = f"/gestion/tendances/{product.slug}/commentaires/"
    post_comments_url = f"/gestion/tendances/{product.slug}/publications/{post.pk}/commentaires/"

    # Anonymous visitors -> 302 login.
    for url in (prod_comments_url, post_comments_url):
        resp = client.get(url)
        assert resp.status_code == 302
        assert resp.url.startswith("/gestion/connexion/")

    # Agent commandes -> 403.
    agent = make_manager("agent_comm", ORDER_AGENT)
    login_verified(client, agent)
    assert client.get(prod_comments_url).status_code == 403
    assert client.get(post_comments_url).status_code == 403

    # Owner -> 200 and comments numbers on detail page link to both routes.
    owner = make_manager("owner_comm", OWNER)
    login_verified(client, owner)
    assert client.get(prod_comments_url).status_code == 200
    assert client.get(post_comments_url).status_code == 200

    detail_html = client.get(f"/gestion/tendances/{product.slug}/?periode=7j").content.decode()
    assert f'href="{prod_comments_url}?periode=7j"' in detail_html
    assert f'href="{post_comments_url}?periode=7j"' in detail_html
    assert 'title="Voir les commentaires"' in detail_html


def test_comments_viewer_filters_search_sort_htmx_and_hides_uncleaned(client, owner):
    product = _make_product(slug="prod-filter-comm", name="Produit Filtres")
    post1 = _make_post(product, page_name="Page Un", days_ago=2, comments=120)
    post2 = _make_post(product, page_name="Page Deux", days_ago=15, comments=90)
    spam_post = _make_post(product, page_name="Spam Page", days_ago=1, is_cleaned=False)

    _make_comment(
        post1,
        author="@buyer_fr",
        body="Prix SVP pour livraison Alger",
        intent=SocialMediaComment.Intent.BUYING_INTENT,
        likes=3,
        hours_after=1,
    )
    _make_comment(
        post1,
        author="@buyer_ar",
        body="بشحال خويا؟ كاين توصيل لـ سطيف؟",
        intent=SocialMediaComment.Intent.BUYING_INTENT,
        likes=25,
        hours_after=2,
    )
    _make_comment(
        post1,
        author="@asker",
        body="La batterie tient combien d'heures ?",
        intent=SocialMediaComment.Intent.QUESTION,
        likes=10,
        hours_after=3,
    )
    _make_comment(
        post1,
        author="@spam_bot",
        body="SPAM CACHE INVISIBLE",
        intent=SocialMediaComment.Intent.OTHER,
        likes=999,
        is_cleaned=False,
        hours_after=4,
    )
    _make_comment(
        post2,
        author="@happy_client",
        body="Super qualité reçue hier !",
        intent=SocialMediaComment.Intent.PRAISE,
        likes=18,
        hours_after=1,
    )
    _make_comment(
        spam_post,
        author="@ghost_bot",
        body="COMMENTAIRE POST SPAM INVISIBLE",
        intent=SocialMediaComment.Intent.BUYING_INTENT,
        likes=50,
        is_cleaned=True,
        hours_after=1,
    )

    post_url = f"/gestion/tendances/{product.slug}/publications/{post1.pk}/commentaires/"
    prod_url = f"/gestion/tendances/{product.slug}/commentaires/"

    # Spam comment and uncleaned-post comments never appear, and uncleaned post URL returns 404.
    post_html = client.get(post_url).content.decode()
    assert "Prix SVP pour livraison Alger" in post_html
    assert "SPAM CACHE INVISIBLE" not in post_html
    assert "Super qualité reçue hier !" not in post_html  # belongs to post2
    assert (
        client.get(
            f"/gestion/tendances/{product.slug}/publications/{spam_post.pk}/commentaires/"
        ).status_code
        == 404
    )

    # Product-wide 30j view shows both post1 and post2 cleaned comments, never spam.
    prod_30_html = client.get(f"{prod_url}?periode=30j").content.decode()
    assert "Prix SVP pour livraison Alger" in prod_30_html
    assert "Super qualité reçue hier !" in prod_30_html
    assert "SPAM CACHE INVISIBLE" not in prod_30_html
    assert "COMMENTAIRE POST SPAM INVISIBLE" not in prod_30_html

    # Product-wide 7j view excludes post2 (15 days ago).
    prod_7_html = client.get(f"{prod_url}?periode=7j").content.decode()
    assert "Prix SVP pour livraison Alger" in prod_7_html
    assert "Super qualité reçue hier !" not in prod_7_html

    # Filter by intent (HTMX partial + Vary header).
    hx_intent = client.get(
        f"{post_url}?intention=question",
        headers={"HX-Request": "true"},
    )
    assert hx_intent.status_code == 200
    assert "HX-Request" in hx_intent["Vary"]
    hx_html = html_lib.unescape(hx_intent.content.decode())
    assert "<!doctype html>" not in hx_html.lower()
    assert "La batterie tient combien d'heures ?" in hx_html
    assert "Prix SVP pour livraison Alger" not in hx_html

    # Keyword search works in Arabic and French.
    ar_search = html_lib.unescape(client.get(f"{post_url}?q=توصيل").content.decode())
    assert "بشحال خويا؟ كاين توصيل لـ سطيف؟" in ar_search
    assert "La batterie tient combien d'heures ?" not in ar_search

    # Sort by likes orders highest likes first.
    by_likes = client.get(f"{post_url}?tri=likes").content.decode()
    assert by_likes.index("@buyer_ar") < by_likes.index("@asker") < by_likes.index("@buyer_fr")

    # Strict CSP check on both comment pages (no inline script/handler/style).
    for url in (post_url, prod_url):
        html = client.get(url).content.decode()
        for script_tag in re.findall(r"<script\b[^>]*>", html, flags=re.IGNORECASE):
            assert "src=" in script_tag
        assert not re.search(r"\son[a-z]+\s*=", html, flags=re.IGNORECASE), url
        assert not re.search(r"\sstyle\s*=", html, flags=re.IGNORECASE), url


def _make_offer(
    product,
    *,
    origin=WholesaleOffer.Origin.ALGERIA,
    platform=WholesaleOffer.Platform.TELEGRAM,
    supplier="Grossiste Test",
    location="El Eulma (Sétif)",
    unit_price="2000",
    shipping="0",
    orig_price=None,
    currency=WholesaleOffer.Currency.DZD,
    moq=10,
    hours_ago=2,
):
    return WholesaleOffer.objects.create(
        product=product,
        origin=origin,
        platform=platform,
        supplier_name=supplier,
        supplier_handle="@test_gros",
        location=location,
        unit_price_dzd=Decimal(unit_price),
        estimated_shipping_dzd=Decimal(shipping),
        original_price=Decimal(orig_price) if orig_price is not None else Decimal(unit_price),
        original_currency=currency,
        min_order_qty=moq,
        lead_time_days="1–2 jours" if origin == WholesaleOffer.Origin.ALGERIA else "20–30 jours",
        is_verified=True,
        offer_note=f"Offre {supplier}",
        source_url="https://example.invalid/demo/wholesale/1",
        observed_at=timezone.now() - timedelta(hours=hours_ago),
    )


def test_wholesale_access_control_and_detail_shortcut(client):
    product = _make_product(slug="prod-gros", name="Produit Gros")
    _make_offer(product)
    url = "/gestion/fournisseurs/"

    # Anonymous -> 302 login.
    resp = client.get(url)
    assert resp.status_code == 302
    assert resp.url.startswith("/gestion/connexion/")

    # Agent commandes -> 403.
    agent = make_manager("agent_gros", ORDER_AGENT)
    login_verified(client, agent)
    assert client.get(url).status_code == 403

    # Manager & Owner -> 200, and detail page links directly to /gestion/fournisseurs/?produit=...
    manager = make_manager("manager_gros", MANAGER)
    login_verified(client, manager)
    assert client.get(url).status_code == 200

    owner = make_manager("owner_gros", OWNER)
    login_verified(client, owner)
    assert client.get(url).status_code == 200
    detail_html = client.get(f"/gestion/tendances/{product.slug}/").content.decode()
    assert f'href="/gestion/fournisseurs/?produit={product.slug}"' in detail_html


def test_wholesale_dropdown_filtering_best_price_margins_and_csp(client, owner):
    p1 = _make_product(
        slug="prod-alpha",
        name="Produit Alpha",
        estimated_price_min=Decimal("4000"),
        estimated_price_max=Decimal("5000"),  # midpoint = 4500 DA
    )
    p2 = _make_product(
        slug="prod-beta",
        name="Produit Beta",
        estimated_price_min=Decimal("6000"),
        estimated_price_max=Decimal("7000"),
    )

    # Product 1 Algeria offers:
    # Offer A: 2100 + 300 = 2400 DA (MOQ 5)
    # Offer B: 2200 + 0 = 2200 DA (MOQ 20) -> lowest landed cost -> Top prix Algérie!
    dz_a = _make_offer(
        p1,
        origin=WholesaleOffer.Origin.ALGERIA,
        platform=WholesaleOffer.Platform.INSTAGRAM,
        supplier="Insta Hamiz",
        unit_price="2100",
        shipping="300",
        moq=5,
    )
    dz_b = _make_offer(
        p1,
        origin=WholesaleOffer.Origin.ALGERIA,
        platform=WholesaleOffer.Platform.TELEGRAM,
        supplier="Telegram El Eulma",
        unit_price="2200",
        shipping="0",
        moq=20,
    )

    # Product 1 China offers:
    # Offer C (1688): 1100 + 400 = 1500 DA -> lowest landed cost -> Top prix Chine!
    # Offer D (Alibaba): 1500 + 450 = 1950 DA (MOQ 10)
    cn_1688 = _make_offer(
        p1,
        origin=WholesaleOffer.Origin.CHINA,
        platform=WholesaleOffer.Platform.CN_1688,
        supplier="Shenzhen 1688 Direct",
        location="Shenzhen",
        unit_price="1100",
        shipping="400",
        orig_price="35.50",
        currency=WholesaleOffer.Currency.CNY,
        moq=50,
    )
    cn_ali = _make_offer(
        p1,
        origin=WholesaleOffer.Origin.CHINA,
        platform=WholesaleOffer.Platform.ALIBABA,
        supplier="Guangzhou Alibaba Co",
        location="Guangzhou",
        unit_price="1500",
        shipping="450",
        orig_price="6.70",
        currency=WholesaleOffer.Currency.USD,
        moq=10,
    )

    # Product 2 offer (must NOT appear when ?produit=prod-alpha is selected).
    _make_offer(
        p2,
        origin=WholesaleOffer.Origin.ALGERIA,
        platform=WholesaleOffer.Platform.TELEGRAM,
        supplier="Exclusif Beta Grossiste",
        unit_price="3000",
    )

    # Verify exact service math for best landed cost & margins (midpoint retail = 4500 DA).
    comp = trend_services.wholesale_comparison(product=p1)
    assert comp["best_algeria_offer"].pk == dz_b.pk
    assert comp["best_china_offer"].pk == cn_1688.pk
    assert comp["estimated_margin_algeria"]["profit_mid_dzd"] == Decimal("2300")
    assert comp["estimated_margin_china"]["profit_mid_dzd"] == Decimal("3000")
    assert comp["china_savings_dzd"] == Decimal("700")

    # Full page renders dropdown with both products, shows p1 offers only, and stamps Top badges.
    page_resp = client.get(f"/gestion/fournisseurs/?produit={p1.slug}")
    assert page_resp.status_code == 200
    page_html = page_resp.content.decode()
    assert f'value="{p1.slug}"' in page_html and f'value="{p2.slug}"' in page_html
    assert "Telegram El Eulma" in page_html
    assert "Shenzhen 1688 Direct" in page_html
    assert "Exclusif Beta Grossiste" not in page_html
    assert "Top prix Algérie" in page_html
    assert "Top prix Chine" in page_html
    assert "¥35.50" in page_html

    # Strict CSP compliance: zero inline scripts, zero on*= handlers, zero style=.
    for script_tag in re.findall(r"<script\b[^>]*>", page_html, flags=re.IGNORECASE):
        assert "src=" in script_tag
    assert not re.search(r"\son[a-z]+\s*=", page_html, flags=re.IGNORECASE)
    assert not re.search(r"\sstyle\s*=", page_html, flags=re.IGNORECASE)

    # HTMX filtering by source_dz=telegram & source_cn=alibaba returns partial + Vary header.
    hx = client.get(
        f"/gestion/fournisseurs/?produit={p1.slug}&source_dz=telegram&source_cn=alibaba",
        headers={"HX-Request": "true"},
    )
    assert hx.status_code == 200
    assert "HX-Request" in hx["Vary"]
    hx_html = hx.content.decode()
    assert "<!doctype html>" not in hx_html.lower()
    assert "Telegram El Eulma" in hx_html
    assert "Insta Hamiz" not in hx_html
    assert "Guangzhou Alibaba Co" in hx_html
    assert "Shenzhen 1688 Direct" not in hx_html

    # Sorting by MOQ puts lowest MOQ first in both columns.
    by_moq = trend_services.wholesale_comparison(product=p1, sort="moq")
    assert [e["offer"].pk for e in by_moq["dz_offers"]] == [dz_a.pk, dz_b.pk]
    assert [e["offer"].pk for e in by_moq["cn_offers"]] == [cn_ali.pk, cn_1688.pk]

    # Arabic RTL rendering.
    try:
        client.post("/gestion/langue/", {"language": "ar", "next": "/gestion/fournisseurs/"})
        ar_html = client.get(f"/gestion/fournisseurs/?produit={p1.slug}").content.decode()
        assert 'dir="rtl"' in ar_html
        assert "مقارنة أسعار الجملة" in ar_html
        assert "أفضل سعر بالجزائر" in ar_html
        assert "أفضل سعر بالصين" in ar_html
    finally:
        translation.activate("fr")

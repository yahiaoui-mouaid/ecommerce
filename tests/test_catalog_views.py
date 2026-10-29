import pytest
from django.contrib.auth import get_user_model

from apps.catalog.models import Brand, Category, Product

pytestmark = pytest.mark.django_db


def names(response):
    return [p.name for p in response.context["page_obj"].object_list]


def test_home_shows_featured_and_latest(client, make_product):
    make_product("Vedette", is_featured=True)
    make_product("Normal")
    response = client.get("/")
    assert [p.name for p in response.context["featured"]] == ["Vedette"]
    assert {p.name for p in response.context["latest"]} == {"Vedette", "Normal"}


def test_category_page_includes_subcategories(client, make_product, category):
    child = Category.objects.create(name="Casques", slug="casques", parent=category)
    other = Category.objects.create(name="Cuisine", slug="cuisine")
    make_product("Parent item")
    make_product("Child item", category=child)
    make_product("Other item", category=other)

    response = client.get("/categorie/audio/")
    assert sorted(names(response)) == ["Child item", "Parent item"]


def test_inactive_category_and_unknown_brand_return_404(client, category):
    category.is_active = False
    category.save()
    assert client.get("/categorie/audio/").status_code == 404
    assert client.get("/marque/inconnue/").status_code == 404


def test_filters_by_brand_price_stock_and_sale(client, make_product):
    other = Brand.objects.create(name="Marque B", slug="marque-b")
    make_product("Cheap", variants=((2000, None, 5),))
    make_product("Mid sale", variants=((6000, 5000, 5),))
    make_product("Pricey out", variants=((20000, None, 0),), brand=other)

    assert names(client.get("/produits/?marque=marque-b")) == ["Pricey out"]
    assert sorted(names(client.get("/produits/?prix_min=3000&prix_max=10000"))) == ["Mid sale"]
    assert "Pricey out" not in names(client.get("/produits/?en_stock=on"))
    assert names(client.get("/produits/?promo=on")) == ["Mid sale"]
    assert names(client.get("/produits/?tri=prix_asc")) == ["Cheap", "Mid sale", "Pricey out"]
    assert names(client.get("/produits/?tri=prix_desc"))[0] == "Pricey out"


def test_invalid_filter_values_are_ignored(client, make_product):
    make_product("Item")
    response = client.get("/produits/?prix_min=abc&tri=hack&marque=nope&page=999")
    assert response.status_code == 200
    assert names(response) == ["Item"]


@pytest.mark.parametrize("query", ["electrique", "ELECTRIQUE", "bouiloire", "BOUILL-0", "marque a"])
def test_search_ignores_accents_case_typos_and_matches_sku_and_brand(client, make_product, query):
    make_product("Bouilloire électrique", slug="bouill")
    make_product("Mixeur", slug="mixeur")
    response = client.get("/produits/", {"q": query})
    assert "Bouilloire électrique" in names(response)


def test_search_with_no_match_shows_empty_state(client, make_product):
    make_product("Casque")
    response = client.get("/produits/", {"q": "climatiseur"})
    assert names(response) == []
    assert "Aucun produit" in response.content.decode()


def test_htmx_request_gets_only_the_results_fragment(client, make_product):
    make_product("Item")
    response = client.get("/produits/", headers={"HX-Request": "true"})
    html = response.content.decode()
    assert "<html" not in html and "Item" in html
    assert "HX-Request" in response["Vary"]


def test_product_page_shows_price_variants_and_escaped_description(client, make_product):
    product = make_product(
        "Casque", variants=((11500, 8900, 10), (11500, None, 0)), description="<script>x</script>"
    )
    response = client.get(product.get_absolute_url())
    html = response.content.decode()
    assert response.status_code == 200
    assert "8 900 DA" in html
    assert 'id="variant-data"' in html
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;" in html


def test_product_page_never_reveals_exact_stock_unless_low(client, make_product):
    product = make_product("Casque", variants=((1000, None, 57),))
    html = client.get(product.get_absolute_url()).content.decode()
    assert "57" not in html
    assert "En stock" in html


@pytest.mark.parametrize("status", [Product.Status.DRAFT, Product.Status.ARCHIVED])
def test_unpublished_products_are_hidden_from_customers_but_previewable_by_staff(
    client, make_product, status
):
    product = make_product("Secret", status=status)
    assert client.get(product.get_absolute_url()).status_code == 404

    staff = get_user_model().objects.create_user("gerant", is_staff=True)
    client.force_login(staff)
    response = client.get(product.get_absolute_url())
    assert response.status_code == 200
    assert response.context["is_preview"]


def test_product_page_in_arabic(client, make_product):
    product = make_product("Casque")
    response = client.get("/ar" + product.get_absolute_url())
    html = response.content.decode()
    assert 'dir="rtl"' in html
    assert "د.ج" in html

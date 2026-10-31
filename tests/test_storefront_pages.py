"""Markup the redesigned product, cart and checkout pages rely on."""

import re

import pytest

pytestmark = pytest.mark.django_db


def test_product_page_purchase_block(client, make_product):
    make_product("Casque", variants=((10000, 8000, 5), (12000, None, 0)))
    html = client.get("/produit/casque/").content.decode()
    # Variant buttons, quantity stepper capped by the cart limit, main and sticky buttons.
    assert html.count('name="variant"') == 2
    assert 'x-data="qtyStepper" data-max="10"' in html
    assert 'name="quantity" value="1"' in html
    assert html.count('form="achat"') == 1 and 'id="achat"' in html
    # Sale shown with the old price and the saving.
    assert re.search(r"8\D000", html) and "<s " in html and "Économisez" in html


def test_product_page_in_arabic(client, make_product):
    make_product("Casque")
    html = client.get("/ar/produit/casque/").content.decode()
    assert "حول المنتج" in html or "أضف إلى السلة" in html
    assert "Ajouter au panier" not in html


def test_cart_quantity_buttons_submit_the_new_quantity(client, stocked):
    variant = stocked(qty=5)
    client.post("/panier/ajouter/", {"variant": variant.pk, "quantity": 2})
    html = client.get("/panier/").content.decode()
    assert 'name="quantity" value="1"' in html  # −
    assert 'name="quantity" value="3"' in html  # +

    client.post("/panier/modifier/", {"variant": variant.pk, "quantity": 3})
    assert 'value="4"' in client.get("/panier/").content.decode()


def test_cart_plus_button_stops_at_the_cart_limit(client, stocked, settings):
    variant = stocked(qty=50)
    client.post("/panier/ajouter/", {"variant": variant.pk, "quantity": 10})
    html = client.get("/panier/").content.decode()
    assert 'value="11"' in html and "disabled>+</button>" in html


def test_checkout_shows_numbered_steps_and_summary(client, stocked, wilaya):
    variant = stocked(qty=5)
    client.post("/panier/ajouter/", {"variant": variant.pk, "quantity": 1})
    html = client.get("/commander/").content.decode()
    for step in ("Vos coordonnées", "Livraison", "Adresse", "Modifier le panier"):
        assert step in html
    assert 'class="btn-buy' in html

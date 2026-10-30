import pytest

pytestmark = pytest.mark.django_db


def switch(client, language, next_url):
    return client.post("/i18n/setlang/", {"language": language, "next": next_url})


def test_french_to_arabic(client):
    assert switch(client, "ar", "/produits/?tri=prix").url == "/ar/produits/?tri=prix"


def test_arabic_to_french(client):
    client.cookies["django_language"] = "ar"
    assert switch(client, "fr", "/ar/produits/?tri=prix").url == "/produits/?tri=prix"


def test_arabic_to_french_from_the_home_page(client):
    assert switch(client, "fr", "/ar/").url == "/"

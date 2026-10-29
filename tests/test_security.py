import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import NoReverseMatch, reverse

pytestmark = pytest.mark.django_db


def test_security_headers_are_sent(client):
    response = client.get("/")
    csp = response["Content-Security-Policy"]
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "unsafe-inline" not in csp
    assert response["X-Frame-Options"] == "DENY"
    assert response["X-Content-Type-Options"] == "nosniff"


def test_admin_is_not_at_the_default_path(client):
    assert client.get("/admin/").status_code == 404
    response = client.get("/" + settings.ADMIN_URL)
    assert response.status_code == 302
    assert "login" in response["Location"]


def test_there_is_no_public_signup():
    for name in ["signup", "register", "account_signup"]:
        with pytest.raises(NoReverseMatch):
            reverse(name)


def test_managers_use_the_custom_user_model():
    assert get_user_model()._meta.label == "accounts.User"


def test_production_hashes_passwords_with_argon2():
    from config.settings import base

    assert base.PASSWORD_HASHERS[0].endswith("Argon2PasswordHasher")


def test_login_is_locked_after_five_failures(client, settings):
    settings.AXES_ENABLED = True
    get_user_model().objects.create_user("gerant", password="un-mot-de-passe-solide")
    login_url = "/" + settings.ADMIN_URL + "login/"

    for _ in range(settings.AXES_FAILURE_LIMIT):
        client.post(login_url, {"username": "gerant", "password": "faux"})

    response = client.post(login_url, {"username": "gerant", "password": "un-mot-de-passe-solide"})
    assert response.status_code == 429

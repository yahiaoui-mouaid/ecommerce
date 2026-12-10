import time

import pytest
from django.conf import settings
from django.urls import URLPattern, reverse
from django_otp.oath import TOTP
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.accounts.roles import MANAGER, ORDER_AGENT, OWNER
from apps.audit.models import AuditLog
from apps.dashboard import urls as dashboard_urls

from .conftest import login_verified, make_manager

pytestmark = pytest.mark.django_db
PASSWORD = "un-mot-de-passe-solide"


def dashboard_paths():
    """Every dashboard URL with dummy arguments, except the sign-in pages."""
    for pattern in dashboard_urls.urlpatterns:
        assert isinstance(pattern, URLPattern)
        if getattr(pattern.callback, "dashboard_auth", False):
            continue
        kwargs = {name: ("ABC-1234" if name == "ref" else 1) for name in pattern.pattern.converters}
        yield reverse(f"dashboard:{pattern.name}", kwargs=kwargs)


def test_every_dashboard_view_declares_its_access_rule():
    for pattern in dashboard_urls.urlpatterns:
        callback = pattern.callback
        assert getattr(callback, "dashboard_perm", None) or getattr(
            callback, "dashboard_auth", False
        ), f"{pattern.name} has no @dashboard_view or @auth_view"


def test_anonymous_visitors_are_sent_to_login_everywhere(client):
    for path in dashboard_paths():
        response = client.get(path)
        assert response.status_code == 302, path
        assert response.url.startswith("/gestion/connexion/"), path


def test_signed_in_but_not_verified_cannot_enter(client):
    user = make_manager("gerant", OWNER)
    client.force_login(user)
    for path in dashboard_paths():
        response = client.get(path)
        assert response.status_code == 302 and "connexion" in response.url, path


def test_account_without_a_role_cannot_sign_in(client):
    make_manager("sansrole")
    response = client.post("/gestion/connexion/", {"username": "sansrole", "password": PASSWORD})
    assert response.status_code == 200
    assert "pas accès" in response.content.decode()
    assert "_auth_user_id" not in client.session


def test_full_sign_in_with_mandatory_2fa_enrolment(client):
    make_manager("gerant", MANAGER)
    response = client.post("/gestion/connexion/", {"username": "gerant", "password": PASSWORD})
    assert response.url == "/gestion/connexion/activer-2fa/"
    assert client.get("/gestion/").status_code == 302  # not verified yet

    page = client.get(response.url).content.decode()
    assert "<svg" in page
    device = TOTPDevice.objects.get(user__username="gerant", confirmed=False)
    wrong = client.post(response.url, {"token": "000000"})
    assert "incorrect" in wrong.content.decode()

    # A wrong code throttles the device for a moment; skip the wait.
    TOTPDevice.objects.filter(pk=device.pk).update(throttling_failure_count=0)
    token = TOTP(device.bin_key, device.step, device.t0, device.digits, device.drift).token()
    response = client.post("/gestion/connexion/activer-2fa/", {"token": str(token).zfill(6)})
    assert response.url == "/gestion/connexion/codes-de-secours/"
    codes_page = client.get(response.url).content.decode()
    assert codes_page.count('<li class="select-all">') == 10
    assert client.get("/gestion/").status_code == 200
    assert AuditLog.objects.filter(action="2FA activée").exists()


def test_returning_manager_verifies_with_code_or_backup_code(client):
    user = make_manager("gerant", ORDER_AGENT)
    device = TOTPDevice.objects.create(user=user, name="app", confirmed=True)
    from apps.dashboard.views.auth import new_backup_codes

    codes = new_backup_codes(user)

    response = client.post("/gestion/connexion/", {"username": "gerant", "password": PASSWORD})
    assert response.url == "/gestion/connexion/verification/"
    bad = client.post(response.url, {"token": "123456"})
    assert "incorrect" in bad.content.decode()
    assert AuditLog.objects.filter(action="échec 2FA").exists()

    from django_otp.plugins.otp_static.models import StaticDevice

    for model in (TOTPDevice, StaticDevice):  # skip the post-failure wait
        model.objects.filter(user=user).update(throttling_failure_count=0)
    ok = client.post("/gestion/connexion/verification/", {"token": codes[0]})
    assert ok.url == "/gestion/"
    assert client.get("/gestion/").status_code == 200

    # A backup code works only once.
    client.post("/gestion/deconnexion/")
    client.post("/gestion/connexion/", {"username": "gerant", "password": PASSWORD})
    again = client.post("/gestion/connexion/verification/", {"token": codes[0]})
    assert again.status_code == 200
    assert device.pk  # the authenticator remains


def test_login_is_audited_without_the_password(client):
    make_manager("gerant", MANAGER)
    client.post("/gestion/connexion/", {"username": "gerant", "password": "mauvais"})
    entry = AuditLog.objects.get(action="échec de connexion")
    assert entry.changes == {"username": "gerant"}
    assert "mauvais" not in str(AuditLog.objects.values_list("changes", flat=True))


def test_idle_session_expires(client):
    user = make_manager("gerant", MANAGER)
    login_verified(client, user)
    assert client.get("/gestion/").status_code == 200
    session = client.session
    session["dashboard_last_seen"] = time.time() - settings.DASHBOARD_IDLE_TIMEOUT - 1
    session.save()
    response = client.get("/gestion/")
    assert response.url.startswith("/gestion/connexion/")
    assert "_auth_user_id" not in client.session


def test_dashboard_pages_are_private_and_in_french(client, owner):
    client.cookies["django_language"] = "ar"
    response = client.get("/gestion/", headers={"Accept-Language": "ar"})
    assert response["Cache-Control"] == "no-store, private"
    assert "noindex" in response["X-Robots-Tag"]
    assert 'lang="fr"' in response.content.decode()


@pytest.mark.parametrize(
    "role, allowed, forbidden",
    [
        (
            ORDER_AGENT,
            ["/gestion/", "/gestion/commandes/", "/gestion/paiements/"],
            [
                "/gestion/produits/",
                "/gestion/tendances/",
                "/gestion/fournisseurs/",
                "/gestion/escrow/",
                "/gestion/stock/",
                "/gestion/equipe/",
                "/gestion/journal/",
                "/gestion/livraison/",
                "/gestion/commandes/export.csv",
                "/gestion/categories/",
            ],
        ),
        (
            MANAGER,
            [
                "/gestion/produits/",
                "/gestion/tendances/",
                "/gestion/fournisseurs/",
                "/gestion/paiements/",
                "/gestion/stock/",
                "/gestion/categories/",
                "/gestion/stock/ajuster/",
            ],
            [
                "/gestion/escrow/",
                "/gestion/equipe/",
                "/gestion/journal/",
                "/gestion/livraison/",
                "/gestion/commandes/export.csv",
            ],
        ),
        (
            OWNER,
            [
                "/gestion/equipe/",
                "/gestion/tendances/",
                "/gestion/fournisseurs/",
                "/gestion/paiements/",
                "/gestion/journal/",
                "/gestion/commandes/export.csv",
                "/gestion/categories/",
            ],
            [
                "/gestion/escrow/",
                "/gestion/livraison/",
            ],
        ),
    ],
)
def test_roles_see_only_their_sections(client, role, allowed, forbidden):
    login_verified(client, make_manager("membre", role))
    for path in allowed:
        assert client.get(path).status_code == 200, path
    for path in forbidden:
        assert client.get(path).status_code == 403, path


def test_platform_settings_require_superuser(client, superadmin, category, brand):
    assert client.get("/gestion/livraison/").status_code == 200
    assert client.get("/gestion/escrow/").status_code == 200
    assert client.get(f"/gestion/categories/{category.pk}/").status_code == 200
    assert client.get(f"/gestion/marques/{brand.pk}/").status_code == 200

    owner = make_manager("vendeur_perm", OWNER)
    login_verified(client, owner)
    assert client.get("/gestion/livraison/").status_code == 403
    assert client.get("/gestion/escrow/").status_code == 403
    assert client.get(f"/gestion/categories/{category.pk}/").status_code == 403
    assert client.get(f"/gestion/marques/{brand.pk}/").status_code == 403


def test_emergency_admin_requires_a_verified_session(client):
    from django.contrib.auth import get_user_model

    admin = get_user_model().objects.create_superuser("root", password="x" * 20)
    client.force_login(admin)
    response = client.get("/" + settings.ADMIN_URL)
    assert response.status_code == 302 and "login" in response.url
    login_verified(client, admin)
    assert client.get("/" + settings.ADMIN_URL).status_code == 200

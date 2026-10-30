"""Manager sign-in: password (throttled by django-axes), then a TOTP code. 2FA is mandatory."""

import base64
import time

import qrcode
import qrcode.image.svg
from django import forms
from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.forms import AuthenticationForm
from django.shortcuts import redirect, render
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from django_otp import devices_for_user
from django_otp import login as otp_login
from django_otp.plugins.otp_static.models import StaticDevice, StaticToken
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.audit.services import record

from ..access import ACCESS, auth_view, safe_next
from ..middleware import LANGUAGE_COOKIE, LANGUAGES, SESSION_LAST_SEEN, SESSION_STARTED

BACKUP_CODES_SESSION = "new_backup_codes"
BACKUP_CODE_COUNT = 10


class TokenForm(forms.Form):
    token = forms.CharField(
        label=_l("Code"),
        max_length=16,
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code"}),
    )

    def clean_token(self):
        return self.cleaned_data["token"].replace(" ", "").strip()


def has_authenticator(user):
    return TOTPDevice.objects.filter(user=user, confirmed=True).exists()


def start_verified_session(request, device):
    otp_login(request, device)
    now = time.time()
    request.session[SESSION_STARTED] = now
    request.session[SESSION_LAST_SEEN] = now


@auth_view
@never_cache
@require_http_methods(["GET", "POST"])
def login(request):
    user = request.user
    if user.is_authenticated and user.has_perm(ACCESS) and user.is_verified():
        return redirect(safe_next(request, "dashboard:home"))

    form = AuthenticationForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        if not user.has_perm(ACCESS):
            form.add_error(None, _("Ce compte n'a pas accès au tableau de bord."))
        else:
            auth_login(request, user)  # rotates the session key
            step = "dashboard:verify" if has_authenticator(user) else "dashboard:enroll"
            response = redirect(step)
            nxt = safe_next(request, "")
            if nxt:
                response["Location"] += f"?next={nxt}"
            return response
    return render(
        request, "dashboard/auth/login.html", {"form": form, "next": safe_next(request, "")}
    )


@auth_view
@never_cache
@require_http_methods(["GET", "POST"])
def verify(request):
    user = request.user
    if not user.is_authenticated or not user.has_perm(ACCESS):
        return redirect("dashboard:login")
    if user.is_verified():
        return redirect(safe_next(request, "dashboard:home"))
    if not has_authenticator(user):
        return redirect("dashboard:enroll")

    form = TokenForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        token = form.cleaned_data["token"]
        throttled = False
        for device in devices_for_user(user, confirmed=True):
            allowed, _wait = device.verify_is_allowed()
            throttled = throttled or not allowed
            if allowed and device.verify_token(token):
                start_verified_session(request, device)
                used_backup = isinstance(device, StaticDevice)
                record(request, "2FA vérifiée", user, changes={"code_de_secours": used_backup})
                if used_backup:
                    messages.warning(
                        request,
                        _("Code de secours utilisé. Il en reste %(n)s.")
                        % {"n": device.token_set.count()},
                    )
                return redirect(safe_next(request, "dashboard:home"))
        record(request, "échec 2FA", user)
        form.add_error(
            "token",
            _("Trop d'essais. Patientez quelques secondes puis réessayez.")
            if throttled
            else _("Code incorrect ou expiré."),
        )
    return render(
        request, "dashboard/auth/verify.html", {"form": form, "next": safe_next(request, "")}
    )


@auth_view
@never_cache
@require_http_methods(["GET", "POST"])
def enroll(request):
    user = request.user
    if not user.is_authenticated or not user.has_perm(ACCESS):
        return redirect("dashboard:login")
    if has_authenticator(user):
        return redirect("dashboard:verify")

    device, _created = TOTPDevice.objects.get_or_create(
        user=user, confirmed=False, defaults={"name": "Application d'authentification"}
    )
    form = TokenForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        allowed, _wait = device.verify_is_allowed()
        if not allowed:
            form.add_error("token", _("Trop d'essais. Patientez quelques secondes puis réessayez."))
        elif device.verify_token(form.cleaned_data["token"]):
            device.confirmed = True
            device.save()
            start_verified_session(request, device)
            request.session[BACKUP_CODES_SESSION] = new_backup_codes(user)
            record(request, "2FA activée", user)
            return redirect("dashboard:backup_codes")
        else:
            form.add_error(
                "token", _("Code incorrect. Vérifiez l'heure de votre téléphone et réessayez.")
            )

    qr = qrcode.make(device.config_url, image_factory=qrcode.image.svg.SvgPathImage, box_size=8)
    secret = base64.b32encode(device.bin_key).decode()
    return render(
        request,
        "dashboard/auth/enroll.html",
        {
            "form": form,
            # Generated here from our own data, so safe to inline.
            "qr_svg": mark_safe(qr.to_string(encoding="unicode")),  # noqa: S308
            "secret": " ".join(secret[i : i + 4] for i in range(0, len(secret), 4)),
        },
    )


def new_backup_codes(user):
    """Replace the user's backup codes with fresh ones. Returns them (shown once only)."""
    StaticDevice.objects.filter(user=user).delete()
    device = StaticDevice.objects.create(user=user, name="Codes de secours", confirmed=True)
    codes = [StaticToken.random_token() for _i in range(BACKUP_CODE_COUNT)]
    StaticToken.objects.bulk_create(StaticToken(device=device, token=c) for c in codes)
    return codes


@auth_view
@never_cache
def backup_codes(request):
    codes = request.session.pop(BACKUP_CODES_SESSION, None)
    if not request.user.is_authenticated or not request.user.is_verified() or not codes:
        return redirect("dashboard:home")
    return render(request, "dashboard/auth/backup_codes.html", {"codes": codes})


@auth_view
@require_POST
def logout(request):
    auth_logout(request)
    messages.info(request, _("Vous êtes déconnecté."))
    return redirect("dashboard:login")


@auth_view
@require_POST
def set_language(request):
    """Switch the dashboard between French and Arabic for this browser."""
    lang = request.POST.get("language", "")
    response = redirect(safe_next(request, "dashboard:home"))
    if lang in LANGUAGES:
        response.set_cookie(
            LANGUAGE_COOKIE,
            lang,
            max_age=365 * 24 * 3600,
            secure=request.is_secure(),
            httponly=True,
            samesite="Lax",
        )
    return response

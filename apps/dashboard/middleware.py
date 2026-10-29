import time
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import Resolver404, resolve, reverse
from django.utils import translation

from .access import ACCESS

SESSION_STARTED = "dashboard_started"
SESSION_LAST_SEEN = "dashboard_last_seen"


class DashboardGuardMiddleware:
    """Only signed-in, 2FA-verified managers get past /gestion/ (auth pages excepted).

    Also ends dashboard sessions after inactivity or a maximum duration, and marks every
    dashboard response as private and not cacheable.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path_info.startswith(settings.DASHBOARD_PREFIX):
            return self.get_response(request)

        # The dashboard is in French whatever the visitor's storefront language.
        translation.activate("fr")
        request.LANGUAGE_CODE = "fr"

        try:
            match = resolve(request.path_info)
        except Resolver404:
            match = None
        is_auth_page = match is not None and getattr(match.func, "dashboard_auth", False)

        if not is_auth_page:
            denied = self.check(request)
            if denied:
                return denied

        response = self.get_response(request)
        response["Cache-Control"] = "no-store, private"
        response["X-Robots-Tag"] = "noindex, nofollow"
        return response

    def check(self, request):
        user = request.user
        login_url = reverse("dashboard:login")
        if not user.is_authenticated:
            return redirect(f"{login_url}?{urlencode({'next': request.get_full_path()})}")
        if not user.has_perm(ACCESS):
            logout(request)
            return redirect(login_url)
        if not user.is_verified():
            return redirect("dashboard:verify")

        now = time.time()
        started = request.session.get(SESSION_STARTED, now)
        last_seen = request.session.get(SESSION_LAST_SEEN, now)
        if (
            now - last_seen > settings.DASHBOARD_IDLE_TIMEOUT
            or now - started > settings.DASHBOARD_MAX_SESSION
        ):
            logout(request)
            messages.info(request, "Session expirée. Reconnectez-vous.")
            return redirect(login_url)
        request.session[SESSION_LAST_SEEN] = now
        return None

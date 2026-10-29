"""Dashboard access rules.

Every dashboard view must be wrapped in @dashboard_view(perm) or @auth_view. A test walks
all dashboard URLs and fails if one is not, so a forgotten check cannot ship.
DashboardGuardMiddleware additionally refuses every /gestion/ URL that is not an auth view
to anyone who is not a signed-in, 2FA-verified manager.
"""

from functools import wraps

from django.core.exceptions import PermissionDenied
from django.utils.http import url_has_allowed_host_and_scheme

ACCESS = "accounts.access_dashboard"


def dashboard_view(perm=ACCESS):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.has_perm(perm):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        wrapped.dashboard_perm = perm
        return wrapped

    return decorator


def auth_view(view):
    """Login, 2FA and logout pages: reachable before verification, they check access themselves."""
    view.dashboard_auth = True
    return view


def safe_next(request, default):
    target = request.POST.get("next") or request.GET.get("next") or ""
    if target.startswith("/gestion/") and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return default

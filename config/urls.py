from django.conf import settings
from django.conf.urls.i18n import i18n_patterns
from django.contrib import admin
from django.urls import include, path
from django_otp.admin import OTPAdminSite

from apps.analytics import views as analytics_views
from apps.catalog import views as catalog_views
from apps.core import views as core_views

# The emergency admin also requires a 2FA-verified session (set up through /gestion/).
admin.site.__class__ = OTPAdminSite
admin.site.site_header = "Administration de secours"
admin.site.site_title = "Administration"

urlpatterns = [
    path("healthz", core_views.healthz, name="healthz"),
    path("e/", analytics_views.beacon, name="beacon"),
    path("i18n/", include("django.conf.urls.i18n")),
    path(settings.ADMIN_URL, admin.site.urls),
    path("gestion/", include("apps.dashboard.urls")),
]

# French at "/", Arabic under "/ar/".
urlpatterns += i18n_patterns(
    path("", catalog_views.home, name="home"),
    path("", include("apps.catalog.urls")),
    path("", include("apps.cart.urls")),
    path("", include("apps.orders.urls")),
    path("pages/<slug:slug>/", core_views.page, name="page"),
    prefix_default_language=False,
)

if settings.DEBUG:
    from django.conf.urls.static import static

    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

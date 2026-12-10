from .base import *  # noqa: F403
from .base import env

DEBUG = False
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])
# Render sets this to the service's own *.onrender.com host name.
if RENDER_HOST := env("RENDER_EXTERNAL_HOSTNAME", default=""):
    ALLOWED_HOSTS.append(RENDER_HOST)
ADMIN_URL = env("DJANGO_ADMIN_URL")

# Caddy terminates TLS and sets X-Forwarded-Proto.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_REDIRECT_EXEMPT = [r"^healthz$"]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# Start short; raise to 31536000 once HTTPS has been stable for a few weeks.
SECURE_HSTS_SECONDS = env.int("DJANGO_HSTS_SECONDS", default=3600)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env.bool("DJANGO_HSTS_INCLUDE_SUBDOMAINS", default=False)
SECURE_HSTS_PRELOAD = False
# Preload is a near-permanent commitment for the whole domain; decide on it after launch.
SILENCED_SYSTEM_CHECKS = ["security.W021"]

# Proxies in front of the app whose X-Forwarded-For entries are trusted: 1 for Caddy on the
# VPS. On a PaaS, check the IP shown in the audit log after signing in and adjust.
TRUSTED_PROXY_COUNT = env.int("TRUSTED_PROXY_COUNT", default=1)
AXES_IPWARE_PROXY_COUNT = TRUSTED_PROXY_COUNT
AXES_IPWARE_META_PRECEDENCE_ORDER = ["HTTP_X_FORWARDED_FOR", "REMOTE_ADDR"]

# VPS: Caddy serves /static and /media from disk. PaaS (no Caddy, no persistent disk):
# SERVE_STATIC=true lets WhiteNoise serve the static files, and CLOUDINARY_URL stores photos.
SERVE_STATIC = env.bool("SERVE_STATIC", default=False)
if SERVE_STATIC:
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")  # noqa: F405
    STATIC_BACKEND = "whitenoise.storage.CompressedManifestStaticFilesStorage"
else:
    STATIC_BACKEND = "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"

if env("CLOUDINARY_URL", default=""):
    MEDIA_BACKEND = {"BACKEND": "apps.core.storage.CloudinaryStorage"}
    CONTENT_SECURITY_POLICY["DIRECTIVES"]["img-src"].append("https://res.cloudinary.com")  # noqa: F405
else:
    MEDIA_BACKEND = {"BACKEND": "django.core.files.storage.FileSystemStorage"}

STORAGES = {"default": MEDIA_BACKEND, "staticfiles": {"BACKEND": STATIC_BACKEND}}

EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = True
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="boutique@localhost")
SERVER_EMAIL = DEFAULT_FROM_EMAIL
WHATSAPP_PROVIDER = env(
    "WHATSAPP_PROVIDER",
    default="cloud_api" if env("WHATSAPP_API_TOKEN", default="") else "console",
)

# Error tracking (Sentry or self-hosted GlitchTip), only when a DSN is configured.
SENTRY_DSN = env("SENTRY_DSN", default="")
if SENTRY_DSN:
    from apps.core.sentry import init as init_sentry

    init_sentry(SENTRY_DSN)

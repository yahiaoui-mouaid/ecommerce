"""Settings shared by every environment. Values that differ come from the environment."""

from decimal import Decimal
from pathlib import Path

import environ
from csp.constants import NONE, SELF
from django.utils.translation import gettext_lazy as _

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
# Local development reads .env; in production the variables come from the container.
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = True
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])

# Never "admin/": the emergency admin lives at a path set per environment.
ADMIN_URL = env("DJANGO_ADMIN_URL", default="gestion-admin/")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "axes",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
    "apps.core",
    "apps.accounts",
    "apps.locations",
    "apps.catalog",
    "apps.inventory",
    "apps.cart",
    "apps.orders",
    "apps.escrow",
    "apps.ratings",
    "apps.trends",
    "apps.dashboard",
    "apps.audit",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "csp.middleware.CSPMiddleware",
    "apps.core.security.SecurityHeadersMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "apps.dashboard.middleware.DashboardGuardMiddleware",
    "apps.core.request_info.AttributionMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Must stay last (django-axes requirement).
    "axes.middleware.AxesMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.template.context_processors.i18n",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.catalog.context_processors.navigation",
                "apps.cart.context_processors.cart",
                "apps.core.context_processors.shop",
            ],
        },
    },
]

DATABASES = {"default": env.db("DATABASE_URL")}
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=60)
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Authentication --------------------------------------------------------
# Business owners and their team have accounts; customers order without an account.
AUTH_USER_MODEL = "accounts.User"

AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Lock a username + IP pair after 5 failures for one hour.
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = 1
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_ON_SUCCESS = True

# --- Sessions and cookies --------------------------------------------------
SESSION_COOKIE_AGE = 60 * 60 * 24 * 7
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

# No inline scripts or styles, no third-party hosts. HTMX and Alpine (CSP build) work within this.
CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        "default-src": [SELF],
        "script-src": [SELF],
        "style-src": [SELF],
        "img-src": [SELF, "data:"],
        "font-src": [SELF],
        "connect-src": [SELF],
        "form-action": [SELF],
        "frame-ancestors": [NONE],
        "base-uri": [SELF],
        "object-src": [NONE],
    },
}

# --- Internationalization --------------------------------------------------
LANGUAGE_CODE = "fr"
LANGUAGES = [
    ("fr", _("Français")),
    ("ar", _("العربية")),
]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "Africa/Algiers"
USE_I18N = True
USE_TZ = True

# --- Static and media files ------------------------------------------------
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = env.path("DJANGO_STATIC_ROOT", default=BASE_DIR / "staticfiles")
MEDIA_URL = "/media/"
MEDIA_ROOT = env.path("DJANGO_MEDIA_ROOT", default=BASE_DIR / "media")

# Uploads are only accepted from managers; keep request bodies small anyway.
DATA_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024

# --- Logging ---------------------------------------------------------------
# Every handler passes through RedactPhoneFilter so customer phone numbers never reach logs.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "redact_phones": {"()": "apps.core.logging.RedactPhoneFilter"},
    },
    "formatters": {
        "plain": {"format": "{asctime} {levelname} {name} {message}", "style": "{"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "plain",
            "filters": ["redact_phones"],
        },
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "django.db.backends": {"level": "WARNING"},
    },
}

# --- Orders ----------------------------------------------------------------
CART_MAX_QTY_PER_LINE = 10
CART_MAX_LINES = 20
ORDER_MAX_PER_IP_PER_HOUR = env.int("ORDER_MAX_PER_IP_PER_HOUR", default=3)
ORDER_MAX_OPEN_PER_PHONE = env.int("ORDER_MAX_OPEN_PER_PHONE", default=3)
# A checkout form submitted faster than this is treated as a bot.
CHECKOUT_MIN_SECONDS = 3
CHECKOUT_MAX_AGE_SECONDS = 2 * 60 * 60
# Unconfirmed orders are cancelled (and their stock released) after this delay.
ORDER_UNCONFIRMED_EXPIRY_HOURS = env.int("ORDER_UNCONFIRMED_EXPIRY_HOURS", default=72)
ORDER_CONFIRMATION_LINK_DAYS = env.int("ORDER_CONFIRMATION_LINK_DAYS", default=45)
ORDER_RATING_WINDOW_DAYS = env.int("ORDER_RATING_WINDOW_DAYS", default=30)
RATING_PHONE_COOLDOWN_DAYS = env.int("RATING_PHONE_COOLDOWN_DAYS", default=14)
SIGNUP_MAX_PER_IP_PER_HOUR = env.int("SIGNUP_MAX_PER_IP_PER_HOUR", default=5)
ORDER_NOTIFICATION_EMAILS = env.list("ORDER_NOTIFICATION_EMAILS", default=[])
# Reverse proxies in front of Django whose X-Forwarded-For entries are trusted (Caddy = 1).
TRUSTED_PROXY_COUNT = env.int("TRUSTED_PROXY_COUNT", default=0)

# --- Escrow intermediary & WhatsApp OTP ------------------------------------
ESCROW_COMMISSION_RATE = Decimal(env("ESCROW_COMMISSION_RATE", default="0.05"))
ESCROW_PAYMENT_INSTRUCTIONS = {
    "ccp_account": env("ESCROW_CCP_ACCOUNT", default="00799999 0041234567 89"),
    "baridimob_rip": env("ESCROW_BARIDIMOB_RIP", default="00799999004123456789"),
    "account_holder": env("ESCROW_ACCOUNT_HOLDER", default="Plateforme Séquestre DZ (Démo)"),
    "bank_name": env("ESCROW_BANK_NAME", default="Algérie Poste / BaridiMob"),
}
OTP_EXPIRY_SECONDS = env.int("OTP_EXPIRY_SECONDS", default=300)
OTP_MAX_ATTEMPTS = env.int("OTP_MAX_ATTEMPTS", default=5)
OTP_RESEND_COOLDOWN_SECONDS = env.int("OTP_RESEND_COOLDOWN_SECONDS", default=60)
OTP_MAX_PER_HOUR = env.int("OTP_MAX_PER_HOUR", default=10)
OTP_SESSION_VALIDITY_SECONDS = env.int("OTP_SESSION_VALIDITY_SECONDS", default=1800)
WHATSAPP_PROVIDER = env("WHATSAPP_PROVIDER", default="console")
WHATSAPP_API_TOKEN = env("WHATSAPP_API_TOKEN", default="")
WHATSAPP_PHONE_NUMBER_ID = env("WHATSAPP_PHONE_NUMBER_ID", default="")

# --- Manager dashboard -----------------------------------------------------
SHOP_NAME = env("SHOP_NAME", default="Boutique")
# Seller identity shown in the footer, legal pages and delivery slips. Placeholders in
# brackets must be replaced before launch (checked by `manage.py check --deploy`).
SHOP = {
    "name": SHOP_NAME,
    "legal_name": env("SHOP_LEGAL_NAME", default="[RAISON SOCIALE]"),
    "address": env("SHOP_ADDRESS", default="[ADRESSE DU MAGASIN]"),
    "phone": env("SHOP_PHONE", default="[TÉLÉPHONE]"),
    "email": env("SHOP_EMAIL", default="[E-MAIL DE CONTACT]"),
    "hours": env("SHOP_HOURS", default="[HORAIRES]"),
    "rc": env("SHOP_RC", default="[N° REGISTRE DU COMMERCE]"),
    "nif": env("SHOP_NIF", default="[NIF]"),
    "host": env("SHOP_HOSTING", default="[HÉBERGEUR ET SON ADRESSE]"),
}
LOGIN_URL = "dashboard:login"
DASHBOARD_PREFIX = "/gestion/"
# Dashboard sessions end after this much inactivity, and in any case after the maximum.
DASHBOARD_IDLE_TIMEOUT = 45 * 60
DASHBOARD_MAX_SESSION = 12 * 60 * 60
OTP_TOTP_ISSUER = SHOP_NAME
AXES_LOCKOUT_TEMPLATE = "dashboard/auth/locked.html"
LOW_STOCK_EMAIL_ENABLED = env.bool("LOW_STOCK_EMAIL_ENABLED", default=True)

# --- Data retention (days) ---------------------------------------------------
# Applied by `manage.py purge_personal_data` (run daily). Check against your legal duties.
RETENTION_IP_HASH_DAYS = env.int("RETENTION_IP_HASH_DAYS", default=30)
RETENTION_CANCELLED_ORDER_DAYS = env.int("RETENTION_CANCELLED_ORDER_DAYS", default=90)
RETENTION_COMPLETED_ORDER_DAYS = env.int("RETENTION_COMPLETED_ORDER_DAYS", default=730)
RETENTION_LOGIN_ATTEMPTS_DAYS = env.int("RETENTION_LOGIN_ATTEMPTS_DAYS", default=90)
RETENTION_AUDIT_DAYS = env.int("RETENTION_AUDIT_DAYS", default=730)

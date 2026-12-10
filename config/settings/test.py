from .base import *  # noqa: F403

ALLOWED_HOSTS = ["testserver"]

# Fast hashing for tests only.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Tests log in with force_login; lockout behaviour gets its own tests.
AXES_ENABLED = False

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
WHATSAPP_PROVIDER = "console"

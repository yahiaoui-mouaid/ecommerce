"""WhatsApp 6-digit OTP generation, hashed storage, verification, and session binding."""

import hashlib
import hmac
import secrets
import time
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.orders.forms import normalize_phone

from . import whatsapp
from .models import PhoneOTPVerification

SESSION_VERIFIED_PHONE_KEY = "escrow_verified_phone"
SESSION_VERIFIED_SALT = "escrow-phone-otp"


class OTPError(Exception):
    """Base error for WhatsApp OTP operations (message is safe to display to the customer)."""


class OTPRateLimited(OTPError):
    """Raised when cooldown or hourly send quota is exceeded."""


class OTPInvalid(OTPError):
    """Raised when an OTP code does not match or max attempts are exhausted."""


class OTPExpired(OTPError):
    """Raised when no active unexpired OTP exists for the phone."""


def hash_otp(phone: str, code: str) -> str:
    msg = f"otp:{phone}:{code}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()


def mark_session_phone_verified(session, phone: str) -> None:
    payload = {"phone": phone, "at": int(time.time())}
    session[SESSION_VERIFIED_PHONE_KEY] = signing.dumps(payload, salt=SESSION_VERIFIED_SALT)


def get_verified_session_phone(session) -> str | None:
    raw = session.get(SESSION_VERIFIED_PHONE_KEY)
    if not raw:
        return None
    try:
        data = signing.loads(
            raw,
            salt=SESSION_VERIFIED_SALT,
            max_age=settings.OTP_SESSION_VALIDITY_SECONDS,
        )
    except signing.BadSignature:
        return None
    phone = data.get("phone") if isinstance(data, dict) else None
    return phone if isinstance(phone, str) and len(phone) == 10 else None


def clear_verified_session_phone(session) -> None:
    session.pop(SESSION_VERIFIED_PHONE_KEY, None)


@transaction.atomic
def request_otp(raw_phone: str, *, ip_hash: str = "") -> tuple[PhoneOTPVerification, str | None]:
    """Generate a hashed 6-digit WhatsApp OTP with cooldown and hourly rate limiting.

    Returns (record, dev_code) where dev_code is populated ONLY when DEBUG=True and
    WHATSAPP_PROVIDER == "console" so localhost testing works without paid credentials.
    """
    phone = normalize_phone(raw_phone)
    if not phone:
        raise OTPError(
            _("Entrez un numéro de mobile algérien valide (05, 06 ou 07 suivi de 8 chiffres).")
        )

    now = timezone.now()
    cooldown = timedelta(seconds=settings.OTP_RESEND_COOLDOWN_SECONDS)
    latest = PhoneOTPVerification.objects.filter(phone=phone).order_by("-created_at", "-pk").first()
    if latest and latest.created_at > now - cooldown:
        remaining = max(1, int((latest.created_at + cooldown - now).total_seconds()))
        raise OTPRateLimited(
            _("Veuillez patienter %(sec)s secondes avant de demander un nouveau code.")
            % {"sec": remaining}
        )

    hour_ago = now - timedelta(hours=1)
    if PhoneOTPVerification.objects.filter(phone=phone, created_at__gte=hour_ago).count() >= (
        settings.OTP_MAX_PER_HOUR
    ):
        raise OTPRateLimited(
            _("Trop de codes envoyés à ce numéro. Réessayez dans quelques minutes.")
        )
    if (
        ip_hash
        and PhoneOTPVerification.objects.filter(ip_hash=ip_hash, created_at__gte=hour_ago).count()
        >= settings.OTP_MAX_PER_HOUR * 2
    ):
        raise OTPRateLimited(
            _("Trop de demandes depuis cette connexion. Réessayez dans quelques minutes.")
        )

    # Invalidate prior unverified OTPs for this number so only the newest code can be used.
    PhoneOTPVerification.objects.filter(
        phone=phone, verified_at__isnull=True, expires_at__gt=now
    ).update(expires_at=now)

    code = f"{secrets.randbelow(1_000_000):06d}"
    record = PhoneOTPVerification.objects.create(
        phone=phone,
        code_hash=hash_otp(phone, code),
        expires_at=now + timedelta(seconds=settings.OTP_EXPIRY_SECONDS),
        ip_hash=ip_hash,
    )
    whatsapp.send_otp(phone, code)

    expose_dev_code = settings.DEBUG and settings.WHATSAPP_PROVIDER == "console"
    return record, (code if expose_dev_code else None)


def verify_otp(raw_phone: str, raw_code: str, *, session=None) -> PhoneOTPVerification:
    """Verify a 6-digit WhatsApp OTP code using constant-time HMAC comparison.

    Failed attempt increments are committed even when OTPInvalid is raised so brute-force
    throttling is never rolled back.
    """
    phone = normalize_phone(raw_phone)
    if not phone:
        raise OTPError(
            _("Entrez un numéro de mobile algérien valide (05, 06 ou 07 suivi de 8 chiffres).")
        )

    clean_code = "".join(ch for ch in (raw_code or "") if ch.isdigit())
    if len(clean_code) != 6:
        raise OTPInvalid(_("Entrez le code à 6 chiffres reçu sur WhatsApp."))

    error_to_raise: OTPError | None = None
    with transaction.atomic():
        record = (
            PhoneOTPVerification.objects.select_for_update()
            .filter(phone=phone, verified_at__isnull=True)
            .order_by("-created_at", "-pk")
            .first()
        )
        now = timezone.now()
        if record is None or record.expires_at <= now:
            raise OTPExpired(_("Ce code a expiré. Demandez un nouveau code sur WhatsApp."))

        if record.attempts >= settings.OTP_MAX_ATTEMPTS:
            raise OTPInvalid(_("Trop de tentatives incorrectes. Demandez un nouveau code."))

        expected = hash_otp(phone, clean_code)
        if not hmac.compare_digest(record.code_hash, expected):
            record.attempts += 1
            record.save(update_fields=["attempts"])
            if record.attempts >= settings.OTP_MAX_ATTEMPTS:
                error_to_raise = OTPInvalid(
                    _("Trop de tentatives incorrectes. Demandez un nouveau code.")
                )
            else:
                error_to_raise = OTPInvalid(
                    _("Code incorrect. Vérifiez votre message WhatsApp et réessayez.")
                )
        else:
            record.verified_at = now
            record.save(update_fields=["verified_at"])

    if error_to_raise is not None:
        raise error_to_raise

    if session is not None:
        mark_session_phone_verified(session, phone)
    return record

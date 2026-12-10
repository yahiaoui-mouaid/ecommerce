from decimal import Decimal

from apps.core.request_info import client_ip

from .models import AuditLog

# Never written to the audit log, whatever the caller passes.
SECRET_FIELDS = {
    "password",
    "password1",
    "password2",
    "token",
    "otp",
    "otp_code",
    "otp_token",
    "code",
    "code_hash",
    "whatsapp_token",
    "secret",
    "key",
}


def _clean(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if k not in SECRET_FIELDS}
    if isinstance(value, list | tuple):
        return [_clean(v) for v in value]
    if value is None or isinstance(value, str | int | float | bool):
        return value
    return str(value)


def record(request, action, obj=None, *, changes=None, user=None):
    """Write an audit entry. `request` may be None (commands); `user` overrides request.user."""
    user = user or (getattr(request, "user", None) if request else None)
    if user is not None and not user.is_authenticated:
        user = None
    ip = client_ip(request) if request else None
    return AuditLog.objects.create(
        actor=user,
        actor_name=user.get_username() if user else "",
        action=action,
        object_type=obj._meta.label if obj is not None else "",
        object_id=str(obj.pk) if obj is not None else "",
        object_repr=str(obj)[:200] if obj is not None else "",
        changes=_clean(changes or {}),
        ip=ip or None,
    )


def diff(before: dict, after: dict) -> dict:
    """{field: [old, new]} for the fields whose value changed."""
    return {k: [before.get(k), after[k]] for k in after if before.get(k) != after[k]}

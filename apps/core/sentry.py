"""Error tracking with no personal data: Sentry/GlitchTip only receive the error and stack.

Request bodies, cookies, query strings, user identity and IPs are removed, and phone numbers
are masked anywhere they could appear in messages or breadcrumbs.
"""

from .logging import MASK, PHONE_RE


def _mask(value):
    if isinstance(value, str):
        return PHONE_RE.sub(MASK, value)
    if isinstance(value, dict):
        return {k: _mask(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask(v) for v in value]
    return value


def before_send(event, hint):
    request = event.get("request") or {}
    for key in ("data", "cookies", "query_string", "env"):
        request.pop(key, None)
    headers = request.get("headers") or {}
    request["headers"] = {k: v for k, v in headers.items() if k.lower() in {"user-agent", "host"}}
    event.pop("user", None)
    for exc in (event.get("exception") or {}).get("values", []):
        exc["value"] = _mask(exc.get("value"))
        for frame in (exc.get("stacktrace") or {}).get("frames", []):
            frame.pop("vars", None)  # local variables may hold customer details
    if "logentry" in event:
        event["logentry"] = _mask(event["logentry"])
    if "message" in event:
        event["message"] = _mask(event["message"])
    for crumb in (event.get("breadcrumbs") or {}).get("values", []):
        crumb["message"] = _mask(crumb.get("message"))
        crumb.pop("data", None)
    return event


def init(dsn, environment="production"):
    import sentry_sdk
    from sentry_sdk.integrations.django import DjangoIntegration

    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        integrations=[DjangoIntegration()],
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
        traces_sample_rate=0,
        before_send=before_send,
    )

"""Optional error reporting. Does nothing unless SENTRY_DSN is set.

The Sentry SDK is deliberately not a hard dependency (requirements are hash-pinned):
install it on the host that should report (`pip install sentry-sdk`) and set SENTRY_DSN.
"""
import logging

from app import config

logger = logging.getLogger(__name__)
SENSITIVE_HEADERS = {"cookie", "authorization", "x-origin-verify", "cf-connecting-ip", "x-forwarded-for"}


def scrub_event(event, hint=None):
    """Drop cookies, credentials and bodies so a report never carries a visitor's data."""
    request = event.get("request") or {}
    request.pop("cookies", None)
    request.pop("data", None)
    request.pop("query_string", None)
    headers = request.get("headers")
    if isinstance(headers, dict):
        request["headers"] = {k: v for k, v in headers.items() if k.lower() not in SENSITIVE_HEADERS}
    event.pop("user", None)
    return event


def init_sentry() -> bool:
    if not config.SENTRY_DSN:
        return False
    try:
        import sentry_sdk
    except ImportError:
        logger.warning("SENTRY_DSN is set but sentry-sdk is not installed; error reporting stays off")
        return False
    sentry_sdk.init(dsn=config.SENTRY_DSN, send_default_pii=False, before_send=scrub_event,
                    traces_sample_rate=max(0.0, min(config.SENTRY_TRACES_RATE, 1.0)),
                    environment=config.APP_ENV)
    return True

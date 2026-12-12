"""Cloudflare Turnstile (free CAPTCHA). Off unless TURNSTILE_SECRET is set."""
import logging

import httpx

from app import config

logger = logging.getLogger(__name__)
VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def enabled() -> bool:
    return bool(config.TURNSTILE_SECRET)


def http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=5)


async def verify(token: str, remote_ip: str = "") -> bool:
    """True when the visitor passed the challenge, or when Turnstile is switched off.

    Fails closed: if Cloudflare cannot be reached the post is refused, not waved through.
    """
    if not enabled():
        return True
    if not token or len(token) > 2048:
        return False
    data = {"secret": config.TURNSTILE_SECRET, "response": token}
    if remote_ip and remote_ip != "unknown":
        data["remoteip"] = remote_ip
    try:
        async with http_client() as client:
            response = await client.post(VERIFY_URL, data=data)
        return response.status_code == 200 and response.json().get("success") is True
    except (httpx.HTTPError, ValueError):
        logger.warning("Turnstile verification unavailable; refusing the request")
        return False

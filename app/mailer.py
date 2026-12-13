"""Transactional email through Resend or Brevo (free tiers). Off until a key is configured."""
import logging

import httpx

from app import config

logger = logging.getLogger(__name__)


def enabled() -> bool:
    return bool(config.MAIL_FROM and (config.RESEND_API_KEY or config.BREVO_API_KEY))


def http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=10)


def _split_sender(sender: str) -> tuple[str, str]:
    if "<" in sender and sender.endswith(">"):
        name, _, address = sender[:-1].partition("<")
        return name.strip().strip('"'), address.strip()
    return "", sender.strip()


async def send(to: str, subject: str, text: str) -> bool:
    """True when the provider accepted the message. Never raises: a mail outage must not break a page."""
    if not enabled():
        return False
    try:
        async with http_client() as client:
            if config.RESEND_API_KEY:
                response = await client.post("https://api.resend.com/emails", json={
                    "from": config.MAIL_FROM, "to": [to], "subject": subject, "text": text},
                    headers={"Authorization": f"Bearer {config.RESEND_API_KEY}"})
            else:
                name, address = _split_sender(config.MAIL_FROM)
                response = await client.post("https://api.brevo.com/v3/smtp/email", json={
                    "sender": {"name": name or "Truyện Dịch Việt", "email": address}, "to": [{"email": to}],
                    "subject": subject, "textContent": text},
                    headers={"api-key": config.BREVO_API_KEY})
        ok = 200 <= response.status_code < 300
        if not ok:
            logger.warning("Mail provider refused a message (HTTP %s)", response.status_code)
        return ok
    except httpx.HTTPError as error:
        logger.warning("Mail provider unreachable (%s)", type(error).__name__)
        return False

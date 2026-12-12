"""Sign in with Google: OAuth 2.0 authorization-code flow over httpx, no extra dependency.

The ID token is read from Google's token endpoint over TLS (the direct channel Google documents as
trustworthy), and its claims are still checked: issuer, audience, expiry, nonce, verified email.
"""
import base64
import hashlib
import hmac
import json
import secrets
import time
from urllib.parse import urlencode

import httpx

from app import config

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = {"https://accounts.google.com", "accounts.google.com"}
COOKIE = "tdv_oauth"
FLOW_TTL = 600


class GoogleError(Exception):
    """The sign-in could not be completed; the message is safe to show a reader."""


def enabled() -> bool:
    return bool(config.GOOGLE_CLIENT_ID and config.GOOGLE_CLIENT_SECRET)


def redirect_uri(request) -> str:
    if config.GOOGLE_REDIRECT_URI:
        return config.GOOGLE_REDIRECT_URI
    base = config.SITE_URL or str(request.base_url).rstrip("/")
    return f"{base}/dang-nhap/google/callback"


def http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=10)


def _sign(value: str) -> str:
    return hmac.new(config.SESSION_SECRET.encode(), f"oauth:{value}".encode(), hashlib.sha256).hexdigest()


def start_flow(mode: str = "login") -> tuple[str, str]:
    """(state, cookie value). The cookie binds state, nonce and mode to this browser."""
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    payload = f"{state}.{nonce}.{mode}.{int(time.time())}"
    return state, f"{payload}.{_sign(payload)}"


def read_flow(cookie: str, state: str) -> tuple[str, str]:
    """(nonce, mode) when the cookie is genuine, fresh and matches the returned state."""
    try:
        payload, signature = cookie.rsplit(".", 1)
        saved_state, nonce, mode, issued = payload.split(".")
        valid = (hmac.compare_digest(signature, _sign(payload)) and hmac.compare_digest(saved_state, state or "")
                 and 0 <= time.time() - int(issued) <= FLOW_TTL and mode in {"login", "link"})
    except ValueError:
        valid = False
    if not valid:
        raise GoogleError("Phiên đăng nhập Google đã hết hạn. Vui lòng thử lại.")
    return nonce, mode


def authorize_url(request, state: str, nonce: str) -> str:
    return AUTH_URL + "?" + urlencode({
        "client_id": config.GOOGLE_CLIENT_ID, "redirect_uri": redirect_uri(request), "response_type": "code",
        "scope": "openid email profile", "state": state, "nonce": nonce, "prompt": "select_account"})


def nonce_of(cookie: str) -> str:
    return cookie.split(".")[1]


def _claims(id_token: str) -> dict:
    try:
        body = id_token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (ValueError, IndexError):
        raise GoogleError("Google trả về dữ liệu không hợp lệ.")


def check_claims(claims: dict, nonce: str, now: float | None = None) -> dict:
    """The identity to use, or GoogleError. Only a verified email address is accepted."""
    now = time.time() if now is None else now
    audience = claims.get("aud")
    audience_ok = audience == config.GOOGLE_CLIENT_ID or (isinstance(audience, list) and config.GOOGLE_CLIENT_ID in audience)
    if claims.get("iss") not in ISSUERS or not audience_ok:
        raise GoogleError("Google trả về dữ liệu không hợp lệ.")
    if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] < now:
        raise GoogleError("Phiên đăng nhập Google đã hết hạn. Vui lòng thử lại.")
    if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
        raise GoogleError("Phiên đăng nhập Google không khớp. Vui lòng thử lại.")
    subject = str(claims.get("sub", ""))
    if not subject or len(subject) > 255:
        raise GoogleError("Google trả về dữ liệu không hợp lệ.")
    if claims.get("email_verified") is not True or not claims.get("email"):
        raise GoogleError("Email Google của bạn chưa được xác minh.")
    return {"subject": subject, "email": str(claims["email"]).strip().lower()[:255],
            "name": str(claims.get("name") or claims.get("given_name") or "")[:100]}


async def exchange(request, code: str, nonce: str) -> dict:
    try:
        async with http_client() as client:
            response = await client.post(TOKEN_URL, data={
                "code": code, "client_id": config.GOOGLE_CLIENT_ID, "client_secret": config.GOOGLE_CLIENT_SECRET,
                "redirect_uri": redirect_uri(request), "grant_type": "authorization_code"})
        if response.status_code != 200:
            raise GoogleError("Google từ chối đăng nhập. Vui lòng thử lại.")
        id_token = response.json().get("id_token", "")
    except (httpx.HTTPError, ValueError):
        raise GoogleError("Không kết nối được Google. Vui lòng thử lại sau.")
    return check_claims(_claims(id_token), nonce)

"""RFC 6238 time-based one-time passwords for the admin's second login step (standard library only).

    python -m app.totp new      # prints a secret and the otpauth:// address for an authenticator app
"""
import base64
import hashlib
import hmac
import secrets
import struct
import sys
import time
from urllib.parse import quote

STEP_SECONDS = 30
DIGITS = 6
_last_step = {}  # secret -> last accepted time step, so a code cannot be replayed


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _key(secret: str) -> bytes:
    cleaned = secret.strip().replace(" ", "").upper()
    return base64.b32decode(cleaned + "=" * (-len(cleaned) % 8))


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(_key(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 10 ** DIGITS
    return f"{number:0{DIGITS}d}"


def verify(secret: str, code: str, now: float | None = None, window: int = 1) -> bool:
    """Accept the current code and one step either side (clock drift); each step only once."""
    code = (code or "").strip().replace(" ", "")
    if not secret or len(code) != DIGITS or not code.isdigit():
        return False
    try:
        current = int((time.time() if now is None else now) // STEP_SECONDS)
        matched = None
        for step in range(current - window, current + window + 1):
            if hmac.compare_digest(code_at(secret, step), code):
                matched = step
        if matched is None or matched <= _last_step.get(secret, -1):
            return False
    except ValueError:  # malformed secret
        return False
    _last_step[secret] = matched
    return True


def provisioning_uri(secret: str, account: str, issuer: str = "Truyen Dich Viet") -> str:
    return f"otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret}&issuer={quote(issuer)}&digits={DIGITS}&period={STEP_SECONDS}"


if __name__ == "__main__":
    if sys.argv[1:] != ["new"]:
        raise SystemExit("usage: python -m app.totp new")
    secret = new_secret()
    print(f"ADMIN_TOTP_SECRET={secret}")
    print("Thêm khoá trên vào biến môi trường, rồi mở Google Authenticator > + > Nhập khoá thiết lập và dán khoá,")
    print("hoặc quét mã QR tạo từ địa chỉ sau bằng bất kỳ công cụ QR nào:")
    print(provisioning_uri(secret, "admin"))

"""Fewer bytes out of the free origin: compressed pages and browser-cached static files.

Render's free plan includes 5 GB of outbound bandwidth a month and suspends the
service when it runs out (render.com/docs/outbound-bandwidth). An uncompressed
chapter page measured about 128 KB and the first visit pulled about 1.1 MB of
CSS, JS and images, so a few thousand visits used the whole month.
"""
from starlette.middleware.gzip import GZipMiddleware
from starlette.staticfiles import StaticFiles

from app import config
from app.auth import COOKIE_NAME, USER_COOKIE_NAME

SESSION_COOKIES = (f"{COOKIE_NAME}=".encode(), f"{USER_COOKIE_NAME}=".encode())
# Downloads are files (EPUB is already a zip) and admin pages carry CSRF tokens.
UNCOMPRESSED_PREFIXES = ("/admin", "/novel/")


class AnonymousGZipMiddleware:
    """gzip for visitors without a session cookie.

    Pages seen by a signed-in admin or reader can hold secrets (CSRF tokens) next to
    text the visitor typed; compressing those invites BREACH-style guessing. They are
    a small share of the traffic, so they simply stay uncompressed.
    """

    def __init__(self, app, minimum_size: int = 1024):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not config.GZIP_MIN_BYTES or not self.wanted(scope):
            await self.app(scope, receive, send)
            return
        self.gzip.minimum_size = config.GZIP_MIN_BYTES
        await self.gzip(scope, receive, send)

    @staticmethod
    def wanted(scope) -> bool:
        path = scope.get("path", "")
        if path.startswith(UNCOMPRESSED_PREFIXES) or path.endswith("/download"):
            return False
        for name, value in scope.get("headers", []):
            if name == b"cookie" and any(cookie in value for cookie in SESSION_COOKIES):
                return False
        return True


class CachedStaticFiles(StaticFiles):
    """/static/* with a browser and CDN lifetime, so repeat page views stop re-asking.

    The file names carry no content hash, so the lifetime stays short (a day by
    default) and a deploy reaches every visitor within that day.
    """

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        if config.STATIC_CACHE_SECONDS and response.status_code == 200:
            seconds = config.STATIC_CACHE_SECONDS
            response.headers["Cache-Control"] = f"public, max-age={seconds}, stale-while-revalidate={seconds * 7}"
        return response


BOT_REFUSAL = b"Crawling this site is not allowed. See /robots.txt.\n"


class BlockedBotMiddleware:
    """Refuse the crawlers in config.BLOCKED_BOTS before any work is done for them.

    Runs outside every other middleware, so a refused request costs no database lookup,
    no session check and about 50 bytes of bandwidth. /robots.txt stays open so the
    crawler can read that it is not welcome and stop asking.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path") != "/robots.txt" and is_blocked_bot(scope):
            await send({"type": "http.response.start", "status": 403, "headers": [
                (b"content-type", b"text/plain; charset=utf-8"),
                (b"content-length", str(len(BOT_REFUSAL)).encode()),
                (b"cache-control", b"no-store"),
                (b"x-robots-tag", b"noindex, nofollow"),
            ]})
            await send({"type": "http.response.body", "body": BOT_REFUSAL})
            return
        await self.app(scope, receive, send)


def is_blocked_bot(scope) -> bool:
    if not config.BLOCKED_BOTS:
        return False
    for name, value in scope.get("headers", []):
        if name == b"user-agent":
            agent = value.decode("latin-1").lower()
            return any(bot.lower() in agent for bot in config.BLOCKED_BOTS)
    return False

import asyncio
import logging
import secrets
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy import text

from app import auth as auth_module
from app import config, rights
from app.body_limit import BodyLimitMiddleware
from app.delivery import AnonymousGZipMiddleware, BlockedBotMiddleware, CachedStaticFiles
from app.auth import (COOKIE_NAME, USER_COOKIE_NAME, RateLimiter, check_origin, client_ip, get_session,
                      get_user_session, keyed_hash)
from app.database import AsyncSessionLocal, engine, init_db
from app.models import AuditLog
from app.routes import account, admin, auth, lookup, public
from app import view_counter

logger = logging.getLogger(__name__)

# Pages whose HTML is identical for every anonymous visitor, so a shared cache
# (Cloudflare) may keep one copy. Search results, exports and the JSON API stay out.
PUBLIC_PAGE = re.compile(r"^/(?:truyen/[a-z0-9-]*\d+(?:/chuong-\d+)?|the-loai(?:/[^/]+)?|bang-xep-hang|truyen-ai)?$")
CHAPTER_PAGE = re.compile(r"^/truyen/[a-z0-9-]*\d+/chuong-\d+$")
# JSON that is the same for every visitor: the reader's chapter drawer. A CDN copy spares
# the free database one full catalogue read each time a reader opens the drawer.
PUBLIC_API = re.compile(r"^/api/novels/\d+/chapters$")
# (attempts, seconds) per visitor for the reader account endpoints. The general
# write limit (20/min) is far too loose for guessing passwords or minting accounts.
READER_AUTH_LIMITS = {
    "/api/user/login": (10, 300), "/api/user/register": (5, 3600), "/api/user/password/forgot": (3, 3600),
    "/api/user/password/reset": (10, 3600), "/api/user/password/change": (10, 3600), "/api/user/email": (5, 3600),
    "/api/comments/report": (10, 3600)}
NOINDEX_PREFIXES = ("/admin", "/api/", "/tim-kiem")


def apply_edge_cache(request: Request, response) -> None:
    """Let a CDN share anonymous pages, and forbid it for anything personalised."""
    path = request.url.path
    if request.method not in {"GET", "HEAD"} or response.status_code != 200:
        return
    if not PUBLIC_PAGE.match(path) and not PUBLIC_API.match(path):
        return
    if "cache-control" in response.headers:
        return
    if COOKIE_NAME in request.cookies or USER_COOKIE_NAME in request.cookies:
        response.headers["Cache-Control"] = "private, no-store"
    elif "set-cookie" not in response.headers:
        seconds = config.CHAPTER_CACHE_SECONDS if CHAPTER_PAGE.match(path) else config.PUBLIC_CACHE_SECONDS
        if seconds:
            response.headers["Cache-Control"] = f"public, max-age=0, s-maxage={seconds}, stale-while-revalidate=86400"


BASE_CSP = "base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'"
# Every script origin the pages load: the site itself, Turnstile, and Cloudflare Web Analytics.
SCRIPT_SOURCES = "'self' https://challenges.cloudflare.com https://static.cloudflareinsights.com"


# Chỉ thêm khi quảng cáo bật (docs/ADS.md): script của AdSense và khung quảng cáo của Google.
ADS_SCRIPT_SOURCES = ("https://pagead2.googlesyndication.com https://googleads.g.doubleclick.net "
                      "https://tpc.googlesyndication.com https://www.googletagservices.com https://adservice.google.com")
ADS_FRAME_SOURCES = ("https://googleads.g.doubleclick.net https://tpc.googlesyndication.com "
                     "https://*.safeframe.googlesyndication.com")


def csp_headers(nonce: str) -> dict:
    """The CSP header(s) for one response, according to CSP_MODE (off, report-only, enforce)."""
    scripts, frames = SCRIPT_SOURCES, "https://challenges.cloudflare.com"
    if config.ADS_ENABLED and config.ADS_SLOTS:
        scripts, frames = f"{scripts} {ADS_SCRIPT_SOURCES}", f"{frames} {ADS_FRAME_SOURCES}"
    script = f"script-src {scripts} 'nonce-{nonce}'; frame-src {frames}"
    if config.CSP_MODE == "enforce":
        return {"Content-Security-Policy": f"{BASE_CSP}; {script}"}
    headers = {"Content-Security-Policy": BASE_CSP}
    if config.CSP_MODE == "report-only":
        headers["Content-Security-Policy-Report-Only"] = f"{script}; report-uri /api/csp-report"
    return headers


@asynccontextmanager
async def lifespan(app: FastAPI):
    config.validate_production()
    from app.monitoring import init_sentry
    init_sentry()
    if config.ADMIN_USERNAME and not auth_module.is_password_hash(config.ADMIN_PASSWORD_HASH):
        logger.warning("ADMIN_PASSWORD_HASH is not a PBKDF2 hash: admin login is disabled until it is replaced "
                       "(generate one with: python -m app.auth hash-password)")
    await init_db()
    embedded = None
    flusher = asyncio.create_task(view_counter.flush_loop()) if view_counter.enabled() else None
    if config.RUN_EMBEDDED_WORKER:
        from app.embedded_worker import start_embedded_worker
        embedded = await start_embedded_worker()
    try:
        yield
    finally:
        if embedded is not None:
            await embedded.stop()
        if flusher is not None:
            flusher.cancel()
        # Render stops an idle free instance after 15 minutes: keep the counts it held.
        await view_counter.batcher.flush()
        await engine.dispose()


app = FastAPI(title="Tìm Truyện", lifespan=lifespan, docs_url=None if config.APP_ENV == "production" else "/docs")
app.state.rate_limiter = RateLimiter()
app.mount("/static", CachedStaticFiles(directory=str(config.BASE_DIR / "app" / "static")), name="static")
app.add_middleware(BodyLimitMiddleware)
app.include_router(auth.router)
app.include_router(account.router)
app.include_router(public.router)
app.include_router(lookup.router)
app.include_router(admin.router)


@app.middleware("http")
async def security_boundary(request: Request, call_next):
    request.state.csp_nonce = secrets.token_urlsafe(16)
    request.state.admin_session = await get_session(request)
    request.state.user_session, request.state.current_user = await get_user_session(request)
    path = request.url.path
    request.state.actor_ip = client_ip(request)
    request.state.actor_key = keyed_hash(request.state.actor_ip)
    if path.startswith("/admin") and path not in {"/admin/login", "/admin/logout"} and not request.state.admin_session:
        return RedirectResponse("/admin/login", status_code=303)
    limit = 5 if path == "/admin/login" and request.method == "POST" else 300
    window = 300 if limit == 5 else 60
    key = f"{request.state.actor_key}:{'login' if limit == 5 else 'all'}"
    if not path.startswith(("/static/", "/health/")) and not app.state.rate_limiter.allow(key, limit, window):
        return JSONResponse({"detail": "Bạn thao tác hơi nhanh, đợi chút rồi thử lại nhé."}, status_code=429, headers={"Retry-After": str(window)})
    reader_limit = READER_AUTH_LIMITS.get(path) if request.method == "POST" else None
    if reader_limit and not app.state.rate_limiter.allow(f"{request.state.actor_key}:{path}", *reader_limit):
        return JSONResponse({"detail": "Bạn thử nhiều lần quá, đợi chút rồi thử lại nhé."}, status_code=429,
                            headers={"Retry-After": str(reader_limit[1])})
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        try:
            check_origin(request)
        except HTTPException as error:
            return JSONResponse({"detail": error.detail}, status_code=error.status_code)
        if not request.state.admin_session and path != "/admin/login":
            if not app.state.rate_limiter.allow(f"write:{request.state.actor_key}", 20, 60):
                return JSONResponse({"detail": "Bạn gửi hơi nhanh, đợi chút rồi gửi tiếp nhé."}, status_code=429)
    if request.method == "GET" and not path.startswith(("/static/", "/health")) and rights.expiry_gate.due():
        # Licence end dates are applied on the back of real traffic (no timer waking the database).
        await rights.expiry_gate.run(AsyncSessionLocal)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers.update(csp_headers(request.state.csp_nonce))
    if config.APP_ENV == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if path.startswith(NOINDEX_PREFIXES):
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
    apply_edge_cache(request, response)
    if request.state.admin_session or path.startswith(("/admin", "/api/auth")):
        response.headers["Cache-Control"] = "no-store"
    if request.state.admin_session and request.method not in {"GET", "HEAD", "OPTIONS"}:
        async with AsyncSessionLocal() as db:
            db.add(AuditLog(username=request.state.admin_session.username, action=f"{request.method} {path}"[:255], status_code=response.status_code))
            await db.commit()
    return response


@app.exception_handler(StarletteHTTPException)
async def friendly_http_error(request: Request, error: StarletteHTTPException):
    """Readers who open a missing page in the browser get a real page, not raw JSON.

    API calls, admin pages and non-GET requests keep FastAPI's JSON response.
    """
    wants_html = "text/html" in request.headers.get("accept", "")
    path = request.url.path
    if (
        error.status_code == 404
        and request.method == "GET"
        and wants_html
        and not path.startswith(("/api", "/admin", "/static"))
    ):
        from app.web import templates

        return templates.TemplateResponse(request, "404.html", {}, status_code=404)
    return await http_exception_handler(request, error)


# Added last, so it wraps everything above and compresses the final response.
app.add_middleware(AnonymousGZipMiddleware)
# Outermost: AI crawlers are turned away before any other work (docs/CHIU_TAI.md).
app.add_middleware(BlockedBotMiddleware)


@app.exception_handler(ValueError)
async def invalid_value(request, error):
    logger.warning("Invalid operation on %s (%s)", request.url.path, type(error).__name__)
    return JSONResponse({"detail": "Có gì đó chưa đúng, bạn thử lại nhé."}, status_code=422)


@app.exception_handler(Exception)
async def internal_error(request, error):
    logger.error("Unhandled error on %s (%s): %s", request.url.path, type(error).__name__, error, exc_info=True)
    return JSONResponse({"detail": "Web đang gặp trục trặc, bạn thử lại sau ít phút nhé."}, status_code=500)


# Health answers must never come from a cache: the deploy workflow reads them to see
# which release is serving and whether it can reach the database.
NO_STORE = {"Cache-Control": "no-store"}


@app.get("/health/live")
async def liveness():
    return JSONResponse({"status": "ok", "release": config.RELEASE_SHA[:12] or None}, headers=NO_STORE)


@app.get("/health/ready")
async def readiness():
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(text("SELECT id FROM novels LIMIT 1"))
        return JSONResponse({"status": "ready"}, headers=NO_STORE)
    except Exception:
        return JSONResponse({"status": "unavailable"}, status_code=503, headers=NO_STORE)

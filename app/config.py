"""Environment configuration shared by web and the single-host worker."""
import os
import re
import secrets
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
if os.getenv("SKIP_DOTENV", "0") != "1":
    load_dotenv(BASE_DIR / ".env")


def integer(name: str, default: int, minimum: int = 1, maximum: int = 1_000_000_000) -> int:
    value = int(os.getenv(name, str(default)))
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


APP_ENV = os.getenv("APP_ENV", "development")


def release_sha() -> str:
    """The commit this process runs: RELEASE_SHA baked into an image, or Render's RENDER_GIT_COMMIT.

    /health/live reports it so the deploy workflow can tell when the new release is serving."""
    for name in ("RELEASE_SHA", "RENDER_GIT_COMMIT"):
        value = os.getenv(name, "").strip().lower()
        if re.fullmatch(r"[0-9a-f]{7,40}", value):
            return value
    return ""


RELEASE_SHA = release_sha()
APIKEY_DEEPSEEK = os.getenv("APIKEY_DEEPSEEK", "")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_MAX_TOKENS = integer("DEEPSEEK_MAX_TOKENS", 8192, 256, 32768)
MAX_CONCURRENT_TRANSLATIONS = integer("MAX_CONCURRENT_TRANSLATIONS", 3, 1, 5)
REQUEST_TIMEOUT = integer("REQUEST_TIMEOUT", 90, 5, 600)
TRANSLATION_DAILY_TOKEN_LIMIT = integer("TRANSLATION_DAILY_TOKEN_LIMIT", 100_000, 0)
# deepseek-flash list prices (cache miss, USD per million tokens; api-docs.deepseek.com/quick_start/pricing).
# Peak hours (01-04 and 06-10 UTC, Mon-Fri) cost 0.30 / 1.20 and everything else half of that. Estimates and
# spending caps use the peak rate so they never under-count.
DEEPSEEK_INPUT_USD_PER_MILLION = float(os.getenv("DEEPSEEK_INPUT_USD_PER_MILLION", "0.30"))
DEEPSEEK_OUTPUT_USD_PER_MILLION = float(os.getenv("DEEPSEEK_OUTPUT_USD_PER_MILLION", "1.20"))
# Idea search ("I only remember the plot"). Jev (TypeSafe) ranks cards that
# DeepSeek wrote once at ingest; with no key the feature stays off.
JEV_API_KEY = os.getenv("JEV_API_KEY", "")
JEV_BASE_URL = os.getenv("JEV_BASE_URL", "https://api.typesafe.ai")
JEV_MODEL = os.getenv("JEV_MODEL", "jev-1.14.0")  # pinned: the aliases move
JEV_TIMEOUT = integer("JEV_TIMEOUT", 30, 3, 120)
JEV_INPUT_USD_PER_MILLION = float(os.getenv("JEV_INPUT_USD_PER_MILLION", "0.042"))
# One Jev `choice` question accepts 1..255 options; keep room for the "none" option.
IDEA_SEARCH_MAX_OPTIONS = integer("IDEA_SEARCH_MAX_OPTIONS", 200, 10, 250)
IDEA_SEARCH_DAILY_LIMIT = integer("IDEA_SEARCH_DAILY_LIMIT", 2000, 0)
# The Chinese original is copied from the source site. It stays out of the public
# pages and downloads unless the operator opts in (e.g. for a private deployment).
SITE_NAME = os.getenv("SITE_NAME", "Tìm Truyện").strip()
# Shown on the Contact, DMCA and Privacy pages. Empty = those pages say the address is not set up yet.
CONTACT_EMAIL = os.getenv("CONTACT_EMAIL", "").strip()
# Optional integrations; each is off until its variable is set.
TURNSTILE_SITEKEY = os.getenv("TURNSTILE_SITEKEY", "").strip()
TURNSTILE_SECRET = os.getenv("TURNSTILE_SECRET", "").strip()
# Email (password reset, address verification). Resend or Brevo free tier; neither set = feature off.
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "").strip()
BREVO_API_KEY = os.getenv("BREVO_API_KEY", "").strip()
MAIL_FROM = os.getenv("MAIL_FROM", "").strip()  # e.g. "Tìm Truyện <no-reply@your-domain>"
# Sign in with Google (OAuth 2.0). Off unless both are set. The redirect URI to register at Google is
# {SITE_URL}/dang-nhap/google/callback unless GOOGLE_REDIRECT_URI overrides it.
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "").strip()
# Base32 secret for the admin's second step (python -m app.totp new). Empty = login by password alone.
ADMIN_TOTP_SECRET = os.getenv("ADMIN_TOTP_SECRET", "").strip().replace(" ", "")
# "off", "report-only" (log violations, block nothing) or "enforce" (see docs/SECURITY_HEADERS.md).
CSP_MODE = os.getenv("CSP_MODE", "off").strip().lower()
SHOW_RAW_TEXT = os.getenv("SHOW_RAW_TEXT", "0").strip().lower() in ("1", "true", "yes")
MAX_EXPORT_CHAPTERS = integer("MAX_EXPORT_CHAPTERS", 500, 1, 2000)
EXPORT_TTL_HOURS = integer("EXPORT_TTL_HOURS", 24, 1, 168)
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "")
ADMIN_PASSWORD_HASH = os.getenv("ADMIN_PASSWORD_HASH", "")
SESSION_SECRET = os.getenv("SESSION_SECRET") or secrets.token_urlsafe(48)
SESSION_TTL_SECONDS = integer("SESSION_TTL_SECONDS", 28800, 300, 86400)
SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", str(APP_ENV == "production")).lower() == "true"
# Single-service hosts (Render free) have no separate worker process, so the
# web process must drive the queue and the source sync itself.
RUN_EMBEDDED_WORKER = os.getenv("RUN_EMBEDDED_WORKER", "0").strip().lower() in ("1", "true", "yes")
CRAWLER_ALLOWED_HOSTS = tuple(host.strip().lower() for host in os.getenv(
    "CRAWLER_ALLOWED_HOSTS", "www.piaotia.com,piaotia.com,www.piaotian.com,piaotian.com,www.biquge.com,biquge.com"
).split(",") if host.strip())

# Public origin used in canonical links, the sitemap and robots.txt. Leave empty
# until the site has its own domain: pages then omit canonical tags instead of
# advertising the throwaway *.onrender.com address to search engines.
SITE_URL = os.getenv("SITE_URL", "").strip().rstrip("/")
# Where the pre-made chapter audio (scripts/audio_server.py behind a Cloudflare Tunnel) is served from, e.g.
# https://audio.tim-truyen.win. Empty = the reader only offers the browser's own voices. The browser, not
# this server, fetches from it, so it costs the origin and the database nothing (docs/AUDIO.md).
AUDIO_BASE_URL = os.getenv("AUDIO_BASE_URL", "").strip().rstrip("/")
if AUDIO_BASE_URL and not re.fullmatch(r"https://[a-z0-9.-]+(:\d+)?(/[A-Za-z0-9._~/-]*)?|http://(localhost|127\.0\.0\.1)(:\d+)?", AUDIO_BASE_URL):
    raise ValueError("AUDIO_BASE_URL must be an https:// address (or http://localhost for testing)")
# Behind Cloudflare every visitor reaches the app from a Cloudflare address, so
# the rate limiter must key on CF-Connecting-IP. Only honour that header when
# told to, and prefer a shared secret (a Cloudflare Transform Rule adds
# X-Origin-Verify) so a request that skips Cloudflare cannot forge it.
TRUST_CLOUDFLARE = os.getenv("TRUST_CLOUDFLARE", "0").strip().lower() in ("1", "true", "yes")
CLOUDFLARE_ORIGIN_SECRET = os.getenv("CLOUDFLARE_ORIGIN_SECRET", "")
# Optional: lets a copyright takedown empty the Cloudflare cache at once (app/edge_purge.py).
CLOUDFLARE_ZONE_ID = os.getenv("CLOUDFLARE_ZONE_ID", "").strip()
CLOUDFLARE_API_TOKEN = os.getenv("CLOUDFLARE_API_TOKEN", "").strip()
# How long a shared cache (Cloudflare) may keep an anonymous public page. 0 turns it off.
PUBLIC_CACHE_SECONDS = integer("PUBLIC_CACHE_SECONDS", 300, 0, 86400)
# Translated chapter text almost never changes, so its pages may stay cached longer
# (this also spares the free Render instance). Cached hits do not reach the app, so
# the daily reader count only sees one visit per cache window.
CHAPTER_CACHE_SECONDS = integer("CHAPTER_CACHE_SECONDS", 3600, 0, 604800)
# Load on the free plans (docs/CHIU_TAI.md). Render's free plan includes 5 GB of outbound
# bandwidth a month; Neon's free compute is 100 CU-hours a month.
# gzip anonymous responses of at least this many bytes. 0 turns compression off.
GZIP_MIN_BYTES = integer("GZIP_MIN_BYTES", 1024, 0, 1_000_000)
# Browser/CDN lifetime of /static/* files (names carry no hash, so keep it short). 0 = no header.
STATIC_CACHE_SECONDS = integer("STATIC_CACHE_SECONDS", 86400, 0, 31_536_000)
# Count readers in memory and write them every N seconds (and at shutdown) instead of on
# every page. 0 writes on every page as before.
VIEW_FLUSH_SECONDS = integer("VIEW_FLUSH_SECONDS", 0, 0, 86400)
# Crawlers that collect pages to train AI models. They walk every chapter page, one or
# two a second, and alone used most of Render's free 5 GB a month in December 2026.
# They are told no in robots.txt and refused with a tiny 403 (in case they ignore it).
# Search engines (Googlebot, Bingbot) and link previews (facebookexternalhit) stay.
# Set BLOCKED_BOTS to an empty string to let everything in.
BLOCKED_BOTS = tuple(name.strip() for name in os.getenv(
    "BLOCKED_BOTS",
    "GPTBot,meta-externalagent,meta-externalfetcher,ClaudeBot,anthropic-ai,CCBot,Bytespider,"
    "Amazonbot,PerplexityBot,Applebot-Extended,Diffbot,ImagesiftBot,Timpibot,omgili,"
    "cohere-ai,AI2Bot,PetalBot,DataForSeoBot",
).split(",") if name.strip())
# Optional monitoring. Both are off unless set.
SENTRY_DSN = os.getenv("SENTRY_DSN", "").strip()
SENTRY_TRACES_RATE = float(os.getenv("SENTRY_TRACES_RATE", "0") or 0)
CF_ANALYTICS_TOKEN = os.getenv("CF_ANALYTICS_TOKEN", "").strip()

# Quảng cáo (docs/ADS.md). Mặc định tắt. Chỉ bật khi có đủ mã nhà xuất bản AdSense hợp lệ; mã khối quảng cáo
# từng vị trí để trống thì vị trí đó không hiện. Không nhúng script của mạng quảng cáo nào khi tắt.
ADSENSE_CLIENT = os.getenv("ADSENSE_CLIENT", "").strip()
ADS_ENABLED = (os.getenv("ADS_ENABLED", "0").strip().lower() in ("1", "true", "yes")
               and re.fullmatch(r"ca-pub-\d{10,20}", ADSENSE_CLIENT) is not None)
ADS_SLOTS = {name: value for name, value in (
    ("inline", os.getenv("ADS_SLOT_INLINE", "").strip()),
    ("top", os.getenv("ADS_SLOT_TOP", "").strip()),
    ("bottom", os.getenv("ADS_SLOT_BOTTOM", "").strip()),
) if re.fullmatch(r"\d{6,20}", value)}

DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data"))).resolve()
EXPORT_DIR = DATA_DIR / "exports"
DATA_DIR.mkdir(parents=True, exist_ok=True)
EXPORT_DIR.mkdir(parents=True, exist_ok=True)
# asyncpg takes driver keywords, not libpq's. Managed Postgres (Neon, Supabase)
# hands out libpq connection strings, so translate what maps and drop what does
# not: a leftover such as `channel_binding` reaches asyncpg.connect() as an
# unexpected keyword argument and every connection fails at startup.
ASYNCPG_QUERY_KEYS = frozenset({"ssl", "target_session_attrs", "krbsrvname", "gsslib"})
SSLMODE_TO_SSL = {"disable": "disable", "allow": "prefer", "prefer": "prefer",
                  "require": "require", "verify-ca": "verify-ca", "verify-full": "verify-full"}


def normalize_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://"):]
    if "asyncpg" not in url:
        return url
    parts = urlsplit(url)
    kept = {}
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key == "sslmode":
            # An unknown mode must not silently downgrade TLS.
            kept["ssl"] = SSLMODE_TO_SSL.get(value.lower(), "require")
        elif key in ASYNCPG_QUERY_KEYS:
            kept[key] = value
    return urlunsplit(parts._replace(query=urlencode(kept)))


RAW_DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite+aiosqlite:///{DATA_DIR / 'novels.db'}")
DATABASE_URL = normalize_database_url(RAW_DATABASE_URL)
DATABASE_SYNC_URL = DATABASE_URL.replace("sqlite+aiosqlite:", "sqlite:").replace("postgresql+asyncpg:", "postgresql:")


def validate_production() -> None:
    if APP_ENV != "production":
        return
    if not ADMIN_USERNAME or not ADMIN_PASSWORD_HASH:
        raise RuntimeError("Configure ADMIN_USERNAME and ADMIN_PASSWORD_HASH before production startup")
    if len(os.getenv("SESSION_SECRET", "")) < 32 or not SESSION_COOKIE_SECURE:
        raise RuntimeError("Production requires SESSION_SECRET (32+ characters) and secure session cookies")
    if SITE_URL and not SITE_URL.startswith("https://"):
        raise RuntimeError("SITE_URL must start with https:// in production")

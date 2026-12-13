import hashlib
import re
from fastapi.templating import Jinja2Templates
from app import config
from app.chapter_text import chapter_body
from app.config import BASE_DIR


def identity_context(request):
    admin_session = getattr(request.state, "admin_session", None)
    current_user = getattr(request.state, "current_user", None)
    return {
        "is_admin": admin_session is not None,
        "admin_username": admin_session.username if admin_session else "",
        "current_user": current_user,
        "is_user_authenticated": current_user is not None
    }


def display_context(request):
    return {"show_raw_text": config.SHOW_RAW_TEXT, "turnstile_sitekey": config.TURNSTILE_SITEKEY if config.TURNSTILE_SECRET else "",
            "google_login_enabled": bool(config.GOOGLE_CLIENT_ID and config.GOOGLE_CLIENT_SECRET),
            "csp_nonce": getattr(request.state, "csp_nonce", ""),
            "deepseek_model": config.DEEPSEEK_MODEL,
            "audio_base_url": config.AUDIO_BASE_URL,
            "ads": {"enabled": config.ADS_ENABLED and bool(config.ADS_SLOTS), "client": config.ADSENSE_CLIENT,
                    "slots": config.ADS_SLOTS},
            "cf_analytics_token": config.CF_ANALYTICS_TOKEN if re.fullmatch(r"[0-9a-f]{20,64}", config.CF_ANALYTICS_TOKEN) else ""}


def seo_context(request):
    """Canonical URL for the current page, or '' while no public site URL is configured.

    Only a listing's page number is part of the canonical address: every other query
    parameter (filters, search terms, tracking tags) would split one page across many URLs.
    """
    site_url = config.SITE_URL
    if not site_url:
        return {"site_url": "", "canonical_url": ""}
    url = site_url + request.url.path
    page = request.query_params.get("page", "")
    if page.isdigit() and int(page) > 1:
        url += f"?page={int(page)}"
    return {"site_url": site_url, "canonical_url": url}


templates = Jinja2Templates(
    directory=str(BASE_DIR / "app" / "templates"),
    context_processors=[identity_context, seo_context, display_context],
)


def grouped(value):
    """Thousands separators: ranking columns are read as magnitudes."""
    if isinstance(value, str) and not value.isdigit():
        return value  # already formatted, e.g. an average rating
    try:
        return f"{int(value):,}".replace(",", ".")
    except (TypeError, ValueError):
        return "--"


def genre(slug):
    from app.catalog import genre_name
    return genre_name(slug)


from app.urls import chapter_path, novel_path  # noqa: E402

_ASSET_VERSIONS: dict[str, str] = {}


def asset(path: str) -> str:
    """/static/<path>?v=<content hash>, so a new release never serves a style or script from an old cache.

    Static files are cached a day by browsers and the CDN (delivery.py); the hash changes only when the
    file does, so unchanged files keep their cache across deploys. A missing file gets its plain path."""
    path = path.lstrip("/")
    version = _ASSET_VERSIONS.get(path)
    if version is None:
        try:
            version = hashlib.sha256((BASE_DIR / "app" / "static" / path).read_bytes()).hexdigest()[:10]
        except OSError:
            return f"/static/{path}"
        _ASSET_VERSIONS[path] = version
    return f"/static/{path}?v={version}"


templates.env.globals["asset"] = asset
templates.env.globals["novel_url"] = novel_path
templates.env.globals["chapter_url"] = chapter_path
templates.env.filters["grouped"] = grouped
templates.env.filters["chapter_body"] = chapter_body
templates.env.filters["genre"] = genre

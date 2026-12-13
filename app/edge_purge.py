"""Empty the Cloudflare cache after a copyright takedown, so removed pages stop being served at once.

Off unless CLOUDFLARE_ZONE_ID and CLOUDFLARE_API_TOKEN are set (the token needs only the
"Zone > Cache Purge" permission). Without it, cached copies expire on their own within
PUBLIC_CACHE_SECONDS / CHAPTER_CACHE_SECONDS. Pages exported to Workers Static Assets
(scripts/export_static.py) are not a cache: re-run the export and deploy after a takedown.
"""
import logging

import httpx

from app import config

logger = logging.getLogger(__name__)
API = "https://api.cloudflare.com/client/v4/zones/{zone}/purge_cache"


def enabled() -> bool:
    return bool(config.CLOUDFLARE_ZONE_ID and config.CLOUDFLARE_API_TOKEN)


def http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=8)


async def purge_everything():
    """True when Cloudflare confirmed, False when it failed, None when purging is not configured.

    "Purge everything" works on every plan; takedowns are rare, so the cost of refilling the cache is small."""
    if not enabled():
        return None
    try:
        async with http_client() as client:
            response = await client.post(API.format(zone=config.CLOUDFLARE_ZONE_ID), json={"purge_everything": True},
                                         headers={"Authorization": f"Bearer {config.CLOUDFLARE_API_TOKEN}"})
        ok = response.status_code == 200 and response.json().get("success") is True
    except (httpx.HTTPError, ValueError):
        ok = False
    if not ok:
        logger.warning("Cloudflare cache purge failed; cached pages expire on their own")
    return ok

"""Cloudflare-in-front behaviour: real client IP, edge cache headers, crawl hints."""
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest

from app.urls import novel_path

from app import auth, config

SITEMAP_NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}


def fake_request(peer="10.0.0.9", **headers):
    return SimpleNamespace(client=SimpleNamespace(host=peer), headers={k.replace("_", "-"): v for k, v in headers.items()})


def test_client_ip_ignores_cloudflare_header_by_default(monkeypatch):
    monkeypatch.setattr(config, "TRUST_CLOUDFLARE", False)
    assert auth.client_ip(fake_request(cf_connecting_ip="203.0.113.5")) == "10.0.0.9"


def test_client_ip_uses_cloudflare_header_when_trusted(monkeypatch):
    monkeypatch.setattr(config, "TRUST_CLOUDFLARE", True)
    monkeypatch.setattr(config, "CLOUDFLARE_ORIGIN_SECRET", "")
    assert auth.client_ip(fake_request(cf_connecting_ip="203.0.113.5")) == "203.0.113.5"
    assert auth.client_ip(fake_request(cf_connecting_ip="2001:db8::1")) == "2001:db8::1"


def test_client_ip_rejects_garbage_header(monkeypatch):
    monkeypatch.setattr(config, "TRUST_CLOUDFLARE", True)
    monkeypatch.setattr(config, "CLOUDFLARE_ORIGIN_SECRET", "")
    assert auth.client_ip(fake_request(cf_connecting_ip="not-an-ip")) == "10.0.0.9"
    assert auth.client_ip(fake_request()) == "10.0.0.9"


def test_client_ip_requires_origin_secret_when_configured(monkeypatch):
    monkeypatch.setattr(config, "TRUST_CLOUDFLARE", True)
    monkeypatch.setattr(config, "CLOUDFLARE_ORIGIN_SECRET", "s3cret-value")
    assert auth.client_ip(fake_request(cf_connecting_ip="203.0.113.5")) == "10.0.0.9"
    assert auth.client_ip(fake_request(cf_connecting_ip="203.0.113.5", x_origin_verify="wrong")) == "10.0.0.9"
    assert auth.client_ip(fake_request(cf_connecting_ip="203.0.113.5", x_origin_verify="s3cret-value")) == "203.0.113.5"


@pytest.mark.asyncio
async def test_rate_limit_is_per_visitor_not_per_proxy(client, monkeypatch):
    """All visitors arrive from Cloudflare's addresses; the limit must still be per visitor."""
    monkeypatch.setattr(config, "TRUST_CLOUDFLARE", True)
    monkeypatch.setattr(config, "CLOUDFLARE_ORIGIN_SECRET", "")
    noisy = {"CF-Connecting-IP": "203.0.113.5"}
    for _ in range(300):
        assert (await client.get("/the-loai", headers=noisy)).status_code == 200
    assert (await client.get("/the-loai", headers=noisy)).status_code == 429
    quiet = {"CF-Connecting-IP": "198.51.100.1"}
    assert (await client.get("/the-loai", headers=quiet)).status_code == 200


@pytest.mark.asyncio
async def test_without_trust_all_visitors_share_the_peer_limit(client, monkeypatch):
    monkeypatch.setattr(config, "TRUST_CLOUDFLARE", False)
    for _ in range(300):
        await client.get("/the-loai", headers={"CF-Connecting-IP": "203.0.113.5"})
    assert (await client.get("/the-loai", headers={"CF-Connecting-IP": "198.51.100.1"})).status_code == 429


@pytest.mark.asyncio
async def test_anonymous_public_pages_are_edge_cacheable(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_CACHE_SECONDS", 600)
    monkeypatch.setattr(config, "CHAPTER_CACHE_SECONDS", 600)
    for path in ("/", f"/truyen/truyen-thu-{sample_novel.id}", f"/truyen/truyen-thu-{sample_novel.id}/chuong-1", "/the-loai", "/bang-xep-hang"):
        response = await client.get(path)
        assert response.status_code == 200, path
        cache = response.headers["cache-control"]
        assert "public" in cache and "s-maxage=600" in cache, path


@pytest.mark.asyncio
async def test_edge_cache_can_be_turned_off(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_CACHE_SECONDS", 0)
    response = await client.get(f"/truyen/truyen-thu-{sample_novel.id}")
    assert "public" not in response.headers.get("cache-control", "")


@pytest.mark.asyncio
async def test_pages_with_a_session_cookie_are_never_shared(client, sample_novel):
    """A cached copy of a page rendered for a signed-in reader must never reach another visitor."""
    response = await client.get(f"/truyen/truyen-thu-{sample_novel.id}", headers={"Cookie": f"{auth.USER_COOKIE_NAME}=whatever"})
    cache = response.headers["cache-control"]
    assert "private" in cache and "no-store" in cache
    assert "public" not in cache


@pytest.mark.asyncio
async def test_search_and_exports_are_not_edge_cached(client, sample_novel):
    # The public chapter list API is cached on purpose (tests/test_scaling.py): it is the
    # same for everyone and every reader drawer would otherwise wake the database.
    for path in ("/tim-kiem?q=abc", f"/novel/{sample_novel.id}/export/txt"):
        response = await client.get(path)
        assert "public" not in response.headers.get("cache-control", ""), path


@pytest.mark.asyncio
async def test_admin_search_and_api_ask_not_to_be_indexed(client, sample_novel):
    assert "noindex" in (await client.get("/tim-kiem?q=abc")).headers["x-robots-tag"]
    assert "noindex" in (await client.get(f"/api/novels/{sample_novel.id}/chapters")).headers["x-robots-tag"]


@pytest.mark.asyncio
async def test_robots_txt_points_crawlers_to_the_sitemap(client, monkeypatch):
    monkeypatch.setattr(config, "SITE_URL", "https://truyen.example.org")
    response = await client.get("/robots.txt")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    body = response.text
    assert "Disallow: /admin" in body and "Disallow: /api/" in body and "Disallow: /tim-kiem" in body
    assert "Sitemap: https://truyen.example.org/sitemap.xml" in body


@pytest.mark.asyncio
async def test_sitemap_lists_only_translated_content(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "SITE_URL", "https://truyen.example.org")
    index = ElementTree.fromstring((await client.get("/sitemap.xml")).content)
    locs = [e.text for e in index.findall("s:sitemap/s:loc", SITEMAP_NS)]
    assert "https://truyen.example.org/sitemap/novels.xml" in locs
    assert f"https://truyen.example.org/sitemap/novel/{sample_novel.id}.xml" in locs

    novels = ElementTree.fromstring((await client.get("/sitemap/novels.xml")).content)
    assert [e.text for e in novels.findall("s:url/s:loc", SITEMAP_NS)] == [f"https://truyen.example.org/truyen/truyen-thu-{sample_novel.id}"]

    chapters = ElementTree.fromstring((await client.get(f"/sitemap/novel/{sample_novel.id}.xml")).content)
    urls = [e.text for e in chapters.findall("s:url/s:loc", SITEMAP_NS)]
    # chapter 2 is untranslated and must not be offered to search engines
    assert urls == [f"https://truyen.example.org/truyen/truyen-thu-{sample_novel.id}/chuong-1"]


@pytest.mark.asyncio
async def test_sitemap_skips_novels_without_translation_and_unknown_ids(client, db, monkeypatch):
    from app.models import Novel
    monkeypatch.setattr(config, "SITE_URL", "https://truyen.example.org")
    db.add(Novel(title="chưa dịch", source_url="https://www.piaotia.com/html/9/9/index.html", total_chapters=5, translated_chapters=0))
    await db.commit()
    novels = ElementTree.fromstring((await client.get("/sitemap/novels.xml")).content)
    assert novels.findall("s:url", SITEMAP_NS) == []
    assert (await client.get("/sitemap/novel/999999.xml")).status_code == 404


@pytest.mark.asyncio
async def test_sitemap_escapes_untrusted_values(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "SITE_URL", "https://truyen.example.org/a&b")
    body = (await client.get("/sitemap/novels.xml")).text
    assert "a&amp;b" in body
    ElementTree.fromstring(body.encode())  # still well-formed


@pytest.mark.asyncio
async def test_untranslated_chapter_is_noindex_and_translated_is_not(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "SITE_URL", "https://truyen.example.org")
    translated = (await client.get(f"/truyen/truyen-thu-{sample_novel.id}/chuong-1")).text
    pending = (await client.get(f"/truyen/truyen-thu-{sample_novel.id}/chuong-2")).text
    assert 'name="robots"' not in translated
    assert '<meta name="robots" content="noindex,follow">' in pending


@pytest.mark.asyncio
async def test_pages_carry_canonical_and_social_metadata(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "SITE_URL", "https://truyen.example.org")
    html = (await client.get(f"/truyen/truyen-thu-{sample_novel.id}")).text
    assert f'<link rel="canonical" href="https://truyen.example.org/truyen/truyen-thu-{sample_novel.id}">' in html
    assert 'property="og:title"' in html and 'name="description"' in html


@pytest.mark.asyncio
async def test_canonical_keeps_the_page_number_of_listings(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "SITE_URL", "https://truyen.example.org")
    assert 'href="https://truyen.example.org/"' in (await client.get("/")).text
    assert 'href="https://truyen.example.org/?page=2"' in (await client.get("/?page=2")).text


@pytest.mark.asyncio
async def test_no_canonical_without_a_configured_site_url(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "SITE_URL", "")
    assert 'rel="canonical"' not in (await client.get(f"/truyen/truyen-thu-{sample_novel.id}")).text


@pytest.mark.asyncio
async def test_untrusted_description_is_escaped_in_meta(client, db, monkeypatch):
    from app.models import Novel
    monkeypatch.setattr(config, "SITE_URL", "https://truyen.example.org")
    novel = Novel(title="x", source_url="https://www.piaotia.com/html/2/2/index.html", translated_chapters=1,
                  description='"><script>alert(1)</script><b>đậm</b> mô tả')
    db.add(novel)
    await db.commit()
    html = (await client.get(novel_path(novel))).text
    assert "<script>alert(1)</script>" not in html.split("</head>")[0]
    assert 'name="description" content="' in html

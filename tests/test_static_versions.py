"""Styles and scripts carry a content hash, so a deploy never leaves readers on a cached old copy.

Lỗi thật (13/12): sau khi trang Tìm qua video lên web, Cloudflare vẫn trả site.css và lucide-lite.js cũ
(giữ một ngày theo STATIC_CACHE_SECONDS), nên icon và số thứ tự các bước không hiện."""
import re
from pathlib import Path

import pytest

from app import web

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"
TEMPLATES = Path(__file__).resolve().parents[1] / "app" / "templates"


def test_asset_url_carries_a_hash_of_the_file():
    url = web.asset("css/site.css")
    assert re.fullmatch(r"/static/css/site\.css\?v=[0-9a-f]{10}", url)
    assert web.asset("/css/site.css") == url


def test_asset_hash_follows_the_file_content(tmp_path, monkeypatch):
    (tmp_path / "app" / "static" / "css").mkdir(parents=True)
    style = tmp_path / "app" / "static" / "css" / "x.css"
    style.write_text("a{}")
    monkeypatch.setattr(web, "BASE_DIR", tmp_path)
    monkeypatch.setattr(web, "_ASSET_VERSIONS", {})
    first = web.asset("css/x.css")
    monkeypatch.setattr(web, "_ASSET_VERSIONS", {})
    style.write_text("b{}")
    assert web.asset("css/x.css") != first


def test_missing_asset_keeps_its_plain_path():
    assert web.asset("css/khong-co.css") == "/static/css/khong-co.css"


def test_no_template_links_a_style_or_script_without_a_version():
    for template in TEMPLATES.rglob("*.html"):
        source = template.read_text(encoding="utf-8")
        assert not re.search(r'(src|href)="/static/(css|js)/', source), template.name


@pytest.mark.asyncio
async def test_public_pages_load_versioned_assets_that_resolve(client):
    html = (await client.get("/tim-qua-video")).text
    urls = re.findall(r'(?:src|href)="(/static/(?:css|js)/[^"]+)"', html)
    assert any(u.startswith("/static/css/site.css?v=") for u in urls)
    assert any(u.startswith("/static/js/lucide-lite.js?v=") for u in urls)
    assert any(u.startswith("/static/js/lookup.js?v=") for u in urls)
    for url in urls:
        assert "?v=" in url, url
        assert (await client.get(url)).status_code == 200, url


def test_offline_fallback_matches_a_cached_copy_without_the_version():
    worker = (STATIC / "sw.js").read_text(encoding="utf-8")
    assert "ignoreSearch: true" in worker

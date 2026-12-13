"""Trang độc giả /tim-qua-video: ô dán link, nhận link từ nút Chia sẻ, ô trên trang chủ, JS không dùng innerHTML."""
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.asyncio

JS = Path("app/static/js/lookup.js")


async def test_page_has_paste_box_and_script(client):
    response = await client.get("/tim-qua-video")
    assert response.status_code == 200
    html = response.text
    assert "data-lookup-form" in html and 'id="lookupInput"' in html
    assert '/static/js/lookup.js' in html
    assert "X-Robots-Tag" not in response.headers
    assert "Dán link video để biết tên truyện" in html          # mô tả trang


@pytest.mark.parametrize("query,expected", [
    ("url=https%3A%2F%2Fyoutu.be%2FdQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ"),
    # TikTok Android gửi link lẫn trong text, url trống
    ("title=Review&text=Xem+video+n%C3%A0y+https%3A%2F%2Fvt.tiktok.com%2FZSabc123%2F", "https://vt.tiktok.com/ZSabc123/"),
])
async def test_share_target_prefills_the_link(client, query, expected):
    response = await client.get(f"/tim-qua-video?{query}")
    assert response.status_code == 200
    assert expected in response.text
    assert response.headers["X-Robots-Tag"] == "noindex, nofollow"


async def test_prefill_is_escaped(client):
    response = await client.get('/tim-qua-video?url="><script>alert(1)</script>youtube')
    assert "<script>alert(1)</script>" not in response.text
    assert "&lt;script&gt;" in response.text or "&#34;&gt;&lt;script" in response.text


async def test_manifest_declares_share_target(client):
    manifest = (await client.get("/manifest.webmanifest")).json()
    assert manifest["share_target"] == {"action": "/tim-qua-video", "method": "GET",
                                        "params": {"title": "title", "text": "text", "url": "url"}}


async def test_home_search_and_footer_point_to_the_page(client):
    home = (await client.get("/")).text
    assert 'action="/tim-qua-video"' in home and 'id="homeVideoInput"' in home
    assert 'href="/tim-qua-video"' in home                       # chân trang
    assert 'href="/tim-qua-video"' in (await client.get("/tim-kiem")).text


async def test_page_is_in_sitemap(client):
    pages = (await client.get("/sitemap/pages.xml")).text
    assert re.search(r"<loc>[^<]*/tim-qua-video</loc>", pages)


def test_lookup_js_treats_data_as_text():
    source = JS.read_text(encoding="utf-8")
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert banned not in source
    assert "rel = 'nofollow noopener noreferrer'" in source
    assert "url.protocol === 'https:'" in source                  # link ra ngoài chỉ https


def test_build_scripts_scan_lookup_js():
    assert "lookup.js" in Path("tailwind.config.cjs").read_text(encoding="utf-8")
    assert "lookup.js" in Path("scripts/build-lucide-lite.cjs").read_text(encoding="utf-8")

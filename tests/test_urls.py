"""Readable URLs (/truyen/{slug}-{id}) and the permanent redirects from the old ids-only paths."""
import json
import re
from types import SimpleNamespace

import pytest

from app import config
from app.urls import chapter_path, novel_path, parse_novel_ref, slugify


@pytest.mark.parametrize("title,expected", [
    ("Truyện thử", "truyen-thu"),
    ("Đấu Phá Thương Khung", "dau-pha-thuong-khung"),
    ("  Tiên  Nghịch!!  ", "tien-nghich"),
    ("测试小说", ""),
    ("", ""),
    (None, ""),
    ("A/B & C <script>", "a-b-c-script"),
])
def test_slugify(title, expected):
    assert slugify(title) == expected


def test_slugify_is_bounded_and_does_not_end_on_a_dash():
    slug = slugify("từ " * 80)
    assert len(slug) <= 60 and not slug.endswith("-") and not slug.startswith("-")


def test_novel_path_falls_back_when_the_title_has_no_latin_letters():
    novel = SimpleNamespace(id=7, title="测试小说", title_vi=None)
    assert novel_path(novel) == "/truyen/truyen-7"
    assert chapter_path(novel, 12) == "/truyen/truyen-7/chuong-12"


@pytest.mark.parametrize("ref,expected", [
    ("truyen-thu-12", 12), ("12", 12), ("a-1-99", 99),
    ("truyen-thu", None), ("truyen-thu-", None), ("-5", 5), ("x-0", None), ("x-" + "9" * 30, None), ("", None),
])
def test_parse_novel_ref(ref, expected):
    assert parse_novel_ref(ref) == expected


@pytest.mark.asyncio
async def test_novel_page_lives_at_the_slug_url(client, sample_novel):
    response = await client.get(f"/truyen/truyen-thu-{sample_novel.id}")
    assert response.status_code == 200 and "Truyện thử" in response.text


@pytest.mark.asyncio
async def test_wrong_or_stale_slug_redirects_to_the_canonical_one(client, sample_novel):
    canonical = f"/truyen/truyen-thu-{sample_novel.id}"
    for ref in (f"cu-{sample_novel.id}", str(sample_novel.id)):
        response = await client.get(f"/truyen/{ref}")
        assert response.status_code == 301 and response.headers["location"] == canonical


@pytest.mark.asyncio
async def test_old_id_urls_redirect_permanently_and_keep_the_query(client, sample_novel):
    response = await client.get(f"/novel/{sample_novel.id}?page=2")
    assert response.status_code == 301
    assert response.headers["location"] == f"/truyen/truyen-thu-{sample_novel.id}?page=2"
    response = await client.get(f"/novel/{sample_novel.id}/chapter/1")
    assert response.status_code == 301
    assert response.headers["location"] == f"/truyen/truyen-thu-{sample_novel.id}/chuong-1"


@pytest.mark.asyncio
async def test_unknown_novels_are_404_not_redirects(client):
    for path in ("/truyen/khong-co-999999", "/truyen/khong-co", "/novel/999999", "/novel/999999/chapter/1",
                 "/truyen/khong-co-999999/chuong-1"):
        assert (await client.get(path)).status_code == 404, path


@pytest.mark.asyncio
async def test_readers_get_a_friendly_404_page_and_api_keeps_json(client):
    page = await client.get("/khong-co-trang-nay", headers={"accept": "text/html"})
    assert page.status_code == 404
    assert "text/html" in page.headers["content-type"] and "Không tìm thấy trang này" in page.text
    api = await client.get("/api/khong-co", headers={"accept": "text/html"})
    assert api.status_code == 404 and api.headers["content-type"].startswith("application/json")


@pytest.mark.asyncio
async def test_chapter_page_lives_at_the_slug_url(client, sample_novel):
    response = await client.get(f"/truyen/truyen-thu-{sample_novel.id}/chuong-1")
    assert response.status_code == 200 and "Nội dung tiếng Việt" in response.text
    assert (await client.get(f"/truyen/truyen-thu-{sample_novel.id}/chuong-99")).status_code == 404
    stale = await client.get(f"/truyen/cu-{sample_novel.id}/chuong-1")
    assert stale.status_code == 301
    assert stale.headers["location"] == f"/truyen/truyen-thu-{sample_novel.id}/chuong-1"


@pytest.mark.asyncio
async def test_internal_links_use_the_slug_urls(client, sample_novel):
    home = (await client.get("/")).text
    novel = (await client.get(f"/truyen/truyen-thu-{sample_novel.id}")).text
    chapter = (await client.get(f"/truyen/truyen-thu-{sample_novel.id}/chuong-1")).text
    assert f'href="/truyen/truyen-thu-{sample_novel.id}"' in home
    assert f'href="/truyen/truyen-thu-{sample_novel.id}/chuong-1"' in novel
    assert f'href="/truyen/truyen-thu-{sample_novel.id}"' in chapter
    for html in (home, novel, chapter):
        assert not re.search(r'href="/novel/\d+', html)


@pytest.mark.asyncio
async def test_search_api_returns_the_page_url(client, sample_novel):
    results = (await client.get("/api/novels/search", params={"q": "Truyện"})).json()["results"]
    assert results[0]["url"] == f"/truyen/truyen-thu-{sample_novel.id}"


def ld_blocks(html):
    found = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    return [json.loads(block) for block in found]


@pytest.mark.asyncio
async def test_novel_page_has_book_and_breadcrumb_structured_data(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "SITE_URL", "https://truyen.example.org")
    blocks = ld_blocks((await client.get(f"/truyen/truyen-thu-{sample_novel.id}")).text)
    kinds = {block["@type"]: block for block in blocks}
    assert kinds["Book"]["name"] == "Truyện thử"
    assert kinds["Book"]["url"] == f"https://truyen.example.org/truyen/truyen-thu-{sample_novel.id}"
    assert kinds["Book"]["inLanguage"] == "vi"
    crumbs = kinds["BreadcrumbList"]["itemListElement"]
    assert [c["position"] for c in crumbs] == [1, 2]
    assert crumbs[0]["item"] == "https://truyen.example.org/"


@pytest.mark.asyncio
async def test_chapter_page_has_a_three_level_breadcrumb(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "SITE_URL", "https://truyen.example.org")
    blocks = ld_blocks((await client.get(f"/truyen/truyen-thu-{sample_novel.id}/chuong-1")).text)
    crumbs = [b for b in blocks if b["@type"] == "BreadcrumbList"][0]["itemListElement"]
    assert [c["name"] for c in crumbs][1:] == ["Truyện thử", "Chương 1"]
    assert crumbs[2]["item"].endswith("/chuong-1")


@pytest.mark.asyncio
async def test_structured_data_cannot_break_out_of_its_script_tag(client, db, monkeypatch):
    from app.models import Novel
    monkeypatch.setattr(config, "SITE_URL", "https://truyen.example.org")
    novel = Novel(title="x", title_vi="</script><script>alert(1)</script>", source_url="https://www.piaotia.com/html/9/9/index.html",
                  description="</script><b>x</b>", total_chapters=1, translated_chapters=1)
    db.add(novel)
    await db.commit()
    html = (await client.get(f"/truyen/script-script-alert-1-script-{novel.id}")).text
    assert "</script><script>alert(1)" not in html
    assert ld_blocks(html)[0]["name"] == "</script><script>alert(1)</script>"

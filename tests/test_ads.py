"""Vị trí quảng cáo: mặc định không in gì, bật bằng biến môi trường, chỉ trên trang không dẫn link ngoài."""
import pytest
from bs4 import BeautifulSoup

from app import config
from app.main import csp_headers

pytestmark = pytest.mark.asyncio

CLIENT = "ca-pub-1234567890123456"
ALL_SLOTS = {"inline": "1111111111", "top": "2222222222", "bottom": "3333333333"}


@pytest.fixture
def ads_on(monkeypatch):
    monkeypatch.setattr(config, "ADS_ENABLED", True)
    monkeypatch.setattr(config, "ADSENSE_CLIENT", CLIENT)
    monkeypatch.setattr(config, "ADS_SLOTS", dict(ALL_SLOTS))


async def story(db):
    from app.models import Chapter, Novel
    novel = Novel(title="甲", title_vi="Truyện AI", source_url="https://example.org/1", total_chapters=1, translated_chapters=1)
    db.add(novel)
    await db.flush()
    db.add(Chapter(novel_id=novel.id, chapter_index=1, chapter_title_raw="1", chapter_title_vi="Chương 1",
                   url="https://example.org/1/1", content_vi="Nội dung", status="completed"))
    await db.commit()
    return novel


async def test_nothing_is_rendered_or_loaded_by_default(client, db):
    await story(db)
    for path in ("/", "/truyen-ai", "/tim-theo-y-tuong", "/tim-qua-video"):
        page = (await client.get(path)).text
        assert "adsbygoogle" not in page and "googlesyndication" not in page and "data-ad" not in page
    assert (await client.get("/ads.txt")).status_code == 404


async def test_a_bad_publisher_id_keeps_ads_off(monkeypatch):
    import importlib
    monkeypatch.setenv("ADS_ENABLED", "1")
    monkeypatch.setenv("ADSENSE_CLIENT", "not-an-id")
    monkeypatch.setenv("ADS_SLOT_INLINE", "1111111111")
    reloaded = importlib.reload(config)
    try:
        assert reloaded.ADS_ENABLED is False
    finally:
        monkeypatch.undo()
        importlib.reload(config)


async def test_enabled_slots_reserve_space_and_load_lazily(client, db, ads_on):
    await story(db)
    home = BeautifulSoup((await client.get("/")).text, "html.parser")
    assert [tag["class"][1] for tag in home.select("aside.tt-ad")] == ["tt-ad-inline", "tt-ad-bottom"]
    slot = home.select_one("aside.tt-ad-inline ins.adsbygoogle")
    assert slot["data-ad-client"] == CLIENT and slot["data-ad-slot"] == ALL_SLOTS["inline"]
    # The network script is added by the loader after the page loaded, never as a <script src> in the HTML.
    assert not any("googlesyndication" in (tag.get("src") or "") for tag in home.find_all("script"))
    assert "IntersectionObserver" in (await client.get("/")).text
    stories = BeautifulSoup((await client.get("/truyen-ai")).text, "html.parser")
    assert {tag["class"][1] for tag in stories.select("aside.tt-ad")} == {"tt-ad-top", "tt-ad-bottom"}


async def test_a_slot_without_an_id_is_skipped(client, db, ads_on, monkeypatch):
    monkeypatch.setattr(config, "ADS_SLOTS", {"bottom": "3333333333"})
    home = BeautifulSoup((await client.get("/")).text, "html.parser")
    assert [tag["class"][1] for tag in home.select("aside.tt-ad")] == ["tt-ad-bottom"]


async def test_no_ads_on_pages_that_link_to_other_sites_or_serve_a_chapter(client, db, ads_on):
    novel = await story(db)
    for path in ("/tim-qua-video", "/tu-truyen", "/dmca", f"/truyen/truyen-ai-{novel.id}",
                 f"/truyen/truyen-ai-{novel.id}/chuong-1"):
        response = await client.get(path)
        assert response.status_code == 200
        assert "tt-ad" not in response.text and "adsbygoogle" not in response.text, path


async def test_admin_never_sees_ads(admin_client, ads_on):
    assert "tt-ad" not in (await admin_client.get("/")).text


async def test_ads_txt_and_csp_follow_the_switch(client, ads_on):
    response = await client.get("/ads.txt")
    assert response.status_code == 200 and response.text == "google.com, pub-1234567890123456, DIRECT, f08c47fec0942fa0\n"


async def test_csp_allows_the_ad_network_only_when_enabled(monkeypatch):
    monkeypatch.setattr(config, "CSP_MODE", "enforce")
    assert "googlesyndication" not in csp_headers("n")["Content-Security-Policy"]
    monkeypatch.setattr(config, "ADS_ENABLED", True)
    monkeypatch.setattr(config, "ADS_SLOTS", dict(ALL_SLOTS))
    header = csp_headers("n")["Content-Security-Policy"]
    assert "https://pagead2.googlesyndication.com" in header and "frame-src" in header


async def test_new_home_leads_with_the_video_box(client, db):
    novel = await story(db)
    page = BeautifulSoup((await client.get("/")).text, "html.parser")
    assert page.select_one('form[action="/tim-qua-video"] input#homeVideoInput') is not None
    assert page.select_one("h1").get_text(strip=True).startswith("Xem review hay")
    assert page.select_one("#aiStories a[data-story]")["href"].startswith("/truyen/")
    nav = [a["href"] for a in page.select("nav[aria-label='Mục chính'] a")]
    assert nav[:2] == ["/tim-qua-video", "/tim-theo-y-tuong"] and "/truyen-ai" in nav
    assert novel.title_vi in page.get_text()


async def test_ai_stories_page_is_in_the_sitemap(client):
    assert "/truyen-ai</loc>" in (await client.get("/sitemap/pages.xml")).text

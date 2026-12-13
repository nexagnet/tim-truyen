"""Desktop layout fixes, broken covers, Chinese text on cards and admin settings that lived in code.

Each test reproduces something seen on the live site on 13/12/2026.
"""
import re
from pathlib import Path

import pytest
from bs4 import BeautifulSoup
from sqlalchemy import select

from app.models import Novel, SystemSetting

pytestmark = pytest.mark.asyncio
STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


async def _novel(db, **fields):
    values = {"title": "寻龙天师", "author": "风尘散人", "description": "天狗起于垒土，而坠于残霞。",
              "source_url": "https://www.piaotia.com/html/9/1/index.html", "total_chapters": 10,
              "translated_chapters": 0, "cover_url": "https://www.piaotia.com/files/article/image/9/1/1s.jpg"}
    values.update(fields)
    novel = Novel(**values)
    db.add(novel)
    await db.commit()
    return novel


async def test_home_cards_hide_the_chinese_synopsis(client, db):
    # Cards showed the source's Chinese synopsis when no Vietnamese one existed.
    await _novel(db, translated_chapters=1)
    ready = await _novel(db, title="太古神尊", title_vi="Thái Cổ Thần Tôn", description_vi="Thái tử Diệp Phong trọng sinh.",
                         translated_chapters=1, source_url="https://www.piaotia.com/html/9/2/index.html")
    await _chapter(db, ready, 1, True)
    for path in ("/", "/truyen-ai", "/tim-kiem?q=Th%C3%A1i"):
        assert "天狗起于垒土" not in (await client.get(path)).text
    assert "Thái tử Diệp Phong trọng sinh." in (await client.get("/truyen-ai")).text


async def test_source_covers_fall_back_to_the_default_cover(client, db):
    # The source blocks hot-linked covers, so every card showed a broken image.
    novel = await _novel(db, translated_chapters=1)
    bare = await _novel(db, cover_url=None, translated_chapters=1, source_url="https://www.piaotia.com/html/9/3/index.html")
    page = BeautifulSoup((await client.get("/")).text, "html.parser")
    source = page.select_one(f'img[data-fallback="/covers/default/{novel.id}.svg"]')
    assert source is not None and source["src"].startswith("https://www.piaotia.com/")
    assert page.select_one(f'img[src="/covers/default/{bare.id}.svg"]') is not None


async def test_novel_page_cover_and_backdrop_have_fallbacks(client, db):
    novel = await _novel(db, title_vi="Tầm Long Thiên Sư")
    page = BeautifulSoup((await client.get(f"/truyen/tam-long-thien-su-{novel.id}")).text, "html.parser")
    assert page.select_one(f'.tt-cover img[data-fallback="/covers/default/{novel.id}.svg"]') is not None
    # The blurred backdrop takes the generated cover's colours too, as on the home page hero.
    assert page.select_one(f'.tt-backdrop img[data-fallback="/covers/default/{novel.id}.svg"]') is not None


async def test_app_js_swaps_broken_covers():
    script = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    assert "dataset.fallback" in script and "addEventListener('error'" in script


def _desktop_rules(css):
    return " ".join(re.findall(r"@media \(min-width: 1024px\) \{(.*?)\n\}", css, re.S))


async def test_novel_tabs_hide_on_desktop():
    # site.css loads after Tailwind, so `.tt-tabs { display: flex }` beat `lg:hidden` and the
    # phone tabs showed on a computer above panels that were all visible already.
    css = (STATIC / "css" / "site.css").read_text(encoding="utf-8")
    assert re.search(r"\.tt-tabs\s*\{\s*display:\s*none", _desktop_rules(css))


def _has_new_brand(html):
    page = BeautifulSoup(html, "html.parser")
    return ("译" not in html and page.select_one('link[rel="icon"][href="/static/brand/favicon.svg"]') is not None
            and page.select_one('img.a-logo[src="/static/brand/logo-mark.svg"]') is not None)


async def test_admin_login_uses_the_new_logo_and_icon(client):
    assert _has_new_brand((await client.get("/admin/login")).text)


async def test_admin_pages_use_the_new_logo_and_icon(admin_client):
    assert _has_new_brand((await admin_client.get("/admin")).text)


async def test_sync_switch_and_interval_are_saved(admin_client, db):
    # Both only changed the memory of the web process: the worker on the home PC reads the
    # database, so on the live site the switch and the interval did nothing.
    from app.crawler.auto_updater import auto_updater
    auto_updater.is_enabled, auto_updater.interval_seconds = True, 1800
    toggled = (await admin_client.post("/api/auto-updater/toggle")).json()
    assert toggled["is_enabled"] is False
    await admin_client.post("/api/admin/sync/config", json={"interval_minutes": 60})
    import json
    saved = json.loads(await db.scalar(select(SystemSetting.value).where(SystemSetting.key == "auto_updater_config")))
    assert saved == {"enabled": False, "interval_seconds": 3600, "auto_translate": False}


async def test_sync_config_never_turns_on_auto_translate(admin_client, db):
    response = await admin_client.post("/api/admin/sync/config", json={"interval_minutes": 15, "auto_translate": True})
    assert response.status_code == 200
    import json
    saved = json.loads(await db.scalar(select(SystemSetting.value).where(SystemSetting.key == "auto_updater_config")))
    assert saved["auto_translate"] is False


async def test_sync_page_shows_the_saved_settings(admin_client, db):
    import json
    from app.crawler.auto_updater import auto_updater
    db.add(SystemSetting(key="auto_updater_config",
                         value=json.dumps({"enabled": False, "interval_seconds": 900, "auto_translate": False})))
    await db.commit()
    auto_updater.is_enabled, auto_updater.interval_seconds = True, 1800
    page = BeautifulSoup((await admin_client.get("/admin/sync")).text, "html.parser")
    assert page.select_one("#autoSwitch")["aria-checked"] == "false"
    assert page.select_one('input[name="interval"][checked]')["value"] == "15"


async def test_admin_can_change_the_daily_token_limit(admin_client, db):
    from app.translator import jobs
    response = await admin_client.post("/api/admin/translation/limits", json={"daily_token_limit": 50})
    assert response.status_code == 200 and response.json()["daily_token_limit"] == 50
    page = BeautifulSoup((await admin_client.get("/admin/sync")).text, "html.parser")
    assert page.select_one("#dailyTokenLimit")["value"] == "50"
    with pytest.raises(jobs.BudgetExceeded):
        await jobs.reserve_tokens(60)
    assert (await jobs.reserve_tokens(40))["amount"] == 40


@pytest.mark.parametrize("value", [-1, 50_000_001, "nhiều"])
async def test_daily_token_limit_rejects_bad_values(admin_client, value):
    response = await admin_client.post("/api/admin/translation/limits", json={"daily_token_limit": value})
    assert response.status_code == 422


async def test_anonymous_cannot_change_limits(client):
    response = await client.post("/api/admin/translation/limits", json={"daily_token_limit": 1})
    assert response.status_code in (401, 403)


async def _chapter(db, novel, index, translated):
    from app.models import Chapter
    db.add(Chapter(novel_id=novel.id, chapter_index=index, chapter_title_raw=f"第{index}章",
                   url=f"{novel.source_url[:-10]}{index}.html", content_raw="原文",
                   content_vi="Nội dung" if translated else None,
                   status="completed" if translated else "pending"))
    await db.commit()


async def test_home_hero_features_readable_stories(client, db):
    # The desktop hero was a slogan and a search box; it now shows stories a reader can open now.
    ready = await _novel(db, title="太古神尊", title_vi="Thái Cổ Thần Tôn", description_vi="Thái tử Diệp Phong trọng sinh.",
                        category="huyen-huyen", translated_chapters=2,
                        source_url="https://www.piaotia.com/html/9/2/index.html")
    await _chapter(db, ready, 1, False)
    await _chapter(db, ready, 3, True)
    await _novel(db, title="只有中文", source_url="https://www.piaotia.com/html/9/3/index.html")
    soup = BeautifulSoup((await client.get("/truyen-ai")).text, "html.parser")
    slides = soup.select("[data-feature-slide]")
    assert len(slides) == 1
    slide = slides[0]
    assert "Thái Cổ Thần Tôn" in slide.get_text()
    assert "Thái tử Diệp Phong trọng sinh." in slide.get_text()
    # "Đọc ngay" opens the first chapter that has Vietnamese text, not chapter 1.
    read = slide.select_one("a[data-feature-read]")
    assert read["href"].endswith("/chuong-3")
    # The Chinese-only story is not featured.
    assert "只有中文" not in soup.select_one("[data-feature]").get_text()


async def test_home_hero_hides_removed_and_chinese_only_stories(client, db):
    await _novel(db, title="已下架", title_vi="Đã gỡ", translated_chapters=5, visibility="hidden",
                 source_url="https://www.piaotia.com/html/9/4/index.html")
    page = (await client.get("/truyen-ai")).text
    soup = BeautifulSoup(page, "html.parser")
    assert soup.select("[data-feature-slide]") == []
    assert "Đã gỡ" not in page and "Đã gỡ" not in (await client.get("/")).text
    # With nothing to show, the home page still leads with the video box and says no AI story is out yet.
    home = BeautifulSoup((await client.get("/")).text, "html.parser")
    assert home.select_one("#homeVideoInput") is not None and home.select_one("#aiStories") is None
    assert "Truyện đầu tiên đang được viết" in home.get_text()


async def test_home_hero_carousel_script_avoids_inner_html():
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    start = js.index("data-feature")
    block = js[start:start + 4000]
    assert "innerHTML" not in block
    assert "prefers-reduced-motion" in block

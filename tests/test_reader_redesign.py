"""The redesigned reader pages: what a reader can open, and what stays hidden until the data exists."""
import datetime

import pytest
from sqlalchemy import select

from app import digest
from app.auth import utcnow
from app.models import Chapter, Novel, User

pytestmark = pytest.mark.asyncio
PASSWORD = "Password123!"


async def novel_with_gap(db):
    """Chapter 1 and 3 are translated, chapter 2 is not."""
    novel = Novel(title="缺章", title_vi="Truyện có chương thiếu", source_url="https://www.piaotia.com/html/9/9/index.html",
                  total_chapters=3, translated_chapters=2)
    db.add(novel)
    await db.flush()
    for index, done in ((1, True), (2, False), (3, True)):
        db.add(Chapter(novel_id=novel.id, chapter_index=index, chapter_title_raw=f"第{index}章",
                       chapter_title_vi=f"Chương {index}" if done else None, url=f"https://www.piaotia.com/html/9/9/{index}.html",
                       content_raw="原文", content_vi="Nội dung" if done else None, status="completed" if done else "pending"))
    await db.commit()
    return novel


async def test_reader_skips_chapters_a_reader_cannot_read(client, db):
    novel = await novel_with_gap(db)
    page = (await client.get(f"/truyen/truyen-co-chuong-thieu-{novel.id}/chuong-1")).text
    assert f'/truyen/truyen-co-chuong-thieu-{novel.id}/chuong-3" rel="next"' in page
    assert "/chuong-2\" rel=\"next\"" not in page
    back = (await client.get(f"/truyen/truyen-co-chuong-thieu-{novel.id}/chuong-3")).text
    assert f'/truyen/truyen-co-chuong-thieu-{novel.id}/chuong-1" rel="prev"' in back


async def test_novel_page_starts_at_the_first_translated_chapter(client, db):
    novel = Novel(title="后译", title_vi="Truyện dịch từ giữa", source_url="https://www.piaotia.com/html/8/8/index.html",
                  total_chapters=3, translated_chapters=1)
    db.add(novel)
    await db.flush()
    for index in (1, 2, 3):
        done = index == 3
        db.add(Chapter(novel_id=novel.id, chapter_index=index, chapter_title_raw=f"第{index}章", url=f"https://www.piaotia.com/h/{index}",
                       content_vi="vi" if done else None, status="completed" if done else "pending"))
    await db.commit()
    page = (await client.get(f"/truyen/truyen-dich-tu-giua-{novel.id}")).text
    assert "Đọc từ chương 3" in page and f"/truyen/truyen-dich-tu-giua-{novel.id}/chuong-3" in page


async def test_reader_page_is_full_screen_and_keeps_its_controls(client, sample_novel):
    page = (await client.get(f"/truyen/truyen-thu-{sample_novel.id}/chuong-1")).text
    assert 'class="tt-reader-bar tt-reader-top"' in page and 'id="reader_settings"' in page and 'id="chapterDrawer"' in page
    assert 'class="tt-bottom-nav"' not in page and "<footer" not in page  # the site header, footer and tab bar step aside
    assert 'data-theme-set="tim-sepia"' in page


async def test_brand_icons_and_manifest_are_served_from_the_root(client):
    for path in ("/favicon.ico", "/apple-touch-icon.png"):
        response = await client.get(path)
        assert response.status_code == 200 and response.content
        assert "max-age=604800" in response.headers.get("cache-control", "")
    manifest = (await client.get("/site.webmanifest")).json()
    assert manifest["name"].startswith("Tìm Truyện")
    home = (await client.get("/")).text
    assert '<meta property="og:site_name" content="Tìm Truyện">' in home and 'href="/static/brand/favicon.svg"' in home


async def test_fully_translated_novels_do_not_show_a_translation_bar(client, db):
    """Once every chapter is in Vietnamese (and for stories written in Vietnamese) the card shows the chapter count only."""
    db.add(Novel(title="全", title_vi="Truyện đủ chương", source_url="https://www.piaotia.com/f", total_chapters=5, translated_chapters=5))
    await db.commit()
    page = (await client.get("/")).text
    assert "Truyện đủ chương" in page and "Đã dịch 5/5" not in page


async def test_source_ranking_board_appears_only_with_source_numbers(client, db):
    novel = Novel(title="榜", title_vi="Truyện xếp hạng", source_url="https://www.piaotia.com/r", total_chapters=1, translated_chapters=1)
    db.add(novel)
    await db.commit()
    assert "Trang truyện gốc" not in (await client.get("/bang-xep-hang")).text
    novel.source_stats_at, novel.source_favorites = utcnow(), 10
    await db.commit()
    assert "Trang truyện gốc" in (await client.get("/bang-xep-hang")).text


async def test_digest_ignores_a_favourite_the_reader_removed(client, sample_novel, db):
    await client.post("/api/user/register", json={"username": "reader_rm", "password": PASSWORD, "initial_data": {
        "favorites": [{"id": sample_novel.id, "removed": True, "savedAt": "2026-02-01"}]}})
    user = await db.scalar(select(User).where(User.username == "reader_rm"))
    user.email, user.email_verified_at = "rm@example.com", utcnow()
    await db.commit()
    await client.post("/api/user/digest", json={"enabled": True})
    db.add(Chapter(novel_id=sample_novel.id, chapter_index=30, chapter_title_raw="x", url="https://www.piaotia.com/n/30.html",
                   status="completed", content_vi="vi", translated_at=utcnow() + datetime.timedelta(minutes=5)))
    await db.commit()
    assert await digest.build_digests(db) == []

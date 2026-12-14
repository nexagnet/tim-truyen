"""Serving many readers on free plans: fewer bytes out of Render, fewer Neon wake-ups,
and a static export that Cloudflare can serve without the origin."""
import datetime
import json
from collections import Counter

import pytest
from sqlalchemy import select

from app import config, view_counter
from app.auth import USER_COOKIE_NAME
from app.urls import chapter_path, novel_path
from scripts import export_static as export

SAME_ORIGIN = {"Origin": "http://test", "Sec-Fetch-Site": "same-origin"}


async def views_of(db, novel):
    from app.models import Novel
    return (await db.execute(select(Novel.view_count).where(Novel.id == novel.id))).scalar() or 0


# --- Compression and browser cache ---------------------------------------------------

@pytest.mark.asyncio
async def test_anonymous_pages_are_gzipped(client, sample_novel):
    response = await client.get(chapter_path(sample_novel, 1), headers={"Accept-Encoding": "gzip"})
    assert response.status_code == 200
    assert response.headers.get("content-encoding") == "gzip"
    assert "Nội dung tiếng Việt" in response.text  # httpx decodes it again


@pytest.mark.asyncio
async def test_signed_in_and_admin_pages_are_not_compressed(client, sample_novel):
    signed_in = {"Accept-Encoding": "gzip", "Cookie": f"{USER_COOKIE_NAME}=anything"}
    response = await client.get(chapter_path(sample_novel, 1), headers=signed_in)
    assert "content-encoding" not in response.headers
    response = await client.get("/admin/login", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in response.headers


@pytest.mark.asyncio
async def test_compression_can_be_switched_off(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "GZIP_MIN_BYTES", 0)
    response = await client.get(chapter_path(sample_novel, 1), headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in response.headers


@pytest.mark.asyncio
async def test_static_files_carry_a_browser_lifetime(client, monkeypatch):
    response = await client.get("/static/css/app.css")
    assert response.status_code == 200
    assert "max-age=86400" in response.headers["cache-control"]
    monkeypatch.setattr(config, "STATIC_CACHE_SECONDS", 0)
    response = await client.get("/static/css/app.css")
    assert "max-age=86400" not in response.headers.get("cache-control", "")


@pytest.mark.asyncio
async def test_chapter_list_api_is_edge_cacheable(client, sample_novel):
    response = await client.get(f"/api/novels/{sample_novel.id}/chapters")
    assert response.status_code == 200
    assert "s-maxage" in response.headers.get("cache-control", "")


# --- Fewer database reads ------------------------------------------------------------

@pytest.mark.asyncio
async def test_neighbour_chapters_load_without_their_text(client, db, sample_novel, monkeypatch):
    """Prev/next links only need titles; loading both languages of 3 chapters per view
    used most of Neon's free 5 GB of transfer."""
    from app.models import Chapter
    db.add(Chapter(novel_id=sample_novel.id, chapter_index=0, chapter_title_raw="序", chapter_title_vi="Mở đầu",
                   url="https://www.piaotia.com/html/1/1/0.html", content_raw="原文零" * 1000,
                   content_vi="Văn bản mở đầu" * 1000, status="completed"))
    await db.commit()
    monkeypatch.setattr(config, "SHOW_RAW_TEXT", False)
    response = await client.get(chapter_path(sample_novel, 1))
    assert response.status_code == 200
    assert chapter_path(sample_novel, 0) in response.text  # the link is there
    assert "Văn bản mở đầu" not in response.text
    assert "原文" not in response.text


# --- Batched view counting -----------------------------------------------------------

def test_batcher_counts_a_reader_once_per_novel_per_day():
    batcher = view_counter.ViewBatcher()
    day = datetime.date(2026, 12, 13)
    assert batcher.add("reader-a", 1, day)
    assert not batcher.add("reader-a", 1, day)
    assert batcher.add("reader-b", 1, day)
    assert batcher.add("reader-a", 2, day)
    assert batcher.pending == Counter({(1, day): 2, (2, day): 1})
    tomorrow = day + datetime.timedelta(days=1)
    assert batcher.add("reader-a", 1, tomorrow)
    assert batcher.pending[(1, tomorrow)] == 1


def test_batcher_memory_is_bounded(monkeypatch):
    monkeypatch.setattr(view_counter, "MAX_SEEN", 3)
    batcher = view_counter.ViewBatcher()
    day = datetime.date(2026, 12, 13)
    for reader in range(5):
        batcher.add(f"reader-{reader}", 1, day)
    assert len(batcher.seen) <= 3


@pytest.mark.asyncio
async def test_flush_writes_totals_and_daily_rows_and_skips_unknown_novels(db, sample_novel):
    from app.models import NovelDailyView
    batcher = view_counter.ViewBatcher()
    today = view_counter.utc_today()
    batcher.add("a", sample_novel.id, today)
    batcher.add("b", sample_novel.id, today)
    batcher.add("a", 999_999, today)  # a novel that does not exist
    assert await batcher.flush() == 2
    assert not batcher.pending
    batcher.add("c", sample_novel.id, today)
    assert await batcher.flush() == 1
    assert await views_of(db, sample_novel) == 3
    daily = (await db.execute(select(NovelDailyView).where(NovelDailyView.novel_id == sample_novel.id))).scalar_one()
    assert daily.views == 3 and daily.day == today
    assert await batcher.flush() == 0  # nothing pending: the database is not touched


@pytest.mark.asyncio
async def test_failed_flush_keeps_the_counts(monkeypatch):
    batcher = view_counter.ViewBatcher()
    day = datetime.date(2026, 12, 13)
    batcher.add("a", 1, day)

    async def broken(batch):
        raise RuntimeError("database asleep")

    monkeypatch.setattr(view_counter, "write_views", broken)
    assert await batcher.flush() == 0
    assert batcher.pending == Counter({(1, day): 1})


@pytest.mark.asyncio
async def test_reading_with_batching_on_does_not_write_per_view(client, db, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "VIEW_FLUSH_SECONDS", 900)
    monkeypatch.setattr(view_counter, "batcher", view_counter.ViewBatcher())
    await client.get(chapter_path(sample_novel, 1))
    assert await views_of(db, sample_novel) == 0
    assert sum(view_counter.batcher.pending.values()) == 1
    await view_counter.batcher.flush()
    assert await views_of(db, sample_novel) == 1


@pytest.mark.asyncio
async def test_view_beacon_counts_static_page_readers(client, db, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "VIEW_FLUSH_SECONDS", 0)
    response = await client.post(f"/api/views/{sample_novel.id}", headers=SAME_ORIGIN)
    assert response.status_code == 204
    again = await client.post(f"/api/views/{sample_novel.id}", headers=SAME_ORIGIN)
    assert again.status_code == 204
    assert await views_of(db, sample_novel) == 1


@pytest.mark.asyncio
async def test_view_beacon_with_batching(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "VIEW_FLUSH_SECONDS", 900)
    monkeypatch.setattr(view_counter, "batcher", view_counter.ViewBatcher())
    assert (await client.post(f"/api/views/{sample_novel.id}", headers=SAME_ORIGIN)).status_code == 204
    assert sum(view_counter.batcher.pending.values()) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("novel_id", ["0", "999999", str(2 ** 31)])
async def test_view_beacon_rejects_unknown_novels(client, monkeypatch, novel_id):
    monkeypatch.setattr(config, "VIEW_FLUSH_SECONDS", 0)
    assert (await client.post(f"/api/views/{novel_id}", headers=SAME_ORIGIN)).status_code == 404


@pytest.mark.asyncio
async def test_view_beacon_refuses_other_sites(client, sample_novel):
    response = await client.post(f"/api/views/{sample_novel.id}",
                                 headers={"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403


# --- Static export for Cloudflare ------------------------------------------------------

@pytest.mark.asyncio
async def test_export_includes_static_files_and_edge_files(tmp_path, sample_novel):
    out = tmp_path / "dist"
    report = await export.export_site(out, max_files=1000)
    assert (out / "static" / "css" / "app.css").is_file()
    assert (out / "static" / "js" / "view-beacon.js").is_file()
    assert not (out / "static" / "css" / "input.css").exists()
    assert report.static > 0 and report.files == report.written + report.static
    headers = (out / "_headers").read_text()
    assert "X-Frame-Options: DENY" in headers and "/static/*" in headers
    assert (out / ".assetsignore").read_text().split() == [export.MARKER, export.MANIFEST]


@pytest.mark.asyncio
async def test_export_adds_the_view_beacon_to_novel_and_chapter_pages(tmp_path, sample_novel):
    out = tmp_path / "dist"
    await export.export_site(out, max_files=1000)
    beacon = f'data-novel="{sample_novel.id}"'
    assert beacon in export.file_for(out, chapter_path(sample_novel, 1)).read_text(encoding="utf-8")
    assert beacon in export.file_for(out, novel_path(sample_novel)).read_text(encoding="utf-8")
    assert "view-beacon" not in (out / "index.html").read_text(encoding="utf-8")


def test_beacon_is_only_added_to_html_with_a_body():
    assert export.with_beacon("/truyen/a-1", b"<html><body>x</body></html>").count(b"view-beacon") == 1
    assert export.with_beacon("/truyen/a-1/chuong-3", b"no body") == b"no body"
    assert export.with_beacon("/the-loai", b"<body></body>") == b"<body></body>"


@pytest.mark.asyncio
async def test_export_does_not_count_views_with_batching(tmp_path, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "VIEW_FLUSH_SECONDS", 900)
    monkeypatch.setattr(view_counter, "batcher", view_counter.ViewBatcher())
    await export.export_site(tmp_path / "dist", max_files=1000)
    assert not view_counter.batcher.pending


@pytest.mark.asyncio
async def test_second_export_keeps_unchanged_chapters(tmp_path, db, sample_novel):
    from app.models import Chapter
    out = tmp_path / "dist"
    first = await export.export_site(out, max_files=1000)
    page = export.file_for(out, chapter_path(sample_novel, 1))
    page.write_text("kept on purpose", encoding="utf-8")
    second = await export.export_site(out, max_files=1000)
    assert second.kept == 1 and second.written == first.written - 1
    assert page.read_text(encoding="utf-8") == "kept on purpose"

    chapter = (await db.execute(select(Chapter).where(Chapter.novel_id == sample_novel.id,
                                                      Chapter.chapter_index == 1))).scalar_one()
    chapter.chapter_title_vi = "Chương 1 (sửa)"
    await db.commit()
    third = await export.export_site(out, max_files=1000)
    assert third.kept == 0
    assert "Chương 1 (sửa)" in page.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_full_export_renders_everything_again(tmp_path, sample_novel):
    out = tmp_path / "dist"
    await export.export_site(out, max_files=1000)
    again = await export.export_site(out, max_files=1000, incremental=False)
    assert again.kept == 0


@pytest.mark.asyncio
async def test_export_removes_pages_dropped_from_the_plan_only(tmp_path, db, sample_novel):
    from app.models import Chapter
    out = tmp_path / "dist"
    await export.export_site(out, max_files=1000)
    page = export.file_for(out, chapter_path(sample_novel, 1))
    stray = out / "made-by-hand.html"
    stray.write_text("mine")
    chapter = (await db.execute(select(Chapter).where(Chapter.novel_id == sample_novel.id,
                                                      Chapter.chapter_index == 1))).scalar_one()
    chapter.status = "pending"
    await db.commit()
    report = await export.export_site(out, max_files=1000)
    assert not page.exists() and report.removed >= 1
    assert stray.exists()


@pytest.mark.asyncio
async def test_template_change_renders_every_page_again(tmp_path, sample_novel, monkeypatch):
    out = tmp_path / "dist"
    await export.export_site(out, max_files=1000)
    monkeypatch.setattr(export, "build_stamp", lambda site_url: "a-new-build")
    report = await export.export_site(out, max_files=1000)
    assert report.kept == 0
    assert json.loads((out / export.MANIFEST).read_text())["build"] == "a-new-build"


def test_broken_manifest_means_a_full_render(tmp_path):
    (tmp_path / export.MANIFEST).write_text("{not json")
    assert export.load_manifest(tmp_path) == {}


def test_exported_static_files_match_what_the_app_serves():
    assert export.STATIC_SOURCE.is_dir() and (export.STATIC_SOURCE / "js" / "view-beacon.js").is_file()


# --- AI crawlers ---------------------------------------------------------------------

GPTBOT = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.3; +https://openai.com/gptbot)"
META = "meta-externalagent/1.1 (+https://developers.facebook.com/docs/sharing/webmasters/crawler)"


@pytest.mark.asyncio
@pytest.mark.parametrize("agent", [GPTBOT, META, "ClaudeBot/1.0", "CCBot/2.0 (https://commoncrawl.org/faq/)"])
async def test_ai_crawlers_get_a_tiny_refusal(client, sample_novel, agent):
    response = await client.get(chapter_path(sample_novel, 1), headers={"User-Agent": agent})
    assert response.status_code == 403
    assert len(response.content) < 100
    assert "Nội dung" not in response.text


@pytest.mark.asyncio
@pytest.mark.parametrize("agent", [
    "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    "Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)",
    "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1",
])
async def test_search_engines_previews_and_readers_still_get_pages(client, sample_novel, agent):
    response = await client.get(chapter_path(sample_novel, 1), headers={"User-Agent": agent})
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_blocked_crawlers_can_read_robots_txt_and_are_told_no(client):
    response = await client.get("/robots.txt", headers={"User-Agent": GPTBOT})
    assert response.status_code == 200
    assert "User-agent: GPTBot\nDisallow: /" in response.text
    assert "User-agent: *" in response.text and "Sitemap:" in response.text


@pytest.mark.asyncio
async def test_bot_blocking_can_be_switched_off(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "BLOCKED_BOTS", ())
    response = await client.get(chapter_path(sample_novel, 1), headers={"User-Agent": GPTBOT})
    assert response.status_code == 200
    assert "GPTBot" not in (await client.get("/robots.txt")).text

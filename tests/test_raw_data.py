"""Scraped Chinese text: multi-page chapters, ad filter, chapter kinds, cleanup, report, covers.

HTML under tests/fixtures is modelled on real source pages (ad lines copied from the
stored library); nothing here contacts a source.
"""
import gzip
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.crawler.base import ChapterIncomplete, find_next_page, guess_next_page, page_parts
from app.crawler.biquge import BiqugeCrawler
from app.crawler.cleaner import classify_chapter, clean_content, is_ad_line
from app.crawler.piaotia import PiaotiaCrawler

FIXTURES = Path(__file__).parent / "fixtures"
P1 = "https://www.piaotia.com/html/15/15662/8812346.html"
P2 = "https://www.piaotia.com/html/15/15662/8812346_2.html"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def fake_fetch(pages: dict[str, str]):
    calls = []

    async def fetch(url, *args, **kwargs):
        calls.append(url)
        if url not in pages:
            raise ValueError(f"HTTP 404 {url}")
        return pages[url]
    return fetch, calls


# --- 1. multi-page chapters -------------------------------------------------------

@pytest.mark.asyncio
async def test_piaotia_chapter_joins_every_page_and_drops_ads():
    crawler = PiaotiaCrawler()
    crawler.fetch_html, calls = fake_fetch({P1: fixture("piaotia_chapter_p1.html"),
                                            P2: fixture("piaotia_chapter_p2.html")})
    chapter = await crawler.get_chapter_content(P1)
    assert calls == [P1, P2]  # the off-site "next page" link is never followed
    text = chapter["content"]
    assert text.startswith("夜雨落在青石台阶上") and text.endswith("露出一张熟悉的脸。")
    assert "林川慢慢放下剑" in text  # page two is there
    for junk in ("首发域名", "塔读", "[[[cp|", "本章未完", "公众号", "免费.", "未完待续"):
        assert junk not in text
    # A story sentence that merely contains 继续阅读 stays.
    assert "继续阅读你的故事之前" in text


@pytest.mark.asyncio
async def test_biquge_chapter_follows_next_page_link():
    import os
    os.environ["CRAWLER_ALLOWED_HOSTS"] = "www.piaotia.com,books.example"
    try:
        crawler = BiqugeCrawler()
        crawler.fetch_html, calls = fake_fetch({
            "https://books.example/book/42/3.html": fixture("biquge_chapter_p1.html"),
            "https://books.example/book/42/3_2.html": fixture("biquge_chapter_p2.html")})
        chapter = await crawler.get_chapter_content("https://books.example/book/42/3.html")
    finally:
        os.environ.pop("CRAWLER_ALLOWED_HOSTS", None)
    assert len(calls) == 2
    assert chapter == {"title": "第3章 归来", "content": "师父的信只有三个字。\n\n他把信折好，放进怀里，转身走进了山门。"}


@pytest.mark.asyncio
async def test_missing_second_page_saves_nothing():
    crawler = PiaotiaCrawler()
    crawler.fetch_html, calls = fake_fetch({P1: fixture("piaotia_chapter_p1.html")})
    with pytest.raises(ChapterIncomplete):
        await crawler.get_chapter_content(P1)
    assert calls == [P1, P2]


@pytest.mark.asyncio
async def test_continue_marker_without_link_tries_the_usual_next_page_url():
    page_one = fixture("piaotia_chapter_p1.html").replace('<a href="/html/15/15662/8812346_2.html">下一页</a>', "")
    crawler = PiaotiaCrawler()
    crawler.fetch_html, calls = fake_fetch({P1: page_one, P2: fixture("piaotia_chapter_p2.html")})
    chapter = await crawler.get_chapter_content(P1)
    assert calls == [P1, P2] and "林川慢慢放下剑" in chapter["content"]


@pytest.mark.asyncio
async def test_page_limit_stops_a_loop():
    from app.crawler import base
    pages = {}
    for page in range(1, base.MAX_CHAPTER_PAGES + 3):
        url = P1 if page == 1 else P1.replace(".html", f"_{page}.html")
        nxt = P1.replace(".html", f"_{page + 1}.html").rsplit("/", 1)[1]
        pages[url] = f'<h1>第一章</h1><div id="content">第{page}页正文。</div><a href="{nxt}">下一页</a>'
    crawler = PiaotiaCrawler()
    crawler.fetch_html, calls = fake_fetch(pages)
    with pytest.raises(ChapterIncomplete):
        await crawler.get_chapter_content(P1)
    assert len(calls) == base.MAX_CHAPTER_PAGES


def test_page_url_helpers():
    from bs4 import BeautifulSoup
    assert page_parts(P2)[2] == 2 and page_parts(P1)[2] == 1
    assert guess_next_page(P1) == P2
    soup = BeautifulSoup('<a href="8812347.html">下一章</a><a href="8812346_2.html">下一页</a>'
                         '<a href="/html/9/9/8812346_3.html">下一页</a>', "html.parser")
    assert find_next_page(soup, P1) == P2  # same chapter, same folder only


# --- 2. ad filter -------------------------------------------------------------------

@pytest.mark.parametrize("line", [
    "请记住本书首发域名：www.piaotia.com。飘天文学手机版阅读网址：m.piaotia.com",
    "塔读小说，无广告在线免费阅读！",
    "关注公众号【书友大本营】，看书领现金红包！",
    "第十二章 夜雨免费.",
    "求月票！求推荐票！",
    "www.piaotia.com",
    "(本章未完，请点击下一页继续)",
])
def test_known_ad_lines_are_removed(line):
    result = clean_content(f"正文一。\n\n{line}\n\n正文二。")
    assert result.text == "正文一。\n\n正文二。" and result.removed


@pytest.mark.parametrize("line", [
    "他说：“我来找一个人，继续阅读你的故事之前，先把剑放下。”",
    "“下一页写的是什么？”她翻开书问道。",
    "“求求你，求你给我一张票。”小女孩哭着说。",
    "他想起了公众号里那篇文章，心中一动，转身离开了这座城市，再也没有回来过。这一次，他决定不再逃避。",
])
def test_story_lines_are_kept(line):
    assert not is_ad_line(line)
    assert clean_content(line).text == line


def test_cut_chapter_is_flagged():
    assert clean_content("正文。\n\n(本章未完，请点击下一页继续)").truncated
    # A mid-chapter "next page" prompt followed by more text is junk, not a cut.
    result = clean_content("正文。\n\n这章没有结束，请点击下一页继续阅读！\n\n更多正文。")
    assert not result.truncated and result.text == "正文。\n\n更多正文。"


def test_inline_debris_and_entities():
    result = clean_content("他笑了。【未完待续。】\n\n&amp;nbsp;那天&lt;很冷&gt;。\n\n[[[cp|abc]]]")
    assert result.text == "他笑了。\n\n那天<很冷>。"
    assert result.images == 1


def test_patterns_live_in_config_file():
    import tomllib
    from app.crawler import cleaner
    rules = tomllib.loads((Path(cleaner.__file__).parent / "ad_patterns.toml").read_text(encoding="utf-8"))
    assert rules["contains"] and rules["regex"]


# --- 4. chapter kinds -------------------------------------------------------------

@pytest.mark.parametrize("title,text,kind", [
    ("请假一天", "今天家里有事，请假一天，明天恢复更新，抱歉了各位书友。", "notice"),
    ("上架感言", "感谢各位书友一路支持，" * 20, "notice"),
    ("第一章 夜雨", "夜雨落在青石台阶上。" * 50, "story"),
    ("第二十章 求月票", "林川拔出了剑。" * 200, "story"),  # long chapter with a plea in the title
    ("人物图", "[[[cp|x1]]]\n\n[[[cp|x2]]]", "image"),
    ("章1", "正文", "story"),
])
def test_classify_chapter(title, text, kind):
    assert classify_chapter(title, text) == kind


@pytest.mark.asyncio
async def test_notice_and_cut_chapters_are_never_translated(db, sample_novel):
    from app.models import Chapter
    from app.translator.worker import TranslationManager
    db.add_all([
        Chapter(novel_id=sample_novel.id, chapter_index=3, chapter_title_raw="请假", url="u3", content_raw="请假", kind="notice"),
        Chapter(novel_id=sample_novel.id, chapter_index=4, chapter_title_raw="第四章", url="u4", content_raw="正文",
                needs_refetch=True),
    ])
    await db.commit()
    result = await TranslationManager().start_translation(sample_novel.id)
    assert result["total_chapters"] == 1  # only chapter 2: story, raw complete, not yet translated


@pytest.mark.asyncio
async def test_save_raw_cleans_classifies_and_refuses_cut_text(db, sample_novel):
    from sqlalchemy import select
    from app.crawler.sync_store import save_raw
    from app.models import Chapter
    chapter = await db.scalar(select(Chapter).where(Chapter.novel_id == sample_novel.id, Chapter.chapter_index == 2))
    with pytest.raises(ValueError):
        await save_raw(chapter.id, {"content": "正文。\n\n(本章未完，请点击下一页继续)"})
    notice = "今天家里有事，请假一天，明天恢复更新。\n\n塔读小说，无广告在线免费阅读！"
    await save_raw(chapter.id, {"content": notice})
    await db.refresh(chapter)
    assert chapter.content_raw == "今天家里有事，请假一天，明天恢复更新。"
    assert chapter.kind == "story"  # numbered title: a short chapter is not an author's note by itself
    chapter.kind, chapter.kind_manual = "notice", True
    await db.commit()
    await save_raw(chapter.id, {"content": "林川拔出了剑。" * 100})
    await db.refresh(chapter)
    assert chapter.kind == "notice"  # a manual kind survives later syncs


@pytest.mark.asyncio
async def test_migration_adds_columns_to_an_old_table(tmp_path):
    from sqlalchemy import inspect, text
    from sqlalchemy.ext.asyncio import create_async_engine
    from app.database import migrate_chapters
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'old.db'}")
    async with engine.begin() as connection:
        await connection.execute(text("CREATE TABLE chapters (id INTEGER PRIMARY KEY, content_raw TEXT)"))
        await connection.execute(text("INSERT INTO chapters (id, content_raw) VALUES (1, '正文')"))
        await migrate_chapters(connection)
        await migrate_chapters(connection)  # idempotent
        columns = await connection.run_sync(lambda sync: {c["name"] for c in inspect(sync).get_columns("chapters")})
        row = (await connection.execute(text("SELECT kind, kind_manual, needs_refetch FROM chapters"))).one()
    await engine.dispose()
    assert {"kind", "kind_manual", "needs_refetch"} <= columns
    assert row[0] == "story" and not row[1] and not row[2]


@pytest.mark.asyncio
async def test_reader_labels_author_notes(client, db, sample_novel):
    from app.models import Chapter
    db.add(Chapter(novel_id=sample_novel.id, chapter_index=3, chapter_title_raw="请假一天", url="u3",
                   content_raw="请假", kind="notice"))
    await db.commit()
    response = await client.get(f"/truyen/{sample_novel.id}/chuong-3", follow_redirects=True)
    assert response.status_code == 200
    assert "Lời tác giả" in response.text and "Yêu cầu dịch chương" not in response.text


# --- 3. cleanup script ----------------------------------------------------------

async def _dirty_library(db, sample_novel):
    from app.models import Chapter
    db.add_all([
        Chapter(novel_id=sample_novel.id, chapter_index=3, chapter_title_raw="第三章", url="u3",
                content_raw="正文三。\n\n塔读小说，无广告在线免费阅读！\n\n正文四。", raw_hash="old"),
        Chapter(novel_id=sample_novel.id, chapter_index=4, chapter_title_raw="第四章", url="u4",
                content_raw="正文五。\n\n(本章未完，请点击下一页继续)", raw_hash="old"),
        Chapter(novel_id=sample_novel.id, chapter_index=5, chapter_title_raw="请假一天", url="u5",
                content_raw="今天家里有事，请假一天，抱歉了各位书友。", raw_hash="old"),
    ])
    await db.commit()


@pytest.mark.asyncio
async def test_cleanup_dry_run_writes_nothing(db, sample_novel, capsys, tmp_path):
    from sqlalchemy import select
    from app.models import Chapter
    from scripts import clean_raw_content
    await _dirty_library(db, sample_novel)
    before = {c.id: (c.content_raw, c.kind) for c in (await db.scalars(select(Chapter))).all()}
    report = tmp_path / "report.md"
    await clean_raw_content.dry_run(clean_raw_content.parse(["--report", str(report)]))
    out = capsys.readouterr().out
    assert '"chapters_with_ads_or_debris": 2' in out and "CHẠY THỬ" in out
    assert "塔读小说" in report.read_text(encoding="utf-8")
    db.expire_all()
    after = {c.id: (c.content_raw, c.kind) for c in (await db.scalars(select(Chapter))).all()}
    assert after == before


@pytest.mark.asyncio
async def test_cleanup_apply_backs_up_then_restores(db, sample_novel, tmp_path):
    from sqlalchemy import select
    from app.models import Chapter
    from scripts import clean_raw_content
    await _dirty_library(db, sample_novel)
    await clean_raw_content.apply(clean_raw_content.parse(["--apply", "--backup-dir", str(tmp_path)]))
    db.expire_all()
    rows = {c.chapter_index: c for c in (await db.scalars(select(Chapter))).all()}
    assert rows[3].content_raw == "正文三。\n\n正文四。" and rows[3].raw_hash != "old"
    assert rows[3].status == "pending"  # translations and status untouched
    assert rows[4].needs_refetch and rows[4].content_raw == "正文五。"
    assert rows[5].kind == "notice"
    backup = next(tmp_path.glob("clean-raw-*.jsonl.gz"))
    saved = [json.loads(line) for line in gzip.open(backup, "rt", encoding="utf-8")]
    assert {item["id"] for item in saved} == {rows[3].id, rows[4].id, rows[5].id}
    await clean_raw_content.restore(clean_raw_content.parse(["--restore", str(backup)]))
    db.expire_all()
    rows = {c.chapter_index: c for c in (await db.scalars(select(Chapter))).all()}
    assert "塔读" in rows[3].content_raw and rows[3].raw_hash == "old"
    assert not rows[4].needs_refetch and rows[5].kind == "story"


@pytest.mark.asyncio
async def test_cleanup_keeps_a_manual_kind(db, sample_novel, tmp_path):
    from sqlalchemy import select
    from app.models import Chapter
    from scripts import clean_raw_content
    await _dirty_library(db, sample_novel)
    chapter = await db.scalar(select(Chapter).where(Chapter.chapter_index == 5))
    chapter.kind, chapter.kind_manual = "story", True
    await db.commit()
    await clean_raw_content.apply(clean_raw_content.parse(["--apply", "--backup-dir", str(tmp_path)]))
    db.expire_all()
    assert (await db.scalar(select(Chapter.kind).where(Chapter.chapter_index == 5))) == "story"


# --- 6. data report + admin -----------------------------------------------------

@pytest.mark.asyncio
async def test_quick_report_counts(db, sample_novel):
    from app.data_check import quick_report
    await _dirty_library(db, sample_novel)
    report = await quick_report(db)
    assert report["chapters"] == 5 and report["chapters_with_raw"] == 5
    assert report["chapters_marked_cut"] == 1 and report["chapters_with_ad_signatures"] >= 1
    assert report["novels_missing_cover"] == [{"id": sample_novel.id, "title": "测试小说"}]
    assert report["kind_columns_migrated"] is True


@pytest.mark.asyncio
async def test_check_raw_data_script(db, sample_novel, capsys):
    from scripts import check_raw_data
    await _dirty_library(db, sample_novel)
    code = await check_raw_data.run(type("A", (), {"stale_days": 7, "full": True, "novel": None, "json": True})())
    report = json.loads(capsys.readouterr().out)
    assert code == 1  # a cut chapter and a missing cover need attention
    assert report["full_scan"]["chapters_cut_short"] == 1


@pytest.mark.asyncio
async def test_admin_data_check_and_manual_kind(admin_client, db, sample_novel):
    from sqlalchemy import select
    from app.models import Chapter
    await _dirty_library(db, sample_novel)
    assert (await admin_client.get("/admin/data-check")).status_code == 200
    report = (await admin_client.get("/api/admin/data-check")).json()
    assert report["chapters_marked_cut"] == 1
    chapter_id = await db.scalar(select(Chapter.id).where(Chapter.chapter_index == 5))
    response = await admin_client.post(f"/api/admin/chapters/{chapter_id}/kind", json={"kind": "notice"})
    assert response.json() == {"id": chapter_id, "kind": "notice", "manual": True}
    listed = (await admin_client.get("/api/admin/data-check/chapters?filter=notice")).json()["items"]
    assert [item["id"] for item in listed] == [chapter_id]
    response = await admin_client.post(f"/api/admin/chapters/{chapter_id}/kind", json={"kind": "notice", "manual": False})
    assert response.json()["manual"] is False
    assert (await admin_client.post(f"/api/admin/chapters/{chapter_id}/kind", json={"kind": "ad"})).status_code == 422


@pytest.mark.asyncio
async def test_data_check_needs_admin(client):
    assert (await client.get("/api/admin/data-check")).status_code in (401, 403, 303)
    assert (await client.post("/api/admin/chapters/1/kind", json={"kind": "notice"})).status_code in (401, 403, 303)


# --- 5. scheduled sync ----------------------------------------------------------

@pytest.mark.asyncio
async def test_scheduled_sync_goes_by_readers_and_never_translates(db, monkeypatch, capsys):
    from app.models import Novel
    from scripts import scheduled_sync
    db.add_all([Novel(title="冷门", source_url="https://www.piaotia.com/html/1/1/index.html", view_count=1),
                Novel(title="热门", source_url="https://www.piaotia.com/html/1/2/index.html", view_count=900),
                Novel(title="完本", source_url="https://www.piaotia.com/html/1/3/index.html", view_count=5000,
                      source_status="completed")])
    await db.commit()
    sync = AsyncMock(return_value={"status": "success", "new_chapters": 1, "raw_fetched": 2, "message": "ok"})
    monkeypatch.setattr("app.crawler.auto_updater.auto_updater.sync_single_novel", sync)
    monkeypatch.setattr("asyncio.sleep", AsyncMock())
    args = scheduled_sync.argparse.Namespace(novels=10, pause=2, max_minutes=50, include_finished=False, dry_run=False)
    assert await scheduled_sync.run(args) == 0
    order = [call.args[0] for call in sync.call_args_list]
    titles = {n.id: n.title for n in [*(await db.scalars(__import__("sqlalchemy").select(Novel))).all()]}
    assert [titles[i] for i in order] == ["热门", "冷门"]
    assert all(call.kwargs == {"auto_translate": False} for call in sync.call_args_list)


def test_min_interval_is_clamped(monkeypatch):
    from app.crawler.security import min_interval_seconds
    monkeypatch.setenv("CRAWLER_MIN_INTERVAL_SECONDS", "0")
    assert min_interval_seconds() == 0.5
    monkeypatch.setenv("CRAWLER_MIN_INTERVAL_SECONDS", "abc")
    assert min_interval_seconds() == 1.0


# --- 7. covers ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_default_cover_is_escaped_svg(client, db, sample_novel):
    sample_novel.title_vi = 'Truyện <script>alert(1)</script> & "x"'
    await db.commit()
    response = await client.get(f"/covers/default/{sample_novel.id}.svg")
    assert response.status_code == 200 and response.headers["content-type"].startswith("image/svg+xml")
    assert "<script" not in response.text and "&lt;script&gt;" in response.text
    assert (await client.get("/covers/default/99999.svg")).status_code == 404


@pytest.mark.asyncio
async def test_fix_covers_uses_source_then_default(db, sample_novel, monkeypatch):
    from sqlalchemy import select
    from app.models import Novel
    from scripts import fix_covers
    other = Novel(title="万神主宰", source_url="https://www.piaotia.com/html/15/15662/index.html")
    db.add(other)
    await db.commit()
    other_id, sample_id = other.id, sample_novel.id

    class FakeCrawler:
        async def get_novel_info(self, url):
            if "15662" in url:
                return {"cover_url": "https://www.piaotia.com/files/article/image/15/15662/15662s.jpg"}
            raise ValueError("HTTP 404")
    monkeypatch.setattr("app.crawler.get_crawler", lambda url: FakeCrawler())
    args = fix_covers.argparse.Namespace(apply=False, offline=False, retry_defaults=False)
    await fix_covers.run(args)
    db.expire_all()
    assert (await db.scalar(select(Novel.cover_url).where(Novel.id == other_id))) is None  # dry run
    args.apply = True
    await fix_covers.run(args)
    db.expire_all()
    covers = dict((await db.execute(select(Novel.id, Novel.cover_url))).all())
    assert covers[other_id].endswith("15662s.jpg")
    assert covers[sample_id] == f"/covers/default/{sample_id}.svg"


def test_real_library_lines():
    """Short lines taken from the stored library: every ad goes, every story line stays."""
    data = json.loads((FIXTURES / "real_lines.json").read_text(encoding="utf-8"))
    missed = [line for line in data["ads"] if clean_content(f"前文。\n\n{line}\n\n后文。").text != "前文。\n\n后文。"]
    assert missed == []
    *story, appended = data["story"]
    assert [line for line in story if clean_content(line).text != line] == []
    assert clean_content(appended).text == "我救了一只狐狸，惹了一身骚！惟愿诸君引以为戒！"


def test_silence_dashes_and_scene_breaks_are_story_not_debris():
    from app.crawler.cleaner import clean_content
    text = "他沉默了。\n\n......\n\n...\n\n——\n\n*******\n\n他走了。"
    result = clean_content(text)
    assert result.text == "他沉默了。\n\n......\n\n...\n\n——\n\n*******\n\n他走了。"
    assert not result.removed
    debris = clean_content("正文。\n\n~~~\n\n&lt;/a&gt;\n\n下一句。")
    assert debris.text == "正文。\n\n下一句。"


def test_page_prompt_glued_to_the_last_sentence_marks_the_chapter_cut():
    from app.crawler.cleaner import clean_content, has_continue_hint
    cut = clean_content("第一段。\n\n他转身离去。本章未完，请点击下一页继续")
    assert cut.truncated and cut.text.endswith("他转身离去。") and "本章未完" not in cut.text
    middle = clean_content("第一段。他走了。本章未完，请点击下一页继续\n\n第二页的内容。")
    assert not middle.truncated and "本章未完" not in middle.text and middle.text.endswith("第二页的内容。")
    assert has_continue_hint("他走了。本章未完，请点击下一页继续") and not has_continue_hint("他走了。")


@pytest.mark.parametrize("line", ["！", "？？？", "“？！”"])
def test_wordless_reaction_lines_are_kept(line):
    assert clean_content(f"正文一。\n\n{line}\n\n正文二。").text == f"正文一。\n\n{line}\n\n正文二。"

import hashlib

import pytest

from app import config
from app.chapter_text import is_ad_line, strip_ad_lines, strip_leading_title
from app.crawler.piaotia import PiaotiaCrawler
from app.maintenance import clean_chapter_text
from app.models import Chapter, Novel


def test_share_lines_are_ads_but_story_lines_are_not():
    for line in ("分享到Facebook脸书", "分享到 Twitter推特", "Facebook脸书", "Chia sẻ lên Facebook"):
        assert is_ad_line(line), line
    for line in ("他分享到的消息让所有人沉默了。", "Anh chia sẻ lên Facebook một tin khiến cả phòng im lặng, rồi bỏ đi.", ""):
        assert not is_ad_line(line), line
    assert strip_ad_lines("甲\n\n分享到Facebook脸书\n\n乙") == "甲\n\n乙"


def test_leading_title_is_removed_only_when_it_matches():
    body = "Chương 1: Khởi đầu\n\nĐoạn một.\n\nĐoạn hai."
    assert strip_leading_title(body, "Chương 1: Khởi đầu") == "Đoạn một.\n\nĐoạn hai."
    assert strip_leading_title("## **Chương 1: Khởi đầu**\n\nĐoạn một.", "Chương 1: Khởi đầu") == "Đoạn một."
    assert strip_leading_title("Đoạn một.\n\nĐoạn hai.", "Chương 1: Khởi đầu") == "Đoạn một.\n\nĐoạn hai."
    assert strip_leading_title("Chương 1: Khởi đầu", "Chương 1: Khởi đầu") == "Chương 1: Khởi đầu"  # never empty a chapter
    assert strip_leading_title("Đoạn một.", "") == "Đoạn một."


@pytest.mark.asyncio
async def test_reader_shows_the_title_once(client, sample_novel, db):
    from sqlalchemy import select
    chapter = (await db.scalars(select(Chapter).where(Chapter.novel_id == sample_novel.id, Chapter.chapter_index == 1))).one()
    chapter.content_vi = "Chương 1\n\nNội dung tiếng Việt\n\nChia sẻ lên Facebook"
    await db.commit()
    page = await client.get(f"/truyen/truyen-thu-{sample_novel.id}/chuong-1")
    assert page.status_code == 200
    assert page.text.count("Nội dung tiếng Việt") == 1
    assert 'class="reading-paragraph">Chương 1<' not in page.text
    assert "Chia sẻ lên Facebook" not in page.text


@pytest.mark.asyncio
async def test_translator_keeps_the_title_out_of_the_body(monkeypatch):
    from app.translator.deepseek import Completion, DeepSeekTranslator
    translator = DeepSeekTranslator(api_key="k", model="m")

    async def fake(self, messages, **kwargs):
        return Completion("# Chương 7: Gặp gỡ\n\nĐoạn một.", "m", "req", 10, 8, "stop")
    monkeypatch.setattr(DeepSeekTranslator, "_call_api", fake)
    result = await translator.translate_chapter("第七章", "原文。")
    assert result["title_vi"] == "Chương 7: Gặp gỡ" and result["content_vi"] == "Đoạn một."


@pytest.mark.asyncio
async def test_crawler_drops_the_share_line():
    crawler = PiaotiaCrawler()

    async def fetch(url):
        return '<html><h1>第一章</h1><div id="content">甲乙丙。<br>分享到Facebook脸书<br>丁戊己。</div></html>'
    crawler.fetch_html = fetch
    result = await crawler.get_chapter_content("https://www.piaotia.com/html/1/1/1.html")
    assert "分享" not in result["content"] and "丁戊己" in result["content"]


@pytest.mark.asyncio
async def test_clean_chapters_dry_run_then_apply(db, sample_novel):
    from sqlalchemy import select
    chapter = (await db.scalars(select(Chapter).where(Chapter.novel_id == sample_novel.id, Chapter.chapter_index == 1))).one()
    chapter.content_raw = "原文一\n\n分享到Facebook脸书"
    chapter.content_vi = "Chương 1\n\nNội dung\n\nChia sẻ lên Facebook"
    await db.commit()
    report = await clean_chapter_text(db, apply=False)
    await db.refresh(chapter)
    assert report["raw_changed"] == 1 and report["vi_changed"] == 1 and "分享" in chapter.content_raw
    await clean_chapter_text(db, apply=True)
    await db.refresh(chapter)
    assert chapter.content_raw == "原文一" and chapter.content_vi == "Nội dung"
    assert chapter.raw_hash == hashlib.sha256("原文一".encode()).hexdigest()
    again = await clean_chapter_text(db, apply=True)
    assert again["raw_changed"] == 0 and again["vi_changed"] == 0


def test_price_estimates_match_the_current_price_list():
    assert config.DEEPSEEK_INPUT_USD_PER_MILLION == 0.30 and config.DEEPSEEK_OUTPUT_USD_PER_MILLION == 1.20

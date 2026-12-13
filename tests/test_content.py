"""Batch 4: accent-free search, Vietnamese titles (dry run), legal pages, sitemaps, genre filters."""
import argparse
import re

import pytest
from sqlalchemy import select, text

from app import catalog, config, legal, titles
from app.database import backfill_search_text
from app.hanviet import Readings
from app.models import Chapter, Novel
from app.textfold import fold_text, search_text
from app.translator import deepseek

pytestmark = pytest.mark.asyncio


async def add(db, title, **fields):
    novel = Novel(title=title, source_url=f"https://www.piaotia.com/html/5/{abs(hash(title + str(fields))) % 10**7}/index.html", **fields)
    db.add(novel)
    await db.commit()
    return novel


# --- search without accents ---------------------------------------------------------------------

def test_fold_text():
    assert fold_text("Phàm Nhân Tu Tiên") == "pham nhan tu tien"
    assert fold_text("  ĐẠO   Hữu ") == "dao huu"
    assert fold_text(None) == ""
    assert search_text("Đấu Phá", "斗破", "天蚕土豆") == "dau pha | 斗破 | 天蚕土豆"


@pytest.mark.parametrize("query", ["pham nhan", "PHAM NHAN", "phàm nhân", "Phạm Nhân", "tu tien", "vong ngu", "ngữ"])
async def test_search_finds_vietnamese_titles_without_accents(client, db, query):
    await add(db, "凡人修仙传", title_vi="Phàm Nhân Tu Tiên", author="忘语 Vong Ngữ")
    await add(db, "无关", title_vi="Chuyện Khác")
    page = (await client.get("/tim-kiem", params={"q": query})).text
    assert "Phàm Nhân Tu Tiên" in page and "Chuyện Khác" not in page


async def test_search_still_escapes_wildcards(client, db):
    await add(db, "百分", title_vi="Hết 100% Sức")
    await add(db, "其他", title_vi="Hết 1000 Sức")
    page = (await client.get("/tim-kiem", params={"q": "100%"})).text
    assert "Hết 100% Sức" in page and "Hết 1000 Sức" not in page


async def test_search_text_is_kept_in_step_and_backfilled(db):
    novel = await add(db, "斗破", title_vi="Đấu Phá")
    await db.refresh(novel)
    assert novel.search_text == "dau pha | 斗破"
    novel.title_vi = "Đấu Phá Thương Khung"
    await db.commit()
    await db.refresh(novel)
    assert novel.search_text.startswith("dau pha thuong khung")
    await db.execute(text("UPDATE novels SET search_text = NULL"))
    await db.commit()
    await backfill_search_text()
    await db.refresh(novel)
    assert novel.search_text.startswith("dau pha thuong khung")


# --- Vietnamese titles --------------------------------------------------------------------------------

def test_hanviet_reads_only_what_it_knows(tmp_path):
    path = tmp_path / "Unihan_Readings.txt"
    path.write_text("# comment\nU+51E1\tkVietnamese\tphàm\nU+4EBA\tkVietnamese\tnhân\nU+4FEE\tkVietnamese\ttu\nU+4ED9\tkVietnamese\ttiên\n"
                    "U+4F20\tkMandarin\tchuán\n", encoding="utf-8")
    readings = Readings.from_unihan(path)
    assert readings.read("凡人修仙") == "Phàm Nhân Tu Tiên"
    assert readings.read("凡人传") is None  # 传 unknown: no guessing
    assert readings.read("") is None and Readings().read("凡人") is None


def test_needs_vietnamese():
    class N:  # noqa: D401
        def __init__(self, title, title_vi): self.title, self.title_vi = title, title_vi
    assert titles.needs_vietnamese(N("凡人", "凡人")) and titles.needs_vietnamese(N("凡人", None))
    assert titles.needs_vietnamese(N("凡人", "凡人 Tu Tiên")) and not titles.needs_vietnamese(N("凡人", "Phàm Nhân"))


@pytest.mark.parametrize("reply,expected", [
    ('{"title_vi": "Phàm Nhân Tu Tiên", "description_vi": "Một thiếu niên nghèo."}', ("Phàm Nhân Tu Tiên", "Một thiếu niên nghèo.")),
    ('```json\n{"title_vi": "Đấu Phá", "description_vi": ""}\n```', ("Đấu Phá", "")),
    ('{"title_vi": "Đấu Phá", "description_vi": "Có chữ 斗 lẫn vào"}', ("Đấu Phá", "")),
    ('{"title_vi": "斗破", "description_vi": "x"}', None), ('{"title_vi": "<b>x</b>"}', None),
    ('{"title_vi": ""}', None), ("not json", None), ('{"title_vi": "' + "a" * 120 + '"}', None)])
def test_parse_reply_checks_the_model_output(reply, expected):
    assert titles.parse_reply(reply) == expected


async def test_candidates_cost_and_prompt(db):
    await add(db, "待译", description="简介", author="某人")
    await add(db, "已译", title_vi="Đã Dịch")
    chosen = await titles.candidates(db)
    assert [n.title for n in chosen] == ["待译"]
    assert titles.estimate_cost_usd(0) == 0 and 0 < titles.estimate_cost_usd(153) < 1
    messages = titles.build_messages(chosen[0], "Đãi Dịch")
    assert "Đãi Dịch" in messages[1]["content"] and "简介" in messages[1]["content"]


async def test_candidates_skip_novels_taken_down_for_rights(db):
    # Paid title translation must not spend money on a story hidden or limited for copyright.
    await add(db, "公开")
    hidden = await add(db, "已下架")
    hidden.visibility = "hidden"
    info = await add(db, "仅简介")
    info.visibility = "info"
    await db.commit()
    assert [n.title for n in await titles.candidates(db)] == ["公开"]


async def test_vietnamize_script_stages_and_spending_cap(db, monkeypatch, capsys):
    from scripts import vietnamize
    novel = await add(db, "凡人修仙传", description="一个故事")
    calls = []

    async def fake(self, messages, temperature=0.2):
        calls.append(messages)
        return deepseek.Completion('{"title_vi": "Phàm Nhân Tu Tiên", "description_vi": "Một câu chuyện."}', "m", "id", 700, 100, "stop")
    monkeypatch.setattr(deepseek.DeepSeekTranslator, "complete", fake)

    def args(**extra):
        return argparse.Namespace(**{"preview": False, "apply": False, "limit": 20, "max_cost_usd": 0.5, "unihan": None, **extra})

    assert await vietnamize.main(args()) == 0 and calls == []                       # listing costs nothing
    assert await vietnamize.main(args(preview=True)) == 0 and len(calls) == 1       # preview asks the model...
    await db.refresh(novel)
    assert novel.title_vi is None                                                    # ...and writes nothing
    assert await vietnamize.main(args(apply=True, max_cost_usd=0.0)) == 3 and len(calls) == 1  # cap refuses before calling
    assert await vietnamize.main(args(apply=True)) == 0 and len(calls) == 2
    await db.refresh(novel)
    assert novel.title_vi == "Phàm Nhân Tu Tiên" and novel.description_vi == "Một câu chuyện."
    assert "chi phí thực" in capsys.readouterr().out
    assert await vietnamize.main(args(apply=True)) == 0 and len(calls) == 2         # nothing left to do


async def test_renamed_novel_keeps_its_old_address(client, db):
    novel = await add(db, "凡人修仙传")
    old = f"/truyen/truyen-{novel.id}"
    novel.title_vi, novel.description_vi = "Phàm Nhân Tu Tiên", "Một thiếu niên nghèo bước vào con đường tu tiên."
    await db.commit()
    moved = await client.get(old)
    assert moved.status_code in (301, 308) and moved.headers["location"] == f"/truyen/pham-nhan-tu-tien-{novel.id}"
    page = (await client.get(f"/truyen/pham-nhan-tu-tien-{novel.id}")).text
    assert "Một thiếu niên nghèo bước vào" in page


# --- legal pages ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("slug", legal.ORDER)
async def test_legal_pages_render_and_are_linked(client, slug):
    page = await client.get(f"/{slug}")
    assert page.status_code == 200 and legal.PAGES[slug][0] in page.text and "{site}" not in page.text and "{email}" not in page.text
    assert f'href="/{slug}"' in (await client.get("/")).text


async def test_contact_email_comes_from_configuration(client, monkeypatch):
    assert "chưa được cấu hình" in (await client.get("/lien-he")).text
    monkeypatch.setattr(config, "CONTACT_EMAIL", "hello@example.org")
    assert "hello@example.org" in (await client.get("/dmca")).text


async def test_legal_routes_do_not_shadow_other_pages(client):
    for path in ("/robots.txt", "/sitemap.xml", "/tu-truyen", "/offline", "/the-loai", "/bang-xep-hang", "/manifest.webmanifest"):
        assert (await client.get(path)).status_code == 200, path
    assert (await client.get("/khong-co-trang-nay")).status_code == 404


# --- sitemap ----------------------------------------------------------------------------------------------------

async def test_sitemap_is_never_an_empty_shell(client, monkeypatch):
    monkeypatch.setattr(config, "SITE_URL", "https://tim-truyen.win")
    index = await client.get("/sitemap.xml")
    assert index.headers["content-type"].startswith("application/xml")
    assert "<loc>https://tim-truyen.win/sitemap/pages.xml</loc>" in index.text
    pages = await client.get("/sitemap/pages.xml")
    locs = re.findall(r"<loc>([^<]+)</loc>", pages.text)
    assert "https://tim-truyen.win/" in locs and "https://tim-truyen.win/dmca" in locs
    assert all(loc.startswith("https://tim-truyen.win") for loc in locs)
    assert "Sitemap: https://tim-truyen.win/sitemap.xml" in (await client.get("/robots.txt")).text


async def test_sitemaps_and_robots_answer_head_requests(client):
    for path in ("/sitemap.xml", "/sitemap/pages.xml", "/sitemap/novels.xml", "/robots.txt"):
        response = await client.head(path)
        assert response.status_code == 200, path


async def test_sitemap_lists_only_translated_novels(client, sample_novel, db, monkeypatch):
    monkeypatch.setattr(config, "SITE_URL", "https://tim-truyen.win")
    await add(db, "未译")
    novels = (await client.get("/sitemap/novels.xml")).text
    assert f"/truyen/truyen-thu-{sample_novel.id}<" in novels and novels.count("<url>") == 1
    chapters = (await client.get(f"/sitemap/novel/{sample_novel.id}.xml")).text
    assert chapters.count("<url>") == 1 and "chuong-1<" in chapters  # chapter 2 is untranslated


# --- genre filters -------------------------------------------------------------------------------------------------

async def test_genre_filters_and_sorts(client, db):
    a = await add(db, "甲", title_vi="Giáp", category="huyen-huyen", source_status="ongoing", translated_chapters=5, view_count=1)
    b = await add(db, "乙", title_vi="Ất", category="huyen-huyen", source_status="completed", translated_chapters=0, view_count=9)
    await add(db, "丙", title_vi="Bính", category="do-thi", source_status="ongoing")
    everything = (await client.get("/the-loai/huyen-huyen")).text
    assert everything.index("Ất") < everything.index("Giáp") and "Bính" not in everything   # most read first
    done = (await client.get("/the-loai/huyen-huyen?status=completed")).text
    assert "Ất" in done and "Giáp" not in done
    translated = (await client.get("/the-loai/huyen-huyen?translated=1")).text
    assert "Giáp" in translated and "Ất" not in translated
    by_chapters = (await client.get("/the-loai/huyen-huyen?sort=nhieu-chuong-dich")).text
    assert by_chapters.index("Giáp") < by_chapters.index("Ất")
    assert (await client.get("/the-loai/huyen-huyen?status=bogus&sort=bogus")).status_code == 200

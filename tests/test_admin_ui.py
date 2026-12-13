"""Admin console pages: render, totals and the guard rails around spending."""
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from app import config
from app.models import Chapter, Novel

ADMIN_TEMPLATES = Path(__file__).resolve().parents[1] / "app" / "templates" / "admin"


async def _novels(db, *counts):
    rows = [Novel(title=f"书{i}", title_vi=f"Truyện {i}", source_url=f"https://www.piaotia.com/html/9/{i}/index.html",
                  total_chapters=3, translated_chapters=0, request_count=count) for i, count in enumerate(counts)]
    db.add_all(rows)
    await db.commit()
    return rows


@pytest.mark.asyncio
async def test_overview_sums_reader_requests(admin_client, db):
    # The old dashboard summed inside a Jinja loop, so this always showed 0.
    await _novels(db, 1, 1, None)
    page = BeautifulSoup((await admin_client.get("/admin")).text, "html.parser")
    assert page.select_one("[data-total-requests]").get_text(strip=True) == "2"


@pytest.mark.asyncio
async def test_model_label_follows_config(admin_client, monkeypatch):
    monkeypatch.setattr(config, "DEEPSEEK_MODEL", "deepseek-test-model")
    page = BeautifulSoup((await admin_client.get("/admin")).text, "html.parser")
    assert page.select_one("[data-model-label]").get_text(strip=True) == "deepseek-test-model"


@pytest.mark.asyncio
async def test_overview_shows_todays_token_use(admin_client, db):
    from app.auth import utcnow
    from app.translator.job_models import DailyTokenBudget
    db.add(DailyTokenBudget(day=utcnow().date().isoformat(), reserved_tokens=12345))
    await db.commit()
    assert "12.345" in (await admin_client.get("/admin")).text


@pytest.mark.asyncio
async def test_every_admin_page_renders(admin_client, sample_novel):
    for path in ("/admin", "/admin/library", f"/admin/batch?ids={sample_novel.id},x", "/admin/sync",
                 f"/admin/novel/{sample_novel.id}?thu=5", "/admin/proposals", "/admin/comments",
                 "/admin/data-check", "/admin/ban-quyen"):
        response = await admin_client.get(path)
        assert response.status_code == 200, path
        assert "data-admin-logout" in response.text
        assert 'href="/static/css/admin.css?v=' in response.text


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/admin/data-check", "/admin/ban-quyen"])
async def test_data_check_and_rights_pages_sit_in_the_new_frame(admin_client, path):
    page = BeautifulSoup((await admin_client.get(path)).text, "html.parser")
    current = page.select_one('.a-side a[aria-current="page"]')
    assert current is not None and current["href"] == path
    assert page.select_one(f'.a-mhead a[href="{path}"]') is not None
    assert len(page.find_all("h1")) == 1


@pytest.mark.asyncio
async def test_new_pages_need_admin(client):
    for path in ("/admin/library", "/admin/batch", "/admin/sync"):
        assert (await client.get(path)).status_code in (303, 401)


@pytest.mark.asyncio
async def test_batch_page_preselects_from_library(admin_client, sample_novel):
    page = BeautifulSoup((await admin_client.get(f"/admin/batch?ids={sample_novel.id}")).text, "html.parser")
    assert page.select_one(f'input.pick[value="{sample_novel.id}"]').has_attr("checked")


@pytest.mark.asyncio
async def test_library_lists_novels_with_escaped_titles(admin_client, db):
    db.add(Novel(title="<b>书</b>", title_vi="<script>x</script>", source_url="https://www.piaotia.com/html/9/9/index.html",
                 total_chapters=1))
    await db.commit()
    text = (await admin_client.get("/admin/library")).text
    assert "<script>x</script>" not in text and "&lt;script&gt;x&lt;/script&gt;" in text


@pytest.mark.asyncio
async def test_translate_page_counts_and_chapter_tokens(admin_client, db, sample_novel):
    from app.translator.job_models import TranslationUsage
    chapter = (await db.execute(Chapter.__table__.select().where(Chapter.chapter_index == 1))).first()
    db.add(TranslationUsage(chapter_id=chapter.id, request_id="r1", model="m", prompt_version="v",
                            prompt_tokens=1000, completion_tokens=234, estimated_usd=0.5))
    await db.commit()
    page = BeautifulSoup((await admin_client.get(f"/admin/novel/{sample_novel.id}")).text, "html.parser")
    assert "1.234" in page.get_text()
    assert page.select_one('[data-chfilter="completed"] .n').get_text() == "1"
    assert page.select_one('[data-chfilter="pending"] .n').get_text() == "1"


@pytest.mark.asyncio
async def test_retranslate_errors_only_queues_failed_chapters(admin_client, sample_novel, monkeypatch):
    from app.translator import translation_manager
    seen = {}

    async def fake_start(**kwargs):
        seen.update(kwargs)
        return {"status": "empty", "message": "x"}

    monkeypatch.setattr(translation_manager, "start_translation", fake_start)
    assert (await admin_client.post(f"/api/novels/{sample_novel.id}/translate-errors")).status_code == 200
    assert seen["errors_only"] is True


def test_admin_templates_never_turn_on_auto_translate_or_write_html():
    for template in ADMIN_TEMPLATES.glob("*.html"):
        source = template.read_text(encoding="utf-8")
        assert "auto_translate:" not in source and '"auto_translate"' not in source, template.name
        assert "innerHTML" not in source and "insertAdjacentHTML" not in source, template.name
        assert "onclick=" not in source and "onsubmit=" not in source, template.name
        assert "| tojson" not in source and "|tojson" not in source, template.name


def test_spending_actions_ask_first():
    for name in ("admin_novel_translate.html", "admin_batch.html"):
        source = (ADMIN_TEMPLATES / name).read_text(encoding="utf-8")
        assert 'role="alertdialog"' in source and "Dịch và trả phí" in source

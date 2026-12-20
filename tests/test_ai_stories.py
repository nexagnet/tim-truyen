"""Stories from the NIE writing engine: loaded as finished text, never crawled or translated."""
import pytest
from sqlalchemy import select

from app import ai_stories
from app.models import Chapter, Novel

pytestmark = pytest.mark.asyncio


def chapter(number, **over):
    base = {"number": number, "title": f"Chương {number}: Khởi đầu", "content": f"Nội dung chương {number}.\n\nĐoạn hai.",
            "summary": "tóm tắt", "word_count": 1500, "needs_review": False}
    base.update(over)
    return base


def export(chapters=None, **novel):
    return {"format": "nie-web-export/1", "ai_generated": True, "ai_note": "AI",
            "novel": {"external_id": "abc-123", "slug": "thu", "title": "Kiếm Đạo Thử", "author": "NIE",
                      "genre": "tien_hiep", "genre_name": "tiên hiệp", "description": "Một câu chuyện thử.",
                      "language": "vi", "chapter_count": 3, **novel},
            "chapters": chapters if chapters is not None else [chapter(1), chapter(2), chapter(3)]}


@pytest.fixture(autouse=True)
def no_outside_calls(monkeypatch):
    from app.translator.deepseek import DeepSeekTranslator

    async def boom(*args, **kwargs):
        raise AssertionError("loading an AI story must never call the translator")

    monkeypatch.setattr(DeepSeekTranslator, "_call_api", boom)
    monkeypatch.setattr(DeepSeekTranslator, "translate_chapter", boom)


async def test_route_needs_admin(client):
    assert (await client.post("/api/admin/ai-stories/import", json=export())).status_code == 401


async def test_import_publishes_chapters_and_the_reader_can_open_them(admin_client, db):
    response = await admin_client.post("/api/admin/ai-stories/import", json=export())
    assert response.status_code == 200
    result = response.json()
    assert (result["created"], result["added"], result["held"], result["invalid"]) == (True, 3, 0, [])
    novel = await db.get(Novel, result["novel_id"])
    assert (novel.source_name, novel.source_url, novel.rights_status) == ("nie", "nie://abc-123", "original")
    assert (novel.visibility, novel.category, novel.translated_chapters, novel.total_chapters) == ("public", "vo-hiep", 3, 3)
    listing = await admin_client.get("/truyen-ai")
    assert "Kiếm Đạo Thử" in listing.text
    page = await admin_client.get(f"/novel/{novel.id}", follow_redirects=True)
    assert page.status_code == 200 and "Kiếm Đạo Thử" in page.text
    reader = await admin_client.get(f"/novel/{novel.id}/chapter/2", follow_redirects=True)
    assert reader.status_code == 200 and "Nội dung chương 2." in reader.text


async def test_loading_again_updates_instead_of_duplicating(admin_client, db):
    first = (await admin_client.post("/api/admin/ai-stories/import", json=export())).json()
    again = (await admin_client.post("/api/admin/ai-stories/import", json=export())).json()
    assert (again["created"], again["added"], again["updated"], again["unchanged"]) == (False, 0, 0, 3)
    assert again["novel_id"] == first["novel_id"]
    longer = export([chapter(1), chapter(2, content="Bản viết lại."), chapter(3), chapter(4)], chapter_count=4)
    third = (await admin_client.post("/api/admin/ai-stories/import", json=longer)).json()
    assert (third["added"], third["updated"], third["unchanged"]) == (1, 1, 2)
    assert len((await db.execute(select(Novel).where(Novel.source_name == "nie"))).scalars().all()) == 1
    novel = await db.get(Novel, first["novel_id"])
    await db.refresh(novel)
    assert (novel.translated_chapters, novel.total_chapters) == (4, 4)


async def test_chapters_needing_review_are_not_published(admin_client, db):
    data = export([chapter(1), chapter(2, needs_review=True), {k: v for k, v in chapter(3).items() if k != "needs_review"}])
    result = (await admin_client.post("/api/admin/ai-stories/import", json=data)).json()
    assert (result["added"], result["held"]) == (1, 2)
    rows = (await db.execute(select(Chapter.chapter_index).where(Chapter.novel_id == result["novel_id"]))).scalars().all()
    assert rows == [1]
    # A chapter already published stays published when the later export flags it.
    await admin_client.post("/api/admin/ai-stories/import", json=export([chapter(1, needs_review=True)]))
    row = await db.scalar(select(Chapter).where(Chapter.novel_id == result["novel_id"], Chapter.chapter_index == 1))
    assert row.status == "completed" and row.content_vi.startswith("Nội dung chương 1")


async def test_bad_input_is_refused_or_reported(admin_client):
    post = lambda body: admin_client.post("/api/admin/ai-stories/import", json=body)  # noqa: E731
    assert (await post({**export(), "format": "other/1"})).status_code == 400
    assert (await post({**export(), "ai_generated": False})).status_code == 400
    assert (await post(export(external_id="../x"))).status_code == 400
    assert (await post(export(title="  "))).status_code == 400
    assert (await post({"format": "nie-web-export/1"})).status_code == 422
    result = (await post(export([chapter(1), chapter(1), chapter(0), chapter(5, content=" "), "x", chapter(6)]))).json()
    assert (result["added"], [e["index"] for e in result["invalid"]]) == (2, [1, 2, 3, 4])


async def test_unknown_genre_goes_to_other(admin_client, db):
    result = (await admin_client.post("/api/admin/ai-stories/import", json=export(genre="lạ"))).json()
    assert (await db.get(Novel, result["novel_id"])).category == "khac"


async def test_ai_stories_are_never_crawled_or_translated(admin_client, db, sample_novel, monkeypatch):
    from app.crawler.auto_updater import auto_updater
    from app.translator.batch_manager import batch_manager
    from app.translator.worker import translation_manager

    novel_id = (await admin_client.post("/api/admin/ai-stories/import", json=export())).json()["novel_id"]
    result = await auto_updater.sync_single_novel(novel_id)
    assert result["status"] == "skipped"
    with pytest.raises(ValueError):
        await translation_manager.start_translation(novel_id, retranslate_completed=True)
    assert (await batch_manager.start_batch(novel_ids=[novel_id]))["status"] == "empty"


async def test_parse_is_pure():
    assert ai_stories.parse(export())["external_id"] == "abc-123"

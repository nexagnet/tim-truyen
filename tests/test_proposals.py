"""Radar proposals: validated on the way in, reviewed by a person, and never translated."""
import json

import pytest
from sqlalchemy import func, select

from app import proposals
from app.models import Chapter, Novel, NovelProposal

pytestmark = pytest.mark.asyncio

URL = "https://www.piaotia.com/bookinfo/1/1234.html"


def row(**over):
    base = {"source_url": URL, "title_zh": "斗破苍穹", "title_vi": "Đấu Phá Thương Khung",
            "author": "天蚕土豆", "blurb": "少年的故事", "source_name": "piaotia",
            "evidence": {"video": "https://www.youtube.com/watch?v=abc", "score": 0.93}}
    base.update(over)
    return base


@pytest.fixture(autouse=True)
def no_translation(monkeypatch):
    """Any path into DeepSeek during these tests is a bug."""
    from app.translator.deepseek import DeepSeekTranslator

    async def boom(*args, **kwargs):
        raise AssertionError("proposals must never call the translator")

    monkeypatch.setattr(DeepSeekTranslator, "_call_api", boom)
    monkeypatch.setattr(DeepSeekTranslator, "translate_chapter", boom)


async def test_proposal_routes_need_admin(client):
    assert (await client.get("/api/admin/proposals")).status_code == 401
    assert (await client.post("/api/admin/proposals/import", json={"rows": [row()]})).status_code == 401
    assert (await client.post("/api/admin/proposals/1/approve")).status_code == 401
    assert (await client.post("/api/admin/proposals/1/import")).status_code == 401
    assert (await client.get("/admin/proposals")).status_code in (303, 401)


async def test_import_validates_and_dedupes(admin_client, db, sample_novel):
    rows = [row(), row(), row(source_url="http://www.piaotia.com/bookinfo/1/2.html"),
            row(source_url="https://evil.example/book/1.html"), row(source_url="https://127.0.0.1/x"),
            row(source_url="https://www.piaotia.com/a/b.html", title_zh=""), "nope",
            row(source_url=sample_novel.source_url)]
    response = await admin_client.post("/api/admin/proposals/import", json={"rows": rows})
    assert response.status_code == 200
    data = response.json()
    assert (data["added"], data["existing"], data["in_library"]) == (1, 1, 1)
    assert [e["index"] for e in data["invalid"]] == [2, 3, 4, 5, 6]
    again = (await admin_client.post("/api/admin/proposals/import", json={"rows": [row()]})).json()
    assert (again["added"], again["existing"]) == (0, 1)


async def test_import_rejects_oversize_and_unknown_fields(admin_client):
    assert (await admin_client.post("/api/admin/proposals/import", json={"rows": [row()] * 101})).status_code == 422
    assert (await admin_client.post("/api/admin/proposals/import", json={"rows": [], "x": 1})).status_code == 422


async def test_review_then_import_catalog_without_translating(admin_client, db, monkeypatch):
    await admin_client.post("/api/admin/proposals/import", json={"rows": [row()]})
    item = (await admin_client.get("/api/admin/proposals?status=proposed")).json()["items"][0]
    assert item["evidence"]["score"] == 0.93

    blocked = await admin_client.post(f"/api/admin/proposals/{item['id']}/import")
    assert blocked.status_code == 409                       # chưa duyệt thì không nạp

    class FakeCrawler:
        async def get_novel_info(self, url):
            return {"title": "斗破苍穹", "author": "天蚕土豆", "description": "简介", "cover_url": None,
                    "catalog_url": url, "source_name": "piaotia"}

        async def get_chapter_list(self, url):
            return [{"index": 1, "title": "第一章", "url": url.replace(".html", "/1.html")}]

    from app.routes import admin as admin_routes
    monkeypatch.setattr(admin_routes, "get_crawler", lambda url: FakeCrawler())
    assert (await admin_client.post(f"/api/admin/proposals/{item['id']}/approve", json={"note": "ok"})).json()["status"] == "approved"
    done = await admin_client.post(f"/api/admin/proposals/{item['id']}/import")
    assert done.status_code == 200, done.text
    assert done.json()["proposal"]["status"] == "imported"
    db.expire_all()
    novel = await db.scalar(select(Novel).where(Novel.source_url == URL))
    assert novel is not None and novel.translated_chapters == 0
    done_chapters = await db.scalar(select(func.count()).select_from(Chapter).where(
        Chapter.novel_id == novel.id, Chapter.content_vi.is_not(None)))
    assert done_chapters == 0                                # không chương nào được dịch


async def test_rejected_proposal_stays_rejected(admin_client):
    await admin_client.post("/api/admin/proposals/import", json={"rows": [row()]})
    pid = (await admin_client.get("/api/admin/proposals")).json()["items"][0]["id"]
    assert (await admin_client.post(f"/api/admin/proposals/{pid}/reject")).json()["status"] == "rejected"
    again = (await admin_client.post("/api/admin/proposals/import", json={"rows": [row()]})).json()
    assert again["added"] == 0 and again["existing"] == 1
    assert (await admin_client.get("/api/admin/proposals?status=bogus")).status_code == 400
    assert (await admin_client.post("/api/admin/proposals/999/approve")).status_code == 404


async def test_review_page_renders_for_admin(admin_client):
    page = await admin_client.get("/admin/proposals")
    assert page.status_code == 200 and "innerHTML" not in page.text


async def test_catalog_row_exposes_translation_state(sample_novel):
    line = proposals.catalog_row(sample_novel, "https://example.org/")
    assert line["url"] == sample_novel.source_url and line["translated_chapters"] == 1
    assert line["web_url"] == f"https://example.org/truyen/truyen-thu-{sample_novel.id}"
    assert proposals.catalog_row(sample_novel)["web_url"] == ""


async def test_export_excerpts_reads_opening_chapters_of_public_novels(tmp_path, sample_novel, db):
    from scripts import export_excerpts
    out = tmp_path / "ex.jsonl"
    assert await export_excerpts.export(out, chars=4) == 1
    [line] = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert line == {"url": sample_novel.source_url, "text": "原文\n原"}
    sample_novel.visibility = "info"
    await db.commit()
    assert await export_excerpts.export(out) == 0          # taken down: no text leaves the library


async def test_export_catalog_and_import_scripts(tmp_path, sample_novel, db):
    from scripts import export_catalog, import_proposals
    out = tmp_path / "catalog.jsonl"
    assert await export_catalog.export(out, "https://example.org") == 1
    [line] = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert line["title_zh"] == "测试小说" and line["web_path"].endswith(f"-{sample_novel.id}")

    src = tmp_path / "p.jsonl"
    src.write_text(json.dumps(row(), ensure_ascii=False) + "\n\n" + json.dumps(row(source_url="https://x.test/1")) + "\n", encoding="utf-8")
    result = await import_proposals.run(src)
    assert result["added"] == 1 and len(result["invalid"]) == 1
    db.expire_all()
    assert (await db.scalar(select(NovelProposal.status))) == "proposed"

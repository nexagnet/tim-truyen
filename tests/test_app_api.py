"""JSON API of the Android app: same copyright rules as the pages, plain-text chapters."""
import pytest

from app.models import Chapter, Novel

pytestmark = pytest.mark.asyncio


async def add_novel(db, title, visibility="public", **kwargs):
    novel = Novel(title=title, title_vi=title, source_url=f"https://www.piaotia.com/html/{title}/index.html",
                  visibility=visibility, **kwargs)
    db.add(novel)
    await db.commit()
    return novel


async def test_meta_lists_genres_and_orderings(client):
    body = (await client.get("/api/app/v1/meta")).json()
    assert body["genres"][0] == {"slug": "huyen-huyen", "name": "Huyền huyễn"}
    assert {item["key"] for item in body["boards"]["viet"]} >= {"doc-nhieu", "7-ngay"}


async def test_novel_list_hides_removed_works(client, db):
    await add_novel(db, "Hien", category="huyen-huyen", view_count=5)
    await add_novel(db, "An", visibility="hidden", category="huyen-huyen")
    for url in ("/api/app/v1/novels", "/api/app/v1/novels?genre=huyen-huyen", "/api/app/v1/novels?q=An",
                "/api/app/v1/novels?board=viet&sort=doc-nhieu", "/api/app/v1/home"):
        text = (await client.get(url)).text
        assert "Hien" in text or "q=An" in url or "home" in url
        assert '"An"' not in text, url


async def test_list_filters_and_paging(client, db):
    await add_novel(db, "A1", category="do-thi", translated_chapters=3)
    await add_novel(db, "B1", category="vo-hiep")
    body = (await client.get("/api/app/v1/novels?genre=do-thi")).json()
    assert [item["title"] for item in body["items"]] == ["A1"] and body["total"] == 1
    assert (await client.get("/api/app/v1/novels?translated=1")).json()["total"] == 1
    assert (await client.get("/api/app/v1/novels?q=b1")).json()["items"][0]["title"] == "B1"


async def test_chapter_comes_as_plain_paragraphs_with_neighbours(client, sample_novel, db):
    db.add(Chapter(novel_id=sample_novel.id, chapter_index=3, chapter_title_raw="第三章", chapter_title_vi="Chương 3",
                   url="https://www.piaotia.com/html/1/1/3.html", content_vi="Dòng một\n\nDòng hai <b>x</b>", status="completed"))
    await db.commit()
    body = (await client.get(f"/api/app/v1/novels/{sample_novel.id}/chapters/1")).json()
    assert body["translated"] and body["paragraphs"] == ["Nội dung tiếng Việt"]
    assert body["previous"] is None and body["next"] == {"index": 3, "title": "Chương 3"}  # skips untranslated chapter 2
    later = (await client.get(f"/api/app/v1/novels/{sample_novel.id}/chapters/3")).json()
    assert later["paragraphs"] == ["Dòng một", "Dòng hai <b>x</b>"]  # text, not markup: the app never renders HTML
    untranslated = (await client.get(f"/api/app/v1/novels/{sample_novel.id}/chapters/2")).json()
    assert untranslated["translated"] is False and untranslated["paragraphs"] == []


async def test_chapter_list_pages(client, sample_novel):
    body = (await client.get(f"/api/app/v1/novels/{sample_novel.id}/chapters")).json()
    assert body["total"] == 2
    assert body["items"] == [{"index": 1, "title": "Chương 1", "translated": True},
                             {"index": 2, "title": "第二章", "translated": False}]


async def test_removed_and_info_only_works_serve_no_text(client, db):
    hidden = await add_novel(db, "Hidden", visibility="hidden")
    info = await add_novel(db, "Info", visibility="info")
    db.add(Chapter(novel_id=info.id, chapter_index=1, chapter_title_raw="x", url="https://www.piaotia.com/1", content_vi="BÍ MẬT", status="completed"))
    await db.commit()
    for path in (f"/api/app/v1/novels/{hidden.id}", f"/api/app/v1/novels/{hidden.id}/chapters",
                 f"/api/app/v1/novels/{hidden.id}/chapters/1", f"/api/app/v1/novels/{info.id}/chapters/1",
                 f"/api/app/v1/novels/{info.id}/chapters"):
        response = await client.get(path)
        assert response.status_code == 410 and "BÍ MẬT" not in response.text, path
    detail = await client.get(f"/api/app/v1/novels/{info.id}")
    assert detail.status_code == 200 and detail.json()["info_only"] is True


async def test_unknown_novel_is_404(client):
    assert (await client.get("/api/app/v1/novels/999")).status_code == 404

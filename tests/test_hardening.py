"""Batch 1 hardening: admin password check, usernames, sync bounds, body limit, comments, small UI bugs."""
import json

import pytest
from bs4 import BeautifulSoup
from sqlalchemy import select, text

from app import config, userdata
from app.auth import verify_password
from app.body_limit import MAX_BODY_BYTES
from app.crawler.piaotia import PiaotiaCrawler
from app.database import engine, migrate_comments
from app.models import Comment, Novel
from app.urls import novel_path

pytestmark = pytest.mark.asyncio

TEST_PASSWORD = "test-only-admin-password"


# --- 1. admin password ---------------------------------------------------------

async def test_stored_hash_is_not_a_password():
    stored = config.ADMIN_PASSWORD_HASH
    assert verify_password(TEST_PASSWORD, stored)
    assert not verify_password(stored, stored)
    assert not verify_password("", stored)
    assert not verify_password("anything", "plain-text-secret")
    assert not verify_password("plain-text-secret", "plain-text-secret")


async def test_admin_login_rejects_the_hash_itself(client):
    token = (await client.get("/api/auth/csrf")).json()["csrf_token"]
    response = await client.post("/admin/login", data={
        "username": "testadmin", "password": config.ADMIN_PASSWORD_HASH, "csrf_token": token})
    assert response.status_code == 401


# --- 2. usernames ---------------------------------------------------------------

@pytest.mark.parametrize("name", ["a b c", "tên_dài", "abc!", "ａｂｃｄ", "ab​c", "x-y-z", "ab", "a" * 51])
async def test_register_rejects_odd_usernames(client, name):
    response = await client.post("/api/user/register", json={"username": name, "password": "Password123!"})
    assert response.status_code in (400, 422), name


async def test_register_accepts_plain_usernames(client):
    for name in ["Doc_Gia_01", "abc", "___"]:
        response = await client.post("/api/user/register", json={"username": name, "password": "Password123!"})
        assert response.status_code == 200, name
        await client.post("/api/user/logout")


async def test_register_and_login_are_rate_limited(client):
    codes = [(await client.post("/api/user/login", json={"username": "ghost", "password": "wrong-pass"})).status_code
             for _ in range(12)]
    assert codes[:10] == [401] * 10 and codes[10] == 429
    app_limiter = client._transport.app.state.rate_limiter
    app_limiter.clear()
    codes = [(await client.post("/api/user/register", json={"username": f"user_{i}", "password": "Password123!"})).status_code
             for i in range(7)]
    assert codes[:5] == [200] * 5 and 429 in codes[5:]


# --- 3. bounded sync data -------------------------------------------------------

def test_sanitize_bounds_everything():
    raw = {
        "favorites": [{"id": i, "title": "x" * 5000, "savedAt": f"2026-01-{i % 28 + 1:02d}"} for i in range(1, 400)]
                     + [{"id": [1]}, {"id": True}, {"id": -3}, "junk", {"id": 7, "blob": {"nested": 1}}],
        "reading_history": {str(i): {"chapter_index": i} for i in range(1, 900)} | {"bad": {"chapter_index": 1}, "5": {"chapter_index": "x"}},
        "preferences": {f"k{i}": "v" * 1000 for i in range(100)} | {"obj": {"a": 1}},
    }
    clean = userdata.sanitize(raw)
    assert len(clean["favorites"]) <= userdata.MAX_FAVORITES
    assert all(isinstance(f["id"], int) and f["id"] > 0 and "blob" not in f for f in clean["favorites"])
    assert len(clean["reading_history"]) <= userdata.MAX_HISTORY
    assert "bad" not in clean["reading_history"]
    assert len(clean["preferences"]) <= userdata.MAX_PREFERENCES
    assert all(len(v) <= userdata.MAX_STRING_CHARS for v in clean["preferences"].values())
    assert "obj" not in clean["preferences"]
    assert len(json.dumps(clean).encode()) <= userdata.MAX_USER_DATA_BYTES


def test_sanitize_tolerates_garbage():
    for junk in (None, [], "text", 5, {"favorites": "x", "reading_history": [], "preferences": 3}):
        assert userdata.sanitize(junk) == {"favorites": [], "reading_history": {}, "preferences": {}}


def test_merge_keeps_newest_and_furthest():
    stored = {"favorites": [{"id": 1, "savedAt": "2026-02-01"}], "reading_history": {"1": {"chapter_index": 9}}}
    merged = userdata.merge(stored, {"favorites": [{"id": 1, "savedAt": "2026-01-01", "title": "old"}, {"id": 2}],
                                     "reading_history": {"1": {"chapter_index": 3}}, "preferences": {"theme": "dark"}})
    assert {f["id"] for f in merged["favorites"]} == {1, 2}
    assert "title" not in next(f for f in merged["favorites"] if f["id"] == 1)
    assert merged["reading_history"]["1"]["chapter_index"] == 9
    assert merged["preferences"] == {"theme": "dark"}


async def test_sync_endpoint_caps_a_flood(client):
    assert (await client.post("/api/user/register", json={"username": "flooder", "password": "Password123!"})).status_code == 200
    payload = {"data": {"favorites": [{"id": i, "savedAt": f"2026-01-01T00:{i % 60:02d}"} for i in range(1, 1400)]}}
    assert len(json.dumps(payload)) < MAX_BODY_BYTES
    response = await client.post("/api/user/sync", json=payload)
    assert response.status_code == 200
    assert len(response.json()["data"]["favorites"]) == userdata.MAX_FAVORITES


# --- 4. body limit counts real bytes --------------------------------------------

async def _chunks(size, step=8192):
    sent = 0
    while sent < size:
        piece = min(step, size - sent)
        yield b"x" * piece
        sent += piece


async def test_chunked_body_over_limit_is_refused(client):
    response = await client.post("/api/user/login", content=_chunks(MAX_BODY_BYTES * 3),
                                 headers={"Content-Type": "application/json"})
    assert response.status_code == 413


async def test_declared_oversize_body_is_refused(client):
    response = await client.post("/api/user/login", content=b"x" * (MAX_BODY_BYTES + 1),
                                 headers={"Content-Type": "application/json"})
    assert response.status_code == 413


async def test_small_chunked_body_still_works(client):
    async def body():
        yield b'{"username": "nobody",'
        yield b' "password": "wrong-password"}'
    response = await client.post("/api/user/login", content=body(), headers={"Content-Type": "application/json"})
    assert response.status_code == 401


# --- 5. comments ----------------------------------------------------------------

def comments_url(novel):
    return f"/api/novels/{novel.id}/comments"


async def test_comment_honeypot_stores_nothing(client, sample_novel, db):
    response = await client.post(comments_url(sample_novel), json={"content": "buy now", "website": "http://spam"})
    assert response.status_code == 200
    assert (await db.scalars(select(Comment))).all() == []


async def test_comment_rate_limit_and_duplicates(client, sample_novel):
    first = await client.post(comments_url(sample_novel), json={"content": "hay lắm"})
    assert first.status_code == 200
    assert (await client.post(comments_url(sample_novel), json={"content": "hay lắm"})).status_code == 409
    assert (await client.post(comments_url(sample_novel), json={"content": "chương hai"})).status_code == 200
    # Three attempts a minute, the refused duplicate included.
    blocked = await client.post(comments_url(sample_novel), json={"content": "chương ba"})
    assert blocked.status_code == 429 and "Retry-After" in blocked.headers


async def test_comment_links_and_reserved_names(client, sample_novel):
    spam = await client.post(comments_url(sample_novel), json={"content": "xem http://a.com và www.b.com"})
    assert spam.status_code == 400
    one = await client.post(comments_url(sample_novel), json={"content": "nguồn: https://example.org/x"})
    assert one.status_code == 200
    for name in ["Admin", "Quản Trị Viên", "ad min", "𝐀𝐝𝐦𝐢𝐧", "testadmin"]:
        client._transport.app.state.rate_limiter.clear()
        response = await client.post(comments_url(sample_novel), json={"content": f"tên {name}", "user_name": name})
        assert response.status_code == 400, name


async def test_comment_text_is_cleaned(client, sample_novel):
    response = await client.post(comments_url(sample_novel), json={
        "content": "xin‮ chào​", "user_name": "  Đạo ​ Hữu  "})
    assert response.status_code == 200
    body = response.json()
    assert body["content"] == "xin chào" and body["user_name"] == "Đạo Hữu"


async def test_signed_in_reader_cannot_post_under_another_name(client, sample_novel):
    await client.post("/api/user/register", json={"username": "that_su", "password": "Password123!", "display_name": "Thật Sự"})
    response = await client.post(comments_url(sample_novel), json={"content": "xin chào", "user_name": "Người Khác"})
    assert response.status_code == 200 and response.json()["user_name"] == "Thật Sự"


async def test_hidden_comments_are_not_served(client, sample_novel, db):
    db.add_all([Comment(novel_id=sample_novel.id, user_name="A", content="hiện"),
                Comment(novel_id=sample_novel.id, user_name="B", content="ẩn", hidden=True)])
    await db.commit()
    listed = (await client.get(comments_url(sample_novel))).json()
    assert [c["content"] for c in listed] == ["hiện"]
    page = await client.get(f"/truyen/truyen-thu-{sample_novel.id}")
    assert "hiện" in page.text and ">ẩn<" not in page.text and "ẩn</p>" not in page.text
    hidden_id = (await db.scalar(select(Comment.id).where(Comment.hidden.is_(True))))
    assert (await client.post(f"/api/comments/{hidden_id}/like")).status_code == 404


async def test_admin_moderation(admin_client, sample_novel, db):
    comment = Comment(novel_id=sample_novel.id, user_name="Spammer", content="rác")
    db.add(comment)
    await db.commit()
    assert (await admin_client.get("/admin/comments")).status_code == 200
    visible = (await admin_client.get("/api/admin/comments?state=visible")).json()["items"]
    assert [c["content"] for c in visible] == ["rác"]

    assert (await admin_client.post(f"/api/admin/comments/{comment.id}/hide")).status_code == 200
    assert (await admin_client.get(comments_url(sample_novel))).json() == []
    assert len((await admin_client.get("/api/admin/comments?state=hidden")).json()["items"]) == 1
    assert (await admin_client.post(f"/api/admin/comments/{comment.id}/unhide")).status_code == 200
    assert len((await admin_client.get(comments_url(sample_novel))).json()) == 1
    assert (await admin_client.delete(f"/api/admin/comments/{comment.id}")).status_code == 200
    assert (await admin_client.delete(f"/api/admin/comments/{comment.id}")).status_code == 404
    assert (await admin_client.get("/api/admin/comments?state=all")).json()["items"] == []


@pytest.mark.parametrize("method,path", [
    ("get", "/api/admin/comments"), ("post", "/api/admin/comments/1/hide"),
    ("post", "/api/admin/comments/1/unhide"), ("delete", "/api/admin/comments/1")])
async def test_anonymous_cannot_moderate(client, method, path):
    assert (await client.request(method, path)).status_code == 401


async def test_comment_columns_are_added_to_an_old_table():
    async with engine.begin() as connection:
        await connection.execute(text("DROP TABLE comments"))
        await connection.execute(text("CREATE TABLE comments (id INTEGER PRIMARY KEY, novel_id INTEGER, content TEXT)"))
        await connection.execute(text("INSERT INTO comments (novel_id, content) VALUES (1, 'old')"))
        await migrate_comments(connection)
        await migrate_comments(connection)  # idempotent
        row = (await connection.execute(text("SELECT hidden, actor_key FROM comments"))).one()
    assert not row.hidden and row.actor_key is None


# --- 6. small bugs --------------------------------------------------------------

async def test_first_page_has_no_page_zero_link(client, db):
    from app.models import Chapter
    novel = Novel(title="长篇", title_vi="Truyện dài", source_url="https://www.piaotia.com/html/9/9/index.html",
                  total_chapters=250, translated_chapters=0)
    db.add(novel)
    await db.flush()
    db.add_all(Chapter(novel_id=novel.id, chapter_index=i, chapter_title_raw=f"第{i}章",
                       url=f"https://www.piaotia.com/html/9/9/{i}.html") for i in range(1, 251))
    await db.commit()
    first = (await client.get(f"/truyen/truyen-dai-{novel.id}")).text
    assert "page=0" not in first and "page=2" in first
    last = (await client.get(f"/truyen/truyen-dai-{novel.id}?page=3")).text
    assert "page=4" not in last and "page=2" in last


async def test_download_button_needs_translated_chapters(client, sample_novel, db):
    untranslated = Novel(title="未译", title_vi="Chưa dịch", source_url="https://www.piaotia.com/html/8/8/index.html",
                         total_chapters=5, translated_chapters=0)
    db.add(untranslated)
    await db.commit()
    assert 'data-novel-action="download"' in (await client.get(f"/truyen/truyen-thu-{sample_novel.id}")).text
    assert 'data-novel-action="download"' not in (await client.get(f"/truyen/chua-dich-{untranslated.id}")).text
    # The home page features only stories a reader can open now.
    home = (await client.get("/")).text
    assert novel_path(sample_novel) in home and novel_path(untranslated) not in home


async def test_author_comes_from_the_novels_own_cell(monkeypatch):
    html = '''<h1>测试小说</h1><table><tr><td>
        <table><tr><td>书名：测试小说</td><td>作者：真作者</td></tr></table>
        <table><tr><td>相关推荐</td><td>作者：别人</td></tr></table></td></tr></table>'''
    soup = BeautifulSoup(html, "html.parser")
    assert PiaotiaCrawler._author(soup) == "真作者"
    swapped = BeautifulSoup('<td><b>相关</b><td>作者：别人</td></td>', "html.parser")
    assert PiaotiaCrawler._author(swapped) == "别人"

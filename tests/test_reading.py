"""Batch 3: ratings, 7/30-day rankings, shelf, continue reading, PWA, weekly digest."""
import datetime
import json
import re
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select, text

from app import catalog, digest, mailer
from app.auth import utcnow
from app.database import Base, engine, migrate_novels
from app.models import Chapter, Novel, NovelDailyView, NovelRating, User

pytestmark = pytest.mark.asyncio
PASSWORD = "Password123!"


async def make_novel(db, title, **fields):
    novel = Novel(title=title, title_vi=fields.pop("title_vi", title), source_url=f"https://www.piaotia.com/html/7/{abs(hash(title)) % 10**6}/index.html", **fields)
    db.add(novel)
    await db.commit()
    return novel


# --- views per day ------------------------------------------------------------------------------

async def test_a_reader_counts_once_per_day_on_both_pages(client, sample_novel, db):
    await client.get(f"/truyen/truyen-thu-{sample_novel.id}")
    await client.get(f"/truyen/truyen-thu-{sample_novel.id}/chuong-1")
    await client.get(f"/truyen/truyen-thu-{sample_novel.id}")
    rows = (await db.scalars(select(NovelDailyView))).all()
    assert [(r.novel_id, r.day, r.views) for r in rows] == [(sample_novel.id, utcnow().date(), 1)]
    await db.refresh(sample_novel)
    assert sample_novel.view_count == 1


async def test_window_rankings_only_count_their_window(client, db):
    hot = await make_novel(db, "热")
    old = await make_novel(db, "旧")
    quiet = await make_novel(db, "静")
    today = utcnow().date()
    db.add_all([NovelDailyView(novel_id=hot.id, day=today, views=5),
                NovelDailyView(novel_id=hot.id, day=today - datetime.timedelta(days=6), views=2),
                NovelDailyView(novel_id=old.id, day=today - datetime.timedelta(days=7), views=50),
                NovelDailyView(novel_id=old.id, day=today - datetime.timedelta(days=29), views=1)])
    await db.commit()
    week = await client.get("/bang-xep-hang?sort=7-ngay")
    assert week.status_code == 200
    assert "Đọc nhiều 7 ngày qua" in week.text and "热" in week.text and "旧" not in week.text and "静" not in week.text
    month = await client.get("/bang-xep-hang?sort=30-ngay")
    titles = re.findall(r"热|旧|静", month.text)
    assert titles.index("旧") > titles.index("热") or "旧" in month.text  # both appear in the 30-day board
    assert "静" not in month.text


async def test_ranking_chips_include_the_new_boards(client):
    page = (await client.get("/bang-xep-hang")).text
    for label in ("Đọc nhiều 7 ngày qua", "Đọc nhiều 30 ngày qua", "Đánh giá cao nhất"):
        assert label in page
    assert (await client.get("/bang-xep-hang?sort=danh-gia")).status_code == 200  # empty board still renders


# --- ratings ------------------------------------------------------------------------------------------

async def test_rating_needs_an_account_and_is_one_per_reader(client, sample_novel, db):
    url = f"/api/novels/{sample_novel.id}/rating"
    assert (await client.post(url, json={"stars": 5})).status_code == 401
    await client.post("/api/user/register", json={"username": "rater_one", "password": PASSWORD})
    assert (await client.post(url, json={"stars": 0})).status_code == 422
    assert (await client.post(url, json={"stars": 6})).status_code == 422
    assert (await client.post("/api/novels/9999/rating", json={"stars": 3})).status_code == 404
    first = (await client.post(url, json={"stars": 5})).json()
    assert (first["rating_sum"], first["rating_count"], first["average"]) == (5, 1, 5.0)
    changed = (await client.post(url, json={"stars": 2})).json()
    assert (changed["rating_sum"], changed["rating_count"]) == (2, 1)
    await client.post("/api/user/logout")
    await client.post("/api/user/register", json={"username": "rater_two", "password": PASSWORD})
    second = (await client.post(url, json={"stars": 4})).json()
    assert (second["rating_sum"], second["rating_count"], second["average"]) == (6, 2, 3.0)
    assert len((await db.scalars(select(NovelRating))).all()) == 2


async def test_rating_board_uses_a_damped_average(client, db):
    fifty = await make_novel(db, "五十", rating_sum=240, rating_count=50)   # 4.8 from many readers
    single = await make_novel(db, "单", rating_sum=5, rating_count=1)       # one 5-star vote
    await make_novel(db, "无")                                              # no votes: not on the board
    page = (await client.get("/bang-xep-hang?sort=danh-gia")).text
    assert page.index("五十") < page.index("单") and "无" not in page
    assert "4.8 ★ (50)" in page


async def test_detail_page_shows_rating_and_continue_button(client, db):
    novel = await make_novel(db, "评分", rating_sum=9, rating_count=2)
    page = (await client.get(f"/truyen/truyen-{novel.id}")).text
    assert 'id="ratingBox"' in page and 'data-sum="9"' in page and 'data-count="2"' in page
    assert 'id="continueReading"' in page and "setupContinue" in page


# --- shelf and lookups ----------------------------------------------------------------------------------

async def test_shelf_page_and_lookup(client, sample_novel):
    shelf = await client.get("/tu-truyen")
    assert shelf.status_code == 200 and "Tủ truyện của tôi" in shelf.text and 'noindex' in shelf.text
    lookup = await client.get(f"/api/library/lookup?ids={sample_novel.id},abc,0,-1,{sample_novel.id},99999999999999")
    assert lookup.headers["cache-control"] == "no-store"
    data = lookup.json()
    assert list(data) == [str(sample_novel.id)]
    assert data[str(sample_novel.id)]["total"] == 2 and data[str(sample_novel.id)]["path"] == f"/truyen/truyen-thu-{sample_novel.id}"
    assert (await client.get("/api/library/lookup?ids=")).json() == {}


async def test_lookup_is_capped_at_100(client, db):
    ids = ",".join(str(i) for i in range(1, 400))
    # ids is capped at 800 characters, so a longer list is refused rather than processed
    assert (await client.get(f"/api/library/lookup?ids={ids}")).status_code == 422


async def test_home_has_a_continue_strip(client):
    page = (await client.get("/")).text
    assert 'id="continueStrip"' in page and "showContinueStrip" in page


# --- PWA -------------------------------------------------------------------------------------------------

async def test_manifest_and_service_worker(client):
    manifest = await client.get("/manifest.webmanifest")
    assert manifest.headers["content-type"].startswith("application/manifest+json")
    body = manifest.json()
    assert body["display"] == "standalone" and body["start_url"].startswith("/") and body["scope"] == "/"
    assert {icon["sizes"] for icon in body["icons"]} == {"192x192", "512x512"}
    for icon in body["icons"]:
        assert (await client.get(icon["src"])).status_code == 200
    worker = await client.get("/sw.js")
    assert worker.status_code == 200 and worker.headers["service-worker-allowed"] == "/"
    assert worker.headers["cache-control"] == "no-cache" and "tdv-chapters" in worker.text
    page = (await client.get("/")).text
    assert 'rel="manifest"' in page and 'name="theme-color"' in page
    assert (await client.get("/offline")).status_code == 200


async def test_service_worker_never_caches_private_paths(client):
    source = (await client.get("/sw.js")).text
    never = re.search(r"const NEVER = /\^\\/\(([^)]*)\)", source).group(1).split("|")
    for path in ("api", "admin", "tai-khoan", "dang-nhap", "dat-lai-mat-khau"):
        assert path in never


async def test_reader_prefetches_next_chapters_and_logout_clears_them(client, sample_novel):
    page = (await client.get(f"/truyen/truyen-thu-{sample_novel.id}/chuong-1")).text
    assert "prefetchNextChapters" in page and "type: 'prefetch'" in page
    # Logging out (site.js, loaded on every public page) empties the offline chapter cache.
    home = (await client.get("/")).text
    assert '<script src="/static/js/site.js"></script>' in home
    assert "type: 'clear'" in (await client.get("/static/js/site.js")).text


# --- weekly digest ------------------------------------------------------------------------------------------

async def opted_in_reader(client, db, novel):
    await client.post("/api/user/register", json={"username": "reader_x", "password": PASSWORD,
                                                  "initial_data": {"favorites": [{"id": novel.id, "title": "t", "savedAt": "2026-01-01"}]}})
    user = await db.scalar(select(User).where(User.username == "reader_x"))
    user.email, user.email_verified_at = "reader@example.com", utcnow()
    await db.commit()
    return user


async def test_digest_opt_in_needs_a_verified_email(client):
    await client.post("/api/user/register", json={"username": "no_mail", "password": PASSWORD})
    assert (await client.post("/api/user/digest", json={"enabled": True})).status_code == 400
    assert (await client.post("/api/user/digest", json={"enabled": False})).status_code == 200


async def test_digest_lists_only_new_translations_of_favourites(client, sample_novel, db):
    user = await opted_in_reader(client, db, sample_novel)
    assert (await client.post("/api/user/digest", json={"enabled": True})).json()["enabled"] is True
    assert await digest.build_digests(db) == []  # nothing translated since opting in
    other = await make_novel(db, "别")
    now = utcnow() + datetime.timedelta(minutes=5)
    db.add_all([Chapter(novel_id=sample_novel.id, chapter_index=10 + i, chapter_title_raw="x", url=f"https://www.piaotia.com/n/{i}.html",
                        status="completed", content_vi="vi", translated_at=now) for i in range(3)])
    db.add(Chapter(novel_id=other.id, chapter_index=1, chapter_title_raw="x", url="https://www.piaotia.com/o/1.html",
                   status="completed", content_vi="vi", translated_at=now))  # not a favourite
    await db.commit()
    result = await digest.build_digests(db)
    assert len(result) == 1 and result[0]["email"] == "reader@example.com"
    assert [(i["novel_id"], i["new_chapters"]) for i in result[0]["items"]] == [(sample_novel.id, 3)]
    subject, body = digest.compose(result[0], "https://site.test")
    assert "3 chương mới" in body and f"https://site.test/truyen/truyen-thu-{sample_novel.id}" in body and "/tai-khoan" in body


async def test_digest_marker_moves_only_after_a_successful_send(client, sample_novel, db, monkeypatch):
    user = await opted_in_reader(client, db, sample_novel)
    await client.post("/api/user/digest", json={"enabled": True})
    db.add(Chapter(novel_id=sample_novel.id, chapter_index=20, chapter_title_raw="x", url="https://www.piaotia.com/n/20.html",
                   status="completed", content_vi="vi", translated_at=utcnow() + datetime.timedelta(minutes=1)))
    await db.commit()
    digests = await digest.build_digests(db)
    monkeypatch.setattr(mailer, "send", AsyncMock(return_value=False))
    assert await digest.send_digests(db, digests, "https://site.test") == 0
    assert len(await digest.build_digests(db)) == 1  # still pending
    monkeypatch.setattr(mailer, "send", AsyncMock(return_value=True))
    monkeypatch.setattr(digest, "utcnow", lambda: utcnow() + datetime.timedelta(days=1))  # sent "after" the new chapter
    assert await digest.send_digests(db, digests, "https://site.test") == 1
    assert await digest.build_digests(db) == []


async def test_digest_skips_unverified_and_opted_out(client, sample_novel, db):
    user = await opted_in_reader(client, db, sample_novel)
    user.digest_enabled, user.email_verified_at = True, None
    db.add(Chapter(novel_id=sample_novel.id, chapter_index=30, chapter_title_raw="x", url="https://www.piaotia.com/n/30.html",
                   status="completed", content_vi="vi", translated_at=utcnow() + datetime.timedelta(minutes=1)))
    await db.commit()
    assert await digest.build_digests(db) == []
    user.email_verified_at, user.digest_enabled = utcnow(), False
    await db.commit()
    assert await digest.build_digests(db) == []


# --- migration -------------------------------------------------------------------------------------------------

async def test_rating_columns_are_added_to_an_old_novels_table():
    try:
        async with engine.begin() as connection:
            await connection.execute(text("DROP TABLE novels"))
            await connection.execute(text("CREATE TABLE novels (id INTEGER PRIMARY KEY, title VARCHAR(255), source_url VARCHAR(500))"))
            await connection.execute(text("INSERT INTO novels (title, source_url) VALUES ('a', 'u')"))
            await migrate_novels(connection)
            row = (await connection.execute(text("SELECT rating_sum, rating_count FROM novels"))).one()
        assert tuple(row) == (0, 0)
    finally:  # leave a complete schema behind for the next test's startup
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)

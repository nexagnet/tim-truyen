"""Trang quản trị tìm truyện qua video: chỉ admin vào được, chốt video, bật trang, xử lý link bị báo, hàng đợi."""
import json

import httpx
import pytest
from sqlalchemy import select

from app.lookup import store
from app.lookup.models import (
    LookupRequest, ReaderChoice, SolutionCandidate, VideoSolution, VnLink, VnSite,
)
from app.main import app

pytestmark = pytest.mark.asyncio

YT = "dQw4w9WgXcQ"


async def _seed(db):
    first = await store.upsert_work(db, work_key="w1", title_hv="Kiếm Lai", title_zh="剑来", author_hv="Phong Hỏa Hí Chư Hầu")
    second = await store.upsert_work(db, work_key="w2", title_hv="Kiếm Đạo Độc Tôn")
    await store.add_name(db, first.id, "hv_title", "Kiếm Lai")
    await store.add_name(db, second.id, "hv_title", "Kiếm Đạo Độc Tôn")
    solution = VideoSolution(platform="youtube", video_id=YT, url=f"https://www.youtube.com/watch?v={YT}",
                             status="candidates", title_seen="Review <b>truyện</b>", viral_score=3.0,
                             evidence=json.dumps({"reasons": ["Trùng tên nhân vật"]}))
    site = VnSite(host="truyen-b.vn", name="Truyện B", enabled=False)
    db.add_all([solution, site])
    await db.flush()
    db.add_all([SolutionCandidate(solution_id=solution.id, work_id=first.id, rank=1, reason="Trùng tên nhân vật"),
                SolutionCandidate(solution_id=solution.id, work_id=second.id, rank=2),
                ReaderChoice(solution_id=solution.id, work_id=first.id, voter_hash="v1"),
                ReaderChoice(solution_id=solution.id, work_id=None, voter_hash="v2")])
    link = VnLink(work_id=first.id, site_id=site.id, url="https://truyen-b.vn/kiem-lai", report_count=3)
    request = LookupRequest(platform="tiktok", video_id="7312345678901234567", url="https://www.tiktok.com/@/video/7312345678901234567",
                            status="failed", attempts=3, last_error="radar lỗi")
    db.add_all([link, request])
    await db.commit()
    return solution, first, second, site, link, request


async def test_lookup_admin_needs_login(client):
    assert (await client.get("/admin/tim-qua-video", follow_redirects=False)).status_code in (302, 303, 401, 403)
    for url in ("/api/admin/lookup/overview", "/api/admin/lookup/videos", "/api/admin/lookup/sites"):
        assert (await client.get(url)).status_code in (401, 403)
    assert (await client.post("/api/admin/lookup/videos/1/decide", json={"status": "not_found"})).status_code in (401, 403)


async def test_lookup_admin_writes_need_csrf(admin_client, db):
    solution, *_ = await _seed(db)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test", cookies=admin_client.cookies) as bare:
        response = await bare.post(f"/api/admin/lookup/videos/{solution.id}/decide", json={"status": "not_found"})
    assert response.status_code == 403
    sid = solution.id
    db.expire_all()
    assert (await db.get(VideoSolution, sid)).status == "candidates"


async def test_page_renders_without_inner_html(admin_client):
    page = await admin_client.get("/admin/tim-qua-video")
    assert page.status_code == 200
    assert "innerHTML" not in page.text and "Tìm truyện qua video" in page.text


async def test_overview_and_video_list(admin_client, db):
    solution, first, second, *_ = await _seed(db)
    overview = (await admin_client.get("/api/admin/lookup/overview")).json()
    assert overview["videos"]["candidates"] == 1 and overview["sites"] == {"enabled": 0, "pending": 1}
    assert overview["reported_links"] == 1 and overview["requests"]["failed"] == 1
    [item] = (await admin_client.get("/api/admin/lookup/videos?status=candidates")).json()["items"]
    assert item["title_seen"] == "Review <b>truyện</b>"            # stored as text; the page escapes it
    assert [c["id"] for c in item["candidates"]] == [first.id, second.id]
    assert item["candidates"][0]["votes"] == 1 and item["none_votes"] == 1
    assert item["evidence"]["reasons"] == ["Trùng tên nhân vật"]
    assert (await admin_client.get("/api/admin/lookup/videos?status=bogus")).status_code == 400


async def test_decide_solved_and_not_found(admin_client, db):
    solution, first, *_ = await _seed(db)
    url = f"/api/admin/lookup/videos/{solution.id}/decide"
    assert (await admin_client.post(url, json={"status": "solved"})).status_code == 400
    assert (await admin_client.post(url, json={"status": "solved", "work_id": 999})).status_code == 400
    assert (await admin_client.post(url, json={"status": "maybe"})).status_code == 422
    ok = await admin_client.post(url, json={"status": "solved", "work_id": first.id})
    assert ok.status_code == 200 and ok.json()["work_id"] == first.id
    sid, wid = solution.id, first.id
    db.expire_all()
    saved = await db.get(VideoSolution, sid)
    assert saved.status == "solved" and saved.source == "admin" and saved.work_id == wid
    gone = await admin_client.post(url, json={"status": "not_found", "work_id": wid})
    assert gone.json() == {"id": sid, "status": "not_found", "work_id": None}
    assert (await admin_client.post("/api/admin/lookup/videos/999/decide", json={"status": "not_found"})).status_code == 404


async def test_admin_answer_survives_radar_import(admin_client, db):
    from app.lookup import importer
    solution, first, second, *_ = await _seed(db)
    sid, wid = solution.id, first.id
    await admin_client.post(f"/api/admin/lookup/videos/{sid}/decide", json={"status": "solved", "work_id": wid})
    db.expire_all()  # phiên test còn giữ bản cũ; nạp thật luôn chạy trong phiên riêng
    row = {"platform": "youtube", "video_id": YT, "url": f"https://youtu.be/{YT}", "status": "solved", "confidence": 0.9,
           "candidates": [{"work_key": "w2", "title_hv": "Kiếm Đạo Độc Tôn"}]}
    result = await importer.import_lines(db, [json.dumps(row)], source="pre")
    assert result["skipped"] == 1, result
    db.expire_all()
    assert (await db.get(VideoSolution, sid)).work_id == wid


async def test_search_works_by_name(admin_client, db):
    await _seed(db)
    items = (await admin_client.get("/api/admin/lookup/works?q=kiem lai")).json()["items"]
    assert [w["title_hv"] for w in items] == ["Kiếm Lai"]
    assert (await admin_client.get("/api/admin/lookup/works?q=k")).json()["items"] == []
    assert (await admin_client.get("/api/admin/lookup/works?q=100%")).json()["items"] == []


async def test_enable_site_and_flags(admin_client, db):
    *_, site, _link, _request = await _seed(db)
    url = f"/api/admin/lookup/sites/{site.id}"
    data = (await admin_client.post(url, json={"enabled": True, "note": "  đã xem  "})).json()
    assert data["enabled"] is True and data["note"] == "đã xem" and data["approved_at"] and data["links"] == 1
    data = (await admin_client.post(url, json={"licensed": True, "ads_level": 1})).json()
    assert data["enabled"] is True and data["licensed"] is True and data["ads_level"] == 1
    assert (await admin_client.post(url, json={"ads_level": 5})).status_code == 422
    assert (await admin_client.post(url, json={"host": "x.vn"})).status_code == 422
    assert (await admin_client.post("/api/admin/lookup/sites/999", json={"enabled": True})).status_code == 404


async def test_reported_links_hide_and_restore(admin_client, db):
    *_, link, _request = await _seed(db)
    [item] = (await admin_client.get("/api/admin/lookup/links?reported=true")).json()["items"]
    assert item["id"] == link.id and item["reports"] == 3 and item["site_enabled"] is False
    url = f"/api/admin/lookup/links/{link.id}/status"
    assert (await admin_client.post(url, json={"status": "hidden"})).json()["status"] == "hidden"
    assert (await admin_client.get("/api/admin/lookup/links?reported=true")).json()["items"] == []
    assert (await admin_client.post(url, json={"status": "alive"})).json()["status"] == "alive"
    lid = link.id
    db.expire_all()
    restored = await db.get(VnLink, lid)
    assert restored.report_count == 0
    assert (await admin_client.post(url, json={"status": "dead"})).status_code == 422
    assert len((await admin_client.get("/api/admin/lookup/links?reported=false")).json()["items"]) == 1


async def test_failed_request_can_be_retried(admin_client, db):
    *_, request = await _seed(db)
    [item] = (await admin_client.get("/api/admin/lookup/requests")).json()["items"]
    assert item["status"] == "failed" and item["last_error"] == "radar lỗi"
    response = await admin_client.post(f"/api/admin/lookup/requests/{request.id}/retry")
    assert response.json()["status"] == "queued"
    db.expire_all()
    saved = (await db.execute(select(LookupRequest))).scalar_one()
    assert saved.attempts == 0 and saved.last_error is None
    assert (await admin_client.post("/api/admin/lookup/requests/999/retry")).status_code == 404


async def test_bridge_shows_in_system_status(admin_client):
    from app import links
    assert ("lookup_bridge", "Cầu nối tìm truyện (PC)") in links.SYSTEMS

"""API dán link video: tra, xếp hàng giải gấp, chọn ứng viên, báo link hỏng, xin báo khi xong."""
import datetime
import json

import httpx
import pytest
from sqlalchemy import select

from app.lookup import api, store
from app.lookup.models import (
    LookupRequest, ReaderChoice, SolutionCandidate, VideoSolution, VnLink, VnSite, utcnow,
)
from app.lookup.video_url import parse_video_url
from app.main import app
from app.models import SystemSetting, User

pytestmark = pytest.mark.asyncio

YT = "dQw4w9WgXcQ"
YT_URL = f"https://youtu.be/{YT}"
TT = "7312345678901234567"


async def _solved(db, video_id=YT, platform="youtube"):
    work = await store.upsert_work(db, work_key="w-tn", title_hv="Tiên Nghịch", title_zh="仙逆", author_hv="Nhĩ Căn")
    site = VnSite(host="truyen-a.vn", name="Truyện A", enabled=True)
    db.add(site)
    await db.flush()
    db.add(VnLink(work_id=work.id, site_id=site.id, url="https://truyen-a.vn/tien-nghich", chapters=2088,
                  state="full", kind="convert", last_ok_at=utcnow()))
    db.add(VideoSolution(platform=platform, video_id=video_id, url="u", status="solved", work_id=work.id,
                         confidence=0.96, evidence=json.dumps({"reasons": ["Mô tả video ghi tên truyện"]})))
    await db.commit()
    return work


async def _candidates(db):
    first = await store.upsert_work(db, work_key="w1", title_hv="Kiếm Lai")
    second = await store.upsert_work(db, work_key="w2", title_hv="Kiếm Đạo Độc Tôn")
    solution = VideoSolution(platform="youtube", video_id=YT, url="u", status="candidates")
    db.add(solution)
    await db.flush()
    db.add_all([SolutionCandidate(solution_id=solution.id, work_id=first.id, rank=1, reason="Trùng tên nhân vật"),
                SolutionCandidate(solution_id=solution.id, work_id=second.id, rank=2, reason="Tên gần giống")])
    await db.commit()
    return solution, first, second


async def test_solved_video_answers_at_once(client, db):
    await _solved(db)
    response = await client.post("/api/lookup", json={"url": f"https://www.youtube.com/shorts/{YT}"})
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "solved" and data["work"]["title_hv"] == "Tiên Nghịch"
    assert data["links"][0]["url"] == "https://truyen-a.vn/tien-nghich"
    assert data["reasons"] == ["Mô tả video ghi tên truyện"]
    assert data["video_url"] == f"https://www.youtube.com/watch?v={YT}"
    assert (await db.execute(select(LookupRequest))).scalars().all() == []


async def test_new_video_is_queued_once_and_status_reports_it(client, db):
    first = await client.post("/api/lookup", json={"url": YT_URL})
    second = await client.post("/api/lookup", json={"url": f"https://www.youtube.com/watch?v={YT}"})
    assert first.json()["status"] == second.json()["status"] == "queued"
    assert first.json()["bridge_online"] is False
    rows = (await db.execute(select(LookupRequest))).scalars().all()
    assert len(rows) == 1 and rows[0].url == f"https://www.youtube.com/watch?v={YT}"
    status = await client.get(f"/api/lookup/youtube/{YT}")
    assert status.status_code == 200 and status.json()["position"] == 1


async def test_bridge_online_follows_its_last_call(db):
    assert await api.bridge_online(db) is False
    db.add(SystemSetting(key=api.BRIDGE_KEY, value=utcnow().isoformat()))
    await db.commit()
    assert await api.bridge_online(db) is True
    later = utcnow() + datetime.timedelta(minutes=30)
    assert await api.bridge_online(db, now=later) is False


async def test_status_of_unknown_video_is_404_and_bad_ids_too(client):
    assert (await client.get(f"/api/lookup/youtube/{YT}")).status_code == 404
    assert (await client.get("/api/lookup/youtube/short")).status_code == 404
    assert (await client.get(f"/api/lookup/vimeo/{YT}")).status_code == 404
    assert (await client.get("/api/lookup/tiktok/s:ab")).status_code == 404


async def test_bad_link_is_400_with_reader_message(client):
    response = await client.post("/api/lookup", json={"url": "https://example.com/video"})
    assert response.status_code == 400
    assert "YouTube hoặc TikTok" in response.json()["detail"]


async def test_short_tiktok_link_uses_resolved_id(client, db):
    await _solved(db, video_id=TT, platform="tiktok")
    queued = await client.post("/api/lookup", json={"url": "https://vt.tiktok.com/ZSabc123/"})
    assert queued.json()["status"] == "queued"
    request = (await db.execute(select(LookupRequest))).scalar_one()
    request.resolved_video_id, request.status = TT, "done"
    await db.commit()
    solved = await client.post("/api/lookup", json={"url": "https://vt.tiktok.com/ZSabc123/"})
    assert solved.json()["status"] == "solved"
    status = await client.get("/api/lookup/tiktok/s:ZSabc123")
    assert status.json()["work"]["title_hv"] == "Tiên Nghịch"


async def test_failed_request_is_retried_after_a_while(client, db):
    await client.post("/api/lookup", json={"url": YT_URL})
    request = (await db.execute(select(LookupRequest))).scalar_one()
    request.status, request.updated_at = "failed", utcnow()
    await db.commit()
    assert (await client.post("/api/lookup", json={"url": YT_URL})).json()["status"] == "failed"
    request.updated_at = utcnow() - datetime.timedelta(hours=7)
    await db.commit()
    assert (await client.post("/api/lookup", json={"url": YT_URL})).json()["status"] == "queued"


async def test_lookup_is_rate_limited(client):
    app.state.rate_limiter.clear()
    codes = [(await client.post("/api/lookup", json={"url": YT_URL})).status_code for _ in range(21)]
    assert codes[:20] == [200] * 20 and codes[20] == 429


async def test_candidates_are_shown_and_choice_checked(client, db):
    _, first, second = await _candidates(db)
    data = (await client.post("/api/lookup", json={"url": YT_URL})).json()
    assert data["status"] == "candidates"
    assert [item["title_hv"] for item in data["candidates"]] == ["Kiếm Lai", "Kiếm Đạo Độc Tôn"]
    other = await store.upsert_work(db, work_key="w3", title_hv="Không liên quan")
    await db.commit()
    bad = await client.post(f"/api/lookup/youtube/{YT}/choose", json={"work_id": other.id})
    assert bad.status_code == 409
    good = await client.post(f"/api/lookup/youtube/{YT}/choose", json={"work_id": first.id})
    assert good.json() == {"counted": True, "decided": False, "status": "candidates"}
    again = await client.post(f"/api/lookup/youtube/{YT}/choose", json={"work_id": second.id})
    assert again.json()["counted"] is False


async def _users(db, count):
    users = [User(username=f"doc_gia_{index}", password_hash="x") for index in range(count)]
    db.add_all(users)
    await db.commit()
    return users


async def test_three_matching_votes_with_a_signed_in_reader_decide(db):
    solution, first, second = await _candidates(db)
    ref = parse_video_url(YT_URL)
    users = await _users(db, 1)
    assert (await api.choose(db, ref, first.id, voter_hash="a", user_id=None))["decided"] is False
    assert (await api.choose(db, ref, first.id, voter_hash="b", user_id=None))["decided"] is False
    result = await api.choose(db, ref, first.id, voter_hash="c", user_id=users[0].id)
    assert result["decided"] is True and result["status"] == "solved"
    await db.refresh(solution)
    assert solution.work_id == first.id and solution.source == "reader"
    with pytest.raises(api.ChoiceError):
        await api.choose(db, ref, first.id, voter_hash="d", user_id=None)


async def test_votes_without_a_signed_in_reader_or_with_dissent_do_not_decide(db):
    solution, first, second = await _candidates(db)
    ref = parse_video_url(YT_URL)
    users = await _users(db, 1)
    for voter in "abc":
        await api.choose(db, ref, first.id, voter_hash=voter, user_id=None)
    await db.refresh(solution)
    assert solution.status == "candidates"
    await api.choose(db, ref, second.id, voter_hash="d", user_id=None)
    await api.choose(db, ref, second.id, voter_hash="e", user_id=None)
    await api.choose(db, ref, first.id, voter_hash="f", user_id=users[0].id)
    await db.refresh(solution)
    assert solution.status == "candidates"
    assert len((await db.execute(select(ReaderChoice))).scalars().all()) == 6


async def test_three_none_votes_send_video_to_not_found(db):
    solution, _, _ = await _candidates(db)
    ref = parse_video_url(YT_URL)
    users = await _users(db, 1)
    for voter, user in (("a", None), ("b", None), ("c", users[0].id)):
        await api.choose(db, ref, None, voter_hash=voter, user_id=user)
    await db.refresh(solution)
    assert solution.status == "not_found" and solution.work_id is None


async def test_report_link_once_per_visitor(client, db):
    await _solved(db)
    link = (await db.execute(select(VnLink))).scalar_one()
    first = await client.post(f"/api/lookup-links/{link.id}/report")
    second = await client.post(f"/api/lookup-links/{link.id}/report")
    assert first.json()["new"] is True and second.json()["new"] is False
    await db.refresh(link)
    assert link.report_count == 1
    assert (await client.post("/api/lookup-links/999999/report")).status_code == 404


async def test_notify_needs_sign_in_and_an_open_request():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post(f"/api/lookup/youtube/{YT}/notify")).status_code == 401
        registered = await client.post("/api/user/register", json={"username": "nguoi_doc", "password": "Password123!"})
        assert registered.status_code == 200, registered.text
        assert (await client.post(f"/api/lookup/youtube/{YT}/notify")).status_code == 409
        await client.post("/api/lookup", json={"url": YT_URL})
        ok = await client.post(f"/api/lookup/youtube/{YT}/notify")
        assert ok.status_code == 200
        await client.post(f"/api/lookup/youtube/{YT}/notify")
    from app.database import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        request = (await db.execute(select(LookupRequest))).scalar_one()
        assert len(json.loads(request.notify_user_ids)) == 1


async def test_cross_site_post_is_refused(client):
    response = await client.post("/api/lookup", json={"url": YT_URL}, headers={"Origin": "https://evil.example"})
    assert response.status_code == 403

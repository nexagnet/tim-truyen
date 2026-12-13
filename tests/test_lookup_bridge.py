"""Cầu nối PC và bộ nạp kết quả radar: kiểm dữ liệu, lease, đáp án của người không bị ghi đè."""
import datetime
import json
import sys

import pytest
from sqlalchemy import select

from app.lookup import bridge, importer, store
from app.lookup.models import (
    LookupRequest, SolutionCandidate, VideoSolution, VnLink, VnSite, WorkName, utcnow,
)

pytestmark = pytest.mark.asyncio

YT = "dQw4w9WgXcQ"
TT = "7312345678901234567"


def row(**changes):
    data = {
        "platform": "youtube", "video_id": YT, "url": f"https://youtu.be/{YT}", "channel_id": "UC1",
        "channel_name": "Kênh Review", "title_seen": "Review truyện hay", "status": "solved", "confidence": 0.95,
        "viral_score": 12.5, "evidence": {"reasons": ["Mô tả ghi tên truyện"], "characters": ["Vương Lâm"]},
        "candidates": [{
            "work_key": "tn", "title_zh": "仙逆", "title_hv": "Tiên Nghịch", "author_zh": "耳根", "author_hv": "Nhĩ Căn",
            "chapters_origin": 2088, "score": 0.95, "reason": "Trùng tên nhân vật",
            "names": [{"kind": "character", "name": "Vương Lâm"}, {"kind": "bogus", "name": "x"}],
            "links": [
                {"url": "https://truyen-a.vn/tien-nghich", "chapters": 2088, "state": "full", "kind": "convert"},
                {"url": "http://khong-an-toan.vn/x"}, {"url": "https://1.2.3.4/x"},
            ],
        }],
    }
    data.update(changes)
    return data


async def test_import_creates_solution_work_names_links_and_pending_site(db):
    report = await importer.import_lines(db, [json.dumps(row(), ensure_ascii=False)])
    assert report == {"accepted": 1, "skipped": 0, "rejected": 0, "errors": []}
    solution = await store.get_solution(db, "youtube", YT)
    assert solution.status == "solved" and solution.source == "pre" and solution.work_id
    kinds = {(name.kind, name.name) for name in (await db.execute(select(WorkName))).scalars()}
    assert ("character", "Vương Lâm") in kinds and ("hv_title", "Tiên Nghịch") in kinds
    links = (await db.execute(select(VnLink))).scalars().all()
    assert [link.url for link in links] == ["https://truyen-a.vn/tien-nghich"]
    site = (await db.execute(select(VnSite))).scalar_one()
    assert site.host == "truyen-a.vn" and site.enabled is False
    assert await store.public_links(db, solution.work_id) == []
    site.enabled = True
    await db.commit()
    assert len(await store.public_links(db, solution.work_id)) == 1


async def test_import_is_idempotent_and_updates(db):
    await importer.import_lines(db, [json.dumps(row())])
    changed = row(confidence=0.99)
    changed["candidates"][0]["links"][0]["chapters"] = 2100
    report = await importer.import_lines(db, [json.dumps(changed)])
    assert report["accepted"] == 1
    assert len((await db.execute(select(VideoSolution))).scalars().all()) == 1
    assert (await db.execute(select(VnLink))).scalar_one().chapters == 2100


@pytest.mark.parametrize("bad, reason", [
    ("not json", "Expecting value"),
    (json.dumps([1]), "không phải object"),
    (json.dumps(row(platform="vimeo")), "platform"),
    (json.dumps(row(url="https://example.com/x")), "url không phải video"),
    (json.dumps(row(video_id="AAAAAAAAAAA")), "không khớp"),
    (json.dumps(row(status="maybe")), "status"),
    (json.dumps(row(candidates=[])), "thiếu ứng viên"),
    (json.dumps(row(candidates=[{"title_hv": "x"}])), "thiếu work_key"),
    (json.dumps(row(candidates=[{"work_key": "k"}] * 6)), "tối đa 5"),
])
async def test_import_rejects_bad_rows_one_by_one(db, bad, reason):
    report = await importer.import_lines(db, [bad, json.dumps(row())])
    assert report["accepted"] == 1 and report["rejected"] == 1
    assert reason in report["errors"][0]


async def test_human_answer_is_not_overwritten(db):
    await importer.import_lines(db, [json.dumps(row())])
    solution = await store.get_solution(db, "youtube", YT)
    solution.source = "admin"
    await db.commit()
    report = await importer.import_lines(db, [json.dumps(row(status="not_found", candidates=[]))])
    assert report["skipped"] == 1
    await db.refresh(solution)
    assert solution.status == "solved"


async def test_candidates_are_saved_in_rank_order(db):
    second = dict(row()["candidates"][0], work_key="tn2", title_hv="Tiên Ngạo", title_zh="仙傲", links=[])
    data = row(status="candidates", candidates=[row()["candidates"][0], second])
    await importer.import_lines(db, [json.dumps(data)])
    solution = await store.get_solution(db, "youtube", YT)
    assert solution.work_id is None
    ranks = (await db.execute(select(SolutionCandidate.rank).order_by(SolutionCandidate.rank))).scalars().all()
    assert ranks == [1, 2]


async def test_takedown_link_stays_down_on_import(db):
    await importer.import_lines(db, [json.dumps(row())])
    link = (await db.execute(select(VnLink))).scalar_one()
    link.status = "takedown"
    await db.commit()
    await importer.import_lines(db, [json.dumps(row())])
    await db.refresh(link)
    assert link.status == "takedown"


async def _queue(db, video_id=YT, platform="youtube", url=None):
    request = LookupRequest(platform=platform, video_id=video_id, url=url or f"https://www.youtube.com/watch?v={video_id}",
                            status="queued", requested_at=utcnow())
    db.add(request)
    await db.commit()
    return request


async def test_claim_respects_leases(db):
    await _queue(db)
    first = await bridge.claim(db, "pc-a")
    assert first is not None and first.lease_owner == "pc-a" and first.attempts == 1
    assert await bridge.claim(db, "pc-b") is None
    later = utcnow() + bridge.LEASE + datetime.timedelta(seconds=1)
    stolen = await bridge.claim(db, "pc-b", now=later)
    assert stolen is not None and stolen.lease_owner == "pc-b" and stolen.attempts == 2


async def test_finish_writes_solution_and_resolves_short_tiktok(db):
    await _queue(db, video_id="s:ZSabc123", platform="tiktok", url="https://vt.tiktok.com/ZSabc123/")
    request = await bridge.claim(db, "pc")
    data = row(platform="tiktok", video_id=TT, url=f"https://www.tiktok.com/@kenh/video/{TT}")
    assert await bridge.finish(db, request, "pc", data, None) is True
    await db.refresh(request)
    assert request.status == "done" and request.resolved_video_id == TT and request.lease_owner is None
    solution = await store.get_solution(db, "tiktok", TT)
    assert solution.source == "live"


async def test_finish_requeues_then_fails_after_three_attempts(db):
    await _queue(db)
    for attempt in range(1, 4):
        request = await bridge.claim(db, "pc")
        assert request.attempts == attempt
        await bridge.finish(db, request, "pc", None, "lệnh giải lỗi")
    await db.refresh(request)
    assert request.status == "failed" and request.last_error == "lệnh giải lỗi"


async def test_finish_rejects_wrong_shape_and_foreign_lease(db):
    await _queue(db)
    request = await bridge.claim(db, "pc")
    assert await bridge.finish(db, request, "other-pc", row(), None) is False
    assert await bridge.finish(db, request, "pc", {"status": "solved"}, None) is False
    await db.refresh(request)
    assert request.status == "queued" and "sai khuôn" in request.last_error


async def test_run_solver_with_a_fake_radar(tmp_path):
    script = tmp_path / "fake_radar.py"
    script.write_text("import json, sys\nprint(json.dumps({'url': sys.argv[1], 'status': 'not_found'}))\n")
    data = await bridge.run_solver([sys.executable, str(script)], "https://youtu.be/" + YT)
    assert data == {"url": "https://youtu.be/" + YT, "status": "not_found"}
    broken = tmp_path / "broken.py"
    broken.write_text("import sys\nprint('not json')\n")
    with pytest.raises(RuntimeError, match="không in JSON"):
        await bridge.run_solver([sys.executable, str(broken)], "u")
    failing = tmp_path / "failing.py"
    failing.write_text("import sys\nsys.stderr.write('hỏng mạng\\n')\nsys.exit(3)\n")
    with pytest.raises(RuntimeError, match="lỗi 3"):
        await bridge.run_solver([sys.executable, str(failing)], "u")
    slow = tmp_path / "slow.py"
    slow.write_text("import time\ntime.sleep(5)\n")
    with pytest.raises(RuntimeError, match="quá lâu"):
        await bridge.run_solver([sys.executable, str(slow)], "u", timeout=0.5)


async def test_work_once_end_to_end(tmp_path, db, monkeypatch):
    script = tmp_path / "radar.py"
    script.write_text("import json, sys\nprint(json.dumps(" + repr(row()) + "))\n", encoding="utf-8")
    await _queue(db)
    assert await bridge.work_once([sys.executable, str(script)], "pc") is True
    assert await bridge.work_once([sys.executable, str(script)], "pc") is False
    solution = await store.get_solution(db, "youtube", YT)
    assert solution is not None and solution.status == "solved"
    from app.lookup.api import bridge_online
    assert await bridge_online(db) is True


async def test_solver_command_needs_setting(monkeypatch):
    monkeypatch.delenv("LOOKUP_SOLVER_CMD", raising=False)
    with pytest.raises(SystemExit):
        bridge.solver_command()
    monkeypatch.setenv("LOOKUP_SOLVER_CMD", "vnradar solve --json")
    assert bridge.solver_command() == ["vnradar", "solve", "--json"]


async def test_import_file_command(tmp_path):
    path = tmp_path / "ket-qua.jsonl"
    path.write_text(json.dumps(row(), ensure_ascii=False) + "\n\n", encoding="utf-8")
    report = await bridge.import_file(str(path))
    assert report["accepted"] == 1


async def test_resolved_video_id_column_added_to_first_release_table():
    from sqlalchemy import inspect, text
    from app.database import engine, migrate_lookup
    async with engine.begin() as connection:
        await connection.execute(text("DROP TABLE lookup_requests"))
        await connection.execute(text("CREATE TABLE lookup_requests (id INTEGER PRIMARY KEY, platform VARCHAR(16), "
                                      "video_id VARCHAR(64))"))
        await migrate_lookup(connection)
        await migrate_lookup(connection)
        columns = await connection.run_sync(lambda sync: {c["name"] for c in inspect(sync).get_columns("lookup_requests")})
    assert "resolved_video_id" in columns

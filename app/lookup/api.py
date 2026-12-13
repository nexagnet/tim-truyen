"""Logic của API tra cứu (route ở app/routes/lookup.py).

Web không mở link nào ra ngoài: chỉ tra bảng, ghi yêu cầu giải gấp cho máy ở nhà,
và nhận phiếu của người đọc. Mục 7 của docs/TIM-TRUYEN-QUA-VIDEO.md.
"""
import datetime
import json

from sqlalchemy import func, select

from app.database import dialect_insert
from app.lookup import store
from app.lookup.models import (
    LookupRequest, ReaderChoice, SolutionCandidate, VideoSolution, VnLink, utcnow,
)
from app.lookup.video_url import VideoRef
from app.models import SystemSetting

BRIDGE_KEY = "link_seen:lookup_bridge"
BRIDGE_FRESH = datetime.timedelta(minutes=10)
VOTES_TO_DECIDE = 3        # 3 phiếu từ 3 người khác nhau
MAX_OTHER_VOTES = 1        # và không quá 1 phiếu chọn khác
MAX_NOTIFY = 200
RETRY_FAILED_AFTER = datetime.timedelta(hours=6)


async def bridge_online(db, now=None) -> bool:
    value = await db.scalar(select(SystemSetting.value).where(SystemSetting.key == BRIDGE_KEY))
    if not value:
        return False
    try:
        seen = datetime.datetime.fromisoformat(value)
    except ValueError:
        return False
    return (now or utcnow()) - seen <= BRIDGE_FRESH


async def _request_for(db, ref: VideoRef):
    return (await db.execute(select(LookupRequest).where(
        LookupRequest.platform == ref.platform, LookupRequest.video_id == ref.video_id))).scalar_one_or_none()


async def find(db, ref: VideoRef):
    """(lời giải, yêu cầu). Link rút gọn TikTok dùng mã thật nếu máy ở nhà đã mở ra."""
    request = await _request_for(db, ref)
    video_id = ref.video_id
    if ref.short and request is not None and request.resolved_video_id:
        video_id = request.resolved_video_id
    solution = await store.get_solution(db, ref.platform, video_id)
    return solution, request


async def queued_view(db, ref: VideoRef, request: LookupRequest) -> dict:
    position = await db.scalar(select(func.count()).select_from(LookupRequest).where(
        LookupRequest.status.in_(("queued", "working")), LookupRequest.requested_at <= request.requested_at))
    status = "failed" if request.status == "failed" else "queued"
    return {"platform": ref.platform, "video_id": ref.video_id, "status": status,
            "working": request.status == "working", "position": position or 1,
            "bridge_online": await bridge_online(db)}


async def lookup(db, ref: VideoRef, *, enqueue: bool) -> dict | None:
    solution, request = await find(db, ref)
    if solution is not None:
        return await store.solution_view(db, solution)
    now = utcnow()
    if request is None:
        if not enqueue:
            return None
        await db.execute(dialect_insert(LookupRequest).values(
            platform=ref.platform, video_id=ref.video_id, url=ref.url, status="queued", attempts=0,
            requested_at=now, updated_at=now).on_conflict_do_nothing(index_elements=["platform", "video_id"]))
        await db.commit()
        request = await _request_for(db, ref)
    elif enqueue and request.status == "failed" and (now - (request.updated_at or now)) >= RETRY_FAILED_AFTER:
        request.status, request.lease_owner, request.lease_until, request.updated_at = "queued", None, None, now
        await db.commit()
    elif enqueue and request.status == "done":
        # Máy ở nhà báo xong nhưng chưa có lời giải: cho giải lại.
        request.status, request.updated_at = "queued", now
        await db.commit()
    return await queued_view(db, ref, request)


class ChoiceError(ValueError):
    pass


async def choose(db, ref: VideoRef, work_id: int | None, *, voter_hash: str, user_id: int | None) -> dict:
    solution, _ = await find(db, ref)
    if solution is None or solution.status != "candidates":
        raise ChoiceError("Video này không còn chờ chọn truyện.")
    allowed = set((await db.execute(select(SolutionCandidate.work_id).where(
        SolutionCandidate.solution_id == solution.id))).scalars())
    if work_id is not None and work_id not in allowed:
        raise ChoiceError("Truyện này không nằm trong các gợi ý.")
    inserted = await db.execute(dialect_insert(ReaderChoice).values(
        solution_id=solution.id, work_id=work_id, user_id=user_id, voter_hash=voter_hash, created_at=utcnow(),
    ).on_conflict_do_nothing(index_elements=["solution_id", "voter_hash"]))
    await db.flush()
    decided = await _decide(db, solution)
    await db.commit()
    return {"counted": bool(inserted.rowcount), "decided": decided, "status": solution.status}


async def _decide(db, solution: VideoSolution) -> bool:
    """Đủ phiếu thì phiếu thành đáp án (mục 7.3)."""
    rows = (await db.execute(select(ReaderChoice.work_id, ReaderChoice.user_id).where(
        ReaderChoice.solution_id == solution.id))).all()
    tally: dict = {}
    for work_id, user_id in rows:
        votes, signed = tally.get(work_id, (0, False))
        tally[work_id] = (votes + 1, signed or user_id is not None)
    if not tally:
        return False
    top, (votes, signed) = max(tally.items(), key=lambda item: item[1][0])
    others = sum(count for key, (count, _) in tally.items() if key != top)
    if votes < VOTES_TO_DECIDE or others > MAX_OTHER_VOTES or not signed:
        return False
    now = utcnow()
    if top is None:
        solution.status, solution.work_id = "not_found", None
    else:
        solution.status, solution.work_id = "solved", top
    solution.source, solution.solved_at, solution.updated_at = "reader", now, now
    return True


async def report_link(db, link_id: int) -> bool:
    link = await db.get(VnLink, link_id)
    if link is None or link.status != "alive":
        return False
    link.report_count = (link.report_count or 0) + 1
    await db.commit()
    return True


async def ask_notify(db, ref: VideoRef, user_id: int) -> bool:
    _, request = await find(db, ref)
    if request is None or request.status == "done":
        return False
    try:
        ids = json.loads(request.notify_user_ids or "[]")
    except ValueError:
        ids = []
    if not isinstance(ids, list):
        ids = []
    if user_id not in ids and len(ids) < MAX_NOTIFY:
        ids.append(user_id)
        request.notify_user_ids = json.dumps(ids)
        await db.commit()
    return True

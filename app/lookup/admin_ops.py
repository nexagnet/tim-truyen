"""Thao tác duyệt cho tìm truyện qua video. Route ở app/routes/admin.py (cần quyền quản trị)."""
import json

from sqlalchemy import func, select

from app.lookup import store
from app.lookup.models import (
    LookupRequest, ReaderChoice, SolutionCandidate, VideoSolution, VnLink, VnSite, Work, utcnow,
)

VIDEO_TABS = ("candidates", "not_found", "solved", "not_novel")
LINK_ADMIN_STATUSES = ("alive", "hidden", "takedown")
PAGE = 50


def _iso(value):
    return value.isoformat() if value else None


async def overview(db) -> dict:
    videos = dict((await db.execute(select(VideoSolution.status, func.count()).group_by(VideoSolution.status))).all())
    requests = dict((await db.execute(select(LookupRequest.status, func.count()).group_by(LookupRequest.status))).all())
    sites = dict((await db.execute(select(VnSite.enabled, func.count()).group_by(VnSite.enabled))).all())
    reported = await db.scalar(select(func.count()).select_from(VnLink).where(
        VnLink.report_count > 0, VnLink.status == "alive"))
    return {
        "videos": {status: videos.get(status, 0) for status in VIDEO_TABS},
        "requests": {status: requests.get(status, 0) for status in ("queued", "working", "done", "failed")},
        "sites": {"enabled": sites.get(True, 0), "pending": sites.get(False, 0)},
        "reported_links": reported or 0,
        "works": await db.scalar(select(func.count()).select_from(Work)) or 0,
        "links": await db.scalar(select(func.count()).select_from(VnLink)) or 0,
    }


async def list_videos(db, status: str, offset: int = 0) -> list[dict]:
    rows = (await db.execute(
        select(VideoSolution).where(VideoSolution.status == status)
        .order_by(VideoSolution.viral_score.desc().nulls_last(), VideoSolution.updated_at.desc())
        .offset(offset).limit(PAGE))).scalars().all()
    items = []
    for solution in rows:
        candidates = (await db.execute(
            select(SolutionCandidate, Work).join(Work, Work.id == SolutionCandidate.work_id)
            .where(SolutionCandidate.solution_id == solution.id).order_by(SolutionCandidate.rank))).all()
        votes = dict((await db.execute(select(ReaderChoice.work_id, func.count()).where(
            ReaderChoice.solution_id == solution.id).group_by(ReaderChoice.work_id))).all())
        work = await db.get(Work, solution.work_id) if solution.work_id else None
        try:
            evidence = json.loads(solution.evidence) if solution.evidence else None
        except ValueError:
            evidence = None
        items.append({
            "id": solution.id, "platform": solution.platform, "video_id": solution.video_id, "url": solution.url,
            "channel_name": solution.channel_name, "title_seen": solution.title_seen, "status": solution.status,
            "source": solution.source, "confidence": solution.confidence, "viral_score": solution.viral_score,
            "evidence": evidence if isinstance(evidence, dict) else None, "updated_at": _iso(solution.updated_at),
            "work": store.work_dict(work) if work else None,
            "candidates": [{**store.work_dict(w), "rank": c.rank, "score": c.score, "reason": c.reason,
                            "votes": votes.get(w.id, 0)} for c, w in candidates],
            "none_votes": votes.get(None, 0),
        })
    return items


class AdminError(ValueError):
    pass


async def decide_video(db, solution_id: int, *, status: str, work_id: int | None) -> dict:
    solution = await db.get(VideoSolution, solution_id)
    if solution is None:
        raise LookupError("video")
    if status not in ("solved", "not_found", "not_novel"):
        raise AdminError("Trạng thái không hợp lệ.")
    if status == "solved":
        if work_id is None or await db.get(Work, work_id) is None:
            raise AdminError("Chọn truyện để chốt.")
    else:
        work_id = None
    now = utcnow()
    solution.status, solution.work_id, solution.source = status, work_id, "admin"
    solution.solved_at = solution.updated_at = now
    result = {"id": solution.id, "status": status, "work_id": work_id}
    await db.commit()
    return result


async def search_works(db, query: str, limit: int = 10) -> list[dict]:
    key = store.norm(query)
    if len(key) < 2:
        return []
    from app.lookup.models import WorkName
    escaped = key.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    ids = (await db.execute(select(WorkName.work_id).where(WorkName.norm.like(f"%{escaped}%", escape="\\"))
                            .distinct().limit(limit))).scalars().all()
    works = (await db.execute(select(Work).where(Work.id.in_(ids)))).scalars().all() if ids else []
    return [store.work_dict(work) for work in works]


async def list_sites(db) -> list[dict]:
    rows = (await db.execute(
        select(VnSite, func.count(VnLink.id)).outerjoin(VnLink, VnLink.site_id == VnSite.id)
        .group_by(VnSite.id).order_by(VnSite.enabled.desc(), VnSite.host))).all()
    return [{"id": site.id, "host": site.host, "name": site.name, "enabled": site.enabled,
             "licensed": site.licensed, "ads_level": site.ads_level, "note": site.note,
             "blocked_since": _iso(site.blocked_since), "approved_at": _iso(site.approved_at), "links": count}
            for site, count in rows]


async def update_site(db, site_id: int, *, enabled=None, licensed=None, name=None, note=None, ads_level=None) -> dict:
    site = await db.get(VnSite, site_id)
    if site is None:
        raise LookupError("site")
    if enabled is not None:
        if enabled and not site.enabled:
            site.approved_at = utcnow()
        site.enabled = bool(enabled)
    if licensed is not None:
        site.licensed = bool(licensed)
    if name is not None:
        site.name = store.clean(name) or site.host
    if note is not None:
        site.note = store.clean(note, 500)
    if ads_level is not None:
        if ads_level not in (0, 1, 2):
            raise AdminError("Mức quảng cáo là 0, 1 hoặc 2.")
        site.ads_level = ads_level
    await db.commit()
    return await list_sites_by_id(db, site_id)


async def list_sites_by_id(db, site_id: int) -> dict:
    return next(item for item in await list_sites(db) if item["id"] == site_id)


async def list_links(db, *, reported_only: bool, offset: int = 0) -> list[dict]:
    query = select(VnLink, VnSite, Work).join(VnSite, VnSite.id == VnLink.site_id).join(Work, Work.id == VnLink.work_id)
    if reported_only:
        query = query.where(VnLink.report_count > 0, VnLink.status == "alive").order_by(VnLink.report_count.desc())
    else:
        query = query.order_by(VnLink.updated_at.desc())
    rows = (await db.execute(query.offset(offset).limit(PAGE))).all()
    return [{"id": link.id, "url": link.url, "host": site.host, "site_enabled": site.enabled, "status": link.status,
             "kind": link.kind, "chapters": link.chapters, "reports": link.report_count, "fails": link.fail_count,
             "checked_at": _iso(link.last_checked_at), "work": store.work_dict(work)} for link, site, work in rows]


async def set_link_status(db, link_id: int, status: str) -> dict:
    if status not in LINK_ADMIN_STATUSES:
        raise AdminError("Trạng thái link không hợp lệ.")
    link = await db.get(VnLink, link_id)
    if link is None:
        raise LookupError("link")
    link.status = status
    if status == "alive":
        link.report_count, link.fail_count = 0, 0
    await db.commit()
    return {"id": link_id, "status": status}


async def list_requests(db) -> list[dict]:
    rows = (await db.execute(select(LookupRequest).where(LookupRequest.status != "done")
                             .order_by(LookupRequest.requested_at).limit(PAGE))).scalars().all()
    return [{"id": r.id, "platform": r.platform, "video_id": r.video_id, "url": r.url, "status": r.status,
             "attempts": r.attempts, "last_error": r.last_error, "requested_at": _iso(r.requested_at),
             "lease_until": _iso(r.lease_until)} for r in rows]


async def retry_request(db, request_id: int) -> dict:
    request = await db.get(LookupRequest, request_id)
    if request is None:
        raise LookupError("request")
    request.status, request.attempts, request.lease_owner, request.lease_until = "queued", 0, None, None
    request.last_error, request.updated_at = None, utcnow()
    await db.commit()
    return {"id": request_id, "status": "queued"}

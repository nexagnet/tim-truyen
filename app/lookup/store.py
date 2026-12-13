"""Hàm đọc ghi cơ bản cho bảng tìm truyện qua video.

Mọi thứ trả ra cho người đọc đi qua public_links(): chỉ link còn sống, ở trang
đang bật, xếp theo điểm của mục 6.4 trong docs/TIM-TRUYEN-QUA-VIDEO.md.
"""
import json
import re
from urllib.parse import urlsplit

from sqlalchemy import select

from app.lookup.models import (
    NAME_KINDS, SolutionCandidate, VideoSolution, VnLink, VnSite, Work, WorkName, utcnow,
)
from app.textfold import fold_text

_NON_WORD = re.compile(r"[^\w\s]+", re.UNICODE)
KIND_POINTS = {"licensed": 1.0, "human": 1.0, "convert": 0.5, "machine": 0.2, "unknown": 0.3}


def norm(value) -> str:
    """Khóa so tên: bỏ dấu, chữ thường, bỏ dấu câu, gộp khoảng trắng. Chữ Hán giữ nguyên."""
    return " ".join(_NON_WORD.sub(" ", fold_text(value)).split())[:255]


def clean(value, limit=255):
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text[:limit] or None


def link_score(link: VnLink, site: VnSite | None, chapters_origin: int | None = None,
               best_chapters: int | None = None, now=None) -> float:
    """Điểm link (cao trước): bản quyền > còn sống > đủ chương > tốc độ ra chương > loại > ít quảng cáo."""
    now = now or utcnow()
    licensed = 1.0 if (site is not None and site.licensed) or link.kind == "licensed" else 0.0
    alive = 1.0 if link.status == "alive" and link.last_ok_at and (now - link.last_ok_at).days < 7 else 0.0
    base = chapters_origin or best_chapters
    full = min((link.chapters or 0) / base, 1.0) if base else (1.0 if link.state == "full" else 0.0)
    speed = 0.0 if link.state == "full" else min((link.chapters_per_week or 0) / 7, 1.0)
    kind = KIND_POINTS.get(link.kind, 0.3)
    light = 1.0 if site is not None and site.ads_level == 0 else (0.5 if site is not None and site.ads_level == 1 else 0.0)
    return round(100 * licensed + 40 * alive + 30 * full + 15 * speed + 10 * kind + 5 * light, 2)


async def public_links(db, work_id: int, limit: int = 10) -> list[dict]:
    """Link hiện cho người đọc: còn sống, trang đang bật, xếp theo điểm."""
    rows = (await db.execute(
        select(VnLink, VnSite)
        .join(VnSite, VnSite.id == VnLink.site_id)
        .where(VnLink.work_id == work_id, VnLink.status == "alive", VnSite.enabled.is_(True))
    )).all()
    work = await db.get(Work, work_id)
    best = max((link.chapters or 0 for link, _ in rows), default=0) or None
    ranked = []
    for link, site in rows:
        ranked.append((link_score(link, site, work.chapters_origin if work else None, best), link, site))
    ranked.sort(key=lambda item: (-item[0], item[1].id))
    return [{
        "id": link.id, "url": link.url, "site": site.name or site.host, "host": site.host,
        "licensed": bool(site.licensed or link.kind == "licensed"), "kind": link.kind,
        "chapters": link.chapters, "state": link.state, "chapters_per_week": link.chapters_per_week,
        "checked_at": link.last_checked_at.isoformat() if link.last_checked_at else None, "score": score,
    } for score, link, site in ranked[:limit]]


def work_dict(work: Work) -> dict:
    return {
        "id": work.id, "title_vi": work.title_vi, "title_hv": work.title_hv, "title_zh": work.title_zh,
        "author_hv": work.author_hv, "author_zh": work.author_zh, "chapters_origin": work.chapters_origin,
        "state": work.state, "novel_id": work.novel_id,
    }


async def get_solution(db, platform: str, video_id: str) -> VideoSolution | None:
    return (await db.execute(select(VideoSolution).where(
        VideoSolution.platform == platform, VideoSolution.video_id == video_id))).scalar_one_or_none()


def _reason_lines(evidence_text):
    try:
        data = json.loads(evidence_text or "{}")
    except ValueError:
        return []
    reasons = data.get("reasons") if isinstance(data, dict) else None
    if not isinstance(reasons, list):
        return []
    return [clean(item, 200) for item in reasons[:3] if isinstance(item, str) and item.strip()]


async def solution_view(db, solution: VideoSolution) -> dict:
    """Kết quả gửi cho người đọc, không kèm dữ liệu nội bộ."""
    view = {"platform": solution.platform, "video_id": solution.video_id, "status": solution.status,
            "confidence": solution.confidence, "reasons": _reason_lines(solution.evidence),
            "work": None, "links": [], "candidates": []}
    if solution.status == "solved" and solution.work_id:
        work = await db.get(Work, solution.work_id)
        if work is not None:
            view["work"] = work_dict(work)
            view["links"] = await public_links(db, work.id)
    elif solution.status == "candidates":
        rows = (await db.execute(
            select(SolutionCandidate, Work).join(Work, Work.id == SolutionCandidate.work_id)
            .where(SolutionCandidate.solution_id == solution.id)
            .order_by(SolutionCandidate.rank, SolutionCandidate.id).limit(3)
        )).all()
        for candidate, work in rows:
            item = work_dict(work)
            item["reason"] = candidate.reason
            item["links"] = await public_links(db, work.id, limit=3)
            view["candidates"].append(item)
    return view


async def upsert_work(db, *, work_key: str, **fields) -> Work:
    work = (await db.execute(select(Work).where(Work.work_key == work_key))).scalar_one_or_none()
    if work is None:
        work = Work(work_key=work_key)
        db.add(work)
    for name in ("title_zh", "title_hv", "title_vi", "author_zh", "author_hv", "origin", "state"):
        value = clean(fields.get(name))
        if value:
            setattr(work, name, value)
    if isinstance(fields.get("chapters_origin"), int) and fields["chapters_origin"] >= 0:
        work.chapters_origin = fields["chapters_origin"]
    await db.flush()
    return work


async def add_name(db, work_id: int, kind: str, name: str, *, source="radar", confirmed=False, weight=1.0):
    if kind not in NAME_KINDS:
        raise ValueError(f"loại tên không hợp lệ: {kind}")
    text = clean(name)
    key = norm(text)
    if not key:
        return None
    existing = (await db.execute(select(WorkName).where(
        WorkName.work_id == work_id, WorkName.kind == kind, WorkName.norm == key))).scalar_one_or_none()
    if existing is not None:
        if confirmed and not existing.confirmed:
            existing.confirmed = True
        return existing
    row = WorkName(work_id=work_id, kind=kind, name=text, norm=key, source=source, confirmed=confirmed, weight=weight)
    db.add(row)
    await db.flush()
    return row


def https_host(url: str) -> str | None:
    """Host của một link https hợp lệ (không IP, không cổng, không thông tin đăng nhập); None nếu không."""
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return None
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme != "https" or not host or parts.username or parts.password or parts.port:
        return None
    if re.fullmatch(r"[\d.]+", host) or ":" in host or "." not in host:
        return None
    return host[4:] if host.startswith("www.") else host


def site_for_host(sites: dict, host: str):
    """Trang trong danh sách khớp host hoặc host cha (m.truyen.vn thuộc truyen.vn)."""
    while host:
        if host in sites:
            return sites[host]
        if "." not in host:
            return None
        host = host.split(".", 1)[1]
        if "." not in host:
            return sites.get(host)
    return None


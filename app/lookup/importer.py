"""Nạp kết quả radar (mục 12.3 của docs/TIM-TRUYEN-QUA-VIDEO.md) vào bảng tìm truyện.

Dữ liệu đến từ máy ở nhà, gốc là video và trang khác, nên mọi trường được kiểm và
cắt độ dài. Một dòng xấu bị từ chối riêng, không làm hỏng cả lô. Đáp án do người
đọc hoặc người duyệt chốt không bị radar ghi đè. Link ở trang chưa được duyệt vẫn
được ghi, kèm trang ở trạng thái tắt, để người duyệt bật; người đọc không thấy.
"""
import json
import math

from sqlalchemy import delete, select

from app.crawler.identity import work_key as make_work_key
from app.lookup import store
from app.lookup.models import (
    LINK_KINDS, NAME_KINDS, PLATFORMS, SOLUTION_STATUSES, SolutionCandidate, VideoSolution, VnLink, VnSite, utcnow,
)
from app.lookup.video_url import BadVideoURL, parse_video_url

MAX_CANDIDATES = 5
MAX_NAMES = 40
MAX_LINKS = 10
MAX_EVIDENCE = 4000
HUMAN_SOURCES = ("reader", "admin")


class RowError(ValueError):
    pass


def _number(value, low=None, high=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    if (low is not None and value < low) or (high is not None and value > high):
        return None
    return value


def _int(value, low=0, high=10_000_000):
    value = _number(value, low, high)
    return int(value) if value is not None else None


def parse_row(data) -> dict:
    """Kiểm một dòng; trả dict sạch hoặc RowError với lý do ngắn."""
    if not isinstance(data, dict):
        raise RowError("dòng không phải object")
    platform = data.get("platform")
    if platform not in PLATFORMS:
        raise RowError("platform không hợp lệ")
    try:
        ref = parse_video_url(str(data.get("url") or ""))
    except BadVideoURL:
        raise RowError("url không phải video YouTube/TikTok")
    video_id = str(data.get("video_id") or ref.video_id)
    if ref.platform != platform or (not ref.short and ref.video_id != video_id):
        raise RowError("url không khớp platform/video_id")
    status = data.get("status")
    if status not in SOLUTION_STATUSES:
        raise RowError("status không hợp lệ")
    candidates = data.get("candidates") or []
    if not isinstance(candidates, list) or len(candidates) > MAX_CANDIDATES:
        raise RowError("candidates phải là danh sách tối đa 5")
    clean_candidates = [_candidate(item) for item in candidates]
    if status in ("solved", "candidates") and not clean_candidates:
        raise RowError("thiếu ứng viên cho trạng thái " + status)
    evidence = data.get("evidence")
    evidence_text = json.dumps(evidence, ensure_ascii=False)[:MAX_EVIDENCE] if isinstance(evidence, dict) else None
    return {
        "platform": platform, "video_id": video_id[:64], "url": ref.url,
        "short_code": ref.video_id if ref.short else None,
        "channel_id": store.clean(data.get("channel_id"), 100), "channel_name": store.clean(data.get("channel_name")),
        "title_seen": store.clean(data.get("title_seen"), 500), "status": status,
        "confidence": _number(data.get("confidence"), 0, 1), "viral_score": _number(data.get("viral_score"), 0),
        "evidence": evidence_text, "candidates": clean_candidates,
    }


def _candidate(item) -> dict:
    if not isinstance(item, dict):
        raise RowError("ứng viên không phải object")
    key = store.clean(item.get("work_key"), 64) or make_work_key(item.get("title_zh") or "", item.get("author_zh") or "")
    if not key:
        raise RowError("ứng viên thiếu work_key và tên Trung")
    names = []
    for name in (item.get("names") or [])[:MAX_NAMES]:
        if isinstance(name, dict) and name.get("kind") in NAME_KINDS and store.clean(name.get("name")):
            names.append((name["kind"], store.clean(name["name"])))
    links = []
    for link in (item.get("links") or [])[:MAX_LINKS]:
        if not isinstance(link, dict):
            continue
        host = store.https_host(link.get("url"))
        if host is None or len(link["url"]) > 500:
            continue
        links.append({
            "url": link["url"].strip(), "host": host, "chapters": _int(link.get("chapters")),
            "state": link.get("state") if link.get("state") in ("full", "ongoing") else None,
            "kind": link.get("kind") if link.get("kind") in LINK_KINDS else "unknown",
            "chapters_per_week": _number(link.get("chapters_per_week"), 0, 1000),
            "title_seen": store.clean(link.get("title_seen")), "author_seen": store.clean(link.get("author_seen")),
        })
    return {
        "work_key": key, "title_zh": item.get("title_zh"), "title_hv": item.get("title_hv"),
        "title_vi": item.get("title_vi"), "author_zh": item.get("author_zh"), "author_hv": item.get("author_hv"),
        "origin": item.get("origin"), "chapters_origin": _int(item.get("chapters_origin")),
        "score": _number(item.get("score"), 0, 1), "reason": store.clean(item.get("reason"), 500),
        "names": names, "links": links,
    }


async def _site(db, host: str, cache: dict) -> VnSite:
    if host in cache:
        return cache[host]
    sites = {site.host: site for site in (await db.execute(select(VnSite))).scalars()}
    cache.update(sites)
    site = store.site_for_host(cache, host)
    if site is None:
        site = VnSite(host=host, name=host, enabled=False, note="Trang mới radar tìm thấy, chờ duyệt")
        db.add(site)
        await db.flush()
        cache[host] = site
    return site


async def _save_candidate(db, item: dict, site_cache: dict, now):
    work = await store.upsert_work(db, work_key=item["work_key"], title_zh=item["title_zh"], title_hv=item["title_hv"],
                                   title_vi=item["title_vi"], author_zh=item["author_zh"], author_hv=item["author_hv"],
                                   origin=item["origin"], chapters_origin=item["chapters_origin"])
    for kind, field in (("zh_title", "title_zh"), ("hv_title", "title_hv"), ("vi_title", "title_vi"),
                        ("author", "author_hv")):
        if item.get(field):
            await store.add_name(db, work.id, kind, item[field])
    for kind, name in item["names"]:
        await store.add_name(db, work.id, kind, name)
    for data in item["links"]:
        site = await _site(db, data["host"], site_cache)
        link = (await db.execute(select(VnLink).where(VnLink.url == data["url"]))).scalar_one_or_none()
        if link is None:
            link = VnLink(url=data["url"], work_id=work.id, site_id=site.id, status="alive")
            db.add(link)
        elif link.work_id != work.id:
            continue    # cùng một link đã gắn truyện khác: để người duyệt xem, không tự đổi
        for field in ("chapters", "state", "chapters_per_week", "title_seen", "author_seen"):
            if data[field] is not None:
                setattr(link, field, data[field])
        if data["kind"] != "unknown" or not link.kind:
            link.kind = data["kind"]
        if link.status in ("alive", "dead"):
            link.status, link.fail_count, link.last_ok_at = "alive", 0, now
        link.last_checked_at = now
    await db.flush()
    return work


async def apply_row(db, row: dict, *, source="pre", site_cache=None) -> VideoSolution | None:
    """Ghi một dòng đã kiểm. Trả None khi bỏ qua vì đáp án đã do người chốt."""
    site_cache = {} if site_cache is None else site_cache
    now = utcnow()
    solution = await store.get_solution(db, row["platform"], row["video_id"])
    if solution is not None and solution.source in HUMAN_SOURCES:
        return None
    works = [await _save_candidate(db, item, site_cache, now) for item in row["candidates"]]
    if solution is None:
        solution = VideoSolution(platform=row["platform"], video_id=row["video_id"], url=row["url"])
        db.add(solution)
    for field in ("channel_id", "channel_name", "title_seen", "status", "confidence", "viral_score", "evidence"):
        setattr(solution, field, row[field])
    if row["url"] and not row["short_code"]:
        solution.url = row["url"]
    solution.source = source
    solution.work_id = works[0].id if row["status"] == "solved" else None
    solution.solved_at = solution.updated_at = now
    await db.flush()
    await db.execute(delete(SolutionCandidate).where(SolutionCandidate.solution_id == solution.id))
    if row["status"] == "candidates":
        seen = set()
        for rank, (work, item) in enumerate(zip(works, row["candidates"]), start=1):
            if work.id in seen:
                continue
            seen.add(work.id)
            db.add(SolutionCandidate(solution_id=solution.id, work_id=work.id, rank=rank, score=item["score"],
                                     reason=item["reason"]))
    await db.flush()
    return solution


async def import_lines(db, lines, *, source="pre") -> dict:
    """Nạp JSONL. Mỗi dòng một giao dịch con; trả số dòng nhận, bỏ qua, lỗi kèm lý do."""
    report = {"accepted": 0, "skipped": 0, "rejected": 0, "errors": []}
    site_cache: dict = {}
    for number, line in enumerate(lines, start=1):
        line = line.strip()
        if not line:
            continue
        try:
            row = parse_row(json.loads(line))
        except (ValueError, RowError) as error:
            report["rejected"] += 1
            if len(report["errors"]) < 50:
                report["errors"].append(f"dòng {number}: {error}")
            continue
        async with db.begin_nested():
            result = await apply_row(db, row, source=source, site_cache=site_cache)
        report["accepted" if result is not None else "skipped"] += 1
    await db.commit()
    return report

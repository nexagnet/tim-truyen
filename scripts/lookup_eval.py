"""Đo độ chính xác của tính năng Tìm truyện qua video trên bộ video mẫu (docs/TIM-TRUYEN-QUA-VIDEO.md mục 8).

    python -m scripts.lookup_eval --gold docs/lookup-gold.jsonl
    python -m scripts.lookup_eval --gold docs/lookup-gold.jsonl --json

Đọc đáp án do radar/người duyệt đã ghi trong DB (bảng lookup_*) và so với đáp án đúng trong file mẫu.
Chỉ đọc: không gọi mạng, không gọi DeepSeek, không ghi DB. Dòng mẫu chưa điền `url` được bỏ qua và đếm riêng.

Số đo:
- Đúng ở vị trí 1 / trong 3 vị trí đầu: trên video là truyện chữ mà kho có truyện đáp án.
- Sai ở mức Chắc chắn: trên mọi video bị xếp `solved`, tỉ lệ chốt sai truyện hoặc chốt cho video không phải truyện.
- Từ chối đúng: video không phải truyện chữ được xếp `not_novel` hoặc `not_found`.
- Có link đọc sống: trên video chốt đúng, có ít nhất một link đọc đang sống (link người đọc thấy).
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

THRESHOLDS = {
    "top1": (">=", 0.80),
    "top3": (">=", 0.90),
    "wrong_confident": ("<=", 0.02),
    "reject": (">=", 0.90),
    "live_link": (">=", 0.70),
}

LABELS = {
    "top1": "Đúng ở vị trí 1",
    "top3": "Đúng trong 3 vị trí đầu",
    "wrong_confident": "Sai ở mức Chắc chắn",
    "reject": "Từ chối đúng",
    "live_link": "Có link đọc sống",
}

KINDS = ("short", "long", "tiktok")


class GoldError(ValueError):
    pass


def _norm(value) -> str:
    from app.lookup.store import norm
    return norm(value) if value else ""


def load_gold(lines) -> tuple[list[dict], int]:
    """Đọc file mẫu. Trả (các dòng đã điền url, số dòng chưa điền). Dòng sai dạng báo lỗi kèm số dòng."""
    from app.lookup.video_url import BadVideoURL, parse_video_url

    rows, blank = [], 0
    for number, line in enumerate(lines, start=1):
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
        except ValueError as error:
            raise GoldError(f"dòng {number}: không phải JSON ({error})") from error
        if not isinstance(data, dict):
            raise GoldError(f"dòng {number}: phải là một object")
        if not (data.get("url") or "").strip():
            blank += 1
            continue
        try:
            ref = parse_video_url(data["url"])
        except BadVideoURL as error:
            raise GoldError(f"dòng {number}: {error}") from error
        if ref.short:
            raise GoldError(f"dòng {number}: hãy dùng link đầy đủ, không dùng link TikTok rút gọn")
        is_novel = data.get("is_novel", True)
        if not isinstance(is_novel, bool):
            raise GoldError(f"dòng {number}: is_novel phải là true hoặc false")
        answer = {key: (data.get(key) or "").strip() for key in ("answer_title_vi", "answer_title_zh", "answer_work_key")}
        if is_novel and not any(answer.values()):
            raise GoldError(f"dòng {number}: video là truyện nhưng chưa có đáp án (answer_title_vi hoặc answer_title_zh)")
        rows.append({"line": number, "platform": ref.platform, "video_id": ref.video_id, "kind": data.get("kind"),
                     "is_novel": is_novel, "says_title": data.get("says_title"), **answer})
    return rows, blank


def is_answer(row: dict, work: dict | None) -> bool:
    """Truyện `work` có phải đáp án của dòng mẫu không: so work_key, rồi tên Trung, rồi tên Việt/Hán Việt."""
    if not work:
        return False
    if row.get("answer_work_key"):
        return work.get("work_key") == row["answer_work_key"]
    zh = _norm(row.get("answer_title_zh"))
    if zh and zh == _norm(work.get("title_zh")):
        return True
    vi = _norm(row.get("answer_title_vi"))
    return bool(vi) and vi in (_norm(work.get("title_vi")), _norm(work.get("title_hv")))


def _ratio(hit: int, total: int):
    return round(hit / total, 4) if total else None


def measure(gold: list[dict], results: dict, library: list[dict]) -> dict:
    """Tính số đo mục 8.2.

    results: {(platform, video_id): {"status", "ranked": [work dict...], "live_links": int}}; video chưa giải thì vắng.
    library: các truyện có trong kho (work dict), để biết video nào "có trong kho".
    """
    counts = {"videos": len(gold), "missing": 0, "in_library": 0, "not_in_library": 0, "top1": 0, "top3": 0,
              "solved": 0, "solved_wrong": 0, "not_novel": 0, "rejected": 0, "solved_right": 0, "with_live_link": 0}
    by_kind = {kind: {"videos": 0, "top1": 0, "in_library": 0} for kind in KINDS}
    misses = []
    for row in gold:
        result = results.get((row["platform"], row["video_id"]))
        kind = by_kind.get(row.get("kind"))
        if kind is not None:
            kind["videos"] += 1
        if result is None:
            counts["missing"] += 1
            misses.append({"line": row["line"], "why": "chưa có kết quả"})
        status = result["status"] if result else None
        ranked = result["ranked"] if result else []
        if status == "solved":
            counts["solved"] += 1
            if not (row["is_novel"] and ranked and is_answer(row, ranked[0])):
                counts["solved_wrong"] += 1
                misses.append({"line": row["line"], "why": "chốt sai"})
            else:
                counts["solved_right"] += 1
                if result.get("live_links", 0) > 0:
                    counts["with_live_link"] += 1
        if not row["is_novel"]:
            counts["not_novel"] += 1
            if status in ("not_novel", "not_found"):
                counts["rejected"] += 1
            continue
        if not any(is_answer(row, work) for work in library):
            counts["not_in_library"] += 1
            continue
        counts["in_library"] += 1
        if kind is not None:
            kind["in_library"] += 1
        if ranked and is_answer(row, ranked[0]):
            counts["top1"] += 1
            if kind is not None:
                kind["top1"] += 1
        elif result is not None:
            misses.append({"line": row["line"], "why": "không đúng ở vị trí 1"})
        if any(is_answer(row, work) for work in ranked[:3]):
            counts["top3"] += 1
    metrics = {
        "top1": _ratio(counts["top1"], counts["in_library"]),
        "top3": _ratio(counts["top3"], counts["in_library"]),
        "wrong_confident": _ratio(counts["solved_wrong"], counts["solved"]),
        "reject": _ratio(counts["rejected"], counts["not_novel"]),
        "live_link": _ratio(counts["with_live_link"], counts["solved_right"]),
    }
    verdict = {}
    for key, (op, limit) in THRESHOLDS.items():
        value = metrics[key]
        verdict[key] = None if value is None else (value >= limit if op == ">=" else value <= limit)
    seen, unique_misses = set(), []
    for item in misses:
        if (item["line"], item["why"]) not in seen:
            seen.add((item["line"], item["why"]))
            unique_misses.append(item)
    return {"counts": counts, "metrics": metrics, "pass": verdict,
            "by_kind": {k: {**v, "top1_rate": _ratio(v["top1"], v["in_library"])} for k, v in by_kind.items()},
            "misses": sorted(unique_misses, key=lambda item: item["line"])}


async def load_results(db, gold: list[dict]) -> tuple[dict, list[dict]]:
    """Đọc kết quả đã lưu cho các video trong bộ mẫu, và danh sách truyện trong kho."""
    from sqlalchemy import select

    from app.lookup import store
    from app.lookup.models import SolutionCandidate, VideoSolution, Work

    def as_dict(work: Work) -> dict:
        return {**store.work_dict(work), "work_key": work.work_key}

    results = {}
    for row in gold:
        solution = (await db.execute(select(VideoSolution).where(
            VideoSolution.platform == row["platform"], VideoSolution.video_id == row["video_id"]))).scalar_one_or_none()
        if solution is None:
            continue
        ranked, live = [], 0
        if solution.status == "solved" and solution.work_id:
            work = await db.get(Work, solution.work_id)
            if work is not None:
                ranked = [as_dict(work)]
                live = len(await store.public_links(db, work.id))
        elif solution.status == "candidates":
            works = (await db.execute(
                select(Work).join(SolutionCandidate, SolutionCandidate.work_id == Work.id)
                .where(SolutionCandidate.solution_id == solution.id)
                .order_by(SolutionCandidate.rank, SolutionCandidate.id).limit(3))).scalars().all()
            ranked = [as_dict(work) for work in works]
        results[(row["platform"], row["video_id"])] = {"status": solution.status, "ranked": ranked, "live_links": live}
    names_zh = {_norm(r["answer_title_zh"]) for r in gold if r.get("answer_title_zh")}
    names_vi = {_norm(r["answer_title_vi"]) for r in gold if r.get("answer_title_vi")}
    keys = {r["answer_work_key"] for r in gold if r.get("answer_work_key")}
    library = []
    for work in (await db.execute(select(Work))).scalars():
        if (work.work_key in keys or _norm(work.title_zh) in names_zh
                or {_norm(work.title_vi), _norm(work.title_hv)} & names_vi):
            library.append(as_dict(work))
    return results, library


def _percent(value) -> str:
    return "chưa đo được" if value is None else f"{value * 100:.1f}%"


def render(report: dict, blank: int) -> str:
    counts = report["counts"]
    lines = [f"Bộ mẫu: {counts['videos']} video đã điền, {blank} dòng chưa điền, "
             f"{counts['missing']} video chưa có kết quả trong DB.",
             f"Video là truyện có trong kho: {counts['in_library']}; không có trong kho: {counts['not_in_library']}; "
             f"không phải truyện chữ: {counts['not_novel']}.", ""]
    for key, label in LABELS.items():
        op, limit = THRESHOLDS[key]
        ok = report["pass"][key]
        mark = "-" if ok is None else ("ĐẠT" if ok else "CHƯA ĐẠT")
        lines.append(f"{label:<26} {_percent(report['metrics'][key]):>14}   ngưỡng {op} {limit * 100:.0f}%   {mark}")
    lines.append("")
    for kind, data in report["by_kind"].items():
        if data["videos"]:
            lines.append(f"  {kind:<7} {data['videos']} video, đúng vị trí 1: {_percent(data['top1_rate'])}")
    if report["misses"]:
        lines.append("")
        lines.append("Dòng cần xem lại:")
        lines.extend(f"  dòng {item['line']}: {item['why']}" for item in report["misses"][:50])
    return "\n".join(lines)


async def run(gold_path: Path) -> tuple[dict, int]:
    from app.database import AsyncSessionLocal

    gold, blank = load_gold(gold_path.read_text(encoding="utf-8").splitlines())
    async with AsyncSessionLocal() as db:
        results, library = await load_results(db, gold)
    return measure(gold, results, library), blank


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Đo độ chính xác Tìm truyện qua video trên bộ video mẫu.")
    parser.add_argument("--gold", type=Path, default=Path("docs/lookup-gold.jsonl"))
    parser.add_argument("--json", action="store_true", help="In kết quả dạng JSON để so giữa các lần chạy")
    args = parser.parse_args(argv)
    try:
        report, blank = asyncio.run(run(args.gold))
    except (GoldError, FileNotFoundError) as error:
        print(f"Lỗi file mẫu: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({**report, "blank": blank}, ensure_ascii=False, indent=2))
    else:
        print(render(report, blank))
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    raise SystemExit(main())

"""Health report for the scraped Chinese text. Reads only.

    python -m scripts.check_raw_data              # quick: SQL counts only, seconds
    python -m scripts.check_raw_data --full       # also runs the ad filter over every chapter
    python -m scripts.check_raw_data --json       # machine-readable (the admin page uses the same data)
    python -m scripts.check_raw_data --stale-days 3 --novel 28

Exit code 1 when something needs attention (chapters cut short, flagged for refetch,
no fetch for longer than --stale-days, novels without cover), so a scheduled task can alert.
"""
import argparse
import asyncio
import json


def _lines(report: dict) -> list[str]:
    out = [
        f"Truyện: {report['novels']}  |  Chương: {report['chapters']}  |  có chữ gốc: "
        f"{report['chapters_with_raw']} ({report['raw_coverage_pct']}%)",
        f"Lần cào chữ gốc: đầu {report['first_raw_fetch']}  ->  cuối {report['last_raw_fetch']}"
        f"  ({report['days_since_last_raw_fetch']} ngày trước)",
        f"Truyện đang ra chưa cào lại > {report['stale_days']} ngày: {report['novels_not_refetched_in_days']}"
        f" / {report['ongoing_novels']}",
        f"Chương có dấu hiệu quảng cáo: {report['chapters_with_ad_signatures']}",
        f"Chương bị cắt (còn 本章未完 ở cuối): {report['chapters_marked_cut']}",
        f"Chương đang chờ cào lại: {report['chapters_flagged_refetch']}",
        f"Chương ngắn (< 400 ký tự): {report['short_chapters']}",
        f"Loại chương: {report['chapter_kinds']}"
        + ("" if report["kind_columns_migrated"] else "  (chưa chạy migration: cột kind chưa có)"),
        f"Truyện thiếu bìa: {len(report['novels_missing_cover'])}"
        + "".join(f"\n  - #{item['id']} {item['title']}" for item in report["novels_missing_cover"]),
    ]
    if report.get("full_scan"):
        scan = report["full_scan"]
        out += ["", "Quét toàn bộ bằng bộ lọc:",
                f"  đã đọc {scan['scanned']}, sẽ sửa {scan['chapters_with_ads_or_debris']}, "
                f"bị cắt {scan['chapters_cut_short']}, có ảnh {scan['chapters_with_images']}, "
                f"bỏ {scan['lines_removed']} dòng, ngắn sau khi lọc {scan['short_chapters_after_cleaning']}",
                f"  loại: {scan['kinds']}",
                "  dòng bị bỏ nhiều nhất:"]
        out += [f"    {count:>6}  {line}" for line, count in scan["most_common_removed_lines"]]
    return out


def needs_attention(report: dict) -> bool:
    return bool(report["chapters_marked_cut"] or report["chapters_flagged_refetch"]
                or report["novels_missing_cover"]
                or (report["days_since_last_raw_fetch"] or 0) > report["stale_days"])


async def run(arguments) -> int:
    from app.data_check import full_scan, quick_report
    from app.database import AsyncSessionLocal, engine
    from sqlalchemy import text
    async with AsyncSessionLocal() as db:
        if db.bind.dialect.name == "postgresql":
            await db.execute(text("SET TRANSACTION READ ONLY"))
        report = await quick_report(db, stale_days=arguments.stale_days)
        if arguments.full:
            report["full_scan"] = (await full_scan(db, arguments.novel)).as_dict()
    await engine.dispose()
    if arguments.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    else:
        print("\n".join(_lines(report)))
    return 1 if needs_attention(report) else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--full", action="store_true", help="quét toàn bộ chương bằng bộ lọc (chậm hơn)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--novel", type=int, help="giới hạn --full trong một truyện")
    parser.add_argument("--stale-days", type=int, default=7)
    return asyncio.run(run(parser.parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())

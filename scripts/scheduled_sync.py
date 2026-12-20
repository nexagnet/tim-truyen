"""One scheduled pass over the source: refresh catalogs and raw text, never translate.

    python -m scripts.scheduled_sync                  # up to 30 novels, most-read first
    python -m scripts.scheduled_sync --novels 10 --pause 20
    python -m scripts.scheduled_sync --dry-run        # only lists the order it would use

Meant for Windows Task Scheduler (deploy/windows/) or cron. Politeness to the source:
  - one novel at a time, one request at a time, at least CRAWLER_MIN_INTERVAL_SECONDS
    between requests (default 1 s, raise it with the env var) and --pause seconds between novels;
  - at most CRAWLER_MAX_RAW_PER_SYNC chapters fetched per novel per pass (default 60);
  - stops after --max-minutes so a slow source never makes passes overlap.
Order: novels readers use most (views, favourites, requests, ratings), then the source's
monthly ranking. Translation is never started here, whatever the auto-translate setting says.
Exit code: 0 all fine, 1 some novels failed or were left out, 2 nothing could run.
"""
import argparse
import asyncio
import json
import logging
import time


async def run(arguments) -> int:
    from sqlalchemy import func, select
    from app.crawler.auto_updater import auto_updater, priority_order
    from app.database import AsyncSessionLocal, engine, init_db
    from app.models import Novel
    await init_db()
    async with AsyncSessionLocal() as db:
        # Works taken down for copyright, or kept as info pages only, are not crawled (app/rights.py).
        query = priority_order(select(Novel.id, Novel.title_vi, Novel.title).where(Novel.visibility == "public", func.coalesce(Novel.source_name, "") != "nie"))
        if not arguments.include_finished:
            query = query.where((Novel.source_status.is_(None)) | (Novel.source_status != "completed"))
        rows = (await db.execute(query.limit(arguments.novels))).all()
    if arguments.dry_run:
        for position, row in enumerate(rows, 1):
            print(f"{position:>3}. #{row.id} {row.title_vi or row.title}")
        await engine.dispose()
        return 0
    started, results = time.monotonic(), []
    for position, row in enumerate(rows):
        if time.monotonic() - started > arguments.max_minutes * 60:
            results.append({"novel_id": row.id, "status": "skipped", "message": "hết thời gian của lượt"})
            continue
        result = await auto_updater.sync_single_novel(row.id, auto_translate=False)
        results.append({"novel_id": row.id, **{k: result.get(k) for k in
                                               ("status", "new_chapters", "raw_fetched", "raw_remaining", "message")}})
        print(f"#{row.id} {row.title_vi or row.title}: {result.get('status')} - {result.get('message')}", flush=True)
        if position < len(rows) - 1:
            await asyncio.sleep(arguments.pause)
    await engine.dispose()
    summary = {"novels": len(rows), "ok": sum(r["status"] == "success" for r in results),
               "partial": sum(r["status"] == "partial" for r in results),
               "failed": sum(r["status"] in ("error", "busy") for r in results),
               "skipped": sum(r["status"] == "skipped" for r in results),
               "raw_fetched": sum(r.get("raw_fetched") or 0 for r in results),
               "new_chapters": sum(r.get("new_chapters") or 0 for r in results)}
    print(json.dumps(summary, ensure_ascii=False))
    if not rows:
        return 2
    return 0 if summary["failed"] == summary["skipped"] == 0 else 1


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--novels", type=int, default=30, help="số truyện tối đa mỗi lượt")
    parser.add_argument("--pause", type=float, default=10.0, help="nghỉ giữa hai truyện (giây)")
    parser.add_argument("--max-minutes", type=float, default=50.0, help="dừng lượt sau ngần này phút")
    parser.add_argument("--include-finished", action="store_true", help="cào cả truyện đã hoàn thành")
    parser.add_argument("--dry-run", action="store_true", help="chỉ in thứ tự sẽ cào")
    arguments = parser.parse_args(argv)
    arguments.novels = max(1, min(arguments.novels, 500))
    arguments.pause = max(2.0, arguments.pause)
    return asyncio.run(run(arguments))


if __name__ == "__main__":
    raise SystemExit(main())

"""Clean chapters stored before the ad filter existed (dry run by default).

    python -m scripts.clean_raw_content                       # dry run: counts + examples, writes NOTHING
    python -m scripts.clean_raw_content --novel 28 --examples 10
    python -m scripts.clean_raw_content --report report.md    # dry run, full lists in a file to review
    python -m scripts.clean_raw_content --apply               # backup, then write
    python -m scripts.clean_raw_content --restore backups/clean-raw-YYYYmmddTHHMMSS.jsonl.gz

What --apply changes, per chapter, and nothing else:
  - content_raw: ad lines, "next page" prompts, HTML debris, source image markers removed
    (app/crawler/cleaner.py + app/crawler/ad_patterns.toml); raw_hash recomputed;
  - kind: story / notice / image (skipped where an admin set it by hand);
  - needs_refetch: true for chapters that are page one of several, so the next
    sync fetches them whole before anything translates them.
Translations, status and source_changed are never touched: removing ads is not a
source change. Before the first write it runs the additive migration (three new
columns) and saves every row it is about to change, so --restore can put it back.

On Postgres the dry run opens a READ ONLY transaction: it cannot write even by
mistake. Run --apply only after a database backup: python scripts/backup_neon.py backup --out <folder>.
"""
import argparse
import asyncio
import gzip
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

WRITE_BATCH = 200


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def _read_only(db):
    from sqlalchemy import text
    if db.bind.dialect.name == "postgresql":
        await db.execute(text("SET TRANSACTION READ ONLY"))


def _example(row, cleaned, kind) -> str:
    lines = [f"--- #{row.id} truyện {row.novel_id} chương {row.chapter_index} «{row.chapter_title_raw}» -> {kind}"
             + ("  [BỊ CẮT: cần cào lại]" if cleaned.truncated else "")]
    lines += [f"  - bỏ: {line[:100]}" for line in cleaned.removed[:8]]
    if len(cleaned.removed) > 8:
        lines.append(f"  … và {len(cleaned.removed) - 8} dòng nữa")
    lines += [f"  ~ sửa: {before[:60]}  =>  {after[:60]}" for before, after in cleaned.edited[:3]]
    if cleaned.images:
        lines.append(f"  ~ gỡ {cleaned.images} mã ảnh [[[cp|…]]]")
    return "\n".join(lines)


async def dry_run(arguments) -> int:
    from app.data_check import ScanStats, iter_chapters, scan_row
    from app.database import AsyncSessionLocal, engine
    stats, examples, cut, notices = ScanStats(), [], [], []
    async with AsyncSessionLocal() as db:
        await _read_only(db)
        async for row in iter_chapters(db, arguments.novel):
            cleaned, kind = scan_row(stats, row)
            if cleaned.truncated:
                cut.append(f"#{row.id} truyện {row.novel_id} chương {row.chapter_index} «{row.chapter_title_raw}»")
            if kind != "story":
                notices.append(f"#{row.id} truyện {row.novel_id} chương {row.chapter_index} [{kind}] "
                               f"«{row.chapter_title_raw}» ({len(cleaned.text)} ký tự)")
            if cleaned.changed and (arguments.report or len(examples) < arguments.examples):
                examples.append(_example(row, cleaned, kind))
            if stats.scanned % 5000 == 0:
                print(f"  … đã đọc {stats.scanned} chương", file=sys.stderr)
    await engine.dispose()
    summary = stats.as_dict()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\nChương bị cắt (cần cào lại): {len(cut)}")
    for line in cut[:20]:
        print("  " + line)
    print(f"\nChương không phải truyện: {len(notices)}")
    for line in notices[:40]:
        print("  " + line)
    print(f"\nVí dụ trước/sau ({min(len(examples), arguments.examples)} / {stats.changed}):")
    for block in examples[:arguments.examples]:
        print(block)
    if arguments.report:
        Path(arguments.report).write_text("\n".join([
            "# Chạy thử dọn dữ liệu raw (không ghi gì)", "", "```json",
            json.dumps(summary, ensure_ascii=False, indent=2), "```", "",
            f"## Chương bị cắt ({len(cut)})", "", *[f"- {line}" for line in cut], "",
            f"## Chương không phải truyện ({len(notices)})", "", *[f"- {line}" for line in notices], "",
            f"## Mọi chương sẽ đổi ({len(examples)})", "", "```", *examples, "```", ""]), encoding="utf-8")
        print(f"\nĐã ghi báo cáo đầy đủ: {arguments.report}")
    print("\nCHẠY THỬ: không ghi gì. Thêm --apply để ghi (nhớ sao lưu database trước).")
    return 0


async def apply(arguments) -> int:
    from sqlalchemy import update
    from app.crawler.cleaner import classify_chapter, clean_content
    from app.data_check import iter_chapters
    from app.database import AsyncSessionLocal, engine, init_db
    from app.models import Chapter
    await init_db()  # additive migration: kind, kind_manual, needs_refetch
    backup_dir = Path(arguments.backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / f"clean-raw-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}.jsonl.gz"
    columns = (Chapter.id, Chapter.novel_id, Chapter.chapter_index, Chapter.chapter_title_raw,
               Chapter.content_raw, Chapter.raw_hash, Chapter.kind, Chapter.kind_manual, Chapter.needs_refetch)
    pending, written, cut = [], 0, 0
    async with AsyncSessionLocal() as reader, AsyncSessionLocal() as writer:
        with gzip.open(backup, "wt", encoding="utf-8") as saved:
            async def flush():
                nonlocal written
                for old, values in pending:
                    # Saved first, written second: a crash never leaves a change without its backup.
                    saved.write(json.dumps(old, ensure_ascii=False) + "\n")
                saved.flush()
                for old, values in pending:
                    await writer.execute(update(Chapter).where(Chapter.id == old["id"]).values(**values))
                await writer.commit()
                written += len(pending)
                pending.clear()
                print(f"  … đã ghi {written} chương", file=sys.stderr)

            async for row in iter_chapters(reader, arguments.novel, columns=columns):
                cleaned = clean_content(row.content_raw)
                kind = row.kind if row.kind_manual else classify_chapter(row.chapter_title_raw, row.content_raw)
                values = {}
                if cleaned.changed and cleaned.text.strip():
                    values.update(content_raw=cleaned.text, raw_hash=_digest(cleaned.text))
                if kind != row.kind:
                    values["kind"] = kind
                if cleaned.truncated and not row.needs_refetch:
                    values["needs_refetch"] = True
                    cut += 1
                if not values:
                    continue
                pending.append(({"id": row.id, "novel_id": row.novel_id, "content_raw": row.content_raw,
                                 "raw_hash": row.raw_hash, "kind": row.kind,
                                 "needs_refetch": bool(row.needs_refetch)}, values))
                if len(pending) >= WRITE_BATCH:
                    await flush()
            if pending:
                await flush()
    await engine.dispose()
    print(f"Đã ghi {written} chương ({cut} đánh dấu cần cào lại). Bản sao trước khi ghi: {backup}")
    return 0


async def restore(arguments) -> int:
    from sqlalchemy import update
    from app.database import AsyncSessionLocal, engine
    from app.models import Chapter
    count = 0
    async with AsyncSessionLocal() as db:
        with gzip.open(arguments.restore, "rt", encoding="utf-8") as saved:
            for line in saved:
                old = json.loads(line)
                await db.execute(update(Chapter).where(Chapter.id == old["id"]).values(
                    content_raw=old["content_raw"], raw_hash=old["raw_hash"], kind=old["kind"],
                    needs_refetch=old["needs_refetch"]))
                count += 1
                if count % WRITE_BATCH == 0:
                    await db.commit()
        await db.commit()
    await engine.dispose()
    print(f"Đã khôi phục {count} chương từ {arguments.restore}.")
    return 0


def parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="ghi vào database (mặc định chỉ chạy thử)")
    parser.add_argument("--restore", metavar="FILE", help="ghi lại nội dung cũ từ một bản sao --apply")
    parser.add_argument("--novel", type=int, help="chỉ một truyện (id)")
    parser.add_argument("--examples", type=int, default=15, help="số ví dụ trước/sau in ra")
    parser.add_argument("--report", metavar="FILE", help="ghi báo cáo chạy thử đầy đủ (markdown)")
    parser.add_argument("--backup-dir", default="backups", help="thư mục lưu bản sao trước khi ghi")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    arguments = parse(argv)
    if arguments.apply and arguments.restore:
        print("Chọn --apply hoặc --restore, không cả hai.", file=sys.stderr)
        return 2
    runner = restore if arguments.restore else apply if arguments.apply else dry_run
    return asyncio.run(runner(arguments))


if __name__ == "__main__":
    raise SystemExit(main())

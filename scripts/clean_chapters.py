"""Strip share/ad lines (e.g. "分享到Facebook脸书") and repeated leading titles from stored chapters.

    python -m scripts.clean_chapters            # dry run: counts only, writes nothing
    python -m scripts.clean_chapters --apply    # write the cleaned text

Back up the database first (docs/BACKUP.md). No translation and no network call is involved.
"""
import argparse
import asyncio


async def main(apply: bool) -> None:
    from app.database import AsyncSessionLocal
    from app.maintenance import clean_chapter_text

    async with AsyncSessionLocal() as db:
        report = await clean_chapter_text(db, apply=apply)
    verb = "Đã sửa" if apply else "Sẽ sửa (chạy thử, chưa ghi gì)"
    print(f"Đã quét {report['scanned']} chương. {verb}: {report['raw_changed']} bản gốc, {report['vi_changed']} bản dịch.")
    for novel_id, count in sorted(report["novels"].items()):
        print(f"    truyện #{novel_id}: {count} chương")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true")
    asyncio.run(main(parser.parse_args().apply))

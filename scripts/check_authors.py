"""List authors credited on several differently-named novels, for an admin to review.

    python -m scripts.check_authors [--min 3]

Read-only: it reports, it never edits.
"""
import argparse
import asyncio


async def main(minimum: int) -> int:
    from app.database import AsyncSessionLocal
    from app.maintenance import shared_author_report

    async with AsyncSessionLocal() as db:
        report = await shared_author_report(db, minimum)
    for item in report:
        print(f"{item['author']}  ({item['works']} truyện khác tên)")
        for novel in item["novels"]:
            print(f"    #{novel['id']} {novel['title_vi'] or novel['title']}  {novel['source_url']}")
    print(f"{len(report)} tác giả cần xem lại.")
    return len(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--min", type=int, default=2, help="smallest number of differently-named works to report")
    asyncio.run(main(parser.parse_args().min))

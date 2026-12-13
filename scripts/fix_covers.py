"""Fill in missing covers (dry run by default).

    python -m scripts.fix_covers            # shows what it would do, writes nothing
    python -m scripts.fix_covers --apply    # writes cover_url
    python -m scripts.fix_covers --offline  # skip the source, use the default cover only

For each novel with no cover it asks the source again (the novel's info page, the same
fetch as "Thêm Link Cào", rate-limited and fail-closed). If the source now has a cover,
that URL is saved. If it has none, or cannot be reached, the novel gets the default
cover: /covers/default/{id}.svg, an SVG with its title (app/covers.py). A later run with
the source reachable replaces a default cover with the real one (--retry-defaults).
"""
import argparse
import asyncio


async def run(arguments) -> int:
    from sqlalchemy import or_, select
    from app.covers import DEFAULT_COVER_PREFIX, default_cover_url
    from app.crawler import get_crawler
    from app.database import AsyncSessionLocal, engine, init_db
    from app.models import Novel
    if arguments.apply:
        await init_db()
    missing = (Novel.cover_url.is_(None)) | (Novel.cover_url == "")
    if arguments.retry_defaults:
        missing = or_(missing, Novel.cover_url.like(DEFAULT_COVER_PREFIX + "%"))
    async with AsyncSessionLocal() as db:
        # Taken-down works are not fetched from the source again (app/rights.py).
        novels = (await db.execute(select(Novel).where(missing, Novel.visibility == "public")
                                   .order_by(Novel.id))).scalars().all()
        print(f"{len(novels)} truyện thiếu bìa{' (tính cả bìa mặc định)' if arguments.retry_defaults else ''}.")
        for novel in novels:
            cover, why = "", "bỏ qua nguồn (--offline)"
            if not arguments.offline:
                try:
                    info = await get_crawler(novel.source_url).get_novel_info(novel.source_url)
                    cover = info.get("cover_url") or ""
                    why = "nguồn có bìa" if cover else "nguồn không có bìa"
                except Exception as error:  # noqa: BLE001 - one unreachable source must not stop the rest
                    why = f"không lấy được từ nguồn ({type(error).__name__})"
            new = cover or default_cover_url(novel.id)
            if new == novel.cover_url:
                print(f"  #{novel.id} {novel.title}: giữ nguyên ({why})")
                continue
            print(f"  #{novel.id} {novel.title}: {why} -> {new}")
            if arguments.apply:
                novel.cover_url = new
        if arguments.apply:
            await db.commit()
            print("Đã ghi.")
        else:
            print("CHẠY THỬ: không ghi gì. Thêm --apply để ghi.")
    await engine.dispose()
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--offline", action="store_true", help="không hỏi nguồn, chỉ dùng bìa mặc định")
    parser.add_argument("--retry-defaults", action="store_true", help="hỏi lại nguồn cho truyện đang dùng bìa mặc định")
    return asyncio.run(run(parser.parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())

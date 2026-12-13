"""Write the library as JSONL for the radar (viral-novel-radar).

    python -m scripts.export_catalog --out catalog.jsonl --site-url https://example.org

One line per novel: Chinese title, Vietnamese title, author, blurb, source URL, and how many
chapters are translated, with the public address. The radar matches video titles against it
and links only novels that really have a translation. No network, no translation; the only write is the
"radar last called" stamp shown on the admin pages.
"""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from sqlalchemy import select


async def export(out: Path, site_url: str = "") -> int:
    from app import config
    from app.database import AsyncSessionLocal
    from app.models import Novel
    from app.proposals import catalog_row

    site_url = site_url or config.SITE_URL
    async with AsyncSessionLocal() as db:
        # Works taken down for copyright (or kept as info pages) are not offered to the radar.
        novels = (await db.execute(select(Novel).where(Novel.visibility == "public").order_by(Novel.id))).scalars().all()
        lines = [json.dumps(catalog_row(n, site_url), ensure_ascii=False) + "\n" for n in novels]
        from app import links
        await links.touch(db, "radar")   # the admin pages show when the radar last read the catalog
        await db.commit()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text("".join(lines), encoding="utf-8")
    os.replace(tmp, out)
    return len(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=Path("catalog.jsonl"))
    parser.add_argument("--site-url", default="", help="Public site address; defaults to SITE_URL.")
    args = parser.parse_args(argv)
    count = asyncio.run(export(args.out, args.site_url))
    print(f"{count} truyện -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

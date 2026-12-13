"""Write the opening text of each novel for the radar's character-name catalog (viral-novel-radar).

    python -m scripts.export_excerpts --out data/excerpts.jsonl --chars 4000

One line per public novel that has raw chapter text: {"url": source URL, "text": first chapters}. The radar's
`vnradar characters --text` keeps only character names that really occur in this text. Read only: no network,
no translation, no writes. Works taken down for copyright are skipped (rights.readable()).
"""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from sqlalchemy import select


async def export(out: Path, chars: int = 4000, chapters: int = 5) -> int:
    from app import rights
    from app.database import AsyncSessionLocal
    from app.models import Chapter, Novel

    lines = []
    async with AsyncSessionLocal() as db:
        novels = (await db.execute(select(Novel.id, Novel.source_url).where(rights.readable())
                                   .order_by(Novel.id))).all()
        for novel_id, url in novels:
            texts = (await db.execute(
                select(Chapter.content_raw).where(Chapter.novel_id == novel_id, Chapter.kind == "story",
                                                  Chapter.content_raw.is_not(None), Chapter.content_raw != "")
                .order_by(Chapter.chapter_index).limit(chapters))).scalars().all()
            text = "\n".join(t.strip() for t in texts)[:chars]
            if url and text.strip():
                lines.append(json.dumps({"url": url, "text": text}, ensure_ascii=False) + "\n")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text("".join(lines), encoding="utf-8")
    os.replace(tmp, out)
    return len(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=Path("excerpts.jsonl"))
    parser.add_argument("--chars", type=int, default=4000, help="Characters kept per novel.")
    parser.add_argument("--chapters", type=int, default=5, help="First N story chapters read per novel.")
    args = parser.parse_args(argv)
    count = asyncio.run(export(args.out, args.chars, args.chapters))
    print(f"{count} truyện có đoạn đầu -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

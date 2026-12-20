"""Load a story written by NIE into the library (no network, no translation).

    python -m scripts.import_ai_story story.json

`story.json` is NIE's `nie-web-export/1` file (GET /api/v1/writing/projects/{id}/export?format=json).
Running it again with a longer export updates the story and adds the new chapters. Chapters NIE marks
needs_review are not published. Details: docs/TRUYEN-AI.md.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path


async def run(path: Path) -> dict:
    from app.database import AsyncSessionLocal, init_db
    from app.ai_stories import import_story

    data = json.loads(path.read_text(encoding="utf-8"))
    await init_db()
    async with AsyncSessionLocal() as db:
        return await import_story(db, data)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=Path)
    args = parser.parse_args(argv)
    try:
        result = asyncio.run(run(args.file))
    except (ValueError, OSError) as error:
        print(f"Lỗi: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

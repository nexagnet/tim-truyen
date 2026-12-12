"""Load the radar's proposals (JSONL) into the review queue.

    python -m scripts.import_proposals proposals.jsonl

Adds rows with status "proposed" and nothing else: no crawl, no translation. The same
validation as the admin route applies (HTTPS, allowlisted host). Review them at /admin/proposals.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path


async def run(path: Path) -> dict:
    from app.database import AsyncSessionLocal, init_db
    from app import proposals as proposals_module
    from app.proposals import add_proposals

    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    await init_db()
    result = {"added": 0, "existing": 0, "in_library": 0, "invalid": []}
    async with AsyncSessionLocal() as db:
        for start in range(0, len(rows), proposals_module.MAX_ROWS):
            part = await add_proposals(db, rows[start:start + proposals_module.MAX_ROWS])
            for key in ("added", "existing", "in_library"):
                result[key] += part[key]
            result["invalid"] += [{**e, "index": e["index"] + start} for e in part["invalid"]]
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(asyncio.run(run(args.file)), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

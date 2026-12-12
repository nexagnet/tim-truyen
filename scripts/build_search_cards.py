"""Write the Vietnamese search card for novels that have none (manual, paid).

Calls DeepSeek once per novel, about 600 input and 150 output tokens each, so a
149-novel library costs a few US cents. It never translates a chapter. Run it
on the machine that holds APIKEY_DEEPSEEK and the database URL:

    python -m scripts.build_search_cards --dry-run
    python -m scripts.build_search_cards --limit 50
    python -m scripts.build_search_cards --refresh-stale   # synopsis changed
"""
import argparse
import asyncio
import sys

from sqlalchemy import select

from app import config
from app.database import AsyncSessionLocal, init_db
from app.models import NovelCard
from app.search import cards
from app.translator.deepseek import DeepSeekTranslator

CONCURRENCY = 3


async def build(limit, dry_run, refresh_stale):
    await init_db()
    async with AsyncSessionLocal() as db:
        todo = await cards.novels_needing_cards(db, limit, refresh_stale)
    print(f"{len(todo)} novel(s) need a card (limit {limit}).")
    if dry_run or not todo:
        return 0
    if not config.APIKEY_DEEPSEEK:
        print("APIKEY_DEEPSEEK is not set.", file=sys.stderr)
        return 2
    translator, gate = DeepSeekTranslator(), asyncio.Semaphore(CONCURRENCY)
    totals = {"in": 0, "out": 0, "done": 0, "failed": 0}

    async def one(novel):
        async with gate:
            try:
                result = await translator.complete(cards.build_messages(novel))
            except Exception as exc:  # one bad novel must not stop the batch
                totals["failed"] += 1
                print(f"  skip {novel.id}: {type(exc).__name__}", file=sys.stderr)
                return None
        text = cards.clean_card(result.content)
        if not text:
            totals["failed"] += 1
            return None
        totals["in"] += result.prompt_tokens
        totals["out"] += result.completion_tokens
        return novel.id, text, cards.source_hash(novel), result.model

    results = [r for r in await asyncio.gather(*(one(n) for n in todo)) if r]
    async with AsyncSessionLocal() as db:
        existing = {c.novel_id: c for c in (await db.scalars(select(NovelCard))).all()}
        for novel_id, text, digest, model in results:
            row = existing.get(novel_id)
            if row is None:
                db.add(NovelCard(novel_id=novel_id, card=text, source_hash=digest, model=model))
            else:
                row.card, row.source_hash, row.model = text, digest, model
        await db.commit()
    totals["done"] = len(results)
    cost = (totals["in"] * config.DEEPSEEK_INPUT_USD_PER_MILLION
            + totals["out"] * config.DEEPSEEK_OUTPUT_USD_PER_MILLION) / 1_000_000
    print(f"Wrote {totals['done']} card(s), {totals['failed']} failed; "
          f"{totals['in']} in / {totals['out']} out tokens, about ${cost:.4f}.")
    return 0 if not totals["failed"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--dry-run", action="store_true", help="count only, call nothing")
    parser.add_argument("--refresh-stale", action="store_true")
    args = parser.parse_args()
    return asyncio.run(build(max(1, args.limit), args.dry_run, args.refresh_stale))


if __name__ == "__main__":
    raise SystemExit(main())

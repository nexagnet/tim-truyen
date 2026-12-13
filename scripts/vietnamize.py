"""Give novels a Vietnamese title and synopsis (manual, paid, with a spending cap).

Three steps, each one explicit:

    python -m scripts.vietnamize                          # list who needs it and the estimated cost; no API call
    python -m scripts.vietnamize --preview --limit 5      # ask DeepSeek, print the result, write NOTHING
    python -m scripts.vietnamize --apply --limit 20       # ask DeepSeek and write title_vi / description_vi
    python -m scripts.vietnamize --apply --max-cost-usd 0.25 --unihan Unihan_Readings.txt

It never translates a chapter. The address of a renamed novel changes with its title; the old address
redirects (301) to the new one. Run it on the machine that holds APIKEY_DEEPSEEK and the database URL.
"""
import argparse
import asyncio
import sys
from pathlib import Path

CONCURRENCY = 3


async def main(arguments) -> int:
    from app import config, titles
    from app.database import AsyncSessionLocal, init_db
    from app.hanviet import Readings
    from app.translator.deepseek import DeepSeekTranslator

    await init_db()
    async with AsyncSessionLocal() as db:
        todo = await titles.candidates(db, arguments.limit)
    cost = titles.estimate_cost_usd(len(todo))
    print(f"{len(todo)} truyện cần tên tiếng Việt (giới hạn {arguments.limit}); ước tính ${cost:.3f}.")
    if not (arguments.preview or arguments.apply) or not todo:
        for novel in todo[:20]:
            print(f"  #{novel.id} {novel.title}")
        return 0
    if cost > arguments.max_cost_usd:
        print(f"Vượt trần ${arguments.max_cost_usd:.2f}: giảm --limit hoặc tăng --max-cost-usd.", file=sys.stderr)
        return 3
    if not config.APIKEY_DEEPSEEK:
        print("APIKEY_DEEPSEEK chưa được đặt.", file=sys.stderr)
        return 2
    readings = Readings.from_unihan(Path(arguments.unihan)) if arguments.unihan else Readings()
    translator, gate = DeepSeekTranslator(), asyncio.Semaphore(CONCURRENCY)
    spent = {"in": 0, "out": 0}

    async def one(novel):
        async with gate:
            try:
                result = await translator.complete(titles.build_messages(novel, readings.read(novel.title)))
            except Exception as error:  # one bad novel must not stop the batch
                print(f"  bỏ qua #{novel.id}: {type(error).__name__}", file=sys.stderr)
                return None
        spent["in"] += result.prompt_tokens
        spent["out"] += result.completion_tokens
        parsed = titles.parse_reply(result.content)
        if parsed is None:
            print(f"  bỏ qua #{novel.id}: câu trả lời không dùng được", file=sys.stderr)
        return (novel, *parsed) if parsed else None

    results = [item for item in await asyncio.gather(*(one(n) for n in todo)) if item]
    for novel, title_vi, description_vi in results:
        print(f"#{novel.id} {novel.title}\n    -> {title_vi}\n    {description_vi[:120]}")
    if arguments.apply:
        async with AsyncSessionLocal() as db:
            for novel, title_vi, description_vi in results:
                await titles.apply(db, novel.id, title_vi, description_vi)
    actual = (spent["in"] * config.DEEPSEEK_INPUT_USD_PER_MILLION + spent["out"] * config.DEEPSEEK_OUTPUT_USD_PER_MILLION) / 1_000_000
    verb = "Đã ghi" if arguments.apply else "Xem thử (chưa ghi)"
    print(f"{verb} {len(results)}/{len(todo)} truyện. Token: {spent['in']} vào, {spent['out']} ra, chi phí thực khoảng ${actual:.4f}.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--preview", action="store_true", help="call DeepSeek and print, write nothing")
    parser.add_argument("--apply", action="store_true", help="call DeepSeek and save the titles and synopses")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--max-cost-usd", type=float, default=0.5, help="refuse to start above this estimated cost")
    parser.add_argument("--unihan", help="path to Unihan_Readings.txt for Hán Việt hints (optional)")
    sys.exit(asyncio.run(main(parser.parse_args())))

"""Weekly "new chapters" email for readers who opted in. Run on the home PC, never on Render.

    python -m scripts.send_digest              # dry run: prints who would get what
    python -m scripts.send_digest --send       # really sends (needs MAIL_FROM and RESEND_API_KEY or BREVO_API_KEY)
    python -m scripts.send_digest --send --max 50

It only reads translated chapters that already exist; it never translates anything.
"""
import argparse
import asyncio


async def main(send: bool, limit: int) -> None:
    from app import config, digest, mailer
    from app.database import AsyncSessionLocal, init_db

    await init_db()
    site = config.SITE_URL
    if send and not (site and mailer.enabled()):
        raise SystemExit("Cần SITE_URL và khoá email (MAIL_FROM + RESEND_API_KEY hoặc BREVO_API_KEY) để gửi thật.")
    async with AsyncSessionLocal() as db:
        digests = await digest.build_digests(db, limit)
        for entry in digests:
            print(f"user #{entry['user_id']}: " + ", ".join(f"{i['title']} (+{i['new_chapters']})" for i in entry["items"]))
        if send:
            print(f"Đã gửi {await digest.send_digests(db, digests, site)}/{len(digests)} thư.")
        else:
            print(f"{len(digests)} thư sẽ được gửi (chạy lại với --send để gửi thật).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send", action="store_true")
    parser.add_argument("--max", type=int, default=200, help="most readers to consider in one run")
    arguments = parser.parse_args()
    asyncio.run(main(arguments.send, arguments.max))

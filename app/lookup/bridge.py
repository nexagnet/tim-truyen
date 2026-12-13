"""Cầu nối trên máy ở nhà: nhận yêu cầu giải gấp từ Neon, gọi radar, ghi kết quả.

    python -m app.lookup.bridge run [--once] [--interval 20]
    python -m app.lookup.bridge import duong-dan/ket-qua.jsonl

Chạy trên PC với DATABASE_URL trỏ Neon, như worker dịch. Không chạy trên Render:
Render không mở được YouTube/TikTok. Lệnh giải lấy từ biến LOOKUP_SOLVER_CMD,
ví dụ `vnradar solve --json`; link video được thêm vào cuối lệnh, không qua shell.
Lệnh phải in ra một object JSON đúng khuôn mục 12.3 của docs/TIM-TRUYEN-QUA-VIDEO.md.
"""
import argparse
import asyncio
import datetime
import json
import logging
import os
import shlex
import socket
import sys
import uuid

from sqlalchemy import or_, select, update

from app.database import AsyncSessionLocal, init_db
from app import links
from app.lookup import importer
from app.lookup.models import LookupRequest, utcnow

logger = logging.getLogger("lookup.bridge")

LEASE = datetime.timedelta(minutes=10)
MAX_ATTEMPTS = 3
SOLVER_TIMEOUT = 480          # giây cho một video (tải phụ đề, nghe, khớp)
MAX_OUTPUT = 2_000_000


async def claim(db, owner: str, now=None) -> LookupRequest | None:
    """Nhận một yêu cầu: đang chờ, hoặc đang làm mà lease đã hết. Cũ trước."""
    now = now or utcnow()
    candidates = (await db.execute(
        select(LookupRequest.id).where(or_(
            LookupRequest.status == "queued",
            (LookupRequest.status == "working") & (LookupRequest.lease_until < now),
        )).order_by(LookupRequest.requested_at, LookupRequest.id).limit(5)
    )).scalars().all()
    for request_id in candidates:
        taken = await db.execute(
            update(LookupRequest)
            .where(LookupRequest.id == request_id, or_(
                LookupRequest.status == "queued",
                (LookupRequest.status == "working") & (LookupRequest.lease_until < now)))
            .values(status="working", lease_owner=owner, lease_until=now + LEASE,
                    attempts=LookupRequest.attempts + 1, updated_at=now))
        await db.commit()
        if taken.rowcount:
            return await db.get(LookupRequest, request_id, populate_existing=True)
    return None


async def run_solver(command: list[str], url: str, timeout=SOLVER_TIMEOUT) -> dict:
    process = await asyncio.create_subprocess_exec(
        *command, url, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise RuntimeError("lệnh giải chạy quá lâu")
    if process.returncode != 0:
        tail = stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
        raise RuntimeError(f"lệnh giải lỗi {process.returncode}: {tail[0][:200]}")
    if len(stdout) > MAX_OUTPUT:
        raise RuntimeError("lệnh giải in quá nhiều")
    try:
        data = json.loads(stdout.decode("utf-8"))
    except ValueError:
        raise RuntimeError("lệnh giải không in JSON")
    if not isinstance(data, dict):
        raise RuntimeError("lệnh giải phải in một object JSON")
    return data


async def finish(db, request: LookupRequest, owner: str, data: dict | None, error: str | None):
    """Ghi kết quả của một yêu cầu đã nhận, nếu lease vẫn là của mình."""
    current = await db.get(LookupRequest, request.id, populate_existing=True)
    if current is None or current.lease_owner != owner or current.status != "working":
        return False
    now = utcnow()
    if data is not None:
        try:
            row = importer.parse_row(data)
        except importer.RowError as problem:
            error = f"kết quả sai khuôn: {problem}"
        else:
            if row["platform"] != current.platform:
                error = "kết quả khác nền tảng"
            else:
                async with db.begin_nested():
                    await importer.apply_row(db, row, source="live")
                if current.video_id.startswith("s:") and not row["video_id"].startswith("s:"):
                    current.resolved_video_id = row["video_id"]
                current.status, current.last_error = "done", None
    if error is not None:
        current.last_error = error[:500]
        current.status = "failed" if current.attempts >= MAX_ATTEMPTS else "queued"
    current.lease_owner, current.lease_until, current.updated_at = None, None, now
    await db.commit()
    return current.status == "done"


async def work_once(command: list[str], owner: str) -> bool:
    async with AsyncSessionLocal() as db:
        await links.touch(db, "lookup_bridge")
        await db.commit()
        request = await claim(db, owner)
        if request is None:
            return False
        url = request.url
    data, error = None, None
    try:
        data = await run_solver(command, url)
    except (RuntimeError, OSError) as problem:
        error = str(problem)
    async with AsyncSessionLocal() as db:
        await finish(db, request, owner, data, error)
    logger.info("Đã xử lý %s:%s (%s)", request.platform, request.video_id, error or "xong")
    return True


def solver_command() -> list[str]:
    raw = os.environ.get("LOOKUP_SOLVER_CMD", "").strip()
    if not raw:
        raise SystemExit("Chưa đặt LOOKUP_SOLVER_CMD (ví dụ: vnradar solve --json)")
    return shlex.split(raw, posix=os.name != "nt")


async def run(once: bool, interval: float):
    command = solver_command()
    await init_db()
    owner = f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
    logger.info("Cầu nối tìm truyện chạy với tên %s", owner)
    while True:
        worked = await work_once(command, owner)
        if once:
            return
        if not worked:
            await asyncio.sleep(interval)


async def import_file(path: str) -> dict:
    await init_db()
    with open(path, encoding="utf-8") as handle:
        lines = handle.readlines()
    async with AsyncSessionLocal() as db:
        report = await importer.import_lines(db, lines, source="pre")
        await links.touch(db, "lookup_bridge")
        await db.commit()
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m app.lookup.bridge")
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run", help="nhận yêu cầu giải gấp và gọi radar")
    run_parser.add_argument("--once", action="store_true")
    run_parser.add_argument("--interval", type=float, default=20.0)
    import_parser = sub.add_parser("import", help="nạp JSONL video giải trước và link từ radar")
    import_parser.add_argument("path")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if args.command == "run":
        asyncio.run(run(args.once, args.interval))
        return 0
    report = asyncio.run(import_file(args.path))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["rejected"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

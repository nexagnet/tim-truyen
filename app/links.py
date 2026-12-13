"""Which outside systems are connected right now, judged only by their last call recorded in the database.

Nothing here pings anyone. The PC is judged by the translation worker's lease (it renews every few
seconds while the worker runs), the radar by its last call into the proposals API or catalog export,
and the writing engine (NIE) by its own stamp; NIE writes none yet, so it reads "chưa nối".
"""
from datetime import datetime, timedelta

from sqlalchemy import func, select

from app.auth import utcnow
from app.database import dialect_insert
from app.models import NovelProposal, SystemSetting
from app.translator.job_models import WorkerLease
from app.translator.jobs import LEASE_SECONDS  # last heartbeat = expiry minus this

PREFIX = "link_seen:"
FRESH = timedelta(hours=24)    # green: called within a day
STALE = timedelta(hours=72)    # yellow up to three days, red after that
SYSTEMS = (("pc", "PC ở nhà (worker)"), ("radar", "Radar video viral"), ("lookup_bridge", "Cầu nối tìm truyện (PC)"),
           ("nie", "Hệ thống tự viết truyện (NIE)"))


async def touch(db, name: str) -> None:
    """Record that system `name` just called in. The caller commits."""
    await db.execute(dialect_insert(SystemSetting).values(key=PREFIX + name, value=utcnow().isoformat())
                     .on_conflict_do_update(index_elements=["key"], set_={"value": utcnow().isoformat()}))


def age_text(delta: timedelta) -> str:
    seconds = max(int(delta.total_seconds()), 0)
    if seconds < 90:
        return "vừa xong"
    if seconds < 5400:
        return f"{round(seconds / 60)} phút trước"
    if seconds < 172800:
        return f"{round(seconds / 3600)} giờ trước"
    return f"{seconds // 86400} ngày trước"


def judge(seen: datetime | None, now: datetime) -> dict:
    """Colour and wording for one system from its last call."""
    if seen is None:
        return {"level": "none", "dot": "", "state": "Chưa nối", "seen_at": None, "age": None}
    age = now - seen
    level, dot, state = (("ok", "jade", "Đang nối") if age <= FRESH
                         else ("stale", "amber", "Lâu chưa thấy") if age <= STALE
                         else ("dead", "red", "Mất kết nối"))
    return {"level": level, "dot": dot, "state": state, "seen_at": seen, "age": age_text(age)}


async def _stamp(db, name: str) -> datetime | None:
    raw = await db.scalar(select(SystemSetting.value).where(SystemSetting.key == PREFIX + name))
    try:
        stamp = datetime.fromisoformat(raw) if raw else None
    except ValueError:
        stamp = None
    # Older calls left only their rows: a proposal from this origin counts as a call too.
    created = await db.scalar(select(func.max(NovelProposal.created_at)).where(NovelProposal.origin == name))
    return max((s for s in (stamp, created) if s), default=None)


async def link_status(db) -> list[dict]:
    now = utcnow()
    lease = await db.scalar(select(WorkerLease.expires_at).where(WorkerLease.id == 1))
    seen = {"pc": lease - timedelta(seconds=LEASE_SECONDS) if lease else None}
    for name, _ in SYSTEMS[1:]:
        seen[name] = await _stamp(db, name)
    result = []
    for name, label in SYSTEMS:
        item = judge(seen[name], now)
        if name == "pc" and lease and lease > now:
            item.update(level="ok", dot="jade", state="Đang chạy", age="đang kết nối")
        result.append({"name": name, "label": label, **item})
    return result

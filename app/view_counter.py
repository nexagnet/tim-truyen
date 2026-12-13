"""Reader counts kept in memory and written to the database in one short transaction.

Counting a view used to cost two to four statements and a commit on every page, so
every reader kept the free Neon compute awake (100 CU-hours a month, about 13 hours
a day at 0.25 CU). With VIEW_FLUSH_SECONDS set, views are deduplicated in memory
(one per visitor per novel per day, as before) and flushed every N seconds and when
the process stops, so the database wakes once per interval instead of once per reader.

The single uvicorn worker (see Dockerfile) is what makes an in-process counter correct.
A restart forgets who was already counted today, so a reader who returns after the free
instance slept can be counted twice; the totals are a reader count, not an invoice.
"""
import asyncio
import datetime
import logging
from collections import Counter

from sqlalchemy import func, select, update

from app import config
from app.database import AsyncSessionLocal, dialect_insert
from app.models import Novel, NovelDailyView

logger = logging.getLogger(__name__)

# Above this many (visitor, novel) pairs in one day the dedup memory is dropped and
# counting goes on; the worst case is a few duplicate views, never unbounded memory.
MAX_SEEN = 200_000


def utc_today() -> datetime.date:
    return datetime.datetime.now(datetime.timezone.utc).date()


class ViewBatcher:
    def __init__(self):
        self.day = None
        self.seen: set[tuple[str, int]] = set()
        self.pending: Counter = Counter()  # (novel_id, day) -> views
        self.lock = asyncio.Lock()

    def add(self, actor_key: str, novel_id: int, today: datetime.date | None = None) -> bool:
        """Count one visitor for one novel today. False when already counted."""
        today = today or utc_today()
        if today != self.day:
            self.day, self.seen = today, set()
        key = (actor_key, novel_id)
        if key in self.seen:
            return False
        if len(self.seen) >= MAX_SEEN:
            self.seen = set()
        self.seen.add(key)
        self.pending[(novel_id, today)] += 1
        return True

    async def flush(self) -> int:
        """Write pending views in one transaction; returns how many were written."""
        async with self.lock:
            if not self.pending:
                return 0
            batch, self.pending = self.pending, Counter()
            try:
                written = await write_views(batch)
            except Exception:
                logger.warning("Could not save reader counts; keeping them for the next flush", exc_info=True)
                self.pending.update(batch)
                return 0
            return written


async def write_views(batch: Counter) -> int:
    ids = {novel_id for novel_id, _ in batch}
    async with AsyncSessionLocal() as db:
        # The beacon accepts any number without a query, so drop ids that are not novels
        # (the per-day table has a foreign key on Postgres).
        known = set((await db.scalars(select(Novel.id).where(Novel.id.in_(ids)))).all())
        totals: Counter = Counter()
        written = 0
        for (novel_id, day), views in sorted(batch.items()):
            if novel_id not in known:
                continue
            totals[novel_id] += views
            written += views
            statement = dialect_insert(NovelDailyView).values(novel_id=novel_id, day=day, views=views)
            await db.execute(statement.on_conflict_do_update(
                index_elements=["novel_id", "day"], set_={"views": NovelDailyView.views + views}))
        for novel_id, views in totals.items():
            await db.execute(update(Novel).where(Novel.id == novel_id)
                             .values(view_count=func.coalesce(Novel.view_count, 0) + views))
        await db.commit()
    return written


batcher = ViewBatcher()


def enabled() -> bool:
    return config.VIEW_FLUSH_SECONDS > 0


async def flush_loop():
    """Background task started by the app lifespan when batching is on."""
    while True:
        await asyncio.sleep(config.VIEW_FLUSH_SECONDS)
        await batcher.flush()

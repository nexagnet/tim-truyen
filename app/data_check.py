"""Health report for the scraped Chinese source text.

Two depths:
  - :func:`quick_report` is SQL aggregates only (LIKE patterns, portable to
    SQLite and Postgres). Cheap enough for the admin page.
  - :func:`full_scan` reads every stored chapter and runs the real cleaner and
    classifier over it. It moves all raw text over the network (hundreds of MB
    on the full library), so it belongs to the CLI: scripts/check_raw_data.py.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import func, inspect, or_, select

from app.crawler.cleaner import classify_chapter, clean_content
from app.crawler.sync_store import utcnow
from app.models import Chapter, Novel

SHORT_CHAPTER = 400
# Signatures cheap to find with LIKE; the full scan uses the real rules.
AD_SIGNATURES = ("%塔读%", "%首发域名%", "%书签%", "%www.%", "%wap.%", "%&lt;%", "%&amp;%",
                 "%公众号%", "%69书吧%", "%书友大本营%", "%转码页面%", "%最新、最快、最火%",
                 "%[[[cp|%", "%免费.%")
TRUNCATION_SIGNATURES = ("%本章未完%",)


def _has_raw():
    return (Chapter.content_raw.is_not(None)) & (Chapter.content_raw != "")


async def chapters_migrated(db) -> bool:
    """True once chapters.kind / needs_refetch exist (before the migration the report still works)."""
    def check(sync_session):
        names = {column["name"] for column in inspect(sync_session.connection()).get_columns("chapters")}
        return {"kind", "kind_manual", "needs_refetch"} <= names
    return await db.run_sync(check)


async def quick_report(db, stale_days: int = 7) -> dict:
    now = utcnow()
    novels = await db.scalar(select(func.count(Novel.id))) or 0
    chapters = await db.scalar(select(func.count(Chapter.id))) or 0
    with_raw = await db.scalar(select(func.count(Chapter.id)).where(_has_raw())) or 0
    first_raw, last_raw = (await db.execute(
        select(func.min(Chapter.raw_fetched_at), func.max(Chapter.raw_fetched_at)))).one()
    last_stats = await db.scalar(select(func.max(Novel.source_stats_at)))
    ongoing = await db.scalar(select(func.count(Novel.id)).where(Novel.source_status == "ongoing")) or 0
    missing_cover = (await db.execute(select(Novel.id, Novel.title).where(
        (Novel.cover_url.is_(None)) | (Novel.cover_url == "")).order_by(Novel.id))).all()
    stale_before = now - timedelta(days=stale_days)
    stale_novels = await db.scalar(select(func.count()).select_from(
        select(Chapter.novel_id).group_by(Chapter.novel_id)
        .having((func.max(Chapter.raw_fetched_at).is_(None)) | (func.max(Chapter.raw_fetched_at) < stale_before))
        .subquery())) or 0
    with_ads = await db.scalar(select(func.count(Chapter.id)).where(
        or_(*(Chapter.content_raw.like(pattern) for pattern in AD_SIGNATURES)))) or 0
    marked_cut = await db.scalar(select(func.count(Chapter.id)).where(
        or_(*(Chapter.content_raw.like(pattern) for pattern in TRUNCATION_SIGNATURES)))) or 0
    migrated = await chapters_migrated(db)
    flagged_refetch = (await db.scalar(select(func.count(Chapter.id)).where(
        Chapter.needs_refetch.is_(True))) or 0) if migrated else 0
    short = await db.scalar(select(func.count(Chapter.id)).where(
        _has_raw(), func.length(Chapter.content_raw) < SHORT_CHAPTER)) or 0
    kinds = (dict((await db.execute(select(Chapter.kind, func.count(Chapter.id)).group_by(Chapter.kind))).all())
             if migrated else {"story": chapters})
    return {
        "novels": novels, "chapters": chapters, "chapters_with_raw": with_raw,
        "raw_coverage_pct": round(100 * with_raw / chapters, 1) if chapters else 0.0,
        "first_raw_fetch": first_raw.isoformat() if first_raw else None,
        "last_raw_fetch": last_raw.isoformat() if last_raw else None,
        "days_since_last_raw_fetch": (now - last_raw).days if last_raw else None,
        "last_source_stats": last_stats.isoformat() if last_stats else None,
        "ongoing_novels": ongoing,
        "stale_days": stale_days,
        "novels_not_refetched_in_days": stale_novels,
        "kind_columns_migrated": migrated,
        "chapters_with_ad_signatures": with_ads,
        "chapters_marked_cut": marked_cut,
        "chapters_flagged_refetch": flagged_refetch,
        "short_chapters": short,
        "chapter_kinds": {key or "story": value for key, value in kinds.items()},
        "novels_missing_cover": [{"id": row.id, "title": row.title} for row in missing_cover],
    }


async def iter_chapters(db, novel_id: int | None = None, batch: int = 500, columns=None):
    """Keyset pagination over chapters that have raw text (stable under updates)."""
    columns = columns or (Chapter.id, Chapter.novel_id, Chapter.chapter_index,
                          Chapter.chapter_title_raw, Chapter.content_raw, Chapter.raw_hash)
    last_id = 0
    while True:
        query = select(*columns).where(_has_raw(), Chapter.id > last_id)
        if novel_id is not None:
            query = query.where(Chapter.novel_id == novel_id)
        rows = (await db.execute(query.order_by(Chapter.id).limit(batch))).all()
        if not rows:
            return
        for row in rows:
            yield row
        last_id = rows[-1].id


@dataclass
class ScanStats:
    scanned: int = 0
    changed: int = 0
    truncated: int = 0
    images: int = 0
    lines_removed: int = 0
    kinds: Counter = field(default_factory=Counter)
    by_novel: Counter = field(default_factory=Counter)
    top_lines: Counter = field(default_factory=Counter)
    short: int = 0

    def as_dict(self, top: int = 20) -> dict:
        return {"scanned": self.scanned, "chapters_with_ads_or_debris": self.changed,
                "chapters_cut_short": self.truncated, "chapters_with_images": self.images,
                "lines_removed": self.lines_removed, "short_chapters_after_cleaning": self.short,
                "kinds": dict(self.kinds),
                "novels_most_affected": self.by_novel.most_common(10),
                "most_common_removed_lines": self.top_lines.most_common(top)}


def scan_row(stats: ScanStats, row):
    cleaned = clean_content(row.content_raw)
    kind = classify_chapter(row.chapter_title_raw, row.content_raw)
    stats.scanned += 1
    stats.kinds[kind] += 1
    if cleaned.changed:
        stats.changed += 1
        stats.by_novel[row.novel_id] += 1
    stats.truncated += int(cleaned.truncated)
    stats.images += int(bool(cleaned.images))
    stats.lines_removed += len(cleaned.removed)
    stats.short += int(len(cleaned.text) < SHORT_CHAPTER)
    for line in cleaned.removed:
        stats.top_lines[line[:60]] += 1
    return cleaned, kind


async def full_scan(db, novel_id: int | None = None) -> ScanStats:
    stats = ScanStats()
    async for row in iter_chapters(db, novel_id):
        scan_row(stats, row)
    return stats

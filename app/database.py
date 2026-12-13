"""Persistence for SQLite (single host) and Postgres (Render/Neon), with migrations."""
import asyncio
import importlib.util
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import event, inspect, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

from app.config import DATABASE_URL

logger = logging.getLogger(__name__)


def get_connect_args(url: str) -> dict:
    if url.startswith("sqlite"):
        return {"timeout": 30}
    args = {}
    if "ssl=require" in url or "sslmode=require" in url or "neon.tech" in url:
        args["ssl"] = True
    return args


def dialect_insert(model):
    if "postgres" in DATABASE_URL:
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        return pg_insert(model)
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    return sqlite_insert(model)


def get_engine_kwargs(url: str) -> dict:
    connect_args = get_connect_args(url)
    kwargs = {
        "echo": False,
        "connect_args": connect_args,
    }
    if not url.startswith("sqlite"):
        kwargs.update({
            "pool_pre_ping": True,
            "pool_recycle": 300,
            "pool_size": 10,
            "max_overflow": 20,
        })
    return kwargs


engine = create_async_engine(DATABASE_URL, **get_engine_kwargs(DATABASE_URL))
AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
Base = declarative_base()


if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine.sync_engine, "connect")
    def configure_sqlite(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()


async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except BaseException:
            await session.rollback()
            raise


def backup_legacy_database(path: str | None) -> None:
    if not path or path == ":memory:" or not Path(path).is_file():
        return
    with sqlite3.connect(path) as source:
        if source.execute("PRAGMA user_version").fetchone()[0] >= 2:
            return
        if not source.execute("SELECT name FROM sqlite_master WHERE name='chapters'").fetchone():
            return
        directory = Path(path).parent / "backups"
        directory.mkdir(exist_ok=True)
        target = directory / f"pre-migration-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%f}.db"
        with sqlite3.connect(target) as backup:
            source.backup(backup)


async def migrate_sqlite(connection) -> None:
    existing = (await connection.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))).scalars().all()
    if "chapters" in existing:
        columns = {row[1] for row in (await connection.execute(text("PRAGMA table_info(chapters)"))).all()}
        for name, definition in {
            "raw_hash": "VARCHAR(64)", "raw_fetched_at": "DATETIME",
            "source_changed": "BOOLEAN NOT NULL DEFAULT 0",
        }.items():
            if name not in columns:
                await connection.execute(text(f"ALTER TABLE chapters ADD COLUMN {name} {definition}"))
        for name, fields in {"uq_chapter_index": "novel_id, chapter_index", "uq_chapter_source": "novel_id, url"}.items():
            collision = (await connection.execute(text(f"SELECT 1 FROM chapters GROUP BY {fields} HAVING count(*) > 1 LIMIT 1"))).first()
            if collision:
                raise RuntimeError(f"Migration blocked: duplicate chapters ({fields}). Backup preserved; resolve collisions before restarting.")
            await connection.execute(text(f"CREATE UNIQUE INDEX IF NOT EXISTS {name} ON chapters ({fields})"))
    await connection.run_sync(Base.metadata.create_all)
    await connection.execute(text("PRAGMA user_version=2"))


async def migrate_novels(connection) -> None:
    """Additive novel-identity migration, portable across SQLite and Postgres.

    Runs before create_all: on a fresh database the table does not exist yet
    and create_all builds it with work_key already in place.
    """
    def inspect_novels(sync_connection):
        inspector = inspect(sync_connection)
        if "novels" not in inspector.get_table_names():
            return None
        return {column["name"] for column in inspector.get_columns("novels")}

    columns = await connection.run_sync(inspect_novels)
    if columns is None:
        return
    # TIMESTAMP rather than DATETIME: only SQLite accepts the latter.
    additions = {
        "work_key": "VARCHAR(64)",
        "view_count": "INTEGER NOT NULL DEFAULT 0",
        "category": "VARCHAR(40)",
        "source_status": "VARCHAR(20)",
        "source_favorites": "INTEGER",
        "source_recommends": "INTEGER",
        "source_monthly_recommends": "INTEGER",
        "source_word_count": "INTEGER",
        "source_stats_at": "TIMESTAMP",
        "description_vi": "TEXT",
        "search_text": "TEXT",
        "rating_sum": "INTEGER NOT NULL DEFAULT 0",
        "rating_count": "INTEGER NOT NULL DEFAULT 0",
        # Copyright management (app/rights.py): every existing novel starts "unknown" and public,
        # so deploying this changes nothing a reader sees until an admin acts.
        "rights_status": "VARCHAR(20) NOT NULL DEFAULT 'unknown'",
        "visibility": "VARCHAR(10) NOT NULL DEFAULT 'public'",
        "visibility_changed_at": "TIMESTAMP",
        "takedown_batch_id": "INTEGER",
    }
    for name, definition in additions.items():
        if name not in columns:
            await connection.execute(text(f"ALTER TABLE novels ADD COLUMN {name} {definition}"))
    await connection.execute(text("CREATE INDEX IF NOT EXISTS ix_novels_work_key ON novels (work_key)"))
    await connection.execute(text("CREATE INDEX IF NOT EXISTS ix_novels_category ON novels (category)"))
    duplicates = (await connection.execute(text(
        "SELECT source_url FROM novels GROUP BY source_url HAVING count(*) > 1 LIMIT 5"
    ))).scalars().all()
    if duplicates:
        # Never fail a deploy over pre-existing data; the import path still
        # refuses new duplicates, and an admin can merge these by hand.
        logger.warning("Skipping uq_novel_source_url: %d duplicate source_url values remain (e.g. %s)",
                       len(duplicates), duplicates[0])
        return
    await connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_novel_source_url ON novels (source_url)"))


async def add_missing_columns(connection, table: str, additions: dict) -> None:
    """ALTER TABLE ... ADD COLUMN for each column the table lacks. Additive and portable.

    Skips tables that do not exist yet: create_all builds those with every column.
    """
    def inspect_table(sync_connection):
        inspector = inspect(sync_connection)
        if table not in inspector.get_table_names():
            return None
        return {column["name"] for column in inspector.get_columns(table)}

    columns = await connection.run_sync(inspect_table)
    if columns is None:
        return
    for name, definition in additions.items():
        if name not in columns:
            await connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {definition}"))


async def migrate_comments(connection) -> None:
    """Moderation, account and reply columns for comments."""
    await add_missing_columns(connection, "comments", {
        "hidden": "BOOLEAN NOT NULL DEFAULT FALSE", "actor_key": "VARCHAR(64)",
        "user_id": "INTEGER", "parent_id": "INTEGER"})


async def migrate_accounts(connection) -> None:
    """Optional email on reader accounts (TIMESTAMP, not DATETIME: only SQLite accepts the latter)."""
    await add_missing_columns(connection, "users", {
        "email": "VARCHAR(255)", "email_verified_at": "TIMESTAMP",
        "digest_enabled": "BOOLEAN NOT NULL DEFAULT FALSE", "digest_sent_at": "TIMESTAMP"})
    exists = await connection.run_sync(lambda sync: "users" in inspect(sync).get_table_names())
    if exists:
        duplicates = (await connection.execute(text(
            "SELECT email FROM users WHERE email IS NOT NULL GROUP BY email HAVING count(*) > 1 LIMIT 1"))).first()
        if not duplicates:
            await connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_users_email ON users (email)"))


async def migrate_chapters(connection) -> None:
    """Chapter kind (story/notice/image) and the re-fetch flag for cut-off chapters.

    Constant defaults make these metadata-only on Postgres 11+, so the 400k-row
    chapters table is not rewritten.
    """
    await add_missing_columns(connection, "chapters", {
        "kind": "VARCHAR(16) NOT NULL DEFAULT 'story'",
        "kind_manual": "BOOLEAN NOT NULL DEFAULT FALSE",
        "needs_refetch": "BOOLEAN NOT NULL DEFAULT FALSE"})


async def backfill_search_text() -> None:
    """Give novels saved before search_text existed their accent-free search column."""
    from sqlalchemy import select, update
    from app.models import Novel
    from app.textfold import search_text
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(select(Novel.id, Novel.title_vi, Novel.title, Novel.author).where(Novel.search_text.is_(None)))).all()
        for row in rows:
            await db.execute(update(Novel).where(Novel.id == row.id).values(search_text=search_text(row.title_vi, row.title, row.author)))
        if rows:
            await db.commit()
            logger.info("Backfilled search_text for %d novels", len(rows))


async def backfill_work_keys() -> None:
    """Fingerprint novels imported before work_key existed."""
    from sqlalchemy import select, update
    from app.crawler.identity import work_key
    from app.models import Novel
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(select(Novel.id, Novel.title, Novel.author).where(
            (Novel.work_key.is_(None)) | (Novel.work_key == "")))).all()
        for row in rows:
            key = work_key(row.title or "", row.author or "")
            if key:
                await db.execute(update(Novel).where(Novel.id == row.id).values(work_key=key))
        if rows:
            await db.commit()
            logger.info("Backfilled work_key for %d novels", len(rows))


async def migrate_lookup(connection) -> None:
    """Columns added to the find-by-video tables after their first release (app/lookup/models.py)."""
    await add_missing_columns(connection, "lookup_requests", {"resolved_video_id": "VARCHAR(64)"})


async def init_db():
    from app import models  # noqa: F401
    from app.lookup import models as lookup_models  # noqa: F401
    if importlib.util.find_spec("app.translator.job_models"):
        from app.translator import job_models  # noqa: F401
    if DATABASE_URL.startswith("sqlite"):
        await asyncio.to_thread(backup_legacy_database, engine.url.database)
        async with engine.connect() as connection:
            await connection.execute(text("PRAGMA journal_mode=WAL"))
            await connection.commit()
            await connection.execute(text("BEGIN IMMEDIATE"))
            try:
                await migrate_novels(connection)
                await migrate_comments(connection)
                await migrate_accounts(connection)
                await migrate_chapters(connection)
                await migrate_lookup(connection)
                await migrate_sqlite(connection)
                await connection.commit()
            except BaseException:
                await connection.rollback()
                raise
    else:
        async with engine.begin() as connection:
            await migrate_novels(connection)
            await migrate_comments(connection)
            await migrate_accounts(connection)
            await migrate_chapters(connection)
            await migrate_lookup(connection)
            await connection.run_sync(Base.metadata.create_all)
    await backfill_work_keys()
    await backfill_search_text()

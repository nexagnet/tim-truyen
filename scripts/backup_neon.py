"""Back up and restore the Postgres (Neon) database with pg_dump / pg_restore.

    python scripts/backup_neon.py backup  --out D:/backups --keep 14
    python scripts/backup_neon.py verify  D:/backups/truyen-20261212-0300.dump
    python scripts/backup_neon.py restore D:/backups/truyen-20261212-0300.dump --target-url <NEW empty database>

`backup` reads DATABASE_URL (or --url). It only reads from the database. `restore` writes ONLY to
--target-url, and refuses to run when that is the live DATABASE_URL: restore into a new Neon branch
or a scratch database, check it, then switch DATABASE_URL (see docs/BACKUP.md).
Requires the PostgreSQL client tools (pg_dump, pg_restore) of the same or a newer major version.
"""
import argparse
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

PREFIX = "truyen-"
SUFFIX = ".dump"


def libpq_env(url: str) -> dict:
    """Connection settings as PG* environment variables, so the password never appears in a process list."""
    cleaned = url.strip().replace("postgresql+asyncpg://", "postgresql://", 1).replace("postgres://", "postgresql://", 1)
    parts = urlsplit(cleaned)
    if parts.scheme != "postgresql" or not parts.hostname or not parts.path.strip("/"):
        raise ValueError("Not a PostgreSQL connection string")
    env = {"PGHOST": parts.hostname, "PGPORT": str(parts.port or 5432), "PGDATABASE": unquote(parts.path.lstrip("/")),
           "PGSSLMODE": "require"}
    if parts.username:
        env["PGUSER"] = unquote(parts.username)
    if parts.password:
        env["PGPASSWORD"] = unquote(parts.password)
    query = parse_qs(parts.query)
    if query.get("sslmode"):
        env["PGSSLMODE"] = query["sslmode"][0]
    if query.get("channel_binding"):
        env["PGCHANNELBINDING"] = query["channel_binding"][0]
    return env


def same_database(a: str, b: str) -> bool:
    ea, eb = libpq_env(a), libpq_env(b)
    return all(ea.get(k) == eb.get(k) for k in ("PGHOST", "PGPORT", "PGDATABASE", "PGUSER"))


def run(command: list[str], env: dict):
    tool = shutil.which(command[0])
    if not tool:
        raise SystemExit(f"{command[0]} not found: install the PostgreSQL client tools")
    return subprocess.run([tool, *command[1:]], env={**os.environ, **env}, capture_output=True, text=True)


def verify(dump: Path) -> int:
    """Count the tables in the archive; a truncated or corrupt file fails here."""
    result = run(["pg_restore", "--list", str(dump)], {})
    if result.returncode != 0:
        raise RuntimeError(f"Archive is unreadable: {result.stderr.strip()[:300]}")
    return sum(1 for line in result.stdout.splitlines() if " TABLE DATA " in line)


def prune(out: Path, keep: int) -> list[Path]:
    dumps = sorted(out.glob(f"{PREFIX}*{SUFFIX}"))
    old = dumps[:-keep] if keep > 0 else []
    for path in old:
        path.unlink()
    return old


def backup(url: str, out: Path, keep: int) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    final = out / f"{PREFIX}{stamp}{SUFFIX}"
    partial = final.with_suffix(".partial")
    result = run(["pg_dump", "--format=custom", "--compress=6", "--no-owner", "--no-privileges", "--file", str(partial)],
                 libpq_env(url))
    if result.returncode != 0:
        partial.unlink(missing_ok=True)
        raise RuntimeError(f"pg_dump failed: {result.stderr.strip()[:300]}")
    try:
        tables = verify(partial)
    except Exception:
        partial.unlink(missing_ok=True)
        raise
    if tables == 0:
        partial.unlink(missing_ok=True)
        raise RuntimeError("The dump contains no tables; refusing to keep it")
    partial.replace(final)
    prune(out, keep)
    return final


def restore(dump: Path, target_url: str, live_url: str) -> None:
    if live_url and same_database(target_url, live_url):
        raise SystemExit("Refusing to restore over the live DATABASE_URL. Restore into a new branch or database.")
    verify(dump)
    env = libpq_env(target_url)
    result = run(["pg_restore", "--no-owner", "--no-privileges", "--exit-on-error", "--dbname", env["PGDATABASE"], str(dump)], env)
    if result.returncode != 0:
        raise RuntimeError(f"pg_restore failed: {result.stderr.strip()[:300]}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("backup")
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--keep", type=int, default=14)
    b.add_argument("--url", default=os.getenv("DATABASE_URL", ""))
    v = sub.add_parser("verify")
    v.add_argument("dump", type=Path)
    r = sub.add_parser("restore")
    r.add_argument("dump", type=Path)
    r.add_argument("--target-url", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "backup":
            if not args.url:
                raise SystemExit("Set DATABASE_URL or pass --url")
            path = backup(args.url, args.out, args.keep)
            print(f"OK {path.name} ({path.stat().st_size / 1_048_576:.1f} MB)")
        elif args.command == "verify":
            print(f"OK archive readable, {verify(args.dump)} tables")
        else:
            restore(args.dump, args.target_url, os.getenv("DATABASE_URL", ""))
            print("OK restored. Check row counts before switching DATABASE_URL.")
    except (RuntimeError, ValueError) as error:
        print(f"FAILED: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

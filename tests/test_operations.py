import subprocess
from pathlib import Path

import pytest
import yaml

from app import config, monitoring
from scripts import backup_neon

NEON = "postgresql://owner:p%40ss@ep-cool-123.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require"


def test_libpq_env_keeps_the_password_out_of_arguments():
    env = backup_neon.libpq_env(NEON.replace("postgresql://", "postgresql+asyncpg://"))
    assert env["PGHOST"].startswith("ep-cool-123") and env["PGDATABASE"] == "neondb"
    assert env["PGUSER"] == "owner" and env["PGPASSWORD"] == "p@ss"
    assert env["PGSSLMODE"] == "require" and env["PGCHANNELBINDING"] == "require"
    with pytest.raises(ValueError):
        backup_neon.libpq_env("sqlite+aiosqlite:///data/app.db")


def test_same_database_compares_host_name_and_user():
    assert backup_neon.same_database(NEON, NEON.replace("sslmode=require", "sslmode=prefer"))
    assert not backup_neon.same_database(NEON, NEON.replace("/neondb", "/scratch"))


def test_prune_keeps_the_newest(tmp_path):
    for day in range(1, 6):
        (tmp_path / f"truyen-2026120{day}-0300.dump").write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("keep me")
    removed = backup_neon.prune(tmp_path, 2)
    assert len(removed) == 3
    assert sorted(p.name for p in tmp_path.glob("truyen-*")) == ["truyen-20261204-0300.dump", "truyen-20261205-0300.dump"]
    assert (tmp_path / "notes.txt").exists()


def fake_run(table_lines, dump_rc=0):
    calls = []

    def run(command, env):
        calls.append((command, env))
        if command[0] == "pg_dump":
            Path(command[command.index("--file") + 1]).write_bytes(b"data")
            return subprocess.CompletedProcess(command, dump_rc, "", "boom" if dump_rc else "")
        if "--list" in command:
            return subprocess.CompletedProcess(command, 0, "\n".join(table_lines), "")
        return subprocess.CompletedProcess(command, 0, "", "")
    return run, calls


def test_backup_writes_a_verified_dump_and_prunes(tmp_path, monkeypatch):
    run, calls = fake_run(["1; 0 1 TABLE DATA public novels owner"])
    monkeypatch.setattr(backup_neon, "run", run)
    path = backup_neon.backup(NEON, tmp_path, keep=1)
    assert path.exists() and not list(tmp_path.glob("*.partial"))
    assert "p@ss" not in " ".join(calls[0][0]) and calls[0][1]["PGPASSWORD"] == "p@ss"


def test_backup_refuses_an_empty_or_failed_dump(tmp_path, monkeypatch):
    run, _ = fake_run([])
    monkeypatch.setattr(backup_neon, "run", run)
    with pytest.raises(RuntimeError, match="no tables"):
        backup_neon.backup(NEON, tmp_path, keep=3)
    run, _ = fake_run([], dump_rc=1)
    monkeypatch.setattr(backup_neon, "run", run)
    with pytest.raises(RuntimeError, match="pg_dump failed"):
        backup_neon.backup(NEON, tmp_path, keep=3)
    assert not list(tmp_path.iterdir())


def test_restore_refuses_the_live_database(tmp_path, monkeypatch):
    run, calls = fake_run(["1; 0 1 TABLE DATA public novels owner"])
    monkeypatch.setattr(backup_neon, "run", run)
    dump = tmp_path / "truyen-x.dump"
    dump.write_bytes(b"x")
    with pytest.raises(SystemExit):
        backup_neon.restore(dump, NEON, NEON)
    assert not calls
    backup_neon.restore(dump, NEON.replace("/neondb", "/scratch"), NEON)
    restore_call = calls[-1][0]
    assert restore_call[0] == "pg_restore" and "--dbname" in restore_call and "scratch" in restore_call


def test_sentry_event_is_scrubbed():
    event = {"request": {"cookies": {"s": "1"}, "data": "password=x", "query_string": "q=1",
                         "headers": {"Cookie": "a", "Accept": "text/html", "CF-Connecting-IP": "1.2.3.4"}},
             "user": {"ip_address": "1.2.3.4"}}
    clean = monitoring.scrub_event(event)
    assert clean["request"]["headers"] == {"Accept": "text/html"} and "user" not in clean
    assert "cookies" not in clean["request"] and "data" not in clean["request"]


def test_sentry_is_off_without_dsn_or_sdk(monkeypatch):
    monkeypatch.setattr(config, "SENTRY_DSN", "")
    assert monitoring.init_sentry() is False
    monkeypatch.setattr(config, "SENTRY_DSN", "https://key@o1.ingest.sentry.io/1")
    monkeypatch.setitem(__import__("sys").modules, "sentry_sdk", None)
    assert monitoring.init_sentry() is False


@pytest.mark.asyncio
async def test_translated_chapters_get_the_longer_edge_cache(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_CACHE_SECONDS", 300)
    monkeypatch.setattr(config, "CHAPTER_CACHE_SECONDS", 7200)
    chapter = await client.get(f"/truyen/truyen-thu-{sample_novel.id}/chuong-1")
    detail = await client.get(f"/truyen/truyen-thu-{sample_novel.id}")
    assert "s-maxage=7200" in chapter.headers["cache-control"]
    assert "s-maxage=300" in detail.headers["cache-control"]


@pytest.mark.asyncio
async def test_web_analytics_snippet_only_with_a_valid_token(client, monkeypatch):
    token = "0123456789abcdef0123456789abcdef"
    monkeypatch.setattr(config, "CF_ANALYTICS_TOKEN", "")
    assert "cloudflareinsights" not in (await client.get("/")).text
    monkeypatch.setattr(config, "CF_ANALYTICS_TOKEN", token)
    assert token in (await client.get("/")).text
    monkeypatch.setattr(config, "CF_ANALYTICS_TOKEN", "x'}</script><script>alert(1)")
    assert "alert(1)" not in (await client.get("/")).text


def test_ci_workflow_only_uses_contexts_github_allows():
    """`runner` is not available in job-level `env`; GitHub then rejects the whole file and runs no job."""
    for path in (Path(__file__).resolve().parent.parent / ".github/workflows").glob("*.yml"):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        for name, job in workflow["jobs"].items():
            for key, value in (job.get("env") or {}).items():
                assert "runner." not in str(value), f"{path.name}: {name}.env.{key} uses the runner context"

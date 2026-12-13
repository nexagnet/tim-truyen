"""Automatic deploy helpers (scripts/neon_predeploy_branch.py, scripts/render_release.py). No network."""
import io
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from scripts import neon_predeploy_branch as neon
from scripts import render_release as render

SHA = "0123456789abcdef0123456789abcdef01234567"
HOOK = "https://api.render.com/deploy/srv-abc123?key=Secret_Key-1"


class FakeResponse(io.BytesIO):
    def __init__(self, body: bytes = b"", status: int = 200):
        super().__init__(body)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def http_error(code: int, body: bytes = b"") -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://example.invalid", code, "error", {}, io.BytesIO(body))


# ---- Neon backup branch -------------------------------------------------------------------

def test_branch_name_is_dated_and_carries_the_commit():
    now = datetime(2026, 12, 13, 3, 4, 5, tzinfo=timezone.utc)
    assert neon.branch_name(SHA, now) == "predeploy-20261213-030405-0123456789ab"
    assert neon.NAME.match(neon.branch_name(SHA, now))
    with pytest.raises(ValueError):
        neon.branch_name("0123456", now)


def test_pruning_only_touches_backups_this_script_made():
    branches = [
        {"id": "br-main", "name": "main", "default": True, "created_at": "2026-01-01"},
        {"id": "br-manual", "name": "truoc-deploy-pr9-2026-12-13", "created_at": "2026-12-13"},
        {"id": "br-protected", "name": "predeploy-20261201-000000-aaaaaaaaaaaa", "protected": True,
         "created_at": "2026-12-01"},
        {"id": "br-1", "name": "predeploy-20261210-000000-111111111111", "created_at": "2026-12-10T00:00:00Z"},
        {"id": "br-2", "name": "predeploy-20261211-000000-222222222222", "created_at": "2026-12-11T00:00:00Z"},
        {"id": "br-3", "name": "predeploy-20261212-000000-333333333333", "created_at": "2026-12-12T00:00:00Z"},
    ]
    assert [b["id"] for b in neon.stale_branches(branches, 2)] == ["br-1"]
    assert [b["id"] for b in neon.stale_branches(branches, 0)] == ["br-3", "br-2", "br-1"]
    assert neon.stale_branches(branches, 5) == []


class FakeNeon:
    def __init__(self, existing):
        self.existing, self.calls = existing, []

    def branches(self):
        self.calls.append("list")
        return self.existing

    def delete(self, branch):
        self.calls.append(f"delete {branch['id']}")

    def create(self, name):
        self.calls.append(f"create {name}")
        return {"id": "br-new", "name": name}


def test_run_makes_room_before_creating_the_backup():
    existing = [{"id": f"br-{i}", "name": f"predeploy-2026121{i}-000000-{str(i) * 12}",
                 "created_at": f"2026-12-1{i}"} for i in range(1, 4)]
    fake = FakeNeon(existing)
    now = datetime(2026, 12, 13, tzinfo=timezone.utc)
    created = neon.run(fake, SHA, 3, now)
    assert fake.calls == ["list", "delete br-1", f"create {created['name']}"]
    with pytest.raises(ValueError):
        neon.run(fake, SHA, 0, now)


def test_neon_client_retries_while_project_is_busy_and_hides_nothing_secret():
    calls, sleeps = [], []

    def opener(request, timeout):
        calls.append((request.get_method(), request.full_url, request.headers["Authorization"]))
        if len(calls) < 3:
            raise http_error(423, b"project has running operations")
        return FakeResponse(b'{"branches": []}')

    client = neon.Neon("neon-key", "silent-sound-123", opener=opener, sleep=sleeps.append)
    assert client.branches() == []
    assert calls[0] == ("GET", f"{neon.API}/projects/silent-sound-123/branches", "Bearer neon-key")
    assert sleeps == [5, 10]

    def refuse(request, timeout):
        raise http_error(422, b"branches limit exceeded")

    with pytest.raises(RuntimeError, match="422") as error:
        neon.Neon("neon-key", "silent-sound-123", opener=refuse).create("x")
    assert "neon-key" not in str(error.value)


def test_neon_client_requires_credentials():
    with pytest.raises(SystemExit, match="NEON_API_KEY"):
        neon.Neon("", "silent-sound-123")
    with pytest.raises(SystemExit, match="NEON_PROJECT_ID"):
        neon.Neon("key", "../other")


# ---- Render release -----------------------------------------------------------------------

@pytest.mark.parametrize("paths, expected", [
    (["docs/CI_CD.md", "README.md", "tests/test_api.py", ".github/workflows/deploy.yml"], False),
    (["edge/src/worker.ts", "CLAUDE.md"], False),
    (["docs/CI_CD.md", "app/main.py"], True),
    (["Dockerfile"], True),
    (["requirements.txt"], True),
    (["render.yaml"], True),
    (["app/templates/README.md"], True),
    ([], True),
])
def test_needs_deploy_skips_only_paths_render_never_runs(paths, expected):
    assert render.needs_deploy(paths) is expected


def test_hook_url_is_validated_and_pinned_to_the_commit():
    assert render.hook_with_ref(HOOK, SHA) == f"{HOOK}&ref={SHA}"
    for bad in ("", "https://evil.example/deploy/srv-abc?key=x", "http://api.render.com/deploy/srv-abc?key=x",
                HOOK + "&ref=main"):
        with pytest.raises(SystemExit):
            render.hook_with_ref(bad, SHA)
    with pytest.raises(SystemExit):
        render.hook_with_ref(HOOK, "main")


def test_live_release_reads_health_and_tolerates_old_or_sleeping_sites():
    replies = iter([(0, "timed out"), (200, '{"status": "ok", "release": "0123456789ab"}')])
    assert render.live_release("https://x.test", sleep=lambda s: None, fetch=lambda url, timeout: next(replies)) \
        == "0123456789ab"
    assert render.live_release("https://x.test", fetch=lambda url, timeout: (200, '{"status": "ok"}')) is None
    assert render.live_release("https://x.test", fetch=lambda url, timeout: (200, '{"release": "<b>"}')) is None
    assert render.live_release("https://x.test", attempts=2, sleep=lambda s: None,
                               fetch=lambda url, timeout: (503, "")) is None


def test_smoke_checks_database_home_page_and_closed_admin():
    def healthy(url, timeout=60):
        return (200, '{"status": "ready"}') if url.endswith("/health/ready") else (200, "<html>")

    assert render.smoke("https://x.test", fetch=healthy, admin_status=lambda url: 303) == []
    problems = render.smoke("https://x.test", attempts=1, fetch=healthy, admin_status=lambda url: 200)
    assert problems == ["/admin trả 200 cho khách chưa đăng nhập"]

    def broken(url, timeout=60):
        return (503, '{"status": "unavailable"}') if url.endswith("/health/ready") else (500, "")

    problems = render.smoke("https://x.test", attempts=2, sleep=lambda s: None, fetch=broken,
                            admin_status=lambda url: 401)
    assert problems == ["/health/ready trả 503", "trang chủ trả 500"]


def test_trigger_returns_deploy_id_or_none_when_queued():
    assert render.trigger(HOOK, opener=lambda r, timeout: FakeResponse(b'{"deploy": {"id": "dep-1"}}')) == "dep-1"
    assert render.trigger(HOOK, opener=lambda r, timeout: FakeResponse(b"", status=202)) is None

    def missing(request, timeout):
        raise http_error(404)

    with pytest.raises(render.DeployFailed, match="404"):
        render.trigger(HOOK, opener=missing)


class FakeRender:
    def __init__(self, statuses=(), enabled=True):
        self.enabled, self.statuses, self.rolled_back = enabled, list(statuses), []

    def deploy_status(self, deploy_id):
        return self.statuses.pop(0) if self.statuses else "update_in_progress"

    def live_deploy_id(self):
        return "dep-old"

    def rollback(self, deploy_id):
        self.rolled_back.append(deploy_id)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_wait_for_release_until_the_new_commit_serves():
    clock = Clock()
    seen = iter(["aaaaaaaaaaaa", "aaaaaaaaaaaa", "0123456789ab"])
    render.wait_for_release("https://x.test", SHA[:12], FakeRender(), "dep-1", 600, clock=clock, sleep=clock.sleep,
                            release=lambda site, attempts: next(seen))
    assert clock.now == 40


def test_wait_for_release_stops_at_a_failed_build_or_timeout():
    clock = Clock()
    with pytest.raises(render.DeployFailed, match="build_failed"):
        render.wait_for_release("https://x.test", SHA[:12], FakeRender(["build_in_progress", "build_failed"]),
                                "dep-1", 600, clock=clock, sleep=clock.sleep, release=lambda site, attempts: None)
    with pytest.raises(render.DeployFailed, match="10 phút"):
        render.wait_for_release("https://x.test", SHA[:12], FakeRender(enabled=False), None, 600, clock=clock,
                                sleep=clock.sleep, release=lambda site, attempts: None)


def test_failed_public_checks_roll_back_to_the_previous_deploy(monkeypatch, tmp_path):
    fake = FakeRender()
    monkeypatch.setenv("RENDER_DEPLOY_HOOK_URL", HOOK)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    monkeypatch.setattr(render, "Render", lambda key, service: fake)
    monkeypatch.setattr(render, "trigger", lambda url: "dep-new")
    waited = []
    monkeypatch.setattr(render, "wait_for_release", lambda site, want, *a, **k: waited.append(want))
    monkeypatch.setattr(render, "smoke", lambda site: ["/health/ready trả 503"])
    assert render.deploy(SHA, "https://x.test", "aaaaaaaaaaaa", 600) == 1
    assert fake.rolled_back == ["dep-old"]
    assert waited == [SHA[:12], "aaaaaaaaaaaa"]
    assert "quay về" in (tmp_path / "summary.md").read_text(encoding="utf-8")


def test_healthy_deploy_and_already_live_commit(monkeypatch):
    fake = FakeRender()
    triggered = []
    monkeypatch.setenv("RENDER_DEPLOY_HOOK_URL", HOOK)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(render, "Render", lambda key, service: fake)
    monkeypatch.setattr(render, "trigger", lambda url: triggered.append(url) or "dep-new")
    monkeypatch.setattr(render, "wait_for_release", lambda *a, **k: None)
    monkeypatch.setattr(render, "smoke", lambda site: [])
    assert render.deploy(SHA, "https://x.test", None, 600) == 0
    assert triggered == [f"{HOOK}&ref={SHA}"] and fake.rolled_back == []
    # Render's own auto-deploy got there first: nothing is triggered twice.
    assert render.deploy(SHA, "https://x.test", SHA[:12], 600) == 0
    assert len(triggered) == 1


def test_cli_rejects_a_site_that_is_not_an_https_origin():
    with pytest.raises(SystemExit):
        render.main(["live-release", "--site", "http://tim-truyen.win"])


def test_deploy_workflow_only_ships_green_pushes_of_this_repository_when_enabled():
    workflow = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github/workflows/deploy.yml")
                              .read_text(encoding="utf-8"))
    triggers = workflow[True]  # YAML 1.1 reads the key "on" as True
    assert triggers["workflow_run"]["workflows"] == ["Verify and build"]
    gate = workflow["jobs"]["resolve"]["if"]
    for condition in ("conclusion == 'success'", "event == 'push'", "head_repository.full_name == github.repository",
                      "head_branch == github.event.repository.default_branch"):
        assert condition in gate
    assert workflow["concurrency"]["cancel-in-progress"] is False
    assert "vars.ENABLE_RENDER_CD == 'true'" in workflow["jobs"]["render"]["if"]
    assert "vars.ENABLE_ORACLE_CD == 'true'" in workflow["jobs"]["oracle"]["if"]
    steps = [step.get("name", "") for step in workflow["jobs"]["render"]["steps"]]
    assert steps.index("Back up Neon before the new release migrates it") < \
        steps.index("Deploy on Render and check the public site")

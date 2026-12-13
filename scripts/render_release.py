"""Deploy one verified commit to Render and prove it is serving, for the deploy workflow.

    python scripts/render_release.py live-release --site https://tim-truyen.win
    git diff --name-only OLD NEW | python scripts/render_release.py needs-deploy
    python scripts/render_release.py deploy --sha <40 hex> --site https://tim-truyen.win [--previous-release <sha12>]

Environment: RENDER_DEPLOY_HOOK_URL (required for deploy). RENDER_API_KEY and RENDER_SERVICE_ID
are optional: with them the script sees a failed Render build at once (instead of waiting for the
timeout) and can roll back to the deploy that was live before when the public checks fail.

Render itself never swaps in an instance that fails its health check (/health/live), so a broken
build or a crash at start leaves the old release serving. The checks here cover the rest: the
new release must report its commit on /health/live, reach the database on /health/ready, serve
the home page and keep /admin closed to anonymous visitors.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.render.com/v1"
SHA = re.compile(r"^[0-9a-f]{40}$")
SITE = re.compile(r"^https://[A-Za-z0-9.-]+(?::\d+)?$")
HOOK = re.compile(r"^https://api\.render\.com/deploy/srv-[A-Za-z0-9]+\?key=[A-Za-z0-9_-]+$")
SERVICE = re.compile(r"^srv-[A-Za-z0-9]+$")
# Paths that never change what Render builds or runs. Anything else (app/, Dockerfile,
# requirements, render.yaml, package files, scripts/) deploys.
NO_DEPLOY = re.compile(r"^(?:docs/|tests/|\.github/|edge/|\.agents/|[^/]+\.md$|LICENSE$|\.gitignore$)")
FAILED = {"build_failed", "update_failed", "pre_deploy_failed", "canceled"}
USER_AGENT = "truyen-cd/1 (deploy check)"


class DeployFailed(Exception):
    pass


def needs_deploy(paths: list[str]) -> bool:
    changed = [p.strip() for p in paths if p.strip()]
    return not changed or any(not NO_DEPLOY.match(p) for p in changed)


def hook_with_ref(hook: str, sha: str) -> str:
    if not HOOK.match(hook):
        raise SystemExit("RENDER_DEPLOY_HOOK_URL is missing or not a Render deploy hook URL "
                         "(https://api.render.com/deploy/srv-...?key=...)")
    if not SHA.match(sha):
        raise SystemExit("Commit must be a full lowercase 40-character SHA")
    return f"{hook}&{urllib.parse.urlencode({'ref': sha})}"


def get(url: str, timeout: int = 60, opener=urllib.request.urlopen) -> tuple[int, str]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Cache-Control": "no-cache",
                                                   "Accept": "application/json, text/html"})
    try:
        with opener(request, timeout=timeout) as response:
            return response.status, response.read(200_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, error.read(2000).decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        return 0, str(getattr(error, "reason", error))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def status_without_redirect(url: str) -> int:
    opener = urllib.request.build_opener(NoRedirect)
    return get(url, opener=opener.open)[0]


def live_release(site: str, attempts: int = 4, pause: int = 15, sleep=time.sleep, fetch=get) -> str | None:
    """The commit /health/live reports, or None (old release without the field, or site down).

    The first request may wake a sleeping Render free instance, which takes up to a minute."""
    for attempt in range(attempts):
        status, body = fetch(f"{site}/health/live", timeout=90)
        if status == 200:
            try:
                release = json.loads(body).get("release")
            except (ValueError, AttributeError):
                return None
            return release if isinstance(release, str) and re.fullmatch(r"[0-9a-f]{7,40}", release) else None
        if attempt + 1 < attempts:
            sleep(pause)
    return None


def smoke(site: str, attempts: int = 4, pause: int = 15, sleep=time.sleep, fetch=get,
          admin_status=status_without_redirect) -> list[str]:
    """Problems seen on the public site; empty when every check passes."""
    problems: list[str] = []
    for attempt in range(attempts):
        problems = []
        status, body = fetch(f"{site}/health/ready")
        if status != 200 or '"ready"' not in body:
            problems.append(f"/health/ready trả {status}")
        status, _ = fetch(f"{site}/")
        if status != 200:
            problems.append(f"trang chủ trả {status}")
        status = admin_status(f"{site}/admin")
        if status == 200 or status == 0 or status >= 500:
            problems.append(f"/admin trả {status} cho khách chưa đăng nhập")
        if not problems:
            return []
        if attempt + 1 < attempts:
            sleep(pause)
    return problems


class Render:
    """Optional Render API access (key with Deploys: Run)."""

    def __init__(self, api_key: str, service_id: str, opener=urllib.request.urlopen):
        self.enabled = bool(api_key and SERVICE.match(service_id or ""))
        self.api_key, self.service_id, self.opener = api_key, service_id, opener

    def request(self, method: str, path: str, body: dict | None = None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(f"{API}/services/{self.service_id}{path}", data=data, method=method,
                                         headers={"Authorization": f"Bearer {self.api_key}",
                                                  "Accept": "application/json", "Content-Type": "application/json",
                                                  "User-Agent": USER_AGENT})
        with self.opener(request, timeout=60) as response:
            raw = response.read()
        return json.loads(raw) if raw else {}

    def live_deploy_id(self) -> str | None:
        rows = self.request("GET", "/deploys?" + urllib.parse.urlencode({"status": "live", "limit": 1}))
        for row in rows if isinstance(rows, list) else []:
            deploy = row.get("deploy", row) if isinstance(row, dict) else {}
            if deploy.get("id"):
                return deploy["id"]
        return None

    def deploy_status(self, deploy_id: str) -> str:
        return str(self.request("GET", f"/deploys/{deploy_id}").get("status", ""))

    def rollback(self, deploy_id: str) -> None:
        self.request("POST", "/rollback", {"deployId": deploy_id})


def trigger(hook_url: str, opener=urllib.request.urlopen) -> str | None:
    """Start the deploy; Render answers 200 with the deploy id, or 202 when it queues it."""
    request = urllib.request.Request(hook_url, data=b"", method="POST", headers={"User-Agent": USER_AGENT})
    try:
        with opener(request, timeout=60) as response:
            raw = response.read()
            status = response.status
    except urllib.error.HTTPError as error:
        hints = {404: "hook không hợp lệ hoặc Render không thấy commit này trong repo",
                 409: "dịch vụ đang tạm dừng", 401: "thiếu key trong URL hook"}
        raise DeployFailed(f"Render từ chối deploy hook: HTTP {error.code} ({hints.get(error.code, 'xem Render')})") from None
    if status == 202:
        return None
    try:
        return json.loads(raw).get("deploy", {}).get("id")
    except ValueError:
        return None


def wait_for_release(site: str, want: str, render: Render, deploy_id: str | None, timeout_s: int,
                     pause: int = 20, clock=time.monotonic, sleep=time.sleep, release=live_release) -> None:
    deadline = clock() + timeout_s
    while clock() < deadline:
        if render.enabled and deploy_id:
            try:
                status = render.deploy_status(deploy_id)
            except (urllib.error.URLError, ValueError) as error:
                print(f"Không đọc được trạng thái Render ({type(error).__name__}), đợi tiếp")
                status = ""
            if status in FAILED:
                raise DeployFailed(f"Render báo deploy {status}; bản cũ vẫn đang phục vụ")
        if release(site, attempts=1) == want[:12]:
            return
        sleep(pause)
    raise DeployFailed(f"Sau {timeout_s // 60} phút web vẫn chưa chạy commit {want[:12]}; "
                       "Render giữ bản cũ nếu bản mới không qua health check. Xem log deploy trên Render.")


def summary(line: str) -> None:
    print(line)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write(f"- {line}\n")


def deploy(sha: str, site: str, previous_release: str | None, timeout_s: int) -> int:
    render = Render(os.environ.get("RENDER_API_KEY", ""), os.environ.get("RENDER_SERVICE_ID", "").strip())
    hook_url = hook_with_ref(os.environ.get("RENDER_DEPLOY_HOOK_URL", "").strip(), sha)
    if previous_release == sha[:12]:
        summary(f"Commit {sha[:12]} đã chạy trên web trước khi workflow deploy: Auto-Deploy của Render có vẻ "
                "chưa tắt (nên đặt Off để deploy chỉ đi sau CI và sau bản sao lưu). Chỉ chạy kiểm tra.")
    else:
        previous_deploy = None
        if render.enabled:
            try:
                previous_deploy = render.live_deploy_id()
            except (urllib.error.URLError, ValueError) as error:
                print(f"Không đọc được deploy đang chạy trên Render ({type(error).__name__}); sẽ không tự quay về được")
        deploy_id = trigger(hook_url)
        summary(f"Đã gọi Render deploy commit {sha[:12]}" + (f" (deploy {deploy_id})" if deploy_id else " (xếp hàng)"))
        wait_for_release(site, sha[:12], render, deploy_id, timeout_s)
        summary(f"Web đã chạy commit {sha[:12]}")
        problems = smoke(site)
        if problems:
            summary("Kiểm tra sau deploy thất bại: " + "; ".join(problems))
            if render.enabled and previous_deploy:
                render.rollback(previous_deploy)
                summary(f"Đã yêu cầu Render quay về deploy trước ({previous_deploy}).")
                if previous_release:
                    try:
                        wait_for_release(site, previous_release[:12], render, None, 15 * 60)
                    except DeployFailed:
                        pass
                    else:
                        summary(f"Web đã quay về commit {previous_release}.")
            else:
                summary("Không có RENDER_API_KEY/RENDER_SERVICE_ID nên không tự quay về: vào Render > Deploys, "
                        "bấm Rollback ở bản trước, hoặc chạy lại workflow Deploy production với commit cũ.")
            return 1
        summary("Kiểm tra công khai đạt: /health/ready, trang chủ, /admin đóng với khách.")
        return 0
    problems = smoke(site)
    if problems:
        summary("Kiểm tra công khai thất bại: " + "; ".join(problems))
        return 1
    summary("Kiểm tra công khai đạt.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    live = sub.add_parser("live-release")
    live.add_argument("--site", required=True)
    sub.add_parser("needs-deploy")
    run = sub.add_parser("deploy")
    run.add_argument("--sha", required=True)
    run.add_argument("--site", required=True)
    run.add_argument("--previous-release", default="")
    run.add_argument("--timeout-minutes", type=int, default=25)
    args = parser.parse_args(argv)
    if args.command == "needs-deploy":
        print(f"needed={'true' if needs_deploy(sys.stdin.read().splitlines()) else 'false'}")
        return 0
    site = args.site.rstrip("/")
    if not SITE.match(site):
        raise SystemExit("--site must be an https origin such as https://tim-truyen.win")
    if args.command == "live-release":
        print(f"release={live_release(site) or ''}")
        return 0
    try:
        return deploy(args.sha.strip().lower(), site, args.previous_release.strip().lower() or None,
                      max(args.timeout_minutes, 5) * 60)
    except DeployFailed as error:
        summary(f"Deploy thất bại: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())

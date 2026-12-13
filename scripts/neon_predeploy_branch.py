"""Keep a Neon branch of the production database just before each automatic deploy.

    python scripts/neon_predeploy_branch.py --sha <40-character commit> [--keep 3]

Reads NEON_API_KEY and NEON_PROJECT_ID from the environment (the deploy workflow passes them).
The new branch is a copy-on-write copy of the project's default branch at this moment, made
before the new release runs its migrations. It gets no compute, so it costs no compute hours.

Neon Free allows 10 branches per project, so older backups are pruned to stay under the
limit. Pruning only ever touches branches whose name this script itself generates
(predeploy-YYYYMMDD-HHMMSS-<sha12>), never the default branch, a protected branch, or a
branch somebody made by hand. Restore steps: docs/CI_CD.md.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

API = "https://console.neon.tech/api/v2"
NAME = re.compile(r"^predeploy-\d{8}-\d{6}-[0-9a-f]{12}$")
PROJECT_ID = re.compile(r"^[a-z0-9-]{1,64}$")
SHA = re.compile(r"^[0-9a-f]{40}$")
RETRY_STATUS = {423, 429, 500, 502, 503, 504}  # 423: another operation on the project is still running


def branch_name(sha: str, now: datetime) -> str:
    if not SHA.match(sha):
        raise ValueError("Commit must be a full lowercase 40-character SHA")
    return f"predeploy-{now.astimezone(timezone.utc):%Y%m%d-%H%M%S}-{sha[:12]}"


def stale_branches(branches: list[dict], keep: int) -> list[dict]:
    """Backups this script made, beyond the newest `keep`, oldest last. Never anything else."""
    ours = [b for b in branches if NAME.match(str(b.get("name", "")))
            and not b.get("default") and not b.get("primary") and not b.get("protected")]
    ours.sort(key=lambda b: str(b.get("created_at", "")), reverse=True)
    return ours[max(keep, 0):]


class Neon:
    def __init__(self, api_key: str, project_id: str, opener=urllib.request.urlopen, sleep=time.sleep):
        if not api_key:
            raise SystemExit("NEON_API_KEY is not set: add it as a secret of the render-production environment")
        if not PROJECT_ID.match(project_id or ""):
            raise SystemExit("NEON_PROJECT_ID is missing or malformed: set it as a repository or environment variable")
        self.api_key, self.project_id, self.opener, self.sleep = api_key, project_id, opener, sleep

    def request(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        for attempt in range(6):
            request = urllib.request.Request(
                f"{API}/projects/{self.project_id}{path}", data=data, method=method,
                headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json",
                         "Content-Type": "application/json", "User-Agent": "truyen-cd"})
            try:
                with self.opener(request, timeout=60) as response:
                    raw = response.read()
                return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as error:
                if error.code in RETRY_STATUS and attempt < 5:
                    self.sleep(5 * (attempt + 1))
                    continue
                detail = error.read()[:300].decode("utf-8", "replace")
                raise RuntimeError(f"Neon API {method} {path} -> HTTP {error.code}: {detail}") from None
        raise RuntimeError("unreachable")

    def branches(self) -> list[dict]:
        return self.request("GET", "/branches").get("branches", [])

    def delete(self, branch: dict) -> None:
        self.request("DELETE", f"/branches/{branch['id']}")

    def create(self, name: str) -> dict:
        # No "endpoints": the backup needs no compute until someone restores from it.
        return self.request("POST", "/branches", {"branch": {"name": name}}).get("branch", {})


def run(neon: Neon, sha: str, keep: int, now: datetime) -> dict:
    if keep < 1:
        raise ValueError("--keep must be at least 1")
    name = branch_name(sha, now)
    # Make room first: the new backup must never fail on the branch limit.
    for branch in stale_branches(neon.branches(), keep - 1):
        print(f"Removing old deploy backup {branch['name']}")
        neon.delete(branch)
    created = neon.create(name)
    if created.get("name") != name:
        raise RuntimeError("Neon did not confirm the new backup branch")
    print(f"Created Neon backup branch {name} ({created.get('id', '?')})")
    return created


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sha", required=True)
    parser.add_argument("--keep", type=int, default=3)
    args = parser.parse_args(argv)
    neon = Neon(os.environ.get("NEON_API_KEY", ""), os.environ.get("NEON_PROJECT_ID", "").strip())
    created = run(neon, args.sha.strip().lower(), args.keep, datetime.now(timezone.utc))
    for target, line in (("GITHUB_OUTPUT", f"branch={created['name']}\n"),
                         ("GITHUB_STEP_SUMMARY", f"- Sao lưu Neon trước deploy: nhánh `{created['name']}`\n")):
        if os.environ.get(target):
            with open(os.environ[target], "a", encoding="utf-8") as handle:
                handle.write(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())

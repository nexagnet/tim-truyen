"""Every inline <script> a page ships must at least parse: one syntax error disables all JavaScript on that page."""
import json
import re
import shutil
import subprocess

import pytest

from app.routes import account, admin, auth, public

NODE = shutil.which("node")
SCRIPT = re.compile(r"<script(?P<attrs>[^>]*)>(?P<body>.*?)</script>", re.S | re.I)
CHECKER = """
const vm = require('vm');
const scripts = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const bad = [];
scripts.forEach(({page, code}) => { try { new vm.Script(code); } catch (e) { bad.push(page + ': ' + e.message); } });
console.log(JSON.stringify(bad));
"""


def inline_scripts(page, html):
    for match in SCRIPT.finditer(html):
        attrs = match.group("attrs")
        kind = re.search(r'type=["\']([^"\']+)', attrs)
        if "src=" in attrs or (kind and "javascript" not in kind.group(1) and kind.group(1) != "module"):
            continue
        if match.group("body").strip():
            yield {"page": page, "code": match.group("body")}


def static_get_paths():
    paths = set()
    for router in (auth.router, account.router, public.router, admin.router):
        for route in router.routes:
            path = getattr(route, "path", "")
            if "GET" in getattr(route, "methods", ()) and "{" not in path and not path.startswith("/api"):
                paths.add(path)
    return sorted(paths)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.asyncio
async def test_inline_scripts_parse(admin_client, sample_novel):
    novel = f"/truyen/truyen-thu-{sample_novel.id}"
    pages = static_get_paths() + [novel, f"{novel}/chuong-1", f"{novel}/chuong-2"]
    scripts, checked = [], 0
    for path in pages:
        response = await admin_client.get(path, follow_redirects=True)
        if response.status_code != 200 or "text/html" not in response.headers.get("content-type", ""):
            continue
        checked += 1
        scripts.extend(inline_scripts(path, response.text))
    assert checked >= 10 and any(item["page"].endswith("chuong-1") for item in scripts)
    result = subprocess.run([NODE, "-e", CHECKER], input=json.dumps(scripts), capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == []

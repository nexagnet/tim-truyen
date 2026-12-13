"""The site is called "Tìm Truyện". The old name must not come back in anything a visitor, admin or mail recipient sees."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
OLD_NAME = re.compile(r"truyện\s+dịch\s+việt|truyen\s+dich\s+viet|TRUYỆN DỊCH VIỆT", re.IGNORECASE)
SKIP_SUFFIXES = {".css", ".png", ".jpg", ".jpeg", ".ico", ".woff", ".woff2", ".gz"}


def test_no_old_site_name_in_the_app_or_docs():
    offenders = []
    for folder in ("app", "edge", "scripts", "docs", "README.md"):
        target = ROOT / folder
        files = [target] if target.is_file() else target.rglob("*")
        for path in files:
            if (not path.is_file() or path.suffix in SKIP_SUFFIXES or "node_modules" in path.parts
                    or path.name.startswith("PROJECT_REVIEW") or path.name.endswith(".min.js")):
                continue
            if OLD_NAME.search(path.read_text(encoding="utf-8", errors="ignore")):
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


@pytest.mark.asyncio
async def test_pages_manifest_and_api_title_use_the_new_name(client, sample_novel):
    from app.main import app
    assert app.title == "Tìm Truyện"
    manifest = (await client.get("/manifest.webmanifest")).json()
    assert manifest["name"] == manifest["short_name"] == "Tìm Truyện"
    for path in ("/", "/gioi-thieu", "/dieu-khoan", "/chinh-sach-bao-mat", "/dmca", "/lien-he", "/the-loai", "/bang-xep-hang",
                 "/admin/login", f"/truyen/truyen-thu-{sample_novel.id}", f"/truyen/truyen-thu-{sample_novel.id}/chuong-1"):
        page = await client.get(path, follow_redirects=True)
        assert page.status_code == 200, path
        assert OLD_NAME.search(page.text) is None, path
        assert "Tìm Truyện" in page.text, path


def test_totp_issuer_uses_the_new_name():
    from app.totp import provisioning_uri
    assert "issuer=T%C3%ACm%20Truy%E1%BB%87n" in provisioning_uri("ABCDEFGH", "admin")

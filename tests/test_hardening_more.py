"""Batch 1 leftovers: Turnstile, CSP modes, admin hash format, reserved names, live comments, author report."""
import httpx
import pytest

from app import auth, config, turnstile
from app.main import csp_headers
from app.maintenance import shared_author_report
from app.models import Novel

pytestmark = pytest.mark.asyncio


# --- Turnstile ------------------------------------------------------------------

def mock_cloudflare(monkeypatch, handler):
    monkeypatch.setattr(turnstile, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_turnstile_is_off_without_a_secret():
    assert await turnstile.verify("") is True


async def test_turnstile_verifies_with_cloudflare(monkeypatch):
    monkeypatch.setattr(config, "TURNSTILE_SECRET", "secret")
    seen = {}

    def handler(request):
        seen["body"] = request.content.decode()
        return httpx.Response(200, json={"success": "good" in seen["body"]})

    mock_cloudflare(monkeypatch, handler)
    assert await turnstile.verify("good-token", "1.2.3.4") is True
    assert "secret=secret" in seen["body"] and "remoteip=1.2.3.4" in seen["body"]
    assert await turnstile.verify("bad-token") is False
    assert await turnstile.verify("") is False


async def test_turnstile_fails_closed_when_cloudflare_is_down(monkeypatch):
    monkeypatch.setattr(config, "TURNSTILE_SECRET", "secret")

    def handler(request):
        raise httpx.ConnectError("down")

    mock_cloudflare(monkeypatch, handler)
    assert await turnstile.verify("token") is False


async def test_comment_and_register_need_a_token_when_enabled(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "TURNSTILE_SECRET", "secret")
    monkeypatch.setattr(config, "TURNSTILE_SITEKEY", "site")
    mock_cloudflare(monkeypatch, lambda request: httpx.Response(200, json={"success": "ok" in request.content.decode()}))
    url = f"/api/novels/{sample_novel.id}/comments"
    assert (await client.post(url, json={"content": "hay"})).status_code == 400
    assert (await client.post(url, json={"content": "hay", "turnstile_token": "ok"})).status_code == 200
    assert (await client.post("/api/user/register", json={"username": "no_token", "password": "Password123!"})).status_code == 400
    assert (await client.post("/api/user/register", json={"username": "has_token", "password": "Password123!",
                                                          "turnstile_token": "ok"})).status_code == 200
    page = await client.get(f"/truyen/truyen-thu-{sample_novel.id}")
    assert 'class="cf-turnstile"' in page.text and 'data-sitekey="site"' in page.text
    assert "challenges.cloudflare.com/turnstile" in page.text


async def test_no_widget_without_turnstile(client, sample_novel):
    page = (await client.get(f"/truyen/truyen-thu-{sample_novel.id}")).text
    assert "class=\"cf-turnstile\"" not in page and "turnstile/v0/api.js" not in page


# --- CSP --------------------------------------------------------------------------

async def test_csp_modes(client, monkeypatch):
    assert set(csp_headers("n")) == {"Content-Security-Policy"}
    assert "script-src" not in csp_headers("n")["Content-Security-Policy"]
    monkeypatch.setattr(config, "CSP_MODE", "report-only")
    headers = csp_headers("abc")
    assert "script-src" not in headers["Content-Security-Policy"]
    assert "'nonce-abc'" in headers["Content-Security-Policy-Report-Only"]
    assert "report-uri /api/csp-report" in headers["Content-Security-Policy-Report-Only"]
    monkeypatch.setattr(config, "CSP_MODE", "enforce")
    assert "'nonce-abc'" in csp_headers("abc")["Content-Security-Policy"]
    assert "Content-Security-Policy-Report-Only" not in csp_headers("abc")


async def test_report_only_header_and_matching_nonces_on_a_page(client, monkeypatch):
    monkeypatch.setattr(config, "CSP_MODE", "report-only")
    response = await client.get("/")
    header = response.headers["Content-Security-Policy-Report-Only"]
    nonce = header.split("'nonce-")[1].split("'")[0]
    assert f'nonce="{nonce}"' in response.text
    assert "<script>" not in response.text


async def test_csp_report_endpoint_accepts_reports(client):
    response = await client.post("/api/csp-report", content=b'{"csp-report": {"violated-directive": "script-src"}}',
                                 headers={"Content-Type": "application/csp-report"})
    assert response.status_code == 204
    assert (await client.post("/api/csp-report", content=b"not json")).status_code == 204


# --- admin hash format ----------------------------------------------------------------

def test_hash_format_detection():
    assert auth.is_password_hash(config.ADMIN_PASSWORD_HASH)
    assert auth.is_password_hash(auth.password_hash("a-long-enough-password"))
    for bad in ["", "plaintext", "pbkdf2_sha256:abc:salt:digest", "pbkdf2_sha256:1000::digest", "md5:1:2:3"]:
        assert not auth.is_password_hash(bad)


async def test_admin_login_is_refused_with_a_malformed_hash(client, monkeypatch):
    monkeypatch.setattr(config, "ADMIN_PASSWORD_HASH", "plain-text-password")
    token = (await client.get("/api/auth/csrf")).json()["csrf_token"]
    response = await client.post("/admin/login", data={"username": "testadmin", "password": "plain-text-password", "csrf_token": token})
    assert response.status_code == 401


# --- reserved usernames -----------------------------------------------------------------

@pytest.mark.parametrize("name", ["admin", "Root", "moderator", "quantri", "admin_01", "my_admin"])
async def test_reserved_usernames_are_refused(client, name):
    response = await client.post("/api/user/register", json={"username": name, "password": "Password123!"})
    assert response.status_code == 400


async def test_reserved_display_name_is_refused(client):
    response = await client.post("/api/user/register", json={"username": "ordinary_user", "password": "Password123!",
                                                              "display_name": "Quản Trị Viên"})
    assert response.status_code == 400


# --- live comments ------------------------------------------------------------------------

async def test_comment_list_is_never_cached(client, sample_novel):
    response = await client.get(f"/api/novels/{sample_novel.id}/comments")
    assert response.headers["cache-control"] == "no-store"
    assert "refreshComments" in (await client.get(f"/truyen/truyen-thu-{sample_novel.id}")).text


# --- shared author report ---------------------------------------------------------------------

async def test_shared_author_report(db):
    db.add_all([
        Novel(title="甲", author="蛊真人", source_url="https://www.piaotia.com/html/1/1/index.html"),
        Novel(title="乙", author="蛊真人", source_url="https://www.piaotia.com/html/1/2/index.html"),
        Novel(title="丙", author="蛊真人 ", source_url="https://www.piaotia.com/html/1/3/index.html"),
        Novel(title="丁", author="忘语", source_url="https://www.piaotia.com/html/1/4/index.html"),
        Novel(title="丁", author="忘语", source_url="https://www.piaotia.com/html/1/5/index.html"),  # same work, two mirrors
        Novel(title="戊", author=None, source_url="https://www.piaotia.com/html/1/6/index.html"),
    ])
    await db.commit()
    report = await shared_author_report(db)
    assert [(item["author"], item["works"]) for item in report] == [("蛊真人", 3)]
    assert [n["title"] for n in report[0]["novels"]] == ["甲", "乙", "丙"]
    assert await shared_author_report(db, minimum=4) == []

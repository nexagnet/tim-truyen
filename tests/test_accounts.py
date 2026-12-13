"""Batch 2: Google sign-in, email and password reset, profile, replies and reports, admin TOTP."""
import base64
import json
import re
import time
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import select, text

from app import config, google_oauth, mailer, totp
from app.auth import utcnow
from app.database import engine, migrate_accounts
from app.models import Comment, EmailToken, User, UserIdentity

pytestmark = pytest.mark.asyncio
PASSWORD = "Password123!"


def jwt(claims):
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"header.{body}.signature"


@pytest.fixture
def google(monkeypatch):
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", "client-id")
    monkeypatch.setattr(config, "GOOGLE_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr(config, "GOOGLE_REDIRECT_URI", "https://site.test/dang-nhap/google/callback")
    state = {"claims": {}}

    def handler(request):
        assert request.url.host == "oauth2.googleapis.com"
        return httpx.Response(200, json={"id_token": jwt(state["claims"])})

    monkeypatch.setattr(google_oauth, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return state


async def begin(client, link=False):
    response = await client.get("/dang-nhap/google" + ("?link=1" if link else ""))
    assert response.status_code == 303
    query = parse_qs(urlparse(response.headers["location"]).query)
    assert query["client_id"] == ["client-id"] and query["scope"] == ["openid email profile"]
    return query["state"][0], query["nonce"][0]


def claims_for(nonce, sub="google-1", email="doc.gia@example.com", **extra):
    return {"iss": "https://accounts.google.com", "aud": "client-id", "exp": time.time() + 600, "nonce": nonce,
            "sub": sub, "email": email, "email_verified": True, "name": "Độc Giả", **extra}


# --- Google -------------------------------------------------------------------------------------

async def test_google_is_off_by_default(client):
    assert (await client.get("/dang-nhap/google")).status_code == 404


async def test_google_first_login_creates_an_account_and_second_reuses_it(client, google, db):
    state, nonce = await begin(client)
    google["claims"] = claims_for(nonce)
    response = await client.get(f"/dang-nhap/google/callback?code=abc&state={state}")
    assert response.status_code == 303 and "tdv_user_session" in response.cookies
    me = (await client.get("/api/user/me")).json()
    assert me["authenticated"] and me["user"]["display_name"] == "Độc Giả" and me["user"]["username"].startswith("g_")
    user = await db.scalar(select(User))
    assert user.email == "doc.gia@example.com" and user.email_verified_at is not None
    assert user.password_hash == "!"

    await client.post("/api/user/logout")
    state, nonce = await begin(client)
    google["claims"] = claims_for(nonce)
    await client.get(f"/dang-nhap/google/callback?code=abc&state={state}")
    assert len((await db.scalars(select(User))).all()) == 1


async def test_google_never_merges_by_email(client, google, db):
    await client.post("/api/user/register", json={"username": "old_user", "password": PASSWORD})
    owner = await db.scalar(select(User).where(User.username == "old_user"))
    owner.email, owner.email_verified_at = "doc.gia@example.com", utcnow()
    await db.commit()
    await client.post("/api/user/logout")
    state, nonce = await begin(client)
    google["claims"] = claims_for(nonce)
    await client.get(f"/dang-nhap/google/callback?code=abc&state={state}")
    me = (await client.get("/api/user/me")).json()["user"]
    assert me["username"].startswith("g_")
    newcomer = await db.scalar(select(User).where(User.username == me["username"]))
    assert newcomer.email is None  # the address already belongs to another account


@pytest.mark.parametrize("change,message", [
    ({"nonce": "other"}, "không khớp"), ({"email_verified": False}, "chưa được xác minh"),
    ({"aud": "someone-else"}, "không hợp lệ"), ({"iss": "https://evil.test"}, "không hợp lệ"),
    ({"exp": time.time() - 5}, "hết hạn"), ({"sub": ""}, "không hợp lệ")])
async def test_google_rejects_bad_claims(client, google, change, message):
    state, nonce = await begin(client)
    google["claims"] = {**claims_for(nonce), **change}
    response = await client.get(f"/dang-nhap/google/callback?code=abc&state={state}")
    assert response.status_code == 400 and message in response.text
    assert (await client.get("/api/user/me")).json()["authenticated"] is False


async def test_google_checks_state_and_cookie(client, google):
    state, nonce = await begin(client)
    google["claims"] = claims_for(nonce)
    assert (await client.get("/dang-nhap/google/callback?code=abc&state=forged")).status_code == 400
    assert (await client.get("/dang-nhap/google/callback?code=abc")).status_code == 400
    assert (await client.get("/dang-nhap/google/callback?error=access_denied&state=" + state)).status_code == 400
    client.cookies.clear()
    assert (await client.get(f"/dang-nhap/google/callback?code=abc&state={state}")).status_code == 400


async def test_google_token_endpoint_failure_is_reported(client, google, monkeypatch):
    state, nonce = await begin(client)
    monkeypatch.setattr(google_oauth, "http_client", lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(400, json={"error": "invalid_grant"}))))
    response = await client.get(f"/dang-nhap/google/callback?code=abc&state={state}")
    assert response.status_code == 400


async def test_link_google_to_a_password_account(client, google, db):
    await client.post("/api/user/register", json={"username": "linker", "password": PASSWORD})
    state, nonce = await begin(client, link=True)
    google["claims"] = claims_for(nonce, sub="g-link")
    response = await client.get(f"/dang-nhap/google/callback?code=abc&state={state}")
    assert response.status_code == 303 and response.headers["location"] == "/tai-khoan"
    identity = await db.scalar(select(UserIdentity))
    assert identity.subject == "g-link"
    assert "đã liên kết với Google" in (await client.get("/tai-khoan")).text

    # a second account cannot take the same Google identity
    await client.post("/api/user/logout")
    await client.post("/api/user/register", json={"username": "thief", "password": PASSWORD})
    state, nonce = await begin(client, link=True)
    google["claims"] = claims_for(nonce, sub="g-link")
    assert (await client.get(f"/dang-nhap/google/callback?code=abc&state={state}")).status_code == 409


def test_claim_checks_directly():
    config.GOOGLE_CLIENT_ID = "client-id"
    ok = google_oauth.check_claims(claims_for("n"), "n")
    assert ok["email"] == "doc.gia@example.com" and ok["subject"] == "google-1"
    assert google_oauth.check_claims({**claims_for("n"), "aud": ["x", "client-id"]}, "n")["subject"]
    config.GOOGLE_CLIENT_ID = ""


# --- email and reset -------------------------------------------------------------------------------

@pytest.fixture
def outbox(monkeypatch):
    sent = AsyncMock(return_value=True)
    monkeypatch.setattr(mailer, "send", sent)
    monkeypatch.setattr(mailer, "enabled", lambda: True)
    return sent


def link_in(sent, index=-1):
    return re.search(r"https?://\S+", sent.await_args_list[index].args[2]).group(0)


async def test_email_verification_then_password_reset(client, outbox, db):
    await client.post("/api/user/register", json={"username": "forgetful", "password": PASSWORD})
    assert (await client.post("/api/user/email", json={"email": "not an email"})).status_code == 400
    response = await client.post("/api/user/email", json={"email": "Forgetful@Example.com"})
    assert response.json() == {"success": True, "verified": False, "mail_sent": True}
    verify_link = link_in(outbox)
    assert (await client.get("/xac-minh-email?token=wrong")).status_code == 400
    assert (await client.get(urlparse(verify_link).path + "?" + urlparse(verify_link).query)).status_code == 200
    user = await db.scalar(select(User).where(User.username == "forgetful"))
    await db.refresh(user)
    assert user.email == "forgetful@example.com" and user.email_verified_at is not None

    await client.post("/api/user/logout")
    answer = (await client.post("/api/user/password/forgot", json={"email": "forgetful@example.com"})).json()
    unknown = (await client.post("/api/user/password/forgot", json={"email": "nobody@example.com"})).json()
    assert answer == unknown  # same words whether or not the address exists
    assert outbox.await_count == 2  # verification + one reset; none for the stranger
    token = parse_qs(urlparse(link_in(outbox)).query)["token"][0]

    assert (await client.post("/api/user/password/reset", json={"token": "x" * 20, "password": "NewPass456!"})).status_code == 400
    assert (await client.post("/api/user/password/reset", json={"token": token, "password": "NewPass456!"})).status_code == 200
    assert (await client.post("/api/user/password/reset", json={"token": token, "password": "Another789!"})).status_code == 400
    assert (await client.post("/api/user/login", json={"username": "forgetful", "password": PASSWORD})).status_code == 401
    assert (await client.post("/api/user/login", json={"username": "forgetful", "password": "NewPass456!"})).status_code == 200


async def test_reset_is_only_sent_to_verified_addresses(client, outbox, db):
    await client.post("/api/user/register", json={"username": "unverified", "password": PASSWORD})
    await client.post("/api/user/email", json={"email": "u@example.com"})
    outbox.reset_mock()
    await client.post("/api/user/password/forgot", json={"email": "u@example.com"})
    outbox.assert_not_awaited()


async def test_reset_token_expires_and_ends_other_sessions(client, outbox, db):
    await client.post("/api/user/register", json={"username": "expiring", "password": PASSWORD})
    user = await db.scalar(select(User).where(User.username == "expiring"))
    user.email, user.email_verified_at = "e@example.com", utcnow()
    await db.commit()
    await client.post("/api/user/password/forgot", json={"email": "e@example.com"})
    token = parse_qs(urlparse(link_in(outbox)).query)["token"][0]
    row = await db.scalar(select(EmailToken))
    assert row.token_hash != token  # only the hash is stored
    row.expires_at = utcnow()
    await db.commit()
    assert (await client.post("/api/user/password/reset", json={"token": token, "password": "NewPass456!"})).status_code == 400
    await client.post("/api/user/password/forgot", json={"email": "e@example.com"})
    token = parse_qs(urlparse(link_in(outbox)).query)["token"][0]
    assert (await client.post("/api/user/password/reset", json={"token": token, "password": "NewPass456!"})).status_code == 200
    assert (await client.get("/api/user/me")).json()["authenticated"] is False


async def test_email_cannot_be_taken_twice(client, db):
    await client.post("/api/user/register", json={"username": "first_one", "password": PASSWORD})
    assert (await client.post("/api/user/email", json={"email": "same@example.com"})).status_code == 200
    await client.post("/api/user/logout")
    await client.post("/api/user/register", json={"username": "second_one", "password": PASSWORD})
    assert (await client.post("/api/user/email", json={"email": "SAME@example.com"})).status_code == 409


async def test_forgot_page_without_mail_and_rate_limit(client):
    assert "chưa được bật" in (await client.get("/quen-mat-khau")).text
    codes = [(await client.post("/api/user/password/forgot", json={"email": "a@example.com"})).status_code for _ in range(5)]
    assert codes[:3] == [200] * 3 and codes[3] == 429


async def test_mailer_providers(monkeypatch):
    seen = []
    monkeypatch.setattr(mailer, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(
        lambda request: (seen.append(request), httpx.Response(202, json={}))[1])))
    monkeypatch.setattr(config, "MAIL_FROM", "Truyện <no-reply@site.test>")
    assert await mailer.send("a@b.co", "s", "t") is False  # no key: off
    monkeypatch.setattr(config, "RESEND_API_KEY", "re_key")
    assert await mailer.send("a@b.co", "s", "t") is True
    assert seen[-1].url.host == "api.resend.com" and seen[-1].headers["authorization"] == "Bearer re_key"
    monkeypatch.setattr(config, "RESEND_API_KEY", "")
    monkeypatch.setattr(config, "BREVO_API_KEY", "br_key")
    assert await mailer.send("a@b.co", "s", "t") is True
    assert seen[-1].url.host == "api.brevo.com" and json.loads(seen[-1].content)["sender"]["email"] == "no-reply@site.test"
    monkeypatch.setattr(mailer, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(
        lambda request: (_ for _ in ()).throw(httpx.ConnectError("down")))))
    assert await mailer.send("a@b.co", "s", "t") is False


# --- profile -----------------------------------------------------------------------------------------

async def test_profile_update_and_account_page(client):
    assert "chưa đăng nhập" in (await client.get("/tai-khoan")).text
    await client.post("/api/user/register", json={"username": "profiled", "password": PASSWORD})
    page = await client.get("/tai-khoan")
    assert page.headers["cache-control"] == "private, no-store" and "profiled" in page.text
    assert (await client.post("/api/user/profile", json={"display_name": "Admin", "avatar": "🐉"})).status_code == 400
    ok = await client.post("/api/user/profile", json={"display_name": "  Tên   Mới ", "avatar": "🐉"})
    assert ok.json() == {"success": True, "display_name": "Tên Mới", "avatar": "🐉"}
    assert (await client.get("/api/user/me")).json()["user"]["display_name"] == "Tên Mới"
    assert (await client.post("/api/user/profile", json={"display_name": "x"})).status_code == 200


async def test_profile_requires_login(client):
    for method, path, body in [("post", "/api/user/profile", {"display_name": "x"}), ("post", "/api/user/email", {"email": "a@b.co"}),
                               ("post", "/api/user/password/change", {"new_password": "abcdef"}), ("post", "/api/user/logout-all", None),
                               ("delete", "/api/user", {"password": "x"})]:
        assert (await client.request(method, path, json=body)).status_code == 401, path


async def test_change_password_and_logout_everywhere(client, db):
    await client.post("/api/user/register", json={"username": "changer", "password": PASSWORD})
    assert (await client.post("/api/user/password/change", json={"current_password": "wrong", "new_password": "NewPass456!"})).status_code == 403
    assert (await client.post("/api/user/password/change", json={"current_password": PASSWORD, "new_password": "NewPass456!"})).status_code == 200
    assert (await client.get("/api/user/me")).json()["authenticated"] is True  # this device stays signed in
    other = httpx.AsyncClient(transport=client._transport, base_url="http://test")
    assert (await other.post("/api/user/login", json={"username": "changer", "password": "NewPass456!"})).status_code == 200
    assert (await client.post("/api/user/logout-all")).status_code == 200
    assert (await other.get("/api/user/me")).json()["authenticated"] is False
    await other.aclose()


async def test_delete_account_keeps_comments_anonymised(client, sample_novel, db):
    await client.post("/api/user/register", json={"username": "leaving", "password": PASSWORD, "display_name": "Người Đi"})
    await client.post(f"/api/novels/{sample_novel.id}/comments", json={"content": "để lại"})
    assert (await client.request("DELETE", "/api/user", json={"password": "wrong"})).status_code == 403
    assert (await client.request("DELETE", "/api/user", json={"password": PASSWORD})).status_code == 200
    assert await db.scalar(select(User)) is None
    comment = await db.scalar(select(Comment))
    await db.refresh(comment)
    assert comment.user_name == "Người dùng đã xoá" and comment.user_id is None and comment.actor_key is None
    assert (await client.get("/api/user/me")).json()["authenticated"] is False
    listed = (await client.get(f"/api/novels/{sample_novel.id}/comments")).json()
    assert listed[0]["is_guest"] is False


async def test_delete_google_only_account_needs_the_username(client, google, db):
    state, nonce = await begin(client)
    google["claims"] = claims_for(nonce)
    await client.get(f"/dang-nhap/google/callback?code=abc&state={state}")
    username = (await client.get("/api/user/me")).json()["user"]["username"]
    assert (await client.request("DELETE", "/api/user", json={"confirm_username": "nope"})).status_code == 403
    assert (await client.request("DELETE", "/api/user", json={"confirm_username": username})).status_code == 200
    assert await db.scalar(select(UserIdentity)) is None


# --- replies and reports ------------------------------------------------------------------------------

async def test_replies_one_level_guest_label_and_reports(client, sample_novel, admin_client, db):
    url = f"/api/novels/{sample_novel.id}/comments"
    top = (await client.post(url, json={"content": "gốc"})).json()
    assert top["is_guest"] is True and top["parent_id"] is None
    client._transport.app.state.rate_limiter.clear()
    reply = await client.post(url, json={"content": "trả lời", "parent_id": top["id"]})
    assert reply.status_code == 200 and reply.json()["parent_id"] == top["id"]
    client._transport.app.state.rate_limiter.clear()
    assert (await client.post(url, json={"content": "lồng nhau", "parent_id": reply.json()["id"]})).status_code == 404
    assert (await client.post(url, json={"content": "sai chương", "parent_id": top["id"], "chapter_index": 1})).status_code == 404
    assert (await client.post(url, json={"content": "không có", "parent_id": 9999})).status_code == 404
    listed = (await client.get(url)).json()
    assert {c["content"]: c["parent_id"] for c in listed} == {"gốc": None, "trả lời": top["id"]}

    first = await client.post(f"/api/comments/{top['id']}/report", json={"reason": "spam"})
    again = await client.post(f"/api/comments/{top['id']}/report", json={})
    assert first.json()["new"] is True and again.json()["new"] is False
    assert (await client.post("/api/comments/9999/report", json={})).status_code == 404
    reported = (await admin_client.get("/api/admin/comments?state=reported")).json()["items"]
    assert [(c["content"], c["reports"]) for c in reported] == [("gốc", 1)]


async def test_signed_in_comment_is_not_a_guest(client, sample_novel):
    await client.post("/api/user/register", json={"username": "member_a", "password": PASSWORD})
    posted = (await client.post(f"/api/novels/{sample_novel.id}/comments", json={"content": "xin chào"})).json()
    assert posted["is_guest"] is False
    assert (await client.get(f"/api/novels/{sample_novel.id}/comments")).json()[0]["is_guest"] is False


# --- admin second step -----------------------------------------------------------------------------------

RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # RFC 6238 test key "12345678901234567890"


def test_totp_matches_rfc_vectors():
    assert totp.code_at(RFC_SECRET, 59 // 30) == "287082"
    assert totp.code_at(RFC_SECRET, 1111111109 // 30) == "081804"
    assert totp.code_at(RFC_SECRET, 1234567890 // 30) == "005924"


def test_totp_window_replay_and_garbage():
    secret = totp.new_secret()
    now = 1_700_000_000
    code = totp.code_at(secret, now // 30)
    assert totp.verify(secret, code, now=now)
    assert not totp.verify(secret, code, now=now)  # no replay
    assert totp.verify(secret, totp.code_at(secret, now // 30 + 1), now=now)  # one step of drift
    assert not totp.verify(secret, totp.code_at(secret, now // 30 + 5), now=now)
    for junk in ["", "12345", "abcdef", "1234567", None]:
        assert not totp.verify(secret, junk, now=now)
    assert not totp.verify("not base32!!", "123456", now=now)
    assert totp.provisioning_uri(secret, "admin").startswith("otpauth://totp/T%C3%ACm%20Truy%E1%BB%87n:admin?secret=")


async def test_admin_login_needs_the_code_when_configured(client, monkeypatch):
    secret = totp.new_secret()
    monkeypatch.setattr(config, "ADMIN_TOTP_SECRET", secret)
    page = await client.get("/admin/login")
    assert 'name="totp_code"' in page.text
    token = (await client.get("/api/auth/csrf")).json()["csrf_token"]
    base = {"username": "testadmin", "password": "test-only-admin-password", "csrf_token": token}
    assert (await client.post("/admin/login", data=base)).status_code == 401
    assert (await client.post("/admin/login", data={**base, "totp_code": "000000"})).status_code == 401
    good = totp.code_at(secret, int(time.time() // 30))
    assert (await client.post("/admin/login", data={**base, "totp_code": good})).status_code == 303
    assert (await client.get("/admin")).status_code == 200


async def test_admin_login_page_has_no_code_field_by_default(client):
    assert 'name="totp_code"' not in (await client.get("/admin/login")).text


# --- migration ---------------------------------------------------------------------------------------------

async def test_account_columns_added_to_old_tables():
    async with engine.begin() as connection:
        await connection.execute(text("DROP TABLE users"))
        await connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(100), password_hash VARCHAR(255))"))
        await connection.execute(text("INSERT INTO users (username, password_hash) VALUES ('a', 'x'), ('b', 'y')"))
        await migrate_accounts(connection)
        await migrate_accounts(connection)
        await connection.execute(text("UPDATE users SET email = 'same@x.co' WHERE username = 'a'"))
        with pytest.raises(Exception):
            await connection.execute(text("UPDATE users SET email = 'same@x.co' WHERE username = 'b'"))

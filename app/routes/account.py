"""Reader accounts: Google sign-in, email and password reset, profile.

Every route here acts on the signed-in reader's own account, or is an anonymous entry point that
answers the same way whether or not an address exists. Nothing here touches the admin.
"""
import asyncio
import hashlib
import logging
import re
import secrets
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update

from app import comment_guard, config, google_oauth, mailer
from app.auth import (USER_COOKIE_NAME, USER_SESSION_TTL_SECONDS, check_origin, create_user_session, require_user,
                      user_password_hash, utcnow, verify_user_password)
from app.database import AsyncSessionLocal
from app.models import Comment, EmailToken, User, UserIdentity, UserSession
from app.routes.auth import RESERVED_USERNAMES
from app.web import templates

logger = logging.getLogger(__name__)
router = APIRouter()

TOKEN_TTL = timedelta(minutes=30)
UNUSABLE_PASSWORD = "!"  # accounts created through Google have no password until the reader sets one
EMAIL_PATTERN = re.compile(r"[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s.]{2,}")
AVATARS = ("🧙‍♂️", "⚔️", "🐉", "🌸", "🔥", "📜", "⚡", "🍶", "🦁", "🐀")
DELETED_NAME = "Người dùng đã xoá"


class EmailRequest(BaseModel):
    email: str = Field(..., max_length=254)


class ResetRequest(BaseModel):
    token: str = Field(..., min_length=10, max_length=200)
    password: str = Field(..., min_length=6, max_length=128)


class DigestRequest(BaseModel):
    enabled: bool


class ProfileRequest(BaseModel):
    display_name: str = Field(..., min_length=1, max_length=100)
    avatar: str = Field("🧙‍♂️", max_length=50)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field("", max_length=128)
    new_password: str = Field(..., min_length=6, max_length=128)


class DeleteAccountRequest(BaseModel):
    password: str = Field("", max_length=128)
    confirm_username: str = Field("", max_length=100)


def has_password(user: User) -> bool:
    return bool(user.password_hash) and user.password_hash != UNUSABLE_PASSWORD


def normalize_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        raise HTTPException(400, "Địa chỉ email không hợp lệ.")
    return email


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def set_session_cookie(response, token: str) -> None:
    response.set_cookie(USER_COOKIE_NAME, token, max_age=USER_SESSION_TTL_SECONDS, httponly=True,
                        secure=config.SESSION_COOKIE_SECURE, samesite="lax", path="/")


def message_page(request: Request, title: str, message: str, status: int = 200):
    return templates.TemplateResponse(request=request, name="message.html", status_code=status,
                                      context={"title": title, "message": message})


async def issue_token(db, user: User, purpose: str, email: str) -> str:
    token = secrets.token_urlsafe(32)
    await db.execute(delete(EmailToken).where(EmailToken.user_id == user.id, EmailToken.purpose == purpose))
    await db.execute(delete(EmailToken).where(EmailToken.expires_at <= utcnow()))
    db.add(EmailToken(token_hash=token_hash(token), user_id=user.id, purpose=purpose, email=email,
                      expires_at=utcnow() + TOKEN_TTL))
    await db.commit()
    return token


def site_base(request: Request) -> str:
    return config.SITE_URL or str(request.base_url).rstrip("/")


# --- Google ---------------------------------------------------------------------------------

@router.get("/dang-nhap/google")
async def google_start(request: Request, link: int = Query(0, ge=0, le=1)):
    if not google_oauth.enabled():
        raise HTTPException(404, "Đăng nhập bằng Google chưa được bật.")
    if link and request.state.current_user is None:
        return RedirectResponse("/", status_code=303)
    state, cookie = google_oauth.start_flow("link" if link else "login")
    response = RedirectResponse(google_oauth.authorize_url(request, state, google_oauth.nonce_of(cookie)), status_code=303)
    response.set_cookie(google_oauth.COOKIE, cookie, max_age=google_oauth.FLOW_TTL, httponly=True,
                        secure=config.SESSION_COOKIE_SECURE, samesite="lax", path="/dang-nhap/google")
    return response


async def unique_username(db) -> str:
    while True:
        candidate = "g_" + secrets.token_hex(5)
        if await db.scalar(select(User.id).where(User.username == candidate)) is None:
            return candidate


@router.get("/dang-nhap/google/callback")
async def google_callback(request: Request, code: str = Query("", max_length=2048), state: str = Query("", max_length=200),
                          error: str = Query("", max_length=100)):
    if not google_oauth.enabled():
        raise HTTPException(404, "Đăng nhập bằng Google chưa được bật.")
    cookie = request.cookies.get(google_oauth.COOKIE, "")
    try:
        if error or not code:
            raise google_oauth.GoogleError("Bạn đã huỷ đăng nhập bằng Google.")
        nonce, mode = google_oauth.read_flow(cookie, state)
        identity = await google_oauth.exchange(request, code, nonce)
    except google_oauth.GoogleError as problem:
        response = message_page(request, "Đăng nhập Google không thành công", str(problem), 400)
        response.delete_cookie(google_oauth.COOKIE, path="/dang-nhap/google")
        return response

    current = request.state.current_user
    async with AsyncSessionLocal() as db:
        linked = await db.scalar(select(UserIdentity).where(UserIdentity.provider == "google",
                                                            UserIdentity.subject == identity["subject"]))
        if mode == "link":
            if current is None:
                return message_page(request, "Liên kết Google", "Hãy đăng nhập trước khi liên kết Google.", 400)
            if linked is not None and linked.user_id != current.id:
                return message_page(request, "Liên kết Google", "Tài khoản Google này đã liên kết với một tài khoản khác.", 409)
            if linked is None:
                db.add(UserIdentity(user_id=current.id, provider="google", subject=identity["subject"], email=identity["email"]))
                owner = await db.get(User, current.id)
                taken = await db.scalar(select(User.id).where(User.email == identity["email"], User.id != owner.id))
                if owner.email is None and taken is None:
                    owner.email, owner.email_verified_at = identity["email"], utcnow()
                await db.commit()
            response = RedirectResponse("/tai-khoan", status_code=303)
        else:
            if linked is not None:
                user_id = linked.user_id
            else:
                # Never merged by email: a new Google identity is a new account.
                user = User(username=await unique_username(db), password_hash=UNUSABLE_PASSWORD,
                            display_name=comment_guard.clean_name(identity["name"]) or identity["email"].split("@")[0][:100],
                            avatar="🧙‍♂️", data_json="{}")
                if comment_guard.is_reserved_name(user.display_name, config.ADMIN_USERNAME):
                    user.display_name = "Độc giả"
                if await db.scalar(select(User.id).where(User.email == identity["email"])) is None:
                    user.email, user.email_verified_at = identity["email"], utcnow()
                db.add(user)
                await db.flush()
                db.add(UserIdentity(user_id=user.id, provider="google", subject=identity["subject"], email=identity["email"]))
                await db.commit()
                user_id = user.id
            token, _ = await create_user_session(user_id)
            response = RedirectResponse("/", status_code=303)
            set_session_cookie(response, token)
    response.delete_cookie(google_oauth.COOKIE, path="/dang-nhap/google")
    return response


# --- Email, verification, reset ------------------------------------------------------------------

@router.post("/api/user/email")
async def set_email(payload: EmailRequest, request: Request, background: BackgroundTasks, user: User = Depends(require_user)):
    check_origin(request)
    email = normalize_email(payload.email)
    async with AsyncSessionLocal() as db:
        if await db.scalar(select(User.id).where(User.email == email, User.id != user.id)) is not None:
            raise HTTPException(409, "Email này đã được dùng cho tài khoản khác.")
        owner = await db.get(User, user.id)
        if owner.email != email:
            owner.email, owner.email_verified_at = email, None
        await db.commit()
        verified = owner.email_verified_at is not None
        token = None if verified else await issue_token(db, owner, "verify", email)
    if token and mailer.enabled():
        link = f"{site_base(request)}/xac-minh-email?token={token}"
        background.add_task(mailer.send, email, "Xác minh email - Truyện Dịch Việt",
                            f"Bấm vào liên kết sau để xác minh email (hết hạn sau 30 phút):\n{link}\n\nNếu bạn không yêu cầu, hãy bỏ qua thư này.")
    return {"success": True, "verified": verified, "mail_sent": bool(token and mailer.enabled())}


@router.get("/xac-minh-email", response_class=HTMLResponse)
async def verify_email(request: Request, token: str = Query("", max_length=200)):
    async with AsyncSessionLocal() as db:
        row = await db.get(EmailToken, token_hash(token)) if token else None
        if row is None or row.purpose != "verify" or row.expires_at <= utcnow():
            return message_page(request, "Xác minh email", "Liên kết không hợp lệ hoặc đã hết hạn.", 400)
        owner = await db.get(User, row.user_id)
        if owner is None or owner.email != row.email:
            return message_page(request, "Xác minh email", "Liên kết không hợp lệ hoặc đã hết hạn.", 400)
        owner.email_verified_at = utcnow()
        await db.delete(row)
        await db.commit()
    return message_page(request, "Xác minh email", "Email của bạn đã được xác minh. Từ giờ bạn có thể đặt lại mật khẩu qua email này.")


@router.get("/quen-mat-khau", response_class=HTMLResponse)
async def forgot_page(request: Request):
    return templates.TemplateResponse(request=request, name="forgot_password.html", context={"mail_enabled": mailer.enabled()})


@router.post("/api/user/password/forgot")
async def forgot_password(payload: EmailRequest, request: Request, background: BackgroundTasks):
    """Same answer whether or not the address belongs to an account."""
    check_origin(request)
    answer = {"success": True, "message": "Nếu email này đã được xác minh trên một tài khoản, chúng tôi đã gửi liên kết đặt lại mật khẩu."}
    try:
        email = normalize_email(payload.email)
    except HTTPException:
        return answer
    if not mailer.enabled():
        return answer
    async with AsyncSessionLocal() as db:
        user = await db.scalar(select(User).where(User.email == email, User.email_verified_at.isnot(None)))
        if user is None:
            return answer
        token = await issue_token(db, user, "reset", email)
    link = f"{site_base(request)}/dat-lai-mat-khau?token={token}"
    background.add_task(mailer.send, email, "Đặt lại mật khẩu - Truyện Dịch Việt",
                        f"Bấm vào liên kết sau để đặt mật khẩu mới (dùng một lần, hết hạn sau 30 phút):\n{link}\n\n"
                        "Nếu bạn không yêu cầu, hãy bỏ qua thư này; mật khẩu của bạn không đổi.")
    return answer


@router.get("/dat-lai-mat-khau", response_class=HTMLResponse)
async def reset_page(request: Request, token: str = Query("", max_length=200)):
    return templates.TemplateResponse(request=request, name="reset_password.html", context={"token": token})


@router.post("/api/user/password/reset")
async def reset_password(payload: ResetRequest, request: Request):
    check_origin(request)
    async with AsyncSessionLocal() as db:
        row = await db.get(EmailToken, token_hash(payload.token))
        if row is None or row.purpose != "reset" or row.expires_at <= utcnow():
            raise HTTPException(400, "Liên kết không hợp lệ hoặc đã hết hạn. Hãy yêu cầu liên kết mới.")
        user = await db.get(User, row.user_id)
        if user is None or user.email != row.email:
            raise HTTPException(400, "Liên kết không hợp lệ hoặc đã hết hạn. Hãy yêu cầu liên kết mới.")
        user.password_hash = await asyncio.to_thread(user_password_hash, payload.password)
        await db.execute(delete(UserSession).where(UserSession.user_id == user.id))  # sign out every device
        await db.execute(delete(EmailToken).where(EmailToken.user_id == user.id, EmailToken.purpose == "reset"))
        await db.commit()
    return {"success": True}


# --- Profile ----------------------------------------------------------------------------------------

@router.get("/tai-khoan", response_class=HTMLResponse)
async def account_page(request: Request):
    user = request.state.current_user
    context = {"account": None}
    if user is not None:
        async with AsyncSessionLocal() as db:
            providers = (await db.scalars(select(UserIdentity.provider).where(UserIdentity.user_id == user.id))).all()
        context["account"] = {"username": user.username, "display_name": user.display_name or user.username,
                              "avatar": user.avatar, "email": user.email or "", "email_verified": bool(user.email_verified_at),
                              "has_password": has_password(user), "google": "google" in providers,
                              "digest": bool(user.digest_enabled)}
    context.update(google_enabled=google_oauth.enabled(), mail_enabled=mailer.enabled(), avatars=AVATARS)
    response = templates.TemplateResponse(request=request, name="account.html", context=context)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@router.post("/api/user/profile")
async def update_profile(payload: ProfileRequest, request: Request, user: User = Depends(require_user)):
    check_origin(request)
    name = comment_guard.clean_name(payload.display_name)
    if not name:
        raise HTTPException(400, "Tên hiển thị không được để trống.")
    if comment_guard.is_reserved_name(name, config.ADMIN_USERNAME):
        raise HTTPException(400, "Tên hiển thị này không dùng được. Hãy chọn tên khác.")
    avatar = payload.avatar if payload.avatar in AVATARS else AVATARS[0]
    async with AsyncSessionLocal() as db:
        owner = await db.get(User, user.id)
        owner.display_name, owner.avatar = name, avatar
        await db.commit()
    return {"success": True, "display_name": name, "avatar": avatar}


@router.post("/api/user/digest")
async def set_digest(payload: DigestRequest, request: Request, user: User = Depends(require_user)):
    """Opt in or out of the weekly new-chapter email. Needs a verified address."""
    check_origin(request)
    async with AsyncSessionLocal() as db:
        owner = await db.get(User, user.id)
        if payload.enabled and owner.email_verified_at is None:
            raise HTTPException(400, "Hãy thêm và xác minh email trước khi bật thư báo chương mới.")
        if payload.enabled and not owner.digest_enabled:
            owner.digest_sent_at = utcnow()  # only chapters translated from now on
        owner.digest_enabled = payload.enabled
        await db.commit()
    return {"success": True, "enabled": payload.enabled}


@router.post("/api/user/password/change")
async def change_password(payload: ChangePasswordRequest, request: Request, user: User = Depends(require_user)):
    check_origin(request)
    async with AsyncSessionLocal() as db:
        owner = await db.get(User, user.id)
        if has_password(owner) and not await asyncio.to_thread(verify_user_password, payload.current_password, owner.password_hash):
            raise HTTPException(403, "Mật khẩu hiện tại không đúng.")
        owner.password_hash = await asyncio.to_thread(user_password_hash, payload.new_password)
        keep = request.state.user_session.token_hash if request.state.user_session else ""
        await db.execute(delete(UserSession).where(UserSession.user_id == owner.id, UserSession.token_hash != keep))
        await db.commit()
    return {"success": True}


@router.post("/api/user/logout-all")
async def logout_everywhere(request: Request, user: User = Depends(require_user)):
    check_origin(request)
    async with AsyncSessionLocal() as db:
        await db.execute(delete(UserSession).where(UserSession.user_id == user.id))
        await db.commit()
    response = JSONResponse({"success": True})
    response.delete_cookie(USER_COOKIE_NAME, path="/")
    return response


@router.delete("/api/user")
async def delete_account(payload: DeleteAccountRequest, request: Request, user: User = Depends(require_user)):
    """Removes the account and its sync data. Comments stay, signed "Người dùng đã xoá"."""
    check_origin(request)
    async with AsyncSessionLocal() as db:
        owner = await db.get(User, user.id)
        if has_password(owner):
            if not await asyncio.to_thread(verify_user_password, payload.password, owner.password_hash):
                raise HTTPException(403, "Mật khẩu không đúng.")
        elif payload.confirm_username != owner.username:
            raise HTTPException(403, "Hãy nhập đúng tên tài khoản để xác nhận xoá.")
        await db.execute(update(Comment).where(Comment.user_id == owner.id).values(
            user_id=None, user_name=DELETED_NAME, user_avatar="🧙‍♂️", actor_key=None))
        await db.delete(owner)  # sessions, identities and mail tokens go with it
        await db.commit()
    response = JSONResponse({"success": True})
    response.delete_cookie(USER_COOKIE_NAME, path="/")
    return response

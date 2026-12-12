import asyncio
import hmac
import json
import re
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from app import comment_guard, config, totp, turnstile, userdata
from app.auth import (COOKIE_NAME, LOGIN_COOKIE, USER_COOKIE_NAME, USER_SESSION_TTL_SECONDS,
                      check_origin, create_session, create_user_session, login_csrf,
                      require_admin, require_user, user_password_hash,
                      verify_login_csrf, verify_password, verify_user_password)
from app.database import AsyncSessionLocal
from app.models import AdminSession, User, UserSession
from app.web import templates

router = APIRouter()

USERNAME_PATTERN = re.compile(r"[a-z0-9_]{3,50}")
RESERVED_USERNAMES = frozenset({"admin", "root", "mod", "moderator", "support", "system", "staff", "owner", "null", "undefined"})


class UserRegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    password: str = Field(..., min_length=6, max_length=128)
    display_name: Optional[str] = Field(None, max_length=100)
    avatar: Optional[str] = Field("🧙‍♂️", max_length=50)
    initial_data: Optional[Dict[str, Any]] = None
    turnstile_token: str = Field(default="", max_length=2048)


class UserLoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=1, max_length=128)
    initial_data: Optional[Dict[str, Any]] = None


class UserSyncRequest(BaseModel):
    data: Dict[str, Any]


def set_login_cookie(response, token):
    response.set_cookie(LOGIN_COOKIE, token, max_age=900, httponly=True,
                        secure=config.SESSION_COOKIE_SECURE, samesite="lax", path="/")


def merge_user_data(existing_str: str, incoming_data: Optional[Dict[str, Any]]) -> str:
    try:
        current = json.loads(existing_str or "{}")
    except ValueError:
        current = {}
    return json.dumps(userdata.merge(current, incoming_data), ensure_ascii=False)


# ==========================================
# ADMIN AUTH ROUTES
# ==========================================

@router.get("/api/auth/csrf")
async def csrf_token(request: Request):
    session = request.state.admin_session
    token = session.csrf_token if session else login_csrf()
    response = JSONResponse({"csrf_token": token}, headers={"Cache-Control": "no-store"})
    if not session:
        set_login_cookie(response, token)
    return response


@router.get("/admin/login")
async def login_page(request: Request):
    token = login_csrf()
    response = templates.TemplateResponse(request=request, name="admin/login.html", context={"csrf_token": token, "error": None, "totp_required": bool(config.ADMIN_TOTP_SECRET)})
    set_login_cookie(response, token)
    return response


@router.post("/admin/login")
async def login(request: Request, username: str = Form(..., max_length=100), password: str = Form(..., max_length=1024),
                csrf_token: str = Form(""), totp_code: str = Form("", max_length=20)):
    check_origin(request)
    verify_login_csrf(request, csrf_token)
    valid_password = await asyncio.to_thread(verify_password, password, config.ADMIN_PASSWORD_HASH)
    # The second step is checked only after the password, and fails with the same message.
    valid_second_step = not config.ADMIN_TOTP_SECRET or totp.verify(config.ADMIN_TOTP_SECRET, totp_code)
    if not config.ADMIN_USERNAME or not hmac.compare_digest(username, config.ADMIN_USERNAME) or not valid_password or not valid_second_step:
        raise HTTPException(401, "Tên đăng nhập, mật khẩu hoặc mã xác thực không đúng.")
    token, _ = await create_session()
    response = RedirectResponse("/admin", status_code=303)
    response.set_cookie(COOKIE_NAME, token, max_age=config.SESSION_TTL_SECONDS,
                        httponly=True, secure=config.SESSION_COOKIE_SECURE, samesite="lax", path="/")
    response.delete_cookie(LOGIN_COOKIE)
    return response


@router.post("/admin/logout")
async def logout(session=Depends(require_admin)):
    async with AsyncSessionLocal() as db:
        await db.execute(delete(AdminSession).where(AdminSession.token_hash == session.token_hash))
        await db.commit()
    response = JSONResponse({"status": "logged_out"})
    response.delete_cookie(COOKIE_NAME)
    return response


# ==========================================
# READER USER AUTH & SYNC ROUTES
# ==========================================

@router.post("/api/user/register")
async def user_register(payload: UserRegisterRequest, request: Request):
    check_origin(request)
    username = payload.username.strip().lower()
    # ASCII only: str.isalnum() accepts look-alike letters from other scripts.
    if not USERNAME_PATTERN.fullmatch(username):
        raise HTTPException(400, "Tên tài khoản chỉ được chứa chữ cái a-z, số và dấu gạch dưới (3-50 ký tự).")

    if username in RESERVED_USERNAMES or comment_guard.is_reserved_name(username, config.ADMIN_USERNAME):
        raise HTTPException(400, "Tên tài khoản này không dùng được. Hãy chọn tên khác.")
    if payload.display_name and comment_guard.is_reserved_name(payload.display_name, config.ADMIN_USERNAME):
        raise HTTPException(400, "Tên hiển thị này không dùng được. Hãy chọn tên khác.")
    if not await turnstile.verify(payload.turnstile_token, request.state.actor_ip):
        raise HTTPException(400, "Không xác minh được bạn là người thật. Vui lòng tải lại trang và thử lại.")

    async with AsyncSessionLocal() as db:
        existing = await db.execute(select(User).where(User.username == username))
        if existing.scalar_one_or_none():
            raise HTTPException(400, "Tên tài khoản này đã có người sử dụng. Hãy chọn tên khác.")

        pw_hash = await asyncio.to_thread(user_password_hash, payload.password)
        data_json_str = merge_user_data("{}", payload.initial_data)

        user = User(
            username=username,
            password_hash=pw_hash,
            display_name=payload.display_name.strip() if payload.display_name else payload.username,
            avatar=payload.avatar or "🧙‍♂️",
            data_json=data_json_str
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)

        token, _ = await create_user_session(user.id)

    response = JSONResponse({
        "success": True,
        "user": {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "avatar": user.avatar,
            "data": json.loads(user.data_json or "{}")
        }
    })
    response.set_cookie(
        USER_COOKIE_NAME, token, max_age=USER_SESSION_TTL_SECONDS,
        httponly=True, secure=config.SESSION_COOKIE_SECURE, samesite="lax", path="/"
    )
    return response


@router.post("/api/user/login")
async def user_login(payload: UserLoginRequest, request: Request):
    check_origin(request)
    username = payload.username.strip().lower()

    async with AsyncSessionLocal() as db:
        result = await db.execute(select(User).where(User.username == username))
        user = result.scalar_one_or_none()
        if not user:
            raise HTTPException(401, "Tên tài khoản hoặc mật khẩu không chính xác.")

        valid = await asyncio.to_thread(verify_user_password, payload.password, user.password_hash)
        if not valid:
            raise HTTPException(401, "Tên tài khoản hoặc mật khẩu không chính xác.")

        if payload.initial_data:
            user.data_json = merge_user_data(user.data_json, payload.initial_data)
            await db.commit()
            await db.refresh(user)

        token, _ = await create_user_session(user.id)

    response = JSONResponse({
        "success": True,
        "user": {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "avatar": user.avatar,
            "data": json.loads(user.data_json or "{}")
        }
    })
    response.set_cookie(
        USER_COOKIE_NAME, token, max_age=USER_SESSION_TTL_SECONDS,
        httponly=True, secure=config.SESSION_COOKIE_SECURE, samesite="lax", path="/"
    )
    return response


@router.post("/api/user/logout")
async def user_logout(request: Request):
    check_origin(request)
    token = request.cookies.get(USER_COOKIE_NAME)
    if token:
        import hashlib
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        async with AsyncSessionLocal() as db:
            await db.execute(delete(UserSession).where(UserSession.token_hash == token_hash))
            await db.commit()

    response = JSONResponse({"success": True, "status": "logged_out"})
    response.delete_cookie(USER_COOKIE_NAME, path="/")
    return response


@router.get("/api/user/me")
async def user_me(request: Request):
    user = getattr(request.state, "current_user", None)
    if not user:
        return JSONResponse({"authenticated": False, "user": None})

    return JSONResponse({
        "authenticated": True,
        "user": {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "avatar": user.avatar,
            "data": json.loads(user.data_json or "{}")
        }
    })


@router.post("/api/user/sync")
async def user_sync(payload: UserSyncRequest, request: Request, user: User = Depends(require_user)):
    check_origin(request)
    async with AsyncSessionLocal() as db:
        db_user = await db.get(User, user.id)
        if not db_user:
            raise HTTPException(404, "Người dùng không tồn tại.")

        db_user.data_json = merge_user_data(db_user.data_json, payload.data)
        await db.commit()
        await db.refresh(db_user)
        updated_data = json.loads(db_user.data_json or "{}")

    return JSONResponse({
        "success": True,
        "data": updated_data
    })

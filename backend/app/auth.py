"""Single-administrator authentication with HMAC signed session tokens and cookie support."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

from fastapi import HTTPException, Request

from .security import _key

COOKIE_NAME = "chain_session"
TOKEN_TTL_SECONDS = 7 * 24 * 3600


def admin_password() -> str:
    return os.environ.get("APP_ADMIN_PASSWORD") or "admin123"


def is_default_password() -> bool:
    return not bool(os.environ.get("APP_ADMIN_PASSWORD"))


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _b64d(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def verify_password(password: str) -> bool:
    if password is None:
        return False
    return hmac.compare_digest(str(password).encode("utf-8"), admin_password().encode("utf-8"))


def create_session_token() -> tuple[str, int]:
    now = int(time.time())
    exp = now + TOKEN_TTL_SECONDS
    payload = {"sub": "admin", "iat": now, "exp": exp, "jti": secrets.token_hex(8)}
    body = _b64e(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = _b64e(hmac.new(_key(), body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{sig}", exp


def verify_session_token(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    try:
        body, sig = token.split(".", 1)
        expected = _b64e(hmac.new(_key(), body.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_b64d(body).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        if payload.get("sub") != "admin":
            return None
        return payload
    except Exception:
        return None


def token_from_request(request: Request) -> str | None:
    auth = request.headers.get("authorization") or request.headers.get("Authorization")
    if auth and auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(COOKIE_NAME)


def require_auth(request: Request) -> dict:
    token = token_from_request(request)
    payload = verify_session_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="未登录或会话已过期，请重新登录")
    return payload


def auth_me_payload() -> dict:
    return {
        "authenticated": True,
        "username": "admin",
        "role": "管理员（单用户）",
        "default_password_in_use": is_default_password(),
        "login_hint": "本地演示默认密码 admin123，可通过环境变量 APP_ADMIN_PASSWORD 修改" if is_default_password() else None,
    }

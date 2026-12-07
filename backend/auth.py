"""登录、会话与角色闸门。

角色：
- ``operator``（络筒一线，默认）：可开/结染程、可放行出库。
- ``outbound``（出库账号）：可撕出库签，但**不能**写染程结案旗。
- ``viewer``（只读账号）：只能看，不能撕签或改任何生产状态。
"""
from __future__ import annotations

import secrets
from typing import Any

from fastapi import HTTPException, Request, Response

from backend.config import LOGIN_PASS, LOGIN_USER, SESSION_COOKIE
from backend.db import session

_sessions: dict[str, dict[str, Any]] = {}

ROLE_OPERATOR = "operator"
ROLE_OUTBOUND = "outbound"
ROLE_VIEWER = "viewer"

# 账号 -> (口令, 显示名, 角色)
ACCOUNTS: dict[str, tuple[str, str, str]] = {
    LOGIN_USER: (LOGIN_PASS, "络筒一线", ROLE_OPERATOR),
    "outbound": ("outbound", "出库台", ROLE_OUTBOUND),
    "viewer": ("viewer", "只读稽核", ROLE_VIEWER),
}

# 撕出库签 / 放行出库允许的角色（只读账号不得撕签）
RELEASE_ROLES = {ROLE_OPERATOR, ROLE_OUTBOUND}
# 写染程结案旗只允许的操作角色（出库账号不能自造这面旗）
DYE_CLOSE_ROLES = {ROLE_OPERATOR}


def ensure_seed_user() -> None:
    with session() as conn:
        for username, (password, display_name, role) in ACCOUNTS.items():
            row = conn.execute(
                "SELECT id FROM users WHERE username=?", (username,)
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE users SET password=?, display_name=?, role=? WHERE username=?",
                    (password, display_name, role, username),
                )
                continue
            conn.execute(
                "INSERT INTO users(username,password,display_name,role) VALUES(?,?,?,?)",
                (username, password, display_name, role),
            )


def login(username: str, password: str, response: Response) -> dict[str, Any]:
    account = ACCOUNTS.get(username)
    if not account or account[0] != password:
        raise HTTPException(status_code=401, detail="账号或口令不符")
    _, display_name, role = account
    token = secrets.token_urlsafe(24)
    _sessions[token] = {
        "username": username,
        "display_name": display_name,
        "role": role,
    }
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax")
    return {"ok": True, "display_name": display_name, "username": username, "role": role}


def logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


def current_user(request: Request) -> dict[str, Any]:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or token not in _sessions:
        raise HTTPException(status_code=401, detail="请先登录")
    return _sessions[token]


def require_user(request: Request) -> dict[str, Any]:
    return current_user(request)


def _require_role(user: dict[str, Any], allowed: set[str], detail: str) -> dict[str, Any]:
    if user.get("role") not in allowed:
        raise HTTPException(status_code=403, detail=detail)
    return user


def require_release_role(request: Request) -> dict[str, Any]:
    """只读账号不得撕签/放行。"""
    user = current_user(request)
    return _require_role(user, RELEASE_ROLES, "只读账号不得撕出库签")


def require_dye_close_role(request: Request) -> dict[str, Any]:
    """出库账号不能自造染程结案旗。"""
    user = current_user(request)
    return _require_role(user, DYE_CLOSE_ROLES, "出库账号不能写染程结案旗")

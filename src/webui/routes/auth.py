"""认证路由 handler：登录、当前用户信息和登录记录。"""

from __future__ import annotations

import logging

from aiohttp import web

from src.webui.first_run_setup import FIRST_RUN_SETUP_KEY
from src.webui.login_audit import LOGIN_AUDIT_KEY
from src.localization.messages import t


logger = logging.getLogger("trpg")
ACCESS_PASSWORD_CONFIGURED_KEY = web.RequestKey("access_password_configured", bool)


async def api_login(request: web.Request) -> web.Response:
    success = (
        not request.get(ACCESS_PASSWORD_CONFIGURED_KEY, False)
        or bool(request.get("owner_authenticated", False))
    )
    audit = request.app.get(LOGIN_AUDIT_KEY)
    if audit:
        try:
            audit.record(request.remote or "unknown", success)
        except Exception:
            # 审计落盘失败不能把用户锁在登录页外，服务日志仍会保留异常。
            logger.exception("登录记录写入失败")
    if not success:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.auth.wrong_password"), "error_code": "route_auth_wrong_password"},
            status=401,
            headers={"Cache-Control": "no-store"},
        )
    return web.json_response({"ok": True}, headers={"Cache-Control": "no-store"})


async def api_login_history(request: web.Request) -> web.Response:
    audit = request.app.get(LOGIN_AUDIT_KEY)
    return web.json_response(
        {
            "entries": audit.recent(50) if audit else [],
            "max_entries": audit.max_entries if audit else 0,
        },
        headers={"Cache-Control": "no-store"},
    )


async def api_me(request: web.Request) -> web.Response:
    mgr = request.app.get("session_manager")
    token = request.get("session_token")
    name = mgr.get_name(token) if mgr and token else ""
    return web.json_response({"user_id": request.get("user_id", ""), "name": name})


async def api_first_run_status(request: web.Request) -> web.Response:
    service = request.app.get(FIRST_RUN_SETUP_KEY)
    eligible = bool(service and service.is_eligible(request))
    return web.json_response({"ok": True, "eligible": eligible}, headers={"Cache-Control": "no-store"})


async def api_first_run_setup(request: web.Request) -> web.Response:
    service = request.app.get(FIRST_RUN_SETUP_KEY)
    if service is None:
        return web.json_response(
            {"ok": False, "error_code": "first_run_setup_unavailable", "error": "First-run setup is unavailable"},
            status=403,
            headers={"Cache-Control": "no-store"},
        )
    try:
        body = await request.json()
    except Exception:
        body = {}
    password = str((body if isinstance(body, dict) else {}).get("password") or "")
    ok, code = service.complete_setup(request, password)
    audit = request.app.get(LOGIN_AUDIT_KEY)
    if audit:
        try:
            audit.record(request.remote or "unknown", ok)
        except Exception:
            logger.exception("Failed to write login audit entry")
    if not ok:
        status = 400 if code == "password_too_short" else 403
        return web.json_response(
            {"ok": False, "error_code": code, "error": code},
            status=status,
            headers={"Cache-Control": "no-store"},
        )
    return web.json_response({"ok": True}, headers={"Cache-Control": "no-store"})


def register_auth(app: web.Application) -> None:
    app.router.add_post("/api/login", api_login)
    app.router.add_get("/api/auth/first-run-status", api_first_run_status)
    app.router.add_post("/api/auth/first-run-setup", api_first_run_setup)
    app.router.add_get("/api/login-history", api_login_history)
    app.router.add_get("/api/me", api_me)

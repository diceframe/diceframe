"""隧道接入路由：插件上报公网 URL、设置页查询状态。"""

from __future__ import annotations

import logging

from aiohttp import web

from src.webui.errors import error_payload
from src.webui.routes._common import _get_api
from src.localization.messages import t

logger = logging.getLogger("trpg")


async def api_tunnel_publish(request: web.Request) -> web.Response:
    """插件进程上报公网 URL（X-Bot-Token 鉴权，走 auth_middleware 插件分支）。"""
    token = str(request.headers.get("X-Bot-Token") or "").strip()
    identity = request.get("plugin_authenticated")
    if not identity:
        identity = _get_api(request).authenticate_plugin_token(token)
    if not identity:
        return web.json_response({"ok": False, "error": t("webui.routes.tunnel.plugin_token_invalid"), "error_code": "route_tunnel_plugin_token_invalid"}, status=401)
    plugin_id = str(identity.get("plugin_id") or "")
    if "tunnel.publish" not in (identity.get("permissions") or []):
        return web.json_response({"ok": False, "error": t("webui.routes.tunnel.tunnel_publish_permission_missing"), "error_code": "route_tunnel_tunnel_publish_permission_missing"}, status=403)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": t("webui.routes.tunnel.body_must_be_json"), "error_code": "route_tunnel_body_must_be_json"}, status=400)
    try:
        result = _get_api(request).publish_tunnel_url(plugin_id, str(body.get("url") or ""))
    except ValueError as exc:
        logger.warning("tunnel publish request rejected: %s", exc)
        return web.json_response(
            error_payload(
                "webui.routes.tunnel.invalid_tunnel_request",
                code="invalid_tunnel_request",
            ),
            status=400,
        )
    return web.json_response(result, status=200)


async def api_tunnel_release(request: web.Request) -> web.Response:
    """插件进程停止隧道时释放 public_base_url（X-Bot-Token 鉴权）。"""
    token = str(request.headers.get("X-Bot-Token") or "").strip()
    identity = request.get("plugin_authenticated")
    if not identity:
        identity = _get_api(request).authenticate_plugin_token(token)
    if not identity:
        return web.json_response({"ok": False, "error": t("webui.routes.tunnel.plugin_token_invalid"), "error_code": "route_tunnel_plugin_token_invalid"}, status=401)
    plugin_id = str(identity.get("plugin_id") or "")
    result = _get_api(request).release_tunnel_url(plugin_id)
    return web.json_response(result, status=200)


async def api_tunnel_status(request: web.Request) -> web.Response:
    """设置页查询隧道状态（owner 会话鉴权）。"""
    if not request.get("owner_authenticated", False):
        return web.json_response({"ok": False, "error": t("webui.routes.tunnel.admin_session_required"), "error_code": "route_tunnel_admin_session_required"}, status=403)
    return web.json_response(_get_api(request).tunnel_status(), status=200)


def register_tunnel(app: web.Application) -> None:
    # publish/release 走 /api/bot/ 前缀，auth_middleware 用 X-Bot-Token 做插件鉴权
    app.router.add_post("/api/bot/tunnel/publish", api_tunnel_publish)
    app.router.add_post("/api/bot/tunnel/release", api_tunnel_release)
    app.router.add_get("/api/system/tunnel", api_tunnel_status)

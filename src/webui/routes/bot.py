"""平台 Bot 服务入口：绑定验证与 GM 获取绑定凭证。"""

from __future__ import annotations

from aiohttp import web

from src.webui.routes._common import _get_api
from src.webui.viewer import viewer_for
from src.version import APP_NAME, __version__
from src.localization.messages import t


def _is_bot_route_gm(request: web.Request, api, game_key: str, detail: dict) -> bool:
    if request.get("player_preview"):
        return False
    inst = api.get_game_instance(game_key) if hasattr(api, "get_game_instance") else None
    if inst is not None:
        return viewer_for(request, inst).is_gm
    if request.get("owner_authenticated", False):
        return True
    user_id = str(request.get("user_id", "") or "")
    gm_uid = str(detail.get("gm_uid", "") or "")
    return bool(user_id and user_id == gm_uid)


async def api_bot_ping(request: web.Request) -> web.Response:
    games = _get_api(request).list_games()
    bridge_extensions = _get_api(request).bot_extension_capabilities()
    return web.json_response({
        "ok": True,
        "app_name": APP_NAME,
        "version": __version__,
        "total": int(games.get("total", 0)),
        "bridge_extensions": bridge_extensions,
    })


async def api_bind_game(request: web.Request) -> web.Response:
    body = await request.json()
    result = await _get_api(request).verify_bot_bind_game(
        str(body.get("game_key") or ""),
        str(body.get("bind_token") or ""),
        str(body.get("group_id") or ""),
    )
    return web.json_response(result, status=200 if result.get("ok") else 403)


async def api_get_bind_token(request: web.Request) -> web.Response:
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    detail = api.game_detail(game_key)
    if not detail:
        return web.json_response({"ok": False, "error": t("webui.errors.game_not_found"), "error_code": "game_not_found"}, status=404)
    if not _is_bot_route_gm(request, api, game_key, detail):
        return web.json_response({"ok": False, "error": t("webui.routes.bot.bind_token_gm_only"), "error_code": "route_bot_bind_token_gm_only"}, status=403)
    body = await request.json() if request.content_length else {}
    result = await api.get_bot_bind_token(game_key, bool(body.get("rotate")))
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_get_bot_binding(request: web.Request) -> web.Response:
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    detail = api.game_detail(game_key)
    if not detail:
        return web.json_response({"ok": False, "error": t("webui.errors.game_not_found"), "error_code": "game_not_found"}, status=404)
    if not _is_bot_route_gm(request, api, game_key, detail):
        return web.json_response({"ok": False, "error": t("webui.routes.bot.bind_token_gm_only"), "error_code": "route_bot_bind_token_gm_only"}, status=403)
    result = api.bot_binding_status(game_key)
    return web.json_response(result, status=200 if result.get("ok") else 404)


async def api_apply_bridge_extensions(request: web.Request) -> web.Response:
    body = await request.json()
    if not isinstance(body, dict):
        return web.json_response({"ok": False, "error": t("webui.routes.bot.body_not_object"), "error_code": "route_bot_body_not_object"}, status=400)
    payload = body.get("payload")
    if not isinstance(payload, dict):
        return web.json_response({"ok": False, "error": t("webui.routes.bot.payload_not_object"), "error_code": "route_bot_payload_not_object"}, status=400)
    caller = request.get("plugin_authenticated")
    caller_type = str((caller or {}).get("plugin_type") or "").strip()
    payload = dict(payload)
    caller_info: dict[str, object] = {
        "plugin_id": str((caller or {}).get("plugin_id") or "external"),
        "managed": bool(caller) and (not caller_type or caller_type == "channel-adapter"),
    }
    if caller_type:
        caller_info["plugin_type"] = caller_type
    payload["_caller"] = caller_info
    result = await _get_api(request).apply_bot_extensions(str(body.get("stage") or ""), payload)
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_bridge_plugin_asset(request: web.Request) -> web.StreamResponse:
    try:
        path = _get_api(request).bot_extension_asset_path(
            request.match_info["plugin_id"],
            request.match_info["relative_path"],
        )
    except (KeyError, ValueError):
        raise web.HTTPNotFound(text="Bot Bridge 图片不存在")
    response = web.FileResponse(path)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


async def api_bridge_card_asset(request: web.Request) -> web.StreamResponse:
    try:
        path = _get_api(request).bot_bridge_card_path(request.match_info["name"])
    except (KeyError, ValueError):
        raise web.HTTPNotFound(text="Bot Bridge 图片不存在")
    response = web.FileResponse(path)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def register_bot(app: web.Application) -> None:
    app.router.add_get("/api/bot/ping", api_bot_ping)
    app.router.add_post("/api/bot/bind-game", api_bind_game)
    app.router.add_post("/api/bot/bridge/extensions", api_apply_bridge_extensions)
    app.router.add_get("/api/bot/plugin-assets/{plugin_id}/{relative_path:.+}", api_bridge_plugin_asset)
    app.router.add_get("/api/bot/bridge-cards/{name}", api_bridge_card_asset)
    app.router.add_post("/api/games/{game_key}/bot-bind-token", api_get_bind_token)
    app.router.add_get("/api/games/{game_key}/bot-binding", api_get_bot_binding)

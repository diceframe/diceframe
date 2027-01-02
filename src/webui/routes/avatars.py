"""Character portrait upload and serving routes."""

from __future__ import annotations

from aiohttp import web

from src.webui.errors import error_payload
from src.webui.routes._common import _get_api
from src.localization.messages import t


async def api_avatar_upload(request: web.Request) -> web.Response:
    body = await request.json()
    result = _get_api(request).save_avatar_upload(
        file_data=body.get("file_data", ""),
        file_name=body.get("file_name", ""),
    )
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_avatar_file(request: web.Request) -> web.StreamResponse:
    path = _get_api(request).avatar_file(request.match_info["asset_id"])
    if path is None:
        return web.json_response({"error": t("webui.routes.avatars.avatar_missing"), "error_code": "route_avatars_avatar_missing"}, status=404)
    return web.FileResponse(path, headers={"Cache-Control": "public, max-age=31536000, immutable"})


async def api_avatar_list(request: web.Request) -> web.Response:
    return web.json_response(_get_api(request).list_user_avatars())


async def api_avatar_delete(request: web.Request) -> web.Response:
    result = _get_api(request).delete_avatar(request.match_info["asset_id"])
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_game_avatar_upload(request: web.Request) -> web.Response:
    api = _get_api(request)
    if not api.game_detail(request.match_info["game_key"]):
        return web.json_response({"error": t("webui.errors.game_not_found"), "error_code": "game_not_found"}, status=404)
    body = await request.json()
    result = api.save_avatar_upload(
        file_data=body.get("file_data", ""),
        file_name=body.get("file_name", ""),
    )
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_game_avatar_file(request: web.Request) -> web.StreamResponse:
    api = _get_api(request)
    if not api.game_detail(request.match_info["game_key"]):
        return web.json_response({"error": t("webui.errors.game_not_found"), "error_code": "game_not_found"}, status=404)
    path = api.avatar_file(request.match_info["asset_id"])
    if path is None:
        return web.json_response({"error": t("webui.routes.avatars.avatar_missing"), "error_code": "route_avatars_avatar_missing"}, status=404)
    return web.FileResponse(path, headers={"Cache-Control": "public, max-age=31536000, immutable"})


# ---- GAL P8：立绘资产（透明保留的全身像）------------------------------------


async def api_standing_portrait_upload(request: web.Request) -> web.Response:
    body = await request.json()
    result = _get_api(request).save_standing_portrait_upload(
        file_data=body.get("file_data", ""),
        file_name=body.get("file_name", ""),
    )
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_standing_portrait_file(request: web.Request) -> web.StreamResponse:
    path = _get_api(request).standing_portrait_file(request.match_info["asset_id"])
    if path is None:
        return web.json_response({"error": t("webui.routes.avatars.standing_portrait_missing"), "error_code": "route_avatars_standing_portrait_missing"}, status=404)
    return web.FileResponse(path, headers={"Cache-Control": "public, max-age=31536000, immutable"})


async def api_standing_portrait_delete(request: web.Request) -> web.Response:
    result = _get_api(request).delete_standing_portrait(request.match_info["asset_id"])
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_standing_portrait_generate(request: web.Request) -> web.Response:
    api = _get_api(request)
    generate = getattr(api, "generate_standing_portrait", None)
    if not callable(generate):
        return web.json_response(
            error_payload(
                "webui.routes.avatars.standing_portrait_generate_unavailable",
                code="standing_portrait_generate_unavailable",
            ),
            status=503,
        )
    try:
        body = await request.json()
    except Exception:
        return web.json_response(
            error_payload("webui.routes.avatars.body_not_object", code="body_not_object"),
            status=400,
        )
    if not isinstance(body, dict):
        return web.json_response(
            error_payload("webui.routes.avatars.body_not_object", code="body_not_object"),
            status=400,
        )
    result = await generate(
        prompt=body.get("prompt", ""),
        owner_id=str(body.get("owner_id") or request.get("user_id") or ""),
        style=body.get("style", ""),
        reference_asset_id=body.get("reference_asset_id", ""),
        emotion=body.get("emotion", ""),
        tolerance=body.get("tolerance", 42),
        feather=body.get("feather", 2),
        remove_bg=bool(body.get("remove_bg", True)),
        preview_only=bool(body.get("preview_only", False)),
    )
    return web.json_response(result, status=200 if result.get("ok") else 400)


def register_avatars(app: web.Application) -> None:
    app.router.add_get("/api/avatars", api_avatar_list)
    app.router.add_post("/api/avatars", api_avatar_upload)
    app.router.add_get("/api/avatars/{asset_id}", api_avatar_file)
    app.router.add_delete("/api/avatars/{asset_id}", api_avatar_delete)
    app.router.add_post("/api/games/{game_key}/avatars", api_game_avatar_upload)
    app.router.add_get("/api/games/{game_key}/avatars/{asset_id}", api_game_avatar_file)
    app.router.add_post("/api/standing-portraits", api_standing_portrait_upload)
    app.router.add_post("/api/standing-portraits/generate", api_standing_portrait_generate)
    app.router.add_get("/api/standing-portraits/{asset_id}", api_standing_portrait_file)
    app.router.add_delete("/api/standing-portraits/{asset_id}", api_standing_portrait_delete)

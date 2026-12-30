from aiohttp import web
from src.webui.errors import error_payload
from src.webui.routes._common import _get_api
from src.webui.routes.game_route_common import _gm_only_inst
from src.webui.viewer import viewer_for
from src.localization.messages import t


async def _broadcast_change(request, game_key):
    pool = request.app.get("connection_pool")
    if pool is not None:
        await pool.broadcast(game_key, {"type": "manual_roll_requests_changed"})


async def api_manual_roll_list(request):
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    inst = api.get_game_instance(game_key)
    if not inst:
        return web.json_response({"ok": False, "error": t("webui.errors.game_not_found"), "error_code": "game_not_found"}, status=404)
    viewer = viewer_for(request, inst)
    items = api.manual_roll_requests(game_key, viewer.uid, is_gm=viewer.is_gm)
    if items is None:
        return web.json_response({"ok": False, "error": t("webui.errors.game_not_found"), "error_code": "game_not_found"}, status=404)
    return web.json_response({"ok": True, "run_id": inst.run_id, "requests": items})


async def api_manual_roll_create(request):
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    inst, err = _gm_only_inst(request, game_key)
    if err:
        return err
    viewer = viewer_for(request, inst)
    out = await api.create_manual_roll_request(game_key, viewer.uid, await request.json(), is_gm=viewer.is_gm)
    if out.get("ok"):
        await _broadcast_change(request, game_key)
        return web.json_response(out, status=200)
    status = 409 if out.get("error_code") in {"RUN_READ_ONLY", "RUN_ENDED"} else 400
    return web.json_response(out, status=status)


async def api_manual_roll_resolve(request):
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    body = await request.json()
    if request.get("player_preview") and not request.get("player_delegate"):
        return web.json_response({"ok": False, "error": t("webui.routes.manual_roll_routes.preview_requires_proxy_permission"), "error_code": "route_manual_roll_routes_preview_requires_proxy_permission"}, status=403)
    inst = api.get_game_instance(game_key)
    viewer = viewer_for(request, inst) if inst is not None else None
    uid = viewer.uid if viewer is not None else str(request.get("user_id", "") or "")
    is_gm = bool(viewer and viewer.is_gm)
    out = await api.resolve_manual_roll_request(game_key, uid, request.match_info["request_id"], body, is_gm=is_gm)
    if out.get("ok"):
        await _broadcast_change(request, game_key)
        return web.json_response(out, status=200)
    status = 409 if out.get("error_code") in {"RUN_READ_ONLY", "RUN_ENDED"} else 403
    return web.json_response(out, status=status)


async def api_manual_roll_cancel(request):
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    inst, err = _gm_only_inst(request, game_key)
    if err:
        return err
    viewer = viewer_for(request, inst)
    out = await api.cancel_manual_roll_request(game_key, viewer.uid, request.match_info["request_id"], await request.json(), is_gm=viewer.is_gm)
    if out.get("ok"):
        await _broadcast_change(request, game_key)
        return web.json_response(out, status=200)
    status = 409 if out.get("error_code") in {"RUN_READ_ONLY", "RUN_ENDED"} else 400
    return web.json_response(out, status=status)


async def api_manual_roll_quick(request):
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    body = await request.json()
    if request.get("player_preview") and not request.get("player_delegate"):
        return web.json_response(
            error_payload("webui.routes.manual_roll_routes.preview_requires_proxy_permission"),
            status=403,
        )
    inst = api.get_game_instance(game_key)
    viewer = viewer_for(request, inst) if inst is not None else None
    uid = viewer.uid if viewer is not None else str(request.get("user_id", "") or "")
    is_gm = bool(viewer and viewer.is_gm)
    out = await api.quick_manual_roll(game_key, uid, body, is_gm=is_gm)
    if out.get("ok"):
        await _broadcast_change(request, game_key)
        return web.json_response(out, status=200)
    if out.get("error_code") in {"RUN_READ_ONLY", "RUN_ENDED"}:
        status = 409
    else:
        status = 403 if out.get("error_code") == "manual_rolls_not_allowed_to_roll" else 400
    return web.json_response(out, status=status)

"""Multiplayer session and room-control routes."""

from __future__ import annotations

from src.engine.modules import game_config
from src.engine import module_hooks

import logging

from aiohttp import web

from src.webui.routes._common import (
    _get_api,
)
from src.engine.module_state import ModuleStateError

from src.webui.services import room_password as room_password_svc
from src.webui.errors import error_payload
from src.webui.services._common import is_game_gm
from src.webui.viewer import viewer_for
from src.localization.messages import t

logger = logging.getLogger("trpg")


async def api_claim_gm_session(request: web.Request) -> web.Response:
    """Restore the saved GM identity after the owner signs in on another device."""
    api = _get_api(request)
    inst = api.get_game_instance(request.match_info["game_key"])
    if not inst or not inst.gm_uid:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.game_control_routes.no_recoverable_host"), "error_code": "route_game_control_routes_no_recoverable_host"}, status=404
        )
    token = request.get("session_token", "")
    manager = request.app.get("session_manager")
    if not token or not manager:
        return web.json_response({"ok": False, "error": t("webui.routes.game_control_routes.browser_session_unavailable"), "error_code": "route_game_control_routes_browser_session_unavailable"}, status=400)
    manager.rebind(token, inst.gm_uid)
    return web.json_response({"ok": True, "user_id": inst.gm_uid})


async def api_multiplayer_status(request: web.Request) -> web.Response:
    result = _get_api(request).multiplayer_status(request.match_info["game_key"])
    return web.json_response(result, status=200 if result.get("ok") else 404)


def _health_allowed(request: web.Request, inst) -> bool:
    return is_game_gm(
        inst,
        request.get("user_id", ""),
        bool(request.get("owner_authenticated", False)),
    )


def _system_log_allowed(request: web.Request, inst) -> bool:
    uid = request.get("user_id", "")
    if not uid:
        return False
    if is_game_gm(inst, uid, bool(request.get("owner_authenticated", False))):
        return True
    return bool(
        game_config.solo_mode(inst) and uid in getattr(inst, "players", {})
    )


async def api_game_health(request: web.Request) -> web.Response:
    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"),
            status=404,
        )
    if not _system_log_allowed(request, inst):
        return web.json_response(error_payload("webui.routes.game_control_routes.gm_only", code="gm_only"), status=403)
    include_resolved = request.query.get("include_resolved", "").lower() in {
        "1",
        "true",
        "yes",
    }
    result = api.game_health(gk, include_resolved)
    return web.json_response(result, status=200 if result.get("ok") else 404)


async def api_mark_health_event(request: web.Request) -> web.Response:
    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"),
            status=404,
        )
    if not _health_allowed(request, inst):
        return web.json_response(error_payload("webui.routes.game_control_routes.gm_only", code="gm_only"), status=403)
    action = request.match_info["action"]
    result = await api.mark_game_health_event(
        gk,
        request.match_info["event_id"],
        resolved=action == "resolve",
        ignored=action == "ignore",
    )
    return web.json_response(result, status=200 if result.get("ok") else 404)


async def api_set_solo_mode(request: web.Request) -> web.Response:
    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"),
            status=404,
        )
    if not is_game_gm(
        inst,
        request.get("user_id", ""),
        bool(request.get("owner_authenticated", False)),
    ):
        return web.json_response(error_payload("webui.routes.game_control_routes.gm_only", code="gm_only"), status=403)
    body = await request.json()
    result = await api.set_solo_mode(gk, bool(body.get("solo")))
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_set_narrative_perspective(request: web.Request) -> web.Response:
    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"),
            status=404,
        )
    if not is_game_gm(
        inst,
        request.get("user_id", ""),
        bool(request.get("owner_authenticated", False)),
    ):
        return web.json_response(error_payload("webui.routes.game_control_routes.gm_only", code="gm_only"), status=403)
    body = await request.json()
    result = await api.set_narrative_perspective(
        gk,
        str(body.get("perspective", "") or ""),
    )
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_set_gm_style(request: web.Request) -> web.Response:
    """GM-only：设置当前对局叙事风格覆盖（gm_style=null 恢复跟随世界）。"""
    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"),
            status=404,
        )
    if not is_game_gm(
        inst,
        request.get("user_id", ""),
        bool(request.get("owner_authenticated", False)),
    ):
        return web.json_response(error_payload("webui.routes.game_control_routes.gm_only", code="gm_only"), status=403)
    body = await request.json()
    if not isinstance(body, dict):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.game_control_routes.gm_style_invalid"), "error_code": "route_game_control_routes_gm_style_invalid"}, status=400,
        )
    result = await api.set_gm_style(gk, body.get("gm_style"))
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_set_dice_reveal_mode(request: web.Request) -> web.Response:
    """GM 按局设置骰子揭示方式（auto=自动出结果，click=行动者/GM 点击揭示）。"""
    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"),
            status=404,
        )
    if not viewer_for(request, inst).is_gm:
        return web.json_response(error_payload("webui.routes.game_control_routes.gm_only", code="gm_only"), status=403)
    body = await request.json()
    try:
        inst.configure_session(dice_reveal_mode=str(body.get("mode") or ""))
    except ValueError as exc:
        return web.json_response(
            {"ok": False, "error": str(exc), "error_code": "invalid_settings"}, status=400
        )
    await api.save_game_instance(inst)
    pool = request.app.get("connection_pool")
    if pool is not None:
        await pool.broadcast(gk, {"type": "table_settings_changed"})
    return web.json_response({
        "ok": True,
        "dice_reveal_mode": module_hooks.check_presentation(inst)["dice_reveal_mode"],
    })


async def api_set_luck_timeout(request: web.Request) -> web.Response:
    """GM 按局设置幸运超时秒数（0=禁用，异步局建议 0，实时局默认 60）。"""
    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"),
            status=404,
        )
    if not viewer_for(request, inst).is_gm:
        return web.json_response(error_payload("webui.routes.game_control_routes.gm_only", code="gm_only"), status=403)
    body = await request.json()
    try:
        seconds = int(body.get("seconds"))
    except (TypeError, ValueError):
        return web.json_response(
            error_payload("webui.routes.game_control_routes.invalid_seconds", code="invalid_seconds"), status=400
        )
    try:
        inst.configure_session(luck_timeout_seconds=seconds)
    except ValueError as exc:
        return web.json_response(
            {"ok": False, "error": str(exc), "error_code": "invalid_settings"}, status=400
        )
    await api.save_game_instance(inst)
    return web.json_response(
        {"ok": True, "luck_timeout_seconds": module_hooks.check_presentation(inst)["luck_timeout_seconds"]}
    )


async def api_set_reward_policy(request: web.Request) -> web.Response:
    """GM 按局设置奖励自动结算策略。

    body: {"mode": "auto_small_cash"|"gm_confirm", "auto_reward_cap": int?}。
    mode=auto_small_cash 时纯货币小额奖励自动到账；gm_confirm 时所有剧情
    奖励等待 GM 确认。auto_reward_cap 省略时沿用规则模板/全局默认。
    """
    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"),
            status=404,
        )
    if not viewer_for(request, inst).is_gm:
        return web.json_response(error_payload("webui.routes.game_control_routes.gm_only", code="gm_only"), status=403)
    body = await request.json()
    policy = {
        "mode": str(body.get("mode") or ""),
        "auto_reward_cap": body.get("auto_reward_cap"),
    }
    result = await api.set_economy_reward_policy(gk, policy)
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_set_player_away(request: web.Request) -> web.Response:
    api = _get_api(request)
    gk = request.match_info["game_key"]
    uid = request.match_info["user_id"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"),
            status=404,
        )
    actor = request.get("user_id", "")
    viewer = viewer_for(request, inst)
    preview_blocked = bool(
        request.get("player_preview", False) and not request.get("player_delegate", False)
    )
    if preview_blocked or (not viewer.is_gm and actor != uid):
        return web.json_response(
            error_payload("webui.routes.game_control_routes.gm_or_self_only"), status=403
        )
    body = await request.json()
    result = await api.set_player_away(gk, uid, bool(body.get("away")))
    status = 200 if result.get("ok") else (409 if result.get("error_code") == "CONTROL_CHANGE_BUSY" else 400)
    return web.json_response(result, status=status)


async def api_set_player_control(request: web.Request) -> web.Response:
    """GM 托管控件：设为 AI / 停止 AI 托管。"""

    api = _get_api(request)
    gk = request.match_info["game_key"]
    uid = request.match_info["user_id"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"),
            status=404,
        )
    if not viewer_for(request, inst).is_gm:
        return web.json_response(error_payload("webui.routes.game_control_routes.gm_only", code="gm_only"), status=403)
    body = await request.json()
    result = await api.set_player_control(gk, uid, str(body.get("mode") or ""))
    status = 200 if result.get("ok") else (409 if result.get("error_code") == "CONTROL_CHANGE_BUSY" else 400)
    return web.json_response(result, status=status)


async def api_set_away_control_policy(request: web.Request) -> web.Response:
    """房间设置：暂离语义 pause / ai_takeover。"""

    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"),
            status=404,
        )
    if not viewer_for(request, inst).is_gm:
        return web.json_response(error_payload("webui.routes.game_control_routes.gm_only", code="gm_only"), status=403)
    body = await request.json()
    result = await api.set_away_control_policy(gk, str(body.get("away_control_policy") or ""))
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_set_player_access(request: web.Request) -> web.Response:
    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"),
            status=404,
        )
    if not viewer_for(request, inst).is_gm:
        return web.json_response(error_payload("webui.routes.game_control_routes.gm_only", code="gm_only"), status=403)
    body = await request.json()
    result = await api.set_player_access(gk, bool(body.get("open")))
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_set_room_password(request: web.Request) -> web.Response:
    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"),
            status=404,
        )
    if not viewer_for(request, inst).is_gm:
        return web.json_response(error_payload("webui.routes.game_control_routes.gm_only", code="gm_only"), status=403)
    body = await request.json()
    password = str(body.get("password", "") or "")
    try:
        inst.set_room_password(password)
    except ValueError as exc:
        return web.json_response(
            {"ok": False, "error": str(exc), "error_code": "invalid_room_password"}, status=400
        )
    await api.save_game_instance(inst)
    return web.json_response({"ok": True, "has_room_password": bool(password)})


async def api_private_log(request: web.Request) -> web.Response:
    gk = request.match_info["game_key"]
    api = _get_api(request)
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"),
            status=404,
        )
    viewer = viewer_for(request, inst)
    if viewer.is_gm:
        result = _get_api(request).private_log(gk)
    elif viewer.is_seat:
        result = _get_api(request).private_log_for_user(gk, viewer.uid)
    else:
        return web.json_response(error_payload("webui.routes.game_control_routes.player_not_in_game", code="player_not_in_game"), status=403)
    return web.json_response(result, status=200 if result.get("ok") else 404)


async def api_table_talk(request: web.Request) -> web.Response:
    """Read the public table-talk channel for a player or the game GM."""
    gk = request.match_info["game_key"]
    api = _get_api(request)
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"),
            status=404,
        )
    viewer = viewer_for(request, inst)
    if not viewer.is_member:
        return web.json_response(error_payload("webui.routes.game_control_routes.player_not_in_game", code="player_not_in_game"), status=403)
    return web.json_response(api.table_talk(gk))


async def api_verify_room_password(request: web.Request) -> web.Response:
    gk = request.match_info["game_key"]
    body = await request.json() if request.content_length else {}
    password = str(body.get("password", "") or "") if isinstance(body, dict) else ""
    api = _get_api(request)
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(error_payload("webui.routes.game_control_routes.game_not_found", code="game_not_found"), status=404)
    try:
        result, status = await room_password_svc.verify_and_issue_room_token(
            inst, password, api.save_game_instance,
        )
    except ModuleStateError as exc:
        return web.json_response(
            {"ok": False, "error": str(exc), "error_code": "module_state_unavailable"}, status=409
        )
    response = web.json_response(result, status=status, headers={"Cache-Control": "no-store"})
    if status == 403 and result.get("error") == room_password_svc.ROOM_PASSWORD_WRONG:
        room_password_svc.mark_room_password_rejected(response)
    return response
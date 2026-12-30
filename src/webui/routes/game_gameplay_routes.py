"""GM, action, turn, and ruleset gameplay routes."""

from __future__ import annotations

import json
import logging

from aiohttp import web

from src.webui.routes._common import (
    MAX_ACTION_CHARS,
    _get_api,
)
from src.webui.services._common import is_game_gm
from src.webui.viewer import viewer_for

logger = logging.getLogger("trpg")
from src.webui.routes.game_route_common import (
    _broadcast_combat_change,
    _broadcast_ruleset_change,
    _gm_only_inst,
    _narration_callbacks,
)
from src.localization.messages import t
from src.webui.errors import declared_error_code, error_payload

_NS = "webui.routes.game_gameplay_routes"


async def api_gm_command(request: web.Request) -> web.Response:
    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(error_payload(f"{_NS}.game_not_found", code="game_not_found"), status=404)
    if not viewer_for(request, inst).is_gm:
        return web.json_response(error_payload(f"{_NS}.gm_only", code="gm_only"), status=403)
    body = await request.json()
    command = str(body.get("command", "") or "")
    if len(command) > MAX_ACTION_CHARS:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.game_gameplay_routes.gm_command_too_long", max_action_chars=MAX_ACTION_CHARS), "error_code": "route_game_gameplay_routes_gm_command_too_long"},
            status=400,
        )
    result = await api.gm_command(gk, command, str(body.get("mode", "note") or "note"))
    if result.get("ok") and result.get("kind") in {"pause", "resume"}:
        pool = request.app.get("connection_pool")
        if pool is not None:
            await pool.broadcast(gk, {
                "type": "game_state_changed",
                "state": str(result.get("state") or ""),
                "kind": str(result.get("kind") or ""),
            })
    status = 200 if result.get("ok") else 409 if declared_error_code(result) == "REWRITE_IN_PROGRESS" else 400
    return web.json_response(result, status=status)


async def api_rollback(request: web.Request) -> web.Response:
    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst, err = _gm_only_inst(request, gk)
    if err:
        return err
    result = await api.rollback_round(gk)
    status = 200 if result.get("ok") else 409 if declared_error_code(result) == "REWRITE_IN_PROGRESS" else 400
    return web.json_response(result, status=status)


async def api_story_recap(request: web.Request) -> web.Response:
    api = _get_api(request)
    gk = request.match_info["game_key"]
    _, err = _gm_only_inst(request, gk)
    if err:
        return err
    result = await api.generate_story_recap(gk)
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_gm_private_message(request: web.Request) -> web.Response:
    gk = request.match_info["game_key"]
    _, denied = _gm_only_inst(request, gk)
    if denied is not None:
        return denied
    body = await request.json()
    text = str(body.get("text", "") or "")
    if len(text) > MAX_ACTION_CHARS:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.game_gameplay_routes.whisper_too_long", max_action_chars=MAX_ACTION_CHARS), "error_code": "route_game_gameplay_routes_whisper_too_long"},
            status=400,
        )
    result = await _get_api(request).gm_private_message(
        gk, str(body.get("user_id", "") or ""), text
    )
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_action(request: web.Request) -> web.Response:
    api = _get_api(request)
    gk = request.match_info["game_key"]
    body = await request.json()
    text = body.get("text", "")
    if len(text) > MAX_ACTION_CHARS:
        return web.json_response(
            {"error": t("webui.routes.game_gameplay_routes.action_too_long", max_action_chars=MAX_ACTION_CHARS), "error_code": "route_game_gameplay_routes_action_too_long"}, status=400
        )
    if request.get("player_preview", False) and not request.get(
        "player_delegate", False
    ):
        return web.json_response(
            error_payload(f"{_NS}.preview_mode_forbidden", code="preview_mode_forbidden"), status=403
        )
    on_delta, on_reset = _narration_callbacks(request, gk)
    try:
        result = await api.submit_action(
            gk,
            request.get("user_id", ""),
            text,
            confirm=bool(body.get("confirm", False)),
            d20=body.get("d20"),
            server_roll=bool(body.get("server_roll")),
            selected_attribute=str(body.get("selected_attribute", "") or ""),
            selected_skill=str(body.get("selected_skill", "") or ""),
            target_text=str(body.get("target_text", "") or ""),
            source=str(body.get("source", "") or ""),
            on_delta=on_delta,
            on_reset=on_reset,
        )
        return web.json_response(result["payload"], status=result["status"])
    except Exception:
        logger.exception("action 处理异常")
        return web.json_response(
            {
                "ok": False,
                "error": t("webui.routes.game_gameplay_routes.request_error_see_logs"),
                "error_code": "gameplay_request_failed",
                "narration": "处理请求时出错，请查看服务器日志",
                "advanced": False,
                "phase": "error",
            },
            status=500,
        )


async def api_kp_question(request: web.Request) -> web.Response:
    """Answer player table talk without submitting an action or broadcasting a turn."""
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    question = str(body.get("question", "") or "").strip()
    visibility = str(body.get("visibility", "private") or "private")
    # A read-only Bot may ask the KP privately, but a party answer becomes a
    # persisted table-talk record and broadcasts to the room.  Keep this
    # decision at the server route boundary where the authenticated Bot
    # surface is available; clients must not be able to widen it with JSON.
    if request.get("bot_surface") == "read_only" and visibility != "private":
        return web.json_response(
            {
                "ok": False,
                "error_code": "BOT_READ_ONLY",
                "error": t("webui.routes.game_gameplay_routes.bot_binding_private_questions_only"),
            },
            status=403,
        )
    if len(question) > MAX_ACTION_CHARS:
        return web.json_response(
            {
                "ok": False,
                "code": "QUESTION_TOO_LONG",
                "error": t("webui.routes.game_gameplay_routes.question_too_long", max_action_chars=MAX_ACTION_CHARS), "error_code": "QUESTION_TOO_LONG",
            },
            status=400,
        )
    if request.get("player_preview", False) and not request.get(
        "player_delegate", False
    ):
        return web.json_response(
            {
                **error_payload(f"{_NS}.preview_mode_forbidden", code="PREVIEW_MODE_FORBIDDEN"),
                "code": "PREVIEW_MODE_FORBIDDEN",
            },
            status=403,
        )
    result = await api.ask_kp_question(
        game_key,
        str(request.get("user_id", "") or ""),
        question,
        visibility,
    )
    if result["status"] == 200 and result["payload"].get("visibility") == "party":
        pool = request.app.get("connection_pool")
        if pool is not None:
            await pool.broadcast(game_key, {"type": "table_talk_changed"})
    return web.json_response(result["payload"], status=result["status"])


async def api_kp_negotiate(request: web.Request) -> web.Response:
    """Run one bounded out-of-character GM negotiation / banter turn."""
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    if request.get("bot_surface") == "read_only":
        return web.json_response(
            {
                "ok": False,
                "error_code": "BOT_READ_ONLY",
                "error": t("webui.routes.game_gameplay_routes.bot_binding_private_questions_only"),
            },
            status=403,
        )
    if request.get("player_preview", False) and not request.get("player_delegate", False):
        return web.json_response(
            {
                **error_payload(f"{_NS}.preview_mode_forbidden", code="PREVIEW_MODE_FORBIDDEN"),
                "code": "PREVIEW_MODE_FORBIDDEN",
            },
            status=403,
        )
    message = str(body.get("message", "") or "").strip()
    if len(message) > MAX_ACTION_CHARS:
        return web.json_response(
            {
                "ok": False,
                "code": "QUESTION_TOO_LONG",
                "error": t("webui.routes.game_gameplay_routes.question_too_long", max_action_chars=MAX_ACTION_CHARS),
                "error_code": "QUESTION_TOO_LONG",
            },
            status=400,
        )
    raw_history = body.get("history")
    history = raw_history if isinstance(raw_history, list) else []
    topic = str(body.get("topic", "") or "").strip()
    result = await api.negotiate_kp_question(
        game_key,
        str(request.get("user_id", "") or ""),
        message,
        history,
        topic=topic,
    )
    if result["status"] == 200 and result["payload"].get("visibility") == "party":
        pool = request.app.get("connection_pool")
        if pool is not None:
            await pool.broadcast(game_key, {"type": "table_talk_changed"})
    return web.json_response(result["payload"], status=result["status"])


async def api_kp_negotiate_adopt(request: web.Request) -> web.Response:
    """Adopt a negotiated ruling memo into the next round and share it transparently with the party."""
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    if request.get("bot_surface") == "read_only":
        return web.json_response(
            {
                "ok": False,
                "error_code": "BOT_READ_ONLY",
                "error": t("webui.routes.game_gameplay_routes.bot_binding_private_questions_only"),
            },
            status=403,
        )
    if request.get("player_preview", False) and not request.get("player_delegate", False):
        return web.json_response(
            {
                **error_payload(f"{_NS}.preview_mode_forbidden", code="PREVIEW_MODE_FORBIDDEN"),
                "code": "PREVIEW_MODE_FORBIDDEN",
            },
            status=403,
        )
    result = await api.adopt_kp_ruling(
        game_key,
        str(request.get("user_id", "") or ""),
        str(body.get("ruling_memo", "") or ""),
        condition=str(body.get("condition", "") or ""),
        summary=str(body.get("summary", "") or ""),
    )
    if result["status"] == 200 and result["payload"].get("ok"):
        pool = request.app.get("connection_pool")
        if pool is not None:
            await pool.broadcast(game_key, {"type": "table_talk_changed"})
    return web.json_response(result["payload"], status=result["status"])


def _ruleset_gameplay_status(result: dict) -> int:
    if result.get("ok"):
        return 200
    code = declared_error_code(result)
    if code in {"GAME_NOT_FOUND", "RULE_NOT_FOUND"}:
        return 404
    if code in {"AUTH_REQUIRED", "auth_required", "PLAYER_NOT_IN_GAME", "GM_ONLY"}:
        return 403
    if code in {"RULESET_INTENTS_UNAVAILABLE", "RULESET_RUNTIME_UNAVAILABLE"}:
        return 409
    if code in {
        "SESSION_ZERO_REQUIRED", "COMBAT_ACTION_REQUIRED", "ROUND_PROCESSING",
        "REWRITE_IN_PROGRESS", "STALE_RUN", "RULESET_STATE_UNWRITABLE",
        # 旅行申请是"当前这一程"，与上面几条同性质：状态已经不是客户端以为的
        # 那一个，重试要基于新状态，不是同一条请求。
        "TRAVEL_REQUEST_PENDING", "NO_TRAVEL_REQUEST", "STALE_TRAVEL_REQUEST",
    }:
        return 409
    if code == "LLM_NOT_CONFIGURED":
        return 503
    if code == "LLM_REQUEST_FAILED":
        return 502
    return 422


def _ruleset_requester_is_gm(request: web.Request, inst) -> bool:
    return viewer_for(request, inst).is_gm


async def api_ruleset_available_actions(request: web.Request) -> web.Response:
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    inst = api.get_game_instance(game_key)
    requester_id = str(request.get("user_id", "") or "")
    requester_is_gm = _ruleset_requester_is_gm(request, inst)
    result = await api.ruleset_available_actions(
        game_key,
        requester_id,
        requester_is_gm,
    )
    return web.json_response(result, status=_ruleset_gameplay_status(result))


async def api_ruleset_views(request: web.Request) -> web.Response:
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    try:
        inst = api.get_game_instance(game_key)
    except Exception:
        inst = None
    if inst is not None:
        viewer = viewer_for(request, inst)
        requester_id = str(viewer.uid or "")
        requester_is_gm = bool(viewer.is_gm)
    else:
        requester_id = str(request.get("user_id", "") or "")
        requester_is_gm = False
    read_only = bool(request.get("player_preview", False)) and not bool(
        request.get("player_delegate", False)
    )
    extra: dict[str, bool] = {"read_only": True} if read_only else {}
    result = await api.game_views(
        game_key,
        requester_id,
        requester_is_gm,
        surface=request.query.get("surface", ""),
        language=request.query.get("language", ""),
        **extra,
    )
    return web.json_response(result, status=_ruleset_gameplay_status(result))


async def api_ruleset_temporary_encounter(request: web.Request) -> web.Response:
    """GM-only AI 临时遭遇提案：只读生成，不改任何游戏状态。"""
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    inst = api.get_game_instance(game_key)
    requester_id = str(request.get("user_id", "") or "")
    requester_is_gm = _ruleset_requester_is_gm(request, inst)
    result = await api.ruleset_plan_temporary_encounter(
        game_key,
        requester_id,
        requester_is_gm,
    )
    return web.json_response(result, status=_ruleset_gameplay_status(result))


async def api_ruleset_submit_intent(request: web.Request) -> web.Response:
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    inst = api.get_game_instance(game_key)
    requester_id = str(request.get("user_id", "") or "")
    if request.get("player_preview", False) and not request.get(
        "player_delegate", False
    ):
        return web.json_response(
            {
                **error_payload(f"{_NS}.preview_mode_forbidden", code="PREVIEW_MODE_FORBIDDEN"),
                "code": "PREVIEW_MODE_FORBIDDEN",
            },
            status=403,
        )
    requester_is_gm = _ruleset_requester_is_gm(request, inst)
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        return web.json_response(
            {"ok": False, "code": "INVALID_JSON", "error": t("webui.routes.game_gameplay_routes.body_must_be_json_object"), "error_code": "INVALID_JSON"},
            status=400,
        )
    result = await api.ruleset_submit_intent(
        game_key,
        requester_id,
        requester_is_gm,
        body,
    )
    await _broadcast_ruleset_change(request, game_key, result)
    return web.json_response(result, status=_ruleset_gameplay_status(result))


_TRAVEL_OPTIONS_EMPTY_CODES = frozenset({
    "travel_unavailable",
    "no_known_location",
    "journey_halted",
    "ruleset_runtime_unavailable",
})


async def api_ruleset_travel_options(request: web.Request) -> web.Response:
    """Read-only: where this seat could walk, how far, how long."""

    api = _get_api(request)
    game_key = request.match_info["game_key"]
    inst = api.get_game_instance(game_key)
    if not inst:
        return web.json_response(
            error_payload(f"{_NS}.game_not_found", code="GAME_NOT_FOUND"), status=404,
        )
    result = await api.ruleset_travel_options(
        game_key,
        str(request.get("user_id", "") or ""),
        _ruleset_requester_is_gm(request, inst),
        transport=str(request.query.get("transport") or "foot"),
        pace=str(request.query.get("pace") or "normal"),
    )
    if not result.get("ok") and declared_error_code(result).lower() in _TRAVEL_OPTIONS_EMPTY_CODES:
        return web.json_response(result, status=200)
    return web.json_response(result, status=_ruleset_gameplay_status(result))


async def api_ruleset_travel_request(request: web.Request) -> web.Response:
    """A seat asks to walk.  The GM's ask is the verdict, so it executes."""

    api = _get_api(request)
    game_key = request.match_info["game_key"]
    inst = api.get_game_instance(game_key)
    if not inst:
        return web.json_response(
            error_payload(f"{_NS}.game_not_found", code="GAME_NOT_FOUND"), status=404,
        )
    if request.get("player_preview", False) and not request.get("player_delegate", False):
        return web.json_response(
            {
                **error_payload(f"{_NS}.preview_mode_forbidden", code="PREVIEW_MODE_FORBIDDEN"),
                "code": "PREVIEW_MODE_FORBIDDEN",
            },
            status=403,
        )
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    result = await api.ruleset_travel_request(
        game_key,
        str(request.get("user_id", "") or ""),
        _ruleset_requester_is_gm(request, inst),
        body,
    )
    await _broadcast_ruleset_change(request, game_key, result)
    return web.json_response(result, status=_ruleset_gameplay_status(result))


async def api_ruleset_travel_decide(request: web.Request) -> web.Response:
    """GM verdict.  Approval is the only place a journey moves the clock."""

    api = _get_api(request)
    game_key = request.match_info["game_key"]
    _inst, denied = _gm_only_inst(request, game_key)
    if denied is not None:
        return denied
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    result = await api.ruleset_travel_decide(
        game_key, str(request.get("user_id", "") or ""), body,
    )
    await _broadcast_ruleset_change(request, game_key, result)
    return web.json_response(result, status=_ruleset_gameplay_status(result))


async def api_ruleset_travel_resume(request: web.Request) -> web.Response:
    """GM explicit resume: close the open scene, settle its cost, walk on."""

    api = _get_api(request)
    game_key = request.match_info["game_key"]
    _inst, denied = _gm_only_inst(request, game_key)
    if denied is not None:
        return denied
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    result = await api.ruleset_travel_resume(
        game_key, str(request.get("user_id", "") or ""), body,
    )
    await _broadcast_ruleset_change(request, game_key, result)
    return web.json_response(result, status=_ruleset_gameplay_status(result))


async def _scene_revision(request: web.Request, action: str) -> web.Response:
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    _inst, denied = _gm_only_inst(request, game_key)
    if denied is not None:
        return denied
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    handler = api.ruleset_scene_revoke if action == "revoke" else api.ruleset_scene_replace
    result = await handler(
        game_key, str(request.get("user_id", "") or ""), body,
    )
    await _broadcast_ruleset_change(request, game_key, result)
    return web.json_response(result, status=_ruleset_gameplay_status(result))


async def api_ruleset_scene_revoke(request: web.Request) -> web.Response:
    """Human GM revoke of an open random scene; world facts are never rolled back."""

    return await _scene_revision(request, "revoke")


async def api_ruleset_scene_replace(request: web.Request) -> web.Response:
    """Human GM replace of an open random scene; re-rolls a different row."""

    return await _scene_revision(request, "replace")


async def api_ruleset_resolve_decision(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    intent = {
        **body,
        "type": "decision.resolve",
        "decision_id": request.match_info["decision_id"],
    }
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    inst = api.get_game_instance(game_key)
    requester_id = str(request.get("user_id", "") or "")
    if request.get("player_preview", False) and not request.get(
        "player_delegate", False
    ):
        return web.json_response(
            {
                **error_payload(f"{_NS}.preview_mode_forbidden", code="PREVIEW_MODE_FORBIDDEN"),
                "code": "PREVIEW_MODE_FORBIDDEN",
            },
            status=403,
        )
    requester_is_gm = _ruleset_requester_is_gm(request, inst)
    result = await api.ruleset_submit_intent(
        game_key,
        requester_id,
        requester_is_gm,
        intent,
    )
    await _broadcast_ruleset_change(request, game_key, result)
    return web.json_response(result, status=_ruleset_gameplay_status(result))


async def api_luck_decision(request: web.Request) -> web.Response:
    """叙事生成前处理一次幸运选择；Web 与 Bot 共用该接口。"""
    api = _get_api(request)
    gk = request.match_info["game_key"]
    actor_uid = request.get("user_id", "")
    if request.get("player_preview", False) and not request.get(
        "player_delegate", False
    ):
        return web.json_response(
            error_payload(f"{_NS}.preview_mode_forbidden", code="preview_mode_forbidden"), status=403
        )
    try:
        body = await request.json()
    except Exception:
        body = {}
    on_delta, on_reset = _narration_callbacks(request, gk)
    result = await api.resolve_luck_and_continue(
        gk,
        request.match_info["check_id"],
        actor_uid,
        bool(body.get("spend")),
        on_delta=on_delta,
        on_reset=on_reset,
    )
    return web.json_response(result["payload"], status=result["status"])


async def api_check_reveal(request: web.Request) -> web.Response:
    """共享骰子揭示：提交揭示意图（只带 check_id，不带骰值），幂等。"""
    api = _get_api(request)
    gk = request.match_info["game_key"]
    result = await api.reveal_check(
        gk,
        request.match_info["check_id"],
        request.get("user_id", ""),
    )
    status = int(result.pop("status", 200))
    if result.get("ok") and not result.get("already"):
        pool = request.app.get("connection_pool")
        if pool is not None:
            await pool.broadcast(gk, {
                "type": "check_revealed",
                "check_id": result.get("check_id", ""),
            })
    return web.json_response(result, status=status)


async def api_advance(request: web.Request) -> web.Response:
    api = _get_api(request)
    gk = request.match_info["game_key"]
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    on_delta, on_reset = _narration_callbacks(request, gk)
    inst = api.get_game_instance(gk) if hasattr(api, "get_game_instance") else None
    owner_authenticated = bool(request.get("owner_authenticated", False)) and not bool(
        request.get("player_preview", False)
    )
    advance_kwargs = {
        "force": bool(body.get("force")),
        "owner_authenticated": owner_authenticated,
        "on_delta": on_delta,
        "on_reset": on_reset,
    }
    if inst is not None:
        advance_kwargs["is_gm"] = viewer_for(request, inst).is_gm
    if isinstance(body.get("roll_token"), str):
        advance_kwargs["roll_token"] = body["roll_token"]
    try:
        result = await api.advance_turn(
            gk,
            request.get("user_id", ""),
            **advance_kwargs,
        )
    except Exception:
        # 业务错误（如检定模型未配置）由服务层以结构化 TurnResult 返回；
        # 这里只兜真正的编程缺陷，避免裸 500 丢掉可读的错误响应。
        logger.exception("advance 处理异常")
        return web.json_response(
            {
                "ok": False,
                "error": t("webui.routes.game_gameplay_routes.advance_error_see_logs"),
                "error_code": "gameplay_advance_failed",
                "advanced": False,
                "phase": "error",
            },
            status=500,
        )
    return web.json_response(result["payload"], status=result["status"])


async def api_payment_resolve(request: web.Request) -> web.Response:
    api = _get_api(request)
    gk = request.match_info["game_key"]
    payment_id = request.match_info["payment_id"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(error_payload(f"{_NS}.game_not_found", code="game_not_found"), status=404)
    session_uid = request.get("user_id", "")
    body = await request.json()
    result = await api.resolve_payment(
        gk, payment_id, bool(body.get("accepted")), session_uid
    )
    code = declared_error_code(result)
    status = (
        200 if result.get("ok")
        else 404 if code in {"NOT_FOUND", "GAME_NOT_FOUND", "PROPOSAL_NOT_FOUND"}
        else 403 if code in {"FORBIDDEN", "PAYMENT_FORBIDDEN"}
        else 409 if code in {
            "ALREADY_RESOLVED",
            "STALE_RUN",
            "EFFECT_COMMIT_FAILED",
            "INSUFFICIENT_FUNDS",
            "INSTALLMENT_ALREADY_STARTED",
            "REWRITE_IN_PROGRESS",
        }
        else 400
    )
    return web.json_response(result, status=status)


async def api_payment_create(request: web.Request) -> web.Response:
    """Create a payment proposal from the GM console."""

    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst = api.get_game_instance(gk)
    if not inst:
        return web.json_response(error_payload(f"{_NS}.game_not_found", code="game_not_found"), status=404)
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    if request.get("player_preview", False) and not request.get(
        "player_delegate", False
    ):
        return web.json_response(
            error_payload(f"{_NS}.preview_mode_forbidden", code="preview_mode_forbidden"), status=403
        )
    actor_uid = str(request.get("user_id", ""))
    is_gm = is_game_gm(
        inst, actor_uid, bool(request.get("owner_authenticated", False)),
    )
    payer_uid = str(body.get("payer_uid") or "")
    recipient_uid = str(body.get("recipient_uid") or payer_uid)
    source = str(body.get("source") or "gm_manual")
    if not is_gm:
        # 非 GM 只允许“玩家自助出价”：给自己买、来源固定 player_self。
        if source != "player_self" or payer_uid != actor_uid or recipient_uid != actor_uid:
            return web.json_response(error_payload(f"{_NS}.gm_only", code="gm_only"), status=403)
    elif source not in {"gm_manual", "player_self"}:
        source = "gm_manual"
    raw_amount = body.get("amount", 0)
    if isinstance(raw_amount, bool):
        return web.json_response(
            error_payload("webui.services.characters.amount_not_integer", code="ORDER_INVALID"),
            status=400,
        )
    raw_idempotency = body.get("idempotency_key")
    if raw_idempotency is not None and not isinstance(raw_idempotency, str):
        return web.json_response(
            error_payload("webui.services.characters.idempotency_key_invalid", code="ORDER_INVALID"),
            status=400,
        )
    result = await api.create_payment_proposal(
        gk,
        payer_uid=payer_uid,
        amount=raw_amount,
        reason=str(body.get("reason") or ""),
        recipient_uid=recipient_uid,
        items=body.get("items") if isinstance(body.get("items"), list) else [],
        source=source,
        idempotency_key=raw_idempotency if raw_idempotency is not None else "",
    )
    code = str(result.get("code") or result.get("error_code") or "")
    status = 200 if result.get("ok") else (
        409 if code in {"REWRITE_IN_PROGRESS", "STALE_RUN", "idempotency_conflict", "too_many_pending_payments"} else 400
    )
    return web.json_response(result, status=status)


async def api_swipe(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    round_num = int(request.match_info["round"])
    try:
        raw_body = await request.json()
        body = raw_body if isinstance(raw_body, dict) else {}
    except Exception:
        body = {}
    api = _get_api(request)
    inst, denied = _gm_only_inst(request, game_key)
    if denied is not None:
        return denied
    if request.method == "PUT":
        guidance = str(body.get("guidance") or "").strip()[:240]
        try:
            temp_offset = float(body.get("temp_offset") or 0.0)
        except (TypeError, ValueError):
            temp_offset = 0.0
        nar = await api.generate_game_swipe(
            inst, round_num, guidance=guidance, temp_offset=temp_offset,
        )
        external_effects_committed = await api.drain_economy_outbox(game_key)
        return web.json_response({
            "ok": True,
            "narration": nar,
            "external_effects_committed": external_effects_committed,
        })
    else:
        idx = body.get("swipe_index", 0)
        ok = await inst.switch_swipe(round_num, idx)
        if ok:
            await api.save_game_instance(inst)
            pool = request.app.get("connection_pool")
            if pool is not None:
                await pool.broadcast(game_key, {
                    "type": "swipe_changed",
                    "round": round_num,
                    "swipe_index": idx,
                })
        return web.json_response({"ok": ok})


async def api_combat_action(request: web.Request) -> web.Response:
    """战斗扩展动作 intent：客户端只提交 action_id 与目标，数值全部服务端求值。"""

    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst = api.get_game_instance(gk)
    if inst is None:
        return web.json_response(error_payload(f"{_NS}.game_not_found", code="game_not_found"), status=404)
    session_uid = str(request.get("user_id", "") or "")
    owner = bool(request.get("owner_authenticated", False))
    if not session_uid or (
        session_uid not in inst.players
        and not is_game_gm(inst, session_uid, owner)
    ):
        return web.json_response(error_payload(f"{_NS}.player_not_in_game", code="player_not_in_game"), status=403)
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    result = await api.combat_extension_action(
        gk,
        body,
        session_uid=session_uid,
        viewer_is_gm=is_game_gm(inst, session_uid, owner),
    )
    await _broadcast_combat_change(request, gk, result)
    code = declared_error_code(result)
    status = 200 if result.get("ok") else 409 if code in {
        "INTENT_ID_CONFLICT", "REWRITE_IN_PROGRESS", "STALE_RUN",
    } else 400
    return web.json_response(result, status=status)


async def api_combat_scheduler_advance(request: web.Request) -> web.Response:
    """GM 推进 ATB 时间。"""

    api = _get_api(request)
    gk = request.match_info["game_key"]
    inst = api.get_game_instance(gk)
    if inst is None:
        return web.json_response(error_payload(f"{_NS}.game_not_found", code="game_not_found"), status=404)
    session_uid = str(request.get("user_id", "") or "")
    owner = bool(request.get("owner_authenticated", False))
    if not is_game_gm(inst, session_uid, owner):
        return web.json_response(error_payload(f"{_NS}.gm_only", code="gm_only"), status=403)
    result = await api.combat_extension_scheduler_advance(gk)
    await _broadcast_combat_change(request, gk, result)
    code = declared_error_code(result)
    status = 200 if result.get("ok") else 409 if code in {
        "REWRITE_IN_PROGRESS", "STALE_RUN",
    } else 400
    return web.json_response(result, status=status)


async def api_say(request: web.Request) -> web.Response:
    """Record one spoken line without resolving, advancing, or consuming anything.

    Speech is not a question: ``kp-question`` reads a snapshot and refuses to
    start while a round runs (``GAME_PROCESSING``), whereas a line spoken *during*
    a round is the whole point of this channel. The service therefore never waits
    on ``_process_lock`` to record the line -- it takes the write gate, appends,
    and lets the round's own commit publish it. It only queues behind the lock to
    save a line said when no round is running.
    """

    api = _get_api(request)
    game_key = request.match_info["game_key"]
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    # A read-only Bot observes; it does not speak at the table. The access-control
    # middleware already rejects this POST (``say`` is not in its read-only
    # allow-list), so in practice a real bot never reaches these lines; the guard
    # stays so widening that allow-list cannot silently let one speak.
    if request.get("bot_surface") == "read_only":
        return web.json_response(
            error_payload(f"{_NS}.speech_bot_read_only", code="BOT_READ_ONLY"),
            status=403,
        )
    if request.get("player_preview", False) and not request.get(
        "player_delegate", False
    ):
        return web.json_response(
            error_payload(f"{_NS}.preview_mode_forbidden", code="preview_mode_forbidden"),
            status=403,
        )
    actor_uid = str(request.get("user_id", "") or "")
    if bool(request.get("owner_authenticated", False)):
        inst = api.get_game_instance(game_key)
        players = getattr(inst, "players", None) if inst is not None else None
        if isinstance(players, dict) and actor_uid not in players:
            requested_uid = str(body.get("user_id", "") or "").strip()
            if requested_uid in players:
                actor_uid = requested_uid
    result = await api.say_at_table(
        game_key,
        actor_uid,
        str(body.get("text", "") or ""),
        str(body.get("mode", "") or "in_character"),
        str(body.get("audience", "") or "table"),
    )
    if result["status"] == 200 and result["payload"].get("ok"):
        pool = request.app.get("connection_pool")
        if pool is not None:
            await pool.broadcast(game_key, {"type": "table_speech_changed"})
    return web.json_response(result["payload"], status=result["status"])


async def api_table_speech(request: web.Request) -> web.Response:
    """Read the spoken lines this viewer may see, oldest first.

    ``?since=<cursor>`` asks for an increment only; the cursor comes from a
    previous response. Whether a given value is a usable cursor is the service's
    call, not the handler's — the handler passes the raw token through.
    """

    api = _get_api(request)
    game_key = request.match_info["game_key"]
    inst = api.get_game_instance(game_key)
    viewer_uid = str(request.get("user_id", "") or "")
    is_gm = is_game_gm(
        inst, viewer_uid, bool(request.get("owner_authenticated", False)),
    )
    result = await api.read_table_speech(
        game_key, viewer_uid, is_gm=is_gm, since=request.query.get("since"),
    )
    return web.json_response(result["payload"], status=result["status"])

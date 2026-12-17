"""HTTP routes for ruleset-agnostic passage actions, pinned memories, director steer,
context trace, and shared party backstory.
"""

from __future__ import annotations

import json
from typing import Any

from aiohttp import web

from src.engine.modules import narrative_notes, table_chronicle
from src.localization.messages import t
from src.webui.routes._common import _get_api
from src.webui.routes.game_route_common import _gm_only_inst
from src.webui.services._common import is_game_gm

CHRONICLE_NARRATION_KEY: web.AppKey[Any] = web.AppKey("chronicle_narration_handler", object)


def _get_narrator(request: web.Request) -> Any:
    return request.app.get(CHRONICLE_NARRATION_KEY) or _get_api(request)


async def _read_json_dict(request: web.Request) -> tuple[dict[str, Any], web.Response | None]:
    try:
        raw = await request.json()
    except (json.JSONDecodeError, ValueError, UnicodeDecodeError):
        return {}, web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_json"), "error_code": "invalid_json"},
            status=400,
        )
    if not isinstance(raw, dict):
        return {}, web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_json"), "error_code": "invalid_json"},
            status=400,
        )
    return raw, None


def _viewer_inst(request: web.Request, game_key: str):
    api = _get_api(request)
    inst = api.get_game_instance(game_key)
    if inst is None:
        return None, False, web.json_response(
            {"ok": False, "error": t("webui.errors.game_not_found"), "error_code": "game_not_found"},
            status=404,
        )
    uid = str(request.get("user_id", "") or "")
    owner = bool(request.get("owner_authenticated", False))
    gm = is_game_gm(inst, uid, owner)
    if not gm and (not uid or uid not in (inst.players or {})):
        return None, False, web.json_response(
            {"ok": False, "error": t("webui.errors.gm_only"), "error_code": "player_not_in_game"},
            status=403,
        )
    return inst, gm, None


async def _broadcast_refresh(request: web.Request, game_key: str, event_type: str = "chronicle_updated") -> None:
    pool = request.app.get("connection_pool")
    if pool is not None:
        await pool.broadcast(game_key, {"type": event_type})


async def api_continue_round(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    round_num = int(request.match_info["round"])
    inst, denied = _gm_only_inst(request, game_key)
    if denied is not None:
        return denied
    narration = await _get_narrator(request).continue_round_narration(inst, round_num)
    if narration is None:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "cannot_continue_round"},
            status=400,
        )
    await _broadcast_refresh(request, game_key)
    return web.json_response({"ok": True, "narration": narration})


async def api_edit_narration(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    round_num = int(request.match_info["round"])
    body, err = await _read_json_dict(request)
    if err is not None:
        return err
    inst, denied = _gm_only_inst(request, game_key)
    if denied is not None:
        return denied
    text = str(body.get("text") or "").strip()
    if not text:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "text_required"},
            status=400,
        )
    narration = await _get_narrator(request).edit_round_narration(inst, round_num, text)
    if narration is None:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "round_edit_failed"},
            status=400,
        )
    await _broadcast_refresh(request, game_key)
    return web.json_response({"ok": True, "narration": narration})


async def api_get_pins(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    inst, _gm, denied = _viewer_inst(request, game_key)
    if denied is not None:
        return denied
    pins = table_chronicle.pinned_memories(inst)
    return web.json_response({
        "ok": True,
        "pins": pins,
        "pin_tokens": table_chronicle.total_pin_tokens(inst),
        "pin_token_cap": table_chronicle.PIN_TOKEN_CAP,
    })


async def api_add_pin(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    body, err = await _read_json_dict(request)
    if err is not None:
        return err
    api = _get_api(request)
    inst, denied = _gm_only_inst(request, game_key)
    if denied is not None:
        return denied
    try:
        pin = table_chronicle.add_pin(
            inst,
            text=str(body.get("text") or ""),
            round_num=int(body.get("round") or 0),
            created_by=str(request.get("user_id", "") or "gm"),
        )
    except ValueError as exc:
        code = str(exc) or "pin_rejected"
        return web.json_response({"ok": False, "error": code, "error_code": code}, status=400)
    await api.save_game_instance(inst)
    await _broadcast_refresh(request, game_key)
    return web.json_response({
        "ok": True,
        "pin": pin,
        "pins": table_chronicle.pinned_memories(inst),
        "pin_tokens": table_chronicle.total_pin_tokens(inst),
        "pin_token_cap": table_chronicle.PIN_TOKEN_CAP,
    })


async def api_delete_pin(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    body, err = await _read_json_dict(request)
    if err is not None:
        return err
    api = _get_api(request)
    inst, denied = _gm_only_inst(request, game_key)
    if denied is not None:
        return denied
    removed = table_chronicle.remove_pin(inst, str(body.get("pin_id") or ""))
    if removed:
        await api.save_game_instance(inst)
        await _broadcast_refresh(request, game_key)
    return web.json_response({
        "ok": True,
        "removed": removed,
        "pins": table_chronicle.pinned_memories(inst),
        "pin_tokens": table_chronicle.total_pin_tokens(inst),
        "pin_token_cap": table_chronicle.PIN_TOKEN_CAP,
    })


async def api_add_fact(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    body, err = await _read_json_dict(request)
    if err is not None:
        return err
    api = _get_api(request)
    inst, denied = _gm_only_inst(request, game_key)
    if denied is not None:
        return denied
    content = str(body.get("text") or body.get("content") or "").strip()[:400]
    if not content:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "fact_text_required"},
            status=400,
        )
    round_num = max(0, int(body.get("round") or 0))
    facts = list(narrative_notes.key_facts(inst))
    if not any(isinstance(f, dict) and str(f.get("content") or "").strip() == content for f in facts):
        facts.append({"content": content, "round": round_num, "source": "gm_manual"})
        narrative_notes.replace_key_facts(inst, facts[-60:])
        await api.save_game_instance(inst)
        await _broadcast_refresh(request, game_key)
    return web.json_response({"ok": True, "key_facts": narrative_notes.key_facts(inst)})


async def api_get_director(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    inst, is_gm, denied = _viewer_inst(request, game_key)
    if denied is not None:
        return denied
    steer = table_chronicle.director_steer(inst)
    if steer and is_gm:
        return web.json_response({"ok": True, "armed": True, **steer})
    return web.json_response({"ok": True, "armed": bool(steer)})


async def api_arm_director(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    body, err = await _read_json_dict(request)
    if err is not None:
        return err
    api = _get_api(request)
    inst, denied = _gm_only_inst(request, game_key)
    if denied is not None:
        return denied
    try:
        steer = table_chronicle.arm_director_steer(
            inst,
            preset=str(body.get("preset") or ""),
            text=str(body.get("text") or ""),
            armed_by=str(request.get("user_id", "") or "gm"),
        )
    except ValueError as exc:
        code = str(exc) or "director_steer_rejected"
        return web.json_response({"ok": False, "error": code, "error_code": code}, status=400)
    await api.save_game_instance(inst)
    await _broadcast_refresh(request, game_key)
    return web.json_response({"ok": True, "armed": True, **steer})


async def api_clear_director(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    api = _get_api(request)
    inst, denied = _gm_only_inst(request, game_key)
    if denied is not None:
        return denied
    if table_chronicle.clear_director_steer(inst):
        await api.save_game_instance(inst)
        await _broadcast_refresh(request, game_key)
    return web.json_response({"ok": True, "armed": False})


async def api_get_context_trace(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    inst, denied = _gm_only_inst(request, game_key)
    if denied is not None:
        return denied
    return web.json_response({"ok": True, "trace": table_chronicle.last_context_trace(inst)})


async def api_get_party_backstory(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    inst, _gm, denied = _viewer_inst(request, game_key)
    if denied is not None:
        return denied
    return web.json_response({"ok": True, **table_chronicle.party_backstory_view(inst)})


async def api_post_party_backstory(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    body, err = await _read_json_dict(request)
    if err is not None:
        return err
    api = _get_api(request)
    inst, _gm, denied = _viewer_inst(request, game_key)
    if denied is not None:
        return denied
    action = str(body.get("action") or "save").strip().lower()
    if action == "draft":
        draft = await _get_narrator(request).draft_party_backstory(inst, current=str(body.get("text") or ""))
        return web.json_response({"ok": True, "text": draft, "saved": False})
    saved = table_chronicle.set_party_backstory(
        inst,
        text=str(body.get("text") or ""),
        updated_by=str(request.get("user_id", "") or "gm"),
    )
    await api.save_game_instance(inst)
    await _broadcast_refresh(request, game_key)
    return web.json_response({"ok": True, "saved": True, **saved})


def register(app: web.Application) -> None:
    app.router.add_post(r"/api/games/{game_key}/rounds/{round:\d+}/continue", api_continue_round)
    app.router.add_patch(r"/api/games/{game_key}/rounds/{round:\d+}/narration", api_edit_narration)
    app.router.add_get("/api/games/{game_key}/pins", api_get_pins)
    app.router.add_post("/api/games/{game_key}/pins", api_add_pin)
    app.router.add_delete("/api/games/{game_key}/pins", api_delete_pin)
    app.router.add_post("/api/games/{game_key}/facts", api_add_fact)
    app.router.add_get("/api/games/{game_key}/director", api_get_director)
    app.router.add_post("/api/games/{game_key}/director", api_arm_director)
    app.router.add_delete("/api/games/{game_key}/director", api_clear_director)
    app.router.add_get("/api/games/{game_key}/context-trace", api_get_context_trace)
    app.router.add_get("/api/games/{game_key}/party-backstory", api_get_party_backstory)
    app.router.add_post("/api/games/{game_key}/party-backstory", api_post_party_backstory)

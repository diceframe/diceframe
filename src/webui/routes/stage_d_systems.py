"""HTTP routes for Stage D: Interactive Puzzles, Personal Epilogue, and CoC 7e Combat/Chase/Mythos."""
from __future__ import annotations

import json
from typing import Any

from aiohttp import web

from src.engine.module_state import ModuleStateError
from src.engine.modules import personal_epilogue, puzzles, room_access, ruleset_runtime
from src.localization.messages import t
from src.rulesets.coc7.runtime import COC7_RUNTIME_ID, Coc7AdvancedRuntime, Coc7StateError
from src.webui.routes._common import _get_api
from src.webui.viewer import viewer_for

_RUNTIME = Coc7AdvancedRuntime()


async def _read_json(request: web.Request) -> tuple[dict[str, Any], web.Response | None]:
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


def _resolve(request: web.Request):
    api = _get_api(request)
    inst = api.get_game_instance(request.match_info["game_key"])
    if inst is None:
        return None, None, web.json_response(
            {"ok": False, "error": t("webui.errors.game_not_found"), "error_code": "game_not_found"},
            status=404,
        )
    return inst, viewer_for(request, inst), None


def _preview_blocked(request: web.Request) -> web.Response | None:
    if request.get("player_preview", False) and not request.get("player_delegate", False):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "preview_mode_forbidden"},
            status=403,
        )
    return None


async def _save(request: web.Request, inst: Any) -> None:
    api = _get_api(request)
    if hasattr(api, "save_game_instance"):
        await api.save_game_instance(inst)
    pool = request.app.get("connection_pool")
    if pool is not None:
        await pool.broadcast(request.match_info["game_key"], {"type": "encounter_updated"})


async def api_get_puzzles(request: web.Request) -> web.Response:
    inst, viewer, err = _resolve(request)
    if err is not None:
        return err
    if not viewer.is_member and room_access.has_room_password(inst):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "room_password_required"},
            status=403,
        )
    try:
        proj = puzzles.project_for_viewer(inst, viewer_is_gm=viewer.is_gm)
    except ModuleStateError:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "unsupported_schema"},
            status=409,
        )
    return web.json_response({"ok": True, **proj})


async def api_register_puzzle(request: web.Request) -> web.Response:
    body, err = await _read_json(request)
    if err is not None:
        return err
    inst, viewer, denied = _resolve(request)
    if denied is not None:
        return denied
    if not viewer.is_gm:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "gm_only"},
            status=403,
        )
    try:
        async with inst.serialized_write() as writable:
            if not writable:
                return web.json_response({"ok": False, "error_code": "game_not_writable",
                                          "error": t("webui.routes.table_chronicle.invalid_request")}, status=409)
            puz = puzzles.register_puzzle(inst, body)
    except (ValueError, TypeError, ModuleStateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_puzzle"},
            status=400,
        )
    await _save(request, inst)
    return web.json_response({"ok": True, "puzzle": puz})


async def api_attempt_puzzle(request: web.Request) -> web.Response:
    body, err = await _read_json(request)
    if err is not None:
        return err
    inst, viewer, denied = _resolve(request)
    if denied is not None:
        return denied
    pv = _preview_blocked(request)
    if pv is not None:
        return pv
    if not viewer.is_member or not viewer.uid or viewer.uid not in (inst.players or {}):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "player_not_in_game"},
            status=403,
        )
    try:
        async with inst.serialized_write() as writable:
            if not writable:
                return web.json_response({"ok": False, "error_code": "game_not_writable",
                                          "error": t("webui.routes.table_chronicle.invalid_request")}, status=409)
            res = puzzles.submit_attempt(
                inst,
                puzzle_id=request.match_info["puzzle_id"],
                actor_uid=viewer.uid,
                answer=body.get("answer"),
            )
    except (ValueError, TypeError, ModuleStateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_puzzle_attempt"},
            status=400,
        )
    if not res.get("ok"):
        status = 404 if res.get("reason") == "puzzle_not_found" else 409
        return web.json_response({**res, "error_code": str(res.get("reason") or "puzzle_rejected")}, status=status)
    await _save(request, inst)
    return web.json_response(res)


async def api_get_personal_epilogue(request: web.Request) -> web.Response:
    inst, viewer, err = _resolve(request)
    if err is not None:
        return err
    if not viewer.is_member and not viewer.is_gm:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "player_not_in_game"},
            status=403,
        )
    requested_target = str(request.query.get("target_uid") or "").strip()
    if requested_target and requested_target != viewer.uid and not viewer.is_gm:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "forbidden"},
            status=403,
        )
    target_uid = requested_target if (requested_target and viewer.is_gm) else viewer.uid
    # Private notes & personal hypotheses are strictly operator-owned (even GM cannot read another seat's notes).
    include_notes = bool(viewer.uid and viewer.uid == target_uid)
    try:
        dossier = personal_epilogue.build_personal_epilogue(
            inst, target_uid, include_private_notes=include_notes,
        )
    except (ValueError, ModuleStateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_epilogue_target"},
            status=400,
        )
    return web.json_response({"ok": True, "epilogue": dossier})


_GM_ONLY_COC7_ACTIONS = frozenset({
    "combat_start",
    "combat_end",
    "chase_start",
    "chase_end",
    "mythos_study",
    "mythos_cast",
})
_PLAYER_TURN_COC7_ACTIONS = frozenset({
    "combat_melee",
    "combat_defend",
    "combat_firearm",
    "combat_clear_jam",
    "combat_reload",
    "combat_stabilize",
    "combat_pass",
    "chase_move",
    "chase_pass",
})


def _sanitize_player_encounter_payload(action: str, payload: dict[str, Any], player_uid: str) -> dict[str, Any]:
    """Strip client-supplied dice/skill overrides and bind actor identity to the seated player."""
    if action == "combat_melee":
        return {
            "attacker_id": player_uid,
            "defender_id": str(payload.get("defender_id") or ""),
        }
    if action == "combat_defend":
        return {
            "defender_id": player_uid,
            "defense_mode": str(payload.get("defense_mode") or "fight_back"),
        }
    if action == "combat_firearm":
        raw_shots = payload.get("shots", 1)
        shots = max(1, min(3, int(raw_shots))) if type(raw_shots) is int else 1
        return {
            "attacker_id": player_uid,
            "defender_id": str(payload.get("defender_id") or ""),
            "shots": shots,
        }
    if action in {"combat_clear_jam", "combat_reload", "combat_pass", "chase_pass"}:
        return {"actor_id": player_uid}
    if action == "combat_stabilize":
        return {
            "actor_id": player_uid,
            "target_id": str(payload.get("target_id") or ""),
            "check_passed": None,
        }
    if action == "chase_move":
        raw_steps = payload.get("steps", 1)
        if type(raw_steps) is not int or raw_steps < 1:
            raise ValueError("steps must be a positive integer")
        return {
            "actor_id": player_uid,
            "steps": raw_steps,
        }
    raise ValueError(f"unsupported player encounter action: {action}")


async def api_coc7_encounter_action(request: web.Request) -> web.Response:
    """CoC 7e Combat / Chase / Mythos endpoint with GM & seated-player turn enforcement."""
    body, err = await _read_json(request)
    if err is not None:
        return err
    inst, viewer, denied = _resolve(request)
    if denied is not None:
        return denied
    pv = _preview_blocked(request)
    if pv is not None:
        return pv
    if ruleset_runtime.bound_runtime_id(inst) != COC7_RUNTIME_ID:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "ruleset_not_bound"},
            status=400,
        )
    action = str(body.get("action") or "").strip().casefold()
    raw_payload = body.get("payload")
    payload: dict[str, Any] = raw_payload if isinstance(raw_payload, dict) else {}

    if action in _GM_ONLY_COC7_ACTIONS:
        if not viewer.is_gm:
            return web.json_response(
                {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "gm_only"},
                status=403,
            )
    elif action in _PLAYER_TURN_COC7_ACTIONS:
        if not viewer.is_gm:
            if not viewer.is_member or not viewer.uid or viewer.uid not in (inst.players or {}):
                return web.json_response(
                    {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "player_not_in_game"},
                    status=403,
                )
            try:
                payload = _sanitize_player_encounter_payload(action, payload, viewer.uid)
            except (ValueError, TypeError):
                return web.json_response(
                    {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_encounter_action"},
                    status=400,
                )
    else:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_encounter_action"},
            status=400,
        )

    try:
        async with inst.serialized_write() as writable:
            if not writable:
                return web.json_response({"ok": False, "error_code": "game_not_writable",
                                          "error": t("webui.routes.table_chronicle.invalid_request")}, status=409)
            if action == "combat_start":
                res = _RUNTIME.start_combat(inst, payload.get("participants") or [])
            elif action == "combat_melee":
                if viewer.is_gm and payload.get("defense_mode"):
                    res = _RUNTIME.resolve_melee(inst, **payload)
                else:
                    res = _RUNTIME.declare_melee(inst, **payload)
            elif action == "combat_defend":
                res = _RUNTIME.defend_melee(inst, **payload)
            elif action == "combat_firearm":
                res = _RUNTIME.resolve_firearm(inst, **payload)
            elif action == "combat_clear_jam":
                res = _RUNTIME.clear_weapon_jam(inst, actor_id=str(payload.get("actor_id") or ""))
            elif action == "combat_reload":
                res = _RUNTIME.reload_weapon(inst, actor_id=str(payload.get("actor_id") or ""))
            elif action == "combat_pass":
                res = _RUNTIME.pass_combat_turn(inst, actor_id=str(payload.get("actor_id") or ""))
            elif action == "combat_stabilize":
                raw_passed = payload.get("check_passed")
                res = _RUNTIME.stabilize_combatant(
                    inst,
                    target_id=str(payload.get("target_id") or ""),
                    check_passed=bool(raw_passed) if raw_passed is not None else None,
                    actor_id=str(payload.get("actor_id") or "") or None,
                    skill_value=payload.get("skill_value"),
                    roll_value=payload.get("roll_value"),
                )
            elif action == "combat_end":
                res = _RUNTIME.finish_combat_encounter(inst)
            elif action == "chase_start":
                res = _RUNTIME.start_chase(inst, **payload)
            elif action == "chase_move":
                res = _RUNTIME.move_chase(inst, **payload)
            elif action == "chase_pass":
                res = _RUNTIME.pass_chase_turn(inst, actor_id=str(payload.get("actor_id") or ""))
            elif action == "chase_end":
                res = _RUNTIME.end_chase(inst)
            elif action == "mythos_study":
                res = _RUNTIME.study_tome(inst, **payload)
            elif action == "mythos_cast":
                res = _RUNTIME.cast_spell(inst, **payload)
            else:
                raise ValueError(f"unknown encounter action: {action}")
            projected = _RUNTIME.gameplay_view(
                inst,
                viewer_id=viewer.uid if viewer.is_member else "",
                viewer_is_gm=viewer.is_gm,
            )
    except (ValueError, TypeError, Coc7StateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_encounter_action"},
            status=400,
        )
    if res.get("ok") is False:
        return web.json_response(
            {
                "ok": False,
                "result": res,
                "coc7": projected,
                "error_code": str(res.get("reason") or "encounter_rejected"),
                "error": t("webui.routes.table_chronicle.invalid_request"),
            },
            status=409,
        )
    await _save(request, inst)
    return web.json_response({"ok": True, "result": res, "coc7": projected})


def register(app: web.Application) -> None:
    app.router.add_get("/api/games/{game_key}/puzzles", api_get_puzzles)
    app.router.add_post("/api/games/{game_key}/puzzles", api_register_puzzle)
    app.router.add_post("/api/games/{game_key}/puzzles/{puzzle_id}/attempt", api_attempt_puzzle)
    app.router.add_get("/api/games/{game_key}/epilogue", api_get_personal_epilogue)
    app.router.add_post("/api/games/{game_key}/coc7/encounter", api_coc7_encounter_action)

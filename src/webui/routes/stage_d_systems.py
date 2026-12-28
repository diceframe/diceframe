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


async def api_coc7_encounter_action(request: web.Request) -> web.Response:
    """GM-authoritative CoC 7e Combat / Chase / Mythos endpoint."""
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
    if ruleset_runtime.bound_runtime_id(inst) != COC7_RUNTIME_ID:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "ruleset_not_bound"},
            status=400,
        )
    action = str(body.get("action") or "").strip().casefold()
    payload = body.get("payload") if isinstance(body.get("payload"), dict) else {}
    try:
        async with inst.serialized_write() as writable:
            if not writable:
                return web.json_response({"ok": False, "error_code": "game_not_writable",
                                          "error": t("webui.routes.table_chronicle.invalid_request")}, status=409)
            if action == "combat_start":
                res = _RUNTIME.start_combat(inst, payload.get("participants") or [])
            elif action == "combat_melee":
                res = _RUNTIME.resolve_melee(inst, **payload)
            elif action == "combat_firearm":
                res = _RUNTIME.resolve_firearm(inst, **payload)
            elif action == "combat_stabilize":
                res = _RUNTIME.stabilize_combatant(
                    inst,
                    target_id=str(payload.get("target_id") or ""),
                    check_passed=bool(payload.get("check_passed", False)),
                )
            elif action == "combat_end":
                res = _RUNTIME.finish_combat_encounter(inst)
            elif action == "chase_start":
                res = _RUNTIME.start_chase(inst, **payload)
            elif action == "chase_move":
                res = _RUNTIME.move_chase(inst, **payload)
            elif action == "chase_end":
                res = _RUNTIME.end_chase(inst)
            elif action == "mythos_study":
                res = _RUNTIME.study_tome(inst, **payload)
            elif action == "mythos_cast":
                res = _RUNTIME.cast_spell(inst, **payload)
            else:
                raise ValueError(f"unknown encounter action: {action}")
    except (ValueError, TypeError, Coc7StateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_encounter_action"},
            status=400,
        )
    if res.get("ok") is False:
        return web.json_response({"ok": False, "result": res, "error_code": str(res.get("reason") or "encounter_rejected"),
                                  "error": t("webui.routes.table_chronicle.invalid_request")}, status=409)
    await _save(request, inst)
    return web.json_response({"ok": True, "result": res})


def register(app: web.Application) -> None:
    app.router.add_get("/api/games/{game_key}/puzzles", api_get_puzzles)
    app.router.add_post("/api/games/{game_key}/puzzles", api_register_puzzle)
    app.router.add_post("/api/games/{game_key}/puzzles/{puzzle_id}/attempt", api_attempt_puzzle)
    app.router.add_get("/api/games/{game_key}/epilogue", api_get_personal_epilogue)
    app.router.add_post("/api/games/{game_key}/coc7/encounter", api_coc7_encounter_action)

"""HTTP routes for Advanced CoC 7e Stage B professional mechanics."""
from __future__ import annotations

import json
from typing import Any

from aiohttp import web

from src.engine.modules import room_access, ruleset_runtime
from src.localization.messages import t
from src.rulesets.coc7.creation import (
    builder_options,
    derive_investigator,
    diff_and_import_legacy_character,
    validate_investigator,
)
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


def _resolve_coc7_game(request: web.Request):
    api = _get_api(request)
    inst = api.get_game_instance(request.match_info["game_key"])
    if inst is None:
        return None, None, web.json_response(
            {"ok": False, "error": t("webui.errors.game_not_found"), "error_code": "game_not_found"},
            status=404,
        )
    viewer = viewer_for(request, inst)
    if ruleset_runtime.bound_runtime_id(inst) != COC7_RUNTIME_ID:
        return None, None, web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "ruleset_not_bound"},
            status=400,
        )
    return inst, viewer, None


async def api_coc7_builder_options(request: web.Request) -> web.Response:
    del request
    return web.json_response({"ok": True, "builder": builder_options()})


async def api_coc7_validate_character(request: web.Request) -> web.Response:
    body, err = await _read_json(request)
    if err is not None:
        return err
    draft = body.get("character") if isinstance(body.get("character"), dict) else body
    errors = validate_investigator(draft)
    if errors:
        return web.json_response({"ok": False, "derived": None, "errors": errors})
    try:
        derived = derive_investigator(draft)
    except (ValueError, TypeError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_character"},
            status=400,
        )
    return web.json_response({"ok": True, "derived": derived, "errors": []})


async def api_coc7_import_legacy(request: web.Request) -> web.Response:
    body, err = await _read_json(request)
    if err is not None:
        return err
    legacy = body.get("character") if isinstance(body.get("character"), dict) else body
    try:
        return web.json_response(diff_and_import_legacy_character(legacy))
    except (ValueError, TypeError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_character"},
            status=400,
        )


async def api_coc7_status(request: web.Request) -> web.Response:
    inst, viewer, err = _resolve_coc7_game(request)
    if err is not None:
        return err
    if not viewer.is_member and room_access.has_room_password(inst):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "room_password_required"},
            status=403,
        )
    try:
        view = _RUNTIME.gameplay_view(
            inst,
            viewer_id=viewer.uid if viewer.is_member else "",
            viewer_is_gm=viewer.is_gm,
        )
    except Coc7StateError:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "unsupported_schema"},
            status=409,
        )
    return web.json_response({"ok": True, "coc7": view})


async def api_coc7_combined_roll(request: web.Request) -> web.Response:
    body, err = await _read_json(request)
    if err is not None:
        return err
    inst, viewer, denied = _resolve_coc7_game(request)
    if denied is not None:
        return denied
    if request.get("player_preview", False) and not request.get("player_delegate", False):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "preview_mode_forbidden"},
            status=403,
        )
    actor_uid = str(body.get("actor_uid") or viewer.uid or "")
    if not viewer.is_gm and (not viewer.is_member or actor_uid != viewer.uid):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "forbidden"},
            status=403,
        )
    if body.get("roll_value") is not None and not viewer.is_gm:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "gm_only"},
            status=403,
        )
    skill_keys = body.get("skill_keys") if isinstance(body.get("skill_keys"), list) else []
    try:
        async with inst.serialized_write() as writable:
            if not writable:
                return web.json_response({"ok": False, "error_code": "game_not_writable",
                                          "error": t("webui.routes.table_chronicle.invalid_request")}, status=409)
            record = _RUNTIME.resolve_combined_roll(
                inst,
                actor_uid=actor_uid,
                skill_keys=[str(k) for k in skill_keys],
                mode=str(body.get("mode") or "all"),
                difficulty=str(body.get("difficulty") or "regular"),
                roll_value=body.get("roll_value"),
                label=str(body.get("label") or ""),
            )
    except (ValueError, TypeError, Coc7StateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_combined_roll"},
            status=400,
        )
    api = _get_api(request)
    if hasattr(api, "save_game_instance"):
        await api.save_game_instance(inst)
    return web.json_response({"ok": True, "roll": record})


async def api_coc7_group_luck(request: web.Request) -> web.Response:
    body, err = await _read_json(request)
    if err is not None:
        return err
    inst, viewer, denied = _resolve_coc7_game(request)
    if denied is not None:
        return denied
    if not viewer.is_gm:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "gm_only"},
            status=403,
        )
    present_uids = body.get("present_uids") if isinstance(body.get("present_uids"), list) else list((inst.players or {}).keys())
    try:
        async with inst.serialized_write() as writable:
            if not writable:
                return web.json_response({"ok": False, "error_code": "game_not_writable",
                                          "error": t("webui.routes.table_chronicle.invalid_request")}, status=409)
            record = _RUNTIME.resolve_group_luck(
                inst,
                present_uids=[str(u) for u in present_uids],
                difficulty=str(body.get("difficulty") or "regular"),
                roll_value=body.get("roll_value"),
                label=str(body.get("label") or ""),
            )
    except (ValueError, TypeError, Coc7StateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_group_luck"},
            status=400,
        )
    api = _get_api(request)
    if hasattr(api, "save_game_instance"):
        await api.save_game_instance(inst)
    return web.json_response({"ok": True, "roll": record})


async def api_coc7_sanity_loss(request: web.Request) -> web.Response:
    body, err = await _read_json(request)
    if err is not None:
        return err
    inst, viewer, denied = _resolve_coc7_game(request)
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
            res = _RUNTIME.apply_sanity_loss(
                inst,
                actor_uid=str(body.get("actor_uid") or ""),
                raw_loss=int(body.get("raw_loss", 0)),
                source_key=str(body.get("source_key") or ""),
                source_max_loss=body.get("source_max_loss"),
                int_roll=body.get("int_roll"),
                bout_duration=int(body.get("bout_duration", 3) or 3),
                bout_mode=str(body.get("bout_mode") or "realtime"),
                symptom=str(body.get("symptom") or ""),
                phobia=str(body.get("phobia") or ""),
                mania=str(body.get("mania") or ""),
                game_day=body.get("game_day"),
            )
    except (ValueError, TypeError, Coc7StateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_sanity_loss"},
            status=400,
        )
    api = _get_api(request)
    if hasattr(api, "save_game_instance"):
        await api.save_game_instance(inst)
    return web.json_response({"ok": True, **res})


async def api_coc7_psychotherapy(request: web.Request) -> web.Response:
    body, err = await _read_json(request)
    if err is not None:
        return err
    inst, viewer, denied = _resolve_coc7_game(request)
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
            res = _RUNTIME.apply_psychotherapy(
                inst,
                actor_uid=str(body.get("actor_uid") or ""),
                check_passed=bool(body.get("check_passed", False)),
                fumble=bool(body.get("fumble", False)),
                gain_roll=int(body.get("gain_roll", 2) or 2),
                fumble_loss_roll=int(body.get("fumble_loss_roll", 3) or 3),
                clear_phobia=str(body.get("clear_phobia") or ""),
                clear_mania=str(body.get("clear_mania") or ""),
            )
    except (ValueError, TypeError, Coc7StateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_psychotherapy"},
            status=400,
        )
    api = _get_api(request)
    if hasattr(api, "save_game_instance"):
        await api.save_game_instance(inst)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_coc7_contacts(request: web.Request) -> web.Response:
    body, err = await _read_json(request)
    if err is not None:
        return err
    inst, viewer, denied = _resolve_coc7_game(request)
    if denied is not None:
        return denied
    actor_uid = str(body.get("actor_uid") or viewer.uid or "")
    if not viewer.is_gm and (not viewer.is_member or actor_uid != viewer.uid):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "forbidden"},
            status=403,
        )
    check_succeeded = body.get("check_succeeded")
    if check_succeeded is not None and not viewer.is_gm:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "gm_only"},
            status=403,
        )
    try:
        async with inst.serialized_write() as writable:
            if not writable:
                return web.json_response({"ok": False, "error_code": "game_not_writable",
                                          "error": t("webui.routes.table_chronicle.invalid_request")}, status=409)
            res = _RUNTIME.evaluate_and_record_contact(
                inst,
                actor_uid=actor_uid,
                domain=str(body.get("domain") or ""),
                tier=str(body.get("tier") or "routine"),
                preferred_skill=str(body.get("preferred_skill") or "persuade"),
                check_succeeded=check_succeeded,
                contact_name=str(body.get("contact_name") or ""),
                resolution_id=str(body.get("resolution_id") or ""),
            )
    except (ValueError, Coc7StateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_contact_request"},
            status=400,
        )
    if check_succeeded is not None:
        api = _get_api(request)
        if hasattr(api, "save_game_instance"):
            await api.save_game_instance(inst)
    return web.json_response({"ok": True, **res})


async def api_coc7_carryover(request: web.Request) -> web.Response:
    inst, viewer, denied = _resolve_coc7_game(request)
    if denied is not None:
        return denied
    target_uid = request.match_info["uid"]
    if not viewer.is_gm and (not viewer.is_member or viewer.uid != target_uid):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "forbidden"},
            status=403,
        )
    try:
        payload = _RUNTIME.export_carryover(
            inst,
            actor_uid=target_uid,
            target_campaign_id=str(request.query.get("target_campaign_id") or ""),
        )
    except (ValueError, Coc7StateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_carryover"},
            status=400,
        )
    return web.json_response({"ok": True, "carryover": payload})


def register(app: web.Application) -> None:
    app.router.add_get("/api/rulesets/coc7/builder-options", api_coc7_builder_options)
    app.router.add_post("/api/rulesets/coc7/validate-character", api_coc7_validate_character)
    app.router.add_post("/api/rulesets/coc7/import-legacy", api_coc7_import_legacy)
    app.router.add_get("/api/games/{game_key}/coc7/status", api_coc7_status)
    app.router.add_post("/api/games/{game_key}/coc7/combined-roll", api_coc7_combined_roll)
    app.router.add_post("/api/games/{game_key}/coc7/group-luck", api_coc7_group_luck)
    app.router.add_post("/api/games/{game_key}/coc7/sanity-loss", api_coc7_sanity_loss)
    app.router.add_post("/api/games/{game_key}/coc7/psychotherapy", api_coc7_psychotherapy)
    app.router.add_post("/api/games/{game_key}/coc7/contacts", api_coc7_contacts)
    app.router.add_get("/api/games/{game_key}/coc7/carryover/{uid}", api_coc7_carryover)

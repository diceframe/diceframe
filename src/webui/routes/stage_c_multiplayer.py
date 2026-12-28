"""HTTP routes for Stage C: Split-party clocks, remote messaging, NPC schedules, GM review & eval."""
from __future__ import annotations

import json
from typing import Any

from aiohttp import web

from src.engine.module_state import ModuleStateError
from src.engine.modules import campaign_eval, gm_review, npc_schedules, party_splits, room_access
from src.localization.messages import t
from src.webui.routes._common import _get_api
from src.webui.viewer import viewer_for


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
        await pool.broadcast(request.match_info["game_key"], {"type": "party_updated"})


async def api_get_party_splits(request: web.Request) -> web.Response:
    inst, viewer, err = _resolve(request)
    if err is not None:
        return err
    if not viewer.is_member and room_access.has_room_password(inst):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "room_password_required"},
            status=403,
        )
    try:
        proj = party_splits.project_for_viewer(
            inst, viewer.uid if viewer.is_member else "", viewer_is_gm=viewer.is_gm,
        )
    except ModuleStateError:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "unsupported_schema"},
            status=409,
        )
    return web.json_response({"ok": True, "party_splits": proj})


async def api_split_party(request: web.Request) -> web.Response:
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
    groups = body.get("groups") if isinstance(body.get("groups"), list) else []
    try:
        async with inst.serialized_write() as writable:
            if not writable:
                return web.json_response({"ok": False, "error_code": "game_not_writable",
                                          "error": t("webui.routes.table_chronicle.invalid_request")}, status=409)
            res = party_splits.split_party(inst, groups, base_minute=int(body.get("base_minute", 0) or 0))
    except (ValueError, TypeError, ModuleStateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_split"},
            status=400,
        )
    await _save(request, inst)
    return web.json_response(res)


async def api_advance_group_clock(request: web.Request) -> web.Response:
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
            res = party_splits.advance_group_clock(
                inst,
                group_id=str(body.get("group_id") or ""),
                delta_minutes=int(body.get("delta_minutes", 0)),
                committed_fact=str(body.get("committed_fact") or ""),
                expected_fact_epoch=body.get("expected_fact_epoch"),
            )
    except (ValueError, TypeError, ModuleStateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_clock_advance"},
            status=400,
        )
    if not res.get("ok"):
        status = 409 if res.get("reason") == "stale_fact_epoch" else 400
        return web.json_response({**res, "error_code": str(res.get("reason") or "clock_rejected")}, status=status)
    await _save(request, inst)
    return web.json_response(res)


async def api_reunite_party(request: web.Request) -> web.Response:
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
            res = party_splits.reunite_party(inst, location=str(body.get("location") or ""))
    except (ValueError, TypeError, ModuleStateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_reunite"},
            status=400,
        )
    await _save(request, inst)
    return web.json_response(res)


async def api_send_remote_message(request: web.Request) -> web.Response:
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
            msg = party_splits.send_remote_message(
                inst,
                sender_uid=viewer.uid,
                recipient_uid=str(body.get("recipient_uid") or ""),
                text=str(body.get("text") or ""),
                channel=str(body.get("channel") or "telegram"),
                delay_minutes=int(body.get("delay_minutes", 5) if body.get("delay_minutes") is not None else 5),
            )
    except (ValueError, TypeError, ModuleStateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_remote_message"},
            status=400,
        )
    await _save(request, inst)
    return web.json_response({"ok": True, "message": msg})


async def api_get_npc_schedules(request: web.Request) -> web.Response:
    inst, viewer, err = _resolve(request)
    if err is not None:
        return err
    if not viewer.is_gm:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "gm_only"},
            status=403,
        )
    try:
        proj = npc_schedules.project_for_gm(inst)
    except ModuleStateError:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "unsupported_schema"},
            status=409,
        )
    return web.json_response({"ok": True, "npc_schedules": proj})


async def api_get_gm_review(request: web.Request) -> web.Response:
    inst, viewer, err = _resolve(request)
    if err is not None:
        return err
    if not viewer.is_gm:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "gm_only"},
            status=403,
        )
    try:
        proj = gm_review.project_for_gm(inst)
    except ModuleStateError:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "unsupported_schema"},
            status=409,
        )
    return web.json_response({"ok": True, "gm_review": proj})


async def api_set_gm_review_mode(request: web.Request) -> web.Response:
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
            mode = gm_review.set_takeover_mode(inst, str(body.get("mode") or ""))
    except (ValueError, ModuleStateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_takeover_mode"},
            status=400,
        )
    await _save(request, inst)
    return web.json_response({"ok": True, "takeover_mode": mode})


async def api_decide_gm_draft(request: web.Request) -> web.Response:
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
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    draft_id = request.match_info["draft_id"]
    decision = str(body.get("decision") or "")
    edited_public = body.get("public_narration")
    edited_private = body.get("private_deliveries") if isinstance(body.get("private_deliveries"), dict) else None
    reason = str(body.get("reason") or "")
    if hasattr(api, "decide_gm_draft"):
        result = await api.decide_gm_draft(
            game_key,
            draft_id,
            decision=decision,
            edited_public_narration=edited_public,
            edited_private_deliveries=edited_private,
            reason=reason,
        )
        if result["status"] == 200 and result["payload"].get("ok"):
            pool = request.app.get("connection_pool")
            if pool is not None:
                await pool.broadcast(game_key, {"type": "party_updated"})
        return web.json_response(result["payload"], status=result["status"])

    try:
        async with inst.serialized_write() as writable:
            if not writable:
                return web.json_response({"ok": False, "error_code": "game_not_writable",
                                          "error": t("webui.routes.table_chronicle.invalid_request")}, status=409)
            res = gm_review.decide_draft(
                inst,
                draft_id=draft_id,
                decision=decision,
                edited_public_narration=edited_public,
                edited_private_deliveries=edited_private,
                reason=reason,
            )
    except (ValueError, ModuleStateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_draft_decision"},
            status=400,
        )
    if not res.get("ok") or res.get("already_decided"):
        code = "draft_already_resolved" if res.get("already_decided") else str(res.get("reason") or "draft_rejected")
        status = 404 if code == "draft_not_found" else 409
        return web.json_response({**res, "ok": False, "error_code": code}, status=status)
    await _save(request, inst)
    return web.json_response(res)


async def api_regenerate_gm_draft(request: web.Request) -> web.Response:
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
    api = _get_api(request)
    if not hasattr(api, "regenerate_gm_draft"):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "gm_review_unavailable"},
            status=503,
        )
    result = await api.regenerate_gm_draft(
        request.match_info["game_key"],
        guidance=str(body.get("guidance") or ""),
    )
    return web.json_response(result["payload"], status=result["status"])


async def api_submit_manual_gm_turn(request: web.Request) -> web.Response:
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
    api = _get_api(request)
    if not hasattr(api, "submit_manual_gm_turn"):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "gm_review_unavailable"},
            status=503,
        )
    game_key = request.match_info["game_key"]
    result = await api.submit_manual_gm_turn(
        game_key,
        public_narration=str(body.get("public_narration") or ""),
        private_deliveries=body.get("private_deliveries") if isinstance(body.get("private_deliveries"), dict) else None,
        state_update=body.get("state_update") if isinstance(body.get("state_update"), dict) else None,
        confirmed=body.get("confirmed") if isinstance(body.get("confirmed"), list) else None,
        plot_update=body.get("plot_update") if isinstance(body.get("plot_update"), dict) else None,
        quick_actions=body.get("quick_actions") if isinstance(body.get("quick_actions"), list) else None,
        discoveries=body.get("discoveries") if isinstance(body.get("discoveries"), list) else None,
        raw_text=str(body.get("raw_text") or ""),
    )
    if result["status"] == 200 and result["payload"].get("ok"):
        pool = request.app.get("connection_pool")
        if pool is not None:
            await pool.broadcast(game_key, {"type": "party_updated"})
    return web.json_response(result["payload"], status=result["status"])


async def api_get_campaign_eval(request: web.Request) -> web.Response:
    inst, viewer, err = _resolve(request)
    if err is not None:
        return err
    if not viewer.is_gm:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "gm_only"},
            status=403,
        )
    try:
        summary = campaign_eval.summarize_campaign_eval(inst)
    except ModuleStateError:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "unsupported_schema"},
            status=409,
        )
    return web.json_response({"ok": True, "campaign_eval": summary})


def register(app: web.Application) -> None:
    app.router.add_get("/api/games/{game_key}/party-splits", api_get_party_splits)
    app.router.add_post("/api/games/{game_key}/party-splits/split", api_split_party)
    app.router.add_post("/api/games/{game_key}/party-splits/advance-clock", api_advance_group_clock)
    app.router.add_post("/api/games/{game_key}/party-splits/reunite", api_reunite_party)
    app.router.add_post("/api/games/{game_key}/party-splits/messages", api_send_remote_message)
    app.router.add_get("/api/games/{game_key}/npc-schedules", api_get_npc_schedules)
    app.router.add_get("/api/games/{game_key}/gm-review", api_get_gm_review)
    app.router.add_post("/api/games/{game_key}/gm-review/mode", api_set_gm_review_mode)
    app.router.add_post("/api/games/{game_key}/gm-review/drafts/{draft_id}/decide", api_decide_gm_draft)
    app.router.add_post("/api/games/{game_key}/gm-review/regenerate", api_regenerate_gm_draft)
    app.router.add_post("/api/games/{game_key}/gm-review/manual-turn", api_submit_manual_gm_turn)
    app.router.add_get("/api/games/{game_key}/campaign-eval", api_get_campaign_eval)

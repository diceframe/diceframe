"""HTTP routes for server-authorized investigation evidence, private notes, and copy sharing.

All viewer permissions are resolved strictly through ``viewer_for(request, inst)``
so owner preview (``player_preview=True``) never leaks GM or other seats' secrets,
and clients can never spoof an arbitrary ``viewer_id`` via query parameters.
"""
from __future__ import annotations

import json
from typing import Any

from aiohttp import web

from src.engine.module_state import ModuleStateError
from src.engine.modules import investigation, room_access
from src.localization.messages import t
from src.webui.routes._common import _get_api
from src.webui.viewer import viewer_for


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


def _resolve_request_viewer(request: web.Request, game_key: str):
    api = _get_api(request)
    inst = api.get_game_instance(game_key)
    if inst is None:
        return None, None, web.json_response(
            {"ok": False, "error": t("webui.errors.game_not_found"), "error_code": "game_not_found"},
            status=404,
        )
    viewer = viewer_for(request, inst)
    return inst, viewer, None


def _shareable_recipients(inst: Any, sender_uid: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for uid, player in (getattr(inst, "players", None) or {}).items():
        if not uid or uid == sender_uid or not isinstance(player, dict):
            continue
        sheet = player.get("character_sheet") if isinstance(player.get("character_sheet"), dict) else {}
        out.append({
            "uid": str(uid),
            "character_id": str(sheet.get("character_id") or uid),
            "character_name": str(player.get("character_name") or uid),
        })
    return out


async def _broadcast_investigation_refresh(request: web.Request, game_key: str) -> None:
    """Signal rooms to re-fetch their own authorized view; never broadcast secret text."""
    pool = request.app.get("connection_pool")
    if pool is not None:
        await pool.broadcast(game_key, {"type": "investigation_updated"})


def _schema_error_response() -> web.Response:
    return web.json_response(
        {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "unsupported_schema"},
        status=409,
    )


async def api_get_investigation(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    inst, viewer, err = _resolve_request_viewer(request, game_key)
    if err is not None:
        return err
    # Password-protected rooms never expose investigation materials to unverified outsiders.
    if not viewer.is_member and room_access.has_room_password(inst):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "room_password_required"},
            status=403,
        )
    try:
        # Only active room members receive their own private notes/hypotheses; outsiders get public items only.
        projection = investigation.project_for_viewer(
            inst,
            viewer.uid if viewer.is_member else "",
            viewer_is_gm=viewer.is_gm,
            include_notes=viewer.is_member,
        )
    except ModuleStateError:
        return _schema_error_response()
    is_seated = bool(viewer.uid and viewer.uid in (inst.players or {}))
    return web.json_response({
        "ok": True,
        "investigation": projection,
        "share_recipients": _shareable_recipients(inst, viewer.uid) if (viewer.is_member and is_seated) else [],
    })


async def api_add_investigation_note(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    body, err = await _read_json_dict(request)
    if err is not None:
        return err
    inst, viewer, denied = _resolve_request_viewer(request, game_key)
    if denied is not None:
        return denied
    if not viewer.is_member or not viewer.uid:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "player_not_in_game"},
            status=403,
        )
    item_id = str(body.get("item_id") or "").strip()
    text = str(body.get("text") or "").strip()
    if not item_id or not text:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_note"},
            status=400,
        )
    try:
        async with inst.serialized_write() as writable:
            if not writable:
                return web.json_response({"ok": False, "error_code": "game_not_writable",
                                          "error": t("webui.routes.table_chronicle.invalid_request")}, status=409)
            note = investigation.add_private_note(
                inst, viewer.uid, item_id, text,
                viewer_is_gm=viewer.is_gm, require_authorized_item=True,
            )
    except PermissionError:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "item_not_authorized"},
            status=403,
        )
    except ValueError:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_note"},
            status=400,
        )
    except ModuleStateError:
        return _schema_error_response()
    api = _get_api(request)
    if hasattr(api, "save_game_instance"):
        await api.save_game_instance(inst)
    return web.json_response({"ok": True, "note": note})


async def api_add_investigation_hypothesis(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    body, err = await _read_json_dict(request)
    if err is not None:
        return err
    inst, viewer, denied = _resolve_request_viewer(request, game_key)
    if denied is not None:
        return denied
    if not viewer.is_member or not viewer.uid:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "player_not_in_game"},
            status=403,
        )
    text = str(body.get("text") or "").strip()
    if not text:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_hypothesis"},
            status=400,
        )
    supporting = body.get("supporting_item_ids") if isinstance(body.get("supporting_item_ids"), list) else []
    try:
        async with inst.serialized_write() as writable:
            if not writable:
                return web.json_response({"ok": False, "error_code": "game_not_writable",
                                          "error": t("webui.routes.table_chronicle.invalid_request")}, status=409)
            hypothesis = investigation.record_hypothesis(
                inst, viewer.uid, text,
                supporting_item_ids=supporting,
                viewer_is_gm=viewer.is_gm,
                require_authorized_items=True,
            )
    except PermissionError:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "item_not_authorized"},
            status=403,
        )
    except ValueError:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_hypothesis"},
            status=400,
        )
    except ModuleStateError:
        return _schema_error_response()
    api = _get_api(request)
    if hasattr(api, "save_game_instance"):
        await api.save_game_instance(inst)
    return web.json_response({"ok": True, "hypothesis": hypothesis})


async def api_preview_investigation_share(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    body, err = await _read_json_dict(request)
    if err is not None:
        return err
    inst, viewer, denied = _resolve_request_viewer(request, game_key)
    if denied is not None:
        return denied
    if not viewer.is_member or not viewer.uid or viewer.uid not in (inst.players or {}):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "player_not_in_game"},
            status=403,
        )
    facet_ids = body.get("facet_ids") if isinstance(body.get("facet_ids"), list) else []
    try:
        preview = investigation.project_share_preview(
            inst,
            sender_uid=viewer.uid,
            recipient_uid=str(body.get("recipient_uid") or ""),
            item_id=str(body.get("item_id") or ""),
            facet_ids=facet_ids,
        )
    except ModuleStateError:
        return _schema_error_response()
    status = 200 if preview.get("ok") else 400
    return web.json_response(preview, status=status)


async def api_commit_investigation_share(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    body, err = await _read_json_dict(request)
    if err is not None:
        return err
    inst, viewer, denied = _resolve_request_viewer(request, game_key)
    if denied is not None:
        return denied
    if not viewer.is_member or not viewer.uid or viewer.uid not in (inst.players or {}):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "player_not_in_game"},
            status=403,
        )
    expected_cid = str(body.get("expected_recipient_character_id") or "").strip()
    if not expected_cid:
        return web.json_response(
            {
                "ok": False,
                "delivered": False,
                "reason": "recipient_character_required",
                "error_code": "recipient_character_required",
                "error": t("webui.routes.table_chronicle.invalid_request"),
            },
            status=400,
        )
    facet_ids = body.get("facet_ids") if isinstance(body.get("facet_ids"), list) else []
    try:
        async with inst.serialized_write() as writable:
            if not writable:
                return web.json_response({"ok": False, "error_code": "game_not_writable",
                                          "error": t("webui.routes.table_chronicle.invalid_request")}, status=409)
            result = investigation.share_evidence_copy(
                inst,
                sender_uid=viewer.uid,
                recipient_uid=str(body.get("recipient_uid") or ""),
                item_id=str(body.get("item_id") or ""),
                facet_ids=facet_ids,
                expected_recipient_character_id=expected_cid,
                delivery_id=str(body.get("delivery_id") or ""),
            )
    except ModuleStateError:
        return _schema_error_response()
    if not result.get("ok"):
        reason = str(result.get("reason") or "share_rejected")
        status = 409 if reason == "recipient_seat_changed" else 400
        return web.json_response(
            {
                **result,
                "error_code": reason,
                "error": t("webui.routes.table_chronicle.invalid_request"),
            },
            status=status,
        )
    api = _get_api(request)
    if hasattr(api, "save_game_instance"):
        await api.save_game_instance(inst)
    await _broadcast_investigation_refresh(request, game_key)
    return web.json_response(result)


def register(app: web.Application) -> None:
    app.router.add_get("/api/games/{game_key}/investigation", api_get_investigation)
    app.router.add_post("/api/games/{game_key}/investigation/notes", api_add_investigation_note)
    app.router.add_post("/api/games/{game_key}/investigation/hypotheses", api_add_investigation_hypothesis)
    app.router.add_post("/api/games/{game_key}/investigation/share/preview", api_preview_investigation_share)
    app.router.add_post("/api/games/{game_key}/investigation/share", api_commit_investigation_share)

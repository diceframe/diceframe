"""HTTP routes for server-authorized investigation evidence, private notes, and copy sharing.

All viewer permissions are resolved strictly from the server-authenticated
session (``request["user_id"]`` / ``owner_authenticated``).  Clients can never
supply an arbitrary ``viewer_id`` to peek at another seat's evidence.
"""
from __future__ import annotations

import json
from typing import Any

from aiohttp import web

from src.engine.modules import investigation
from src.localization.messages import t
from src.webui.routes._common import _get_api
from src.webui.services._common import is_game_gm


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


def _resolve_viewer(request: web.Request, game_key: str):
    api = _get_api(request)
    inst = api.get_game_instance(game_key)
    if inst is None:
        return None, "", False, web.json_response(
            {"ok": False, "error": t("webui.errors.game_not_found"), "error_code": "game_not_found"},
            status=404,
        )
    uid = str(request.get("user_id", "") or "")
    owner = bool(request.get("owner_authenticated", False))
    gm = is_game_gm(inst, uid, owner)
    return inst, uid, gm, None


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


async def api_get_investigation(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    inst, uid, gm, err = _resolve_viewer(request, game_key)
    if err is not None:
        return err
    # Spectators receive only public items; seated players receive their own authorized projection.
    projection = investigation.project_for_viewer(inst, uid, viewer_is_gm=gm, include_notes=bool(uid))
    is_seated = bool(uid and uid in (inst.players or {}))
    return web.json_response({
        "ok": True,
        "investigation": projection,
        "share_recipients": _shareable_recipients(inst, uid) if is_seated else [],
    })


async def api_add_investigation_note(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    body, err = await _read_json_dict(request)
    if err is not None:
        return err
    inst, uid, gm, denied = _resolve_viewer(request, game_key)
    if denied is not None:
        return denied
    if not uid or (not gm and uid not in (inst.players or {})):
        return web.json_response(
            {"ok": False, "error": t("webui.errors.gm_only"), "error_code": "player_not_in_game"},
            status=403,
        )
    item_id = str(body.get("item_id") or "").strip()
    text = str(body.get("text") or "").strip()
    if not item_id or not text:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_note"},
            status=400,
        )
    async with inst._lock:
        note = investigation.add_private_note(inst, uid, item_id, text)
    api = _get_api(request)
    if hasattr(api, "save_game_instance"):
        await api.save_game_instance(inst)
    return web.json_response({"ok": True, "note": note})


async def api_add_investigation_hypothesis(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    body, err = await _read_json_dict(request)
    if err is not None:
        return err
    inst, uid, gm, denied = _resolve_viewer(request, game_key)
    if denied is not None:
        return denied
    if not uid or (not gm and uid not in (inst.players or {})):
        return web.json_response(
            {"ok": False, "error": t("webui.errors.gm_only"), "error_code": "player_not_in_game"},
            status=403,
        )
    text = str(body.get("text") or "").strip()
    if not text:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_hypothesis"},
            status=400,
        )
    supporting = body.get("supporting_item_ids") if isinstance(body.get("supporting_item_ids"), list) else []
    async with inst._lock:
        hypothesis = investigation.record_hypothesis(inst, uid, text, supporting_item_ids=supporting)
    api = _get_api(request)
    if hasattr(api, "save_game_instance"):
        await api.save_game_instance(inst)
    return web.json_response({"ok": True, "hypothesis": hypothesis})


async def api_preview_investigation_share(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    body, err = await _read_json_dict(request)
    if err is not None:
        return err
    inst, uid, _gm, denied = _resolve_viewer(request, game_key)
    if denied is not None:
        return denied
    if not uid or uid not in (inst.players or {}):
        return web.json_response(
            {"ok": False, "error": t("webui.errors.gm_only"), "error_code": "player_not_in_game"},
            status=403,
        )
    facet_ids = body.get("facet_ids") if isinstance(body.get("facet_ids"), list) else []
    preview = investigation.project_share_preview(
        inst,
        sender_uid=uid,
        recipient_uid=str(body.get("recipient_uid") or ""),
        item_id=str(body.get("item_id") or ""),
        facet_ids=facet_ids,
    )
    status = 200 if preview.get("ok") else 400
    return web.json_response(preview, status=status)


async def api_commit_investigation_share(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    body, err = await _read_json_dict(request)
    if err is not None:
        return err
    inst, uid, _gm, denied = _resolve_viewer(request, game_key)
    if denied is not None:
        return denied
    if not uid or uid not in (inst.players or {}):
        return web.json_response(
            {"ok": False, "error": t("webui.errors.gm_only"), "error_code": "player_not_in_game"},
            status=403,
        )
    facet_ids = body.get("facet_ids") if isinstance(body.get("facet_ids"), list) else []
    async with inst._lock:
        result = investigation.share_evidence_copy(
            inst,
            sender_uid=uid,
            recipient_uid=str(body.get("recipient_uid") or ""),
            item_id=str(body.get("item_id") or ""),
            facet_ids=facet_ids,
            expected_recipient_character_id=str(body.get("expected_recipient_character_id") or ""),
            delivery_id=str(body.get("delivery_id") or ""),
        )
    if not result.get("ok"):
        status = 409 if result.get("reason") == "recipient_seat_changed" else 400
        return web.json_response(result, status=status)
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

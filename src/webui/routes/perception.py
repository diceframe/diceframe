"""HTTP routes for rule-neutral Personal Perception Layer (Stage B)."""
from __future__ import annotations

import json
from typing import Any

from aiohttp import web

from src.engine.module_state import ModuleStateError
from src.engine.modules import perception, room_access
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


def _resolve_viewer(request: web.Request, game_key: str):
    api = _get_api(request)
    inst = api.get_game_instance(game_key)
    if inst is None:
        return None, None, web.json_response(
            {"ok": False, "error": t("webui.errors.game_not_found"), "error_code": "game_not_found"},
            status=404,
        )
    return inst, viewer_for(request, inst), None


async def api_get_perception(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    inst, viewer, err = _resolve_viewer(request, game_key)
    if err is not None:
        return err
    if not viewer.is_member and room_access.has_room_password(inst):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "room_password_required"},
            status=403,
        )
    try:
        proj = perception.project_for_viewer(
            inst,
            viewer.uid if viewer.is_member else "",
            viewer_is_gm=viewer.is_gm,
        )
    except ModuleStateError:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "unsupported_schema"},
            status=409,
        )
    return web.json_response({"ok": True, "perception": proj})


async def api_set_readable_mode(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    body, err = await _read_json(request)
    if err is not None:
        return err
    inst, viewer, denied = _resolve_viewer(request, game_key)
    if denied is not None:
        return denied
    if request.get("player_preview", False) and not request.get("player_delegate", False):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "preview_mode_forbidden"},
            status=403,
        )
    if not viewer.is_member or not viewer.uid:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "player_not_in_game"},
            status=403,
        )
    enabled = bool(body.get("enabled", False))
    try:
        async with inst.serialized_write() as writable:
            if not writable:
                return web.json_response({"ok": False, "error_code": "game_not_writable",
                                          "error": t("webui.routes.table_chronicle.invalid_request")}, status=409)
            result = perception.set_readable_mode(inst, viewer.uid, enabled)
    except (ValueError, ModuleStateError):
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_request"},
            status=400,
        )
    api = _get_api(request)
    if hasattr(api, "save_game_instance"):
        await api.save_game_instance(inst)
    return web.json_response({"ok": True, "readable_mode": result})


async def api_add_perception_overlay(request: web.Request) -> web.Response:
    game_key = request.match_info["game_key"]
    body, err = await _read_json(request)
    if err is not None:
        return err
    inst, viewer, denied = _resolve_viewer(request, game_key)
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
            overlay = perception.add_personal_overlay(
                inst,
                actor_uid=str(body.get("actor_uid") or ""),
                distorted_text=str(body.get("distorted_text") or ""),
                reality_anchor=str(body.get("reality_anchor") or ""),
                kind=str(body.get("kind") or "sensory_distortion"),
                source_reason=str(body.get("source_reason") or ""),
            )
    except ValueError:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "invalid_overlay"},
            status=400,
        )
    except ModuleStateError:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.table_chronicle.invalid_request"), "error_code": "unsupported_schema"},
            status=409,
        )
    api = _get_api(request)
    if hasattr(api, "save_game_instance"):
        await api.save_game_instance(inst)
    return web.json_response({"ok": True, "overlay": overlay})


def register(app: web.Application) -> None:
    app.router.add_get("/api/games/{game_key}/perception", api_get_perception)
    app.router.add_post("/api/games/{game_key}/perception/readable-mode", api_set_readable_mode)
    app.router.add_post("/api/games/{game_key}/perception/overlays", api_add_perception_overlay)

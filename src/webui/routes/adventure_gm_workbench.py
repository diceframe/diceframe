"""GM-only read-only routes for the current scene and source workbench (R5a-1).

Every handler delegates to :class:`AdventureGmWorkbenchService` through the
public WebAPI composition seam.  No route reads private ``_api`` members and
no route mutates a save: writes remain with R1-5 / R3b-4 server commands.
"""

from __future__ import annotations

from typing import Any

from aiohttp import web

from src.localization import messages
from src.localization.messages import t
from src.webui.errors import validate_error_code
from src.webui.routes._common import _get_api
from src.webui.services.adventure_gm_workbench import GmSceneWorkbenchError, map_gm_error
from src.webui.viewer import viewer_for


def _error(code: str, status: int) -> web.Response:
    try:
        safe_code = validate_error_code(code)
    except ValueError:
        safe_code = "gm_scene_unavailable"
    key = f"webui.errors.{safe_code}"
    text = t(key) if messages.has(key) else t("webui.errors.gm_only")
    return web.json_response({"ok": False, "error": text, "error_code": safe_code}, status=status)


def _service_and_owner(request: web.Request, game_key: str) -> tuple[Any, str, web.Response | None]:
    api = _get_api(request)
    instance = api.get_game_instance(game_key)
    if instance is None:
        return None, "", _error("game_not_found", 404)
    viewer = viewer_for(request, instance)
    if not viewer.is_gm:
        return None, "", _error("gm_only", 403)
    return api.gm_scene_workbench(), str(viewer.uid), None


def _handle_error(exc: Exception) -> web.Response:
    status, code = map_gm_error(exc)
    return _error(code, status)


def _limit(request: web.Request) -> int | None:
    raw = request.query.get("limit")
    if raw in (None, ""):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise GmSceneWorkbenchError("invalid_limit", "limit must be an integer", status=400) from exc


async def api_gm_current_scene(request: web.Request) -> web.Response:
    service, owner, denied = _service_and_owner(request, request.match_info["game_key"])
    if denied is not None:
        return denied
    try:
        result = service.current_scene(
            request.match_info["game_key"],
            str(request.query.get("run_id") or ""),
            owner,
            ref=str(request.query.get("ref") or ""),
        )
        return web.json_response(result)
    except Exception as exc:  # noqa: BLE001 - typed fail-closed error mapping
        return _handle_error(exc)


async def api_gm_read_source(request: web.Request) -> web.Response:
    service, owner, denied = _service_and_owner(request, request.match_info["game_key"])
    if denied is not None:
        return denied
    try:
        result = service.read_source(
            request.match_info["game_key"],
            str(request.query.get("run_id") or ""),
            owner,
            str(request.query.get("ref") or ""),
            cursor=str(request.query.get("cursor") or ""),
            limit=_limit(request),
        )
        return web.json_response(result)
    except Exception as exc:  # noqa: BLE001 - typed fail-closed error mapping
        return _handle_error(exc)


async def api_gm_relations(request: web.Request) -> web.Response:
    service, owner, denied = _service_and_owner(request, request.match_info["game_key"])
    if denied is not None:
        return denied
    try:
        result = service.relations(
            request.match_info["game_key"],
            str(request.query.get("run_id") or ""),
            owner,
            str(request.query.get("ref") or ""),
        )
        return web.json_response(result)
    except Exception as exc:  # noqa: BLE001 - typed fail-closed error mapping
        return _handle_error(exc)


async def api_gm_search(request: web.Request) -> web.Response:
    service, owner, denied = _service_and_owner(request, request.match_info["game_key"])
    if denied is not None:
        return denied
    try:
        result = service.search(
            request.match_info["game_key"],
            str(request.query.get("run_id") or ""),
            owner,
            str(request.query.get("q") or ""),
            section_ref=str(request.query.get("section_ref") or ""),
            limit=_limit(request),
        )
        return web.json_response(result)
    except Exception as exc:  # noqa: BLE001 - typed fail-closed error mapping
        return _handle_error(exc)


async def api_gm_actor(request: web.Request) -> web.Response:
    service, owner, denied = _service_and_owner(request, request.match_info["game_key"])
    if denied is not None:
        return denied
    try:
        result = service.actor_dossier(
            request.match_info["game_key"],
            str(request.query.get("run_id") or ""),
            owner,
            str(request.query.get("ref") or ""),
        )
        return web.json_response(result)
    except Exception as exc:  # noqa: BLE001 - typed fail-closed error mapping
        return _handle_error(exc)


def register(app: web.Application) -> None:
    app.router.add_get("/api/games/{game_key}/gm/scene", api_gm_current_scene)
    app.router.add_get("/api/games/{game_key}/gm/source", api_gm_read_source)
    app.router.add_get("/api/games/{game_key}/gm/relations", api_gm_relations)
    app.router.add_get("/api/games/{game_key}/gm/search", api_gm_search)
    app.router.add_get("/api/games/{game_key}/gm/actor", api_gm_actor)

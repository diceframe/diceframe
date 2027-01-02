"""Scene read projection and GM write routes (B2 / scene-03)."""

from __future__ import annotations

from dataclasses import replace
import json
from typing import Any

from aiohttp import web

from src.webui.errors import declared_error_code, error_payload
from src.webui.routes._common import _get_api
from src.webui.services import encounter_map, portable_scene_import, tactical_scene_ops
from src.webui.services.tactical_scene_ops import TacticalSceneOpDependencies, scene_notifier
from src.webui.viewer import viewer_for

_STATUS_BY_CODE = {
    "tactical_scene_not_found": 404,
    "tactical_scene_placeable_not_found": 404,
    "tactical_scene_forbidden": 403,
    "tactical_scene_invalid_payload": 422,
    "tactical_scene_unsupported_schema": 422,
    "tactical_scene_stale_revision": 409,
    "rewrite_in_progress": 409,
    "stale_run": 409,
    "scene_import_forbidden": 403,
    "scene_import_not_found": 404,
    "scene_import_unconfirmed": 400,
    "scene_import_conflict": 409,
    "scene_import_name_conflict": 409,
    "save_failed": 500,
    # Encounter maps.  The three "no map" codes are 404 on purpose: the caller
    # degrades to the theater board and shows nothing to the table, so this is
    # "there is nothing here", not "your request was wrong".
    "tactical_map_no_pending_encounter": 404,
    "tactical_map_terrain_missing": 404,
    "tactical_map_not_found": 404,
    "tactical_map_spawn_too_small": 422,
    "tactical_map_scene_invalid": 422,
    "tactical_map_actor_invalid": 422,
    "tactical_map_scene_conflict": 409,
    "encounter_map_unconfirmed": 400,
}


def _status(result: dict) -> int:
    if result.get("ok"):
        return 200
    return _STATUS_BY_CODE.get(declared_error_code(result), 400)


async def _json_body(request: web.Request) -> dict:
    """Read an optional JSON object; malformed bodies become an invalid payload."""

    raw = await request.text()
    if not raw.strip():
        return {}
    try:
        body = json.loads(raw)
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


async def api_game_tactical_scenes(request: web.Request) -> web.Response:
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    viewer = viewer_for(request, api.get_game_instance(game_key))
    result = api.tactical_scene_list(game_key, viewer)
    return web.json_response(result, status=_status(result))


async def api_game_tactical_scene(request: web.Request) -> web.Response:
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    viewer = viewer_for(request, api.get_game_instance(game_key))
    result = api.tactical_scene_read(game_key, viewer, request.match_info.get("scene_id"))
    return web.json_response(result, status=_status(result))


async def _apply(request: web.Request, op: dict, body: dict) -> web.Response:
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    viewer = viewer_for(request, api.get_game_instance(game_key))
    pool = request.app.get("connection_pool")
    expected = body.get("expected_revision", request.query.get("expected_revision"))
    if isinstance(expected, str) and expected.strip().lstrip("-").isdigit():
        expected = int(expected)
    result = await api.tactical_scene_apply(
        game_key, viewer, op,
        expected_revision=expected,
        broadcast=pool.broadcast if pool is not None else None,
    )
    return web.json_response(result, status=_status(result))


async def api_tactical_scene_create(request: web.Request) -> web.Response:
    body = await _json_body(request)
    return await _apply(request, {"kind": "tactical_scene_create", "scene": body.get("scene")}, body)


async def api_tactical_scene_update(request: web.Request) -> web.Response:
    body = await _json_body(request)
    op = {
        "kind": "tactical_scene_update",
        "scene_id": request.match_info["scene_id"],
        "scene": body.get("scene"),
    }
    return await _apply(request, op, body)


async def api_tactical_scene_delete(request: web.Request) -> web.Response:
    body = await _json_body(request)
    op = {"kind": "tactical_scene_delete", "scene_id": request.match_info["scene_id"]}
    return await _apply(request, op, body)


async def api_tactical_scene_activate(request: web.Request) -> web.Response:
    body = await _json_body(request)
    op = {"kind": "tactical_scene_set_active", "scene_id": request.match_info["scene_id"]}
    return await _apply(request, op, body)


async def api_tactical_scene_placeable_create(request: web.Request) -> web.Response:
    body = await _json_body(request)
    op = {
        "kind": "tactical_scene_placeable_create",
        "scene_id": request.match_info["scene_id"],
        "collection": request.match_info["collection"],
        "placeable": body.get("placeable"),
    }
    return await _apply(request, op, body)


async def api_tactical_scene_placeable_update(request: web.Request) -> web.Response:
    body = await _json_body(request)
    op = {
        "kind": "tactical_scene_placeable_update",
        "scene_id": request.match_info["scene_id"],
        "collection": request.match_info["collection"],
        "placeable_id": request.match_info["placeable_id"],
        "placeable": body.get("placeable"),
    }
    return await _apply(request, op, body)


async def api_tactical_scene_placeable_delete(request: web.Request) -> web.Response:
    body = await _json_body(request)
    op = {
        "kind": "tactical_scene_placeable_delete",
        "scene_id": request.match_info["scene_id"],
        "collection": request.match_info["collection"],
        "placeable_id": request.match_info["placeable_id"],
    }
    return await _apply(request, op, body)


async def api_tactical_scene_propose(request: web.Request) -> web.Response:
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    viewer = viewer_for(request, api.get_game_instance(game_key))
    body = await _json_body(request)
    result = await api.propose_tactical_scene(
        game_key, viewer, hint=str(body.get("hint") or ""),
    )
    code = declared_error_code(result)
    status = (
        200 if result.get("ok")
        else 403 if code == "tactical_scene_forbidden"
        else 404 if code == "game_not_found"
        else 409 if code in {"llm_unavailable", "proposal_llm_failed"}
        else 422
    )
    return web.json_response(result, status=status)


async def api_tactical_scene_turn(request: web.Request) -> web.Response:
    body = await _json_body(request)
    op = {
        "kind": "tactical_scene_turn_set",
        "scene_id": request.match_info["scene_id"],
        "turn": body.get("turn"),
    }
    return await _apply(request, op, body)


async def api_tactical_scene_import_preview(request: web.Request) -> web.Response:
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    viewer = viewer_for(request, api.get_game_instance(game_key))
    body = await _json_body(request)
    result = portable_scene_import.preview_scene_import(
        _portable_scene_dependencies(api), game_key, viewer,
        definition=body.get("definition"),
    )
    return web.json_response(result, status=_status(result))


async def api_tactical_scene_import(request: web.Request) -> web.Response:
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    viewer = viewer_for(request, api.get_game_instance(game_key))
    body = await _json_body(request)
    pool = request.app.get("connection_pool")
    result = await portable_scene_import.import_scene_definition(
        _portable_scene_dependencies(api), game_key, viewer,
        definition=body.get("definition"),
        intent=body,
        broadcast=pool.broadcast if pool is not None else None,
    )
    return web.json_response(result, status=_status(result))


def _portable_scene_dependencies(api: Any) -> TacticalSceneOpDependencies:
    """Route-side seam: the import service gets explicit deps, never the facade."""

    return TacticalSceneOpDependencies(
        get_instance=api.get_game_instance,
        save_instance=api.save_game_instance,
    )


async def api_tactical_scene_materialize(request: web.Request) -> web.Response:
    """GM explicit materialization (and optional activation) of a ``scene_ref`` template."""

    api = _get_api(request)
    game_key = request.match_info["game_key"]
    viewer = viewer_for(request, api.get_game_instance(game_key))
    body = await _json_body(request)
    pool = request.app.get("connection_pool")
    result = await api.tactical_scene_materialize(
        game_key,
        viewer,
        scene_ref=body.get("scene_ref"),
        activate=body.get("activate", True),
        broadcast=pool.broadcast if pool is not None else None,
    )
    return web.json_response(result, status=_status(result))


async def api_tactical_scene_quick_battle(request: web.Request) -> web.Response:
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    viewer = viewer_for(request, api.get_game_instance(game_key))
    body = await _json_body(request)
    pool = request.app.get("connection_pool")
    result = await tactical_scene_ops.create_quick_battle_scene(
        _portable_scene_dependencies(api),
        game_key,
        viewer,
        name=str(body.get("name") or ""),
        resolve_background_file=getattr(api, "resolve_map_background_file", None),
        resolve_background_asset=getattr(api, "resolve_map_background_asset_ref", None),
        broadcast=pool.broadcast if pool is not None else None,
    )
    return web.json_response(result, status=_status(result))


async def api_tactical_scene_procedural(request: web.Request) -> web.Response:
    """GM one-click deterministic procedural battlemap generation."""

    api = _get_api(request)
    game_key = request.match_info["game_key"]
    viewer = viewer_for(request, api.get_game_instance(game_key))
    body = await _json_body(request)
    pool = request.app.get("connection_pool")
    broadcast = getattr(pool, "broadcast", None) if pool is not None else None
    raw_night = body.get("night")
    result = await encounter_map.generate_procedural_scene(
        get_instance=api.get_game_instance,
        save_instance=api.save_game_instance,
        game_key=game_key,
        viewer=viewer,
        theme=str(body.get("theme") or "") or None,
        genre=str(body.get("genre") or "") or None,
        seed=body.get("seed"),
        title=str(body.get("title") or ""),
        ambush=body.get("ambush") is True,
        night=raw_night if isinstance(raw_night, bool) else None,
        one_room=body.get("one_room") is True,
        enemies=body.get("enemies"),
        activate=body.get("activate", True) is not False,
        notify_scene_changed=scene_notifier(broadcast),
    )
    return web.json_response(result, status=_status(result))


async def api_encounter_map_prepare(request: web.Request) -> web.Response:
    """Build the tactical scene a pending wilderness encounter will start on.

    A single GM click, but not an accidental one: `confirm` must be true, the
    same rule the import route follows.  This writes a scene, and the scene list
    is the table's, so a stray POST must not fill it.

    `activate` defaults to false -- the usual caller starts the fight right
    after, and the board is addressed by `scene_ref`, so the party's exploration
    scene is never taken away.  A GM who wants the table to see the picture
    before anything happens passes `activate: true`.
    """

    api = _get_api(request)
    game_key = request.match_info["game_key"]
    viewer = viewer_for(request, api.get_game_instance(game_key))
    body = await _json_body(request)
    if body.get("confirm") is not True:
        return web.json_response(
            error_payload(
                "webui.services.encounter_map.encounter_map_unconfirmed",
                code="encounter_map_unconfirmed",
            ),
            status=_STATUS_BY_CODE["encounter_map_unconfirmed"],
        )
    result = await encounter_map.prepare_encounter_map(
        _encounter_map_dependencies(api, request.app.get("connection_pool")),
        game_key, viewer,
        activate=body.get("activate") is True,
        allow_procedural=body.get("allow_procedural") is True,
    )
    return web.json_response(result, status=_status(result))


def _encounter_map_dependencies(
    api: Any, pool: Any,
) -> encounter_map.EncounterMapDependencies:
    """The composed seams plus the app-scoped broadcast channel.

    Everything that can be decided at startup is assembled once; the channel is
    per-application, so it is attached here rather than taught to the assembly
    layer.  `replace` keeps one dependency list, not two.
    """

    broadcast = getattr(pool, "broadcast", None) if pool is not None else None
    return replace(
        api.encounter_map_dependencies,
        notify_scene_changed=scene_notifier(broadcast),
    )


def register_tactical_scene(app: web.Application) -> None:
    app.router.add_post(
        "/api/games/{game_key}/encounter-map/prepare", api_encounter_map_prepare,
    )
    app.router.add_post(
        "/api/games/{game_key}/tactical-scenes/quick-battle",
        api_tactical_scene_quick_battle,
    )
    app.router.add_post(
        "/api/games/{game_key}/tactical-scenes/procedural",
        api_tactical_scene_procedural,
    )
    app.router.add_post(
        "/api/games/{game_key}/tactical-scenes/import", api_tactical_scene_import,
    )
    app.router.add_post(
        "/api/games/{game_key}/tactical-scenes/import/preview",
        api_tactical_scene_import_preview,
    )
    app.router.add_post(
        "/api/games/{game_key}/tactical-scenes/materialize",
        api_tactical_scene_materialize,
    )
    app.router.add_get("/api/games/{game_key}/tactical-scenes", api_game_tactical_scenes)
    app.router.add_get("/api/games/{game_key}/tactical-scenes/{scene_id}", api_game_tactical_scene)
    app.router.add_get("/api/games/{game_key}/tactical-scene", api_game_tactical_scene)
    app.router.add_post("/api/games/{game_key}/tactical-scenes", api_tactical_scene_create)
    app.router.add_patch("/api/games/{game_key}/tactical-scenes/{scene_id}", api_tactical_scene_update)
    app.router.add_delete("/api/games/{game_key}/tactical-scenes/{scene_id}", api_tactical_scene_delete)
    app.router.add_post(
        "/api/games/{game_key}/tactical-scenes/{scene_id}/activate", api_tactical_scene_activate,
    )
    app.router.add_post(
        "/api/games/{game_key}/tactical-scenes/{scene_id}/turn", api_tactical_scene_turn,
    )
    app.router.add_post(
        "/api/games/{game_key}/tactical-scenes/propose", api_tactical_scene_propose,
    )
    app.router.add_post(
        "/api/games/{game_key}/tactical-scenes/{scene_id}/placeables/{collection}",
        api_tactical_scene_placeable_create,
    )
    app.router.add_patch(
        "/api/games/{game_key}/tactical-scenes/{scene_id}/placeables/{collection}/{placeable_id}",
        api_tactical_scene_placeable_update,
    )
    app.router.add_delete(
        "/api/games/{game_key}/tactical-scenes/{scene_id}/placeables/{collection}/{placeable_id}",
        api_tactical_scene_placeable_delete,
    )
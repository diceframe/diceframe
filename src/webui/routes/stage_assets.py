"""HTTP routes for stage asset caching policy and deduplicated auto-generation.

Authorization note for multiplayer rooms:
- In non-solo games, ``PUT /api/games/{game_key}/stage-assets/policy`` and
  ``POST /api/games/{game_key}/stage-assets/ensure-scene-bg`` require GM
  authority (``403 gm_only``) so ordinary room members cannot mutate shared
  policy or trigger repeated background regeneration.
- Solo games allow the local/solo player directly.
"""

from __future__ import annotations

from aiohttp import web

from src.engine.module_state import ModuleStateError
from src.engine.modules import game_config
from src.webui.errors import error_payload
from src.webui.routes._common import _get_api
from src.webui.viewer import viewer_for


def _get_service(request: web.Request):
    api = _get_api(request)
    return getattr(api, "stage_auto_assets_service", None)


def _service_unavailable() -> web.Response:
    return web.json_response(
        error_payload(
            "webui.services.stage_auto_assets.service_unavailable",
            code="stage_assets_service_unavailable",
        ),
        status=503,
    )


def _is_solo_game(instance) -> bool:
    try:
        return bool(game_config.solo_mode(instance))
    except ModuleStateError:
        return False


def _require_gm_or_solo(request: web.Request, service, game_key: str) -> web.Response | None:
    getter = getattr(service, "get_instance", None)
    instance = getter(game_key) if callable(getter) else None
    if instance is None:
        return None  # Let the service emit the standard 404 game_not_found payload.
    if _is_solo_game(instance):
        return None
    if not viewer_for(request, instance).is_gm:
        return web.json_response(
            error_payload("webui.services.stage_auto_assets.gm_only", code="gm_only"),
            status=403,
        )
    return None


async def _read_json_dict(request: web.Request) -> dict | None:
    try:
        body = await request.json()
    except Exception:
        return None
    return body if isinstance(body, dict) else None


def _status_for(result: dict) -> int:
    if result.get("ok"):
        return 200
    code = str(result.get("error_code") or "")
    if "not_found" in code:
        return 404
    if "unavailable" in code:
        return 503
    return 400


async def api_stage_assets_state(request: web.Request) -> web.Response:
    service = _get_service(request)
    if service is None:
        return _service_unavailable()
    result = service.get_state(request.match_info["game_key"])
    return web.json_response(result, status=_status_for(result))


async def api_stage_assets_set_policy(request: web.Request) -> web.Response:
    service = _get_service(request)
    if service is None:
        return _service_unavailable()
    game_key = request.match_info["game_key"]
    denied = _require_gm_or_solo(request, service, game_key)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response(
            error_payload("webui.services.stage_auto_assets.body_not_object", code="body_not_object"),
            status=400,
        )
    result = await service.set_policy(
        game_key,
        str(body.get("policy") or ""),
    )
    return web.json_response(result, status=_status_for(result))


async def api_stage_assets_ensure_npc_portrait(request: web.Request) -> web.Response:
    service = _get_service(request)
    if service is None:
        return _service_unavailable()
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response(
            error_payload("webui.services.stage_auto_assets.body_not_object", code="body_not_object"),
            status=400,
        )
    result = await service.ensure_npc_portrait(
        request.match_info["game_key"],
        str(body.get("npc_id") or ""),
        emotion=str(body.get("emotion") or ""),
        force_manual=bool(body.get("force_manual", False)),
    )
    return web.json_response(result, status=_status_for(result))


async def api_stage_assets_ensure_scene_bg(request: web.Request) -> web.Response:
    service = _get_service(request)
    if service is None:
        return _service_unavailable()
    game_key = request.match_info["game_key"]
    denied = _require_gm_or_solo(request, service, game_key)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response(
            error_payload("webui.services.stage_auto_assets.body_not_object", code="body_not_object"),
            status=400,
        )
    result = await service.ensure_scene_bg(
        game_key,
        str(body.get("scene_name") or ""),
        force_regenerate=bool(body.get("force_regenerate", False)),
    )
    return web.json_response(result, status=_status_for(result))


def register_stage_assets_routes(app: web.Application) -> None:
    app.router.add_get("/api/games/{game_key}/stage-assets", api_stage_assets_state)
    app.router.add_put("/api/games/{game_key}/stage-assets/policy", api_stage_assets_set_policy)
    app.router.add_post(
        "/api/games/{game_key}/stage-assets/ensure-npc-portrait",
        api_stage_assets_ensure_npc_portrait,
    )
    app.router.add_post(
        "/api/games/{game_key}/stage-assets/ensure-scene-bg",
        api_stage_assets_ensure_scene_bg,
    )

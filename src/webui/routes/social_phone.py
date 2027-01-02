"""HTTP routes for the pluggable in-game social phone module."""

from __future__ import annotations

from aiohttp import web

from src.engine.modules import game_config
from src.webui.viewer import viewer_for
from src.webui.errors import error_payload
from src.webui.routes._common import _get_api


def _get_service(request: web.Request):
    api = _get_api(request)
    return getattr(api, "social_phone_service", None)


def _service_unavailable() -> web.Response:
    return web.json_response(
        error_payload(
            "webui.services.social_phone.phone_service_unavailable",
            code="phone_service_unavailable",
        ),
        status=503,
    )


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
    return 400


def _mailbox(request: web.Request, service) -> str:
    instance = service.get_instance(request.match_info["game_key"])
    if instance is None or game_config.solo_mode(instance):
        return ""
    viewer = viewer_for(request, instance)
    if not viewer.is_member or not viewer.uid:
        raise web.HTTPForbidden()
    return viewer.uid


async def api_phone_view(request: web.Request) -> web.Response:
    service = _get_service(request)
    if service is None:
        return _service_unavailable()
    result = service.get_view(request.match_info["game_key"], _mailbox(request, service))
    return web.json_response(result, status=_status_for(result))


async def api_phone_read(request: web.Request) -> web.Response:
    service = _get_service(request)
    if service is None:
        return _service_unavailable()
    result = await service.mark_read(request.match_info["game_key"], _mailbox(request, service))
    return web.json_response(result, status=_status_for(result))


async def api_phone_dm(request: web.Request) -> web.Response:
    service = _get_service(request)
    if service is None:
        return _service_unavailable()
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response(
            error_payload("webui.services.social_phone.body_not_object", code="body_not_object"),
            status=400,
        )
    result = await service.send_dm(
        request.match_info["game_key"],
        request.match_info["npc_key"],
        str(body.get("text") or ""),
        actor_uid=_mailbox(request, service),
        actor_name=str(body.get("actor_name") or ""),
    )
    return web.json_response(result, status=_status_for(result))


async def api_phone_moment_create(request: web.Request) -> web.Response:
    service = _get_service(request)
    if service is None:
        return _service_unavailable()
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response(
            error_payload("webui.services.social_phone.body_not_object", code="body_not_object"),
            status=400,
        )
    result = await service.create_player_moment(
        request.match_info["game_key"],
        content=str(body.get("content") or ""),
        location=str(body.get("location") or ""),
        photo_data=str(body.get("photo_data") or ""),
        actor_uid=str(request.get("user_id") or ""),
        actor_name=str(body.get("actor_name") or ""),
    )
    return web.json_response(result, status=_status_for(result))


async def api_phone_moment_generate(request: web.Request) -> web.Response:
    service = _get_service(request)
    if service is None:
        return _service_unavailable()
    body = await _read_json_dict(request)
    npc_key = str((body or {}).get("npc_key") or "")
    result = await service.generate_npc_moment(
        request.match_info["game_key"],
        npc_key=npc_key,
    )
    return web.json_response(result, status=_status_for(result))


async def api_phone_moment_like(request: web.Request) -> web.Response:
    service = _get_service(request)
    if service is None:
        return _service_unavailable()
    body = await _read_json_dict(request)
    result = await service.toggle_moment_like(
        request.match_info["game_key"],
        request.match_info["post_id"],
        actor_uid=str(request.get("user_id") or ""),
        actor_name=str((body or {}).get("actor_name") or ""),
    )
    return web.json_response(result, status=_status_for(result))


async def api_phone_moment_comment(request: web.Request) -> web.Response:
    service = _get_service(request)
    if service is None:
        return _service_unavailable()
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response(
            error_payload("webui.services.social_phone.body_not_object", code="body_not_object"),
            status=400,
        )
    raw_reply_to = body.get("reply_to_id")
    reply_to_id = str(raw_reply_to).strip() if raw_reply_to else None
    result = await service.add_moment_comment(
        request.match_info["game_key"],
        request.match_info["post_id"],
        str(body.get("content") or ""),
        reply_to_id=reply_to_id,
        actor_uid=str(request.get("user_id") or ""),
        actor_name=str(body.get("actor_name") or ""),
    )
    return web.json_response(result, status=_status_for(result))


async def api_phone_moment_photo(request: web.Request) -> web.Response:
    service = _get_service(request)
    if service is None:
        return _service_unavailable()
    result = await service.generate_moment_photo(
        request.match_info["game_key"],
        request.match_info["post_id"],
    )
    return web.json_response(result, status=_status_for(result))


async def api_phone_schedule_generate(request: web.Request) -> web.Response:
    service = _get_service(request)
    if service is None:
        return _service_unavailable()
    result = await service.generate_npc_schedule(
        request.match_info["game_key"],
        request.match_info["npc_key"],
    )
    return web.json_response(result, status=_status_for(result))


def register_social_phone_routes(app: web.Application) -> None:
    app.router.add_get("/api/games/{game_key}/phone", api_phone_view)
    app.router.add_post("/api/games/{game_key}/phone/read", api_phone_read)
    app.router.add_post("/api/games/{game_key}/phone/dm/{npc_key}", api_phone_dm)
    app.router.add_post("/api/games/{game_key}/phone/moments", api_phone_moment_create)
    app.router.add_post("/api/games/{game_key}/phone/moments/generate", api_phone_moment_generate)
    app.router.add_post("/api/games/{game_key}/phone/moments/{post_id}/like", api_phone_moment_like)
    app.router.add_post("/api/games/{game_key}/phone/moments/{post_id}/comment", api_phone_moment_comment)
    app.router.add_post("/api/games/{game_key}/phone/moments/{post_id}/photo", api_phone_moment_photo)
    app.router.add_post("/api/games/{game_key}/phone/schedule/{npc_key}/generate", api_phone_schedule_generate)

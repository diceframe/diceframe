"""Profiles own their public application contracts; no private API traversal."""

import logging

from aiohttp import web

from src.webui.errors import error_payload
from src.webui.routes._common import _get_api, require_content_owner
from src.webui.viewer import viewer_for

logger = logging.getLogger("trpg")


def _failure(key: str, exc: BaseException, *, code: str, status: int) -> web.Response:
    logger.warning("game profile route rejected %s: %s", key, exc)
    return web.json_response(
        error_payload(f"webui.routes.game_profiles.{key}", code=code), status=status,
    )


async def catalog(request):
    if (error := require_content_owner(request)) is not None:
        return error
    return web.json_response(_get_api(request).game_profile_catalog())


async def create(request):
    if (error := require_content_owner(request)) is not None:
        return error
    try:
        if request.content_length and request.content_length > 16384:
            raise ValueError("profile creation body is too large")
        body = await request.json()
        return web.json_response(await _get_api(request).create_profile_game(body))
    except (ValueError, TypeError) as exc:
        return _failure(
            "invalid_game_profile", exc, code="invalid_game_profile", status=400,
        )


async def view(request):
    api = _get_api(request)
    key = request.match_info["game_key"]
    instance = api.get_game_instance(key)
    viewer = viewer_for(request, instance)
    if not viewer.is_member:
        return web.json_response(
            error_payload(
                "webui.routes.game_profiles.game_member_required",
                code="game_member_required",
            ), status=403
        )
    try:
        return web.json_response(
            api.game_profile_view(
                key, viewer.uid, viewer.is_gm, request.query.get("actor", "")
            )
        )
    except (ValueError, TypeError) as exc:
        return _failure(
            "invalid_game_profile", exc, code="invalid_game_profile", status=400,
        )


async def action(request):
    api = _get_api(request)
    key = request.match_info["game_key"]
    instance = api.get_game_instance(key)
    viewer = viewer_for(request, instance)
    if not viewer.is_member:
        return web.json_response(
            error_payload(
                "webui.routes.game_profiles.game_member_required",
                code="game_member_required",
            ), status=403
        )
    try:
        if request.content_length and request.content_length > 16384:
            raise ValueError("profile action body is too large")
        return web.json_response(
            await api.submit_profile_action(
                key, viewer.uid, viewer.is_gm, await request.json()
            )
        )
    except (ValueError, TypeError) as exc:
        return _failure(
            "invalid_game_profile", exc, code="invalid_game_profile", status=400,
        )
    except Exception as exc:
        logger.warning("game profile action failed, state restored: %s", exc)
        return web.json_response(
            error_payload(
                "webui.routes.game_profiles.game_profile_action_failed",
                code="game_profile_action_failed",
            ),
            status=500,
        )


def register(app):
    app.router.add_get("/api/game-profiles", catalog)
    app.router.add_post("/api/game-profiles/create", create)
    app.router.add_get("/api/games/{game_key}/profile", view)
    app.router.add_post("/api/games/{game_key}/profile/actions", action)

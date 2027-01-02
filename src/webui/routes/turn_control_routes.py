"""GM manual turn-control HTTP route (B04)."""

from __future__ import annotations

import json

from aiohttp import web

from src.localization.messages import t
from src.webui.errors import error_payload
from src.webui.routes._common import _get_api
from src.webui.routes.game_gameplay_routes import _ruleset_gameplay_status
from src.webui.routes.game_route_common import _broadcast_ruleset_change
from src.webui.viewer import viewer_for

_NS = "webui.routes.game_gameplay_routes"


async def api_ruleset_turn_control(request: web.Request) -> web.Response:
    api = _get_api(request)
    game_key = request.match_info["game_key"]
    inst = api.get_game_instance(game_key)
    if inst is None:
        return web.json_response(
            error_payload(f"{_NS}.game_not_found", code="game_not_found"), status=404,
        )
    if request.get("player_preview", False) and not request.get("player_delegate", False):
        return web.json_response(
            {
                **error_payload(f"{_NS}.preview_mode_forbidden", code="PREVIEW_MODE_FORBIDDEN"),
                "code": "PREVIEW_MODE_FORBIDDEN",
            },
            status=403,
        )
    if not viewer_for(request, inst).is_gm:
        return web.json_response(
            error_payload("webui.routes.game_control_routes.gm_only", code="gm_only"),
            status=403,
        )
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        return web.json_response(
            {
                "ok": False, "code": "INVALID_JSON",
                "error": t("webui.routes.game_gameplay_routes.body_must_be_json_object"),
                "error_code": "INVALID_JSON",
            },
            status=400,
        )
    if not isinstance(body, dict):
        return web.json_response(
            {
                "ok": False, "code": "INVALID_JSON",
                "error": t("webui.routes.game_gameplay_routes.body_must_be_json_object"),
                "error_code": "INVALID_JSON",
            },
            status=400,
        )
    requester_id = str(request.get("user_id", "") or "")
    result = await api.ruleset_turn_control(game_key, requester_id, body)
    await _broadcast_ruleset_change(request, game_key, result)
    return web.json_response(result, status=_ruleset_gameplay_status(result))


def register(app: web.Application) -> None:
    app.router.add_post("/api/games/{game_key}/turn-control", api_ruleset_turn_control)

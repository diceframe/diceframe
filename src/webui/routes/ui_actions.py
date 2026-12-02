"""HTTP adapter for the guarded U1 declarative action subset."""

from __future__ import annotations

import logging

from aiohttp import web

from src.webui.errors import error_payload
from src.webui.routes._common import _get_api, _require_confirmed_request

logger = logging.getLogger("trpg")


def _failure(key: str, exc: BaseException, *, code: str, status: int) -> web.Response:
    logger.warning("UI action route rejected %s: %s", key, exc)
    return web.json_response(
        error_payload(f"webui.routes.ui_actions.{key}", code=code), status=status,
    )


async def api_ui_action(request: web.Request) -> web.Response:
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    if not request.get("owner_authenticated") or not request.get("user_id"):
        return web.json_response(
            error_payload(
                "webui.routes.ui_actions.owner_authentication_required",
                code="owner_authentication_required",
            ),
            status=401,
        )
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("请求体必须是 JSON 对象")
        result = await _get_api(request).dispatch_ui_action(
            request.match_info["action_name"],
            str(request.get("user_id")),
            body,
        )
    except PermissionError as exc:
        return _failure(
            "ui_action_forbidden", exc, code="ui_action_forbidden", status=403,
        )
    except ValueError as exc:
        return _failure("invalid_ui_action", exc, code="invalid_ui_action", status=400)
    return web.json_response(result)


def register_ui_actions(app: web.Application) -> None:
    app.router.add_post("/api/ui/actions/{action_name}", api_ui_action)

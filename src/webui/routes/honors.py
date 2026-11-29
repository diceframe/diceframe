# -*- coding: utf-8 -*-
"""HTTP routes for the DiceFrame Honors / Commemorative Badges feature."""

from __future__ import annotations

from typing import Any

from aiohttp import web

from src.webui.errors import error_payload
from src.webui.routes._common import require_content_owner
from src.webui.services.honors import HonorsService, HonorsTokenError

HONORS_SERVICE_KEY = "honors_service"
_CREDENTIAL_MESSAGES = "webui.services.honors"


class _BodyRejected(Exception):
    """The request body is not a JSON object; carries the declared error payload."""

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.payload = error_payload(key)


def _get_service(request: web.Request) -> HonorsService:
    return request.app[HONORS_SERVICE_KEY]


async def _json_object(request: web.Request) -> dict[str, Any]:
    """The request body as a JSON object, so handlers only ever see parsed input."""
    try:
        body = await request.json()
    except Exception:
        raise _BodyRejected("webui.routes.honors.body_must_be_json") from None
    if not isinstance(body, dict):
        raise _BodyRejected("webui.routes.honors.body_must_be_json_object")
    return body


def _credential_error(exc: HonorsTokenError) -> dict[str, Any]:
    """A credential rejection as a declared error; its code names the catalog text."""
    return error_payload(f"{_CREDENTIAL_MESSAGES}.{exc.code}")


def _owner_uid(request: web.Request) -> str:
    """The owner's own seat identity, for attributing the plaque.

    When the host acts as a player (``?user=`` or a seat token), the access
    middleware replaces ``user_id`` with that seat; the owner's own uid then
    lives in ``viewer_user_id`` / ``session_user_id``. The plaque belongs to
    whoever activated it on this installation, so it must never be recorded
    under the seat the host happens to be previewing.
    """
    for key in ("viewer_user_id", "session_user_id", "user_id"):
        value = str(request.get(key) or "").strip()
        if value:
            return value
    return ""


async def api_honors_get(request: web.Request) -> web.Response:
    service = _get_service(request)
    if require_content_owner(request) is None:
        # Owners (and the open local-server mode) read the full credential; a
        # legacy store is backfilled with the visiting owner's seat identity.
        if request.get("owner_authenticated"):
            service.ensure_owner_uid(_owner_uid(request))
        return web.json_response(service.get_state())
    # Seated players keep the play-view badge working through the token-free
    # projection; fully anonymous callers never reach the handler when the
    # access password is configured (the middleware rejects them first).
    return web.json_response(service.get_display_state())


async def api_honors_activate(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    try:
        body = await _json_object(request)
        state = _get_service(request).activate_token(
            str(body.get("token") or ""),
            owner_uid=_owner_uid(request),
        )
    except _BodyRejected as exc:
        return web.json_response(exc.payload, status=400)
    except HonorsTokenError as exc:
        return web.json_response(_credential_error(exc), status=400)
    return web.json_response(state)


async def api_honors_featured(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    try:
        body = await _json_object(request)
        state = _get_service(request).set_featured_badge(str(body.get("badge_id") or ""))
    except _BodyRejected as exc:
        return web.json_response(exc.payload, status=400)
    except HonorsTokenError as exc:
        return web.json_response(_credential_error(exc), status=400)
    return web.json_response(state)


async def api_honors_clear(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    return web.json_response(_get_service(request).clear_credential())


async def api_honors_wall(request: web.Request) -> web.Response:
    def _parse_int(name: str, default: int) -> int:
        raw = request.query.get(name, "")
        try:
            return int(raw)
        except ValueError:
            return default

    page = _parse_int("page", 1)
    limit = _parse_int("limit", 60)
    badge = request.query.get("badge", "")
    query = request.query.get("q", "")
    refresh = request.query.get("refresh", "").lower() in {"1", "true", "yes"}
    payload = await _get_service(request).fetch_wall(
        page=page,
        limit=limit,
        badge=badge,
        query=query,
        refresh=refresh,
    )
    return web.json_response(payload)


def register_honors(app: web.Application) -> None:
    app.router.add_get("/api/honors", api_honors_get)
    app.router.add_post("/api/honors/activate", api_honors_activate)
    app.router.add_post("/api/honors/featured", api_honors_featured)
    app.router.add_delete("/api/honors", api_honors_clear)
    app.router.add_get("/api/honors/wall", api_honors_wall)

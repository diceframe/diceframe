"""Owner-only local guest relay HTTP routes for joining a friend's invite link in-app."""

from __future__ import annotations

import logging
import ssl
from typing import Any
from urllib.parse import quote

import aiohttp
from aiohttp import web

from src.webui.errors import error_payload
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.webui.services.guest_relay import (
    GuestRelaySession,
    GuestRelayStore,
    MAX_INVITE_URL_CHARS,
    MAX_SESSIONS,
    SESSION_TTL_SECONDS,
    is_allowed_relay_path,
    parse_friend_invite_url,
)

__all__ = [
    "GuestRelaySession",
    "GuestRelayStore",
    "MAX_INVITE_URL_CHARS",
    "MAX_SESSIONS",
    "SESSION_TTL_SECONDS",
    "is_allowed_relay_path",
    "parse_friend_invite_url",
    "register_guest_relay",
]

_NS = "webui.routes.guest_relay"
logger = logging.getLogger("trpg")

MAX_PROXY_REQUEST_BYTES = 4 * 1024 * 1024
MAX_PROXY_RESPONSE_BYTES = 8 * 1024 * 1024
PROBE_TIMEOUT_SECONDS = 12
PROXY_TIMEOUT_SECONDS = 90

_FORWARDED_REQUEST_HEADERS = (
    "X-Seat-Token",
    "X-Room-Token",
    "X-Player-Passport",
    "Accept",
    "Accept-Language",
    "Content-Type",
    "Last-Event-ID",
)
_FORWARDED_RESPONSE_HEADERS = (
    "Content-Type",
    "Cache-Control",
    "Content-Disposition",
    "ETag",
    "Retry-After",
)


def _store(app: web.Application) -> GuestRelayStore:
    store = app.get("guest_relay_store")
    if isinstance(store, GuestRelayStore):
        return store
    store = GuestRelayStore()
    app["guest_relay_store"] = store
    return store


def _require_local_owner(request: web.Request) -> web.Response | None:
    if request.get("bot_authenticated") or request.get("share_anonymous") or request.get("seat_token_uid"):
        return web.json_response(
            error_payload(f"{_NS}.owner_only", code="guest_relay_owner_only"),
            status=403,
        )
    if request.get(ACCESS_PASSWORD_CONFIGURED_KEY, False) and not request.get("owner_authenticated", False):
        return web.json_response(
            error_payload(f"{_NS}.owner_only", code="guest_relay_owner_only"),
            status=403,
        )
    return None


def _ssl_option(trust_self_signed: bool) -> ssl.SSLContext | bool:
    return False if trust_self_signed else True


def _filtered_outbound_headers(request: web.Request) -> dict[str, str]:
    headers: dict[str, str] = {}
    for name in _FORWARDED_REQUEST_HEADERS:
        val = request.headers.get(name)
        if val:
            headers[name] = val
    return headers


async def _probe_remote_game(
    remote_base: str,
    game_key: str,
    *,
    trust_self_signed: bool,
    seat_token: str = "",
) -> dict[str, Any]:
    encoded_key = quote(game_key, safe="")
    target_url = f"{remote_base}/api/games/{encoded_key}?share=1"
    headers = {"Accept": "application/json"}
    if seat_token:
        headers["X-Seat-Token"] = seat_token
    timeout = aiohttp.ClientTimeout(total=PROBE_TIMEOUT_SECONDS)
    async with aiohttp.ClientSession(timeout=timeout) as client:
        async with client.get(target_url, headers=headers, ssl=_ssl_option(trust_self_signed)) as resp:
            try:
                data = await resp.json(content_type=None)
            except Exception:
                data = {}
            if not isinstance(data, dict):
                data = {}
            return {"status": resp.status, "data": data}


async def api_guest_relay_create(request: web.Request) -> web.Response:
    denied = _require_local_owner(request)
    if denied is not None:
        return denied
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    invite_url = str(body.get("invite_url") or "").strip()
    trust_self_signed = bool(body.get("trust_self_signed", False))
    try:
        parsed = parse_friend_invite_url(invite_url)
    except ValueError as exc:
        code = str(exc)
        return web.json_response(error_payload(f"{_NS}.{code}", code=code), status=400)

    try:
        probe = await _probe_remote_game(
            parsed["remote_base"],
            parsed["game_key"],
            trust_self_signed=trust_self_signed,
            seat_token=parsed["seat_token"],
        )
    except aiohttp.ClientConnectorCertificateError:
        return web.json_response(
            {
                **error_payload(f"{_NS}.guest_relay_tls_untrusted", code="guest_relay_tls_untrusted"),
                "remote_origin": parsed["remote_origin"],
            },
            status=400,
        )
    except (aiohttp.ClientError, TimeoutError, OSError) as exc:
        logger.warning("guest relay probe unreachable (%s): %s", parsed["remote_origin"], exc)
        return web.json_response(
            {
                **error_payload(f"{_NS}.guest_relay_host_unreachable", code="guest_relay_host_unreachable"),
                "remote_origin": parsed["remote_origin"],
            },
            status=502,
        )

    probe_status = int(probe["status"])
    probe_data = probe["data"]
    if probe_status == 404:
        return web.json_response(
            error_payload(f"{_NS}.guest_relay_game_not_found", code="guest_relay_game_not_found"),
            status=404,
        )
    if probe_status >= 500:
        return web.json_response(
            error_payload(f"{_NS}.guest_relay_host_unreachable", code="guest_relay_host_unreachable"),
            status=502,
        )

    session, stream_token = _store(request.app).create(
        remote_base=parsed["remote_base"],
        remote_origin=parsed["remote_origin"],
        game_key=parsed["game_key"],
        trust_self_signed=trust_self_signed,
    )
    return web.json_response(
        {
            "ok": True,
            "session_id": session.session_id,
            "stream_token": stream_token,
            "remote_origin": session.remote_origin,
            "game_key": session.game_key,
            "seat_token": parsed["seat_token"],
            "route_path": parsed["route_path"],
            "world_name": str(probe_data.get("world_name") or ""),
            "has_room_password": bool(
                probe_data.get("has_room_password")
                or probe_data.get("needs_room_password")
                or probe_status == 403
            ),
            "player_access_open": probe_data.get("player_access_open", True),
        }
    )


async def api_guest_relay_delete(request: web.Request) -> web.Response:
    denied = _require_local_owner(request)
    if denied is not None:
        return denied
    session_id = request.match_info["session_id"]
    _store(request.app).delete(session_id)
    return web.json_response({"ok": True})


async def api_guest_relay_proxy(request: web.Request) -> web.StreamResponse:
    denied = _require_local_owner(request)
    if denied is not None:
        return denied
    session_id = request.match_info["session_id"]
    session = _store(request.app).get(session_id)
    if session is None:
        return web.json_response(
            error_payload(f"{_NS}.guest_relay_session_not_found", code="guest_relay_session_not_found"),
            status=404,
        )
    tail = request.match_info.get("tail", "")
    if not is_allowed_relay_path(session.game_key, request.method, tail):
        return web.json_response(
            error_payload(f"{_NS}.guest_relay_path_forbidden", code="guest_relay_path_forbidden"),
            status=403,
        )

    normalized_tail = "/" + tail.lstrip("/")
    query_string = request.query_string
    target_url = f"{session.remote_base}{normalized_tail}"
    if query_string:
        target_url = f"{target_url}?{query_string}"

    body: bytes | None = None
    if request.can_read_body:
        body = await request.read()
        if len(body) > MAX_PROXY_REQUEST_BYTES:
            return web.json_response(
                error_payload(f"{_NS}.guest_relay_payload_too_large", code="guest_relay_payload_too_large"),
                status=413,
            )

    headers = _filtered_outbound_headers(request)
    timeout = aiohttp.ClientTimeout(total=PROXY_TIMEOUT_SECONDS)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as client:
            async with client.request(
                request.method,
                target_url,
                headers=headers,
                data=body,
                ssl=_ssl_option(session.trust_self_signed),
            ) as upstream:
                resp_headers = {
                    name: upstream.headers[name]
                    for name in _FORWARDED_RESPONSE_HEADERS
                    if name in upstream.headers
                }
                raw = await upstream.content.read(MAX_PROXY_RESPONSE_BYTES + 1)
                if len(raw) > MAX_PROXY_RESPONSE_BYTES:
                    return web.json_response(
                        error_payload(f"{_NS}.guest_relay_response_too_large", code="guest_relay_response_too_large"),
                        status=502,
                    )
                return web.Response(status=upstream.status, body=raw, headers=resp_headers)
    except aiohttp.ClientConnectorCertificateError:
        return web.json_response(
            error_payload(f"{_NS}.guest_relay_tls_untrusted", code="guest_relay_tls_untrusted"),
            status=502,
        )
    except (aiohttp.ClientError, TimeoutError, OSError):
        return web.json_response(
            error_payload(f"{_NS}.guest_relay_host_unreachable", code="guest_relay_host_unreachable"),
            status=502,
        )


async def api_guest_relay_events(request: web.Request) -> web.StreamResponse:
    session_id = request.match_info["session_id"]
    relay_token = str(request.query.get("relay_token") or "")
    store = _store(request.app)
    session = store.get(session_id)
    if session is None or not store.verify_stream_token(session_id, relay_token):
        return web.json_response(
            error_payload(f"{_NS}.guest_relay_session_not_found", code="guest_relay_session_not_found"),
            status=401,
        )
    encoded_key = quote(session.game_key, safe="")
    upstream_params = []
    for key in ("ticket", "cursor", "user", "share"):
        val = request.query.get(key)
        if val:
            upstream_params.append(f"{quote(key, safe='')}={quote(val, safe='')}")
    qs = "&".join(upstream_params)
    target_url = f"{session.remote_base}/api/games/{encoded_key}/sse" + (f"?{qs}" if qs else "")
    headers = _filtered_outbound_headers(request)
    headers["Accept"] = "text/event-stream"

    timeout = aiohttp.ClientTimeout(total=None, sock_connect=PROBE_TIMEOUT_SECONDS)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as client:
            async with client.get(target_url, headers=headers, ssl=_ssl_option(session.trust_self_signed)) as upstream:
                if upstream.status != 200:
                    raw = await upstream.read()
                    return web.Response(
                        status=upstream.status,
                        body=raw,
                        content_type=upstream.content_type or "application/json",
                    )
                resp = web.StreamResponse(
                    status=200,
                    headers={
                        "Content-Type": "text/event-stream",
                        "Cache-Control": "no-cache",
                        "Connection": "keep-alive",
                    },
                )
                await resp.prepare(request)
                try:
                    async for chunk in upstream.content.iter_any():
                        if not chunk:
                            continue
                        await resp.write(chunk)
                except (ConnectionResetError, aiohttp.ClientError):
                    pass
                return resp
    except (aiohttp.ClientError, TimeoutError, OSError):
        return web.json_response(
            error_payload(f"{_NS}.guest_relay_host_unreachable", code="guest_relay_host_unreachable"),
            status=502,
        )


def register_guest_relay(app: web.Application) -> None:
    app["guest_relay_store"] = GuestRelayStore()
    app.router.add_post("/api/guest-relay/sessions", api_guest_relay_create)
    app.router.add_delete("/api/guest-relay/sessions/{session_id}", api_guest_relay_delete)
    app.router.add_get("/api/guest-relay/sessions/{session_id}/events", api_guest_relay_events)
    app.router.add_route("*", "/api/guest-relay/sessions/{session_id}/proxy/{tail:.*}", api_guest_relay_proxy)

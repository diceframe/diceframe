"""Owner-only local guest relay for joining a friend's HTTP invite link inside the desktop client.

Security & isolation invariants:
- Only the authenticated local owner can create, proxy through, or delete a relay session.
- Local owner credentials (Authorization, X-Access-Token, X-Device-Token, X-Bot-Token, Cookie)
  are NEVER forwarded to the remote host.
- Only player-scoped headers (X-Seat-Token, X-Room-Token, X-Player-Passport, Accept,
  Accept-Language, Content-Type, Last-Event-ID) are forwarded.
- Proxy paths are strictly confined to the session's invited game key (`/api/games/{game_key}...`),
  read-only rule builder discovery (`/api/rules/...`), and `/api/health`.
- Self-signed HTTPS certificates on a friend's LAN host fail closed with
  `guest_relay_tls_untrusted` unless the owner explicitly confirms `trust_self_signed=True`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac
import logging
import secrets
import ssl
import time
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlsplit

import aiohttp
from aiohttp import web

from src.webui.errors import error_payload
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY

_NS = "webui.routes.guest_relay"
logger = logging.getLogger("trpg")

MAX_INVITE_URL_CHARS = 8192
MAX_SESSIONS = 32
SESSION_TTL_SECONDS = 12 * 3600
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


@dataclass
class GuestRelaySession:
    session_id: str
    stream_token_digest: str
    remote_base: str
    remote_origin: str
    game_key: str
    trust_self_signed: bool = False
    created_at: float = field(default_factory=time.monotonic)
    last_used_at: float = field(default_factory=time.monotonic)


class GuestRelayStore:
    def __init__(self, ttl_seconds: int = SESSION_TTL_SECONDS, max_sessions: int = MAX_SESSIONS) -> None:
        self._ttl = max(60, int(ttl_seconds))
        self._max = max(4, int(max_sessions))
        self._sessions: dict[str, GuestRelaySession] = {}

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()

    def _purge(self, now: float) -> None:
        expired = [sid for sid, item in self._sessions.items() if now - item.last_used_at > self._ttl]
        for sid in expired:
            self._sessions.pop(sid, None)
        while len(self._sessions) >= self._max:
            oldest = min(self._sessions, key=lambda sid: self._sessions[sid].last_used_at)
            self._sessions.pop(oldest, None)

    def create(
        self,
        *,
        remote_base: str,
        remote_origin: str,
        game_key: str,
        trust_self_signed: bool = False,
    ) -> tuple[GuestRelaySession, str]:
        now = time.monotonic()
        self._purge(now)
        session_id = secrets.token_urlsafe(18)
        stream_token = secrets.token_urlsafe(24)
        session = GuestRelaySession(
            session_id=session_id,
            stream_token_digest=self._digest(stream_token),
            remote_base=remote_base,
            remote_origin=remote_origin,
            game_key=game_key,
            trust_self_signed=trust_self_signed,
            created_at=now,
            last_used_at=now,
        )
        self._sessions[session_id] = session
        return session, stream_token

    def get(self, session_id: str) -> GuestRelaySession | None:
        session = self._sessions.get(session_id)
        if not session:
            return None
        now = time.monotonic()
        if now - session.last_used_at > self._ttl:
            self._sessions.pop(session_id, None)
            return None
        session.last_used_at = now
        return session

    def verify_stream_token(self, session_id: str, token: str) -> bool:
        session = self.get(session_id)
        if not session or not token:
            return False
        return hmac.compare_digest(session.stream_token_digest, self._digest(token))

    def delete(self, session_id: str) -> bool:
        return self._sessions.pop(session_id, None) is not None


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


def parse_friend_invite_url(raw_url: str) -> dict[str, str]:
    """Validate and decompose an HTTP/HTTPS friend invite link."""
    text = str(raw_url or "").strip()
    if not text or len(text) > MAX_INVITE_URL_CHARS:
        raise ValueError("guest_relay_invalid_url")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise ValueError("guest_relay_invalid_url")
    parsed = urlsplit(text)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("guest_relay_invalid_url")
    if parsed.username or parsed.password:
        raise ValueError("guest_relay_invalid_url")

    fragment = parsed.fragment or ""
    if "?" in fragment:
        frag_path, frag_query = fragment.split("?", 1)
    else:
        frag_path, frag_query = fragment, ""
    params = parse_qs(frag_query, keep_blank_values=False)
    if frag_path not in {"/join", "/play"}:
        raise ValueError("guest_relay_unsupported_link")
    if params.get("peer") == ["1"]:
        raise ValueError("guest_relay_unsupported_link")
    if frag_path == "/play" and params.get("share") != ["1"]:
        raise ValueError("guest_relay_unsupported_link")
    game_values = params.get("game") or []
    if len(game_values) != 1 or not game_values[0].strip() or len(game_values[0]) > 512:
        raise ValueError("guest_relay_missing_game")
    game_key = game_values[0].strip()

    # Optional explicit backend override embedded in standalone share links (`server=`).
    server_override = (params.get("server") or [""])[0].strip()
    if server_override:
        srv = urlsplit(server_override)
        if srv.scheme.lower() not in {"http", "https"} or not srv.netloc or srv.username or srv.password:
            raise ValueError("guest_relay_invalid_url")
        remote_origin = f"{srv.scheme.lower()}://{srv.netloc}"
        base_path = srv.path.rstrip("/")
        remote_base = f"{remote_origin}{base_path}"
    else:
        remote_origin = f"{parsed.scheme.lower()}://{parsed.netloc}"
        base_path = parsed.path.rstrip("/")
        if base_path.endswith("/index.html"):
            base_path = base_path[: -len("/index.html")]
        remote_base = f"{remote_origin}{base_path}"

    seat_token = (params.get("seat") or params.get("token") or [""])[0].strip()
    return {
        "remote_base": remote_base,
        "remote_origin": remote_origin,
        "game_key": game_key,
        "seat_token": seat_token,
        "route_path": frag_path,
    }


def is_allowed_relay_path(game_key: str, method: str, tail: str) -> bool:
    """Only allow requests scoped to the invited game or read-only rule/health discovery."""
    normalized = "/" + tail.lstrip("/")
    if ".." in normalized.split("/") or "/guest-relay/" in normalized:
        return False
    encoded_key = quote(game_key, safe="")
    raw_prefix = f"/api/games/{game_key}"
    enc_prefix = f"/api/games/{encoded_key}"
    if normalized in {raw_prefix, enc_prefix} or normalized.startswith(f"{raw_prefix}/") or normalized.startswith(f"{enc_prefix}/"):
        # Double-check decoded segment matches exact invited game_key to prevent traversal.
        parts = [part for part in normalized.split("/") if part]
        if len(parts) >= 3 and unquote(parts[2]) == game_key:
            return True
        return False
    if method.upper() == "GET" and (
        normalized == "/api/health"
        or normalized == "/api/rules"
        or normalized.startswith("/api/rules/")
    ):
        return True
    return False


def _ssl_option(trust_self_signed: bool) -> ssl.SSLContext | bool:
    if trust_self_signed:
        return False
    return True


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

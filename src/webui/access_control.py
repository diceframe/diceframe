"""HTTP authentication and player-share access boundary."""

from __future__ import annotations

import hmac

from aiohttp import web

from src.webui.access_password import (
    is_valid_access_password,
    normalize_access_password,
    verify_access_password,
)
from src.engine.modules import room_access
from src.gameplays import contracts as gameplay_contracts
from src.mcp.tokens import MCP_TOKEN_PREFIX, McpTokenGrant, McpTokenStore
from src.webui.device_tokens import DEVICE_TOKENS_KEY
from src.webui.sse_ticket import SSE_GRANT_KEY, BotGrant, OwnerGrant, token_digest
from src.webui.services._common import canonical_game_key
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.localization.messages import t
from src.webui.routes.launcher import IDENTITY_PATH as LAUNCHER_IDENTITY_PATH
from src.webui.routes.launcher import STOP_PATH as LAUNCHER_STOP_PATH


SEAT_TOKEN_HEADER = "X-Seat-Token"
# Room tokens are only accepted as a header: a URL query would land them in
# access logs. (SSE needs no room token; it authenticates with a ticket.)
ROOM_TOKEN_HEADER = "X-Room-Token"

def player_access_closed_body() -> dict:
    """A share request to a game whose player entrance the GM closed.

    Clients key on ``error_code``; ``error`` stays for older clients. Built per
    call so the text follows the request language.
    """

    return {
        "ok": False,
        "error_code": "PLAYER_ACCESS_CLOSED",
        "error": t("webui.errors.player_access_closed"),
    }

#: Id of the paired device whose token authenticated the request ('' for the
#: access password or no owner credential). Audit only, never authorization.
PAIRED_DEVICE_ID_KEY = web.RequestKey("paired_device_id", str)
#: Scoped external-AI token store (``dfmcp_`` Bearer tokens).
MCP_TOKENS_KEY = web.AppKey("mcp_tokens", McpTokenStore)
#: Verified scoped grant when the current request authenticated with a ``dfmcp_`` token.
MCP_TOKEN_GRANT_KEY = web.RequestKey("mcp_token_grant", McpTokenGrant | None)


def _is_mcp_scoped_token_path(path: str) -> bool:
    """Paths that accept scoped ``dfmcp_`` Bearer tokens (never token management or admin APIs)."""
    return (
        path == "/api/mcp"
        or path == "/api/mcp/capabilities"
        or path.startswith("/api/mcp/capabilities/")
        or path == "/api/mcp/skill"
    )

# Share endpoints a visitor needs before holding a seat (join flow).  Every
# other share endpoint acts as a seat and requires that seat's token.
_LOBBY_GET_TAILS = frozenset({"characters", "character-cards"})
_LOBBY_POST_TAILS = frozenset({"players", "verify-room-password"})

_LAUNCHER_LINK_ENDPOINTS = frozenset(
    {
        ("GET", LAUNCHER_IDENTITY_PATH),
        ("POST", LAUNCHER_STOP_PATH),
    }
)

_BOT_PUBLIC_ENDPOINTS = frozenset(
    {
        "/api/generate-character",
        "/api/generate-world",
        "/api/generate-text",
    }
)

# A read-only Bot surface may still use transport/session operations that do
# not submit an action or mutate the game.  Everything else is denied before
# the route handler runs, so direct HTTP callers cannot bypass the Bridge.
# ``verify-room-password`` is deliberately absent: a correct password mints a
# room token and persists it (evicting the oldest ones), so it is a write, not
# a read.  A private ``kp-question`` call is the only admitted non-GET path and
# never persists (the route rejects party answers from a read-only surface).
_BOT_READ_ONLY_POST_TAILS = frozenset({
    "kp-question",
})


class WebAccessControl:
    def __init__(self, state: dict) -> None:
        self.state = state

    @web.middleware
    async def middleware(self, request: web.Request, handler):
        bot_header = str(request.headers.get("X-Bot-Token") or "")
        if request.path.startswith("/api/bot/") or bot_header:
            return await self._handle_bot_request(request, handler, bot_header)
        # Lets a long-lived stream re-check the owner credential it was opened
        # with (see owner_grant / owner_revocation).
        request[ACCESS_CONTROL_KEY] = self

        if request.path.startswith("/api/guest-relay/sessions/") and request.path.endswith("/events"):
            relay_token = str(request.query.get("relay_token") or "")
            relay_store = request.app.get("guest_relay_store")
            parts = [part for part in request.path.split("/") if part]
            session_id = parts[3] if len(parts) >= 5 else ""
            if relay_store and relay_store.verify_stream_token(session_id, relay_token):
                request["guest_relay_stream_authenticated"] = True
                return await handler(request)
            return web.json_response(
                {"ok": False, "error": t("webui.access_control.sse_ticket_invalid"), "error_code": "guest_relay_stream_unauthorized"},
                status=401,
            )

        if request.path.endswith("/sse") and request.query.get("ticket"):
            game_key = self.bot_request_game_key(request)
            store = request.app.get("sse_tickets")
            ticket = (
                store.consume(str(request.query.get("ticket") or ""), game_key)
                if store
                else None
            )
            if not ticket:
                return web.json_response(
                    {"ok": False, "error": t("webui.access_control.sse_ticket_invalid")},
                    status=401,
                )
            request["user_id"] = ticket.user_id
            request["sse_ticket_authenticated"] = True
            request[SSE_GRANT_KEY] = ticket.grant
            return await handler(request)

        token = normalize_access_password(self.state.get("access_token"))
        access_password_configured = is_valid_access_password(token)
        auth = request.headers.get("Authorization", "")
        bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        owner_authenticated = bool(
            access_password_configured and verify_access_password(bearer, token)
        )
        paired_device_id = ""
        mcp_grant: McpTokenGrant | None = None
        if not owner_authenticated and bearer:
            if bearer.startswith(MCP_TOKEN_PREFIX):
                # 外部 AI 作用域令牌严格限定在 MCP / 能力面，绝不提升为通用房主凭证，
                # 也不允许自管令牌或访问其它 WebUI 端点（无论实例是否设置访问密码）。
                if _is_mcp_scoped_token_path(request.path):
                    mcp_store = request.app.get(MCP_TOKENS_KEY)
                    mcp_grant = mcp_store.verify(bearer) if mcp_store else None
                    if mcp_grant is None:
                        return web.json_response(
                            {"ok": False, "error": t("webui.access_control.unauthorized")},
                            status=401,
                        )
                    owner_authenticated = True
                    request["user_id"] = mcp_grant.owner_id
                elif request.path.startswith("/api/"):
                    return web.json_response(
                        {"ok": False, "error": t("webui.access_control.unauthorized")},
                        status=403,
                    )
            else:
                # 设备令牌与访问密码平级：扫码配对过的设备不需要知道主密码，
                # 丢失时也能单独吊销而不牵连其它设备（见 device_tokens.py）。
                devices = request.app.get(DEVICE_TOKENS_KEY)
                device = devices.verify(bearer) if devices else None
                owner_authenticated = device is not None
                if device is not None:
                    paired_device_id = str(device.get("id") or "")
        request["owner_authenticated"] = owner_authenticated
        # Which paired device made the request, for audit/provenance only. It is
        # never an authorization input: the device is already an owner here.
        request[PAIRED_DEVICE_ID_KEY] = paired_device_id
        request[MCP_TOKEN_GRANT_KEY] = mcp_grant
        request[ACCESS_PASSWORD_CONFIGURED_KEY] = access_password_configured
        share_uid, denied = self.resolve_share_identity(
            request, owner_authenticated, access_password_configured,
        )
        if denied is not None:
            return denied

        share_active = bool(share_uid or request.get("share_anonymous"))
        if self.requires_room_token(
            share_active,
            owner_authenticated,
            request.path,
        ):
            instance = self.request_game_instance(request)
            if (
                instance
                and room_access.has_room_password(instance)
                and not self.request_room_token_ok(instance, request)
            ):
                return web.json_response(
                    {
                        "ok": False,
                        "error": t("webui.errors.room_password_required"),
                        "needs_room_password": True,
                    },
                    status=403,
                )

        if request.method == "POST" and request.path.endswith(
            "/verify-room-password"
        ):
            return await handler(request)

        if share_uid and (request.query.get("user") or request.get("seat_token_uid")):
            if not owner_authenticated and self.player_access_is_closed(request):
                return web.json_response(
                    player_access_closed_body(),
                    status=403,
                )
            if not owner_authenticated and self.share_uid_is_gm_seat(request, share_uid):
                return web.json_response(
                    {"ok": False, "error_code": "GM_SEAT_REQUIRES_OWNER", "error": t("webui.access_control.gm_seat_requires_host_login")},
                    status=403,
                )
            viewer_uid = request.get("user_id", "")
            request["viewer_user_id"] = viewer_uid
            request["user_id"] = share_uid
            # 持有该席位凭证（X-Seat-Token 已验证）的请求就是以座位玩家身份
            # 行动，不是房主预览：受邀玩家常用同一实例访问密码登录，若仅凭
            # owner_authenticated 判定，整桌玩家都会被迫先点「允许代操作」。
            request["player_preview"] = bool(
                owner_authenticated
                and viewer_uid != share_uid
                and not request.get("seat_token_uid")
            )
            request["player_delegate"] = request.query.get("delegate", "") in {
                "1",
                "true",
                "yes",
            }
            return await handler(request)

        if request.method == "GET" and request.path == "/api/config":
            return await handler(request)
        if request.method == "GET" and request.path == "/api/tts/voices":
            if not access_password_configured or owner_authenticated or request.get("seat_token_uid") or request.headers.get("X-Player-Passport"):
                return await handler(request)
        if request.method == "POST" and request.path == "/api/tts/preview":
            if not access_password_configured or owner_authenticated or request.get("seat_token_uid"):
                return await handler(request)
        if request.method == "POST" and request.path == "/api/player-passports":
            return await handler(request)
        if request.method == "GET" and request.path == "/api/player-passports/me":
            return await handler(request)
        if (
            request.headers.get("X-Player-Passport")
            and (
                request.path == "/api/character-cards"
                or (
                    request.path.startswith("/api/character-cards/")
                    and request.path.count("/") == 3
                    and request.method in {"PUT", "DELETE"}
                )
            )
        ):
            return await handler(request)
        if request.method == "GET" and request.path == "/api/announcements":
            return await handler(request)
        if request.method == "GET" and request.path.startswith("/api/legal/"):
            return await handler(request)
        if self.is_public_ruleset_builder_request(request):
            return await handler(request)
        if request.method == "GET" and request.path == "/api/system/update/health":
            return await handler(request)
        # 便携版启动器握手：启动器没有房主会话，鉴权落在数据目录里的实例密钥上。
        if (request.method, request.path) in _LAUNCHER_LINK_ENDPOINTS:
            return await handler(request)
        if request.method == "POST" and request.path == "/api/login":
            return await handler(request)
        if request.method == "GET" and request.path == "/api/auth/first-run-status":
            return await handler(request)
        if request.method == "POST" and request.path == "/api/auth/first-run-setup":
            return await handler(request)
        # 扫码兑换：手机此刻还没有任何凭据，必须匿名可达。安全性落在配对码
        # 本身（一次性 + 短 TTL）与 abuse_guard 的 login 级限流上。
        if request.method == "POST" and request.path == "/api/pairing/claim":
            return await handler(request)
        # 局域网扫码接力领取：接收端设备此刻没有发送端登录会话，安全性落在一次性
        # 32 位 ticket、仅限局域网 peer IP 与端到端 AES-256-GCM 密文上。
        if request.method == "POST" and request.path == "/api/sync/handoff/qr/claim":
            return await handler(request)
        if request.method == "GET" and request.path.startswith(
            (
                "/api/town/custom-sprites/",
                "/api/town/custom-portraits/",
                "/api/town/custom-assets/",
                "/api/town/custom-maps/",
                "/api/town/library/files/",
            )
        ):
            return await handler(request)
        if (
            (request.path.startswith("/api/town/saves/") or request.path.startswith("/ws/town/"))
            and (request.query.get("share") or request.headers.get("X-Town-Share"))
        ):
            return await handler(request)
        if access_password_configured and request.path.startswith("/api/"):
            if not owner_authenticated:
                if share_active:
                    if self.player_access_is_closed(request):
                        return web.json_response(
                            player_access_closed_body(),
                            status=403,
                        )
                    if self.share_uid_is_gm_seat(request, share_uid):
                        return web.json_response(
                            {"ok": False, "error_code": "GM_SEAT_REQUIRES_OWNER", "error": t("webui.access_control.gm_seat_requires_host_login")},
                            status=403,
                        )
                    request["user_id"] = share_uid
                    return await handler(request)
                return web.json_response(
                    {"ok": False, "error": t("webui.access_control.unauthorized")},
                    status=401,
                )
        return await handler(request)

    async def _handle_bot_request(self, request, handler, bot_header: str):
        request[ACCESS_PASSWORD_CONFIGURED_KEY] = is_valid_access_password(
            normalize_access_password(self.state.get("access_token"))
        )
        configured_bot_token = str(self.state.get("bot_token") or "")
        global_authenticated = bool(
            configured_bot_token
            and hmac.compare_digest(bot_header, configured_bot_token)
        )
        plugin_host = request.app.get("plugin_host")
        plugin_identity = (
            plugin_host.authenticate_api_token(bot_header) if plugin_host else None
        )
        if not global_authenticated and not plugin_identity:
            return web.json_response(
                {"ok": False, "error": t("webui.access_control.bot_unauthorized")},
                status=401,
            )
        request["bot_authenticated"] = True
        if plugin_identity:
            request["plugin_authenticated"] = plugin_identity
        # Lets a long-lived stream re-check the bot credential it was opened
        # with (see bot_revocation).
        request[ACCESS_CONTROL_KEY] = self
        request[BOT_GRANT_KEY] = BotGrant(
            token_digest=token_digest(bot_header),
            via_global=global_authenticated,
            plugin_id=str((plugin_identity or {}).get("plugin_id") or ""),
        )
        if request.path.startswith("/api/bot/"):
            return await handler(request)
        game_key = self.bot_request_game_key(request)
        api = request.app.get("api")
        if not game_key:
            if request.path in _BOT_PUBLIC_ENDPOINTS:
                return await handler(request)
            return web.json_response(
                {"ok": False, "error": t("webui.access_control.bot_actor_invalid")},
                status=403,
            )
        detail = api.game_detail(game_key) if api else None
        if not detail:
            return web.json_response(
                {
                    "ok": False,
                    "error": t("webui.errors.game_not_found"), "error_code": "GAME_NOT_FOUND",
                    "code": "GAME_NOT_FOUND",
                },
                status=404,
            )
        actor = str(request.headers.get("X-Bot-Actor") or "").strip()
        if not actor or not api or not api.bot_actor_allowed(game_key, actor):
            return web.json_response(
                {
                    "ok": False,
                    "error": t("webui.access_control.bot_actor_invalid"),
                    "code": "BOT_ACTOR_INVALID", "error_code": "BOT_ACTOR_INVALID",
                },
                status=403,
            )
        if detail.get("player_access_open") is False and actor != detail.get(
            "gm_uid"
        ):
            return web.json_response(
                player_access_closed_body(),
                status=403,
            )
        surface = (
            api.bot_surface(game_key)
            if api is not None and hasattr(api, "bot_surface")
            else gameplay_contracts.BOT_SURFACE_NONE
        )
        if surface not in gameplay_contracts.BOT_SURFACES:
            return web.json_response(
                {
                    "ok": False,
                    "error_code": "BOT_SURFACE_UNSUPPORTED",
                    "error": t("webui.access_control.bot_permission_surface_invalid"),
                },
                status=403,
            )
        request["bot_surface"] = surface
        if surface == gameplay_contracts.BOT_SURFACE_NONE:
            return web.json_response(
                {
                    "ok": False,
                    "error_code": "BOT_SURFACE_DISABLED",
                    "error": t("webui.access_control.play_mode_no_bot"),
                },
                status=403,
            )
        if surface == gameplay_contracts.BOT_SURFACE_READ_ONLY:
            path_tail = request.path.rsplit("/", 1)[-1]
            if request.method != "GET" and path_tail not in _BOT_READ_ONLY_POST_TAILS:
                return web.json_response(
                    {
                        "ok": False,
                        "error_code": "BOT_READ_ONLY",
                        "error": t("webui.access_control.bot_binding_read_only"),
                    },
                    status=403,
                )
        request["user_id"] = actor
        request["bot_actor"] = actor
        return await handler(request)

    def access_password_marker(self) -> str:
        """The stored access password hash ('' when none is configured)."""
        return normalize_access_password(self.state.get("access_token"))

    def owner_grant(self, request: web.Request) -> OwnerGrant:
        """Snapshot the owner credential ``request`` was authenticated with."""
        return OwnerGrant(
            paired_device_id=str(request.get(PAIRED_DEVICE_ID_KEY, "") or ""),
            access_password_hash=self.access_password_marker(),
        )

    def owner_revocation(self, app: web.Application, grant: OwnerGrant) -> dict | None:
        """Why a stream opened under ``grant`` may no longer be served (None while it may).

        A paired device loses access only when its pairing is revoked (an
        access password change keeps pairings, except the first one, which
        revokes them all). A stream opened with the access password, or on a
        server without one, loses access when the stored password changes.
        """
        if grant.paired_device_id:
            devices = app.get(DEVICE_TOKENS_KEY)
            if devices is None or not devices.has(grant.paired_device_id):
                return {"error_code": "PAIRED_DEVICE_REVOKED", "error": t("webui.access_control.device_pairing_revoked")}
            return None
        if self.access_password_marker() != grant.access_password_hash:
            return {"error_code": "ACCESS_PASSWORD_CHANGED", "error": t("webui.access_control.access_password_changed")}
        return None

    def bot_revocation(self, app: web.Application, grant: BotGrant) -> dict | None:
        """Why a stream opened under bot ``grant`` may no longer be served (None while it may).

        The global Bot API token it matched is still the configured one, or
        the plugin whose API token it was still holds that token with HTTP
        access and has not been turned off (stricter than admission, see
        PluginHost.api_token_active). A plugin stream is not affected by global token rotation, nor
        the other way round.
        """
        if grant.via_global:
            configured = str(self.state.get("bot_token") or "")
            if configured and hmac.compare_digest(grant.token_digest, token_digest(configured)):
                return None
        if grant.plugin_id:
            plugin_host = app.get("plugin_host")
            if plugin_host is not None and plugin_host.api_token_active(
                grant.plugin_id, grant.token_digest,
            ):
                return None
            return {"error_code": "PLUGIN_TOKEN_REVOKED", "error": t("webui.access_control.plugin_token_revoked")}
        return {"error_code": "BOT_TOKEN_REVOKED", "error": t("webui.access_control.bot_token_rotated")}

    @staticmethod
    def is_public_ruleset_builder_request(request: web.Request) -> bool:
        parts = [part for part in request.path.split("/") if part]
        if len(parts) == 4 and parts[:2] == ["api", "rules"]:
            return request.method == "GET" and parts[3] in {
                "experience",
                "progression",
            }
        return bool(
            len(parts) == 5
            and parts[:2] == ["api", "rules"]
            and request.method == "POST"
            and (
                (
                    parts[3] == "builder"
                    and parts[4] in {"choices", "validate", "derive", "finalize", "roll-abilities"}
                )
                or (
                    parts[3] == "advancement"
                    and parts[4] in {"preview", "apply"}
                )
                or (parts[3] == "rest" and parts[4] == "resolve")
                or (
                    parts[3] == "workbench"
                    and parts[4] in {"plan", "evaluate", "commit", "sheet"}
                )
            )
        )

    @staticmethod
    def bot_request_game_key(request: web.Request) -> str:
        parts = [part for part in request.path.split("/") if part]
        if len(parts) >= 3 and parts[0] == "api" and parts[1] == "games":
            return parts[2]
        return ""

    def request_game_instance(self, request: web.Request):
        game_key = self.bot_request_game_key(request)
        if not game_key:
            return None
        api = request.app.get("api")
        subsystems = request.app.get("subsystems")
        if not api or not subsystems:
            return None
        return subsystems.registry.get(api._parse_key(game_key))

    def resolve_share_identity(
        self,
        request: web.Request,
        owner_authenticated: bool,
        access_password_configured: bool,
    ) -> tuple[str, web.Response | None]:
        """Resolve which seat a player-share request acts as.

        With an access password configured, a non-owner request is a seat
        only through that seat's token (``X-Seat-Token``); the public uid in
        ``?user=`` is never proof of identity.  Lobby endpoints of the join
        flow still work for a visitor without a seat, as the session's own
        uid.  The owner (P2P host delegation, preview) keeps ``?user=``.
        Without an access password there is no authentication boundary, so
        the legacy ``?user=`` identity remains as a fallback there.
        """

        # Keep the cookie session's own uid: routes that rebind or claim a
        # session must not confuse it with the seat a token acts as. A
        # binding revoked for this game (rotation, removal, reset) no longer
        # speaks for anyone here.
        session_uid = str(request.get("user_id", "") or "")
        request_game = self.bot_request_game_key(request)
        if (
            session_uid
            and request_game
            and canonical_game_key(request_game) in request.get("session_revoked_games", ())
        ):
            session_uid = ""
            request["user_id"] = ""
        request["session_user_id"] = session_uid
        kind = self.share_endpoint_kind(request)
        seat_token = str(request.headers.get(SEAT_TOKEN_HEADER) or "").strip()
        share_mode = bool(
            seat_token
            or request.query.get("user")
            or request.query.get("share", "") in {"1", "true", "yes"}
        )
        if not kind or not share_mode:
            return "", None
        token_uid = ""
        if seat_token:
            instance = self.request_game_instance(request)
            token_uid = (
                room_access.verify_seat_token(instance, seat_token) or ""
                if instance is not None else ""
            )
            # 带了座位令牌但验证失败（轮换/撤销）：一律 401 让客户端清掉过期
            # 令牌——房主会话也不例外，否则过期令牌会把玩家永远卡在预览态。
            if not token_uid and access_password_configured:
                return "", web.json_response(
                    {"ok": False, "error_code": "SEAT_TOKEN_INVALID", "error": t("webui.access_control.seat_credential_invalid")},
                    status=401,
                )
        query_uid = str(request.query.get("user") or "").strip()
        if token_uid:
            request["seat_token_uid"] = token_uid
        if owner_authenticated:
            # 有效座位令牌是身份的权威来源：即便 URL 同时带了 ?user=（可能是
            # 陈旧分享页残留的别的座位），也以令牌对应的座位行动，绝不静默
            # 以别的座位写入。无令牌时保留 ?user=（房主预览 / P2P 委派）。
            return token_uid or query_uid or session_uid, None
        if not access_password_configured:
            return token_uid or query_uid or session_uid, None
        if token_uid:
            return token_uid, None
        if kind == "lobby":
            # A session bound to a seat speaks for it only until that seat has
            # a credential; after that only the token does (rotation must cut a
            # device off).  Such a session is then just an anonymous visitor.
            if not session_uid or self.session_seat_has_credential(request, session_uid):
                request["share_anonymous"] = True
                return "", None
            return session_uid, None
        return "", web.json_response(
            {"ok": False, "error_code": "SEAT_TOKEN_REQUIRED", "error": t("webui.access_control.seat_credential_required")},
            status=401,
        )

    def session_seat_has_credential(self, request: web.Request, session_uid: str) -> bool:
        if not session_uid:
            return False
        instance = self.request_game_instance(request)
        if instance is None or session_uid not in (getattr(instance, "players", {}) or {}):
            return False
        try:
            return room_access.has_seat_token(instance, session_uid)
        except Exception:
            return True  # Unreadable credential state: fail closed.

    def share_uid_is_gm_seat(self, request: web.Request, share_uid: str) -> bool:
        """A non-owner share request may never act as the table's GM seat."""

        if not share_uid:
            return False
        instance = self.request_game_instance(request)
        gm_uid = str(getattr(instance, "gm_uid", "") or "") if instance is not None else ""
        return bool(gm_uid) and share_uid == gm_uid

    @staticmethod
    def requires_room_token(
        share_active: bool,
        owner_authenticated: bool,
        path: str,
    ) -> bool:
        if owner_authenticated or not share_active:
            return False
        parts = [part for part in path.split("/") if part]
        if len(parts) < 4 or parts[3] == "verify-room-password":
            return False
        return True

    @staticmethod
    def request_room_token_ok(instance, request: web.Request) -> bool:
        token = str(request.headers.get(ROOM_TOKEN_HEADER) or "").strip()
        return room_access.verify_room_token(instance, token)

    @staticmethod
    def share_endpoint_kind(request: web.Request) -> str:
        """Classify a game endpoint reachable from a player share link.

        ``"lobby"``: needed by a visitor before holding a seat (game detail,
        join-time character data, creating/rejoining a seat, claiming a seat
        token for an already bound session).  ``"seat"``: acts as a seat.
        ``""``: not reachable from a share link.
        """

        parts = [part for part in request.path.split("/") if part]
        if len(parts) < 3 or parts[0] != "api" or parts[1] != "games":
            return ""
        if len(parts) == 3 and request.method == "GET":
            return "lobby"
        if len(parts) < 4:
            return ""
        tail = parts[3]
        if tail == "investigation":
            if request.method == "GET" and len(parts) == 4:
                return "seat"
            if request.method == "POST" and (
                (len(parts) == 5 and parts[4] in {"notes", "hypotheses", "share"})
                or (len(parts) == 6 and parts[4] == "share" and parts[5] == "preview")
            ):
                return "seat"
            return ""
        if tail == "perception":
            if request.method == "GET" and len(parts) == 4:
                return "seat"
            if request.method == "POST" and len(parts) == 5 and parts[4] == "readable-mode":
                return "seat"
            return ""
        if tail == "party-splits":
            if request.method == "GET" and len(parts) == 4:
                return "seat"
            if request.method == "POST" and len(parts) == 5 and parts[4] == "messages":
                return "seat"
            return ""
        if tail == "puzzles":
            if request.method == "GET" and len(parts) == 4:
                return "seat"
            if request.method == "POST" and len(parts) == 6 and parts[5] == "attempt":
                return "seat"
            return ""
        if tail == "epilogue":
            return "seat" if request.method == "GET" and len(parts) == 4 else ""
        if tail == "coc7":
            if request.method == "GET" and len(parts) == 5 and parts[4] == "status":
                return "seat"
            if request.method == "GET" and len(parts) == 6 and parts[4] == "carryover":
                return "seat"
            if request.method == "POST" and len(parts) == 5 and parts[4] in {"combined-roll", "contacts", "encounter"}:
                return "seat"
            return ""
        if tail == "gameplay-view":
            return "seat" if request.method == "GET" and len(parts) == 4 else ""
        if tail == "gameplay-actions":
            return "seat" if request.method == "POST" and len(parts) == 5 else ""
        if tail == "gameplay-slots":
            return "seat" if request.method == "GET" and len(parts) == 5 else ""
        if tail == "plugins":
            # Game-scoped player rulebooks only, never global plugin/admin API.
            return "seat" if (
                request.method == "GET"
                and len(parts) in {6, 7}
                and parts[5] == "rulebooks"
            ) else ""
        if tail == "recovery":
            if request.method == "GET" and len(parts) == 4:
                return "seat"
            if request.method == "POST" and len(parts) == 5 and parts[4] in {"request", "claim"}:
                return "seat"
            return ""
        if request.method == "GET" and tail in _LOBBY_GET_TAILS and len(parts) == 4:
            return "lobby"
        if request.method == "POST" and tail in _LOBBY_POST_TAILS and len(parts) == 4:
            return "lobby"
        if (
            request.method == "POST"
            and tail == "seat-token"
            and len(parts) == 5
            and parts[4] == "claim"
        ):
            return "lobby"
        if tail == "profile" and (
            (request.method == "GET" and len(parts) == 4)
            or (request.method == "POST" and len(parts) == 5 and parts[4] == "actions")
        ):
            return "seat"
        if tail in {"ai-seats", "check-modes"} and request.method in {"GET", "PUT", "POST"}:
            return "seat"
        if (
            request.method == "POST" and tail == "checks" and len(parts) == 7
            and parts[5] == "push" and parts[6] in {"request", "offer", "reject", "confirm", "decline"}
        ):
            return "seat"
        if request.method == "GET" and tail in {
            "adventure",
            "characters",
            "character-cards",
            "log",
            "private-log",
            "table-talk",
            "speech",
            "multiplayer",
            "sse",
            "map",
            "tactical-scenes",
            "tactical-scene",
            "player-context",
            "available-actions",
            "views",
            "avatars",
            "scene-image",
            "map-background-asset",
            "generated-images",
            "roll-requests",
            "sheet-proposals",
        }:
            return "seat"
        if (
            request.method == "GET"
            and tail == "travel"
            and len(parts) == 5
            and parts[4] == "options"
        ):
            return "seat"
        if (
            request.method == "GET"
            and tail == "character"
            and (
                (len(parts) == 6 and parts[5] == "spells")
                or (len(parts) == 7 and parts[5] in {"rest", "ritual"} and parts[6] == "options")
            )
        ):
            return "seat"
        if request.method == "POST" and tail in {
            "players",
            "action",
            "say",
            "speech",
            "kp-question",
            "kp-negotiate",
            "intents",
            "decisions",
            "sse-ticket",
            "avatars",
            "scene-image",
            "generated-images",
            "character",
            "roll-requests",
        }:
            return "seat"
        if (
            request.method == "POST"
            and tail == "travel"
            and len(parts) == 5
            and parts[4] == "request"
        ):
            return "seat"
        if (
            request.method == "POST"
            and tail == "combat"
            and len(parts) == 5
            and parts[4] == "action"
        ):
            return "seat"
        if (
            request.method == "POST"
            and tail == "payments"
            and (len(parts) == 4 or (len(parts) == 5 and bool(parts[4])))
        ):
            return "seat"
        if (
            request.method == "GET"
            and tail == "run-story"
            and (len(parts) == 4 or (len(parts) == 5 and parts[4] == "export"))
        ):
            return "seat"
        if (
            request.method == "POST"
            and tail == "checks"
            and len(parts) >= 6
            and parts[5] in {"luck", "reveal"}
        ):
            return "seat"
        if (
            request.method == "PATCH"
            and tail == "tactical-scenes"
            and len(parts) == 8
            and parts[5] == "placeables"
            and parts[6] == "tokens"
            and bool(parts[7])
        ):
            return "seat"
        if request.method in {"PUT", "PATCH"} and tail == "character":
            return "seat"
        return ""

    def player_access_is_closed(self, request: web.Request) -> bool:
        parts = [part for part in request.path.split("/") if part]
        if len(parts) < 3 or parts[0] != "api" or parts[1] != "games":
            return False
        api = request.app.get("api")
        subsystems = request.app.get("subsystems")
        if not api or not subsystems:
            return False
        try:
            instance = subsystems.registry.get(api._parse_key(parts[2]))
        except Exception:
            return False
        return bool(instance and not room_access.player_access_open(instance))


#: The access control that authenticated the request, for re-checking the
#: owner credential of a long-lived stream.
ACCESS_CONTROL_KEY = web.RequestKey("access_control", WebAccessControl)

#: The bot credential a bot request was authenticated with, for re-checking a
#: long-lived bot stream.
BOT_GRANT_KEY = web.RequestKey("bot_grant", BotGrant)

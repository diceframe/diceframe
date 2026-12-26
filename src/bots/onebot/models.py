"""Data models for OneBot v11 & v12 transport and normalized chat events."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

DEFAULT_REVERSE_WS_PATH = "/onebot/ws"


@dataclass(frozen=True)
class BotIdentity:
    """Platform-scoped bot identity used by OneBot v11/v12 actions."""

    platform: str = "qq"
    user_id: str = ""


@dataclass(frozen=True)
class InboundEvent:
    """Normalized inbound event parsed from either OneBot v11 or OneBot v12."""

    protocol: str
    kind: str
    detail_type: str = ""
    self_id: str = ""
    platform: str = "qq"
    user_id: str = ""
    group_id: str = ""
    message_id: str = ""
    text: str = ""
    mentioned_self: bool = False
    mentioned_user_ids: tuple[str, ...] = ()
    segments: tuple[dict[str, Any], ...] = ()
    impl: str = ""
    raw: dict[str, Any] | None = None


@dataclass(frozen=True)
class OneBotTransportConfig:
    """Configuration shared across OneBot v11/v12 forward and reverse WS transports."""

    host: str = "127.0.0.1"
    port: int = 3001
    token: str = ""
    protocol: str = "auto"  # "auto" | "onebot11" | "onebot12"
    connection_mode: str = "forward_ws"  # "forward_ws" | "reverse_ws"
    ws_url: str = ""
    reverse_ws_path: str = DEFAULT_REVERSE_WS_PATH
    heartbeat_sec: float = 30.0
    reconnect_delay_sec: float = 5.0
    action_timeout_sec: float = 15.0

    @property
    def resolved_ws_url(self) -> str:
        explicit = str(self.ws_url or "").strip()
        if explicit:
            return explicit
        return f"ws://{self.host}:{self.port}"

    def normalized_protocol(self) -> str:
        value = str(self.protocol or "auto").strip().lower()
        if value in {"onebot11", "v11", "11"}:
            return "onebot11"
        if value in {"onebot12", "v12", "12"}:
            return "onebot12"
        return "auto"

    def normalized_connection_mode(self) -> str:
        value = str(self.connection_mode or "forward_ws").strip().lower()
        if value in {"reverse_ws", "reverse", "ws_reverse", "server"}:
            return "reverse_ws"
        return "forward_ws"

    def normalized_reverse_paths(self) -> tuple[str, ...]:
        raw = str(self.reverse_ws_path or DEFAULT_REVERSE_WS_PATH).strip() or DEFAULT_REVERSE_WS_PATH
        if not raw.startswith("/"):
            raw = "/" + raw
        if raw != "/" and raw.endswith("/"):
            raw = raw.rstrip("/")
        if raw == DEFAULT_REVERSE_WS_PATH:
            return (DEFAULT_REVERSE_WS_PATH, "/", "/onebot/v11/ws", "/onebot/v12/ws")
        return (raw,)

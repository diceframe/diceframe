"""群聊 Bot 环境变量配置（支持 NapCat / SnowCatQQ / SnowLuma / Lagrange 等 OneBot v11/v12）。"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from src.bots.onebot.models import DEFAULT_REVERSE_WS_PATH, OneBotTransportConfig


@dataclass(frozen=True)
class QQBotConfig:
    napcat_host: str
    napcat_port: int
    napcat_token: str
    heartbeat_sec: float
    reconnect_delay_sec: float
    action_timeout_sec: float
    reply_delay_min_sec: float
    reply_delay_max_sec: float
    command_dedup_window_sec: float
    card_cache_max_age_hours: float
    card_cache_max_files: int
    card_cache_cleanup_interval_sec: float
    web_sync_interval_sec: float
    link_reminder_enabled: bool
    ai_character_creation_enabled: bool
    connection_id: str
    show_dropped_logs: bool
    group_list_mode: str
    group_list: tuple[str, ...]
    private_list_mode: str
    private_list: tuple[str, ...]
    blocked_users: tuple[str, ...]
    block_official_bots: bool
    advance_allowed_users: tuple[str, ...]
    trpg_api_base: str
    bot_token: str
    data_path: Path
    parent_pid: int
    generation_file: Path
    host_generation: str
    protocol: str = "auto"
    connection_mode: str = "forward_ws"
    ws_url_override: str = ""
    reverse_ws_path: str = DEFAULT_REVERSE_WS_PATH
    sync_mode: str = "auto"

    @property
    def ws_url(self) -> str:
        explicit = str(self.ws_url_override or "").strip()
        if explicit:
            return explicit
        return f"ws://{self.napcat_host}:{self.napcat_port}"

    def to_onebot_config(self) -> OneBotTransportConfig:
        return OneBotTransportConfig(
            host=self.napcat_host,
            port=self.napcat_port,
            token=self.napcat_token,
            protocol=self.protocol,
            connection_mode=self.connection_mode,
            ws_url=self.ws_url_override,
            reverse_ws_path=self.reverse_ws_path,
            heartbeat_sec=self.heartbeat_sec,
            reconnect_delay_sec=self.reconnect_delay_sec,
            action_timeout_sec=self.action_timeout_sec,
        )

    @classmethod
    def from_env(cls) -> "QQBotConfig":
        root = Path(__file__).resolve().parents[3]
        plugin_data_dir = Path(os.getenv("DICEFRAME_PLUGIN_DATA_DIR", str(root / "data" / "bot")))
        return cls(
            napcat_host=_env_str("NAPCAT_HOST", "ONEBOT_HOST", default="127.0.0.1"),
            napcat_port=int(_env_str("NAPCAT_PORT", "ONEBOT_PORT", default="3001")),
            napcat_token=_env_str("NAPCAT_TOKEN", "ONEBOT_TOKEN", default=""),
            heartbeat_sec=float(os.getenv("NAPCAT_HEARTBEAT_SEC", "30")),
            reconnect_delay_sec=float(os.getenv("NAPCAT_RECONNECT_DELAY_SEC", "5")),
            action_timeout_sec=float(os.getenv("NAPCAT_ACTION_TIMEOUT_SEC", "15")),
            reply_delay_min_sec=float(os.getenv("NAPCAT_REPLY_DELAY_MIN_SEC", "0.8")),
            reply_delay_max_sec=float(os.getenv("NAPCAT_REPLY_DELAY_MAX_SEC", "2.4")),
            command_dedup_window_sec=float(os.getenv("NAPCAT_COMMAND_DEDUP_WINDOW_SEC", "6")),
            card_cache_max_age_hours=float(os.getenv("NAPCAT_CARD_CACHE_MAX_AGE_HOURS", "24")),
            card_cache_max_files=int(os.getenv("NAPCAT_CARD_CACHE_MAX_FILES", "200")),
            card_cache_cleanup_interval_sec=float(os.getenv("NAPCAT_CARD_CACHE_CLEANUP_INTERVAL_SEC", "3600")),
            web_sync_interval_sec=float(os.getenv("NAPCAT_WEB_SYNC_INTERVAL_SEC", "5")),
            link_reminder_enabled=_env_bool("NAPCAT_LINK_REMINDER_ENABLED", True),
            ai_character_creation_enabled=_env_bool("NAPCAT_AI_CHARACTER_CREATION_ENABLED", True),
            connection_id=os.getenv("NAPCAT_CONNECTION_ID", "").strip(),
            show_dropped_logs=_env_bool("NAPCAT_SHOW_DROPPED_LOGS", False),
            group_list_mode=_list_mode(os.getenv("NAPCAT_GROUP_LIST_MODE", "whitelist")),
            group_list=_env_list("NAPCAT_GROUP_LIST"),
            private_list_mode=_list_mode(os.getenv("NAPCAT_PRIVATE_LIST_MODE", "whitelist")),
            private_list=_env_list("NAPCAT_PRIVATE_LIST"),
            blocked_users=_env_list("NAPCAT_BLOCKED_USERS"),
            block_official_bots=_env_bool("NAPCAT_BLOCK_OFFICIAL_BOTS", True),
            advance_allowed_users=_env_list("NAPCAT_ADVANCE_ALLOWED_USERS"),
            trpg_api_base=os.getenv("TRPG_API_BASE", "http://127.0.0.1:9876").rstrip("/"),
            bot_token=os.getenv("TRPG_BOT_TOKEN", ""),
            data_path=Path(os.getenv(
                "TRPG_BOT_DATA",
                str(Path(os.getenv("DICEFRAME_PLUGIN_DATA_DIR", str(root / "data" / "bot"))) / "sessions.json"),
            )),
            parent_pid=int(os.getenv("TRPG_PARENT_PID", "0") or "0"),
            generation_file=plugin_data_dir / ".host-generation",
            host_generation=_read_generation_file(plugin_data_dir / ".host-generation"),
            protocol=_protocol_mode(_env_str("NAPCAT_PROTOCOL", "ONEBOT_PROTOCOL", default="auto")),
            connection_mode=_connection_mode(_env_str("NAPCAT_CONNECTION_MODE", "ONEBOT_CONNECTION_MODE", default="forward_ws")),
            ws_url_override=_env_str("NAPCAT_WS_URL", "ONEBOT_WS_URL", default="").strip(),
            reverse_ws_path=_env_str("NAPCAT_REVERSE_WS_PATH", "ONEBOT_REVERSE_WS_PATH", default=DEFAULT_REVERSE_WS_PATH).strip() or DEFAULT_REVERSE_WS_PATH,
            sync_mode=_sync_mode(_env_str("NAPCAT_SYNC_MODE", "TRPG_BOT_SYNC_MODE", default="auto")),
        )

    def validate(self) -> None:
        if not self.bot_token:
            raise ValueError("缺少 TRPG_BOT_TOKEN，Bot 不会以未鉴权模式启动")
        if not 1 <= self.napcat_port <= 65535:
            raise ValueError("NAPCAT_PORT 必须在 1 到 65535 之间")
        if self.ws_url_override and not self.ws_url_override.startswith(("ws://", "wss://")):
            raise ValueError("WebSocket URL 必须以 ws:// 或 wss:// 开头")
        for value, name in (
            (self.heartbeat_sec, "心跳间隔"),
            (self.reconnect_delay_sec, "重连等待"),
            (self.action_timeout_sec, "动作超时"),
            (self.command_dedup_window_sec, "命令去重窗口"),
        ):
            if value <= 0:
                raise ValueError(f"{name}必须大于 0")
        if self.reply_delay_min_sec < 0 or self.reply_delay_max_sec < 0:
            raise ValueError("回复随机延迟不能小于 0")
        if self.reply_delay_max_sec < self.reply_delay_min_sec:
            raise ValueError("回复随机延迟上限不能小于下限")
        if self.card_cache_max_age_hours < 0:
            raise ValueError("卡片缓存保留时长不能小于 0")
        if self.card_cache_max_files < 0:
            raise ValueError("卡片缓存最多保留张数不能小于 0")
        if self.card_cache_cleanup_interval_sec < 0:
            raise ValueError("卡片缓存定时清理间隔不能小于 0")


def _env_str(*names: str, default: str = "") -> str:
    for name in names:
        value = os.getenv(name)
        if value is not None and value != "":
            return value
    return default


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    return default if value is None else value.strip().lower() in {"1", "true", "yes", "on"}


def _env_list(name: str) -> tuple[str, ...]:
    raw = os.getenv(name, "[]")
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        value = raw.replace(",", "\n").splitlines()
    if not isinstance(value, list):
        value = []
    return tuple(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))


def _list_mode(value: str) -> str:
    return "blacklist" if str(value).lower() == "blacklist" else "whitelist"


def _protocol_mode(value: str) -> str:
    lowered = str(value or "auto").strip().lower()
    if lowered in {"onebot11", "v11", "11"}:
        return "onebot11"
    if lowered in {"onebot12", "v12", "12"}:
        return "onebot12"
    return "auto"


def _connection_mode(value: str) -> str:
    lowered = str(value or "forward_ws").strip().lower()
    return "reverse_ws" if lowered in {"reverse_ws", "reverse", "ws_reverse", "server"} else "forward_ws"


def _sync_mode(value: str) -> str:
    lowered = str(value or "auto").strip().lower()
    return lowered if lowered in {"auto", "sse", "poll"} else "auto"


def _read_generation_file(path: Path) -> str:
    """读取宿主世代文件；缺失/不可读返回空串。

    空串表示旧主程序不写世代文件，插件回退到纯 PID 父进程监控（兼容行为）。
    """
    try:
        return path.read_text(encoding="ascii").strip()
    except Exception:
        return ""

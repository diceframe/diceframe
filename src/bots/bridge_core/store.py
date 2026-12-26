"""Platform-neutral session mapping and deduplication store."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any


class JsonBridgeStore:
    def __init__(self, path: Path, recent_limit: int = 500) -> None:
        self.path = path
        self.recent_limit = recent_limit
        self._lock = asyncio.Lock()
        self.groups: dict[str, dict[str, Any]] = {}
        self.players: dict[str, dict[str, str]] = {}
        self.recent_message_ids: list[str] = []
        self.recent_command_signatures: dict[str, float] = {}
        self._binding_listeners: list[Callable[[], None]] = []

    def add_binding_listener(self, listener: Callable[[], None]) -> None:
        if listener not in self._binding_listeners:
            self._binding_listeners.append(listener)

    def remove_binding_listener(self, listener: Callable[[], None]) -> None:
        self._binding_listeners = [cb for cb in self._binding_listeners if cb != listener]

    def _notify_binding_listeners(self) -> None:
        for listener in list(self._binding_listeners):
            try:
                listener()
            except Exception:
                continue

    async def load(self) -> None:
        if not self.path.exists():
            return
        async with self._lock:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError):
                return
            self.groups = data.get("groups", {}) if isinstance(data.get("groups"), dict) else {}
            self.players = data.get("players", {}) if isinstance(data.get("players"), dict) else {}
            recent = data.get("recent_message_ids", [])
            self.recent_message_ids = [str(item) for item in recent[-self.recent_limit:]] if isinstance(recent, list) else []
            recent_commands = data.get("recent_command_signatures", data.get("recent_commands", {}))
            if isinstance(recent_commands, dict):
                self.recent_command_signatures = {
                    str(key): float(value)
                    for key, value in recent_commands.items()
                    if isinstance(value, (int, float))
                }

    async def bind_group(
        self,
        stream_id: str,
        game_key: str,
        gm_platform_id: str,
        gm_uid: str,
        roster: list[dict[str, Any]] | None = None,
        language: str = "zh-CN",
        bot_surface: str = "full",
    ) -> None:
        async with self._lock:
            stream_key = str(stream_id)
            prefix = f"{stream_key}:"
            self.players = {
                key: value
                for key, value in self.players.items()
                if not key.startswith(prefix) or value.get("game_key") == game_key
            }
            self.groups[stream_key] = {
                "game_key": game_key,
                "gm_platform_id": str(gm_platform_id),
                "gm_uid": gm_uid,
                "roster": roster or [],
                "language": str(language or "zh-CN"),
                "bot_surface": str(bot_surface or "none"),
                "binding_version": uuid.uuid4().hex,
            }
            self.players[self.player_key(stream_id, gm_platform_id)] = {
                "game_key": game_key,
                "user_id": gm_uid,
            }
            self._persist_locked()
        self._notify_binding_listeners()

    async def unbind_group(self, stream_id: str) -> None:
        async with self._lock:
            group = self.groups.pop(str(stream_id), None)
            game_key = str((group or {}).get("game_key") or "")
            if game_key:
                prefix = str(stream_id) + ":"
                self.players = {
                    key: value
                    for key, value in self.players.items()
                    if not key.startswith(prefix) or value.get("game_key") != game_key
                }
            self._persist_locked()
        self._notify_binding_listeners()

    def group(self, stream_id: str) -> dict[str, Any] | None:
        return self.groups.get(str(stream_id))

    async def update_group_roster(self, stream_id: str, roster: list[dict[str, Any]]) -> None:
        async with self._lock:
            group = self.groups.get(str(stream_id))
            if not group:
                return
            group["roster"] = roster
            self._persist_locked()

    async def update_roster(self, stream_id: str, roster: list[dict[str, Any]]) -> None:
        await self.update_group_roster(stream_id, roster)

    def group_sync_cursor(self, stream_id: str) -> str:
        group = self.groups.get(str(stream_id))
        return str((group or {}).get("sse_cursor") or "")

    async def set_group_sync_cursor(
        self,
        stream_id: str,
        cursor: str,
        *,
        expected_version: str | None = None,
    ) -> None:
        clean = str(cursor or "").strip()
        async with self._lock:
            group = self.groups.get(str(stream_id))
            if not group:
                return
            if expected_version is not None and str(group.get("binding_version") or "") != expected_version:
                return
            if group.get("sse_cursor") == clean:
                return
            group["sse_cursor"] = clean
            self._persist_locked()

    def player(self, stream_id: str, platform_user_id: str) -> dict[str, str] | None:
        return self.players.get(self.player_key(stream_id, platform_user_id))

    def bindings_for_platform(self, platform_user_id: str) -> list[tuple[str, dict[str, str]]]:
        suffix = f":{platform_user_id}"
        return [(key[:-len(suffix)], value) for key, value in self.players.items() if key.endswith(suffix)]

    async def bind_player(self, stream_id: str, platform_user_id: str, user_id: str) -> bool:
        async with self._lock:
            group = self.groups.get(str(stream_id))
            if not group:
                return False
            game_key = str(group["game_key"])
            for key, mapping in self.players.items():
                if key != self.player_key(stream_id, platform_user_id) and mapping.get("game_key") == game_key and mapping.get("user_id") == user_id:
                    return False
            self.players[self.player_key(stream_id, platform_user_id)] = {
                "game_key": game_key,
                "user_id": user_id,
            }
            self._persist_locked()
            return True

    async def remember_message(self, message_id: str) -> bool:
        message_id = str(message_id or "").strip()
        if not message_id:
            return True
        async with self._lock:
            if message_id in self.recent_message_ids:
                return False
            self.recent_message_ids.append(message_id)
            self.recent_message_ids = self.recent_message_ids[-self.recent_limit:]
            self._persist_locked()
            return True

    async def remember_command(self, signature: str, window_sec: float) -> bool:
        signature = str(signature or "").strip()
        if not signature or window_sec <= 0:
            return True
        now = time.time()
        cutoff = now - window_sec
        async with self._lock:
            self.recent_command_signatures = {
                key: ts for key, ts in self.recent_command_signatures.items() if ts >= cutoff
            }
            if signature in self.recent_command_signatures:
                return False
            self.recent_command_signatures[signature] = now
            if len(self.recent_command_signatures) > self.recent_limit:
                newest = sorted(self.recent_command_signatures.items(), key=lambda item: item[1])[-self.recent_limit:]
                self.recent_command_signatures = dict(newest)
            self._persist_locked()
            return True

    @staticmethod
    def player_key(stream_id: str, platform_user_id: str) -> str:
        return f"{stream_id}:{platform_user_id}"

    def _persist_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(self.path.suffix + ".tmp")
        data: dict[str, Any] = {
            "groups": self.groups,
            "players": self.players,
            "recent_message_ids": self.recent_message_ids,
            "recent_command_signatures": self.recent_command_signatures,
        }
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.path)

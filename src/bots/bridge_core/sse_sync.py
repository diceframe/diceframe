"""Platform-neutral real-time SSE synchronization coordinator with polling fallback."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from src.bots.bridge_core.errors import DiceFrameHTTPError

_TRIGGER_EVENT_TYPES = frozenset({
    "baseline",
    "narration",
    "state",
    "rollback",
    "public_actions",
    "players",
    "refresh",
    "private",
    "private_reset",
    "run_story_changed",
    "manual_roll_requests_changed",
    "table_speech_changed",
    "table_talk_changed",
    "check_revealed",
})

_TERMINAL_REVOCATION_CODES = frozenset({
    "GAME_NOT_FOUND",
    "BOT_ACTOR_INVALID",
})


@dataclass(frozen=True)
class SseSyncConfig:
    """Configuration for real-time SSE sync and safety-net polling."""

    mode: str = "auto"  # "auto" | "sse" | "poll"
    poll_interval_sec: float = 5.0
    sse_safety_poll_interval_sec: float = 30.0
    reconnect_base_sec: float = 1.0
    reconnect_max_sec: float = 30.0
    reconcile_interval_sec: float = 1.5

    def normalized_mode(self) -> str:
        value = str(self.mode or "auto").strip().lower()
        return value if value in {"auto", "sse", "poll"} else "auto"


class BridgeSyncCoordinator:
    """Manage per-stream live SSE subscriptions with automatic polling fallback.

    Adapters pass a ``sync_stream(stream_id)`` callback that fetches and delivers
    any new updates for that bound chat stream. When SSE is enabled and connected,
    events trigger immediate single-flight syncs; when SSE is unavailable or
    reconnecting, the coordinator degrades smoothly to periodic polling.
    """

    def __init__(
        self,
        api: Any,
        store: Any,
        *,
        sync_stream: Callable[[str], Awaitable[None]],
        on_revoked: Callable[[str, str, str, dict[str, Any]], Awaitable[None]] | None = None,
        config: SseSyncConfig | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.api = api
        self.store = store
        self._sync_stream = sync_stream
        self._on_revoked = on_revoked
        self.config = config or SseSyncConfig()
        self.logger = logger or logging.getLogger("trpg.bridge.sse_sync")

        self._stop_event = asyncio.Event()
        self._wake_event = asyncio.Event()
        self._workers: dict[str, tuple[tuple[str, str, str], asyncio.Task[None]]] = {}
        self._connected: set[str] = set()
        self._cursors: dict[str, str] = {}
        self._sync_tasks: dict[str, tuple[tuple[str, str, str], asyncio.Task[None]]] = {}
        self._sync_dirty: set[str] = set()
        self._last_sync_at: dict[str, float] = {}
        add_listener = getattr(self.store, "add_binding_listener", None)
        if callable(add_listener):
            add_listener(self.notify_bindings_changed)

    def connected_streams(self) -> set[str]:
        return set(self._connected)

    def cursor_for(self, stream_id: str) -> str:
        return self._cursors.get(str(stream_id), "")

    def notify_bindings_changed(self) -> None:
        """Immediately cancel stale workers/sync tasks and wake reconciliation."""
        self._invalidate_changed_bindings()
        self._wake_event.set()

    def request_sync(
        self,
        stream_id: str,
        *,
        expected_binding: tuple[str, str, str] | None = None,
    ) -> None:
        """Schedule a coalesced single-flight sync bound to the current binding version."""
        key = str(stream_id)
        current = self._binding_tuple(self._groups().get(key))
        if current is None:
            self._cancel_sync_task(key)
            return
        if expected_binding is not None and current != expected_binding:
            return
        existing = self._sync_tasks.get(key)
        if existing is not None:
            existing_binding, existing_task = existing
            if not existing_task.done():
                if existing_binding == current:
                    self._sync_dirty.add(key)
                    return
                self._cancel_sync_task(key)
            else:
                self._sync_tasks.pop(key, None)
        task = asyncio.create_task(self._run_coalesced_sync(key, current))
        self._sync_tasks[key] = (current, task)

    async def run(self) -> None:
        """Run worker reconciliation and fallback polling until stopped."""
        self._stop_event.clear()
        mode = self.config.normalized_mode()
        poll_interval = max(0.05, float(self.config.poll_interval_sec or 5.0))
        safety_interval = max(0.0, float(self.config.sse_safety_poll_interval_sec or 0.0))
        reconcile_interval = max(0.05, float(self.config.reconcile_interval_sec or 1.5))

        try:
            while not self._stop_event.is_set():
                self._wake_event.clear()
                self._reconcile_workers()
                now = time.monotonic()
                for stream_id, group in list(self._groups().items()):
                    if not self._binding_tuple(group):
                        continue
                    is_connected = stream_id in self._connected
                    last_sync = self._last_sync_at.get(stream_id, 0.0)
                    if mode == "poll" or not is_connected:
                        if last_sync == 0.0 or (now - last_sync) >= poll_interval:
                            self.request_sync(stream_id)
                    elif mode == "auto" and safety_interval > 0 and (now - last_sync) >= safety_interval:
                        self.request_sync(stream_id)

                wait_sec = min(reconcile_interval, poll_interval)
                stop_wait = asyncio.create_task(self._stop_event.wait())
                wake_wait = asyncio.create_task(self._wake_event.wait())
                try:
                    await asyncio.wait(
                        {stop_wait, wake_wait},
                        timeout=wait_sec,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                finally:
                    for waiter in (stop_wait, wake_wait):
                        if not waiter.done():
                            waiter.cancel()
                            with contextlib.suppress(asyncio.CancelledError):
                                await waiter
        finally:
            await self._shutdown_tasks()

    async def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        await self._shutdown_tasks()

    def _groups(self) -> dict[str, dict[str, Any]]:
        groups = getattr(self.store, "groups", None)
        return groups if isinstance(groups, dict) else {}

    @staticmethod
    def _binding_tuple(group: Any) -> tuple[str, str, str] | None:
        if not isinstance(group, dict):
            return None
        game_key = str(group.get("game_key") or "").strip()
        gm_uid = str(group.get("gm_uid") or "").strip()
        if not game_key or not gm_uid:
            return None
        version = str(group.get("binding_version") or "").strip()
        return (game_key, gm_uid, version)

    def _sse_supported(self) -> bool:
        return (
            self.config.normalized_mode() in {"auto", "sse"}
            and callable(getattr(self.api, "iter_game_sse", None))
        )

    def _invalidate_changed_bindings(self) -> None:
        groups = self._groups()
        active_bindings: dict[str, tuple[str, str, str]] = {}
        for stream_id, group in list(groups.items()):
            binding = self._binding_tuple(group)
            if binding is not None:
                active_bindings[str(stream_id)] = binding

        for stream_id in list(self._workers):
            binding, _ = self._workers[stream_id]
            desired = active_bindings.get(stream_id)
            if desired is None or desired != binding:
                self._cancel_worker(stream_id)
                self._cursors.pop(stream_id, None)
                self._last_sync_at.pop(stream_id, None)

        for stream_id in list(self._sync_tasks):
            binding, _ = self._sync_tasks[stream_id]
            desired = active_bindings.get(stream_id)
            if desired is None or desired != binding:
                self._cancel_sync_task(stream_id)
                self._last_sync_at.pop(stream_id, None)

    def _reconcile_workers(self) -> None:
        self._invalidate_changed_bindings()
        groups = self._groups()
        if not self._sse_supported():
            for stream_id in list(self._workers):
                self._cancel_worker(stream_id)
            return

        active_bindings: dict[str, tuple[str, str, str]] = {}
        for stream_id, group in list(groups.items()):
            binding = self._binding_tuple(group)
            if binding is not None:
                active_bindings[str(stream_id)] = binding

        for stream_id in list(self._workers):
            binding, task = self._workers[stream_id]
            desired = active_bindings.get(stream_id)
            if desired is None or desired != binding or task.done():
                self._cancel_worker(stream_id)
                if desired != binding:
                    self._cursors.pop(stream_id, None)
                    self._last_sync_at.pop(stream_id, None)

        for stream_id, binding in active_bindings.items():
            if stream_id in self._workers:
                continue
            if stream_id not in self._cursors:
                cursor_getter = getattr(self.store, "group_sync_cursor", None)
                if callable(cursor_getter):
                    saved_cursor = str(cursor_getter(stream_id) or "")
                    if saved_cursor:
                        self._cursors[stream_id] = saved_cursor
            task = asyncio.create_task(self._sse_worker(stream_id, binding))
            self._workers[stream_id] = (binding, task)

    def _cancel_worker(self, stream_id: str) -> None:
        entry = self._workers.pop(stream_id, None)
        self._connected.discard(stream_id)
        if entry is not None:
            _, task = entry
            if not task.done():
                task.cancel()

    def _cancel_sync_task(self, stream_id: str) -> None:
        entry = self._sync_tasks.pop(stream_id, None)
        self._sync_dirty.discard(stream_id)
        if entry is not None:
            _, task = entry
            if not task.done():
                task.cancel()

    async def _sse_worker(self, stream_id: str, binding: tuple[str, str, str]) -> None:
        game_key, gm_uid, version = binding
        backoff = max(0.05, float(self.config.reconnect_base_sec or 1.0))
        max_backoff = max(backoff, float(self.config.reconnect_max_sec or 30.0))

        while not self._stop_event.is_set():
            if self._binding_tuple(self._groups().get(stream_id)) != binding:
                return
            cursor = self._cursors.get(stream_id, "")
            try:
                async for event in self.api.iter_game_sse(game_key, gm_uid, cursor=cursor):
                    if self._stop_event.is_set() or self._binding_tuple(self._groups().get(stream_id)) != binding:
                        return
                    if stream_id not in self._connected:
                        self._connected.add(stream_id)
                        backoff = max(0.05, float(self.config.reconnect_base_sec or 1.0))
                        self.logger.info("SSE connected: stream=%s game=%s", stream_id, game_key)
                    if event.event == "revoked":
                        payload = event.data if isinstance(event.data, dict) else {"error": str(event.raw_data)}
                        await self._handle_revoked(stream_id, game_key, gm_uid, payload)
                        error_code = str(payload.get("error_code") or payload.get("code") or "")
                        if error_code in _TERMINAL_REVOCATION_CODES:
                            return
                        break
                    if event.event_id:
                        self._cursors[stream_id] = event.event_id
                        cursor_setter = getattr(self.store, "set_group_sync_cursor", None)
                        if callable(cursor_setter):
                            try:
                                await cursor_setter(stream_id, event.event_id, expected_version=version)
                            except TypeError:
                                with contextlib.suppress(Exception):
                                    await cursor_setter(stream_id, event.event_id)
                            except Exception:
                                pass
                    if self._binding_tuple(self._groups().get(stream_id)) != binding:
                        return
                    event_type = (
                        str(event.data.get("type") or "")
                        if isinstance(event.data, dict) else ""
                    )
                    if not event_type or event_type in _TRIGGER_EVENT_TYPES:
                        self.request_sync(stream_id, expected_binding=binding)
            except asyncio.CancelledError:
                raise
            except DiceFrameHTTPError as exc:
                self.logger.warning(
                    "SSE HTTP error: stream=%s game=%s status=%s code=%s",
                    stream_id, game_key, exc.status, exc.code,
                )
                if self._binding_tuple(self._groups().get(stream_id)) != binding:
                    return
                if exc.code in _TERMINAL_REVOCATION_CODES or exc.status == 404:
                    await self._handle_revoked(
                        stream_id,
                        game_key,
                        gm_uid,
                        {
                            "error_code": exc.code or "GAME_NOT_FOUND",
                            "status": exc.status,
                            "error": str(exc),
                        },
                    )
                    if self._binding_tuple(self._groups().get(stream_id)) != binding:
                        return
            except Exception:
                self.logger.warning(
                    "SSE connection interrupted, retrying in %.1fs: stream=%s game=%s",
                    backoff, stream_id, game_key,
                    exc_info=True,
                )
            finally:
                self._connected.discard(stream_id)

            if self._stop_event.is_set() or self._binding_tuple(self._groups().get(stream_id)) != binding:
                return
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=backoff)
                return
            except asyncio.TimeoutError:
                backoff = min(backoff * 2.0, max_backoff)

    async def _handle_revoked(
        self,
        stream_id: str,
        game_key: str,
        gm_uid: str,
        payload: dict[str, Any],
    ) -> None:
        self.logger.warning(
            "SSE stream revoked: stream=%s game=%s code=%s",
            stream_id, game_key, payload.get("error_code") or payload.get("code") or "-",
        )
        if self._on_revoked is not None:
            try:
                await self._on_revoked(stream_id, game_key, gm_uid, payload)
            except Exception:
                self.logger.warning("SSE revocation callback failed: stream=%s", stream_id, exc_info=True)

    async def _run_coalesced_sync(self, stream_id: str, binding: tuple[str, str, str]) -> None:
        current_task = asyncio.current_task()
        try:
            while not self._stop_event.is_set():
                if self._binding_tuple(self._groups().get(stream_id)) != binding:
                    break
                self._sync_dirty.discard(stream_id)
                try:
                    await self._sync_stream(stream_id)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    self.logger.warning("Stream sync callback failed: stream=%s", stream_id, exc_info=True)
                if self._binding_tuple(self._groups().get(stream_id)) != binding:
                    break
                self._last_sync_at[stream_id] = time.monotonic()
                if stream_id not in self._sync_dirty:
                    break
        finally:
            entry = self._sync_tasks.get(stream_id)
            if entry is not None and entry[1] is current_task:
                self._sync_tasks.pop(stream_id, None)

    async def _shutdown_tasks(self) -> None:
        remove_listener = getattr(self.store, "remove_binding_listener", None)
        if callable(remove_listener):
            remove_listener(self.notify_bindings_changed)
        tasks: list[asyncio.Task[Any]] = []
        for _, task in list(self._workers.values()):
            if not task.done():
                task.cancel()
            tasks.append(task)
        self._workers.clear()
        self._connected.clear()
        for _, task in list(self._sync_tasks.values()):
            if not task.done():
                task.cancel()
            tasks.append(task)
        self._sync_tasks.clear()
        self._sync_dirty.clear()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

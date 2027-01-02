"""Process-wide restore mutex and HTTP write admission guard for full-instance restores."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine, Iterator
from contextlib import contextmanager
import logging
import os
from pathlib import Path
import threading
from typing import Any

from aiohttp import web

from src.webui.handoff_common import HandoffError


logger = logging.getLogger("trpg.restore")
RESTORE_DATA_DIR_KEY = web.AppKey("restore_data_dir", Path)
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

_LOCK_REGISTRY_GUARD = threading.Lock()
_RESTORE_LOCKS: dict[Path, threading.Lock] = {}
_ACTIVE_RESTORES: set[Path] = set()


def _normalize_data_dir(data_dir: Path) -> Path:
    return Path(data_dir).resolve()


def _get_lock(key: Path) -> threading.Lock:
    with _LOCK_REGISTRY_GUARD:
        lock = _RESTORE_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _RESTORE_LOCKS[key] = lock
        return lock


def is_restore_in_progress(data_dir: Path | None) -> bool:
    """Return True while a full-instance restore holds the exclusive lock for ``data_dir``."""
    if data_dir is None:
        return False
    key = _normalize_data_dir(data_dir)
    with _LOCK_REGISTRY_GUARD:
        return key in _ACTIVE_RESTORES


@contextmanager
def acquire_restore_guard(data_dir: Path) -> Iterator[None]:
    """Acquire non-blocking exclusive restore ownership for ``data_dir`` or raise 409."""
    key = _normalize_data_dir(data_dir)
    lock = _get_lock(key)
    if not lock.acquire(blocking=False):
        raise HandoffError(
            "restore_in_progress",
            "Full backup restore is already in progress",
            status=409,
        )
    with _LOCK_REGISTRY_GUARD:
        _ACTIVE_RESTORES.add(key)
    try:
        yield
    finally:
        with _LOCK_REGISTRY_GUARD:
            _ACTIVE_RESTORES.discard(key)
        lock.release()


async def complete_restore(operation: Coroutine[Any, Any, dict[str, Any]]) -> dict[str, Any]:
    """Keep the restore and its runtime refresh alive if the caller is cancelled."""
    task = asyncio.create_task(operation)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        # The worker thread cannot be cancelled by cancelling its waiter. Keep
        # the child task under supervision until it can release the write guard.
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not task.cancelled() and (error := task.exception()) is not None:
            logger.error("Restore failed after the request was cancelled", exc_info=error)
        raise


def resolve_app_data_dir(app: web.Application) -> Path | None:
    data_dir = app.get(RESTORE_DATA_DIR_KEY)
    if isinstance(data_dir, Path):
        return data_dir
    api = app.get("api")
    api_data_dir = getattr(api, "data_dir", None)
    if isinstance(api_data_dir, Path):
        return api_data_dir
    return None


@web.middleware
async def restore_admission_middleware(request: web.Request, handler) -> web.StreamResponse:
    """Reject mutating HTTP requests while a full-instance restore is in progress."""
    if request.method in _WRITE_METHODS:
        data_dir = resolve_app_data_dir(request.app)
        if data_dir is not None and is_restore_in_progress(data_dir):
            return web.json_response(
                {
                    "ok": False,
                    "error_code": "restore_in_progress",
                    "error": "Full backup restore is in progress; write operations are temporarily blocked",
                },
                status=409,
                headers={"Cache-Control": "no-store"},
            )
    return await handler(request)


async def refresh_runtime_after_restore(
    *,
    data_dir: Path,
    rules_dir: Path,
    worlds_dir: Path,
    registry: Any,
    lorebook: Any,
    memory: Any,
    config_state: Any,
    restore_secrets: bool = False,
    reload_config: Callable[[], None] | None = None,
    refresh_content_sources: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Reload SQLite stores, caches, content sources, game registry, and config after a full restore."""
    from src.webui.services import content_pack_lock as content_pack_lock_service

    content_pack_lock_service.clear_digest_cache()
    content_sources_refreshed = False
    if refresh_content_sources is not None:
        refresh_content_sources()
        content_sources_refreshed = True

    if hasattr(memory, "reload"):
        memory.reload()
    if hasattr(lorebook, "reload"):
        lorebook.reload()

    registry.clear()
    recovered = await registry.recover_all()

    config_reloaded = False
    if reload_config is not None:
        reload_config()
        config_reloaded = True
    elif restore_secrets and isinstance(config_state, dict):
        from src.webui.runtime_config import ConfigStore, RuntimePaths

        paths = RuntimePaths(
            root=data_dir.parent,
            data_dir=data_dir,
            config_file=data_dir / "config.json",
            secrets_file=data_dir / "secrets.json",
            access_token_file=data_dir / "access_token.txt",
            prompts_dir=data_dir.parent / "prompts",
            builtin_rules_dir=data_dir.parent / "templates" / "rules",
            builtin_worlds_dir=data_dir.parent / "templates" / "worlds",
            builtin_adventures_dir=data_dir.parent / "templates" / "adventures",
            rules_dir=rules_dir,
            worlds_dir=worlds_dir,
            adventures_dir=data_dir / "templates" / "adventures",
            static_v2_dir=data_dir.parent / "static-v2",
        )
        reloaded = ConfigStore(paths, os.environ, logger=logger).load()
        config_state.clear()
        config_state.update(reloaded.state)
        config_reloaded = True

    return {
        "recovered_games": len(recovered),
        "config_reloaded": config_reloaded,
        "cache_cleared": True,
        "content_sources_refreshed": content_sources_refreshed,
    }

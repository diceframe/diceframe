"""Shared contracts and compensation state for game lifecycle transactions."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from contextlib import contextmanager
import contextvars
from copy import deepcopy
from collections.abc import Iterator
import logging
import shutil
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Awaitable, Callable, Protocol

from src.localization.messages import t

from src.rules.rule_system import RuleSystem
from src.engine.player_control import is_ai_controlled

logger = logging.getLogger("trpg")
GameKey = tuple[str, ...]

# Scoped ONLY around a single create_player call of this transaction: captures
# card ids that this transaction's own seat save newly created (even if a later
# step inside create_player raises before returning). Other asyncio tasks keep
# their own context and concurrent saves in later phases run outside this scope.
_CARD_CAPTURE: contextvars.ContextVar[tuple[str, ...] | None] = contextvars.ContextVar(
    "creation_library_card_capture", default=None,
)


def record_captured_card(card_id: str) -> None:
    bucket = _CARD_CAPTURE.get()
    if bucket is not None and card_id:
        _CARD_CAPTURE.set((*bucket, str(card_id)))


class LifecycleRegistry(Protocol):
    def get(self, game_key: GameKey) -> Any | None: ...
    def list_all(self) -> list[Any]: ...
    def remove(self, game_key: GameKey) -> None: ...
    def save_package_state_path(self, game_key: GameKey) -> Path: ...
    async def save(self, instance: Any) -> None: ...


class LifecycleHandler(Protocol):
    async def create_game(self, game_key: GameKey, **kwargs: Any) -> Any: ...
    async def start_game(self, instance: Any) -> str: ...
    async def reset_game(self, instance: Any) -> Any: ...
    async def restart_game(self, instance: Any) -> Any: ...


class LifecycleLorebook(Protocol):
    def get_world(self, world_id: str) -> dict[str, Any] | None: ...
    def create_world(self, world_id: str, name: str, **kwargs: Any) -> Any: ...
    def list_entries(self, world_id: str) -> list[dict[str, Any]]: ...
    def get_entry(self, entry_id: str) -> dict[str, Any] | None: ...
    def add_entry(self, entry: dict[str, Any]) -> Any: ...
    def bind_lorebook(self, binding: dict[str, Any]) -> Any: ...
    def delete_binding(self, binding_id: str) -> bool: ...


class LifecycleRulesets(Protocol):
    def resolve(self, template: dict[str, Any]) -> Any: ...


_MSG_NS = "webui.services.module_selection_creation"


class ExplicitCreationReceipts:
    """Bounded in-memory idempotency receipts for explicit game creation.

    Keyed by ``(owner_uid, creation_request_id)`` and bound to a request
    fingerprint: concurrent retries share one in-flight task (via shield so one
    caller's disconnect never cancels the shared creation), sequential retries
    replay only successful receipts, failures are evicted so retry is clean,
    and conflicting fingerprints are rejected rather than misreturned.
    """

    def __init__(
        self,
        *,
        max_entries: int = 256,
        ttl_seconds: float = 600.0,
        game_exists: Callable[[str], bool] | None = None,
    ) -> None:
        self._max = max(1, int(max_entries))
        self._ttl = max(1.0, float(ttl_seconds))
        self._game_exists = game_exists
        self._entries: OrderedDict[tuple[str, str], dict[str, Any]] = OrderedDict()
        self._lock: asyncio.Lock | None = None

    def _mutex(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    def _prune_locked(self, now: float) -> None:
        for key, entry in list(self._entries.items()):
            task = entry.get("task")
            inflight = isinstance(task, asyncio.Task) and not task.done()
            if not inflight and now - float(entry.get("ts", now)) > self._ttl:
                self._entries.pop(key, None)

    def _done_callback(self, key: tuple[str, str], task: asyncio.Task) -> None:
        entry = self._entries.get(key)
        if entry is None or entry.get("task") is not task:
            return
        entry.pop("task", None)
        entry["ts"] = time.monotonic()
        if task.cancelled():
            self._entries.pop(key, None)
            return
        exc = task.exception()
        result = task.result() if exc is None else None
        if exc is None and isinstance(result, dict) and result.get("ok"):
            entry["result"] = result
        else:
            self._entries.pop(key, None)

    async def run(
        self,
        *,
        owner: str,
        request_id: str,
        fingerprint: str,
        factory: Callable[[], Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        key = (str(owner or ""), str(request_id or ""))
        follower = False
        async with self._mutex():
            now = time.monotonic()
            self._prune_locked(now)
            existing = self._entries.get(key)
            if existing is not None and "result" in existing and self._game_exists is not None:
                cached_key = str(existing["result"].get("game_key") or "")
                try:
                    alive = bool(cached_key) and bool(self._game_exists(cached_key))
                except Exception:
                    alive = True
                if not alive:
                    self._entries.pop(key, None)
                    existing = None
            if existing is not None:
                if existing.get("fingerprint") != fingerprint:
                    return {
                        "ok": False,
                        "error_code": "module_selection_request_conflict",
                        "error": t(f"{_MSG_NS}.selection_request_conflict"),
                    }
                if "result" in existing:
                    return {**deepcopy(existing["result"]), "creation_reused": True}
                task = existing.get("task")
                follower = True
            else:
                while len(self._entries) >= self._max:
                    evictable = next(
                        (
                            k for k, row in self._entries.items()
                            if not (isinstance(row.get("task"), asyncio.Task) and not row["task"].done())
                        ),
                        None,
                    )
                    if evictable is None:
                        return {
                            "ok": False,
                            "error_code": "module_selection_create_busy",
                            "error": t(f"{_MSG_NS}.selection_create_busy"),
                        }
                    self._entries.pop(evictable, None)
                created_task = asyncio.create_task(factory())
                self._entries[key] = {"fingerprint": fingerprint, "task": created_task, "ts": now}
                created_task.add_done_callback(lambda tsk, k=key: self._done_callback(k, tsk))
                task = created_task

        result = await asyncio.shield(task)
        if follower and isinstance(result, dict) and result.get("ok"):
            return {**deepcopy(result), "creation_reused": True}
        return result


@dataclass(frozen=True)
class GameLifecycleDependencies:
    registry: LifecycleRegistry
    handler: LifecycleHandler | None
    rulesets: LifecycleRulesets
    lorebook: LifecycleLorebook | None
    worlds_dir: Path | None
    rules_dir: Path
    parse_game_key: Callable[[str], GameKey]
    llm_configuration_error: Callable[[str], dict[str, Any] | None]
    load_rule_by_id: Callable[[str, str], RuleSystem | None]
    resolve_adventure_binding: Callable[..., dict[str, Any]]
    resolve_default_scene_image: Callable[[str, str], dict[str, str]]
    materialize_scene_image: Callable[[Any], dict[str, str]]
    validate_map_background: Callable[[Any], dict[str, str]]
    create_player: Callable[..., Awaitable[dict[str, Any]]]
    cleanup_orphan_game_templates: Callable[[str], int]
    refresh_lorebook_index: Callable[[str], None]
    project_rule_id: Callable[[Any], str]
    clean_public_narration: Callable[[str], str]
    # FIX-04 §6.5：v2 冒险的创建事务步骤（进度初始化 + 世界种子原子物化）。
    # 在创建事务内调用；v1 / 未绑定冒险时是 no-op。
    initialize_adventure_run: Callable[[Any], dict[str, Any]] | None = None
    # 创建提交后唤醒纯 AI 对局；生命周期层只负责触发，回合推进仍由 turns
    # 的唯一 progression 边界实现。None 表示该运行时没有配置这条能力。
    resume_after_creation: Callable[[Any], Awaitable[dict[str, Any]]] | None = None
    # Optional pool used when a newly-created custom world should keep the
    # ruleset's varied default covers for future saves.
    list_default_scene_images: Callable[[str, str], list[dict[str, str]]] | None = None
    # issue #700：开局勾选 catalog 模块声明的资料册时按需物化。
    # None 表示组合根未接线（未启用插件宿主等），此时 module ref 按原样拒绝。
    materialize_module_book: Callable[[str, str, str], bool] | None = None
    # Normal creation resolves a v3 World's declared primary module Book
    # through this loader; None means no world-template lookup is available.
    load_world_template: Callable[[str, str], dict[str, Any] | None] | None = None
    get_game_defaults: Callable[[], dict[str, Any]] = lambda: {}
    ai_seat_runtime: Any | None = None
    apply_created_ai_seats: Callable[..., dict[str, Any] | None] | None = None
    # Explicit module-selection creation port (None = unsupported, fails closed).
    explicit_selection: Any = None
    explicit_creation_receipts: ExplicitCreationReceipts = field(
        default_factory=ExplicitCreationReceipts, repr=False, compare=False,
    )
    list_character_card_ids: Callable[[], Any] | None = None
    delete_character_card: Callable[[str], Any] | None = None


class CreationPhase(str, Enum):
    PREFLIGHTED = "preflighted"
    WORLD_MATERIALIZED = "world_materialized"
    INSTANCE_REGISTERED = "instance_registered"
    INSTANCE_CONFIGURED = "instance_configured"
    PLAYERS_CREATED = "players_created"
    OPENING_STARTED = "opening_started"
    COMMITTED = "committed"
    ROLLED_BACK = "rolled_back"


_NEXT_CREATION_PHASES = {
    CreationPhase.PREFLIGHTED: {
        CreationPhase.WORLD_MATERIALIZED,
        CreationPhase.INSTANCE_REGISTERED,
    },
    CreationPhase.WORLD_MATERIALIZED: {CreationPhase.INSTANCE_REGISTERED},
    CreationPhase.INSTANCE_REGISTERED: {CreationPhase.INSTANCE_CONFIGURED},
    CreationPhase.INSTANCE_CONFIGURED: {CreationPhase.PLAYERS_CREATED},
    CreationPhase.PLAYERS_CREATED: {CreationPhase.OPENING_STARTED},
}


@dataclass
class CreationTransaction:
    """Track creation phases and own the single idempotent compensation path."""

    dependencies: GameLifecycleDependencies
    game_key: GameKey
    world_id: str
    phase: CreationPhase = CreationPhase.PREFLIGHTED
    created_binding_ids: list[str] = field(default_factory=list)
    extra_compensations: list[Callable[[], Any]] = field(default_factory=list)
    created_world_template_path: Path | None = None
    created_lorebook_world_id: str = ""
    created_lorebook_entry_ids: list[str] = field(default_factory=list)
    created_card_ids: list[str] = field(default_factory=list)

    @contextmanager
    def capture_cards(self) -> Iterator[None]:
        token = _CARD_CAPTURE.set(())
        try:
            yield
        finally:
            captured = _CARD_CAPTURE.get() or ()
            _CARD_CAPTURE.reset(token)
            for card_id in captured:
                if card_id and card_id not in self.created_card_ids:
                    self.created_card_ids.append(card_id)

    def track_binding(self, binding_id: str) -> None:
        if binding_id and binding_id not in self.created_binding_ids:
            self.created_binding_ids.append(binding_id)

    def add_compensation(self, callback: Callable[[], Any]) -> None:
        self.extra_compensations.append(callback)

    def advance(self, phase: CreationPhase) -> None:
        if phase not in _NEXT_CREATION_PHASES.get(self.phase, set()):
            raise RuntimeError(
                f"invalid creation phase transition: {self.phase.value} -> {phase.value}"
            )
        self.phase = phase

    def rollback(self) -> None:
        if self.phase in {CreationPhase.COMMITTED, CreationPhase.ROLLED_BACK}:
            return
        save_dir = self.dependencies.registry.save_package_state_path(
            self.game_key
        ).parent
        try:
            if save_dir.exists():
                shutil.rmtree(save_dir)
        except Exception:
            logger.warning("清理创建失败的存档目录失败: %s", save_dir, exc_info=True)
        finally:
            self.dependencies.registry.remove(self.game_key)
        lorebook = getattr(self.dependencies, "lorebook", None)
        delete_binding = getattr(lorebook, "delete_binding", None)
        if callable(delete_binding):
            for binding_id in reversed(self.created_binding_ids):
                try:
                    delete_binding(binding_id)
                except Exception:
                    logger.warning("清理创建失败的 Lorebook binding 失败: %s", binding_id, exc_info=True)
        if self.world_id:
            try:
                self.dependencies.cleanup_orphan_game_templates(self.world_id)
            except Exception:
                logger.warning(
                    "清理创建失败的临时世界模板失败: %s",
                    self.world_id,
                    exc_info=True,
                )
        for compensate in reversed(self.extra_compensations):
            try:
                compensate()
            except Exception:
                logger.warning("创建失败附加补偿执行失败", exc_info=True)
        self.extra_compensations.clear()
        if self.created_world_template_path is not None:
            try:
                self.created_world_template_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("清理本次创建的世界模板文件失败: %s", self.created_world_template_path, exc_info=True)
            self.created_world_template_path = None
        if self.created_lorebook_entry_ids and lorebook is not None and not self.created_lorebook_world_id:
            delete_entry = getattr(lorebook, "delete_entry", None)
            if callable(delete_entry):
                for entry_id in reversed(self.created_lorebook_entry_ids):
                    try:
                        delete_entry(entry_id)
                    except Exception:
                        logger.warning("Rollback: failed to delete copied lorebook entry %s", entry_id, exc_info=True)
        self.created_lorebook_entry_ids.clear()
        if self.created_lorebook_world_id and lorebook is not None:
            try:
                delete_world = getattr(lorebook, "delete_world_cascade", None) or getattr(lorebook, "delete_world", None)
                if callable(delete_world):
                    delete_world(self.created_lorebook_world_id)
            except Exception:
                logger.warning("Rollback: failed to delete created lorebook world %s", self.created_lorebook_world_id, exc_info=True)
            self.created_lorebook_world_id = ""
        if lorebook is not None:
            try:
                self.dependencies.refresh_lorebook_index(self.world_id)
            except Exception:
                logger.warning("Rollback: failed to refresh lorebook index", exc_info=True)
        delete_card = getattr(self.dependencies, "delete_character_card", None)
        if callable(delete_card):
            for card_id in reversed(self.created_card_ids):
                try:
                    delete_card(card_id)
                except Exception:
                    logger.warning("Rollback: failed to delete created character card %s", card_id, exc_info=True)
        self.created_card_ids.clear()
        self.phase = CreationPhase.ROLLED_BACK

    async def commit(self, instance: Any) -> None:
        if self.phase is not CreationPhase.OPENING_STARTED:
            raise RuntimeError(f"cannot commit creation from {self.phase.value}")
        await self.dependencies.registry.save(instance)
        self.extra_compensations.clear()
        self.created_world_template_path = None
        self.created_lorebook_world_id = ""
        self.created_lorebook_entry_ids.clear()
        self.created_card_ids.clear()
        self.phase = CreationPhase.COMMITTED


async def _start_created_game(
    dependencies: GameLifecycleDependencies, instance: Any, runtime: Any | None
) -> str:
    """Start every save through DiceFrame's single narrative game loop."""

    del runtime
    return await dependencies.handler.start_game(instance)


async def resume_created_ai_table(
    dependencies: GameLifecycleDependencies, instance: Any,
) -> dict[str, Any] | None:
    """Start progression for a committed table with only AI-controlled seats.

    Creation normally leaves the first round waiting for player input.  That is
    correct for a human table, but an all-AI table has no caller that can open
    the gate later.  Keep this trigger at the lifecycle boundary and delegate
    the actual fill/advance work to the same turn service used by control
    changes, so there is still only one authoritative progression path.
    """

    resume = dependencies.resume_after_creation
    if resume is None or instance.active_human_players:
        return None
    if not any(
        is_ai_controlled(instance, uid)
        for uid in instance.active_alive_players
    ):
        return None
    try:
        return await resume(instance)
    except Exception:
        # The save is already committed.  A model/provider failure must not
        # turn a successful creation into a false failure or roll it back.
        logger.exception("纯 AI 对局创建后的自动推进失败: %s", instance.game_key)
        return None

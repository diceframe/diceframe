"""Post-settlement ``on_event`` dispatch for sandboxed mechanics (L3c1b).

Ruleset gameplay calls :func:`dispatch_committed_mechanics_events` after an
authoritative settlement has been committed and saved, before the response is
projected.  The flow mirrors the staged transaction protocol:

1. the ruleset binding maps the committed batches onto the neutral ABI event
   set (:mod:`src.plugin_host.mechanics.events`);
2. each mapped event is delivered to every enabled ``on_event`` contribution
   in ``(plugin_id, contribution_id)`` order;
3. every contribution runs in its own staged transaction and save, so a
   failing pack rolls back only its own changes and never the original
   settlement or another contribution;
4. replaying the same event id (persisted action record) is a no-op that does
   not save again, and events marked ``source == "mechanics"`` never re-enter
   the hook (no cascades).

Diagnostics are logged (server side) and returned for callers/tests; a dispatch
failure never raises into the gameplay response.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from src.engine.modules import ruleset_runtime
from src.engine.staged_transaction import StagedGameTransaction
from src.plugin_host.mechanics.diagnostics import MechanicsRuntimeError
from src.plugin_host.mechanics.events import MechanicsEvent, map_committed_events
from src.plugin_host.mechanics.hooks import (
    MechanicsDiagnostic,
    MechanicsHookService,
    MechanicsResolveOutcome,
)
from src.webui.services.ruleset_transactions import plan_lock_for

logger = logging.getLogger("trpg.plugins.mechanics")


@dataclass(frozen=True, slots=True)
class MechanicsEventDispatchSummary:
    """Result of one post-commit dispatch cycle (best effort, log-oriented)."""

    events: tuple[MechanicsEvent, ...] = ()
    outcomes: tuple[MechanicsResolveOutcome, ...] = ()
    diagnostics: tuple[MechanicsDiagnostic, ...] = ()


def _entity_exists(instance: Any, ref: str) -> bool:
    if not isinstance(ref, str) or ":" not in ref:
        return False
    kind, identifier = ref.split(":", 1)
    if not identifier:
        return False
    players = getattr(instance, "players", None)
    npcs = getattr(instance, "npcs", None)
    player_exists = isinstance(players, Mapping) and identifier in players
    npc_exists = isinstance(npcs, Mapping) and identifier in npcs
    if kind == "player":
        return player_exists
    if kind == "npc":
        return npc_exists
    if kind == "actor":
        return player_exists or npc_exists
    return False


def _resolve_subject(instance: Any, preferred: str, fallback: str) -> str:
    for candidate in (preferred, fallback):
        if candidate and _entity_exists(instance, candidate):
            return candidate
    players = getattr(instance, "players", None)
    if isinstance(players, Mapping):
        for uid in sorted(str(key) for key in players):
            ref = f"player:{uid}"
            if _entity_exists(instance, ref):
                return ref
    return ""


def _combat_indices(instance: Any) -> tuple[int, int]:
    try:
        state = ruleset_runtime.read_state(instance)
    except Exception:
        state = {}
    combat = state.get("combat") if isinstance(state, Mapping) else None
    if not isinstance(combat, Mapping) or combat.get("status") != "active":
        return 0, 0
    raw_round = combat.get("round", 0)
    raw_turn = combat.get("turn_index", 0)
    round_index = raw_round if isinstance(raw_round, int) and not isinstance(raw_round, bool) else 0
    turn_index = raw_turn if isinstance(raw_turn, int) and not isinstance(raw_turn, bool) else 0
    return int(round_index), int(turn_index)


async def _dispatch_entry(
    instance: Any,
    service: MechanicsHookService,
    entry: Any,
    event: MechanicsEvent,
    *,
    subject_ref: str,
    viewer_is_gm: bool,
    locale: str,
    round_index: int,
    turn_index: int,
    binding: Any,
    save_instance: Any,
) -> tuple[MechanicsResolveOutcome | None, MechanicsDiagnostic | None]:
    action_id = f"on_event:{event.event_id}:{entry.plugin_id}:{entry.contribution_id}"
    async with instance.authoritative_write() as entered:
        if not entered:
            return None, None
        async with instance._lock:
            if not instance.run_writable():
                return None, None
            transaction = StagedGameTransaction(instance)
            staged = transaction.staged
            try:
                outcome, diagnostic = service.dispatch_event_entry(
                    staged,
                    entry=entry,
                    event_id=event.event_id,
                    event_type=event.event_type,
                    payload=dict(event.payload),
                    actor_ref=subject_ref,
                    matrix=binding.matrix(),
                    target_resolver=binding.target_resolver(staged),
                    effect_applier=binding.effect_applier(),
                    viewer_is_gm=viewer_is_gm,
                    locale=locale,
                    round_index=round_index,
                    turn_index=turn_index,
                )
            except MechanicsRuntimeError as exc:
                return None, MechanicsDiagnostic(
                    code=exc.code,
                    hook="on_event",
                    plugin_id=entry.plugin_id,
                    contribution_id=entry.contribution_id,
                    detail=exc.detail,
                    action_id=action_id,
                )
            except Exception:
                logger.warning(
                    "mechanics on_event failed before commit: plugin=%s contribution=%s",
                    entry.plugin_id, entry.contribution_id, exc_info=True,
                )
                return None, MechanicsDiagnostic(
                    code="mechanics_guest_error",
                    hook="on_event",
                    plugin_id=entry.plugin_id,
                    contribution_id=entry.contribution_id,
                    detail="on_event dispatch failed before commit",
                    action_id=action_id,
                )
            if diagnostic is not None or outcome is None:
                return None, diagnostic
            if not transaction.has_changes():
                # Idempotent replay: the persisted action record already holds
                # this event's outcome, so there is nothing new to publish.
                return outcome, None
            try:
                transaction.publish(instance, verified=True)
                await save_instance(instance)
            except asyncio.CancelledError:
                transaction.rollback(instance)
                raise
            except BaseException as exc:
                transaction.rollback(instance)
                logger.warning(
                    "mechanics on_event commit rolled back: plugin=%s contribution=%s",
                    entry.plugin_id, entry.contribution_id, exc_info=True,
                )
                return None, MechanicsDiagnostic(
                    code="mechanics_guest_error",
                    hook="on_event",
                    plugin_id=entry.plugin_id,
                    contribution_id=entry.contribution_id,
                    detail="on_event commit failed and was rolled back",
                    action_id=action_id,
                )
            return outcome, None


async def dispatch_committed_mechanics_events(
    dependencies: Any,
    instance: Any,
    runtime: Any,
    *,
    batches: Sequence[Mapping[str, Any]] | None,
    requester_id: str = "",
    requester_is_gm: bool = False,
) -> MechanicsEventDispatchSummary:
    """Map committed batches and deliver ``on_event`` to enabled packs.

    Does nothing when no hook service / binding is wired, when the runtime
    binding exposes no event mapper, when no ``on_event`` contribution is
    enabled, or when nothing maps from the committed batches.
    """

    service = getattr(dependencies, "mechanics", None)
    binding_lookup = getattr(dependencies, "mechanics_binding", None)
    if service is None or not callable(binding_lookup):
        return MechanicsEventDispatchSummary()
    try:
        binding = binding_lookup(str(getattr(runtime, "runtime_id", "") or ""))
        mapper_factory = getattr(binding, "event_mapper", None)
        if binding is None or not callable(mapper_factory):
            return MechanicsEventDispatchSummary()
        entries = tuple(service.on_event_entries())
        if not entries:
            return MechanicsEventDispatchSummary()
        events = map_committed_events(mapper_factory(), batches)
    except Exception:
        logger.warning("mechanics on_event mapping skipped", exc_info=True)
        return MechanicsEventDispatchSummary()
    if not events:
        return MechanicsEventDispatchSummary()

    locale = str(getattr(instance, "language", "") or "en")
    round_index, turn_index = _combat_indices(instance)
    players = getattr(instance, "players", None)
    default_subject = (
        f"player:{requester_id}"
        if requester_id and isinstance(players, Mapping) and requester_id in players
        else ""
    )
    save_instance = getattr(dependencies, "save_instance", None)
    if not callable(save_instance):
        return MechanicsEventDispatchSummary(events=events)

    outcomes: list[MechanicsResolveOutcome] = []
    diagnostics: list[MechanicsDiagnostic] = []

    async def run_locked() -> None:
        for event in events:
            subject_ref = _resolve_subject(instance, event.actor_ref, default_subject)
            if not subject_ref:
                logger.debug(
                    "mechanics event skipped: no subject entity for event %s",
                    event.event_type,
                )
                continue
            for entry in entries:
                try:
                    outcome, diagnostic = await _dispatch_entry(
                        instance,
                        service,
                        entry,
                        event,
                        subject_ref=subject_ref,
                        viewer_is_gm=bool(requester_is_gm),
                        locale=locale,
                        round_index=round_index,
                        turn_index=turn_index,
                        binding=binding,
                        save_instance=save_instance,
                    )
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.warning(
                        "mechanics on_event dispatch failed: plugin=%s contribution=%s",
                        entry.plugin_id, entry.contribution_id, exc_info=True,
                    )
                    continue
                if diagnostic is not None:
                    diagnostics.append(diagnostic)
                if outcome is not None:
                    outcomes.append(outcome)

    lock = plan_lock_for(instance)
    if lock is None:
        await run_locked()
    else:
        async with lock:
            await run_locked()
    return MechanicsEventDispatchSummary(
        events=events,
        outcomes=tuple(outcomes),
        diagnostics=tuple(diagnostics),
    )


async def dispatch_after_commit(
    dependencies: Any,
    instance: Any,
    runtime: Any,
    batches: Sequence[Mapping[str, Any]] | None,
    requester_id: str = "",
    requester_is_gm: bool = False,
) -> MechanicsEventDispatchSummary:
    """Short positional wrapper used by gameplay services after a commit."""

    return await dispatch_committed_mechanics_events(
        dependencies,
        instance,
        runtime,
        batches=batches,
        requester_id=requester_id,
        requester_is_gm=requester_is_gm,
    )


__all__ = [
    "MechanicsEventDispatchSummary",
    "dispatch_after_commit",
    "dispatch_committed_mechanics_events",
]

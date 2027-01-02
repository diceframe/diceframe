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


def _entity_resolver_for(binding: Any, instance: Any) -> Any:
    factory = getattr(binding, "entity_resolver", None)
    if not callable(factory):
        return None
    try:
        return factory(instance, actor_ref="", viewer_is_gm=False)
    except Exception:
        return None


def _entity_exists(instance: Any, ref: str, entity_resolver: Any = None) -> bool:
    if not isinstance(ref, str) or ":" not in ref:
        return False
    kind, identifier = ref.split(":", 1)
    if not identifier:
        return False
    if entity_resolver is not None:
        try:
            resolved = entity_resolver(ref)
        except Exception:
            resolved = None
        if isinstance(resolved, Mapping):
            return True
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


def _resolve_subject(instance: Any, preferred: str, entity_resolver: Any = None) -> str:
    """Pick the deterministic event subject (never the triggering requester)."""

    if preferred and _entity_exists(instance, preferred, entity_resolver):
        return preferred
    players = getattr(instance, "players", None)
    if isinstance(players, Mapping):
        for uid in sorted(str(key) for key in players):
            ref = f"player:{uid}"
            if _entity_exists(instance, ref, entity_resolver):
                return ref
    return ""


async def _charge_failed_usage(
    instance: Any,
    round_index: int,
    failed: list[tuple[int, int]],
    get_instance: Any = None,
) -> None:
    """Charge the round budget of failed on_event calls (host counters only).

    The charge lives in the live instance's in-memory ``modules["mechanics"]``
    slot and is persisted by the next successful save; a failed call never
    triggers an extra disk write of its own.
    """

    if not failed:
        return
    from src.plugin_host.mechanics.budget import charge_failed_usage

    try:
        async with instance._lock:
            if get_instance is not None:
                try:
                    current = get_instance(instance.game_key)
                except Exception:
                    current = None
                if current is not instance:
                    return
            for fuel, elapsed in failed:
                charge_failed_usage(
                    instance, int(round_index), fuel=fuel, elapsed_ms=elapsed,
                )
    except Exception:
        logger.debug("failed on_event budget charge skipped", exc_info=True)


async def _dispatch_entry(
    instance: Any,
    service: MechanicsHookService,
    entry: Any,
    event: MechanicsEvent,
    *,
    subject_ref: str,
    locale: str,
    round_index: int,
    turn_index: int,
    binding: Any,
    save_instance: Any,
    get_instance: Any = None,
) -> tuple[MechanicsResolveOutcome | None, MechanicsDiagnostic | None]:
    action_id = f"on_event:{event.event_id}:{entry.plugin_id}:{entry.contribution_id}"
    # Snapshot under the state lock, then release it: guest execution (up to
    # its wall-clock budget per call) runs off the event loop and outside the
    # room lock, and the commit phase re-validates an optimistic fence.
    async with instance._lock:
        if not instance.run_writable():
            return None, None
        if get_instance is not None:
            try:
                current = get_instance(instance.game_key)
            except Exception:
                current = None
            if current is not instance:
                # The room was reloaded/switched while waiting for the lock:
                # never publish stale changes over the new instance.
                return None, None
        transaction = StagedGameTransaction(instance)
        staged = transaction.staged

    failed: list[tuple[int, int]] = []

    def _note_failed_usage(fuel: int, elapsed: int) -> None:
        failed.append((int(fuel), int(elapsed)))

    def _deliver() -> tuple[Any, Any]:
        entity_resolver = _entity_resolver_for(binding, staged)
        return service.dispatch_event_entry(
            staged,
            entry=entry,
            event_id=event.event_id,
            event_type=event.event_type,
            payload=dict(event.payload),
            actor_ref=subject_ref,
            matrix=binding.matrix(),
            target_resolver=binding.target_resolver(
                staged, actor_ref=subject_ref, viewer_is_gm=False,
            ),
            effect_applier=binding.effect_applier(),
            locale=locale,
            round_index=round_index,
            turn_index=turn_index,
            entity_resolver=entity_resolver,
            staged_transaction=transaction,
            on_failed_usage=_note_failed_usage,
        )

    try:
        outcome, diagnostic = await asyncio.to_thread(_deliver)
    except MechanicsRuntimeError as exc:
        await _charge_failed_usage(instance, round_index, failed, get_instance)
        return None, MechanicsDiagnostic(
            code=exc.code,
            hook="on_event",
            plugin_id=entry.plugin_id,
            contribution_id=entry.contribution_id,
            detail=exc.detail,
            action_id=action_id,
        )
    except Exception:
        await _charge_failed_usage(instance, round_index, failed, get_instance)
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
    await _charge_failed_usage(instance, round_index, failed, get_instance)
    if diagnostic is not None or outcome is None:
        return None, diagnostic
    if not transaction.has_changes():
        # Idempotent replay: the persisted action record already holds this
        # event's outcome, so there is nothing new to publish.
        return outcome, None
    async with instance.authoritative_write() as entered:
        if not entered:
            return None, None
        async with instance._lock:
            if not instance.run_writable():
                return None, None
            if get_instance is not None:
                try:
                    current = get_instance(instance.game_key)
                except Exception:
                    current = None
                if current is not instance:
                    return None, None
            if not transaction.matches(instance):
                return None, MechanicsDiagnostic(
                    code="mechanics_guest_error",
                    hook="on_event",
                    plugin_id=entry.plugin_id,
                    contribution_id=entry.contribution_id,
                    detail="on_event staged fence rejected the commit",
                    action_id=action_id,
                )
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
) -> MechanicsEventDispatchSummary:
    """Map committed batches and deliver ``on_event`` to enabled packs.

    Does nothing when no hook service / binding is wired, when the runtime
    binding exposes no event mapper, when no ``on_event`` contribution is
    enabled, or when nothing maps from the committed batches.  Dispatch is
    deterministic: the event view is always non-GM and the subject fallback
    never depends on who triggered the settlement.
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
        try:
            entries = tuple(service.on_event_entries(instance))
        except TypeError:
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
    fallback_round, fallback_turn = 0, 0
    combat_indices = getattr(binding, "combat_indices", None)
    if callable(combat_indices):
        try:
            raw_round, raw_turn = combat_indices(instance)
        except Exception:
            raw_round, raw_turn = 0, 0
        if isinstance(raw_round, int) and not isinstance(raw_round, bool):
            fallback_round = int(raw_round)
        if isinstance(raw_turn, int) and not isinstance(raw_turn, bool):
            fallback_turn = int(raw_turn)
    save_instance = getattr(dependencies, "save_instance", None)
    if not callable(save_instance):
        return MechanicsEventDispatchSummary(events=events)
    get_instance = getattr(dependencies, "get_instance", None)
    if not callable(get_instance):
        get_instance = None

    outcomes: list[MechanicsResolveOutcome] = []
    diagnostics: list[MechanicsDiagnostic] = []

    async def run_locked() -> None:
        round_index, turn_index = fallback_round, fallback_turn
        for event in events:
            if event.round_index is not None:
                round_index = event.round_index
            if event.turn_index is not None:
                turn_index = event.turn_index
            event_resolver = _entity_resolver_for(binding, instance)
            subject_ref = _resolve_subject(instance, event.actor_ref, event_resolver)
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
                        locale=locale,
                        round_index=round_index,
                        turn_index=turn_index,
                        binding=binding,
                        save_instance=save_instance,
                        get_instance=get_instance,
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
) -> MechanicsEventDispatchSummary:
    """Short positional wrapper used by gameplay services after a commit."""

    return await dispatch_committed_mechanics_events(
        dependencies,
        instance,
        runtime,
        batches=batches,
    )


__all__ = [
    "MechanicsEventDispatchSummary",
    "dispatch_after_commit",
    "dispatch_committed_mechanics_events",
]

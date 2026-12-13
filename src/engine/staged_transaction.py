"""Isolated aggregate planning with optimistic, all-or-nothing publication."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.engine.modules import private_channels, room_access


def snapshot_domain_projection(instance: Any) -> dict:
    """Capture the complete persisted domain projection for optimistic fencing.

    The save codec bounds inline history/health events and omits unbound
    ruleset slots. A staged transaction must fence all persisted domain state,
    including every module slot (such as seat_activity, narrative_notes,
    tactical_scene, progression, session_stats, and ruleset_runtime), while
    excluding ``room_access`` because ``replace_persisted_state`` preserves the
    live ``room_access`` slot independently of staged commits. Spoken lines are
    excluded for the same reason: they are appended out of band, between
    planning and publication, and never feed planning, so a line said while the
    GM is planning must not fence that plan out.
    """
    result = instance.to_dict()
    # ``to_dict`` is a shallow projection: its nested values still reference the
    # live aggregate.  Copy every field except the two rebuilt below so the full
    # log and raw module slots are never deep-copied twice.
    for name, value in list(result.items()):
        if name not in {"log", "modules"}:
            result[name] = deepcopy(value)
    result["log"] = deepcopy(instance.log)
    modules = deepcopy(instance.modules)
    modules.pop(room_access.MODULE_NAME, None)
    channels = modules.get(private_channels.MODULE_NAME)
    if isinstance(channels, dict):
        # Speech is one sub-state, so fencing must drop both halves. Leaving the
        # cursor in would make one spoken line during planning change the fence
        # and void the plan the round was about to run.
        channels.pop("utterances", None)
        channels.pop(private_channels.SPEECH_SEQUENCE_KEY, None)
    result["modules"] = modules
    return result


def _projection(instance: Any) -> dict:
    return snapshot_domain_projection(instance)


def fork_domain_state(instance: Any) -> Any:
    """Copy a live aggregate without load-time normalization or shared locks.

    Loading a save bounds history and may remove ghost seats; it is not a
    faithful clone of a currently running table.
    The existing aggregate publication contract preserves domain objects while
    leaving runtime coordination attached to a fresh aggregate.
    """
    staged = type(instance)(game_key=instance.game_key, run_id=instance.run_id)
    staged.replace_persisted_state_from(instance)
    return staged


def replace_persisted_state(target: Any, source: Any) -> None:
    """Publish persisted domain fields without replacing runtime coordination.

    The live aggregate keeps its locks, timers, save counters and other
    process-local state. Room access is committed independently so a staged
    copy cannot roll back a password change or a newly issued seat link. Spoken
    lines are likewise appended directly to the live instance, so a copy taken
    before someone spoke must not publish them away.
    """

    if source.game_key != target.game_key or source.run_id != target.run_id:
        raise ValueError("staged game state belongs to a different run")
    runtime_only = {
        "last_saved_log_count",
        "pending_luck_after_recovery",
        # Process-local coordination for same-round unpriced purchases.
        "round_unpriced_purchase_intents",
    }
    live_room_access = room_access.capture_slot(target)
    live_speech = private_channels.capture_speech(target)
    for name, value in source.__dict__.items():
        if name.startswith("_") or name in runtime_only:
            continue
        setattr(target, name, deepcopy(value))
    room_access.restore_slot(target, live_room_access)
    private_channels.restore_speech(target, live_speech)


class StagedGameTransaction:
    """Caller captures/publishes under authority/state gates; planning is unlocked."""

    def __init__(self, instance: Any):
        self.before = fork_domain_state(instance)
        self.staged = fork_domain_state(instance)
        self._expected = _projection(instance)

    def matches(self, instance: Any) -> bool:
        return _projection(instance) == self._expected

    def has_changes(self) -> bool:
        return _projection(self.staged) != self._expected

    def publish(self, instance: Any, *, verified: bool = False) -> None:
        """Publish the staged aggregate after the caller fenced the live state.

        ``verified=True`` lets a commit path that already ran ``matches`` inside
        the authority/state gate skip the second full projection diff; callers
        that have not fenced the instance must leave it false.
        """
        if not verified and not self.matches(instance):
            raise ValueError("game changed during transaction planning")
        instance.replace_persisted_state_from(self.staged)

    def rollback(self, instance: Any) -> None:
        instance.replace_persisted_state_from(self.before)

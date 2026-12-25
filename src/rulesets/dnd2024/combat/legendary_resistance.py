"""GM decision window and replay for Legendary Resistance (GAP-31).

A monster with ``legendary_resistance`` may turn a failed saving throw into a
success at the cost of one use.  That is a choice, not an automatic trait: the
authoritative resolver records every die roll up to the failed save, aborts
before the failure consequences are computed, and hands the table a GM-only
``legendary_resistance`` pending decision.  Resolving the window replays the
original intent on a private fork with the recorded dice and the chosen ruling,
so the seen roll is never rerolled and both branches share one settlement path.

Direct calls to ``_saving_throw_check`` outside ``resolve_intent`` keep the old
automatic behaviour: they are unit-level probes, not an authoritative intent.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from contextvars import ContextVar, Token
from copy import deepcopy
from typing import Any

from .primitives import (
    LEGENDARY_RESISTANCE_DEFAULT_PER_DAY,
    CombatIntentError,
    trait_ids,
    trait_params,
)

LEGENDARY_RESISTANCE_DECISION = "legendary_resistance"
DECISION_OPTIONS = ("use", "decline")


def resolves_lr_pending(
    combat: Mapping[str, Any], intent: Mapping[str, Any],
) -> bool:
    """Whether a ``decision.resolve`` intent answers a pending LR offer."""

    decision_id = str(intent.get("decision_id") or "")
    return bool(decision_id) and any(
        isinstance(item, dict)
        and item.get("decision_id") == decision_id
        and item.get("kind") == LEGENDARY_RESISTANCE_DECISION
        for item in combat.get("pending_decisions") or []
    )

_COUNTER: ContextVar[list[int] | None] = ContextVar(
    "legendary_resistance_counter", default=None,
)
_RULINGS: ContextVar[dict[int, str]] = ContextVar(
    "legendary_resistance_rulings", default={},
)


class LegendaryResistancePending(Exception):
    """Raised inside event computation when a failed save needs a GM ruling."""

    def __init__(
        self, *, actor_id: str, check: dict[str, Any], per_day: int,
        remaining: int, offer_index: int,
    ) -> None:
        super().__init__("legendary resistance decision pending")
        self.actor_id = actor_id
        self.check = check
        self.per_day = per_day
        self.remaining = remaining
        self.offer_index = offer_index


class RecordingRng:
    """Record every die this resolution asks for (flat, in call order).

    Wraps the authoritative RNG provided by ``resolve_intent``; anything this
    class does not implement (``defer_context`` / ``defer_mark`` /
    ``snapshot_log`` / ``freeze`` / ``random`` used by the d20-defer window
    plumbing) is delegated to the wrapped stream.  When a new RNG method is
    added to the combat path, verify it is delegated here or implemented.
    """

    __slots__ = ("_rng", "_log")

    def __init__(self, rng: Any, log: list[int] | None = None) -> None:
        self._rng = rng
        self._log = log if log is not None else []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._rng, name)

    @property
    def log(self) -> list[int]:
        return self._log

    def for_actor(self, actor_id: str) -> Any:
        parent = getattr(self._rng, "for_actor", None)
        if not callable(parent):
            # Preserve a plain Random's non-splitting behaviour: ``dice_for``
            # only splits streams when the stream exposes ``for_actor``.
            return self
        return RecordingRng(parent(actor_id), self._log)

    def randint(self, a: int, b: int) -> int:
        value = int(self._rng.randint(a, b))
        self._log.append(value)
        return value


class ReplayRng:
    """Replay a recorded prefix, then draw fresh dice from the real stream.

    Same delegation note as :class:`RecordingRng`: unknown stream methods are
    forwarded to the wrapped RNG so d20-defer metadata stays reachable.
    """

    __slots__ = ("_rng", "_log", "_cursor")

    def __init__(
        self, rng: Any, log: list[int] | None = None,
        cursor: list[int] | None = None,
    ) -> None:
        self._rng = rng
        self._log = log if log is not None else []
        self._cursor = cursor if cursor is not None else [0]

    def __getattr__(self, name: str) -> Any:
        return getattr(self._rng, name)

    @property
    def log(self) -> list[int]:
        return self._log

    def for_actor(self, actor_id: str) -> Any:
        parent = getattr(self._rng, "for_actor", None)
        if not callable(parent):
            return self
        return ReplayRng(parent(actor_id), self._log, self._cursor)

    def randint(self, a: int, b: int) -> int:
        index = self._cursor[0]
        if index < len(self._log):
            value = int(self._log[index])
            self._cursor[0] = index + 1
            return value
        value = int(self._rng.randint(a, b))
        self._log.append(value)
        self._cursor[0] = index + 1
        return value


def begin_offer() -> tuple[Token[Any], Token[Any]]:
    """Open an authoritative resolution: failed LR saves become windows."""

    rulings = dict(_RULINGS.get() or {})
    return (_COUNTER.set([0]), _RULINGS.set(rulings))


def end_offer(tokens: tuple[Token[Any], Token[Any]]) -> None:
    counter_token, ruling_token = tokens
    _RULINGS.reset(ruling_token)
    _COUNTER.reset(counter_token)


def current_rulings() -> list[dict[str, Any]]:
    return [
        {"index": index, "option": option}
        for index, option in sorted((_RULINGS.get() or {}).items())
    ]


def legendary_resistance_outcome(
    actor: dict[str, Any], actor_id: str, failed: bool,
    check_event: dict[str, Any], events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Decide what a failed save does for one ``legendary_resistance`` holder.

    Outside an authoritative resolution (the counter is absent) the trait keeps
    its historical automatic behaviour.  Inside one it either follows a
    recorded ruling or raises :class:`LegendaryResistancePending`.
    """

    if not failed:
        return {"used": False, "remaining": 0, "declined": False}
    traits = actor.get("traits")
    if "legendary_resistance" not in trait_ids(traits):
        return {"used": False, "remaining": 0, "declined": False}
    per_day = int(
        trait_params(traits, "legendary_resistance").get(
            "per_day", LEGENDARY_RESISTANCE_DEFAULT_PER_DAY,
        ) or LEGENDARY_RESISTANCE_DEFAULT_PER_DAY
    )
    used = int(
        ((actor.get("usage") or {}).get("trait:legendary_resistance") or {})
        .get("used", 0) or 0
    )
    if used >= per_day:
        return {"used": False, "remaining": 0, "declined": False}
    counter = _COUNTER.get()
    if counter is None:
        events.append({
            "type": "dnd2024.legendary_resistance.spent",
            "actor_id": actor_id, "per_day": per_day,
        })
        return {"used": True, "remaining": per_day - used - 1, "declined": False}
    index = counter[0]
    counter[0] = index + 1
    option = (_RULINGS.get() or {}).get(index)
    if option is None:
        raise LegendaryResistancePending(
            actor_id=actor_id,
            check=deepcopy(check_event),
            per_day=per_day,
            remaining=per_day - used,
            offer_index=index,
        )
    if option == "use":
        events.append({
            "type": "dnd2024.legendary_resistance.spent",
            "actor_id": actor_id, "per_day": per_day,
        })
        return {"used": True, "remaining": per_day - used - 1, "declined": False}
    return {"used": False, "remaining": per_day - used, "declined": True}


def make_pending_decision(
    source_intent: dict[str, Any], request_id: str,
    signal: LegendaryResistancePending, rng_log: list[int], gm_uid: str,
    *, deferred_resolved: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    decision: dict[str, Any] = {
        "decision_id": (
            f"legendary-resistance:{request_id}:{signal.offer_index}"
        ),
        "kind": LEGENDARY_RESISTANCE_DECISION,
        "surface": "saving_throw",
        "actor_id": signal.actor_id,
        "target_id": signal.actor_id,
        "assigned_to": gm_uid,
        "options": list(DECISION_OPTIONS),
        "check": deepcopy(signal.check),
        "remaining": signal.remaining,
        "per_day": signal.per_day,
        "offer_index": signal.offer_index,
        "rulings": current_rulings(),
        "source_intent": deepcopy(source_intent),
        "rng_log": [int(value) for value in rng_log],
    }
    if deferred_resolved:
        decision["deferred_resolved"] = deepcopy(deferred_resolved)
    return decision


def pending_result(
    source_intent: dict[str, Any], request_id: str, request_type: str,
    expected_version: int, batch_id: str, submitted_event: dict[str, Any],
    signal: LegendaryResistancePending, rng_log: list[int],
    gm_uid: str, source_ref: str, *,
    deferred_resolved: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The response of the original intent: no effects yet, only the window."""

    decision = make_pending_decision(
        source_intent, request_id, signal, rng_log, gm_uid,
        deferred_resolved=deferred_resolved,
    )
    expected = int(expected_version)
    events = [
        deepcopy(submitted_event),
        {"type": "dnd2024.decision.pending", **deepcopy(decision)},
    ]
    batch = {
        "batch_id": batch_id,
        "intent_id": request_id,
        "intent_type": request_type,
        "expected_version": expected,
        "result_version": expected + 1,
        "events": events,
        "source_ref": source_ref,
    }
    return {"ok": True, "event_batch": batch, "pending_decision": decision}


def lr_pending_response(
    source_intent: dict[str, Any], request_id: str, request_type: str,
    expected_version: int, batch_id: str, submitted_event: dict[str, Any],
    signal: LegendaryResistancePending, rng_log: list[int],
    gm_uid: str, source_ref: str, *,
    events_only: bool = False, defer_ctx: Any = None,
) -> dict[str, Any] | None:
    """Build the LR response, or ``None`` when an earlier d20 defer already won."""

    if defer_ctx is not None and defer_ctx.pending_decision is not None:
        return None
    deferred_resolved = (
        deepcopy(defer_ctx.resolved_history)
        if defer_ctx is not None and defer_ctx.resolved_history
        else None
    )
    result = pending_result(
        source_intent, request_id, request_type, expected_version, batch_id,
        submitted_event, signal, rng_log, gm_uid, source_ref,
        deferred_resolved=deferred_resolved,
    )
    if events_only:
        return {
            "ok": True,
            "events": result["event_batch"]["events"],
            "pending_decision": result["pending_decision"],
        }
    return result


def dispatch_with_lr_offer(
    dispatch_fn: Any, *, rng: Any, intent: dict[str, Any],
    intent_id: str, intent_type: str, expected: int, batch_id: str,
    submitted_event: dict[str, Any], gm_uid: str, source_ref: str,
    events_only: bool = False, defer_ctx: Any = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Run ``dispatch_fn(recorder)`` inside one LR offer scope."""

    recorder = RecordingRng(rng)
    token = begin_offer()
    try:
        return dispatch_fn(recorder), None
    except LegendaryResistancePending as signal:
        lr_res = lr_pending_response(
            intent, intent_id, intent_type, expected, batch_id,
            submitted_event, signal, recorder.log, gm_uid, source_ref,
            events_only=events_only, defer_ctx=defer_ctx,
        )
        return None, lr_res
    finally:
        end_offer(token)


def finish_legendary_resistance(
    engine: Any, instance: Any, combat: dict[str, Any],
    decision: dict[str, Any], option: str, rng: Any,
) -> list[dict[str, Any]]:
    """Resolve one LR window by replaying the original intent on a fork."""

    option = str(option or "")
    events: list[dict[str, Any]] = [{
        "type": "dnd2024.decision.cleared",
        "decision_id": decision["decision_id"],
        "option": option,
    }]
    if option not in DECISION_OPTIONS:
        raise CombatIntentError("legendary resistance option is invalid")
    offer_index = int(decision.get("offer_index", 0) or 0)
    rulings = {
        int(row.get("index", 0)): str(row.get("option") or "")
        for row in decision.get("rulings") or []
        if isinstance(row, dict)
    }
    rulings[offer_index] = option
    from src.engine.modules import ruleset_runtime
    from src.engine.staged_transaction import fork_domain_state

    shadow = fork_domain_state(instance)
    shadow_state = ruleset_runtime.state(shadow)
    shadow_combat = shadow_state["combat"]
    shadow_combat["pending_decisions"] = [
        item for item in shadow_combat.get("pending_decisions") or []
        if item.get("decision_id") != decision["decision_id"]
    ]
    replay_intent = deepcopy(decision.get("source_intent") or {})
    # 链式窗口里 source_intent 是上一次重放的意图；直接用 decision_id 拼后缀
    # 会随窗口数超长（intent_id 上限 120）。摘要让每层重放 id 既唯一又定长。
    digest = hashlib.sha1(
        str(decision["decision_id"]).encode("utf-8"),
    ).hexdigest()[:16]
    replay_intent["intent_id"] = f"lr-replay:{digest}"
    replay_intent["expected_version"] = int(shadow_state.get("version", 0) or 0)
    replay_rng: Any = ReplayRng(rng, list(decision.get("rng_log") or []))
    deferred = decision.get("deferred_resolved")
    if isinstance(deferred, list) and deferred:
        from .d20_defer import DeferContext, RecordingRng as DeferRecordingRng

        history = [dict(item) for item in deferred if isinstance(item, dict)]
        if history:
            defer_ctx = DeferContext("record", deepcopy(replay_intent))
            defer_ctx.resolved_history = history
            defer_ctx.resolved_entries = {
                int(item["seq"]): item for item in history
            }
            defer_rng = DeferRecordingRng(replay_rng, context=defer_ctx)
            defer_ctx.recorder = defer_rng
            replay_rng = defer_rng
    token = _RULINGS.set(dict(rulings))
    try:
        result = engine.resolve_intent(shadow, replay_intent, replay_rng)
    finally:
        _RULINGS.reset(token)
    if not result.get("ok"):
        raise CombatIntentError(
            str(result.get("error") or "legendary resistance replay failed")
        )
    replayed = list((result.get("event_batch") or {}).get("events") or [])
    if replayed and replayed[0].get("type") == "intent.submitted":
        replayed = replayed[1:]
    return [*events, *replayed]

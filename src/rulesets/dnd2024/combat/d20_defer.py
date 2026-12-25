"""Deferred D20 window plumbing: record RNG calls and replay an intent.

A Heroic Inspiration / Halfling Luck window on a generic saving throw or a
spell attack roll is opened deep inside an intent's event production.  Rather
than teaching every caller how to resume half-way through its loop, the
intent is recorded (only RNG values are needed) and, once the decision is
answered, replayed from scratch with the chosen d20 face substituted.  The
first attempt is discarded before any event is returned, so no cost or
consequence lands before the window is resolved.
"""

from __future__ import annotations

from typing import Any


class DeferContext:
    """Per-resolution state for recorded/replayed D20 window checks."""

    __slots__ = (
        "mode", "intent", "pending_decision", "recorder", "seq",
        "resolved_entries", "resolved_history",
    )

    def __init__(self, mode: str, intent: dict[str, Any]) -> None:
        self.mode = mode
        self.intent = intent
        self.pending_decision: dict[str, Any] | None = None
        self.recorder: Any = None
        self.seq = 0
        self.resolved_entries: dict[int, dict[str, Any]] = {}
        self.resolved_history: list[dict[str, Any]] = []

    def next_seq(self) -> int:
        self.seq += 1
        return self.seq


class _RecordingState:
    __slots__ = ("base", "prefix", "overrides", "log", "pos", "frozen", "context")

    def __init__(
        self, base: Any, prefix: list[int] | None = None,
        overrides: dict[int, int] | None = None, context: DeferContext | None = None,
    ) -> None:
        self.base = base
        self.prefix = list(prefix) if prefix is not None else None
        self.overrides = dict(overrides or {})
        self.log: list[int] = []
        self.pos = 0
        self.frozen = False
        self.context = context

    def stream(self, scope: str | None) -> Any:
        base = self.base
        for_actor = getattr(base, "for_actor", None)
        if callable(for_actor) and scope:
            return for_actor(scope)
        return base


class _RngView:
    __slots__ = ("_state", "_scope")

    def __init__(self, state: _RecordingState, scope: str | None = None) -> None:
        self._state = state
        self._scope = scope

    @property
    def defer_context(self) -> DeferContext | None:
        return self._state.context

    def for_actor(self, actor_id: str) -> _RngView:
        return _RngView(self._state, str(actor_id))

    def defer_mark(self) -> int:
        return len(self._state.log)

    def snapshot_log(self) -> list[int]:
        return list(self._state.log)

    def freeze(self) -> None:
        self._state.frozen = True

    def randint(self, a: int, b: int) -> int:
        state = self._state
        low = int(a)
        high = int(b)
        if state.frozen:
            # The surrounding resolution is about to be discarded: never
            # advance the caller's entropy stream after a window was opened.
            return low
        idx = state.pos
        state.pos += 1
        if state.prefix is not None and idx < len(state.prefix):
            value = int(state.overrides.get(idx, state.prefix[idx]))
        else:
            value = int(state.stream(self._scope).randint(low, high))
        if idx == len(state.log):
            state.log.append(value)
        else:
            state.log[idx] = value
        return value

    def random(self) -> float:
        state = self._state
        if state.frozen:
            return 0.0
        return float(state.stream(self._scope).random())


class RecordingRng(_RngView):
    """A root RNG wrapper that records values, optionally replaying a prefix."""

    __slots__ = ()

    def __init__(
        self, base: Any, *, prefix: list[int] | None = None,
        overrides: dict[int, int] | None = None,
        context: DeferContext | None = None,
    ) -> None:
        super().__init__(
            _RecordingState(base, prefix=prefix, overrides=overrides, context=context),
        )


def defer_context_of(rng: Any) -> DeferContext | None:
    ctx = getattr(rng, "defer_context", None)
    return ctx if isinstance(ctx, DeferContext) else None


def ensure_defer_recording(
    rng: Any, intent: dict[str, Any],
) -> tuple[DeferContext, Any]:
    """Reuse an active defer context or wrap ``rng`` in a fresh recorder."""

    existing = defer_context_of(rng)
    if existing is not None:
        return existing, rng
    ctx = DeferContext("record", intent)
    recorder = RecordingRng(rng, context=ctx)
    ctx.recorder = recorder
    return ctx, recorder


def make_intent_result(
    intent_id: str, intent_type: str, expected: int, batch_id: str,
    events: list[dict[str, Any]], pending: dict[str, Any] | None, source_ref: str,
) -> dict[str, Any]:
    """Build the standard ``resolve_intent`` response envelope."""

    return {
        "ok": True,
        "event_batch": {
            "batch_id": batch_id,
            "intent_id": intent_id, "intent_type": intent_type,
            "expected_version": expected, "result_version": expected + 1,
            "events": events,
            "source_ref": source_ref,
        },
        "pending_decision": pending,
    }


def deferred_pending_result(
    intent_id: str, intent_type: str, expected: int, batch_id: str,
    pending: dict[str, Any], source_ref: str,
) -> dict[str, Any]:
    """Wrap a deferred d20 pending decision as the intent's only event."""

    return make_intent_result(
        intent_id, intent_type, expected, batch_id,
        [{"type": "dnd2024.decision.pending", **pending}], pending, source_ref,
    )


def mark_rng(rng: Any) -> int | None:
    marker = getattr(rng, "defer_mark", None)
    if not callable(marker):
        return None
    value = marker()
    return value if isinstance(value, int) and not isinstance(value, bool) else None

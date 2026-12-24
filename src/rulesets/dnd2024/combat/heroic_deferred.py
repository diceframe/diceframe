"""Heroic Inspiration / Halfling Luck windows that replay the owning intent.

The save-action, skill, concentration and repeat-save surfaces already hand a
small settlement dictionary to their finishers.  The remaining D20 surfaces
(generic saving throws and spell attack rolls) live inside larger intents;
this mixin records the roll sequence until the window opens, then replays the
intent after the decision with the chosen d20 face substituted.  Nothing from
the first attempt is emitted, so no cost or consequence lands before the
player answers.
"""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any

from .d20_defer import DeferContext, RecordingRng, defer_context_of

CHECK_WINDOW_KIND = "check_window"


class CombatHeroicDeferredMixin:
    """Deferred D20 reroll windows for generic saves and spell attacks."""

    __slots__ = ()

    if TYPE_CHECKING:
        def _intent_events(
            self, instance: Any, intent: dict[str, Any], rng: Any,
        ) -> tuple[list[dict[str, Any]], dict[str, Any] | None]: ...
        def _d20_reroll_offer(
            self, instance: Any, owner_actor_id: str, *, rolls: list[int],
            roll_id: str, surface: str, settlement: dict[str, Any],
            check: dict[str, Any] | None = None, target_id: str = "",
            allow_inspiration: bool = True, natural: int | None = None,
        ) -> dict[str, Any] | None: ...
        @staticmethod
        def _heroic_stamp_reroll(
            event: dict[str, Any], reroll: dict[str, Any], roll_id: str,
        ) -> None: ...

    @staticmethod
    def _stamp_payload(entry: dict[str, Any]) -> dict[str, Any]:
        return {
            "old_rolls": list(entry.get("old_rolls") or []),
            "rolls": list(entry.get("new_rolls") or []),
            "die_index": int(entry.get("die_index") or 0),
            "window_id": str(entry.get("window_id") or ""),
            "source": str(entry.get("source") or ""),
            "owner": str(entry.get("owner") or ""),
            "luck": bool(entry.get("luck")),
            "stamp_suffix": "lk" if entry.get("luck") else "hi",
        }

    def _deferred_stamp_check(
        self, rng: Any, seq: int | None, check_event: dict[str, Any],
    ) -> None:
        ctx = defer_context_of(rng)
        if ctx is None or seq is None:
            return
        entry = ctx.resolved_entries.get(int(seq))
        if entry is None or not entry.get("spent"):
            return
        self._heroic_stamp_reroll(
            check_event, self._stamp_payload(entry),
            str(entry.get("old_roll_id") or ""),
        )

    def _deferred_after_check(
        self, instance: Any, rng: Any, actor_id: str,
        check_event: dict[str, Any], surface: str,
        positions: list[int | None], seq: int | None,
        *, roll_id: str = "", target_id: str = "", stamp_event: bool = True,
    ) -> None:
        """Stamp a resolved replay check or open the next deferred window."""

        ctx = defer_context_of(rng)
        if ctx is None or seq is None:
            return
        entry = ctx.resolved_entries.get(int(seq))
        if entry is not None:
            if stamp_event and entry.get("spent"):
                self._deferred_stamp_check(rng, seq, check_event)
            return
        if ctx.pending_decision is not None:
            return
        if (
            check_event.get("auto_failed") or check_event.get("auto_succeeded")
            or check_event.get("legendary_resistance") is not None
        ):
            return
        rolls = [int(value) for value in check_event.get("rolls") or []]
        if not rolls or len(positions) != len(rolls):
            return
        if any(not isinstance(pos, int) or isinstance(pos, bool) for pos in positions):
            return
        base_roll_id = roll_id or str(check_event.get("roll_id") or "")
        if not base_roll_id:
            return
        recorder = ctx.recorder
        if recorder is None:
            return
        settlement = {
            "intent": deepcopy(ctx.intent),
            "log": recorder.snapshot_log(),
            "window_seq": int(seq),
            "d20_positions": [int(pos) for pos in positions if isinstance(pos, int)],
            "resolved": deepcopy(ctx.resolved_history),
            "surface": surface,
        }
        allow_inspiration = not bool(check_event.get("success", False))
        if any(
            item.get("spent") and not item.get("luck")
            for item in ctx.resolved_history
        ):
            # A Heroic Inspiration spent by an earlier window in this
            # resolution has not been reduced into canonical state yet.
            allow_inspiration = False
        natural = check_event.get("natural")
        offer = self._d20_reroll_offer(
            instance,
            actor_id,
            rolls=rolls,
            roll_id=base_roll_id,
            surface=surface,
            settlement=deepcopy(settlement),
            check=check_event,
            target_id=target_id or actor_id,
            allow_inspiration=allow_inspiration,
            natural=natural if isinstance(natural, int) and not isinstance(natural, bool) else None,
        )
        if offer is None:
            return
        offer["settlement"] = settlement
        ctx.pending_decision = offer
        recorder.freeze()

    def _finish_deferred_reroll_window(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any], events: list[dict[str, Any]],
        reroll: dict[str, Any], root_rng: Any,
    ) -> list[dict[str, Any]]:
        del combat, intent
        settlement = deepcopy(decision.get("settlement") or {})
        original = settlement.get("intent")
        if not isinstance(original, dict) or not original:
            return events
        entry = {
            "seq": int(settlement.get("window_seq") or 0),
            "old_rolls": list(reroll["old_rolls"]),
            "new_rolls": list(reroll["rolls"]),
            "die_index": int(reroll["die_index"]),
            "window_id": str(reroll["window_id"]),
            "source": str(reroll["source"]),
            "owner": str(reroll.get("owner") or ""),
            "luck": bool(reroll["luck"]),
            "spent": bool(reroll["spent"]),
            "old_roll_id": str(decision.get("roll_id") or ""),
            "d20_positions": [
                int(pos) for pos in (settlement.get("d20_positions") or [])
            ],
        }
        history = [dict(item) for item in (settlement.get("resolved") or [])]
        history.append(entry)
        log = [int(value) for value in (settlement.get("log") or [])]
        overrides: dict[int, int] = {}
        for item in history:
            if not item.get("spent"):
                continue
            positions = item.get("d20_positions") or []
            faces = item.get("new_rolls") or []
            for index, pos in enumerate(positions):
                if index < len(faces) and 0 <= int(pos) < len(log):
                    overrides[int(pos)] = int(faces[index])
        ctx = DeferContext("replay", deepcopy(original))
        ctx.resolved_history = history
        ctx.resolved_entries = {int(item["seq"]): item for item in history}
        replay = RecordingRng(root_rng, prefix=log, overrides=overrides, context=ctx)
        ctx.recorder = replay
        replayed, _ = self._intent_events(instance, deepcopy(original), replay)
        if ctx.pending_decision is not None:
            return [
                *events,
                {"type": "dnd2024.decision.pending", **ctx.pending_decision},
            ]
        rows = list(replayed)
        for index, event in enumerate(rows):
            if event.get("type") == "intent.submitted":
                rows.pop(index)
                break
        return [*events, *rows]

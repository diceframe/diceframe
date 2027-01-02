"""Named deterministic policy for the ``rules_auto`` control mode (A04).

The existing automatic ladder in
:mod:`src.rulesets.dnd2024.combat.availability` is the single implementation.
This module gives that behaviour an explicit name -- ``RulesAutoPolicy`` -- so
later control-plane work can refer to "the deterministic policy" without
inventing a second ladder.  It is deliberately a thin facade: no control-mode
routing, no new default behaviour, no model calls.
"""

from __future__ import annotations

from typing import Any


class RulesAutoPolicy:
    """Thin named facade over the D&D 2024 automatic ladder.

    The hosting object must expose the ladder implementation as
    ``rules_auto_intent(instance)`` (``CombatAvailabilityMixin``).  Calling
    ``next_intent`` is read-only: it declares an intent through the same
    authoritative chain as a player action; it never mutates state.
    """

    __slots__ = ("_engine",)

    def __init__(self, engine: Any) -> None:
        ladder = getattr(engine, "rules_auto_intent", None)
        if not callable(ladder):
            raise TypeError(
                "RulesAutoPolicy requires an engine exposing rules_auto_intent()"
            )
        self._engine = engine

    def next_intent(self, instance: Any) -> dict[str, Any] | None:
        """Return the next bounded ``rules_auto`` intent, or ``None`` when the
        ladder stops (no active combat / human seat / nothing left to do)."""

        return self._engine.rules_auto_intent(instance)

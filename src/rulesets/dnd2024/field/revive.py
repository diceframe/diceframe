"""Out-of-combat (field) semantics for the revive spell family (R1/R2).

The five revival spells share one shape: restore a dead player, optionally
cleanse a condition, and optionally attach a long-rest penalty or rebuild the
body.  ``raise_dead`` and ``resurrection`` settle end to end since R2: the
−4 D20 penalty with long-rest decay, the 365-day caster cost and the death
window all have consumers now.  ``reincarnate`` (new body) and
``true_resurrection`` (summoned by name) still declare semantics this engine
cannot settle, so they stay rejected whole.

- :data:`REVIVE_SEMANTICS` — what each spell must do (data, not branches);
- :data:`IMPLEMENTED_KEYS` — which semantics the engine can settle today.

A spell is settled only when *every* semantic it declares is implemented. Any
unimplemented key rejects the cast outright, so a partial revival can never be
silently downgraded. New keys are added here first, then taught to the engine.

Keeping the table in code (rather than a new template catalog file) is
deliberate: five rows is below the point where externalising earns its
schema, loader, and migration surface. Revisit when the exploration effect
surface grows beyond revival.
"""

from __future__ import annotations

from typing import Any

MINUTES_PER_DAY = 1440
DAYS_PER_YEAR = 365
MINUTES_PER_YEAR = MINUTES_PER_DAY * DAYS_PER_YEAR

#: The penalty a revive spell applies to every D20 Test, and its rest decay.
REVIVE_PENALTY = 4
LONG_REST_DECAY = 1
#: ``resurrection`` taxes the caster when the target has been dead >= 365 days.
RESURRECTION_TAX_MINUTES = MINUTES_PER_YEAR
#: Death windows: ``raise_dead`` 10 days, ``resurrection`` 100 years.
RAISE_DEAD_MAX_DEAD_MINUTES = 10 * MINUTES_PER_DAY
RESURRECTION_MAX_DEAD_MINUTES = 100 * MINUTES_PER_YEAR

REVIVE_SEMANTICS: dict[str, dict[str, Any]] = {
    "spell:revivify": {"hp": 1},
    "spell:raise_dead": {
        "hp": 1, "cleanse": ("poisoned",), "penalty": "minus4_rest_decay",
        "max_dead_minutes": RAISE_DEAD_MAX_DEAD_MINUTES,
    },
    "spell:resurrection": {
        "hp": "full", "cleanse": ("poisoned",),
        "penalty": "minus4_rest_decay", "caster_cost": "resurrection_tax",
        "max_dead_minutes": RESURRECTION_MAX_DEAD_MINUTES,
    },
    # Body reconstruction is out of scope for R1/R2.
    "spell:reincarnate": {"new_body": True},
    # Summoning by name targets a creature outside the entity registry.
    "spell:true_resurrection": {"hp": "full", "summon_by_name": True},
}

# Semantic keys the exploration engine can settle deterministically today.
IMPLEMENTED_KEYS = frozenset({
    "hp", "cleanse", "penalty", "caster_cost", "max_dead_minutes",
})
# ``cleanse`` values implemented so far.
IMPLEMENTED_CLEANSES = frozenset({"poisoned"})
IMPLEMENTED_PENALTIES = frozenset({"minus4_rest_decay"})
IMPLEMENTED_CASTER_COSTS = frozenset({"resurrection_tax"})
UNSUPPORTED_MESSAGE = "this form of revival is not supported yet"


def revive_definition(spell_ref: str) -> dict[str, Any] | None:
    """Return the declared semantics for a revive spell, or ``None``."""

    return REVIVE_SEMANTICS.get(spell_ref)


def is_fully_implemented(definition: dict[str, Any]) -> bool:
    """Whether every declared semantic can be settled without guessing."""

    for key, value in definition.items():
        if key not in IMPLEMENTED_KEYS:
            return False
        if key == "hp":
            if value != "full" and (isinstance(value, bool) or not isinstance(value, int)):
                return False
        elif key == "cleanse":
            cleanses = {str(item) for item in value or ()}
            if not cleanses.issubset(IMPLEMENTED_CLEANSES):
                return False
        elif key == "penalty":
            if str(value) not in IMPLEMENTED_PENALTIES:
                return False
        elif key == "caster_cost":
            if str(value) not in IMPLEMENTED_CASTER_COSTS:
                return False
        elif key == "max_dead_minutes":
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                return False
    return True


def revive_events(
    target_id: str, definition: dict[str, Any], max_hp: int,
) -> list[dict[str, Any]]:
    """Events that settle a fully implemented revive definition.

    ``condition.removed`` (cleanse) precedes ``character.revived``; the reducer
    removes the death states itself, so only the extra cleanses are emitted.
    ``hp: "full"`` resolves to the target's maximum because the reducer clamps
    to a positive integer and rejects non-numeric payloads.  A definition with
    ``penalty`` writes the penalty onto the revived event (Revivify's shape
    stays exactly what it was).
    """

    events: list[dict[str, Any]] = []
    for condition in definition.get("cleanse") or ():
        events.append({
            "type": "condition.removed", "target_id": target_id,
            "condition": str(condition),
        })
    hp = definition["hp"]
    if hp == "full":
        hp = max(1, int(max_hp or 0))
    revived: dict[str, Any] = {
        "type": "dnd2024.character.revived", "actor_id": target_id, "hp": int(hp),
    }
    if definition.get("penalty") == "minus4_rest_decay":
        revived["revive_penalty"] = REVIVE_PENALTY
    events.append(revived)
    return events

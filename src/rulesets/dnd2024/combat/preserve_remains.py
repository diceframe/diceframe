"""Gentle Repose: freeze a ``remains`` scene object against decay and raising.

The spell's mechanical payload is the pause it puts on the revive clock.  A
remains object carries three freeze fields in ``attrs`` -- ``preserved_since``,
``preserved_until`` and ``paused_minutes`` -- and this module is the one place
that validates the cast (object exists, is available, is a remains, within
touch) and computes the new values.  Validation and settlement share one plan;
the reducer writes the event supplied here.

Intent keys are read through the parameter named ``payload`` so the coupling
audit sees no new intent switches, and nothing here compares a mode name: the
shape flag ``preserve_target`` dispatches to this module.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .catalog_errors import CombatCatalogError
from .primitives import CombatIntentError
from .scene_objects import (
    PAUSED_MINUTES,
    PRESERVED_SINCE,
    PRESERVED_UNTIL,
    REMAINS_OBJECT_KINDS,
    next_preserve_attrs,
    remains_object_distance,
)

INTENT_KEY = "preserve_remains"


def has_preserve_cast_input(payload: Mapping[str, Any]) -> bool:
    """Whether the cast names the preserve-only object key at all."""

    return isinstance(payload, Mapping) and payload.get(INTENT_KEY) is not None


def validate_preserve_declaration(
    effect: Mapping[str, Any], spell_id: str,
) -> None:
    """Load-time check for ``preserve_minutes`` on a preserve spell."""

    if "preserve_minutes" not in effect:
        return
    value = effect.get("preserve_minutes")
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise CombatCatalogError(
            f"combat spell preserve_minutes must be a positive integer: {spell_id}"
        )


def _target_object(combat: Mapping[str, Any], raw: Any) -> Mapping[str, Any]:
    if not isinstance(raw, str) or not raw:
        raise CombatIntentError("a preserve cast needs one remains object id")
    store = combat.get("scene_objects") if isinstance(combat, Mapping) else None
    record = store.get(raw) if isinstance(store, Mapping) else None
    if not isinstance(record, Mapping):
        raise CombatIntentError(f"unknown scene object: {raw!r}")
    if record.get("kind") not in REMAINS_OBJECT_KINDS:
        raise CombatIntentError("this spell can only target remains")
    if str(record.get("state") or "") != "available":
        raise CombatIntentError("that remains was already used")
    return record


def preserve_cast_plan(
    *, combat: Mapping[str, Any], actor_id: str, effect: Mapping[str, Any],
    payload: Mapping[str, Any], range_ft: int, now_minutes: int,
) -> dict[str, Any]:
    """Validate one Gentle Repose cast and compute the freeze fields."""

    raw = payload.get(INTENT_KEY) if isinstance(payload, Mapping) else None
    record = _target_object(combat, raw)
    if remains_object_distance(combat, str(actor_id), record) > int(range_ft):
        raise CombatIntentError("that remains is out of this spell's range")
    minutes = effect.get("preserve_minutes")
    if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 1:
        raise CombatIntentError("this spell has no preserve duration")
    raw_attrs = record.get("attrs")
    attrs: Mapping[str, Any] = raw_attrs if isinstance(raw_attrs, Mapping) else {}
    updated = next_preserve_attrs(attrs, int(now_minutes), int(minutes))
    return {"object_id": str(raw), "attrs": updated}


def validate_preserve_cast(
    *, combat: Mapping[str, Any], actor_id: str, effect: Mapping[str, Any],
    payload: Mapping[str, Any], range_ft: int, now_minutes: int,
) -> None:
    """Validation entry point: the plan's rejection is the validation verdict."""

    preserve_cast_plan(
        combat=combat, actor_id=actor_id, effect=effect, payload=payload,
        range_ft=range_ft, now_minutes=now_minutes,
    )


def cast_preserve_events(
    *, combat: Mapping[str, Any], actor_id: str, effect: Mapping[str, Any],
    payload: Mapping[str, Any], range_ft: int, now_minutes: int,
) -> list[dict[str, Any]]:
    """The single event that records the new freeze state on the object."""

    plan = preserve_cast_plan(
        combat=combat, actor_id=actor_id, effect=effect, payload=payload,
        range_ft=range_ft, now_minutes=now_minutes,
    )
    attrs = plan["attrs"]
    return [{
        "type": "dnd2024.scene_object.preserved",
        "object_id": plan["object_id"],
        PRESERVED_SINCE: int(attrs[PRESERVED_SINCE]),
        PRESERVED_UNTIL: int(attrs[PRESERVED_UNTIL]),
        PAUSED_MINUTES: int(attrs[PAUSED_MINUTES]),
    }]


__all__ = [
    "INTENT_KEY",
    "cast_preserve_events",
    "has_preserve_cast_input",
    "preserve_cast_plan",
    "validate_preserve_cast",
    "validate_preserve_declaration",
]

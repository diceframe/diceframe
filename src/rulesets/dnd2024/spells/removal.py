"""Chosen-condition removal primitive (Lesser Restoration).

Pure leaf: stdlib imports only.  A spell opts into this primitive by declaring
``remove_condition_choices`` on its ``spell_effects`` row; the catalog shape
table restricts that key to ``stabilize`` so no consumer compares mode names.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

REMOVE_CONDITION_CHOICES: tuple[str, ...] = (
    "blinded", "deafened", "paralyzed", "poisoned",
)


def normalise_remove_condition_codes(raw: Any) -> list[str]:
    """Validate an item's ``remove_condition`` condition list (closed set)."""

    if not isinstance(raw, list) or not raw:
        raise ValueError(
            "activation.effect.conditions must be a non-empty array"
        )
    codes: list[str] = []
    for code in raw:
        if not isinstance(code, str) or code not in REMOVE_CONDITION_CHOICES:
            raise ValueError(
                "activation.effect.conditions must list condition codes from: "
                + ", ".join(REMOVE_CONDITION_CHOICES)
            )
        if code in codes:
            raise ValueError(
                "activation.effect.conditions must not repeat a condition"
            )
        codes.append(code)
    return codes


def remove_condition_choices_of(effect: Any) -> tuple[str, ...]:
    """Return the declared closed-set choices (empty tuple when undeclared)."""

    if not isinstance(effect, Mapping):
        return ()
    raw = effect.get("remove_condition_choices")
    if not isinstance(raw, list):
        return ()
    return tuple(str(item) for item in raw if isinstance(item, str))


def remove_condition_refusal(
    effect: Any, payload: Mapping[str, Any], conditions: Mapping[str, Any],
) -> tuple[str, str] | None:
    """Validate the ``remove_condition`` pick against the target's conditions.

    Returns ``(code, english_message)`` or ``None`` when valid / not applicable.
    """

    choices = remove_condition_choices_of(effect)
    if not choices:
        if payload.get("remove_condition") is not None:
            return (
                "remove_condition_not_allowed",
                "this spell does not remove a chosen condition",
            )
        return None
    picked = payload.get("remove_condition")
    if not isinstance(picked, str) or picked not in choices:
        return (
            "remove_condition_invalid",
            "choose one condition declared by the spell to remove",
        )
    if picked not in conditions:
        return (
            "remove_condition_absent",
            "target does not have the chosen condition",
        )
    return None


def condition_removal_event(
    target_id: str, payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Build the three-key ``condition.removed`` event for the chosen code."""

    return {
        "type": "condition.removed",
        "target_id": str(target_id),
        "condition": str(payload.get("remove_condition") or ""),
    }


__all__ = [
    "REMOVE_CONDITION_CHOICES",
    "condition_removal_event",
    "normalise_remove_condition_codes",
    "remove_condition_choices_of",
    "remove_condition_refusal",
]

"""Permanent, study-gated effects declared by an item definition.

The SRD manuals and tomes raise one ability score by 2 (to a maximum of 30)
after 48 hours of study, and the item then loses its magic.  This module owns
the declaration vocabulary and its shape validation; the runtime reads the
numbers through :func:`validate_permanent_effect_declaration` instead of
restating "2", "30" or "48" anywhere else.

Like ``items.worn`` this is a leaf of the item package: it imports only the
ability id tuple from ``character.primitives`` (itself a leaf) and the shared
item error type, so the bundle load boundary can validate it without closing
an import cycle through ``combat.catalog``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..character.primitives import ABILITY_IDS
from .errors import ItemActivationError

PERMANENT_EFFECT_MODES = frozenset({"ability_increase"})

#: Payload keys per mode: the set must match **exactly**, like worn modes.
PERMANENT_EFFECT_MODE_KEYS: dict[str, frozenset[str]] = {
    "ability_increase": frozenset({
        "mode", "ability", "bonus", "maximum", "study_hours",
    }),
}

PERMANENT_ABILITIES = frozenset(ABILITY_IDS)

#: A single study step is a bounded increase; anything larger is a typo, not a
#: bonus.  The ceiling 30 is the D&D ability cap (same as ``worn.MAX_SET_ABILITY``).
MIN_PERMANENT_BONUS = 1
MAX_PERMANENT_BONUS = 10
MIN_PERMANENT_MAXIMUM = 1
MAX_PERMANENT_MAXIMUM = 30
#: 48 hours fits comfortably; a month of hours is the sanity ceiling.
MIN_STUDY_HOURS = 1
MAX_STUDY_HOURS = 24 * 30


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_permanent_effect_declaration(
    item: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Validate ``item.permanent_effect`` if present; return a normalized copy.

    Shape errors always raise, whoever shipped the bundle: the loader calls
    this for every item, and a declaration that cannot be read as one of the
    declared modes must fail before a player tries to study the item.  Whether
    the item *needs* a mechanism channel is the completeness policy in
    ``items.activation``; this function only answers "is what was written
    legal".
    """

    if not isinstance(item, Mapping):
        raise ItemActivationError("item must be an object")
    if "permanent_effect" not in item:
        return None
    value = item["permanent_effect"]
    if not isinstance(value, Mapping):
        raise ItemActivationError("permanent_effect must be an object")
    mode = value.get("mode")
    if mode not in PERMANENT_EFFECT_MODES:
        raise ItemActivationError(f"unknown permanent_effect mode: {mode!r}")
    allowed = PERMANENT_EFFECT_MODE_KEYS[mode]
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise ItemActivationError(f"unknown permanent_effect field: {unknown[0]}")
    missing = sorted(allowed - set(value))
    if missing:
        raise ItemActivationError(f"missing permanent_effect field: {missing[0]}")
    ability = value.get("ability")
    if ability not in PERMANENT_ABILITIES:
        raise ItemActivationError(f"unknown permanent_effect ability: {ability!r}")
    bonus = value.get("bonus")
    if not _is_int(bonus) or not MIN_PERMANENT_BONUS <= bonus <= MAX_PERMANENT_BONUS:
        raise ItemActivationError(
            "permanent_effect.bonus must be an integer from 1 to 10"
        )
    maximum = value.get("maximum")
    if (
        not _is_int(maximum)
        or not MIN_PERMANENT_MAXIMUM <= maximum <= MAX_PERMANENT_MAXIMUM
    ):
        raise ItemActivationError(
            "permanent_effect.maximum must be an integer from 1 to 30"
        )
    study_hours = value.get("study_hours")
    if (
        not _is_int(study_hours)
        or not MIN_STUDY_HOURS <= study_hours <= MAX_STUDY_HOURS
    ):
        raise ItemActivationError(
            "permanent_effect.study_hours must be an integer from 1 to 720"
        )
    return {
        "mode": str(mode),
        "ability": str(ability),
        "bonus": int(bonus),
        "maximum": int(maximum),
        "study_hours": int(study_hours),
    }

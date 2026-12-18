"""The declared reach of a ranged capability, read from one table.

S0-GEO14: a capability's reach lives in the declaring feature's ``parameters``
(prefixed keys for the Channel Divinity options) or on the capability itself
(``origin_limit_ft`` for a position target).  Before this module the same six
numbers and defaults were spelled in ``features/combat`` (projection),
``combat/divine_actions`` (settlement) and ``combat/ongoing_effects``
(Intimidating Presence) -- four copies that a content edit could silently
desynchronise.  This leaf module owns the id -> (parameter key, default) table;
callers supply only how to read a parameter.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

#: capability id -> (host feature parameter key, default feet).
#:
#: Only capabilities whose target is another creature (or a position) appear
#: here.  A capability with no target has no reach to declare; a melee strike
#: (``bonus_unarmed_strike``) takes its reach from the weapon, not from a
#: feature parameter, so it is deliberately absent and projects ``range_ft=0``.
CAPABILITY_RANGE_PARAMETERS: dict[str, tuple[str, int]] = {
    "gaze_of_two_minds": ("gaze_link_range_ft", 5),
    "lay_on_hands": ("target_range_ft", 5),
    "divine_spark": ("spark_target_range_ft", 30),
    "turn_undead": ("turn_target_range_ft", 30),
    "abjure_foes": ("target_range_ft", 60),
    "intimidating_presence": ("target_range_ft", 30),
    "preserve_life": ("target_range_ft", 30),
}


def capability_range_parameters(capability_id: str) -> tuple[str, int] | None:
    """The (parameter key, default) pair this capability declares, or ``None``."""

    return CAPABILITY_RANGE_PARAMETERS.get(str(capability_id or ""))


def _positive(value: Any, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return default
    return value


def capability_range_ft(
    capability_id: str, parameters: Mapping[str, Any],
) -> int:
    """The declared reach in feet, reading ``parameters`` directly."""

    entry = capability_range_parameters(capability_id)
    if entry is None:
        return 0
    key, default = entry
    return _positive(parameters.get(key), default)


def capability_range_lookup(
    capability_id: str, lookup: Callable[[str, int], Any],
) -> int:
    """The declared reach in feet, reading through ``lookup(key, default)``.

    ``lookup`` is the resolver's ``feature_value`` bound to the owning feature;
    the default reaches the resolver so a content declaration that omits the
    key still resolves to the same number the projection uses.
    """

    entry = capability_range_parameters(capability_id)
    if entry is None:
        return 0
    key, default = entry
    return _positive(lookup(key, default), default)

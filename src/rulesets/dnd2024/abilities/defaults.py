"""Built-in default ability declarations for migrated closed-set traits (S3).

``pack_tactics`` / ``magic_resistance`` / ``flyby`` are SRD monster traits that
used to be hardcoded in combat.  They are now ordinary ``passive`` rules that
the resolver appends, in :data:`MIGRATED_TRAIT_IDS` order, whenever a stat
block lists the trait and has no explicit rule row carrying that ``trait_id``.
An explicit row replaces the default instead of stacking with it.

These declarations are SRD behaviour: changing any of the three constants
changes 32 shipped SRD monsters (18 ``pack_tactics``, 7 ``magic_resistance``,
7 ``flyby``).  Edit them only together with the equivalence tests.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

#: Fixed default declaration order; also the closed set of trait ids that may
#: carry ``trait_id`` in ``ability_rules``.
MIGRATED_TRAIT_IDS = ("pack_tactics", "magic_resistance", "flyby")

PACK_TACTICS_DEFAULT: dict[str, Any] = {
    "id": "pack_tactics",
    "trait_id": "pack_tactics",
    "trigger": "passive",
    "when": {"roll": "attack", "requires": ["ally_within_5ft"]},
    "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
}

MAGIC_RESISTANCE_DEFAULT: dict[str, Any] = {
    "id": "magic_resistance",
    "trait_id": "magic_resistance",
    "trigger": "passive",
    "when": {"roll": "save", "against": "spell"},
    "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
}

FLYBY_DEFAULT: dict[str, Any] = {
    "id": "flyby",
    "trait_id": "flyby",
    "trigger": "passive",
    "effects": [{"modifier": {"opportunity_attacks": "none"}}],
}

DEFAULT_DECLARATIONS: dict[str, dict[str, Any]] = {
    "pack_tactics": PACK_TACTICS_DEFAULT,
    "magic_resistance": MAGIC_RESISTANCE_DEFAULT,
    "flyby": FLYBY_DEFAULT,
}


def default_rule(trait_id: str) -> dict[str, Any] | None:
    """A fresh copy of the built-in declaration for one migrated trait."""

    declaration = DEFAULT_DECLARATIONS.get(str(trait_id or ""))
    return deepcopy(declaration) if declaration is not None else None

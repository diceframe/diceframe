"""Load-time contract for ``healing`` spell declarations.

Heal adds fixed restoration with a flat per-slot increase and ended
conditions; Power Word Heal restores a target to full Hit Points and may let
a prone target spend its Reaction to stand.  None of that is a new mode: the
shape table admits the keys and this leaf validates their values so
``catalog`` does not grow another per-mode branch (nor import the engine
back into the catalog cluster).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from .catalog_errors import CombatCatalogError

#: Same faces ``catalog.DICE_RE`` accepts for spell formulas; kept local so
#: this leaf does not import the catalog back.
_SPELL_DICE_RE = re.compile(r"^[1-9]\d*d(?:4|6|8|10|12|20)(?:\+[1-9]\d*)?$")
#: A plain positive integer string ("70"): fixed healing, not dice.
_FLAT_HEALING_RE = re.compile(r"^[1-9]\d*$")
#: "all" means the target regains every missing Hit Point.
FULL_HEALING = "all"


def validate_healing_declaration(
    effect: Mapping[str, Any], spell_id: str,
) -> None:
    """Reject a malformed healing declaration at load time.

    The shape table admits the ``healing`` key only on the healing mode, so
    the key's presence is what marks this effect as a healing spell (same
    convention as ``construct_declarations``).  Each accepted form of
    ``healing`` names exactly which scaling keys it consumes, so a declared
    key can never be dropped silently by the resolver:

    * ``"all"`` -- no dice to maximize and no upcast/ability bonus;
    * flat integer -- ``upcast_flat`` only (``upcast_healing`` is dice);
    * dice formula -- ``upcast_healing`` only (``upcast_flat`` is flat).
    """

    if "healing" not in effect:
        return
    healing = effect.get("healing")
    if not isinstance(healing, str) or not healing:
        raise CombatCatalogError(f"combat spell healing is invalid: {spell_id}")
    if healing == FULL_HEALING:
        for key in ("upcast_healing", "upcast_flat", "add_spell_ability"):
            if effect.get(key):
                raise CombatCatalogError(
                    f"combat spell full healing does not take {key}: {spell_id}"
                )
        _check_bools(effect, spell_id)
        return
    if _FLAT_HEALING_RE.fullmatch(healing):
        if effect.get("upcast_healing") is not None:
            raise CombatCatalogError(
                f"combat spell flat healing does not take upcast_healing: {spell_id}"
            )
        _check_bools(effect, spell_id)
        return
    if _SPELL_DICE_RE.fullmatch(healing) is None:
        raise CombatCatalogError(f"combat spell healing is invalid: {spell_id}")
    if effect.get("upcast_flat") is not None:
        raise CombatCatalogError(
            f"combat spell dice healing does not take upcast_flat: {spell_id}"
        )
    _check_bools(effect, spell_id)


def _check_bools(effect: Mapping[str, Any], spell_id: str) -> None:
    for key in ("add_spell_ability", "prone_reaction_stand"):
        if key in effect and not isinstance(effect[key], bool):
            raise CombatCatalogError(
                f"combat spell {key} must be a boolean: {spell_id}"
            )

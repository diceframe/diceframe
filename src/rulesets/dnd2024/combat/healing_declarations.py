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
from collections.abc import Collection, Mapping
from typing import Any

from .catalog_errors import CombatCatalogError
from ..spells.removal import REMOVE_CONDITION_CHOICES

#: Same faces ``catalog.DICE_RE`` accepts for spell formulas; kept local so
#: this leaf does not import the catalog back.
_SPELL_DICE_RE = re.compile(r"^[1-9]\d*d(?:4|6|8|10|12|20)(?:\+[1-9]\d*)?$")
#: A plain positive integer string ("70"): fixed healing, not dice.
_FLAT_HEALING_RE = re.compile(r"^[1-9]\d*$")
#: Condition-code shape accepted by the catalog's own removes_conditions check.
_CONDITION_CODE_RE = re.compile(r"^[a-z0-9_]{1,64}$")
#: "all" means the target regains every missing Hit Point.
FULL_HEALING = "all"
PRONE_CONDITION = "prone"


def validate_healing_declaration(
    effect: Mapping[str, Any], spell_id: str,
    conditions: Mapping[str, Any] | Collection[str] | None = None,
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

    ``removes_conditions`` is validated here as well: a bare string would be
    iterated character-by-character by the normaliser, and an undeclared or
    repeated code would silently remove nothing useful.  The prone stand-up
    rider is conditional, so it is only admitted when the declaration also
    names ``prone`` among the conditions it can end.
    """

    validate_remove_condition_declaration(effect, spell_id)
    if "healing" not in effect:
        return
    healing = effect.get("healing")
    if not isinstance(healing, str) or not healing:
        raise CombatCatalogError(f"combat spell healing is invalid: {spell_id}")
    _validate_removes_conditions(effect, spell_id, conditions)
    _check_bools(effect, spell_id)
    if healing == FULL_HEALING:
        for key in ("upcast_healing", "upcast_flat", "add_spell_ability"):
            if effect.get(key):
                raise CombatCatalogError(
                    f"combat spell full healing does not take {key}: {spell_id}"
                )
        return
    if _FLAT_HEALING_RE.fullmatch(healing):
        if effect.get("upcast_healing") is not None:
            raise CombatCatalogError(
                f"combat spell flat healing does not take upcast_healing: {spell_id}"
            )
        return
    if _SPELL_DICE_RE.fullmatch(healing) is None:
        raise CombatCatalogError(f"combat spell healing is invalid: {spell_id}")
    if effect.get("upcast_flat") is not None:
        raise CombatCatalogError(
            f"combat spell dice healing does not take upcast_flat: {spell_id}"
        )


def validate_remove_condition_declaration(
    effect: Mapping[str, Any], spell_id: str,
) -> None:
    """Validate ``remove_condition_choices`` as a closed-set, duplicate-free list."""

    if "remove_condition_choices" not in effect:
        return
    raw = effect.get("remove_condition_choices")
    allowed = set(REMOVE_CONDITION_CHOICES)
    if (
        not isinstance(raw, list)
        or not raw
        or any(not isinstance(code, str) or code not in allowed for code in raw)
        or len(set(raw)) != len(raw)
    ):
        raise CombatCatalogError(
            f"combat spell remove_condition_choices is invalid: {spell_id}"
        )


def _validate_removes_conditions(
    effect: Mapping[str, Any], spell_id: str,
    conditions: Mapping[str, Any] | Collection[str] | None,
) -> None:
    raw = effect.get("removes_conditions")
    if raw is None:
        return
    if (
        not isinstance(raw, list)
        or not raw
        or any(
            not isinstance(code, str) or _CONDITION_CODE_RE.fullmatch(code) is None
            for code in raw
        )
        or len(set(raw)) != len(raw)
    ):
        raise CombatCatalogError(
            f"combat spell removed conditions are invalid: {spell_id}"
        )
    if not conditions:
        return
    for code in raw:
        if code not in conditions:
            raise CombatCatalogError(
                f"combat spell removed condition is not declared: {spell_id} -> {code}"
            )


def _check_bools(effect: Mapping[str, Any], spell_id: str) -> None:
    for key in ("add_spell_ability", "prone_reaction_stand"):
        if key in effect and not isinstance(effect[key], bool):
            raise CombatCatalogError(
                f"combat spell {key} must be a boolean: {spell_id}"
            )
    if effect.get("prone_reaction_stand"):
        removed = effect.get("removes_conditions") or ()
        if PRONE_CONDITION not in removed:
            raise CombatCatalogError(
                "combat spell prone_reaction_stand requires prone in "
                f"removes_conditions: {spell_id}"
            )

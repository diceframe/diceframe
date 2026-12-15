"""Declarative hit-trigger contract (S0-HT1).

A hit-trigger declaration (Divine Strike, Primal Strike, Lifedrinker, Eldritch
Smite, a future feat or item shape) carries ``damage_dice`` + ``damage_types``
+ ``attack_kinds`` + ``once_per_turn`` and optionally a cost, a per-slot dice
scaling, a condition, a Hit-Die heal and an upgrade pointer.  Combat discovers
triggers through this pure reader instead of comparing feature ids, so a new
declaration needs no combat edit.  A malformed declaration returns ``None``
here and is rejected at load time by ``features.validation``.
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from src.rulesets.dnd2024.character.primitives import ABILITY_IDS
from src.rulesets.dnd2024.features.capability_costs import (
    CapabilityCost,
    ChosenSpellSlotCost,
    SpellSlotCost,
    parse_capability_cost,
)
from src.rulesets.dnd2024.features.errors import ClassFeatureError

#: Every parameter key the hit-trigger contract reads.  Anything else belongs
#: to another consumer (invocation status, roleplay labels) and is not judged
#: here.
HIT_TRIGGER_PARAMETER_KEYS = frozenset({
    "damage_dice", "damage_types", "attack_kinds", "once_per_turn",
    "hit_trigger_cost", "damage_dice_per_slot_level",
    "hit_trigger_condition", "hit_trigger_heal", "hit_trigger_upgrade",
})
CONDITION_KEYS = frozenset({"condition", "optional", "size_at_most", "duration"})
HEAL_KEYS = frozenset({"die", "add_ability", "minimum"})
UPGRADE_KEYS = frozenset({"feature", "parameter"})

_DICE_RE = re.compile(r"^\d+d\d+$")


def _string_list(value: Any) -> bool:
    return (
        isinstance(value, list) and bool(value)
        and all(isinstance(item, str) and item for item in value)
    )


def hit_trigger_condition_contract(raw: Any) -> dict[str, Any] | None:
    """Normalise a ``hit_trigger_condition`` block, or ``None`` if malformed."""

    if not isinstance(raw, Mapping) or not set(raw) <= CONDITION_KEYS:
        return None
    code = raw.get("condition")
    if not isinstance(code, str) or not code:
        return None
    optional = raw.get("optional", False)
    if not isinstance(optional, bool):
        return None
    out: dict[str, Any] = {"condition": code, "optional": optional}
    if "size_at_most" in raw:
        limit = raw.get("size_at_most")
        if not isinstance(limit, str) or not limit:
            return None
        out["size_at_most"] = limit
    if "duration" in raw:
        duration = raw.get("duration")
        if not isinstance(duration, str) or not duration:
            return None
        out["duration"] = duration
    return out


def hit_trigger_heal_contract(raw: Any) -> dict[str, Any] | None:
    """Normalise a ``hit_trigger_heal`` block, or ``None`` if malformed."""

    if not isinstance(raw, Mapping) or set(raw) != HEAL_KEYS:
        return None
    die = raw.get("die")
    ability = raw.get("add_ability")
    minimum = raw.get("minimum")
    if not isinstance(die, str) or not (
        die == "hit_die" or (die.startswith("d") and die[1:].isdigit())
    ):
        return None
    if ability not in ABILITY_IDS:
        return None
    if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
        return None
    return {"die": die, "add_ability": str(ability), "minimum": minimum}


def hit_trigger_upgrade_contract(raw: Any) -> dict[str, Any] | None:
    """Normalise a ``hit_trigger_upgrade`` block, or ``None`` if malformed."""

    if not isinstance(raw, Mapping) or set(raw) != UPGRADE_KEYS:
        return None
    feature = raw.get("feature")
    parameter = raw.get("parameter")
    if not isinstance(feature, str) or not feature:
        return None
    if not isinstance(parameter, str) or not parameter:
        return None
    return {"feature": feature, "parameter": parameter}


def hit_trigger_declaration(parameters: Mapping[str, Any]) -> dict[str, Any] | None:
    """The hit-trigger contract a declaration carries, or ``None``.

    Completely shape-driven: the same reader serves every rider-family
    declaration and the combat layer never names a feature id.  ``None`` means
    the declaration is not a valid trigger; the load-time validator reports the
    specific key.
    """

    dice = parameters.get("damage_dice")
    damage_types = parameters.get("damage_types")
    attack_kinds = parameters.get("attack_kinds")
    once_per_turn = parameters.get("once_per_turn")
    if (
        not isinstance(dice, str) or not _DICE_RE.match(dice)
        or not _string_list(damage_types)
        or not _string_list(attack_kinds)
        or not isinstance(once_per_turn, bool)
    ):
        return None
    cost: CapabilityCost | None = None
    if "hit_trigger_cost" in parameters:
        try:
            cost = parse_capability_cost(
                parameters["hit_trigger_cost"], "hit_trigger_cost",
                allow_chosen_slot=True,
            )
        except ClassFeatureError:
            return None
    per_slot = parameters.get("damage_dice_per_slot_level")
    if "damage_dice_per_slot_level" in parameters:
        if not isinstance(per_slot, str) or not _DICE_RE.match(per_slot):
            return None
        if cost is None or not any(
            isinstance(item, (SpellSlotCost, ChosenSpellSlotCost))
            for item in cost.resources
        ):
            return None
    condition = None
    if "hit_trigger_condition" in parameters:
        condition = hit_trigger_condition_contract(
            parameters.get("hit_trigger_condition"),
        )
        if condition is None:
            return None
    heal = None
    if "hit_trigger_heal" in parameters:
        heal = hit_trigger_heal_contract(parameters.get("hit_trigger_heal"))
        if heal is None:
            return None
    upgrade = None
    if "hit_trigger_upgrade" in parameters:
        upgrade = hit_trigger_upgrade_contract(
            parameters.get("hit_trigger_upgrade"),
        )
        if upgrade is None:
            return None
    return {
        "damage_dice": dice,
        "damage_types": [str(item) for item in damage_types],
        "attack_kinds": [str(item) for item in attack_kinds],
        "once_per_turn": once_per_turn,
        "cost": cost,
        "damage_dice_per_slot_level": per_slot,
        "condition": condition,
        "heal": heal,
        "upgrade": upgrade,
    }


def hit_trigger_damage_dice(
    declaration: Mapping[str, Any], features: Any, character: Mapping[str, Any],
) -> str:
    """The effective base dice: an owned upgrade feature overrides ``damage_dice``.

    The upgrade target and its parameter key are declaration data; combat reads
    the resolved dice through this one reader instead of a hard-coded
    feature-to-feature table.
    """

    upgrade = declaration.get("upgrade")
    if isinstance(upgrade, Mapping):
        upgrade_feature = str(upgrade.get("feature") or "")
        parameter = str(upgrade.get("parameter") or "")
        if (
            upgrade_feature and parameter
            and features.has_feature(character, upgrade_feature)
        ):
            value = features.feature_value(character, upgrade_feature, parameter, "")
            if isinstance(value, str) and _DICE_RE.match(value):
                return value
    return str(declaration.get("damage_dice") or "")


#: Hit-trigger parameters allowed on each rider family that carries them.
_RIDER_CONTRACT_KEYS: dict[str, frozenset[str]] = {
    "divine_strike": frozenset({"hit_trigger_upgrade"}),
    "primal_strike": frozenset({"hit_trigger_upgrade"}),
    "lifedrinker": frozenset({
        "damage_dice", "damage_types", "once_per_turn", "attack_kinds",
        "hit_trigger_heal", "invocation_effect_status",
        "invocation_requires_invocations",
    }),
    "eldritch_smite": frozenset({
        "damage_dice", "damage_types", "once_per_turn", "attack_kinds",
        "hit_trigger_cost", "damage_dice_per_slot_level",
        "hit_trigger_condition", "invocation_effect_status",
        "invocation_requires_invocations",
    }),
}
HIT_TRIGGER_RIDER_IDS = frozenset(_RIDER_CONTRACT_KEYS)
#: Parameters a declaration may omit without tripping the missing-key check.
_OPTIONAL_KEYS: dict[str, frozenset[str]] = {
    "stunning_strike": frozenset({"on_success_attack_condition"}),
    "divine_strike": frozenset({"hit_trigger_upgrade"}),
    "primal_strike": frozenset({"hit_trigger_upgrade"}),
    "lifedrinker": frozenset({
        "invocation_effect_status", "invocation_requires_invocations",
    }),
    "eldritch_smite": frozenset({
        "hit_trigger_condition", "invocation_effect_status",
        "invocation_requires_invocations",
    }),
}


def hit_trigger_rider_rules(
    feature_id: str, parameters: Mapping[str, Any],
    base_expected: frozenset[str] | None,
) -> tuple[frozenset[str], frozenset[str]] | None:
    """Allowed/optional parameter keys for a rider carrying hit-trigger keys.

    Returns ``None`` when the declaration belongs to another feature family
    and carries no hit-trigger parameter at all.
    """

    extra = _RIDER_CONTRACT_KEYS.get(feature_id)
    optional = _OPTIONAL_KEYS.get(feature_id, frozenset())
    if base_expected is not None:
        return base_expected | (extra or frozenset()), optional
    keys = set(parameters)
    if not (
        any(key.startswith("hit_trigger_") for key in keys)
        or HIT_TRIGGER_PARAMETER_KEYS <= keys
    ):
        return None
    expected = extra if extra is not None else frozenset(parameters)
    return expected, optional


def validate_hit_trigger_declaration(
    feature_id: str, parameters: Mapping[str, Any], dice_re: Any,
    conditions: Mapping[str, Any], feature_definitions: Mapping[str, Any],
) -> None:
    """Generic shape checks for every hit-trigger declaration (S0-HT1)."""

    from src.rulesets.dnd2024.combat.primitives import SIZE_CODES
    size_codes = frozenset(SIZE_CODES)

    contract = hit_trigger_declaration(parameters)
    if contract is None:
        raise ClassFeatureError(
            f"{feature_id} has an invalid hit trigger declaration"
        )
    per_slot = parameters.get("damage_dice_per_slot_level")
    if per_slot is not None and not dice_re.match(str(per_slot)):
        raise ClassFeatureError(
            f"{feature_id}.damage_dice_per_slot_level must be a dice formula"
        )
    condition = contract.get("condition")
    if condition is not None:
        code = condition["condition"]
        if conditions and code not in conditions:
            raise ClassFeatureError(
                f"{feature_id}.hit_trigger_condition names an unknown condition: {code!r}"
            )
        limit = condition.get("size_at_most")
        if limit is not None and limit not in size_codes:
            raise ClassFeatureError(
                f"{feature_id}.hit_trigger_condition.size_at_most must be one of "
                f"{sorted(size_codes)}"
            )
        duration = condition.get("duration")
        if duration is not None and not str(duration).strip():
            raise ClassFeatureError(
                f"{feature_id}.hit_trigger_condition.duration must name a duration"
            )
    upgrade = contract.get("upgrade")
    if upgrade is not None:
        target = feature_definitions.get(upgrade["feature"])
        if target is None:
            raise ClassFeatureError(
                f"{feature_id}.hit_trigger_upgrade names an undeclared feature: "
                f"{upgrade['feature']!r}"
            )
        value = target.parameters.get(upgrade["parameter"])
        if not isinstance(value, str) or not dice_re.match(value):
            raise ClassFeatureError(
                f"{feature_id}.hit_trigger_upgrade.{upgrade['parameter']} must be "
                "a dice formula"
            )

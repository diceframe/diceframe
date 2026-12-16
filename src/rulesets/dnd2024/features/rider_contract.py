"""Hit-rider declaration contract: parameter keys, readers and shape checks.

A rider-family declaration (Divine Strike, Primal Strike, Lifedrinker, a future
feat or item shape) carries ``damage_dice`` + ``damage_types`` +
``attack_kinds`` + ``once_per_turn`` and optionally the ``hit_choice_mode``
timing and the ``hit_choice_heal`` block.  This module owns that contract —
the allowed parameter keys per rider family, the closed vocabularies, and the
pure readers both the load-time validator and combat use — so a new
declaration needs no combat edit.  ``features.models`` re-exports the reader
names: they are part of its public surface.
"""

from __future__ import annotations

from typing import Any, Mapping

from src.rulesets.dnd2024.character.primitives import ABILITY_IDS
from src.rulesets.dnd2024.features.errors import ClassFeatureError


def rider_declaration(parameters: Mapping[str, Any]) -> dict[str, Any] | None:
    """The hit-rider contract a declaration carries, or ``None``.

    Rider-family declarations (Divine Strike, Primal Strike, Lifedrinker, a
    future feat or item shape) are discovered here from data alone: the combat
    layer asks "does this feature carry a rider contract?" instead of comparing
    the feature id against a list.  The two choice timings are told apart by
    the declaration itself:

    - ``hit_choice_mode == "window"``: the player picks the rider after the hit
      (the generic hit-choice window); an attack intent may not pre-declare it.
    - otherwise: the pre-existing "choose on the attack intent" rider
      (``rider_damage_type``).

    ``hit_choice_heal`` without the window mode still rides the window (it is
    the heal half that only a window can carry); a malformed declaration
    returns ``None`` here and is rejected at load time by the rider validator.
    """

    dice = parameters.get("damage_dice")
    damage_types = parameters.get("damage_types")
    attack_kinds = parameters.get("attack_kinds")
    once_per_turn = parameters.get("once_per_turn")
    if (
        not isinstance(dice, str) or not dice
        or not isinstance(damage_types, list) or not damage_types
        or any(not isinstance(item, str) or not item for item in damage_types)
        or not isinstance(attack_kinds, list) or not attack_kinds
        or any(not isinstance(item, str) or not item for item in attack_kinds)
        or not isinstance(once_per_turn, bool)
    ):
        return None
    heal = parameters.get("hit_choice_heal")
    mode = parameters.get("hit_choice_mode")
    if heal is not None:
        heal = hit_choice_heal_contract(heal)
        if heal is None:
            return None
    if mode == "window" or heal is not None:
        timing = "window"
    else:
        timing = "attack_intent"
    return {
        "damage_dice": dice,
        "damage_types": [str(item) for item in damage_types],
        "attack_kinds": [str(item) for item in attack_kinds],
        "once_per_turn": once_per_turn,
        "timing": timing,
        "heal": heal,
    }


def hit_choice_heal_contract(heal: Any) -> dict[str, Any] | None:
    """Normalise a ``hit_choice_heal`` declaration, or ``None`` if malformed.

    The shape is closed: ``die`` (``hit_die`` or a concrete die such as
    ``d8``), ``add_ability`` (an ability id) and ``minimum`` (a positive
    integer).  The load-time rider validator rejects a malformed block; the
    combat layer reads this helper so it does not guess defaults for keys the
    author mistyped.
    """

    if not isinstance(heal, Mapping) or set(heal) != {"die", "add_ability", "minimum"}:
        return None
    die = heal.get("die")
    ability = heal.get("add_ability")
    minimum = heal.get("minimum")
    if not isinstance(die, str) or not (
        die == "hit_die" or (die.startswith("d") and die[1:].isdigit())
    ):
        return None
    if ability not in ABILITY_IDS:
        return None
    if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
        return None
    return {"die": die, "add_ability": str(ability), "minimum": minimum}


#: 命中 rider 声明允许的参数键。每个键都必须被消费，缺键则加载期拒绝：一个
#: 写得像"已实现"、实际没有任何代码读取的参数，比不写更危险。
RIDER_PARAMETER_KEYS: dict[str, frozenset[str]] = {
    "stunning_strike": frozenset({
        "once_per_turn", "focus_cost", "save_ability",
        "on_fail_condition", "on_success_condition", "condition_duration",
        "on_success_attack_condition",
    }),
    "empowered_strikes": frozenset({"unarmed_damage_type_choices"}),
    "open_hand_technique": frozenset({
        "flurry_hit_choices", "addle_condition", "push_distance_ft",
        "push_save_ability", "topple_save_ability", "topple_condition",
    }),
    "radiant_strikes": frozenset({
        "extra_damage", "extra_damage_type", "attack_kinds",
    }),
    "divine_strike": frozenset({
        "damage_dice", "damage_types", "once_per_turn", "attack_kinds",
    }),
    "primal_strike": frozenset({
        "damage_dice", "damage_types", "once_per_turn", "attack_kinds",
    }),
    # Lifedrinker is an invocation option: its rider contract also carries the
    # pool's own status/precondition keys, and the window timing plus heal block.
    "lifedrinker": frozenset({
        "damage_dice", "damage_types", "once_per_turn", "attack_kinds",
        "hit_choice_mode", "hit_choice_heal", "invocation_effect_status",
        "invocation_requires_invocations",
    }),
    "potent_spellcasting": frozenset({"cantrip_source_class", "ability"}),
    "improved_blessed_strikes": frozenset({
        "divine_strike_dice", "temp_hp_ability_multiplier", "temp_hp_range_ft",
    }),
    "improved_elemental_fury": frozenset({
        "primal_strike_dice", "range_bonus_ft", "range_minimum_ft",
    }),
}
#: 声明"这次攻击算哪一类"的闭集。``weapon`` 是任意武器攻击（近战或远程），
#: ``melee_weapon`` 是近战武器，``beast_form`` 是荒野形态的野兽攻击，
#: ``pact_weapon`` 是 Pact of the Blade 的当前契约武器。
RIDER_ATTACK_KINDS = frozenset({
    "weapon", "melee_weapon", "unarmed_strike", "beast_form", "pact_weapon",
})

#: The closed set of hit-choice timings.  ``window`` opens the post-hit
#: decision window; omitting the key keeps the older "choose on the attack
#: intent" rider (Divine Strike / Primal Strike).
HIT_CHOICE_MODES = frozenset({"window"})


def validate_hit_choice_rider(
    feature_id: str, parameters: Mapping[str, Any],
) -> None:
    """Reject a malformed hit-choice rider declaration (Lifedrinker).

    The caller decides which declarations require the heal block; this check
    owns the shape: the timing must come from the closed set and the heal
    block must be a complete contract.  Kept next to the readers so the
    load-time shape and the combat-time reader cannot drift apart.
    """

    if "hit_choice_mode" in parameters:
        mode = parameters["hit_choice_mode"]
        if not isinstance(mode, str) or mode not in HIT_CHOICE_MODES:
            raise ClassFeatureError(
                f"{feature_id}.hit_choice_mode must be one of "
                f"{sorted(HIT_CHOICE_MODES)}"
            )
    if hit_choice_heal_contract(parameters.get("hit_choice_heal")) is None:
        raise ClassFeatureError(
            f"{feature_id}.hit_choice_heal must declare die, add_ability and minimum"
        )

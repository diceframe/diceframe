"""Declarative hit/crit riders carried by a magic weapon (IT-20, extended IT-23).

An item declares ``weapon_riders`` when its own hits carry extra damage, a
save-or-condition, or a natural-20 extra effect.  Being a passive property of
the wielded item, ``worn_effects`` projects the rows into the actor payload;
this module owns the closed shape and the pure readers shared by the load
boundary and combat settlement.  Nothing here imports ``combat``: the combat
package imports us, never the other way round.

IT-23 adds two axes to the same rows: an optional ``attack_kinds`` filter (a
ranged-only rider such as Dwarven Thrower's extra Force damage), and longer
save lifetimes -- ``1_hour`` on the world clock plus an optional ``repeat_save``
that rides the effect vocabulary's ``save_repeat`` upkeep (Sword of Wounding).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from ..character.primitives import ABILITY_IDS
from ..statblock_schema import CREATURE_TYPES
from ..timeunits import duration_turns, rounds_to_minutes
from .errors import ItemActivationError
from .worn import WORN_DAMAGE_TYPES

#: ``on`` names the event on which the rider fires.
WEAPON_RIDER_TRIGGERS = frozenset({"hit", "crit"})
WEAPON_RIDER_KEYS = frozenset({
    "on", "dice", "damage_type", "attack_kinds", "vs_creature_types",
    "except_creature_types", "save", "gain_temp_hp",
})
#: The attack forms a rider can be limited to: the three values
#: ``combat.primitives.rider_attack_kind`` returns for a weapon.  ``weapon`` is
#: the family name (melee and ranged); unarmed strikes and pact weapons are not
#: weapon-item facts and are not accepted here.
WEAPON_RIDER_ATTACK_KINDS = frozenset({
    "weapon", "melee_weapon", "ranged_weapon",
})
WEAPON_RIDER_SAVE_KEYS = frozenset({
    "ability", "dc", "condition", "duration", "repeat_save",
})
#: The lifetimes a save rider may carry.  ``until_stand`` is Prone's own end
#: condition; ``1_hour`` is the printed hour that runs on the world clock
#: (``expires_at_minute``), not a turn counter.  Anything else defaults to the
#: combat lifetime of the condition registry rather than guessing a duration
#: from the condition name.
WEAPON_RIDER_SAVE_DURATIONS = frozenset({"1_hour", "combat", "until_stand"})
#: When the target repeats the same save.  Mirrors the effect vocabulary's
#: ``save_repeat_at`` ticks: the holder is the target whose turn edge it is.
WEAPON_RIDER_REPEAT_SAVE_AT = frozenset({"holder_turn_end", "holder_turn_start"})
#: Engine-read condition codes with no catalog entry that a rider may name.
#: A subset of ``combat.spell_condition_refs.LEGACY_CODE_ONLY_CONDITIONS``:
#: ``cannot_regain_hp`` is the literal every healing path checks.
RIDER_LITERAL_CONDITIONS = frozenset({"cannot_regain_hp"})
#: ``weapon`` means "the damage type of the attack that landed this hit".
WEAPON_RIDER_DAMAGE_TYPES = frozenset(WORN_DAMAGE_TYPES | {"weapon"})
# Mirrors combat.catalog.DICE_RE / FLAT_DAMAGE_RE; pinned by an IT-20 test.
WEAPON_RIDER_DICE_RE = re.compile(
    r"^[1-9]\d*d(?:4|6|8|10|12|20)(?:\+[1-9]\d*)?$"
)
WEAPON_RIDER_FLAT_RE = re.compile(r"^[1-9]\d{0,3}$")
MIN_RIDER_SAVE_DC = 1
MAX_RIDER_SAVE_DC = 30


def _validate_creature_types(row: Mapping[str, Any], label: str) -> None:
    declared_vs = row.get("vs_creature_types")
    declared_except = row.get("except_creature_types")
    if declared_vs is not None and declared_except is not None:
        raise ItemActivationError(
            f"{label} cannot declare both vs_creature_types and "
            "except_creature_types"
        )
    for key, declared in (
        ("vs_creature_types", declared_vs),
        ("except_creature_types", declared_except),
    ):
        if declared is None:
            continue
        if not isinstance(declared, list) or not declared:
            raise ItemActivationError(f"{label}.{key} must be a non-empty array")
        seen: set[str] = set()
        for kind in declared:
            if not isinstance(kind, str) or kind not in CREATURE_TYPES:
                raise ItemActivationError(f"unknown creature type: {kind!r}")
            if kind in seen:
                raise ItemActivationError(f"duplicate creature type: {kind!r}")
            seen.add(kind)


def _validate_attack_kinds(row: Mapping[str, Any], label: str) -> None:
    declared = row.get("attack_kinds")
    if declared is None:
        return
    if not isinstance(declared, list) or not declared:
        raise ItemActivationError(f"{label}.attack_kinds must be a non-empty array")
    seen: set[str] = set()
    for kind in declared:
        if not isinstance(kind, str) or kind not in WEAPON_RIDER_ATTACK_KINDS:
            raise ItemActivationError(f"unknown weapon_rider attack kind: {kind!r}")
        if kind in seen:
            raise ItemActivationError(f"duplicate attack kind: {kind!r}")
        seen.add(kind)


def _validate_rider_save(
    save: Any, *, label: str, known_conditions: frozenset[str] | None,
) -> None:
    if not isinstance(save, Mapping):
        raise ItemActivationError(f"{label}.save must be an object")
    unknown = sorted(set(save) - WEAPON_RIDER_SAVE_KEYS)
    if unknown:
        raise ItemActivationError(f"unknown weapon_rider save field: {unknown[0]}")
    ability = save.get("ability")
    if not isinstance(ability, str) or ability not in ABILITY_IDS:
        raise ItemActivationError(f"unknown saving throw ability: {ability!r}")
    dc = save.get("dc")
    if (
        isinstance(dc, bool)
        or not isinstance(dc, int)
        or not MIN_RIDER_SAVE_DC <= dc <= MAX_RIDER_SAVE_DC
    ):
        raise ItemActivationError(
            f"{label}.save.dc must be an integer between 1 and 30"
        )
    condition = save.get("condition")
    if not isinstance(condition, str) or not condition:
        raise ItemActivationError(f"{label}.save.condition must be a non-empty string")
    if known_conditions is not None and condition not in known_conditions:
        raise ItemActivationError(f"unknown condition: {condition!r}")
    duration = save.get("duration")
    if duration is not None and duration not in WEAPON_RIDER_SAVE_DURATIONS:
        raise ItemActivationError(f"{label}.save.duration is invalid")
    repeat = save.get("repeat_save")
    if repeat is not None:
        if not isinstance(repeat, str) or repeat not in WEAPON_RIDER_REPEAT_SAVE_AT:
            raise ItemActivationError(f"{label}.save.repeat_save is invalid")
        if duration is None:
            # A repeat is the early exit of a printed lifetime, not a lifetime
            # of its own: without an explicit duration there is no far end to
            # repeat toward, so refuse instead of guessing "combat".
            raise ItemActivationError(f"{label}.save.repeat_save requires duration")


def validate_weapon_riders_declaration(
    item: Mapping[str, Any], *, condition_ids: Iterable[str] | None = None,
) -> None:
    """Validate ``item.weapon_riders``; fail closed on any unknown shape."""

    if not isinstance(item, Mapping):
        raise ItemActivationError("item must be an object")
    if "weapon_riders" not in item:
        return
    item_type = str(item.get("item_type") or "")
    form = item.get("weapon_form")
    if item_type != "weapon" and not (isinstance(form, str) and form):
        raise ItemActivationError("weapon_riders is only allowed on a weapon")
    rows = item["weapon_riders"]
    if not isinstance(rows, list) or not rows:
        raise ItemActivationError("weapon_riders must be a non-empty array")
    known_conditions = (
        frozenset(condition_ids) | RIDER_LITERAL_CONDITIONS
        if condition_ids is not None else None
    )
    for index, row in enumerate(rows):
        label = f"weapon_riders[{index}]"
        if not isinstance(row, Mapping):
            raise ItemActivationError(f"{label} must be an object")
        unknown = sorted(set(row) - WEAPON_RIDER_KEYS)
        if unknown:
            raise ItemActivationError(f"unknown weapon_rider field: {unknown[0]}")
        trigger = row.get("on")
        if not isinstance(trigger, str) or trigger not in WEAPON_RIDER_TRIGGERS:
            raise ItemActivationError(f"unknown weapon_rider trigger: {trigger!r}")
        dice = row.get("dice")
        if not isinstance(dice, str) or not (
            WEAPON_RIDER_DICE_RE.fullmatch(dice)
            or WEAPON_RIDER_FLAT_RE.fullmatch(dice)
        ):
            raise ItemActivationError(
                f"{label}.dice must be a dice formula or flat amount"
            )
        damage_type = row.get("damage_type")
        if (
            not isinstance(damage_type, str)
            or damage_type not in WEAPON_RIDER_DAMAGE_TYPES
        ):
            raise ItemActivationError(
                f"unknown weapon_rider damage type: {damage_type!r}"
            )
        _validate_attack_kinds(row, label)
        _validate_creature_types(row, label)
        save = row.get("save")
        if save is not None:
            if trigger != "hit":
                raise ItemActivationError(
                    f"{label}.save is only allowed on a hit rider"
                )
            _validate_rider_save(
                save, label=label, known_conditions=known_conditions,
            )
        gain_temp_hp = row.get("gain_temp_hp")
        if gain_temp_hp is not None:
            if trigger != "crit":
                raise ItemActivationError(
                    f"{label}.gain_temp_hp is only allowed on a crit rider"
                )
            if gain_temp_hp is not True:
                raise ItemActivationError(f"{label}.gain_temp_hp must be true")


def item_weapon_riders(
    worn: Mapping[str, Any] | None, weapon: Mapping[str, Any],
) -> list[tuple[str, Mapping[str, Any]]]:
    """The rider rows of the weapon currently attacking, keyed by item ref."""

    if not isinstance(worn, Mapping):
        return []
    rows_by_ref = worn.get("weapon_riders")
    if not isinstance(rows_by_ref, Mapping):
        return []
    weapon_ref = str(weapon.get("weapon_ref") or "").split("@", 1)[0]
    if not weapon_ref:
        return []
    rows = rows_by_ref.get(weapon_ref)
    if not isinstance(rows, list):
        return []
    return [
        (weapon_ref, row) for row in rows if isinstance(row, Mapping)
    ]


def rider_damage_type(row: Mapping[str, Any], weapon_damage_type: str) -> str:
    """The resolved damage type of one rider row."""

    declared = str(row.get("damage_type") or "")
    return str(weapon_damage_type) if declared == "weapon" else declared


def rider_matches_target(row: Mapping[str, Any], creature_type: str) -> bool:
    """Whether the target's creature type satisfies the row's filter."""

    kind = str(creature_type or "").lower()
    declared_vs = row.get("vs_creature_types")
    if isinstance(declared_vs, list) and kind not in declared_vs:
        return False
    declared_except = row.get("except_creature_types")
    if isinstance(declared_except, list) and kind in declared_except:
        return False
    return True


def rider_save_effect_item(save: Mapping[str, Any]) -> dict[str, Any]:
    """One validated rider save as a v2 effect item (gate + condition)."""

    effect: dict[str, Any] = {
        "condition": {"code": str(save["condition"])},
        "gate": {
            "save": {
                "ability": str(save["ability"]),
                "dc": int(save["dc"]),
            },
        },
    }
    duration = save.get("duration")
    if isinstance(duration, str) and duration:
        effect["lifetime"] = {"duration": duration}
    repeat = save.get("repeat_save")
    if isinstance(repeat, str) and repeat:
        # The repeated save is the effect vocabulary's existing upkeep slot;
        # the DC travels on ``EffectSource.save_dc`` from the emission site,
        # so the renderer writes the self-contained ``save_repeat`` snapshot.
        effect["upkeep"] = {
            "repeat_save": str(save["ability"]),
            "repeat_save_at": repeat,
        }
    return effect


def rider_save_world_minutes(save: Mapping[str, Any]) -> int:
    """World-clock minutes a save rider's printed duration covers, else ``0``.

    ``1_hour`` is the only length a rider save can carry that runs on the world
    clock; ``combat`` and ``until_stand`` are not lengths and stamp no deadline.
    """

    turns = duration_turns(str(save.get("duration") or ""))
    return rounds_to_minutes(turns) if turns else 0

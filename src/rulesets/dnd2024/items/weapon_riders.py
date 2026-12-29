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

IT-24 adds an optional ``charge_cost`` (``{min, max}``) to an ``on: "hit"`` row:
the printed "you may spend charges" is a choice, so a row carrying it is never
consumed by the passive hit path; combat offers it inside the unified
``hit_trigger`` window instead (Staff of Striking).

IT-25 adds the activation-state axis: an ``activation.effect`` of mode
``weapon_state`` paints a named state on the wielded weapon instance, and a
rider row can be gated on it with ``requires_state``.  A save row may also gate
its own damage on the save via ``save.damage_on_success`` (``"none"`` /
``"half"``), so "save or take 2d10 and be Poisoned" can be expressed without
always-dealing damage.

IT-26 adds the shed axis: a weapon state may also end when its weapon leaves
the wielder's grip or equipped list (``ends_on`` ``drop`` / ``stow``) instead
of running out on a timer or a hit, and the state's light declaration is read
off the same activation effect.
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
    "except_creature_types", "save", "gain_temp_hp", "charge_cost",
    "requires_state",
})
#: ``charge_cost`` is the price of a *choice*: the rider is offered in the
#: unified hit-trigger window instead of firing on every hit.  Both bounds are
#: explicit; there is no default (1 is a printed fact, not a convention).
WEAPON_RIDER_CHARGE_COST_KEYS = frozenset({"min", "max"})
#: A charge rider's damage is "dice times charges"; a flat bonus would raise
#: the unprinted question of whether the bonus also multiplies, so charge rows
#: accept only a plain NdM formula.  Pinned by tests alongside DICE_RE.
RIDER_CHARGE_DICE_RE = re.compile(r"^[1-9]\d*d(?:4|6|8|10|12|20)$")
RIDER_CHARGE_DICE_PARTS_RE = re.compile(r"^([1-9]\d*)d(4|6|8|10|12|20)$")
#: The attack forms a rider can be limited to: the three values
#: ``combat.primitives.rider_attack_kind`` returns for a weapon.  ``weapon`` is
#: the family name (melee and ranged); unarmed strikes and pact weapons are not
#: weapon-item facts and are not accepted here.
WEAPON_RIDER_ATTACK_KINDS = frozenset({
    "weapon", "melee_weapon", "ranged_weapon",
})
WEAPON_RIDER_SAVE_KEYS = frozenset({
    "ability", "dc", "condition", "duration", "repeat_save",
    "damage_on_success",
})
#: The lifetimes a save rider may carry.  ``until_stand`` is Prone's own end
#: condition; ``1_hour`` is the printed hour that runs on the world clock
#: (``expires_at_minute``), not a turn counter; ``1_minute`` is ten holder
#: turns (Dagger of Venom's Poisoned) plus its one-minute world-clock stamp.
#: Anything else defaults to the combat lifetime of the condition registry
#: rather than guessing a duration from the condition name.
WEAPON_RIDER_SAVE_DURATIONS = frozenset({
    "1_hour", "1_minute", "combat", "until_stand",
})
#: When the target repeats the same save.  Mirrors the effect vocabulary's
#: ``save_repeat_at`` ticks: the holder is the target whose turn edge it is.
WEAPON_RIDER_REPEAT_SAVE_AT = frozenset({"holder_turn_end", "holder_turn_start"})
#: The activation effect mode that paints a weapon state (``items.activation``
#: validates the same mode name).
WEAPON_STATE_MODE = "weapon_state"
#: A weapon state's name is a slug because it is part of the synthetic
#: condition code ``weapon_state_<item>_<state>[@<instance>]``.
WEAPON_STATE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
#: What ends a weapon state early: ``hit`` is consumed by the first landed hit
#: (IT-25); ``drop`` / ``stow`` end when the weapon leaves the wielder's grip or
#: equipped list (IT-26).  A state without ``duration_minutes`` must still name
#: one, or it would never end.
WEAPON_STATE_ENDS_ON = frozenset({"hit", "drop", "stow"})
#: The subset of ``ends_on`` values that end a state because the weapon itself
#: is no longer held (dropped, transferred, stowed or sheathed).
WEAPON_STATE_SHED_ENDS_ON = frozenset({"drop", "stow"})
#: What a save-gated rider does to its own damage when the save succeeds:
#: ``none`` rolls no dice at all, ``half`` rolls a fresh pool and halves it.
WEAPON_STATE_SAVE_DAMAGE_ON_SUCCESS = frozenset({"none", "half"})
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
    gated = save.get("damage_on_success")
    if gated is not None and (
        not isinstance(gated, str)
        or gated not in WEAPON_STATE_SAVE_DAMAGE_ON_SUCCESS
    ):
        raise ItemActivationError(f"{label}.save.damage_on_success is invalid")


def _validate_requires_state(
    row: Mapping[str, Any], item: Mapping[str, Any], *, label: str,
) -> None:
    """A gated row must name a state this very item's activation paints."""

    if "requires_state" not in row:
        return
    if "charge_cost" in row:
        # 带 charge_cost 的行由命中触发窗口按选择结算，那里还没有接状态
        # 门控；两者同行会静默绕过 requires_state，加载期直接拒绝。
        raise ItemActivationError(
            f"{label}.requires_state is not allowed with charge_cost"
        )
    state = row.get("requires_state")
    if not isinstance(state, str) or WEAPON_STATE_NAME_RE.fullmatch(state) is None:
        raise ItemActivationError(
            f"{label}.requires_state must be a weapon state id"
        )
    activation = item.get("activation")
    effect = (
        activation.get("effect") if isinstance(activation, Mapping) else None
    )
    if (
        not isinstance(effect, Mapping)
        or effect.get("mode") != WEAPON_STATE_MODE
        or effect.get("state") != state
    ):
        raise ItemActivationError(
            f"{label}.requires_state names a state this item does not declare"
        )


def _validate_charge_cost(
    row: Mapping[str, Any], item: Mapping[str, Any], *, label: str, trigger: str,
    dice: Any,
) -> None:
    """Validate an optional ``charge_cost`` and its cross-item charge budget."""

    if "charge_cost" not in row:
        return
    if trigger != "hit":
        raise ItemActivationError(
            f"{label}.charge_cost is only allowed on a hit rider"
        )
    declared = row.get("charge_cost")
    if not isinstance(declared, Mapping):
        raise ItemActivationError(f"{label}.charge_cost must be an object")
    unknown = sorted(set(declared) - WEAPON_RIDER_CHARGE_COST_KEYS)
    if unknown:
        raise ItemActivationError(
            f"{label}.charge_cost has unknown field: {unknown[0]}"
        )
    bounds: list[int] = []
    for key in ("min", "max"):
        value = declared.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ItemActivationError(
                f"{label}.charge_cost.{key} must be a positive integer"
            )
        bounds.append(value)
    low, high = bounds
    if high < low:
        raise ItemActivationError(
            f"{label}.charge_cost.max must be at least charge_cost.min"
        )
    from .charges import validate_charges_declaration

    maximum = validate_charges_declaration(item)
    if maximum is None:
        raise ItemActivationError(
            f"{label}.charge_cost requires the item to declare charges"
        )
    if high > maximum:
        raise ItemActivationError(
            f"{label}.charge_cost.max exceeds the item's charges.max"
        )
    if not isinstance(dice, str) or RIDER_CHARGE_DICE_RE.fullmatch(dice) is None:
        raise ItemActivationError(
            f"{label}.dice must be a plain dice formula for a charge rider"
        )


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
    if sum(
        1 for row in rows
        if isinstance(row, Mapping) and "charge_cost" in row
    ) > 1:
        raise ItemActivationError(
            "weapon_riders may declare only one charge_cost row"
        )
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
        _validate_requires_state(row, item, label=label)
        _validate_charge_cost(row, item, label=label, trigger=trigger, dice=dice)
        save = row.get("save")
        if save is not None:
            if trigger != "hit":
                raise ItemActivationError(
                    f"{label}.save is only allowed on a hit rider"
                )
            if "charge_cost" in row:
                raise ItemActivationError(
                    f"{label}.charge_cost cannot be combined with save"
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


def weapon_state_condition_code(
    item_ref: str, state: str, instance_id: str = "",
) -> str:
    """The synthetic condition code one weapon state instance is stored under."""

    item_id = str(item_ref).split("@", 1)[0].removeprefix("item:")
    suffix = f"@{instance_id}" if instance_id else ""
    return f"weapon_state_{item_id}_{state}{suffix}"


def _weapon_addressed_ref(weapon: Mapping[str, Any]) -> str:
    """The addressed ref (``item:x@instance``) the attacking weapon carries."""

    weapon_ref = str(weapon.get("weapon_ref") or "")
    raw_item_ref = str(weapon.get("item_ref") or weapon_ref)
    item_ref = raw_item_ref.split("@", 1)[0]
    if not item_ref:
        return ""
    instance_id = str(
        weapon.get("instance_id")
        or (weapon_ref.partition("@")[2] if "@" in weapon_ref else "")
        or (raw_item_ref.partition("@")[2] if "@" in raw_item_ref else "")
    )
    return f"{item_ref}@{instance_id}" if instance_id else item_ref


def weapon_state_active(
    conditions: Any, weapon: Mapping[str, Any], state: str,
) -> bool:
    """Whether ``state`` is active on this exact weapon instance."""

    if not isinstance(conditions, Mapping):
        return False
    addressed = _weapon_addressed_ref(weapon)
    declared = str(state or "")
    if not addressed or not declared:
        return False
    for meta in conditions.values():
        if not isinstance(meta, Mapping):
            continue
        if meta.get("weapon_state") != declared:
            continue
        if str(meta.get("weapon_ref") or "") == addressed:
            return True
    return False


def weapon_state_held_refs(
    equipment_items: Any,
) -> tuple[frozenset[str], frozenset[str]]:
    """Addressed and base refs currently sitting in the equipped list.

    The addressed form keeps the instance id (``item:x@inst-1``) so two copies
    of the same magic weapon are told apart; a legacy row without an instance id
    contributes its base ref to both sets.
    """

    addressed: set[str] = set()
    bases: set[str] = set()
    if not isinstance(equipment_items, (list, tuple)):
        return frozenset(), frozenset()
    for entry in equipment_items:
        if not isinstance(entry, Mapping):
            continue
        base = str(entry.get("item_ref") or entry.get("base_item_ref") or "")
        base = base.split("@", 1)[0]
        if not base:
            continue
        if not base.startswith("item:"):
            base = f"item:{base}"
        bases.add(base)
        instance_id = str(entry.get("instance_id") or "")
        addressed.add(f"{base}@{instance_id}" if instance_id else base)
    return frozenset(addressed), frozenset(bases)


def weapon_states_shed(
    conditions: Any, equipment_items: Any,
) -> dict[str, str]:
    """Weapon states ended because their weapon left the equipped list.

    Only states whose ``ends_on`` names ``drop`` or ``stow`` are shed; a state
    that ends on its own timer or on a hit is untouched.  The addressed
    ``weapon_ref`` must still sit in the equipped list: a state with no recorded
    weapon cannot be proven still held (fail closed), and a bare ref is kept
    only while its base ref is still equipped.  Returns a sorted map of code to
    the reason the state ended.
    """

    if not isinstance(conditions, Mapping):
        return {}
    addressed, bases = weapon_state_held_refs(equipment_items)
    expired: dict[str, str] = {}
    for code in sorted(conditions):
        meta = conditions.get(code)
        if not isinstance(meta, Mapping):
            continue
        state = meta.get("weapon_state")
        if not isinstance(state, str) or not state:
            continue
        ends_on = meta.get("ends_on")
        if not isinstance(ends_on, list) or not any(
            isinstance(trigger, str) and trigger in WEAPON_STATE_SHED_ENDS_ON
            for trigger in ends_on
        ):
            continue
        weapon_ref = str(meta.get("weapon_ref") or "")
        if not weapon_ref:
            expired[str(code)] = "weapon dropped or stowed"
            continue
        held = weapon_ref in addressed if "@" in weapon_ref else weapon_ref in bases
        if not held:
            expired[str(code)] = "weapon dropped or stowed"
    return expired


def weapon_states_consumed(
    conditions: Any, weapon: Mapping[str, Any],
) -> list[str]:
    """Condition codes of weapon states on this weapon that a landed hit ends."""

    if not isinstance(conditions, Mapping):
        return []
    addressed = _weapon_addressed_ref(weapon)
    if not addressed:
        return []
    codes: set[str] = set()
    for code, meta in conditions.items():
        if not isinstance(meta, Mapping):
            continue
        if not isinstance(meta.get("weapon_state"), str) or not meta["weapon_state"]:
            continue
        if str(meta.get("weapon_ref") or "") != addressed:
            continue
        ends_on = meta.get("ends_on")
        if isinstance(ends_on, list) and "hit" in ends_on:
            codes.add(str(code))
    return sorted(codes)


def rider_damage_type(row: Mapping[str, Any], weapon_damage_type: str) -> str:
    """The resolved damage type of one rider row."""

    declared = str(row.get("damage_type") or "")
    return str(weapon_damage_type) if declared == "weapon" else declared


def rider_charge_cost(row: Mapping[str, Any]) -> dict[str, int] | None:
    """The normalised ``charge_cost`` bounds of one rider row, or ``None``."""

    declared = row.get("charge_cost")
    if not isinstance(declared, Mapping):
        return None
    low = declared.get("min")
    high = declared.get("max")
    if (
        isinstance(low, bool) or not isinstance(low, int)
        or isinstance(high, bool) or not isinstance(high, int)
    ):
        return None
    return {"min": low, "max": high}


def charge_rider_dice(dice: str, charges: int) -> str:
    """``dice`` multiplied by ``charges`` as one plain NdM formula."""

    match = RIDER_CHARGE_DICE_PARTS_RE.fullmatch(str(dice))
    if match is None or isinstance(charges, bool) or not isinstance(charges, int) or charges < 1:
        raise ItemActivationError("charge rider dice must be a plain dice formula")
    return f"{int(match.group(1)) * charges}d{match.group(2)}"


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

"""IT-28: ``activation.effect.mode == "save"`` declaration rules and effect item.

Pure data leaf (only ``character.primitives`` and ``.errors`` imports; the dice
regex and damage-type set are passed in by ``items.activation`` so this module
never touches ``combat.catalog`` and never enters its import-cycle allowlist).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Pattern, TypeGuard

from ..character.primitives import ABILITY_IDS
from .errors import ItemActivationError

ACTIVATION_SAVE_MODES = frozenset({"save"})
#: Only lengths with a canonical combat / world-clock mapping are accepted; a
#: random minute count must not guess a turn counter.
ACTIVATION_SAVE_DURATION_LIFETIME: dict[int, str] = {1: "1_minute", 60: "1_hour"}
ACTIVATION_SAVE_DURATION_MINUTES = frozenset(ACTIVATION_SAVE_DURATION_LIFETIME)
ACTIVATION_SAVE_REPEAT_AT = frozenset({"holder_turn_end", "holder_turn_start"})
ACTIVATION_SAVE_DAMAGE_ON_SUCCESS = frozenset({"none", "full", "half"})
#: IT-34: ``target: "area"`` 只收自源形状（矩形的锥与扁平的扩散）；投掷到某点
#: 的球/柱/直线是另一轴（放置点 + 射程），留给后续片。
ACTIVATION_SAVE_AREA_SHAPES = frozenset({"cone", "emanation"})
ACTIVATION_SAVE_AREA_SIZE_MIN = 5
ACTIVATION_SAVE_AREA_SIZE_MAX = 600
ACTIVATION_SAVE_DC_MIN = 1
ACTIVATION_SAVE_DC_MAX = 30
ACTIVATION_SAVE_RANGE_MAX = 600

#: Payload keys (without ``mode``) of ``save``, wired into
#: ``items.activation._EFFECT_MODE_KEYS``.
SAVE_EFFECT_KEYS = frozenset({
    "ability", "dc", "condition", "duration_minutes", "repeat_save",
    "damage", "damage_type", "damage_on_success", "range_ft",
    "shape", "size_ft", "include_self",
})


def _is_int(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_save_effect(
    effect: Mapping[str, Any], *, target: str,
    dice_re: Pattern[str], damage_types: Iterable[str],
    condition_ids: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Validate and normalise a ``save`` activation effect (fail closed)."""

    damage_type_set = frozenset(damage_types)
    if target not in {"self", "creature", "area", "creatures"}:
        raise ItemActivationError(
            "activation.effect.save requires target self, creature, area or creatures"
        )
    area_target = target == "area"
    ability = effect.get("ability")
    if not isinstance(ability, str) or ability not in ABILITY_IDS:
        raise ItemActivationError(
            f"unknown activation.effect.save ability: {ability!r}"
        )
    dc = effect.get("dc")
    if not _is_int(dc) or not ACTIVATION_SAVE_DC_MIN <= dc <= ACTIVATION_SAVE_DC_MAX:
        raise ItemActivationError(
            "activation.effect.save.dc must be an integer between 1 and 30"
        )

    condition = effect.get("condition")
    has_condition = condition is not None
    if has_condition:
        if not isinstance(condition, str) or not condition:
            raise ItemActivationError(
                "activation.effect.save.condition must be a non-empty string"
            )
        if condition_ids is not None and condition not in frozenset(condition_ids):
            raise ItemActivationError(f"unknown condition: {condition!r}")

    damage = effect.get("damage")
    has_damage = damage is not None
    if not has_condition and not has_damage:
        raise ItemActivationError(
            "activation.effect.save must declare condition or damage"
        )

    minutes = effect.get("duration_minutes")
    minutes_int = minutes if _is_int(minutes) else None
    if has_condition:
        if minutes_int is None or minutes_int not in ACTIVATION_SAVE_DURATION_MINUTES:
            raise ItemActivationError(
                "activation.effect.save.duration_minutes must be 1 or 60"
            )
    elif minutes is not None:
        raise ItemActivationError(
            "activation.effect.save.duration_minutes requires condition"
        )

    repeat = effect.get("repeat_save")
    if repeat is not None and (
        not isinstance(repeat, str)
        or repeat not in ACTIVATION_SAVE_REPEAT_AT
        or not has_condition
    ):
        raise ItemActivationError(
            "activation.effect.save.repeat_save requires condition and must "
            "be holder_turn_end or holder_turn_start"
        )

    damage_type = effect.get("damage_type")
    on_success = effect.get("damage_on_success")
    if has_damage:
        if not isinstance(damage, str) or dice_re.fullmatch(damage) is None:
            raise ItemActivationError(
                "activation.effect.save.damage must be a dice formula"
            )
        if not isinstance(damage_type, str) or damage_type not in damage_type_set:
            raise ItemActivationError(
                "activation.effect.save.damage_type must be a damage type"
            )
        if on_success is not None and (
            not isinstance(on_success, str)
            or on_success not in ACTIVATION_SAVE_DAMAGE_ON_SUCCESS
        ):
            raise ItemActivationError(
                "activation.effect.save.damage_on_success must be none, full or half"
            )
    else:
        if damage_type is not None or on_success is not None:
            raise ItemActivationError(
                "activation.effect.save damage_type / damage_on_success "
                "require damage"
            )

    range_ft = effect.get("range_ft")
    if target == "self" or area_target:
        if range_ft is not None:
            raise ItemActivationError(
                "activation.effect.save.range_ft is only allowed when "
                "target is creature or creatures"
            )
    elif not _is_int(range_ft) or not 1 <= range_ft <= ACTIVATION_SAVE_RANGE_MAX:
        raise ItemActivationError(
            f"activation.effect.save.range_ft must be an integer between "
            f"1 and {ACTIVATION_SAVE_RANGE_MAX}"
        )

    shape = effect.get("shape")
    size_ft = effect.get("size_ft")
    include_self = effect.get("include_self")
    area_size_ft = 0
    if area_target:
        if not isinstance(shape, str) or shape not in ACTIVATION_SAVE_AREA_SHAPES:
            raise ItemActivationError(
                "activation.effect.save.shape must be cone or emanation"
            )
        if not isinstance(size_ft, int) or isinstance(size_ft, bool):
            raise ItemActivationError(
                "activation.effect.save.size_ft must be an integer between "
                f"{ACTIVATION_SAVE_AREA_SIZE_MIN} and {ACTIVATION_SAVE_AREA_SIZE_MAX}"
            )
        if not ACTIVATION_SAVE_AREA_SIZE_MIN <= size_ft <= ACTIVATION_SAVE_AREA_SIZE_MAX:
            raise ItemActivationError(
                "activation.effect.save.size_ft must be an integer between "
                f"{ACTIVATION_SAVE_AREA_SIZE_MIN} and {ACTIVATION_SAVE_AREA_SIZE_MAX}"
            )
        if not isinstance(include_self, bool):
            raise ItemActivationError(
                "activation.effect.save.include_self must be a boolean"
            )
        area_size_ft = size_ft
    elif any(key in effect for key in ("shape", "size_ft", "include_self")):
        raise ItemActivationError(
            "activation.effect.save shape, size_ft and include_self require target area"
        )

    normalised: dict[str, Any] = {
        "mode": "save", "ability": ability, "dc": int(dc),
    }
    if has_condition:
        normalised["condition"] = condition
        normalised["duration_minutes"] = minutes_int
    if repeat is not None:
        normalised["repeat_save"] = repeat
    if has_damage:
        normalised["damage"] = damage
        normalised["damage_type"] = damage_type
        if on_success is not None:
            normalised["damage_on_success"] = on_success
    if range_ft is not None:
        normalised["range_ft"] = int(range_ft)
    if area_target:
        normalised["shape"] = shape
        normalised["size_ft"] = area_size_ft
        normalised["include_self"] = include_self
    return normalised


def activation_save_effect_item(effect: Mapping[str, Any]) -> dict[str, Any]:
    """Project a validated ``save`` effect to a v2 condition effect item."""

    code = effect.get("condition")
    if not isinstance(code, str) or not code:
        raise ItemActivationError(
            "activation save effect item requires a condition"
        )
    minutes = effect.get("duration_minutes")
    duration = ACTIVATION_SAVE_DURATION_LIFETIME.get(minutes) if _is_int(minutes) else None
    if duration is None:
        raise ItemActivationError(
            "activation save effect item requires a supported duration_minutes"
        )
    item: dict[str, Any] = {
        "condition": {"code": code},
        "lifetime": {"duration": duration},
    }
    repeat = effect.get("repeat_save")
    if isinstance(repeat, str) and repeat in ACTIVATION_SAVE_REPEAT_AT:
        item["upkeep"] = {
            "repeat_save": str(effect["ability"]),
            "repeat_save_at": repeat,
        }
    return item

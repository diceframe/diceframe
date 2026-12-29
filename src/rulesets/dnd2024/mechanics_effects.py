"""dnd2024 enabled mechanics effect matrix (ABI v1 §7, L3b first runtime).

Only the neutral-subset operations are enabled in v1; dnd2024-bound ops
(``force_save``, ``make_attack``, ``set_concentration``, ``grant_action``,
``grant_reaction``) stay disabled and fail with ``mechanics_effect_unsupported``.
Parameter shapes are intentionally minimal and closed: extra fields reject the
whole batch.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from src.plugin_host.mechanics.effects import EffectMatrix, check_effect_fields

DND2024_RUNTIME_ID = "core:dnd2024"

_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_DAMAGE_TYPE_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
_MAX_AMOUNT = 1_000_000
_MAX_DURATION_ROUNDS = 1000


def _require_name(effect: Mapping[str, Any], field: str) -> str:
    value = effect.get(field)
    if not isinstance(value, str) or not _NAME_RE.match(value):
        raise ValueError(f"{field} must be a canonical snake_case name")
    return value


def _require_int(effect: Mapping[str, Any], field: str, *, minimum: int, maximum: int) -> int:
    value = effect.get(field)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{field} must be an integer")
    if value < minimum or value > maximum:
        raise ValueError(f"{field} must be between {minimum} and {maximum}")
    return value


def _validate_deal_damage(effect: Mapping[str, Any]) -> Mapping[str, Any]:
    check_effect_fields(effect, required=frozenset({"amount"}), optional=frozenset({"damage_type"}))
    params: dict[str, Any] = {
        "amount": _require_int(effect, "amount", minimum=1, maximum=_MAX_AMOUNT),
    }
    if "damage_type" in effect:
        raw_type = effect.get("damage_type")
        if not isinstance(raw_type, str) or not _DAMAGE_TYPE_RE.match(raw_type):
            raise ValueError("damage_type must be a canonical snake_case name")
        params["damage_type"] = raw_type
    return params


def _validate_heal(effect: Mapping[str, Any]) -> Mapping[str, Any]:
    check_effect_fields(effect, required=frozenset({"amount"}))
    return {"amount": _require_int(effect, "amount", minimum=1, maximum=_MAX_AMOUNT)}


def _validate_apply_condition(effect: Mapping[str, Any]) -> Mapping[str, Any]:
    check_effect_fields(
        effect,
        required=frozenset({"condition"}),
        optional=frozenset({"duration_rounds"}),
    )
    params: dict[str, Any] = {"condition": _require_name(effect, "condition")}
    if "duration_rounds" in effect:
        params["duration_rounds"] = _require_int(
            effect, "duration_rounds", minimum=1, maximum=_MAX_DURATION_ROUNDS,
        )
    return params


def _validate_remove_condition(effect: Mapping[str, Any]) -> Mapping[str, Any]:
    check_effect_fields(effect, required=frozenset({"condition"}))
    return {"condition": _require_name(effect, "condition")}


def _validate_resource_change(effect: Mapping[str, Any]) -> Mapping[str, Any]:
    check_effect_fields(effect, required=frozenset({"resource", "amount"}))
    return {
        "resource": _require_name(effect, "resource"),
        "amount": _require_int(effect, "amount", minimum=1, maximum=_MAX_AMOUNT),
    }


DND2024_EFFECT_VALIDATORS = {
    "apply_condition": _validate_apply_condition,
    "remove_condition": _validate_remove_condition,
    "deal_damage": _validate_deal_damage,
    "heal": _validate_heal,
    "add_resource": _validate_resource_change,
    "consume_resource": _validate_resource_change,
    "restore_resource": _validate_resource_change,
}

ENABLED_EFFECT_OPS = frozenset(DND2024_EFFECT_VALIDATORS)

DND2024_EFFECT_MATRIX = EffectMatrix(
    runtime_id=DND2024_RUNTIME_ID,
    validators=DND2024_EFFECT_VALIDATORS,
)

__all__ = [
    "DND2024_EFFECT_MATRIX",
    "DND2024_EFFECT_VALIDATORS",
    "DND2024_RUNTIME_ID",
    "ENABLED_EFFECT_OPS",
]

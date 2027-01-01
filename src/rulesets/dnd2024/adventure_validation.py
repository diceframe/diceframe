"""D&D 2024 adventure content validation (MOD-01, 母方案 §8/§185/§186).

D&D encounter 的 mechanics 校验从 generic Adventure loader 迁入本模块：
hp / armor_class / attacks / damage / attack_bonus 的存在性与数值边界由
**D&D runtime** 拥有，generic loader 保持规则无关。

本模块在导入时把 validator 注册到 ``src.adventures.runtime_validation``
（runtime id = ``core:dnd2024``）；生产组合（common_factory → ruleset
builtin registry）必然导入 dnd2024 runtime，注册随组合发生。错误类型沿用
``AdventureBundleError``，保证 v1 行为兼容（既有测试与调用方的异常契约不变）。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.adventures.bundle import AdventureBundleError
from src.adventures.runtime_validation import register_adventure_validator

_ENCOUNTER_ENEMY_HP_BOUNDS = (1, 100000)
_ENCOUNTER_ENEMY_AC_BOUNDS = (1, 40)
_ENCOUNTER_ATTACK_BONUS_BOUNDS = (-20, 20)
_ADVANCEMENT_ENTITY_KEYS = frozenset({
    "schema_version", "kind", "id", "source_ref", "automation_level",
    "name", "summary", "description", "milestones",
})
_ADVANCEMENT_RECORD_KEYS = frozenset({"milestone_id", "target_level"})
_MAX_ADVANCEMENT_BINDINGS = 256
_MAX_CHARACTER_LEVEL = 20


def _required_text(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise AdventureBundleError(f"{label} is required")
    return text


def _bounded_int(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise AdventureBundleError(f"{label} must be an integer")
    if not minimum <= value <= maximum:
        raise AdventureBundleError(f"{label} must be between {minimum} and {maximum}")
    return value


def validate_dnd2024_adventure_content(
    entities: Mapping[str, Mapping[str, dict[str, Any]]],
) -> None:
    """Validate D&D mechanics inside adventure encounter catalogs."""

    for catalog in entities.get("encounter_catalog", {}).values():
        presets = catalog.get("presets") if isinstance(catalog, Mapping) else None
        for preset in presets or []:
            if not isinstance(preset, Mapping):
                continue
            preset_id = str(preset.get("id") or "")
            for enemy in preset.get("enemies") or []:
                if not isinstance(enemy, Mapping):
                    continue
                _bounded_int(
                    enemy.get("hp", 0), "encounter enemy hp",
                    *_ENCOUNTER_ENEMY_HP_BOUNDS,
                )
                _bounded_int(
                    enemy.get("armor_class", 0), "encounter enemy armor_class",
                    *_ENCOUNTER_ENEMY_AC_BOUNDS,
                )
                attacks = enemy.get("attacks")
                if not isinstance(attacks, list) or not attacks:
                    raise AdventureBundleError(
                        f"encounter enemy must contain attacks: {preset_id}"
                    )
                for attack in attacks:
                    if not isinstance(attack, Mapping):
                        raise AdventureBundleError(
                            f"encounter attack must be an object: {preset_id}"
                        )
                    _required_text(attack.get("id"), "encounter attack id")
                    _required_text(attack.get("damage"), "encounter attack damage")
                    _bounded_int(
                        attack.get("attack_bonus", 0), "encounter attack bonus",
                        *_ENCOUNTER_ATTACK_BONUS_BOUNDS,
                    )
    _validate_advancement_tables(entities)


def _validate_advancement_tables(entities: Mapping[str, Mapping[str, dict[str, Any]]]) -> None:
    tables = entities.get("advancement_table") or {}
    if not isinstance(tables, Mapping):
        raise AdventureBundleError("advancement_table entities must be a mapping")
    if len(tables) > 1:
        raise AdventureBundleError("adventure package allows at most one advancement_table entity")
    for table in tables.values():
        extra = sorted(set(table) - _ADVANCEMENT_ENTITY_KEYS)
        if extra:
            raise AdventureBundleError(f"advancement_table has unknown field: {extra[0]!r}")
        rows = table.get("milestones")
        if not isinstance(rows, list) or not 1 <= len(rows) <= _MAX_ADVANCEMENT_BINDINGS:
            raise AdventureBundleError("advancement_table milestones must be a non-empty bounded list")
        adventures = list((entities.get("adventure") or {}).values())
        adventure = adventures[0] if adventures else {}
        declared = {
            str(item.get("id") or "")
            for item in (adventure.get("milestones") or [])
            if isinstance(item, Mapping)
        }
        seen: set[str] = set()
        for row in rows:
            if not isinstance(row, Mapping) or set(row) != _ADVANCEMENT_RECORD_KEYS:
                raise AdventureBundleError(
                    "advancement milestone row requires exactly milestone_id and target_level"
                )
            milestone_id = _required_text(row.get("milestone_id"), "advancement milestone_id")
            if milestone_id not in declared:
                raise AdventureBundleError(f"advancement milestone is not declared: {milestone_id}")
            if milestone_id in seen:
                raise AdventureBundleError(f"duplicate advancement milestone_id: {milestone_id}")
            seen.add(milestone_id)
            _bounded_int(
                row.get("target_level"), "advancement target_level",
                1, _MAX_CHARACTER_LEVEL,
            )


register_adventure_validator("core:dnd2024", validate_dnd2024_adventure_content)

__all__ = ["validate_dnd2024_adventure_content"]

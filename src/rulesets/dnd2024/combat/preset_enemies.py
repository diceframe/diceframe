"""Enemy instances for one encounter preset, and the one failure that is not fatal.

A preset names its enemies three ways: an inline stat block, a reference into
the ruleset monster catalog (``creature``), or a reference into the runtime
content catalog (``ref``). This module resolves all three; the engine only asks.

A ``creature`` reference is resolved here rather than at load time, because
neither loader can see the monster catalog. That makes this the first place a
wrong name shows up -- and the preset list is built for every viewer on every
request. One broken reference therefore costs its own preset and nothing else:
the preset is left out, so starting it is refused ("not available"), while the
rest of the table keeps working. Nothing is ever substituted; fail closed is
kept per preset instead of being paid for by the whole table.
"""

from __future__ import annotations

import logging
from copy import deepcopy
from typing import Any, Mapping

from src.rulesets.dnd2024.content.contracts import CatalogContractError
from src.rulesets.dnd2024.content.encounter import expand_encounter_enemies
from src.rulesets.dnd2024.encounters import (
    EncounterRefError,
    resolve_creature_refs,
    uses_creature_refs,
)
from src.rulesets.dnd2024.statblock_schema import StatblockSchemaError

from .primitives import CombatIntentError

logger = logging.getLogger(__name__)


def resolve_preset_enemies(
    preset: Mapping[str, Any],
    creature_records: Mapping[str, Mapping[str, Any]],
    *,
    content_catalog: Any,
    content_source: str,
) -> list[dict[str, Any]] | None:
    """Enemy instances for one preset, or ``None`` when the preset must be skipped.

    FIX-03 §5.3：引用式敌人（``enemies[].ref``）经运行时内容目录解析为
    canonical enemy 实例；内联 statblock（v1 冒险包）原样保留。解析失败
    fail closed —— 绝不用别的怪物顶上。

    ``enemies[].creature`` 是同一件事的另一条来源：它指向**规则集怪物
    目录**（而不是模块内容目录），供规则集自带的预设使用。内联副本会与
    目录分叉——自带预设里的狼曾经没有 traits、咬击也没有 prone rider，
    于是同一只狼在野外遭遇里会绊倒人、在教学遭遇里不会。

    Only the ``creature`` reference and an invalid per-entry ``overrides``
    merge are skipped per preset: the preset disappears from the table (so
    starting it is refused as "not available") while the rest keep working.
    A missing ``ref`` into the content catalog keeps raising: a missing runtime
    catalog is a configuration state of the whole table, not one bad row, and
    hiding it per preset would make every module encounter quietly vanish.
    """

    enemies = preset.get("enemies")
    if not isinstance(enemies, list):
        return []
    if not any(isinstance(entry, dict) and entry.get("ref") for entry in enemies):
        if uses_creature_refs(enemies):
            try:
                return resolve_creature_refs(
                    creature_records, enemies,
                    label=f"encounter preset {str(preset.get('id') or '')}",
                )
            except EncounterRefError as exc:
                logger.warning("encounter preset %s skipped: %s", preset.get("id"), exc)
                return None
        return deepcopy(enemies)
    if content_catalog is None:
        raise CombatIntentError(
            "module encounter requires the runtime content catalog"
        )
    refs = [entry for entry in enemies if isinstance(entry, dict)]
    if len(refs) != len(enemies):
        raise CombatIntentError("encounter enemy entry must be an object")
    try:
        return expand_encounter_enemies(
            content_catalog,
            refs,
            default_source=str(preset.get("source_ref") or content_source or ""),
            encounter_id=str(preset.get("id") or ""),
        )
    except (CatalogContractError, StatblockSchemaError) as exc:
        # 条目覆写合并后不合法：只跳过这一条预设（列表与开战都不会崩），
        # 其余预设照常可用；开战请求会因预设不可用被权威校验拒绝。
        logger.warning(
            "encounter preset %s skipped: invalid enemy overrides: %s",
            preset.get("id"), exc,
        )
        return None


__all__ = ["resolve_preset_enemies"]

"""D&D 2024 module content catalog contracts (DNDMOD-00, 母方案 §29/§110).

模块 ruleset catalog 的**数据契约**：monster / npc_statblock / item /
encounter_profile 四类首版内容的持久化 shape 与 fail-closed 校验。

monster / npc_statblock 的 stat block 字段与合法性已对齐到
``src.rulesets.dnd2024.statblock_schema`` 与战斗校验器
``validate_enemy_profiles``：本模块不再保存第二份字段白名单或数值/骰式规则，
只校验内容记录身份（profile_id/statblock_id、name、source_ref、abilities）并
把记录投影给战斗校验器。两个口径由 ``tests/test_dndmod_statblock_alignment.py``
的 SRD 全量对照与字段无白名单守卫钉住。

- 引用使用 ``src.content_modules.refs`` 的 ContentRef（MOD-05），encounter
  敌人以 ContentRef 指向 core / module / adventure-local 怪物（母方案 §112）；
- source 语法沿用 ``world.contracts.validate_source_ref``（MOD-05 同源真值）。

本模块只校验 shape；目录的装载 / 解析链 / 优先级在 DNDMOD-01/02。
"""

from __future__ import annotations

import copy
import re
from typing import Any

from src.content_modules.refs import parse_content_ref
from src.engine.world.contracts import validate_source_ref
from src.rulesets.dnd2024.encounters.events import (
    EVENT_TABLE_KIND,
    EncounterTable,
    EventTableError,
)
from src.rulesets.dnd2024.statblock_schema import (
    ABILITY_SCORES,
    CREATURE_TYPES,
    DAMAGE_DICE_RE,
    STATBLOCK_PROFILE_KEYS,
    StatblockSchemaError,
    profile_to_enemy_profile,
    valid_profile_id,
    validate_abilities,
)

CATALOG_KINDS = ("monster", "npc_statblock", "item", "encounter_profile", "event_table")

_ENCOUNTER_DIFFICULTIES = ("story", "standard", "challenging", "lethal")


class CatalogContractError(ValueError):
    """A module catalog record is invalid: fail closed."""


def _bounded_int(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise CatalogContractError(f"{label} must be an integer in {minimum}..{maximum}")
    return value


def _required_text(value: Any, label: str, *, maximum: int = 200) -> str:
    text = str(value or "").strip()
    if not text:
        raise CatalogContractError(f"{label} is required")
    if len(text) > maximum:
        raise CatalogContractError(f"{label} is too long (>{maximum})")
    return text


def _optional_source_ref(value: Any, label: str) -> str | None:
    if value is None:
        return None
    try:
        return validate_source_ref(value)
    except ValueError as exc:
        raise CatalogContractError(f"{label}: {exc}") from exc


def _validate_statblock(record: Any, *, kind: str) -> dict[str, Any]:
    """Validate one content-pack stat block through the canonical schema.

    Mechanics acceptance is delegated to the combat validator; this adapter
    owns only catalog identity/provenance fields and the abilities shape.
    """

    if kind == "monster":
        record_noun, label, id_field = "monster profile", "monster", "profile_id"
        allowed = set(STATBLOCK_PROFILE_KEYS)
    else:
        record_noun, label, id_field = "npc statblock", "npc", "statblock_id"
        allowed = (set(STATBLOCK_PROFILE_KEYS) - {"profile_id"}) | {"statblock_id"}
    if not isinstance(record, dict):
        raise CatalogContractError(f"{record_noun} must be an object")
    extra = sorted(set(record) - allowed)
    if extra:
        raise CatalogContractError(f"{record_noun} has unknown field: {extra[0]!r}")
    record_id = _required_text(record.get(id_field), f"{label} {id_field}", maximum=64)
    if not valid_profile_id(record_id):
        raise CatalogContractError(f"{label} {id_field} is invalid: {record_id!r}")
    name = _required_text(record.get("name"), f"{label} name")
    source_ref = _optional_source_ref(record.get("source_ref"), f"{label} source_ref")
    try:
        abilities = validate_abilities(record.get("abilities"), f"{label} {record_id}")
    except StatblockSchemaError as exc:
        raise CatalogContractError(str(exc)) from exc

    normalized = copy.deepcopy(record)
    normalized[id_field] = record_id
    normalized["name"] = name
    normalized["source_ref"] = source_ref
    normalized["abilities"] = abilities
    normalized["description"] = str(record.get("description") or "")
    if "creature_type" in normalized and not normalized["creature_type"]:
        normalized.pop("creature_type")
    if "speed" not in normalized and "speeds" not in normalized:
        normalized["speed"] = 30
    attacks = normalized.get("attacks")
    if isinstance(attacks, list):
        for attack in attacks:
            if not isinstance(attack, dict):
                continue
            attack.setdefault("name", str(attack.get("id") or ""))
            attack.setdefault("attack_bonus", 0)
            attack.setdefault("range", 5)

    # Lazy import: combat modules may import the content package during
    # startup; the dependency is intentionally one-way at call time.
    from src.rulesets.dnd2024.combat.primitives import CombatIntentError
    from src.rulesets.dnd2024.statblock_validation import validate_enemy_profiles

    enemy = profile_to_enemy_profile(normalized, record_id)
    try:
        validate_enemy_profiles([enemy])
    except CombatIntentError as exc:
        raise CatalogContractError(str(exc)) from exc
    return normalized


def validate_monster_profile(record: Any) -> dict[str, Any]:
    """Validate one module monster profile (mechanics authority: D&D runtime)."""

    return _validate_statblock(record, kind="monster")


def validate_npc_statblock(record: Any) -> dict[str, Any]:
    """Validate one module NPC statblock.

    NPC statblock = monster mechanics + 剧情身份字段；它与 world 侧的
    ``npc:<id>`` entity 是两回事（母方案 §187：world 身份 + rules 数据，
    经 Adventure definition 绑定）。
    """

    return _validate_statblock(record, kind="npc")


ITEM_CATEGORIES = ("equipment", "consumable", "treasure", "tool", "key_item")


def validate_item_record(record: Any) -> dict[str, Any]:
    """Validate one module item record.

    v1 只承载身份 / 类别 / 描述；装备与数量的 mechanics 归 character/economy
    侧（母方案 §189：不能同一 item 数量两边 authoritative）。

    ``ruleset_item_ref`` 是本切片唯一新增的字段：它把 content-pack 物品**映射**
    到规则集物品身份，本身不携带任何机械。存在性不在这里校验（contracts 层
    没有 bundle 上下文），由消费侧 fail closed。
    """

    if not isinstance(record, dict):
        raise CatalogContractError("item record must be an object")
    allowed = {"item_id", "name", "source_ref", "category", "description", "ruleset_item_ref"}
    extra = sorted(set(record) - allowed)
    if extra:
        raise CatalogContractError(f"item record has unknown field: {extra[0]!r}")
    item_id = _required_text(record.get("item_id"), "item_id", maximum=64)
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", item_id):
        raise CatalogContractError(f"item_id is invalid: {item_id!r}")
    category = record.get("category")
    if category not in ITEM_CATEGORIES:
        raise CatalogContractError(f"item category is invalid: {category!r}")
    ruleset_item_ref = record.get("ruleset_item_ref")
    if ruleset_item_ref is not None:
        ruleset_item_ref = _required_text(
            ruleset_item_ref, "ruleset_item_ref", maximum=70,
        )
        match = re.fullmatch(r"item:([a-z0-9][a-z0-9_.-]{0,63})", ruleset_item_ref)
        if match is None:
            raise CatalogContractError(
                f"ruleset_item_ref is invalid: {ruleset_item_ref!r}"
            )
    else:
        ruleset_item_ref = ""
    validated = {
        "item_id": item_id,
        "name": _required_text(record.get("name"), "item name"),
        "source_ref": _optional_source_ref(record.get("source_ref"), "item source_ref"),
        "category": category,
        "description": str(record.get("description") or ""),
    }
    if ruleset_item_ref:
        # 未声明时不落键：既有记录形状不变，旧内容与旧断言零影响。
        validated["ruleset_item_ref"] = ruleset_item_ref
    return validated


def validate_encounter_profile(record: Any) -> dict[str, Any]:
    """Validate one module encounter profile.

    敌人以 **ContentRef** 指向 core / module / adventure-local 怪物
    （母方案 §112）；本契约只校验 ref 语法与数量边界，解析在 DNDMOD-02。
    """

    if not isinstance(record, dict):
        raise CatalogContractError("encounter profile must be an object")
    allowed = {"encounter_id", "name", "source_ref", "difficulty", "enemies", "description"}
    extra = sorted(set(record) - allowed)
    if extra:
        raise CatalogContractError(f"encounter profile has unknown field: {extra[0]!r}")
    encounter_id = _required_text(record.get("encounter_id"), "encounter_id", maximum=64)
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", encounter_id):
        raise CatalogContractError(f"encounter_id is invalid: {encounter_id!r}")
    difficulty = record.get("difficulty")
    if difficulty not in _ENCOUNTER_DIFFICULTIES:
        raise CatalogContractError(f"encounter difficulty is invalid: {difficulty!r}")
    enemies = record.get("enemies")
    if not isinstance(enemies, list) or not 1 <= len(enemies) <= 20:
        raise CatalogContractError("encounter requires 1 to 20 enemy entries")
    # encounter 内的 v1 裸 ref（kind:id）默认归属 encounter 自己的模块来源
    # （母方案 §9：v1 引用解释为"当前 Adventure/包 本地"）。
    default_ref_source = str(record.get("source_ref") or "") or None
    normalized_enemies: list[dict[str, Any]] = []
    for enemy in enemies:
        if not isinstance(enemy, dict):
            raise CatalogContractError("encounter enemy entry must be an object")
        allowed_enemy = {"ref", "count"}
        extra_enemy = sorted(set(enemy) - allowed_enemy)
        if extra_enemy:
            raise CatalogContractError(
                f"encounter enemy entry has unknown field: {extra_enemy[0]!r}"
            )
        try:
            ref = parse_content_ref(enemy.get("ref"), default_source=default_ref_source)
        except ValueError as exc:
            raise CatalogContractError(f"encounter enemy ref: {exc}") from exc
        normalized_enemies.append({
            "ref": {"source": ref.source, "kind": ref.kind, "id": ref.id},
            "count": _bounded_int(enemy.get("count", 1), "encounter enemy count", 1, 20),
        })
    return {
        "encounter_id": encounter_id,
        "name": _required_text(record.get("name"), "encounter name"),
        "source_ref": _optional_source_ref(record.get("source_ref"), "encounter source_ref"),
        "difficulty": difficulty,
        "description": str(record.get("description") or ""),
        "enemies": normalized_enemies,
    }


def validate_event_table(record: Any) -> dict[str, Any]:
    """Validate one module road-event table by building the runtime's own table.

    The rows are checked by ``EncounterTable.from_entity`` and not by a copy of its
    rules: overlapping unconditional rolls, ``minutes`` bounds and the ``road.``
    fact namespace all live there, and a second implementation would drift until
    a table validates here and throws mid-journey.  One source table is a layer
    and may leave d100 slots for a lower layer (the ruleset's ``default``
    environment); coverage of all 1..100 is checked on the *composed* table by
    the journey validator and selector, where the layers are known.

    Beyond the runtime's own checks this contract refuses one thing the engine
    would only discover by silence: a declared tier band that no environment
    carries, or an environment tier no band can ever select.  Either way the
    rows exist and can never be rolled, which is the "legal but mute" content
    bug this slice exists to prevent.
    """

    if not isinstance(record, dict):
        raise CatalogContractError("event table must be an object")
    allowed = {"event_id", "name", "source_ref", "environments", "tiers"}
    extra = sorted(set(record) - allowed)
    if extra:
        raise CatalogContractError(f"event table has unknown field: {extra[0]!r}")
    event_id = _required_text(record.get("event_id"), "event_id", maximum=60)
    if re.fullmatch(r"[a-z][a-z0-9_]{0,59}", event_id) is None:
        raise CatalogContractError(f"event_id is invalid: {event_id!r}")
    try:
        table = EncounterTable.from_entity({
            "kind": EVENT_TABLE_KIND,
            "id": event_id,
            "environments": record.get("environments"),
            "tiers": record.get("tiers"),
        })
    except EventTableError as exc:
        raise CatalogContractError(f"event table {event_id}: {exc}") from None
    _validate_event_table_bands(event_id, table)
    return {
        "event_id": event_id,
        "name": str(record.get("name") or "").strip(),
        "source_ref": _optional_source_ref(record.get("source_ref"), "event table source_ref"),
        "environments": record.get("environments"),
        "tiers": record.get("tiers") if isinstance(record.get("tiers"), list) else [],
    }


def _validate_event_table_bands(event_id: str, table: EncounterTable) -> None:
    """Every declared band must be reachable, and every tier must be declared."""

    bands = table.tiers
    if not bands:
        # No declared bands: ``tier_for_levels`` falls back to parsing ids such
        # as ``"1-4"``, so there is nothing to cross-check.
        return
    for tier_id, low, high in bands:
        if low > high:
            raise CatalogContractError(
                f"event table {event_id} tier {tier_id!r} has levels {low}..{high}"
            )
    ordered = sorted(bands, key=lambda band: band[1])
    for (first, _, first_high), (second, second_low, _) in zip(ordered, ordered[1:]):
        if second_low <= first_high:
            raise CatalogContractError(
                f"event table {event_id} tiers {first!r} and {second!r} overlap"
            )
    declared = {tier_id for tier_id, _, _ in bands}
    for environment, tiers in table.environments.items():
        present = set(tiers)
        unreachable = sorted(present - declared)
        if unreachable:
            raise CatalogContractError(
                f"event table {event_id} environment {environment!r} declares tier "
                f"{unreachable[0]!r}, which no level band selects"
            )
        missing = sorted(declared - present)
        if missing:
            raise CatalogContractError(
                f"event table {event_id} environment {environment!r} has no rows for "
                f"declared tier {missing[0]!r}"
            )


__all__ = [
    "ABILITY_SCORES",
    "CATALOG_KINDS",
    "ITEM_CATEGORIES",
    "CatalogContractError",
    "DAMAGE_DICE_RE",
    "validate_encounter_profile",
    "validate_event_table",
    "validate_item_record",
    "validate_monster_profile",
    "validate_npc_statblock",
]

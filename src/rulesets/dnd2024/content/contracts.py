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
from functools import lru_cache
from pathlib import Path
import re
from typing import Any

from src.content_modules.refs import parse_content_ref
from src.engine.world.contracts import validate_source_ref
from src.rulesets.bundle import LoadedRulesetBundle, RulesetBundleLoader
from src.rulesets.dnd2024.combat.catalog import CombatCatalogError, Dnd2024CombatCatalog
from src.rulesets.dnd2024.content.diagnostics import FALLBACK_DIAGNOSTIC_CODE
from src.rulesets.dnd2024.spells.catalog import SCHOOLS, SpellCatalogError, _validate_spell_fields, spell_descriptions
from src.rulesets.dnd2024.encounters.events import (
    EVENT_TABLE_KIND,
    EncounterTable,
    EventTableError,
)
from src.rulesets.dnd2024.statblock_schema import (
    ABILITY_SCORES,
    CREATURE_TYPES,
    DAMAGE_DICE_RE,
    STATBLOCK_OVERRIDE_KEYS,
    STATBLOCK_PROFILE_KEYS,
    VARIANT_AUTHOR_KEYS,
    StatblockSchemaError,
    apply_statblock_overrides,
    profile_to_enemy_profile,
    valid_profile_id,
    validate_abilities,
)

CATALOG_KINDS = ("monster", "npc_statblock", "item", "encounter_profile", "event_table", "spell")

# Top-level author-key sets for the D&D content contracts.  They are the single
# source for validation and for the neutral kind-contract descriptors
# (``src.rulesets.dnd2024.content.kind_contracts``); add a key here, never in a
# second field list.
ITEM_RECORD_KEYS = frozenset({
    "item_id", "name", "source_ref", "category", "description", "ruleset_item_ref",
})
ENCOUNTER_PROFILE_KEYS = frozenset({
    "encounter_id", "name", "source_ref", "difficulty", "enemies", "description",
})
# V1: encounter entries may carry per-entry stat-block overrides.
ENCOUNTER_ENEMY_ENTRY_KEYS = frozenset({"ref", "count", "overrides"})
EVENT_TABLE_RECORD_KEYS = frozenset({
    "event_id", "name", "source_ref", "environments", "tiers",
})
ENCOUNTER_DIFFICULTIES = ("story", "standard", "challenging", "lethal")
_ENCOUNTER_DIFFICULTIES = ENCOUNTER_DIFFICULTIES


class CatalogContractError(ValueError):
    """A module catalog record is invalid: fail closed."""

    def __init__(self, message: str, *, code: str = FALLBACK_DIAGNOSTIC_CODE) -> None:
        super().__init__(message)
        self.code = code


def _bounded_int(
    value: Any,
    label: str,
    minimum: int,
    maximum: int,
    *,
    code: str = FALLBACK_DIAGNOSTIC_CODE,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise CatalogContractError(
            f"{label} must be an integer in {minimum}..{maximum}", code=code,
        )
    return value


def _required_text(value: Any, label: str, *, maximum: int = 200) -> str:
    text = str(value or "").strip()
    if not text:
        raise CatalogContractError(f"{label} is required", code="field_required")
    if len(text) > maximum:
        raise CatalogContractError(
            f"{label} is too long (>{maximum})", code="field_too_long",
        )
    return text


def _optional_source_ref(value: Any, label: str) -> str | None:
    if value is None:
        return None
    try:
        return validate_source_ref(value)
    except ValueError as exc:
        raise CatalogContractError(
            f"{label}: {exc}", code="invalid_source_ref",
        ) from exc


def validate_statblock_overrides(value: Any, *, label: str) -> dict[str, Any]:
    """Validate one flat stat-block override object (variant or encounter entry).

    Only mechanic keys derived from :data:`STATBLOCK_OVERRIDE_KEYS` are
    allowed; identity, display, provenance, runtime-only and unknown keys are
    refused by name, and ``null`` is never a replacement value.
    """

    if not isinstance(value, dict):
        raise CatalogContractError(
            f"{label} must be an object", code="invalid_overrides",
        )
    extra = sorted(set(value) - STATBLOCK_OVERRIDE_KEYS)
    if extra:
        raise CatalogContractError(
            f"{label}.{extra[0]} is not an overridable stat block field",
            code="invalid_override_field",
        )
    for key, item in value.items():
        if item is None:
            raise CatalogContractError(
                f"{label}.{key} must not be null", code="invalid_override_value",
            )
    return copy.deepcopy(value)


def _override_field_hint(overrides: dict[str, Any], message: str) -> str:
    """Best-effort field name for a merged-stat-block validation failure."""

    keys = sorted(str(key) for key in overrides)
    if not keys:
        return ""
    if len(keys) == 1:
        return keys[0]
    lowered = message.lower()
    for key in keys:
        if key.lower() in lowered:
            return key
        if key.endswith("s") and key[:-1].lower() in lowered:
            return key
    return ""


def build_variant_statblock(
    base_record: Any,
    variant: dict[str, Any],
    *,
    kind: str,
) -> dict[str, Any]:
    """Resolve one validated variant over an already resolved base record.

    The variant's own identity, optional ``name`` / ``description`` and
    provenance overlay the merged base; every failure is located at
    ``<kind> <id> overrides[.<field>]`` so it never reads like a base error.
    """

    id_field = "profile_id" if kind == "monster" else "statblock_id"
    record_id = str(variant[id_field])
    location = f"{kind} {record_id} overrides"
    overrides = validate_statblock_overrides(
        variant.get("overrides", {}), label=location,
    )
    merged = apply_statblock_overrides(base_record, overrides)
    merged[id_field] = record_id
    if "name" in variant:
        merged["name"] = variant["name"]
    if "description" in variant:
        merged["description"] = variant["description"]
    # Variant provenance is its own (possibly absent); never inherit base's.
    merged["source_ref"] = variant.get("source_ref")
    try:
        if kind == "monster":
            return validate_monster_profile(merged)
        return validate_npc_statblock(merged)
    except CatalogContractError as exc:
        field = _override_field_hint(overrides, str(exc))
        where = f"{location}.{field}" if field else location
        raise CatalogContractError(f"{where}: {exc}", code=exc.code) from exc


def apply_encounter_overrides(
    base_profile: Any,
    overrides: Any,
    *,
    location: str,
) -> dict[str, Any]:
    """Apply one encounter entry's overrides and re-run the full stat-block check."""

    normalized = validate_statblock_overrides(overrides, label=location)
    merged = apply_statblock_overrides(base_profile, normalized)
    try:
        return validate_monster_profile(merged)
    except CatalogContractError as exc:
        field = _override_field_hint(normalized, str(exc))
        where = f"{location}.{field}" if field else location
        raise CatalogContractError(f"{where}: {exc}", code=exc.code) from exc


def validate_variant_base(
    raw: Any, *, kind: str, label: str, owner_source: str,
) -> Any:
    """Public entry for the variant ``base`` contract.

    ``tools.df_import.plan_check`` calls this instead of keeping a second copy
    of the syntax/kind/source whitelist, so offline authoring and catalog
    loading cannot drift.  Returns the normalized base ref: ``kind:id`` for a
    bare string, or ``{"source", "kind", "id"}`` for an explicit object.
    """

    return _validate_variant_base(raw, kind=kind, label=label, owner_source=owner_source)


def _validate_variant_base(
    raw: Any, *, kind: str, label: str, owner_source: str,
) -> Any:
    """Validate a variant's ``base`` ref syntax, kind and source whitelist."""

    base_label = f"{label} base"
    expected_kind = "monster" if kind == "monster" else "npc_statblock"
    if isinstance(raw, str):
        try:
            ref = parse_content_ref(
                raw, default_source=owner_source or "module:unowned",
            )
        except ValueError as exc:
            raise CatalogContractError(f"{base_label}: {exc}", code="invalid_variant_base") from exc
        if ref.kind != expected_kind:
            raise CatalogContractError(
                f"{base_label}: base kind must match {expected_kind!r}, got {ref.kind!r}",
                code="invalid_variant_base",
            )
        # 裸 kind:id 归本记录所属来源，不回溯、不猜；保留裸拼法供审计/再校验。
        return f"{ref.kind}:{ref.id}"
    if isinstance(raw, dict):
        try:
            ref = parse_content_ref(raw, default_source="")
        except ValueError as exc:
            raise CatalogContractError(f"{base_label}: {exc}", code="invalid_variant_base") from exc
        if not ref.explicit:
            raise CatalogContractError(
                f"{base_label}: content ref has no source: {raw!r}", code="invalid_variant_base",
            )
        if ref.kind != expected_kind:
            raise CatalogContractError(
                f"{base_label}: base kind must match {expected_kind!r}, got {ref.kind!r}",
                code="invalid_variant_base",
            )
        core_allowed = kind == "monster" and ref.source == "core:srd"
        own_allowed = bool(owner_source) and ref.source == owner_source
        if not (core_allowed or own_allowed):
            raise CatalogContractError(
                f"{base_label}: base source is not allowed: {ref.source!r}",
                code="invalid_variant_base",
            )
        return {"source": ref.source, "kind": ref.kind, "id": ref.id}
    raise CatalogContractError(
        f"{base_label}: content ref must be an object or string: {raw!r}",
        code="invalid_variant_base",
    )


def _validate_statblock_variant(
    record: dict[str, Any], *, kind: str, owner_source: str,
) -> dict[str, Any]:
    """Raw shape check for a catalog variant record (may not be complete yet)."""

    if kind == "monster":
        record_noun, label, id_field = "monster profile", "monster", "profile_id"
    else:
        record_noun, label, id_field = "npc statblock", "npc", "statblock_id"
    allowed = {id_field, "name", "description", "source_ref", *VARIANT_AUTHOR_KEYS}
    extra = sorted(set(record) - allowed)
    if extra:
        raise CatalogContractError(
            f"{record_noun} has unknown field: {extra[0]!r}",
            code="unknown_field",
        )
    record_id = _required_text(record.get(id_field), f"{label} {id_field}", maximum=64)
    if not valid_profile_id(record_id):
        raise CatalogContractError(
            f"{label} {id_field} is invalid: {record_id!r}", code="invalid_id",
        )
    if "base" not in record:
        raise CatalogContractError(
            f"{label} {record_id} base is required", code="invalid_variant_base",
        )
    resolved_owner = owner_source or str(record.get("source_ref") or "").strip()
    base = _validate_variant_base(
        record.get("base"),
        kind=kind,
        label=f"{label} {record_id}",
        owner_source=resolved_owner,
    )
    if "overrides" in record:
        overrides = validate_statblock_overrides(
            record.get("overrides"), label=f"{label} {record_id} overrides",
        )
    else:
        overrides = {}
    normalized: dict[str, Any] = {
        id_field: record_id,
        "base": base,
        "overrides": overrides,
    }
    if "name" in record:
        normalized["name"] = _required_text(record.get("name"), f"{label} name")
    if "description" in record:
        normalized["description"] = str(record.get("description") or "")
    normalized["source_ref"] = _optional_source_ref(
        record.get("source_ref"), f"{label} source_ref",
    )
    return normalized


def _validate_statblock(
    record: Any, *, kind: str, owner_source: str = "",
) -> dict[str, Any]:
    """Validate one content-pack stat block through the canonical schema.

    Non-variant records (the common path) are validated completely and
    mechanics acceptance is delegated to the combat validator.  Variant
    records (``base`` / ``overrides``) are only shape-checked here and fully
    resolved + re-validated after catalog sources are merged.
    """

    if kind == "monster":
        record_noun, label, id_field = "monster profile", "monster", "profile_id"
        allowed = set(STATBLOCK_PROFILE_KEYS)
    else:
        record_noun, label, id_field = "npc statblock", "npc", "statblock_id"
        allowed = (set(STATBLOCK_PROFILE_KEYS) - {"profile_id"}) | {"statblock_id"}
    if not isinstance(record, dict):
        raise CatalogContractError(
            f"{record_noun} must be an object", code="record_not_object",
        )
    if "base" in record or "overrides" in record:
        return _validate_statblock_variant(
            record, kind=kind, owner_source=owner_source,
        )
    extra = sorted(set(record) - allowed)
    if extra:
        raise CatalogContractError(
            f"{record_noun} has unknown field: {extra[0]!r}",
            code="unknown_field",
        )
    record_id = _required_text(record.get(id_field), f"{label} {id_field}", maximum=64)
    if not valid_profile_id(record_id):
        raise CatalogContractError(
            f"{label} {id_field} is invalid: {record_id!r}", code="invalid_id",
        )
    name = _required_text(record.get("name"), f"{label} name")
    source_ref = _optional_source_ref(record.get("source_ref"), f"{label} source_ref")
    try:
        abilities = validate_abilities(record.get("abilities"), f"{label} {record_id}")
    except StatblockSchemaError as exc:
        raise CatalogContractError(str(exc), code="invalid_abilities") from exc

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
        raise CatalogContractError(str(exc), code="engine_contract_rejected") from exc
    return normalized


def validate_monster_profile(
    record: Any, *, owner_source: str = "",
) -> dict[str, Any]:
    """Validate one module monster profile (mechanics authority: D&D runtime)."""

    return _validate_statblock(record, kind="monster", owner_source=owner_source)


def validate_npc_statblock(
    record: Any, *, owner_source: str = "",
) -> dict[str, Any]:
    """Validate one module NPC statblock.

    NPC statblock = monster mechanics + 剧情身份字段；它与 world 侧的
    ``npc:<id>`` entity 是两回事（母方案 §187：world 身份 + rules 数据，
    经 Adventure definition 绑定）。
    """

    return _validate_statblock(record, kind="npc", owner_source=owner_source)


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
        raise CatalogContractError(
            "item record must be an object", code="record_not_object",
        )
    allowed = ITEM_RECORD_KEYS
    extra = sorted(set(record) - allowed)
    if extra:
        raise CatalogContractError(
            f"item record has unknown field: {extra[0]!r}", code="unknown_field",
        )
    item_id = _required_text(record.get("item_id"), "item_id", maximum=64)
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", item_id):
        raise CatalogContractError(
            f"item_id is invalid: {item_id!r}", code="invalid_id",
        )
    category = record.get("category")
    if category not in ITEM_CATEGORIES:
        raise CatalogContractError(
            f"item category is invalid: {category!r}",
            code="invalid_item_category",
        )
    ruleset_item_ref = record.get("ruleset_item_ref")
    if ruleset_item_ref is not None:
        ruleset_item_ref = _required_text(
            ruleset_item_ref, "ruleset_item_ref", maximum=70,
        )
        match = re.fullmatch(r"item:([a-z0-9][a-z0-9_.-]{0,63})", ruleset_item_ref)
        if match is None:
            raise CatalogContractError(
                f"ruleset_item_ref is invalid: {ruleset_item_ref!r}",
                code="invalid_ruleset_item_ref",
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
        raise CatalogContractError(
            "encounter profile must be an object", code="record_not_object",
        )
    allowed = ENCOUNTER_PROFILE_KEYS
    extra = sorted(set(record) - allowed)
    if extra:
        raise CatalogContractError(
            f"encounter profile has unknown field: {extra[0]!r}",
            code="unknown_field",
        )
    encounter_id = _required_text(record.get("encounter_id"), "encounter_id", maximum=64)
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", encounter_id):
        raise CatalogContractError(
            f"encounter_id is invalid: {encounter_id!r}", code="invalid_id",
        )
    difficulty = record.get("difficulty")
    if difficulty not in _ENCOUNTER_DIFFICULTIES:
        raise CatalogContractError(
            f"encounter difficulty is invalid: {difficulty!r}",
            code="invalid_encounter_difficulty",
        )
    enemies = record.get("enemies")
    if not isinstance(enemies, list) or not 1 <= len(enemies) <= 20:
        raise CatalogContractError(
            "encounter requires 1 to 20 enemy entries",
            code="invalid_encounter_enemies",
        )
    # encounter 内的 v1 裸 ref（kind:id）默认归属 encounter 自己的模块来源
    # （母方案 §9：v1 引用解释为"当前 Adventure/包 本地"）。
    default_ref_source = str(record.get("source_ref") or "") or None
    normalized_enemies: list[dict[str, Any]] = []
    for index, enemy in enumerate(enemies):
        if not isinstance(enemy, dict):
            raise CatalogContractError(
                "encounter enemy entry must be an object",
                code="invalid_encounter_enemy_entry",
            )
        allowed_enemy = ENCOUNTER_ENEMY_ENTRY_KEYS
        extra_enemy = sorted(set(enemy) - allowed_enemy)
        if extra_enemy:
            raise CatalogContractError(
                f"encounter enemy entry has unknown field: {extra_enemy[0]!r}",
                code="unknown_field",
            )
        try:
            ref = parse_content_ref(enemy.get("ref"), default_source=default_ref_source)
        except ValueError as exc:
            raise CatalogContractError(
                f"encounter enemy ref: {exc}", code="invalid_encounter_enemy_ref",
            ) from exc
        normalized_entry: dict[str, Any] = {
            "ref": {"source": ref.source, "kind": ref.kind, "id": ref.id},
            "count": _bounded_int(
                enemy.get("count", 1),
                "encounter enemy count",
                1,
                20,
                code="invalid_encounter_enemy_count",
            ),
        }
        if "overrides" in enemy:
            normalized_entry["overrides"] = validate_statblock_overrides(
                enemy.get("overrides"),
                label=f"encounter {encounter_id} enemies[{index}].overrides",
            )
        normalized_enemies.append(normalized_entry)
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
        raise CatalogContractError(
            "event table must be an object", code="record_not_object",
        )
    allowed = EVENT_TABLE_RECORD_KEYS
    extra = sorted(set(record) - allowed)
    if extra:
        raise CatalogContractError(
            f"event table has unknown field: {extra[0]!r}", code="unknown_field",
        )
    event_id = _required_text(record.get("event_id"), "event_id", maximum=60)
    if re.fullmatch(r"[a-z][a-z0-9_]{0,59}", event_id) is None:
        raise CatalogContractError(
            f"event_id is invalid: {event_id!r}", code="invalid_id",
        )
    try:
        table = EncounterTable.from_entity({
            "kind": EVENT_TABLE_KIND,
            "id": event_id,
            "environments": record.get("environments"),
            "tiers": record.get("tiers"),
        })
    except EventTableError as exc:
        raise CatalogContractError(
            f"event table {event_id}: {exc}", code="invalid_event_table",
        ) from None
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
                f"event table {event_id} tier {tier_id!r} has levels {low}..{high}",
                code="invalid_event_table_tiers",
            )
    ordered = sorted(bands, key=lambda band: band[1])
    for (first, _, first_high), (second, second_low, _) in zip(ordered, ordered[1:]):
        if second_low <= first_high:
            raise CatalogContractError(
                f"event table {event_id} tiers {first!r} and {second!r} overlap",
                code="invalid_event_table_tier_overlap",
            )
    declared = {tier_id for tier_id, _, _ in bands}
    for environment, tiers in table.environments.items():
        present = set(tiers)
        unreachable = sorted(present - declared)
        if unreachable:
            raise CatalogContractError(
                f"event table {event_id} environment {environment!r} declares tier "
                f"{unreachable[0]!r}, which no level band selects",
                code="invalid_event_table_tier_unreachable",
            )
        missing = sorted(declared - present)
        if missing:
            raise CatalogContractError(
                f"event table {event_id} environment {environment!r} has no rows for "
                f"declared tier {missing[0]!r}",
                code="invalid_event_table_tier_missing",
            )


SPELL_SCHOOLS = tuple(sorted(SCHOOLS))
SPELL_RECORD_KEYS = tuple(sorted((
    "casting_time", "class_refs", "components", "concentration", "description",
    "duration", "effect", "id", "level", "material_consumed",
    "material_cost_specified", "material_text", "name", "range", "ritual",
    "school", "source_ref",
)))
SPELL_REQUIRED_KEYS = tuple(sorted((
    "casting_time", "class_refs", "components", "concentration", "duration", "id",
    "level", "material_consumed", "material_cost_specified", "name", "range",
    "ritual", "school", "source_ref",
)))
_SRD_RULESETS_DIR = Path(__file__).resolve().parents[4] / "templates" / "rulesets"


@lru_cache(maxsize=4)
def _core_spell_bundle(locale: str = "") -> LoadedRulesetBundle:
    return RulesetBundleLoader(_SRD_RULESETS_DIR).load("dnd2024_srd", locale)


@lru_cache(maxsize=1)
def _core_effect_tables() -> tuple[dict[str, Any], dict[str, Any]]:
    bundle = _core_spell_bundle("")
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    return dict(catalog.summon_templates), dict(catalog.conditions)


def validate_spell_record(record: Any, *, owner_source: str = "") -> dict[str, Any]:
    """Validate one native catalog ``spell`` record (17 keys; CatalogContractError)."""
    if not isinstance(record, dict):
        raise CatalogContractError("spell record must be an object", code="record_not_object")
    unknown = sorted(set(record) - set(SPELL_RECORD_KEYS))
    if unknown:
        raise CatalogContractError(
            f"spell record has unknown field: {unknown[0]}", code="unknown_field",
        )
    payload = copy.deepcopy(dict(record))
    if not payload.get("source_ref") and owner_source:
        payload["source_ref"] = owner_source
    missing = [key for key in SPELL_REQUIRED_KEYS if key not in payload]
    if missing:
        raise CatalogContractError(
            f"spell record missing required field: {missing[0]}", code="field_required",
        )
    spell_id = payload.get("id")
    if not isinstance(spell_id, str) or not spell_id:
        raise CatalogContractError("spell record id must be a non-empty string", code="invalid_id")
    try:
        _validate_spell_fields(payload, spell_id)
    except SpellCatalogError as exc:
        raise CatalogContractError(str(exc), code="catalog_contract_invalid") from exc

    for field in ("material_consumed", "material_cost_specified"):
        if not isinstance(payload[field], bool):
            raise CatalogContractError(f"spell:{spell_id} {field} must be a boolean", code="catalog_contract_invalid")
    for field in ("casting_time", "range", "duration"):
        if not isinstance(payload[field], str):
            raise CatalogContractError(f"spell:{spell_id} {field} must be a string", code="catalog_contract_invalid")

    source_ref = payload.get("source_ref")
    if not isinstance(source_ref, str) or not source_ref.strip():
        raise CatalogContractError(
            f"spell:{spell_id} source_ref must be a non-empty string", code="invalid_source_ref",
        )
    if source_ref.startswith("srd-5.2.1:"):
        if owner_source != "core:srd" or not source_ref.startswith("srd-5.2.1:p"):
            raise CatalogContractError(
                f"spell:{spell_id} source_ref is not valid core provenance", code="invalid_source_ref",
            )

    name = payload.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        raise CatalogContractError(f"spell:{spell_id} name is invalid", code="catalog_contract_invalid")
    for opt_field in ("material_text", "description"):
        if opt_field in payload and not isinstance(payload[opt_field], str):
            raise CatalogContractError(
                f"spell:{spell_id} {opt_field} must be a string", code="catalog_contract_invalid",
            )

    if "effect" in payload and payload["effect"] is not None:
        summon_templates, conditions = _core_effect_tables()
        try:
            Dnd2024CombatCatalog.validate_spell_effect(
                spell_id, payload["effect"],
                summon_templates=summon_templates, conditions=conditions,
                spell_entries=[payload],
            )
        except CombatCatalogError as exc:
            raise CatalogContractError(str(exc), code="catalog_contract_invalid") from exc
    return payload


def build_core_spell_records(locale: str = "") -> dict[str, dict[str, Any]]:
    """Return fresh native ``spell`` records for the SRD core source (keyed by ``id``)."""
    bundle = _core_spell_bundle(locale)
    raw = bundle.get("spell_catalog", "srd_spells") or {}
    labels = raw.get("labels") or {}
    descriptions = spell_descriptions(bundle)
    combat = bundle.get("combat_catalog", "srd_combat_core") or {}
    effects = combat.get("spell_effects") or {}
    out: dict[str, dict[str, Any]] = {}
    for row in raw.get("spells") or []:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        spell_id = str(row["id"])
        rec = {**copy.deepcopy(row), "name": str(labels.get(spell_id) or "").strip()}
        desc = descriptions.get(spell_id)
        if isinstance(desc, str) and desc.strip():
            rec["description"] = desc
        if spell_id in effects:
            rec["effect"] = copy.deepcopy(effects[spell_id])
        out[spell_id] = validate_spell_record(rec, owner_source="core:srd")
    return out


__all__ = [
    "ABILITY_SCORES",
    "CATALOG_KINDS",
    "ENCOUNTER_DIFFICULTIES",
    "ENCOUNTER_ENEMY_ENTRY_KEYS",
    "ENCOUNTER_PROFILE_KEYS",
    "EVENT_TABLE_RECORD_KEYS",
    "FALLBACK_DIAGNOSTIC_CODE",
    "ITEM_CATEGORIES",
    "ITEM_RECORD_KEYS",
    "SPELL_RECORD_KEYS",
    "SPELL_REQUIRED_KEYS",
    "SPELL_SCHOOLS",
    "STATBLOCK_OVERRIDE_KEYS",
    "build_core_spell_records",
    "CatalogContractError",
    "DAMAGE_DICE_RE",
    "apply_encounter_overrides",
    "build_variant_statblock",
    "validate_encounter_profile",
    "validate_event_table",
    "validate_item_record",
    "validate_monster_profile",
    "validate_spell_record",
    "validate_npc_statblock",
    "validate_statblock_overrides",
    "validate_variant_base",
]

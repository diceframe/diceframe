"""Plan schema constants, field-key contracts, issue formatting and small validators.

Shared by ``plan.py`` (normalization) and ``plan_check.py`` (offline validation)
so both stay below the repository's default module-size guideline.
"""

from __future__ import annotations

import re
from typing import Any

from src.rulesets.dnd2024.statblock_schema import STATBLOCK_PROFILE_KEYS


PLAN_VERSION = 1


PLUGIN_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")


PACKAGED_ASSET_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


REF_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*:[a-z0-9][a-z0-9_.-]*$")


LOCALE_RE = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")


DAMAGE_RE = re.compile(r"^\d+d\d+(?:[+-]\d+)?$")


NODE_TYPES = ("scene", "objective", "decision", "encounter", "milestone", "reference", "ending")


VISIBILITIES = ("public", "gm")


DEGRADATION_WHERE = ("description", "book", "gm_node", "dropped")


MEDIA_KINDS = ("map", "illustration", "decoration", "unknown")


MEDIA_HANDLING = ("transcribed_to_text", "skipped", "reference_only", "unknown", "packaged")


#: Package roles for ``handling: "packaged"`` media.  Each role maps onto an
#: existing content-pack contribution family; no new public asset kind exists.
MEDIA_PACKAGE_ROLES = ("scene_image", "portrait")


MEDIA_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


DIFFICULTIES = ("story", "standard", "challenging", "lethal")


ABILITIES = ("str", "dex", "con", "int", "wis", "cha")


CREATURE_TYPES = (
    "aberration", "beast", "celestial", "construct", "dragon", "elemental",
    "fey", "fiend", "giant", "humanoid", "monstrosity", "ooze", "plant", "undead",
)


OPTIONAL_RUNTIME_IDS = ("core:dnd2024",)


_TOP_KEYS = (
    "plan_version", "module", "source", "world", "adventure", "catalogs",
    "media", "degradations", "decisions", "open_questions", "verification",
)


_MODULE_KEYS = (
    "plugin_id", "adventure_id", "name", "version", "language", "runtime",
    "world_policy", "source_policy", "description", "chapter_dir",
)


_SOURCE_KEYS = ("files", "sections")


_FILE_KEYS = ("path", "sha256", "pages_total")


_SECTION_KEYS = ("section_id", "pages", "deferred")


_WORLD_KEYS = ("world_id", "template", "book")


_TEMPLATE_KEYS = ("world_name", "language", "description", "world_setting", "starter_scene", "default_rule", "source_pages")


_BOOK_KEYS = ("id", "name", "entries")


_BOOK_ENTRY_KEYS = (
    "id", "name", "type", "tier", "keywords", "content", "visibility",
    "source_pages", "portrait",
)


_ADVENTURE_KEYS = (
    "name", "summary", "chapters", "start_node_ids", "nodes", "objectives",
    "milestones", "world_seed", "automation_level", "estimated_minutes",
    "recommended_level",
)


_CHAPTER_KEYS = ("id", "name")


_NODE_KEYS = (
    "id", "type", "visibility", "name", "description", "source_pages",
    "chapter_id", "optional", "transitions", "on_complete", "on_close", "encounter_ref",
    "scene_ref", "npc_refs", "choice_mode",
)


_TRANSITION_KEYS = ("to", "conditions", "choice_id", "choice_label")


_PROGRESS_KEYS = ("id", "name", "visibility", "node_ids")


_SEED_KEYS = ("entities", "relations", "facts", "processes")


_CATALOGS_KEYS = ("monsters", "encounters", "npcs", "items")


# Full creature records accept the canonical stat-block keys from
# statblock_schema (single source of truth) plus Plan-only provenance.
# source_ref is always assigned by build (module:<plugin_id>), never authored.
_MONSTER_KEYS = tuple(sorted((set(STATBLOCK_PROFILE_KEYS) - {"source_ref"}) | {"source_pages"}))


_NPC_KEYS = tuple(sorted(
    (set(STATBLOCK_PROFILE_KEYS) - {"profile_id", "source_ref"})
    | {"statblock_id", "source_pages"}
))


# S4: catalog variants (base + overrides) carry only their own identity,
# optional display text/provenance and the two author fields; they must not
# mix full stat-block keys (hp/attacks/...), which live in overrides instead.
_MONSTER_VARIANT_KEYS = (
    "profile_id", "name", "description", "base", "overrides", "source_pages",
)


_NPC_VARIANT_KEYS = (
    "statblock_id", "name", "description", "base", "overrides", "source_pages",
)


_ITEM_KEYS = (
    "item_id", "name", "category", "description", "ruleset_item_ref",
    "value_gp", "source_pages",
)


def is_variant_record(record: Any) -> bool:
    """Monster/NPC records carrying ``base`` or ``overrides`` are catalog variants."""

    return isinstance(record, dict) and ("base" in record or "overrides" in record)


_ENCOUNTER_KEYS = ("encounter_id", "name", "difficulty", "enemies", "description", "source_pages")


_ENEMY_KEYS = ("ref", "count", "overrides")


_MEDIA_KEYS = ("assets",)


_ASSET_KEYS = ("asset_id", "source_page", "kind", "handling", "path", "confidence", "role")


_DEGRADATION_KEYS = ("id", "kind", "target", "source_pages", "what", "where", "why")


_DECISION_KEYS = ("id", "kind", "source_pages", "what", "why")


_OPEN_QUESTION_KEYS = ("id", "blocking", "what", "handling")


_VERIFICATION_KEYS = ("smoke_encounters", "expected_ending", "expected_terminal_nodes")


# ---- Plan v2 (D&D tactical profile) -----------------------------------------
# Additive v2 contract: every constant above keeps its Plan v1 meaning unchanged.
PLAN_VERSION_V2 = 2
TACTICAL_PROFILE_ID = "tactical"
TACTICAL_RUNTIME_ID = "core:dnd2024"
HANDOUT_MEDIA_ROLE = "handout_image"
MEDIA_PACKAGE_ROLES_V2 = tuple(MEDIA_PACKAGE_ROLES) + (HANDOUT_MEDIA_ROLE,)

TOP_KEYS_V2 = tuple(sorted(set(_TOP_KEYS) | {"runtime", "profile", "source_library"}))
ADVENTURE_COMPILE_ONLY_KEYS = (
    "milestone_advancement", "scenes", "npc_entities", "handouts",
)
ADVENTURE_KEYS_V2 = tuple(sorted(set(_ADVENTURE_KEYS) | set(ADVENTURE_COMPILE_ONLY_KEYS)))
NODE_KEYS_V2 = tuple(sorted(set(_NODE_KEYS) | {"gm_notes", "source_refs"}))

_MILESTONE_ADVANCEMENT_KEYS = ("milestone_id", "target_level")
_SCENE_PLAN_KEYS = ("scene_id", "name", "asset_id", "tokens", "walls", "source_refs")
_SCENE_TOKEN_KEYS = ("token_id", "x", "y", "npc_ref", "disposition", "hidden")
_SCENE_WALL_KEYS = ("wall_id", "x0", "y0", "x1", "y1", "door", "door_state")
_NPC_ENTITY_PLAN_KEYS = ("npc_id", "name", "description", "source_refs", "actor_view")
ACTOR_VIEW_PLAN_KEYS = ("knowledge_refs", "dialogue_refs")
_HANDOUT_PLAN_KEYS = ("handout_id", "name", "description", "asset_id")

# ---- Source library input contract (R2-1, 主计划 §3/§8.2；裁决 2027-01-02) ----
# Plan 只提交一份清洗后目标语文本 + R1 六字段 char 级 evidence 指向原文物理块；
# 互斥改编用两个独立 source_block + conditions 表达，不做 variant 字段；
# resolution 是 degradation 编码（compile=完整编译 / index_only=只进查阅索引 /
# dropped=丢弃），公开 report 只报计数与 issue 码，不报块身份。
SOURCE_LIBRARY_KEYS_V2 = ("sections", "blocks")
SOURCE_SECTION_PLAN_KEYS = ("section_id", "title", "parent_ref", "order", "resolution")
SOURCE_BLOCK_PLAN_KEYS = (
    "block_id", "name", "section_ref", "order", "text", "evidence",
    "see_also_refs", "resolution", "provenance",
)
SOURCE_EVIDENCE_KEYS = ("source_sha256", "page", "block_id", "char_start", "char_end", "quote_sha256")
SOURCE_RESOLUTIONS = ("compile", "index_only", "dropped")
# R2-2：块级来源证明（与 R1 实体同形，编译时原样复制；authored 禁证据，
# extracted/adapted 要求有序 evidence，text_sha256 只由编译器计算）。
SOURCE_PROVENANCE_KINDS = ("authored", "extracted", "adapted")
SOURCE_PROVENANCE_RELATIONS = ("translation", "adaptation")
SOURCE_PROVENANCE_KEYS = ("kind", "revision", "relation")
MAX_SOURCE_LIBRARY_RECORDS = 512
# 与 R1 实体上限 MAX_EVIDENCE_PER_BLOCK 对齐（原 64 下调）。
MAX_SOURCE_EVIDENCE_PER_BLOCK = 16
MAX_MILESTONE_ADVANCEMENT = 256
MAX_SCENE_TOKENS = 512
MAX_SCENE_WALLS = 2048
MAX_SCENE_PLAN_RECORDS = 256


class PlanError(ValueError):
    """Raised when a plan is unreadable or fails a blocking check."""


def issue(
    code: str,
    severity: str,
    path: str,
    message: str,
    *,
    expected: str = "",
    actual: str = "",
    fix: str = "",
) -> dict[str, str]:
    return {
        "code": code,
        "severity": severity,
        "path": path,
        "message": message,
        "expected": expected,
        "actual": actual,
        "fix": fix,
    }


def _obj(value: Any, path: str, issues: list[dict[str, str]], *, required: bool) -> dict[str, Any]:
    if value is None:
        if required:
            issues.append(issue("plan_field_invalid", "blocker", path, "required object is missing"))
        return {}
    if not isinstance(value, dict):
        issues.append(issue("plan_field_invalid", "blocker", path, "must be an object"))
        return {}
    return value


def _list(value: Any, path: str, issues: list[dict[str, str]]) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        issues.append(issue("plan_field_invalid", "blocker", path, "must be an array"))
        return []
    return value


def _items(value: Any) -> list[Any]:
    """Return ``value`` when it is a list, else an empty list (no duplicate issues)."""

    return value if isinstance(value, list) else []


def _text(value: Any, path: str, issues: list[dict[str, str]], *, required: bool) -> str:
    if value is None:
        if required:
            issues.append(issue("plan_field_invalid", "blocker", path, "required text is missing"))
        return ""
    if not isinstance(value, str):
        issues.append(issue("plan_field_invalid", "blocker", path, "must be a string"))
        return ""
    if required and not value.strip():
        issues.append(issue("plan_field_invalid", "blocker", path, "must not be blank"))
        return ""
    return value


def _int_range(value: Any, path: str, minimum: int, maximum: int, issues: list[dict[str, str]]) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or not minimum <= value <= maximum:
        issues.append(issue(
            "plan_field_invalid", "blocker", path, "integer out of range",
            expected=f"{minimum}..{maximum}", actual=repr(value),
        ))


def _page_range(value: Any, path: str, issues: list[dict[str, str]]) -> None:
    if not isinstance(value, list) or len(value) != 2 or not all(
        isinstance(item, int) and not isinstance(item, bool) for item in value
    ):
        issues.append(issue("plan_field_invalid", "blocker", path, "pages must be [start, end]"))
        return
    if not 1 <= value[0] <= value[1]:
        issues.append(issue("plan_field_invalid", "blocker", path, "pages range is invalid", actual=repr(value)))


def _check_keys(value: dict[str, Any], allowed: tuple[str, ...], path: str, issues: list[dict[str, str]]) -> None:
    extra = sorted(set(value) - set(allowed))
    if extra:
        issues.append(issue(
            "plan_unknown_field", "blocker", f"{path}.{extra[0]}",
            f"unknown field {extra[0]!r}", fix="remove the field or use the documented plan schema",
        ))


def _index_of(items: list[Any], target: Any) -> int:
    for index, item in enumerate(items):
        if item is target:
            return index
    return -1


def _find_node(adventure: dict[str, Any], node_id: str) -> dict[str, Any] | None:
    for node in _items(adventure.get("nodes")):
        if isinstance(node, dict) and node.get("id") == node_id:
            return node
    return None

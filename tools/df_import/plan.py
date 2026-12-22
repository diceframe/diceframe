"""Import Plan loading, normalization and offline validation entry points.

``plan.json`` is the single source of truth for one module import.
``check_plan`` lives in :mod:`tools.df_import.plan_check`; this module keeps
loading, normalization, digests and the schema re-exports used by callers.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

from tools.df_import.plan_check import check_plan
from tools.df_import.plan_schema import (
    PLAN_VERSION as PLAN_VERSION,
    PLUGIN_ID_RE as PLUGIN_ID_RE,
    ID_RE as ID_RE,
    REF_RE as REF_RE,
    LOCALE_RE as LOCALE_RE,
    DAMAGE_RE as DAMAGE_RE,
    NODE_TYPES as NODE_TYPES,
    VISIBILITIES as VISIBILITIES,
    DEGRADATION_WHERE as DEGRADATION_WHERE,
    MEDIA_KINDS as MEDIA_KINDS,
    MEDIA_HANDLING as MEDIA_HANDLING,
    DIFFICULTIES as DIFFICULTIES,
    ABILITIES as ABILITIES,
    CREATURE_TYPES as CREATURE_TYPES,
    OPTIONAL_RUNTIME_IDS as OPTIONAL_RUNTIME_IDS,
    _TOP_KEYS as _TOP_KEYS,
    _MODULE_KEYS as _MODULE_KEYS,
    _SOURCE_KEYS as _SOURCE_KEYS,
    _FILE_KEYS as _FILE_KEYS,
    _SECTION_KEYS as _SECTION_KEYS,
    _WORLD_KEYS as _WORLD_KEYS,
    _TEMPLATE_KEYS as _TEMPLATE_KEYS,
    _BOOK_KEYS as _BOOK_KEYS,
    _BOOK_ENTRY_KEYS as _BOOK_ENTRY_KEYS,
    _ADVENTURE_KEYS as _ADVENTURE_KEYS,
    _CHAPTER_KEYS as _CHAPTER_KEYS,
    _NODE_KEYS as _NODE_KEYS,
    _TRANSITION_KEYS as _TRANSITION_KEYS,
    _PROGRESS_KEYS as _PROGRESS_KEYS,
    _SEED_KEYS as _SEED_KEYS,
    _CATALOGS_KEYS as _CATALOGS_KEYS,
    _MONSTER_KEYS as _MONSTER_KEYS,
    _NPC_KEYS as _NPC_KEYS,
    _ATTACK_KEYS as _ATTACK_KEYS,
    _ENCOUNTER_KEYS as _ENCOUNTER_KEYS,
    _ENEMY_KEYS as _ENEMY_KEYS,
    _MEDIA_KEYS as _MEDIA_KEYS,
    _ASSET_KEYS as _ASSET_KEYS,
    _DEGRADATION_KEYS as _DEGRADATION_KEYS,
    _DECISION_KEYS as _DECISION_KEYS,
    _OPEN_QUESTION_KEYS as _OPEN_QUESTION_KEYS,
    _VERIFICATION_KEYS as _VERIFICATION_KEYS,
    PlanError as PlanError,
    issue as issue,
    _obj as _obj,
    _list as _list,
    _items as _items,
    _text as _text,
    _int_range as _int_range,
    _page_range as _page_range,
    _check_keys as _check_keys,
    _index_of as _index_of,
    _find_node as _find_node,
)


def load_plan(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except OSError as exc:
        raise PlanError(f"cannot read plan: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise PlanError(f"plan is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise PlanError("plan root must be a JSON object")
    return payload


def plan_digest(plan: dict[str, Any]) -> str:
    canonical = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def normalize_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """Return a deep copy with documented defaults filled in (no validation)."""

    normalized = copy.deepcopy(plan)
    normalized["plan_version"] = int(normalized.get("plan_version", PLAN_VERSION))

    module = normalized.setdefault("module", {})
    module.setdefault("runtime", "core:dnd2024")
    module.setdefault("world_policy", "fixed")
    module.setdefault("description", "")
    module.setdefault("chapter_dir", "")
    policy = module.setdefault("source_policy", {})
    policy.setdefault("forced_opening", True)
    policy.setdefault("invent_endings", False)
    policy.setdefault("value_conflict", "source_wins")
    policy.setdefault("unmodeled", "text_only")

    source = normalized.setdefault("source", {})
    source.setdefault("files", [])
    source.setdefault("sections", [])

    world = normalized.get("world")
    if isinstance(world, dict):
        template = world.get("template")
        if isinstance(template, dict):
            template.setdefault("language", module.get("language", ""))
            template.setdefault("default_rule", "dnd2024_srd")
        book = world.get("book")
        if isinstance(book, dict) and isinstance(book.get("entries"), list):
            for entry in book["entries"]:
                if isinstance(entry, dict):
                    entry.setdefault("visibility", "gm")

    adventure = normalized.setdefault("adventure", {})
    chapters = adventure.setdefault("chapters", [])
    first_chapter = ""
    if isinstance(chapters, list) and chapters and isinstance(chapters[0], dict):
        first_chapter = str(chapters[0].get("id") or "")
    adventure.setdefault("summary", "")
    adventure.setdefault("automation_level", "guided")
    for field in ("nodes", "objectives", "milestones", "start_node_ids"):
        adventure.setdefault(field, [])
    seed = adventure.setdefault("world_seed", {})
    if isinstance(seed, dict):
        for field in _SEED_KEYS:
            seed.setdefault(field, [])
    for node in _items(adventure.get("nodes")):
        if not isinstance(node, dict):
            continue
        node.setdefault("visibility", "public")
        node.setdefault("optional", False)
        node.setdefault("transitions", [])
        node.setdefault("on_complete", [])
        if first_chapter and "chapter_id" not in node:
            node["chapter_id"] = first_chapter
    for item in _items(adventure.get("objectives")) + _items(adventure.get("milestones")):
        if isinstance(item, dict):
            item.setdefault("visibility", "public")

    catalogs = normalized.setdefault("catalogs", {})
    if isinstance(catalogs, dict):
        for field in _CATALOGS_KEYS:
            catalogs.setdefault(field, [])
    media = normalized.setdefault("media", {})
    if isinstance(media, dict):
        media.setdefault("assets", [])
    for field in ("degradations", "decisions", "open_questions"):
        normalized.setdefault(field, [])
    verification = normalized.setdefault("verification", {})
    if isinstance(verification, dict):
        verification.setdefault("smoke_encounters", [])
        verification.setdefault("expected_ending", False)
        verification.setdefault("expected_terminal_nodes", [])

    _fill_derived_ids(normalized)
    _fill_refs(normalized)
    return normalized


def _fill_derived_ids(plan: dict[str, Any]) -> None:
    raw_module = plan.get("module")
    module: dict[str, Any] = raw_module if isinstance(raw_module, dict) else {}
    plugin_id = str(module.get("plugin_id") or "")
    if plugin_id and not module.get("adventure_id"):
        module["adventure_id"] = f"plugin:{plugin_id}"
    world = plan.get("world")
    if isinstance(world, dict) and not world.get("world_id") and plugin_id:
        world["world_id"] = plugin_id.replace("-", "_")
    if isinstance(world, dict) and isinstance(world.get("book"), dict):
        book = world["book"]
        if isinstance(book, dict) and not book.get("id"):
            book["id"] = "module-notes"


def _fill_refs(plan: dict[str, Any]) -> None:
    raw_catalogs = plan.get("catalogs")
    catalogs: dict[str, Any] = raw_catalogs if isinstance(raw_catalogs, dict) else {}
    for encounter in _items(catalogs.get("encounters")):
        if not isinstance(encounter, dict):
            continue
        for enemy in _items(encounter.get("enemies")):
            if not isinstance(enemy, dict):
                continue
            ref = str(enemy.get("ref") or "")
            if ref and ":" not in ref:
                enemy["ref"] = f"monster:{ref}"


def blocker_issues(issues: list[dict[str, str]]) -> list[dict[str, str]]:
    return [item for item in issues if item["severity"] == "blocker"]


def require_valid_plan(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize and raise :class:`PlanError` when any blocker remains."""

    issues = blocker_issues(check_plan(raw))
    if issues:
        first = issues[0]
        raise PlanError(f"{len(issues)} plan blocker(s); first: {first['path']}: {first['message']}")
    return normalize_plan(raw)


__all__ = [
    "PlanError",
    "blocker_issues",
    "check_plan",
    "issue",
    "load_plan",
    "normalize_plan",
    "plan_digest",
    "require_valid_plan",
]

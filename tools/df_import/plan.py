"""Import Plan loading, normalization and offline ``plan-check`` validation.

The Plan (``plan.json``) is the single source of truth for one module import.
``check_plan`` only inspects the document itself: structure, value ranges,
identifier rules and internal reference closure.  It never touches the engine;
game-playability is ``doctor``'s job.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any

PLAN_VERSION = 1

PLUGIN_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")
REF_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*:[a-z0-9][a-z0-9_.-]*$")
LOCALE_RE = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
DAMAGE_RE = re.compile(r"^\d+d\d+(?:[+-]\d+)?$")

NODE_TYPES = ("scene", "objective", "decision", "encounter", "milestone", "reference", "ending")
VISIBILITIES = ("public", "gm")
DEGRADATION_WHERE = ("description", "book", "gm_node", "dropped")
MEDIA_KINDS = ("map", "illustration", "decoration", "unknown")
MEDIA_HANDLING = ("transcribed_to_text", "skipped", "reference_only", "unknown")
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
_TEMPLATE_KEYS = ("world_name", "language", "description", "world_setting", "starter_scene", "default_rule")
_BOOK_KEYS = ("id", "name", "entries")
_BOOK_ENTRY_KEYS = ("id", "name", "type", "tier", "keywords", "content", "visibility", "source_pages")
_ADVENTURE_KEYS = (
    "name", "summary", "chapters", "start_node_ids", "nodes", "objectives",
    "milestones", "world_seed", "automation_level", "estimated_minutes",
    "recommended_level",
)
_CHAPTER_KEYS = ("id", "name")
_NODE_KEYS = (
    "id", "type", "visibility", "name", "description", "source_pages",
    "chapter_id", "optional", "transitions", "on_complete", "encounter_ref",
    "scene_ref", "npc_refs", "choice_mode",
)
_TRANSITION_KEYS = ("to", "conditions", "choice_id", "choice_label")
_PROGRESS_KEYS = ("id", "name", "visibility", "node_ids")
_SEED_KEYS = ("entities", "relations", "facts", "processes")
_CATALOGS_KEYS = ("monsters", "encounters", "npcs")
_MONSTER_KEYS = (
    "profile_id", "name", "hp", "armor_class", "speed", "abilities", "attacks",
    "description", "creature_type", "source_pages",
)
_NPC_KEYS = (
    "statblock_id", "name", "hp", "armor_class", "speed", "abilities", "attacks",
    "description", "creature_type", "source_pages",
)
_ATTACK_KEYS = ("id", "name", "damage", "attack_bonus", "range")
_ENCOUNTER_KEYS = ("encounter_id", "name", "difficulty", "enemies", "description", "source_pages")
_ENEMY_KEYS = ("ref", "count")
_MEDIA_KEYS = ("assets",)
_ASSET_KEYS = ("asset_id", "source_page", "kind", "handling", "path", "confidence")
_DEGRADATION_KEYS = ("id", "kind", "target", "source_pages", "what", "where", "why")
_DECISION_KEYS = ("id", "kind", "source_pages", "what", "why")
_OPEN_QUESTION_KEYS = ("id", "blocking", "what", "handling")
_VERIFICATION_KEYS = ("smoke_encounters", "expected_ending", "expected_terminal_nodes")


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


def check_plan(raw: Any) -> list[dict[str, str]]:
    """Return every structural / internal-consistency issue found in ``raw``."""

    issues: list[dict[str, str]] = []
    if not isinstance(raw, dict):
        issues.append(issue(
            "plan_invalid", "blocker", "$", "plan root must be an object",
            expected="JSON object", actual=type(raw).__name__, fix="rewrite plan.json as an object",
        ))
        return issues
    _check_keys(raw, _TOP_KEYS, "$", issues)

    version = raw.get("plan_version")
    if isinstance(version, bool) or not isinstance(version, int) or version != PLAN_VERSION:
        issues.append(issue(
            "plan_version_unsupported", "blocker", "plan_version",
            "unsupported plan_version", expected=str(PLAN_VERSION), actual=repr(version),
            fix="set plan_version to 1",
        ))

    module = _obj(raw.get("module"), "module", issues, required=True)
    plugin_id = ""
    if module:
        _check_keys(module, _MODULE_KEYS, "module", issues)
        plugin_id = _text(module.get("plugin_id"), "module.plugin_id", issues, required=True)
        if plugin_id and not PLUGIN_ID_RE.fullmatch(plugin_id):
            issues.append(issue(
                "plan_id_rule_invalid", "blocker", "module.plugin_id",
                "plugin_id must be lowercase kebab-case",
                expected="^[a-z0-9]+(?:-[a-z0-9]+)*$", actual=plugin_id,
                fix="rename plugin_id, e.g. my-module-ch1",
            ))
        adventure_id = str(module.get("adventure_id") or "")
        if adventure_id and adventure_id != f"plugin:{plugin_id}" and not ID_RE.fullmatch(adventure_id):
            issues.append(issue(
                "plan_id_rule_invalid", "blocker", "module.adventure_id",
                "adventure_id has an invalid character",
                expected="plugin:<plugin_id>", actual=adventure_id,
                fix="use plugin:<plugin_id>",
            ))
        _text(module.get("name"), "module.name", issues, required=True)
        _text(module.get("version"), "module.version", issues, required=True)
        chapter_dir = _text(module.get("chapter_dir"), "module.chapter_dir", issues, required=False)
        if chapter_dir and not ID_RE.fullmatch(chapter_dir):
            issues.append(issue(
                "plan_id_rule_invalid", "blocker", "module.chapter_dir",
                "chapter_dir must be a single ASCII path segment",
                expected="^[a-z0-9][a-z0-9_.-]*$", actual=chapter_dir,
                fix="use a lowercase ASCII directory name without slashes or dots-only segments",
            ))
        language = _text(module.get("language"), "module.language", issues, required=True)
        if language and not LOCALE_RE.fullmatch(language):
            issues.append(issue(
                "plan_field_invalid", "blocker", "module.language",
                "language must be a BCP-47 locale tag", expected="zh-CN", actual=language,
                fix="use the module's source language tag",
            ))
        runtime = str(module.get("runtime", "core:dnd2024"))
        if runtime not in OPTIONAL_RUNTIME_IDS:
            issues.append(issue(
                "plan_field_invalid", "blocker", "module.runtime",
                "unsupported runtime id", expected="core:dnd2024", actual=runtime,
                fix="always use core:dnd2024",
            ))
        policy = module.get("world_policy", "fixed")
        if policy not in ("fixed", "portable", "agnostic"):
            issues.append(issue(
                "plan_field_invalid", "blocker", "module.world_policy",
                "world_policy must be fixed/portable/agnostic", expected="fixed", actual=repr(policy),
                fix="use fixed for an imported module",
            ))
        source_policy = _obj(module.get("source_policy"), "module.source_policy", issues, required=False)
        if source_policy:
            _check_keys(source_policy, ("forced_opening", "invent_endings", "value_conflict", "unmodeled"), "module.source_policy", issues)
            for flag in ("forced_opening", "invent_endings"):
                if flag in source_policy and not isinstance(source_policy[flag], bool):
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"module.source_policy.{flag}",
                        "must be a boolean", expected="true/false", actual=repr(source_policy[flag]),
                        fix=f"set {flag} to a boolean",
                    ))

    source = _obj(raw.get("source"), "source", issues, required=False)
    if source:
        _check_keys(source, _SOURCE_KEYS, "source", issues)
        for index, row in enumerate(_list(source.get("files"), "source.files", issues)):
            path = f"source.files[{index}]"
            if not isinstance(row, dict):
                issues.append(issue("plan_field_invalid", "blocker", path, "file entry must be an object"))
                continue
            _check_keys(row, _FILE_KEYS, path, issues)
            _text(row.get("path"), f"{path}.path", issues, required=False)
            sha = str(row.get("sha256") or "")
            if sha and not re.fullmatch(r"[0-9a-f]{64}", sha):
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.sha256",
                    "sha256 must be 64 lowercase hex characters", actual=sha[:16],
                    fix="record the source file's sha256 hex digest",
                ))
        for index, row in enumerate(_list(source.get("sections"), "source.sections", issues)):
            path = f"source.sections[{index}]"
            if not isinstance(row, dict):
                issues.append(issue("plan_field_invalid", "blocker", path, "section entry must be an object"))
                continue
            _check_keys(row, _SECTION_KEYS, path, issues)
            _text(row.get("section_id"), f"{path}.section_id", issues, required=True)
            _page_range(row.get("pages"), f"{path}.pages", issues)
            if "deferred" in row and not isinstance(row["deferred"], bool):
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.deferred",
                    "deferred must be a boolean", fix="set deferred true/false",
                ))

    mode = str(module.get("world_policy", "fixed")) if module else "fixed"
    world = raw.get("world")
    world_id = ""
    if world is None:
        if mode == "fixed":
            issues.append(issue(
                "plan_field_invalid", "blocker", "world",
                "fixed world_policy requires a world section",
                expected="world.world_id + world.template", actual="missing",
                fix="add the world section with a stable world_id and template",
            ))
    elif not isinstance(world, dict):
        issues.append(issue("plan_field_invalid", "blocker", "world", "world must be an object"))
    else:
        _check_keys(world, _WORLD_KEYS, "world", issues)
        world_id = _text(world.get("world_id"), "world.world_id", issues, required=mode == "fixed")
        if world_id and not ID_RE.fullmatch(world_id):
            issues.append(issue(
                "plan_id_rule_invalid", "blocker", "world.world_id",
                "world_id must be an ASCII slug", expected="^[a-z0-9][a-z0-9_.-]*$", actual=world_id,
                fix="use a stable lowercase slug for world_id",
            ))
        template = _obj(world.get("template"), "world.template", issues, required=mode == "fixed")
        if template:
            _check_keys(template, _TEMPLATE_KEYS, "world.template", issues)
            _text(template.get("world_name"), "world.template.world_name", issues, required=True)
            _text(template.get("description"), "world.template.description", issues, required=True)
            _text(template.get("world_setting"), "world.template.world_setting", issues, required=False)
            _text(template.get("starter_scene"), "world.template.starter_scene", issues, required=False)
            for field in ("language", "default_rule"):
                value = template.get(field)
                if value is not None and not isinstance(value, str):
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"world.template.{field}",
                        "must be a string",
                    ))
        book = _obj(world.get("book"), "world.book", issues, required=False)
        if book:
            _check_keys(book, _BOOK_KEYS, "world.book", issues)
            book_id = _text(book.get("id"), "world.book.id", issues, required=True)
            if book_id and not ID_RE.fullmatch(book_id):
                issues.append(issue(
                    "plan_id_rule_invalid", "blocker", "world.book.id",
                    "book id must be a single ASCII path segment",
                    expected="^[a-z0-9][a-z0-9_.-]*$", actual=book_id,
                    fix="use a lowercase ASCII resource id without slashes or '..'",
                ))
            _text(book.get("name"), "world.book.name", issues, required=True)
            seen_entries: set[str] = set()
            entries = _list(book.get("entries"), "world.book.entries", issues)
            if not entries:
                issues.append(issue(
                    "plan_field_invalid", "blocker", "world.book.entries",
                    "a declared Book must contain at least one entry",
                    expected="1+ entries", actual="0", fix="add GM notes entries or drop world.book",
                ))
            for index, entry in enumerate(entries):
                path = f"world.book.entries[{index}]"
                if not isinstance(entry, dict):
                    issues.append(issue("plan_field_invalid", "blocker", path, "book entry must be an object"))
                    continue
                _check_keys(entry, _BOOK_ENTRY_KEYS, path, issues)
                entry_id = _text(entry.get("id"), f"{path}.id", issues, required=True)
                if entry_id:
                    if not ID_RE.fullmatch(entry_id):
                        issues.append(issue(
                            "plan_id_rule_invalid", "blocker", f"{path}.id",
                            "entry id has an invalid character", expected="^[a-z0-9][a-z0-9_.-]*$", actual=entry_id,
                        ))
                    if entry_id in seen_entries:
                        issues.append(issue(
                            "plan_duplicate_id", "blocker", f"{path}.id",
                            "duplicate book entry id", actual=entry_id, fix="make every entry id unique",
                        ))
                    seen_entries.add(entry_id)
                _text(entry.get("name"), f"{path}.name", issues, required=True)
                _text(entry.get("content"), f"{path}.content", issues, required=True)
                visibility = entry.get("visibility", "gm")
                if visibility not in VISIBILITIES:
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{path}.visibility",
                        "book entry visibility must be gm or public",
                        expected="gm|public", actual=repr(visibility),
                        fix="default every entry to gm unless the source says players may read it",
                    ))
                keywords = entry.get("keywords")
                if keywords is not None and (
                    not isinstance(keywords, list) or not all(isinstance(item, str) for item in keywords)
                ):
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{path}.keywords",
                        "keywords must be an array of strings",
                    ))

    adventure = _obj(raw.get("adventure"), "adventure", issues, required=True)
    node_ids: set[str] = set()
    chapter_ids: set[str] = set()
    terminal_candidates: set[str] = set()
    encounter_node_refs: list[tuple[str, str]] = []
    if adventure:
        _check_keys(adventure, _ADVENTURE_KEYS, "adventure", issues)
        _text(adventure.get("name"), "adventure.name", issues, required=True)
        chapters = _list(adventure.get("chapters"), "adventure.chapters", issues)
        for index, chapter in enumerate(chapters):
            path = f"adventure.chapters[{index}]"
            if not isinstance(chapter, dict):
                issues.append(issue("plan_field_invalid", "blocker", path, "chapter must be an object"))
                continue
            _check_keys(chapter, _CHAPTER_KEYS, path, issues)
            chapter_id = _text(chapter.get("id"), f"{path}.id", issues, required=True)
            if chapter_id:
                if not ID_RE.fullmatch(chapter_id):
                    issues.append(issue(
                        "plan_id_rule_invalid", "blocker", f"{path}.id",
                        "chapter id has an invalid character", expected="^[a-z0-9][a-z0-9_.-]*$", actual=chapter_id,
                    ))
                if chapter_id in chapter_ids:
                    issues.append(issue(
                        "plan_duplicate_id", "blocker", f"{path}.id",
                        "duplicate chapter id", actual=chapter_id,
                    ))
                chapter_ids.add(chapter_id)
            _text(chapter.get("name"), f"{path}.name", issues, required=False)
        automation = adventure.get("automation_level", "guided")
        if automation not in ("deterministic", "guided", "reference"):
            issues.append(issue(
                "plan_field_invalid", "blocker", "adventure.automation_level",
                "automation_level must be deterministic/guided/reference", actual=repr(automation),
            ))
        nodes = _list(adventure.get("nodes"), "adventure.nodes", issues)
        if not nodes:
            issues.append(issue(
                "plan_field_invalid", "blocker", "adventure.nodes",
                "adventure requires at least one node",
            ))
        for index, node in enumerate(nodes):
            path = f"adventure.nodes[{index}]"
            if not isinstance(node, dict):
                issues.append(issue("plan_field_invalid", "blocker", path, "node must be an object"))
                continue
            _check_keys(node, _NODE_KEYS, path, issues)
            node_id = _text(node.get("id"), f"{path}.id", issues, required=True)
            if node_id:
                if not ID_RE.fullmatch(node_id):
                    issues.append(issue(
                        "plan_id_rule_invalid", "blocker", f"{path}.id",
                        "node id has an invalid character", expected="^[a-z0-9][a-z0-9_.-]*$", actual=node_id,
                        fix="use an ASCII slug for node id",
                    ))
                if node_id in node_ids:
                    issues.append(issue(
                        "plan_duplicate_id", "blocker", f"{path}.id",
                        "duplicate node id", actual=node_id, fix="make every node id unique",
                    ))
                node_ids.add(node_id)
            node_type = node.get("type")
            if node_type not in NODE_TYPES:
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.type",
                    "node type is invalid", expected="|".join(NODE_TYPES), actual=repr(node_type),
                ))
            visibility = node.get("visibility", "public")
            if visibility not in VISIBILITIES:
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.visibility",
                    "node visibility must be public or gm",
                    expected="public|gm", actual=repr(visibility),
                ))
            node_chapter_id = node.get("chapter_id")
            if node_chapter_id is not None:
                if not isinstance(node_chapter_id, str) or node_chapter_id not in chapter_ids:
                    issues.append(issue(
                        "plan_reference_unresolved", "blocker", f"{path}.chapter_id",
                        "node references an undeclared chapter", actual=repr(node_chapter_id),
                        fix="declare the chapter in adventure.chapters or drop chapter_id",
                    ))
            _text(node.get("name"), f"{path}.name", issues, required=True)
            description = _text(node.get("description"), f"{path}.description", issues, required=True)
            if len(description) > 4096:
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.description",
                    "node description exceeds the hard limit",
                    expected="<=4096 characters", actual=str(len(description)),
                    fix="move long reference prose into world.book",
                ))
            if node.get("choice_mode", "parallel") not in ("parallel", "exclusive"):
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.choice_mode",
                    "choice_mode must be parallel or exclusive",
                ))
            if node_type == "ending" and node.get("transitions"):
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.transitions",
                    "ending nodes must not declare transitions",
                    fix="remove transitions from the ending node",
                ))
            transitions = _list(node.get("transitions"), f"{path}.transitions", issues)
            if node_type == "ending" or not transitions:
                if node_type != "ending":
                    terminal_candidates.add(node_id)
            for t_index, transition in enumerate(transitions):
                t_path = f"{path}.transitions[{t_index}]"
                if not isinstance(transition, dict):
                    issues.append(issue("plan_field_invalid", "blocker", t_path, "transition must be an object"))
                    continue
                _check_keys(transition, _TRANSITION_KEYS, t_path, issues)
                _text(transition.get("to"), f"{t_path}.to", issues, required=True)
                for c_index, condition in enumerate(_list(transition.get("conditions"), f"{t_path}.conditions", issues)):
                    c_path = f"{t_path}.conditions[{c_index}]"
                    if not isinstance(condition, dict):
                        issues.append(issue("plan_field_invalid", "blocker", c_path, "condition must be an object"))
                        continue
                    _text(condition.get("type"), f"{c_path}.type", issues, required=True)
            if node_type == "encounter":
                ref = node.get("encounter_ref")
                if not isinstance(ref, str) or not ref.startswith("encounter_profile:"):
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{path}.encounter_ref",
                        "encounter nodes require encounter_ref: encounter_profile:<id>",
                        expected="encounter_profile:<id>", actual=repr(ref),
                    ))
                else:
                    encounter_node_refs.append((node_id, ref.split(":", 1)[1]))
            elif node.get("encounter_ref"):
                issues.append(issue(
                    "plan_field_invalid", "warning", f"{path}.encounter_ref",
                    "only encounter nodes should declare encounter_ref",
                ))
            for o_index, outcome in enumerate(_list(node.get("on_complete"), f"{path}.on_complete", issues)):
                o_path = f"{path}.on_complete[{o_index}]"
                if not isinstance(outcome, dict):
                    issues.append(issue("plan_field_invalid", "blocker", o_path, "outcome must be an object"))
                    continue
                outcome_type = outcome.get("type")
                if outcome_type not in ("world_op", "progress_event", "item_reward"):
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{o_path}.type",
                        "outcome type must be world_op/progress_event/item_reward", actual=repr(outcome_type),
                    ))
                elif outcome_type == "world_op" and not isinstance(outcome.get("op"), dict):
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{o_path}.op",
                        "world_op outcome requires an op object",
                    ))
                elif outcome_type == "progress_event":
                    if outcome.get("kind") not in ("objective_completed", "milestone_reached", "node_completed"):
                        issues.append(issue(
                            "plan_field_invalid", "blocker", f"{o_path}.kind",
                            "progress_event kind is invalid", actual=repr(outcome.get("kind")),
                        ))
                    if not isinstance(outcome.get("id"), str) or not outcome.get("id"):
                        issues.append(issue(
                            "plan_field_invalid", "blocker", f"{o_path}.id",
                            "progress_event requires an id",
                        ))
                elif outcome_type == "item_reward" and not (outcome.get("ref") or outcome.get("item_ref")):
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{o_path}.ref",
                        "item_reward requires a ref",
                    ))

        starts = _list(adventure.get("start_node_ids"), "adventure.start_node_ids", issues)
        if nodes and not starts:
            issues.append(issue(
                "plan_field_invalid", "blocker", "adventure.start_node_ids",
                "adventure requires at least one start node",
            ))
        objective_ids: set[str] = set()
        for field in ("objectives", "milestones"):
            for index, item in enumerate(_list(adventure.get(field), f"adventure.{field}", issues)):
                path = f"adventure.{field}[{index}]"
                if not isinstance(item, dict):
                    issues.append(issue("plan_field_invalid", "blocker", path, "must be an object"))
                    continue
                _check_keys(item, _PROGRESS_KEYS, path, issues)
                item_id = _text(item.get("id"), f"{path}.id", issues, required=True)
                if item_id:
                    if item_id in objective_ids:
                        issues.append(issue(
                            "plan_duplicate_id", "blocker", f"{path}.id",
                            "duplicate objective/milestone id", actual=item_id,
                        ))
                    objective_ids.add(item_id)
                _text(item.get("name"), f"{path}.name", issues, required=True)
                if item.get("visibility", "public") not in VISIBILITIES:
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{path}.visibility",
                        "visibility must be public or gm",
                    ))
                _list(item.get("node_ids"), f"{path}.node_ids", issues)
        seed = _obj(adventure.get("world_seed"), "adventure.world_seed", issues, required=False)
        if seed:
            _check_keys(seed, _SEED_KEYS, "adventure.world_seed", issues)
            for field in _SEED_KEYS:
                _list(seed.get(field), f"adventure.world_seed.{field}", issues)
            seen_facts: set[str] = set()
            for index, fact in enumerate(_items(seed.get("facts"))):
                path = f"adventure.world_seed.facts[{index}]"
                if not isinstance(fact, dict):
                    issues.append(issue("plan_field_invalid", "blocker", path, "fact must be an object"))
                    continue
                key = _text(fact.get("key"), f"{path}.key", issues, required=True)
                if key:
                    if key in seen_facts:
                        issues.append(issue(
                            "plan_duplicate_id", "blocker", f"{path}.key",
                            "duplicate seed fact key", actual=key,
                        ))
                    seen_facts.add(key)
                if "value" not in fact:
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{path}.value",
                        "seed fact requires a value",
                    ))
                if fact.get("visibility", "gm") not in VISIBILITIES:
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{path}.visibility",
                        "fact visibility must be gm or public",
                    ))

    # ---- cross references once nodes are known ----
    if adventure:
        for node in _items(adventure.get("nodes")):
            if not isinstance(node, dict):
                continue
            node_id = str(node.get("id") or "")
            for t_index, transition in enumerate(_items(node.get("transitions"))):
                if not isinstance(transition, dict):
                    continue
                target = str(transition.get("to") or "")
                if target and target not in node_ids:
                    issues.append(issue(
                        "plan_reference_unresolved", "blocker",
                        f"adventure.nodes[{_index_of(_items(adventure.get('nodes')), node)}].transitions[{t_index}].to",
                        "transition target node does not exist", actual=target,
                        fix="point the transition at a declared node id",
                    ))
        for index, start in enumerate(_items(adventure.get("start_node_ids"))):
            if not isinstance(start, str) or start not in node_ids:
                issues.append(issue(
                    "plan_reference_unresolved", "blocker", f"adventure.start_node_ids[{index}]",
                    "start node does not exist", actual=repr(start),
                ))
        for field in ("objectives", "milestones"):
            for index, item in enumerate(_items(adventure.get(field))):
                if not isinstance(item, dict):
                    continue
                for n_index, node_id in enumerate(_items(item.get("node_ids"))):
                    if node_id not in node_ids:
                        issues.append(issue(
                            "plan_reference_unresolved", "blocker",
                            f"adventure.{field}[{index}].node_ids[{n_index}]",
                            "objective/milestone references an undeclared node", actual=str(node_id),
                        ))
        # progress events must point at declared objectives/milestones
        objectives = {str(item.get("id")) for item in _items(adventure.get("objectives")) if isinstance(item, dict)}
        milestones = {str(item.get("id")) for item in _items(adventure.get("milestones")) if isinstance(item, dict)}
        for index, node in enumerate(_items(adventure.get("nodes"))):
            if not isinstance(node, dict):
                continue
            for o_index, outcome in enumerate(_items(node.get("on_complete"))):
                if not isinstance(outcome, dict) or outcome.get("type") != "progress_event":
                    continue
                if outcome.get("kind") == "objective_completed" and outcome.get("id") not in objectives:
                    issues.append(issue(
                        "plan_reference_unresolved", "blocker",
                        f"adventure.nodes[{index}].on_complete[{o_index}].id",
                        "progress_event completes an undeclared objective", actual=repr(outcome.get("id")),
                    ))
                if outcome.get("kind") == "milestone_reached" and outcome.get("id") not in milestones:
                    issues.append(issue(
                        "plan_reference_unresolved", "blocker",
                        f"adventure.nodes[{index}].on_complete[{o_index}].id",
                        "progress_event reaches an undeclared milestone", actual=repr(outcome.get("id")),
                    ))

    catalogs = _obj(raw.get("catalogs"), "catalogs", issues, required=False)
    monster_ids: set[str] = set()
    encounter_ids: set[str] = set()
    if catalogs:
        _check_keys(catalogs, _CATALOGS_KEYS, "catalogs", issues)
        for index, record in enumerate(_list(catalogs.get("monsters"), "catalogs.monsters", issues)):
            _check_creature_record(record, f"catalogs.monsters[{index}]", "profile_id", monster_ids, issues)
        npc_ids: set[str] = set()
        for index, record in enumerate(_list(catalogs.get("npcs"), "catalogs.npcs", issues)):
            _check_creature_record(record, f"catalogs.npcs[{index}]", "statblock_id", npc_ids, issues)
        for index, record in enumerate(_list(catalogs.get("encounters"), "catalogs.encounters", issues)):
            path = f"catalogs.encounters[{index}]"
            if not isinstance(record, dict):
                issues.append(issue("plan_field_invalid", "blocker", path, "encounter must be an object"))
                continue
            _check_keys(record, _ENCOUNTER_KEYS, path, issues)
            encounter_id = _text(record.get("encounter_id"), f"{path}.encounter_id", issues, required=True)
            if encounter_id:
                if not ID_RE.fullmatch(encounter_id):
                    issues.append(issue(
                        "plan_id_rule_invalid", "blocker", f"{path}.encounter_id",
                        "encounter id has an invalid character", actual=encounter_id,
                    ))
                if encounter_id in encounter_ids:
                    issues.append(issue(
                        "plan_duplicate_id", "blocker", f"{path}.encounter_id",
                        "duplicate encounter id", actual=encounter_id,
                    ))
                encounter_ids.add(encounter_id)
            _text(record.get("name"), f"{path}.name", issues, required=True)
            if record.get("difficulty") not in DIFFICULTIES:
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.difficulty",
                    "difficulty is invalid", expected="|".join(DIFFICULTIES),
                    actual=repr(record.get("difficulty")),
                ))
            enemies = _list(record.get("enemies"), f"{path}.enemies", issues)
            if not enemies:
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.enemies",
                    "encounter must declare at least one enemy group",
                ))
            for e_index, enemy in enumerate(enemies):
                e_path = f"{path}.enemies[{e_index}]"
                if not isinstance(enemy, dict):
                    issues.append(issue("plan_field_invalid", "blocker", e_path, "enemy must be an object"))
                    continue
                _check_keys(enemy, _ENEMY_KEYS, e_path, issues)
                ref = str(enemy.get("ref") or "")
                if not ref.startswith("monster:"):
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{e_path}.ref",
                        "enemy ref must be monster:<id>", actual=repr(ref),
                    ))
                elif ref.split(":", 1)[1] not in monster_ids:
                    issues.append(issue(
                        "plan_reference_unresolved", "blocker", f"{e_path}.ref",
                        "encounter enemy ref does not resolve to a catalog monster", actual=ref,
                        fix="declare the monster under catalogs.monsters",
                    ))
                count = enemy.get("count")
                if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 20:
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{e_path}.count",
                        "enemy count must be an integer 1..20", actual=repr(count),
                    ))

    media = _obj(raw.get("media"), "media", issues, required=False)
    if media:
        _check_keys(media, _MEDIA_KEYS, "media", issues)
        seen_assets: set[str] = set()
        for index, asset in enumerate(_list(media.get("assets"), "media.assets", issues)):
            path = f"media.assets[{index}]"
            if not isinstance(asset, dict):
                issues.append(issue("plan_field_invalid", "blocker", path, "media asset must be an object"))
                continue
            _check_keys(asset, _ASSET_KEYS, path, issues)
            asset_id = _text(asset.get("asset_id"), f"{path}.asset_id", issues, required=True)
            if asset_id:
                if asset_id in seen_assets:
                    issues.append(issue("plan_duplicate_id", "blocker", f"{path}.asset_id", "duplicate asset id", actual=asset_id))
                seen_assets.add(asset_id)
            if asset.get("kind") not in MEDIA_KINDS:
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.kind",
                    "media kind is invalid", expected="|".join(MEDIA_KINDS), actual=repr(asset.get("kind")),
                ))
            if asset.get("handling") not in MEDIA_HANDLING:
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.handling",
                    "media handling is invalid", expected="|".join(MEDIA_HANDLING), actual=repr(asset.get("handling")),
                ))
            asset_path = str(asset.get("path") or "")
            if asset_path and (asset_path.startswith("/") or ".." in Path(asset_path).parts or not asset_path.startswith("media/")):
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.path",
                    "media path must stay under media/", actual=asset_path,
                    fix="use a relative path under media/ (media is never packaged)",
                ))

    degradation_ids: set[str] = set()
    for index, item in enumerate(_list(raw.get("degradations"), "degradations", issues)):
        path = f"degradations[{index}]"
        if not isinstance(item, dict):
            issues.append(issue("plan_field_invalid", "blocker", path, "degradation must be an object"))
            continue
        _check_keys(item, _DEGRADATION_KEYS, path, issues)
        item_id = _text(item.get("id"), f"{path}.id", issues, required=True)
        if item_id:
            if item_id in degradation_ids:
                issues.append(issue("plan_duplicate_id", "blocker", f"{path}.id", "duplicate degradation id", actual=item_id))
            degradation_ids.add(item_id)
        _text(item.get("what"), f"{path}.what", issues, required=True)
        if item.get("where") not in DEGRADATION_WHERE:
            issues.append(issue(
                "plan_field_invalid", "blocker", f"{path}.where",
                "degradation where is invalid", expected="|".join(DEGRADATION_WHERE), actual=repr(item.get("where")),
            ))
        if item.get("where") == "dropped" and not str(item.get("why") or "").strip():
            issues.append(issue(
                "plan_field_invalid", "blocker", f"{path}.why",
                "dropped degradations must explain why", fix="record why the content was dropped",
            ))

    decision_ids: set[str] = set()
    for index, item in enumerate(_list(raw.get("decisions"), "decisions", issues)):
        path = f"decisions[{index}]"
        if not isinstance(item, dict):
            issues.append(issue("plan_field_invalid", "blocker", path, "decision must be an object"))
            continue
        _check_keys(item, _DECISION_KEYS, path, issues)
        item_id = _text(item.get("id"), f"{path}.id", issues, required=True)
        if item_id:
            if item_id in decision_ids:
                issues.append(issue("plan_duplicate_id", "blocker", f"{path}.id", "duplicate decision id", actual=item_id))
            decision_ids.add(item_id)
        _text(item.get("what"), f"{path}.what", issues, required=True)

    question_ids: set[str] = set()
    for index, item in enumerate(_list(raw.get("open_questions"), "open_questions", issues)):
        path = f"open_questions[{index}]"
        if not isinstance(item, dict):
            issues.append(issue("plan_field_invalid", "blocker", path, "open question must be an object"))
            continue
        _check_keys(item, _OPEN_QUESTION_KEYS, path, issues)
        item_id = _text(item.get("id"), f"{path}.id", issues, required=True)
        if item_id:
            if item_id in question_ids:
                issues.append(issue("plan_duplicate_id", "blocker", f"{path}.id", "duplicate open question id", actual=item_id))
            question_ids.add(item_id)
        if not isinstance(item.get("blocking", False), bool):
            issues.append(issue(
                "plan_field_invalid", "blocker", f"{path}.blocking",
                "blocking must be a boolean", actual=repr(item.get("blocking")),
            ))
        if item.get("blocking") is True:
            issues.append(issue(
                "open_question_blocking", "blocker", path,
                "blocking open question must be resolved before building",
                fix="resolve the question or mark it blocking=false with a handling policy",
            ))
        _text(item.get("what"), f"{path}.what", issues, required=True)

    verification = _obj(raw.get("verification"), "verification", issues, required=False)
    if verification:
        _check_keys(verification, _VERIFICATION_KEYS, "verification", issues)
        for index, encounter_id in enumerate(_list(verification.get("smoke_encounters"), "verification.smoke_encounters", issues)):
            if encounter_id not in encounter_ids:
                issues.append(issue(
                    "plan_reference_unresolved", "blocker", f"verification.smoke_encounters[{index}]",
                    "smoke encounter does not exist in catalogs.encounters", actual=repr(encounter_id),
                ))
        if "expected_ending" in verification and not isinstance(verification["expected_ending"], bool):
            issues.append(issue(
                "plan_field_invalid", "blocker", "verification.expected_ending",
                "expected_ending must be a boolean",
            ))
        for index, node_id in enumerate(_list(verification.get("expected_terminal_nodes"), "verification.expected_terminal_nodes", issues)):
            if node_id not in node_ids:
                issues.append(issue(
                    "plan_reference_unresolved", "blocker", f"verification.expected_terminal_nodes[{index}]",
                    "expected terminal node does not exist", actual=repr(node_id),
                ))
            elif node_id in node_ids and isinstance(adventure, dict):
                node = _find_node(adventure, node_id)
                if node is not None and node.get("transitions"):
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"verification.expected_terminal_nodes[{index}]",
                        "expected terminal node declares transitions", actual=node_id,
                        fix="remove its transitions or remove it from expected_terminal_nodes",
                    ))

    if adventure and catalogs:
        # encounter nodes must resolve to a declared encounter profile
        for index, node in enumerate(_items(adventure.get("nodes"))):
            if not isinstance(node, dict) or node.get("type") != "encounter":
                continue
            ref = str(node.get("encounter_ref") or "")
            if ref.startswith("encounter_profile:") and ref.split(":", 1)[1] not in encounter_ids:
                issues.append(issue(
                    "plan_reference_unresolved", "blocker", f"adventure.nodes[{index}].encounter_ref",
                    "encounter_ref does not resolve to catalogs.encounters", actual=ref,
                    fix="declare the encounter under catalogs.encounters",
                ))
    # provenance warnings
    if isinstance(adventure, dict):
        for index, node in enumerate(_items(adventure.get("nodes"))):
            if isinstance(node, dict) and not node.get("source_pages"):
                issues.append(issue(
                    "plan_source_pages_missing", "warning", f"adventure.nodes[{index}].source_pages",
                    "node has no source_pages provenance",
                ))
    return issues


def _check_creature_record(
    record: Any, path: str, id_field: str, seen: set[str], issues: list[dict[str, str]],
) -> None:
    if not isinstance(record, dict):
        issues.append(issue("plan_field_invalid", "blocker", path, "creature record must be an object"))
        return
    allowed = _MONSTER_KEYS if id_field == "profile_id" else _NPC_KEYS
    _check_keys(record, allowed, path, issues)
    record_id = _text(record.get(id_field), f"{path}.{id_field}", issues, required=True)
    if record_id:
        if not ID_RE.fullmatch(record_id):
            issues.append(issue(
                "plan_id_rule_invalid", "blocker", f"{path}.{id_field}",
                "creature id has an invalid character", expected="^[a-z0-9][a-z0-9_.-]*$", actual=record_id,
            ))
        if record_id in seen:
            issues.append(issue("plan_duplicate_id", "blocker", f"{path}.{id_field}", "duplicate creature id", actual=record_id))
        seen.add(record_id)
    _text(record.get("name"), f"{path}.name", issues, required=True)
    _int_range(record.get("hp"), f"{path}.hp", 1, 10000, issues)
    _int_range(record.get("armor_class"), f"{path}.armor_class", 1, 40, issues)
    _int_range(record.get("speed", 30), f"{path}.speed", 0, 200, issues)
    abilities = record.get("abilities")
    if not isinstance(abilities, dict) or set(abilities) != set(ABILITIES):
        issues.append(issue(
            "plan_field_invalid", "blocker", f"{path}.abilities",
            "abilities must declare exactly str/dex/con/int/wis/cha",
            expected="|".join(ABILITIES), actual=repr(sorted(abilities) if isinstance(abilities, dict) else abilities),
        ))
    else:
        for key in ABILITIES:
            _int_range(abilities.get(key), f"{path}.abilities.{key}", 1, 30, issues)
    if record.get("creature_type") is not None and record.get("creature_type") not in CREATURE_TYPES:
        issues.append(issue(
            "plan_field_invalid", "blocker", f"{path}.creature_type",
            "creature_type is not a canonical type", expected="|".join(CREATURE_TYPES),
            actual=repr(record.get("creature_type")),
        ))
    attacks = _list(record.get("attacks"), f"{path}.attacks", issues)
    if not attacks:
        issues.append(issue("plan_field_invalid", "blocker", f"{path}.attacks", "creature needs at least one attack"))
    for index, attack in enumerate(attacks):
        a_path = f"{path}.attacks[{index}]"
        if not isinstance(attack, dict):
            issues.append(issue("plan_field_invalid", "blocker", a_path, "attack must be an object"))
            continue
        _check_keys(attack, _ATTACK_KEYS, a_path, issues)
        _text(attack.get("id"), f"{a_path}.id", issues, required=True)
        _text(attack.get("name"), f"{a_path}.name", issues, required=True)
        damage = _text(attack.get("damage"), f"{a_path}.damage", issues, required=True)
        if damage and not DAMAGE_RE.fullmatch(damage):
            issues.append(issue(
                "plan_field_invalid", "blocker", f"{a_path}.damage",
                "damage must match NdM[+K]", expected="1d6+3", actual=damage,
            ))
        _int_range(attack.get("attack_bonus"), f"{a_path}.attack_bonus", -20, 30, issues)
        _int_range(attack.get("range"), f"{a_path}.range", 5, 600, issues)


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

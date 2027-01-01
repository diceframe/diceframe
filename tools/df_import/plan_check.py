"""Offline ``plan-check`` validation for import plans.

Checks structure, value ranges, identifier rules, internal reference closure
and provenance references without touching the engine or built artifacts.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from tools.df_import.plan_schema import (
    PLAN_VERSION,
    PLUGIN_ID_RE,
    ID_RE,
    PACKAGED_ASSET_ID_RE,
    LOCALE_RE,
    NODE_TYPES,
    VISIBILITIES,
    DEGRADATION_WHERE,
    MEDIA_KINDS,
    MEDIA_HANDLING,
    MEDIA_PACKAGE_ROLES,
    MEDIA_IMAGE_SUFFIXES,
    DIFFICULTIES,
    OPTIONAL_RUNTIME_IDS,
    _TOP_KEYS,
    _MODULE_KEYS,
    _SOURCE_KEYS,
    _FILE_KEYS,
    _SECTION_KEYS,
    _WORLD_KEYS,
    _TEMPLATE_KEYS,
    _BOOK_KEYS,
    _BOOK_ENTRY_KEYS,
    _ADVENTURE_KEYS,
    _CHAPTER_KEYS,
    _NODE_KEYS,
    _TRANSITION_KEYS,
    _PROGRESS_KEYS,
    _SEED_KEYS,
    _CATALOGS_KEYS,
    _MONSTER_KEYS,
    _NPC_KEYS,
    _MONSTER_VARIANT_KEYS,
    _NPC_VARIANT_KEYS,
    _ITEM_KEYS,
    _ENCOUNTER_KEYS,
    _ENEMY_KEYS,
    _MEDIA_KEYS,
    _ASSET_KEYS,
    _DEGRADATION_KEYS,
    _DECISION_KEYS,
    _OPEN_QUESTION_KEYS,
    _VERIFICATION_KEYS,
    is_variant_record,
    issue,
    _obj,
    _list,
    _items,
    _text,
    _int_range,
    _page_range,
    _check_keys,
    _index_of,
    _find_node,
)


def _packaged_portrait_ids(raw: dict[str, Any]) -> set[str]:
    """Return valid packaged ``portrait`` asset ids declared in ``media.assets``."""

    media = raw.get("media")
    assets = media.get("assets") if isinstance(media, dict) else None
    ids: set[str] = set()
    for asset in assets or []:
        if not isinstance(asset, dict):
            continue
        if asset.get("handling") != "packaged" or asset.get("role") != "portrait":
            continue
        asset_id = str(asset.get("asset_id") or "")
        if PACKAGED_ASSET_ID_RE.fullmatch(asset_id):
            ids.add(asset_id)
    return ids


def _check_portrait_ref(
    entry: dict[str, Any],
    path: str,
    packaged_portrait_ids: set[str],
    issues: list[dict[str, str]],
) -> None:
    if "portrait" not in entry:
        return
    value = entry.get("portrait")
    if not isinstance(value, str) or not PACKAGED_ASSET_ID_RE.fullmatch(value):
        issues.append(issue(
            "plan_field_invalid", "blocker", f"{path}.portrait",
            "book entry portrait must be a packaged portrait asset_id",
            expected="^[a-z0-9][a-z0-9_-]{0,63}$", actual=repr(value),
            fix="use a packaged portrait asset_id from media.assets",
        ))
        return
    if value not in packaged_portrait_ids:
        issues.append(issue(
            "plan_reference_unresolved", "blocker", f"{path}.portrait",
            "book entry portrait does not resolve to a packaged portrait media asset",
            actual=value,
            fix="set media.assets entry handling='packaged' and role='portrait' with this asset_id",
        ))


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
    packaged_portrait_ids = _packaged_portrait_ids(raw)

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
                _check_portrait_ref(entry, path, packaged_portrait_ids, issues)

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
            scene_ref = node.get("scene_ref")
            if scene_ref is not None:
                if not isinstance(scene_ref, str):
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{path}.scene_ref",
                        "scene_ref must be a string", actual=repr(scene_ref),
                    ))
                elif scene_ref.strip():
                    issues.append(issue(
                        "plan_reference_unresolved", "blocker", f"{path}.scene_ref",
                        "scene_ref cannot be resolved: this importer does not package scene records",
                        expected="omit scene_ref",
                        actual=scene_ref,
                        fix="remove scene_ref; describe the location in the node or Book until scene packaging is supported",
                    ))
            npc_refs = node.get("npc_refs")
            if npc_refs is not None:
                if not isinstance(npc_refs, list) or any(
                    not isinstance(ref, str) or not ref.strip() for ref in npc_refs
                ):
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{path}.npc_refs",
                        "npc_refs must be a list of non-empty strings", actual=repr(npc_refs),
                    ))
                elif npc_refs:
                    issues.append(issue(
                        "plan_reference_unresolved", "blocker", f"{path}.npc_refs",
                        "npc_refs cannot be resolved: this importer does not package generic npc records",
                        expected="omit npc_refs or use []",
                        actual=", ".join(npc_refs),
                        fix="remove npc_refs; use the node description or Book until NPC profiles are supported",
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
                elif outcome_type == "item_reward":
                    extra = sorted(set(outcome) - {"type", "ref", "recipient_uid"})
                    ref = outcome.get("ref")
                    if extra:
                        issues.append(issue(
                            "plan_field_invalid", "blocker", f"{o_path}.{extra[0]}",
                            "item_reward has an unknown field", actual=repr(extra[0]),
                            fix="use only type, ref and optional recipient_uid",
                        ))
                    elif not ref:
                        issues.append(issue(
                            "plan_field_invalid", "blocker", f"{o_path}.ref",
                            "item_reward requires a ref",
                        ))
                    elif not isinstance(ref, (str, dict)):
                        issues.append(issue(
                            "plan_field_invalid", "blocker", f"{o_path}.ref",
                            "item_reward ref must be a string or ContentRef object", actual=repr(ref),
                        ))
                    else:
                        issues.append(issue(
                            "plan_reference_unresolved", "blocker", f"{o_path}.ref",
                            "item_reward cannot be resolved: Plan v1 packages no item catalog",
                            expected="omit item_reward",
                            actual=str(ref),
                            fix="remove item_reward; item catalogs and rewards are not supported by this importer version",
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
        owner_source = f"module:{plugin_id}" if plugin_id else ""
        for index, record in enumerate(_list(catalogs.get("monsters"), "catalogs.monsters", issues)):
            _check_creature_record(
                record, f"catalogs.monsters[{index}]", "profile_id", monster_ids, issues,
                owner_source=owner_source,
            )
        npc_ids: set[str] = set()
        for index, record in enumerate(_list(catalogs.get("npcs"), "catalogs.npcs", issues)):
            _check_creature_record(
                record, f"catalogs.npcs[{index}]", "statblock_id", npc_ids, issues,
                owner_source=owner_source,
            )
        item_ids: set[str] = set()
        for index, record in enumerate(_list(catalogs.get("items"), "catalogs.items", issues)):
            path = f"catalogs.items[{index}]"
            if not isinstance(record, dict):
                issues.append(issue("plan_field_invalid", "blocker", path, "item must be an object"))
                continue
            _check_keys(record, _ITEM_KEYS, path, issues)
            item_id = _text(record.get("item_id"), f"{path}.item_id", issues, required=True)
            if item_id:
                if not ID_RE.fullmatch(item_id) or len(item_id) > 64:
                    issues.append(issue(
                        "plan_id_rule_invalid", "blocker", f"{path}.item_id",
                        "item id is invalid", expected="^[a-z0-9][a-z0-9_.-]{0,63}$", actual=item_id,
                    ))
                if item_id in item_ids:
                    issues.append(issue(
                        "plan_duplicate_id", "blocker", f"{path}.item_id", "duplicate item id", actual=item_id,
                    ))
                item_ids.add(item_id)
            unknown_top = set(record) - set(_ITEM_KEYS)
            if item_id and ID_RE.fullmatch(item_id) and len(item_id) <= 64 and not unknown_top:
                from src.rulesets.dnd2024.content.contracts import (
                    CatalogContractError,
                    validate_item_record,
                )

                item_payload = {k: v for k, v in record.items() if k != "source_pages"}
                try:
                    validate_item_record(item_payload)
                except CatalogContractError as exc:
                    issues.append(issue(
                        "plan_field_invalid", "blocker", path, str(exc),
                        fix="use canonical item fields (references/plan-fields.md §6.4)",
                    ))
        _check_variant_graphs(catalogs, owner_source, issues)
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
                if "overrides" in enemy:
                    _check_overrides_value(enemy.get("overrides"), f"{e_path}.overrides", issues)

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
            handling = asset.get("handling")
            if handling not in MEDIA_HANDLING:
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.handling",
                    "media handling is invalid", expected="|".join(MEDIA_HANDLING), actual=repr(handling),
                ))
            asset_path = str(asset.get("path") or "")
            if asset_path and (asset_path.startswith("/") or ".." in Path(asset_path).parts or not asset_path.startswith("media/")):
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.path",
                    "media path must stay under media/", actual=asset_path,
                    fix="use a relative path under media/",
                ))
            role = asset.get("role")
            if handling == "packaged":
                if not asset_path:
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{path}.path",
                        "packaged media requires a path under media/",
                        fix="copy the extracted file into run_dir/media/ and point path at it",
                    ))
                elif Path(asset_path).suffix.lower() not in MEDIA_IMAGE_SUFFIXES:
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{path}.path",
                        "packaged media must be a PNG/JPEG/WebP image",
                        expected="|".join(MEDIA_IMAGE_SUFFIXES), actual=asset_path,
                        fix="package only PNG/JPEG/WebP images; leave other media reference_only",
                    ))
                if role not in MEDIA_PACKAGE_ROLES:
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{path}.role",
                        "packaged media requires a role",
                        expected="|".join(MEDIA_PACKAGE_ROLES), actual=repr(role),
                        fix="set role to scene_image (world cover) or portrait (NPC/monster portrait)",
                    ))
                if asset_id and not PACKAGED_ASSET_ID_RE.fullmatch(asset_id):
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{path}.asset_id",
                        "packaged asset id must be a lowercase ASCII slug",
                        expected="^[a-z0-9][a-z0-9_-]{0,63}$", actual=repr(asset_id),
                        fix="use a slug such as p03_1 as asset_id",
                    ))
                if role == "scene_image" and not isinstance(raw.get("world"), dict):
                    issues.append(issue(
                        "plan_field_invalid", "blocker", f"{path}.role",
                        "scene_image role requires a world section",
                        expected="world.template", actual="missing",
                        fix="add the world section or use another role",
                    ))
            elif role is not None:
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.role",
                    "role is only allowed when handling is 'packaged'", actual=repr(role),
                    fix="set handling to 'packaged' or remove role",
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
    *, owner_source: str = "",
) -> None:
    if not isinstance(record, dict):
        issues.append(issue("plan_field_invalid", "blocker", path, "creature record must be an object"))
        return
    variant = is_variant_record(record)
    if variant:
        allowed = _MONSTER_VARIANT_KEYS if id_field == "profile_id" else _NPC_VARIANT_KEYS
    else:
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
    if variant:
        if "name" in record:
            _text(record.get("name"), f"{path}.name", issues, required=True)
        if "description" in record:
            _text(record.get("description"), f"{path}.description", issues, required=False)
        if "base" not in record:
            issues.append(issue(
                "plan_field_invalid", "blocker", f"{path}.base",
                "variant record requires base", expected="monster:<id> or core:srd content ref",
                fix="add base or write a complete creature record instead of overrides",
            ))
        else:
            _check_variant_base(
                record.get("base"), kind="monster" if id_field == "profile_id" else "npc",
                owner_source=owner_source, path=f"{path}.base", issues=issues,
            )
        if "overrides" in record:
            _check_overrides_value(record.get("overrides"), f"{path}.overrides", issues)
        return
    # Full records delegate all stat-block and mechanics checks to the single
    # content contract (statblock_schema + validate_enemy_profiles) instead of
    # maintaining a second hand-written field/attack whitelist here.  Plan-only
    # provenance (``source_pages``) never enters the catalog contract.
    unknown_top = set(record) - set(allowed)
    if record_id and ID_RE.fullmatch(record_id) and not unknown_top:
        from src.rulesets.dnd2024.content.contracts import (
            CatalogContractError,
            validate_monster_profile,
            validate_npc_statblock,
        )

        payload = {k: v for k, v in record.items() if k != "source_pages"}
        try:
            if id_field == "profile_id":
                validate_monster_profile(payload, owner_source=owner_source)
            else:
                validate_npc_statblock(payload, owner_source=owner_source)
        except CatalogContractError as exc:
            issues.append(issue(
                "plan_field_invalid", "blocker", path, str(exc),
                fix="use canonical stat block keys and shapes (references/plan-fields.md §6.1)",
            ))
    _check_ability_rules_value(record, path, issues, allow_migrated_traits=False)


def _check_ability_rules_value(
    container: dict[str, Any], path: str, issues: list[dict[str, str]],
    *, allow_migrated_traits: bool,
) -> None:
    """Validate ``ability_rules`` with the engine's single authoritative validator."""

    if "ability_rules" not in container:
        return
    raw = container.get("ability_rules")
    rules_path = f"{path}.ability_rules"
    if not isinstance(raw, list):
        issues.append(issue(
            "plan_field_invalid", "blocker", rules_path,
            "ability_rules must be an array", actual=type(raw).__name__,
            fix="use [] or a list of ability rule objects (omit the key to mean none)",
        ))
        return
    from src.rulesets.dnd2024.abilities.defaults import MIGRATED_TRAIT_IDS
    from src.rulesets.dnd2024.abilities.errors import AbilityRuleError
    from src.rulesets.dnd2024.abilities.schema import validate_ability_rules
    from src.rulesets.dnd2024.combat.catalog import DAMAGE_TYPES
    from src.rulesets.dnd2024.combat.effect_items import validate_effect_item
    from src.rulesets.dnd2024.combat.primitives import (
        CombatIntentError,
        validate_statblock_text,
    )

    record = container
    if allow_migrated_traits:
        # Variant/encounter overrides may be applied on a base that already
        # lists migrated traits; offline we only know the closed set.
        record = {
            "ability_rules": raw,
            "traits": [{"id": trait_id} for trait_id in MIGRATED_TRAIT_IDS],
        }
    try:
        validate_ability_rules(
            record,
            validate_effect=validate_effect_item,
            validate_text=validate_statblock_text,
            damage_types=DAMAGE_TYPES,
            label=path,
        )
    except (AbilityRuleError, CombatIntentError) as exc:
        issues.append(issue(
            "plan_field_invalid", "blocker", rules_path,
            str(exc), fix="fix the ability rule per references/monster-abilities.md",
        ))


def _check_variant_base(
    raw: Any, *, kind: str, owner_source: str, path: str,
    issues: list[dict[str, str]],
) -> None:
    """Validate a variant ``base`` ref through the content contract's own rules."""

    from src.rulesets.dnd2024.content.contracts import (
        CatalogContractError,
        validate_variant_base,
    )

    label = path[: -len(".base")] if path.endswith(".base") else path
    try:
        validate_variant_base(
            raw, kind=kind, label=label, owner_source=owner_source,
        )
    except CatalogContractError as exc:
        issues.append(issue(
            "plan_field_invalid", "blocker", path, str(exc),
            fix="use a bare kind:id ref, or an explicit {source, kind, id} with this module source (or core:srd for monsters)",
        ))


def _check_overrides_value(
    value: Any, path: str, issues: list[dict[str, str]],
) -> None:
    """Validate a flat override object exactly like the content contract."""

    if not isinstance(value, dict):
        issues.append(issue(
            "plan_field_invalid", "blocker", path,
            "overrides must be an object", actual=type(value).__name__,
        ))
        return
    from src.rulesets.dnd2024.content.contracts import (
        CatalogContractError,
        validate_statblock_overrides,
    )
    from src.rulesets.dnd2024.statblock_schema import STATBLOCK_OVERRIDE_KEYS

    extra = sorted(set(value) - STATBLOCK_OVERRIDE_KEYS)
    if extra:
        issues.append(issue(
            "plan_field_invalid", "blocker", f"{path}.{extra[0]}",
            f"overrides field {extra[0]!r} is not an overridable stat block field",
            fix="override only mechanic stat block fields; identity/name/base/runtime keys are not allowed",
        ))
        return
    for key, item in value.items():
        if item is None:
            issues.append(issue(
                "plan_field_invalid", "blocker", f"{path}.{key}",
                "overrides value must not be null",
                fix="replace with a concrete value; use [] or {} to clear collections",
            ))
            return
    try:
        validate_statblock_overrides(value, label=path)
    except CatalogContractError as exc:
        issues.append(issue(
            "plan_field_invalid", "blocker", path, str(exc),
        ))
        return
    _check_ability_rules_value(value, path, issues, allow_migrated_traits=True)


def _check_variant_graphs(
    catalogs: dict[str, Any], owner_source: str, issues: list[dict[str, str]],
) -> None:
    """Resolve local variant bases offline: missing target, self, cycle, depth."""

    for field, kind, id_field in (
        ("monsters", "monster", "profile_id"),
        ("npcs", "npc", "statblock_id"),
    ):
        records: dict[str, dict[str, Any]] = {}
        paths: dict[str, str] = {}
        for index, record in enumerate(_items(catalogs.get(field))):
            if not isinstance(record, dict):
                continue
            record_id = record.get(id_field)
            if isinstance(record_id, str) and record_id:
                records[record_id] = record
                paths[record_id] = f"catalogs.{field}[{index}]"

        def local_base_id(record: dict[str, Any]) -> str | None:
            from src.rulesets.dnd2024.content.contracts import (
                CatalogContractError,
                validate_variant_base,
            )

            try:
                base = validate_variant_base(
                    record.get("base"), kind=kind, label="", owner_source=owner_source,
                )
            except CatalogContractError:
                return None
            if isinstance(base, str):
                return base.partition(":")[2] or None
            if base.get("source") == owner_source:
                return str(base.get("id") or "") or None
            return None

        def walk(
            root_id: str, record_id: str, stack: tuple[str, ...], depth: int,
        ) -> None:
            record = records.get(record_id)
            if record is None or record_id not in paths:
                return
            if not is_variant_record(record):
                return
            path = paths[record_id]
            if depth > 8:
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{paths[root_id]}.base",
                    "variant chain exceeds depth 8", actual=record_id,
                    fix="flatten the variant chain (at most 8 nested variants)",
                ))
                return
            if record_id in stack:
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.base",
                    "variant base cycle detected", actual=" -> ".join((*stack, record_id)),
                    fix="remove the cycle so every variant chain ends at a full record",
                ))
                return
            base_id = local_base_id(record)
            if base_id is None:
                return
            if base_id == record_id:
                issues.append(issue(
                    "plan_field_invalid", "blocker", f"{path}.base",
                    "variant base is a self reference", actual=base_id,
                    fix="point base at another monster/npc record",
                ))
                return
            if base_id not in records:
                issues.append(issue(
                    "plan_reference_unresolved", "blocker", f"{path}.base",
                    "variant base does not resolve to a catalog record", actual=base_id,
                    fix="declare the base record in catalogs or fix base",
                ))
                return
            walk(root_id, base_id, (*stack, record_id), depth + 1)

        for record_id in records:
            walk(record_id, record_id, (), 0)

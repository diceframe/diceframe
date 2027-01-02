"""Plan v2 (D&D tactical profile) normalization and graph-v2 projection.

Only runs after :func:`tools.df_import.plan_check_v2.check_plan_v2` has accepted
the plan.  ``normalize_plan_v2`` keeps the Plan authoring keys (including
``source_pages`` and the compile-only ``adventure`` lists) so doctor/report can
read provenance; ``graph_v2_from_plan`` projects the exact ``adventure.json``
entity consumed by the bundle loader and strips every Plan-only key.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

from src.adventures.outcomes import OutcomeError, validate_close_outcome, validate_outcome
from tools.df_import.plan import normalize_plan as legacy_normalize
from tools.df_import.plan_schema import (
    PLAN_VERSION_V2,
    TACTICAL_PROFILE_ID,
    TACTICAL_RUNTIME_ID,
    PlanError,
)


def _chapter_dir_v2(plan: Mapping[str, Any]) -> str:
    raw_module = plan.get("module")
    module = dict(raw_module) if isinstance(raw_module, Mapping) else {}
    explicit = str(module.get("chapter_dir") or "").strip()
    if explicit:
        return explicit
    raw_adv = plan.get("adventure")
    adventure = dict(raw_adv) if isinstance(raw_adv, Mapping) else {}
    chapters = adventure.get("chapters") or []
    if chapters and isinstance(chapters[0], dict) and chapters[0].get("id"):
        return str(chapters[0]["id"])
    return "chapter"


def source_library_has_content(plan: Mapping[str, Any]) -> bool:
    """Whether the Plan declares source entries that R2-2 must compile."""

    library = plan.get("source_library")
    return isinstance(library, Mapping) and any(
        library.get(key) for key in ("sections", "blocks")
    )


def _all_authored_source_blocks(plan: Mapping[str, Any]) -> bool:
    library = plan.get("source_library")
    if not isinstance(library, dict):
        return False
    blocks = library.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        return False
    return all(
        isinstance(block, dict)
        and isinstance(block.get("provenance"), dict)
        and block["provenance"].get("kind") == "authored"
        for block in blocks
    )


def normalize_plan_v2(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Return a deep-copied, defaulted Plan v2 with normalized ``on_complete``."""

    normalized = legacy_normalize(dict(raw))
    # R4-1: authored-only Plan v2 may omit ``source``; legacy normalization
    # injects an empty source object that would fail check_plan_v2 on build.
    if "source" not in raw and _all_authored_source_blocks(normalized):
        source = normalized.get("source")
        if isinstance(source, dict) and not source.get("files") and not source.get("sections"):
            normalized.pop("source", None)
    module = normalized.get("module")
    if not isinstance(module, dict):
        raise PlanError("module must be an object")
    module["runtime"] = TACTICAL_RUNTIME_ID
    normalized["plan_version"] = PLAN_VERSION_V2
    normalized["runtime"] = TACTICAL_RUNTIME_ID
    normalized["profile"] = TACTICAL_PROFILE_ID

    adventure = normalized.get("adventure")
    if not isinstance(adventure, dict):
        raise PlanError("adventure must be an object")
    for field in ("milestone_advancement", "scenes", "npc_entities", "handouts"):
        adventure.setdefault(field, [])

    for scene in adventure.get("scenes") or []:
        if isinstance(scene, dict):
            scene.setdefault("tokens", [])
            scene.setdefault("walls", [])

    for node in adventure.get("nodes") or []:
        if not isinstance(node, dict):
            continue
        raw_outcomes = node.get("on_complete") or []
        normalized_outcomes: list[dict[str, Any]] = []
        for outcome in raw_outcomes:
            try:
                normalized_outcomes.append(validate_outcome(outcome))
            except OutcomeError as exc:
                raise PlanError(f"invalid on_complete outcome: {exc}") from exc
        node["on_complete"] = normalized_outcomes
    return normalized


def _transition_v2(transition: Mapping[str, Any]) -> dict[str, Any]:
    row: dict[str, Any] = {"to": str(transition.get("to") or "")}
    if transition.get("conditions"):
        row["conditions"] = [dict(item) for item in transition["conditions"] if isinstance(item, dict)]
    if "choice_id" in transition and transition.get("choice_id") is not None:
        row["choice_id"] = str(transition.get("choice_id") or "")
    if "choice_label" in transition and transition.get("choice_label") is not None:
        row["choice_label"] = str(transition.get("choice_label") or "")
    return row


def _node_v2(node: Mapping[str, Any]) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": str(node.get("id") or ""),
        "type": str(node.get("type") or ""),
    }
    if node.get("chapter_id") is not None:
        row["chapter_id"] = str(node["chapter_id"])
    row["visibility"] = str(node.get("visibility") or "public")
    row["optional"] = bool(node.get("optional", False))
    row["name"] = str(node.get("name") or "")
    row["description"] = str(node.get("description") or "")
    for ref_field in ("scene_ref", "encounter_ref"):
        if node.get(ref_field):
            row[ref_field] = str(node[ref_field])
    if node.get("npc_refs"):
        row["npc_refs"] = [str(ref) for ref in node["npc_refs"]]
    if node.get("choice_mode") == "exclusive":
        row["choice_mode"] = "exclusive"
    if isinstance(node.get("gm_notes"), str) and node["gm_notes"].strip():
        row["gm_notes"] = node["gm_notes"]
    # R2-2：节点 source_refs 原样透传到 adventure.json（闭集已由 plan_check_v2 / graph_v2 校验）
    if node.get("source_refs"):
        row["source_refs"] = copy.deepcopy(node["source_refs"])
    row["transitions"] = [
        _transition_v2(item) for item in node.get("transitions") or [] if isinstance(item, dict)
    ]
    row["on_complete"] = [
        validate_outcome(item) for item in node.get("on_complete") or [] if isinstance(item, dict)
    ]
    # R3b-4：失败/关闭终态专属 outcome，不发奖、不执行完成转移。
    if node.get("on_close"):
        row["on_close"] = [
            validate_close_outcome(item) for item in node["on_close"] if isinstance(item, dict)
        ]
    return row


def graph_v2_from_plan(plan: Mapping[str, Any]) -> dict[str, Any]:
    """Project the ``adventure.json`` entity (Plan-only keys never appear)."""

    raw_adv = plan.get("adventure")
    adventure = dict(raw_adv) if isinstance(raw_adv, Mapping) else {}
    raw_module = plan.get("module")
    module = dict(raw_module) if isinstance(raw_module, Mapping) else {}
    plugin_id = str(module.get("plugin_id") or "")
    graph: dict[str, Any] = {
        "schema_version": 2,
        "kind": "adventure",
        "id": _chapter_dir_v2(plan),
        "source_ref": f"module:{plugin_id}",
        "automation_level": str(adventure.get("automation_level") or "guided"),
        "format": "diceframe:adventure-graph-v2",
        "name": str(adventure.get("name") or ""),
        "summary": str(adventure.get("summary") or ""),
        "chapters": [
            {"id": str(item.get("id")), "name": str(item.get("name") or "")}
            for item in adventure.get("chapters") or []
            if isinstance(item, dict)
        ],
        "nodes": [
            _node_v2(item) for item in adventure.get("nodes") or [] if isinstance(item, dict)
        ],
        "objectives": [
            {
                "id": str(item.get("id") or ""),
                "name": str(item.get("name") or ""),
                "visibility": str(item.get("visibility") or "public"),
                "node_ids": list(item.get("node_ids") or []),
            }
            for item in adventure.get("objectives") or []
            if isinstance(item, dict)
        ],
        "milestones": [
            {
                "id": str(item.get("id") or ""),
                "name": str(item.get("name") or ""),
                "visibility": str(item.get("visibility") or "public"),
                "node_ids": list(item.get("node_ids") or []),
            }
            for item in adventure.get("milestones") or []
            if isinstance(item, dict)
        ],
        "start_node_ids": list(adventure.get("start_node_ids") or []),
    }
    if adventure.get("estimated_minutes") is not None:
        graph["estimated_minutes"] = adventure["estimated_minutes"]
    if adventure.get("recommended_level"):
        graph["recommended_level"] = str(adventure["recommended_level"])
    raw_world = plan.get("world")
    world = dict(raw_world) if isinstance(raw_world, Mapping) else {}
    if world.get("world_id"):
        graph["recommended_world_id"] = str(world["world_id"])
    raw_seed = adventure.get("world_seed")
    seed = dict(raw_seed) if isinstance(raw_seed, Mapping) else {}
    graph["world_seed"] = {
        "entities": [dict(item) for item in seed.get("entities") or [] if isinstance(item, dict)],
        "relations": [dict(item) for item in seed.get("relations") or [] if isinstance(item, dict)],
        "facts": [
            {
                "key": str(fact.get("key") or ""),
                "value": fact.get("value"),
                "visibility": str(fact.get("visibility") or "gm"),
            }
            for fact in seed.get("facts") or []
            if isinstance(fact, dict)
        ],
        "processes": [dict(item) for item in seed.get("processes") or [] if isinstance(item, dict)],
    }
    return graph


__all__ = ["graph_v2_from_plan", "normalize_plan_v2", "source_library_has_content"]

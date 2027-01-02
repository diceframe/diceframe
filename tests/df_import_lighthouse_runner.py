"""Deterministic turn-script driver for the canonical ``lost_lighthouse`` sample.

The script lives in ``tests/df_import_lighthouse_fixture.py`` /
``tools/df_import/examples/lost_lighthouse/turn_script.json``.  Every action and
expectation here goes through real product code (progress mutations, gate
evaluation, scene projection, authenticated GM intents, reward proposals); this
module only translates script steps into those calls.  R3/R4/R5 tests reuse the
same script and driver instead of maintaining per-consumer fake story data.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from src.adventures.gates import gates_satisfied
from src.adventures.progress import mark_narration_presented, set_scene_anchor
from src.adventures.scene_projection import project_scene_sources
from src.engine.economy import pending_proposals
from src.engine.modules import adventure_runtime_state
from src.engine.world.read import world_facts

CompleteNode = Callable[[str, str], Awaitable[Mapping[str, Any]]]


def project_scene(
    instance: Any,
    graph: Mapping[str, Any],
    entities: Mapping[str, Any],
) -> dict[str, Any]:
    """Project source-backed scene context for the instance's current progress."""

    progress = adventure_runtime_state.progress(instance)
    return project_scene_sources(
        dict(graph), progress, dict(entities),
        gate_evaluator=lambda conditions: gates_satisfied(
            conditions, instance=instance, progress=progress,
        ),
    )


def pending_reward_total(instance: Any) -> int:
    """Sum of amounts of currently pending GM-approval reward proposals."""

    return sum(int(item.get("amount") or 0) for item in pending_proposals(instance))


def _refs(projection: Mapping[str, Any], bucket: str) -> list[str]:
    return [str(item.get("ref") or "") for item in projection["sources"][bucket]]


def assert_projection(actual: Mapping[str, Any], expected: Mapping[str, Any]) -> None:
    """Assert one projection expectation block (exact or inclusion semantics)."""

    known = {
        "scene_status", "current_scene_ref", "focused_node_ids",
        "present_resource_refs", "inline_refs", "inline_refs_include",
        "inline_refs_exclude", "resolution_refs", "excluded_refs_include",
        "presented_narration_refs_include", "reference_refs_include",
        "reference_refs_exclude", "reference_via_include",
        "reference_via_forbid",
    }
    unknown = set(expected) - known
    assert not unknown, f"unknown projection expectation keys: {sorted(unknown)}"

    if "scene_status" in expected:
        assert actual["scene_status"] == expected["scene_status"]
    if "current_scene_ref" in expected:
        scene = actual.get("current_scene") or {}
        assert scene.get("ref") == expected["current_scene_ref"]
    if "focused_node_ids" in expected:
        assert actual["focused_node_ids"] == expected["focused_node_ids"]
    if "present_resource_refs" in expected:
        assert [item["ref"] for item in actual["present_resources"]] == expected["present_resource_refs"]

    inline = _refs(actual, "inline")
    resolution = _refs(actual, "resolution")
    references = _refs(actual, "references")
    excluded = [
        str(item.get("ref") or "")
        for item in actual["applicability"]["excluded_by_run_state"]
    ]
    presented = [
        str(item.get("ref") or "")
        for item in actual["applicability"]["presented_narration"]
    ]
    if "inline_refs" in expected:
        assert sorted(set(inline)) == sorted(set(expected["inline_refs"])), inline
        assert len(inline) == len(set(inline)), f"duplicate inline refs: {inline}"
    if "inline_refs_include" in expected:
        assert set(expected["inline_refs_include"]) <= set(inline), inline
    if "inline_refs_exclude" in expected:
        assert not set(expected["inline_refs_exclude"]) & set(inline), inline
    if "resolution_refs" in expected:
        assert sorted(set(resolution)) == sorted(set(expected["resolution_refs"])), resolution
    if "excluded_refs_include" in expected:
        assert set(expected["excluded_refs_include"]) <= set(excluded), excluded
    if "presented_narration_refs_include" in expected:
        assert set(expected["presented_narration_refs_include"]) <= set(presented), presented
    if "reference_refs_include" in expected:
        assert set(expected["reference_refs_include"]) <= set(references), references
    if "reference_refs_exclude" in expected:
        assert not set(expected["reference_refs_exclude"]) & set(references), references
    reference_rows = {
        str(row.get("ref") or ""): row
        for row in actual["sources"]["references"]
    }
    for item in expected.get("reference_via_include") or []:
        row = reference_rows.get(str(item["ref"]))
        assert row is not None and str(item["via"]) in row["via"], (item, reference_rows)
    for forbidden in expected.get("reference_via_forbid") or []:
        leaked = [
            row for row in actual["sources"]["references"]
            if forbidden in (row.get("via") or [])
        ]
        assert not leaked, (forbidden, leaked)


def _assert_expectations(
    instance: Any,
    graph: Mapping[str, Any],
    entities: Mapping[str, Any],
    expect: Mapping[str, Any],
    *,
    step_id: str,
) -> None:
    progress = adventure_runtime_state.progress(instance)
    facts = world_facts(instance.world_state)
    if "completed_nodes" in expect:
        actual = sorted(progress.get("completed_nodes") or [])
        assert actual == sorted(expect["completed_nodes"]), (step_id, actual)
    if "active_nodes" in expect:
        actual = list(progress.get("active_nodes") or [])
        assert actual == list(expect["active_nodes"]), (step_id, actual)
    if "ending_node_id" in expect:
        assert progress.get("ending_node_id") == expect["ending_node_id"], (
            step_id, progress.get("ending_node_id"),
        )
    for key, value in (expect.get("facts") or {}).items():
        assert facts.get(key, {}).get("value") == value, (step_id, key)
    for key, visibility in (expect.get("fact_visibility") or {}).items():
        assert facts.get(key, {}).get("visibility") == visibility, (step_id, key)
    reveals = progress.get("reveals") or {}
    for handout in expect.get("reveals_handouts") or []:
        key = handout if str(handout).startswith("handout:") else f"handout:{handout}"
        assert key in reveals, (step_id, handout)
    if "reveals_facts" in expect:
        fact_reveals = sorted(
            str(key).partition(":")[2]
            for key in reveals if str(key).startswith("fact:")
        )
        assert fact_reveals == sorted(expect["reveals_facts"]), (step_id, fact_reveals)
    if "completed_objectives" in expect:
        assert sorted(progress.get("completed_objectives") or []) == sorted(
            expect["completed_objectives"]
        ), step_id
    if "completed_milestones" in expect:
        assert sorted(progress.get("completed_milestones") or []) == sorted(
            expect["completed_milestones"]
        ), step_id
    if "pending_reward_total" in expect:
        assert pending_reward_total(instance) == expect["pending_reward_total"], step_id
    if "projection" in expect:
        assert_projection(project_scene(instance, graph, entities), expect["projection"])


def _mutate_progress(instance: Any, mutate: Callable[[dict[str, Any]], None]) -> None:
    progress = dict(adventure_runtime_state.progress(instance))
    progress = {**progress}
    if isinstance(progress.get("narration_activations"), dict):
        progress["narration_activations"] = {
            key: dict(value) for key, value in progress["narration_activations"].items()
        }
    mutate(progress)
    adventure_runtime_state.replace_progress(instance, progress)


async def run_scenario(
    instance: Any,
    graph: Mapping[str, Any],
    entities: Mapping[str, Any],
    scenario: Mapping[str, Any],
    *,
    complete_node: CompleteNode,
) -> None:
    """Execute one turn-script scenario against a fresh game instance."""

    for step in scenario["steps"]:
        step_id = f"{scenario['id']}/{step['id']}"
        action = step["action"]
        kind = action["type"]
        if kind == "set_scene_anchor":
            _mutate_progress(
                instance,
                lambda progress: set_scene_anchor(progress, action["scene_ref"]),
            )
        elif kind == "mark_presented":
            _mutate_progress(
                instance,
                lambda progress: mark_narration_presented(progress, action["node_id"]),
            )
        elif kind == "expect_only":
            pass
        elif kind == "complete_node":
            result = await complete_node(
                str(action["node_id"]), str(action.get("choice_id") or ""),
            )
            if action.get("expect_error"):
                assert result.get("ok") is False, (step_id, result)
            else:
                assert result.get("ok") is True, (step_id, result)
        else:
            raise AssertionError(f"unknown turn-script action: {kind!r} ({step_id})")
        _assert_expectations(
            instance, graph, entities, step.get("expect") or {}, step_id=step_id,
        )


__all__ = [
    "CompleteNode",
    "assert_projection",
    "pending_reward_total",
    "project_scene",
    "run_scenario",
]

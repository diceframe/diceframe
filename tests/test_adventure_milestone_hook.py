"""Public adventure milestone hook contract (T08).

Rule-neutral checks only: listener wiring, newly-lit milestone filtering, and
transaction before-image rollback across progress/world/economy/scenes and the
ruleset_runtime state slot.  No concrete ruleset is imported here.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.adventures import AdventureResolver
from src.engine.game_instance import GameInstance
from src.engine.modules import adventure_runtime_state, economy_state, ruleset_runtime
from src.engine.world_state import world_facts
from src.webui.services import adventure_runtime
from src.webui.services.adventure_materialization import materialize_world_seed

PACKAGE_ID = "t08_hook_quest"
ADVENTURE_ID = "user:t08_hook_quest"
WORLD_ID = "portable-world"


def _graph() -> dict[str, Any]:
    return {
        "id": PACKAGE_ID,
        "format": "diceframe:adventure-graph-v2",
        "chapters": [{"id": "ch1", "name": "Chapter 1"}],
        "nodes": [
            {
                "id": "gate", "type": "scene", "chapter_id": "ch1",
                "transitions": [{"to": "hall"}],
                "on_complete": [
                    {"type": "world_op", "op": {"op": "set_fact", "key": "gate.open", "value": True}},
                    {"type": "progress_event", "kind": "milestone_reached", "id": "ms_gate"},
                ],
            },
            {
                "id": "hall", "type": "scene", "chapter_id": "ch1",
                "transitions": [{"to": "end"}],
                "on_complete": [
                    {"type": "progress_event", "kind": "milestone_reached", "id": "ms_gate"},
                ],
            },
            {
                "id": "end", "type": "ending", "chapter_id": "ch1",
                "transitions": [],
                "on_complete": [
                    {"type": "progress_event", "kind": "milestone_reached", "id": "ms_end"},
                ],
            },
        ],
        "objectives": [],
        "milestones": [
            {"id": "ms_gate", "name": "Gate milestone", "node_ids": ["gate", "hall"]},
            {"id": "ms_end", "name": "Ending milestone", "node_ids": ["end"]},
        ],
        "start_node_ids": ["gate"],
    }


def _install(tmp_path: Path) -> AdventureResolver:
    package = tmp_path / "adventures" / PACKAGE_ID
    files = {
        "manifest.json": {
            "schema_version": 1, "adventure_id": ADVENTURE_ID, "version": "1.0.0",
            "format": "diceframe:adventure-graph-v2", "world_policy": "portable",
            "recommended_world_id": WORLD_ID,
            "required_runtime": {"id": "core:generic-test", "minimum_version": 1},
            "default_locale": "en", "supported_locales": ["en"],
        },
        "adventure.json": {
            "schema_version": 1, "kind": "adventure", "id": PACKAGE_ID,
            "source_ref": "test:t08-hook", "automation_level": "deterministic",
            "recommended_world_id": WORLD_ID, **_graph(),
        },
        "locales/en/adventure.json": {
            "locale_schema_version": 1, "locale": "en",
            "target": {"kind": "adventure", "id": PACKAGE_ID},
            "fields": {"tutorial": {"name": "T08 Hook", "summary": "Hook test"}},
        },
    }
    for name, payload in files.items():
        target = package / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload), encoding="utf-8")
    return AdventureResolver.single_directory(tmp_path / "adventures", source_kind="user")


def _deps(resolver: AdventureResolver, **overrides: Any) -> adventure_runtime.AdventureRuntimeDependencies:
    values: dict[str, Any] = {
        "resolve_binding": lambda instance: resolver.resolve_binding(
            instance.adventure_binding, "en",
        ),
        "materialize_world_seed": materialize_world_seed,
    }
    values.update(overrides)
    return adventure_runtime.AdventureRuntimeDependencies(**values)


def _instance(resolver: AdventureResolver) -> GameInstance:
    instance = GameInstance(
        game_key=("test", "t08-hook", "bot"),
        world_id=WORLD_ID, rule_id="test_rule", language="en", gm_uid="gm",
    )
    binding = resolver.resolve_with_source(ADVENTURE_ID, "en").binding(WORLD_ID)
    assert instance.bind_adventure(binding) is True
    return instance


def test_hook_receives_init_and_only_newly_lit_milestones_including_ending(tmp_path: Path) -> None:
    resolver = _install(tmp_path)
    events: list[dict[str, Any]] = []
    deps = _deps(resolver, milestone_hook=lambda _instance: events.append)
    instance = _instance(resolver)

    initialized = adventure_runtime.initialize_adventure_run(deps, instance)
    assert initialized["ok"] is True
    adventure_runtime.complete_adventure_node(deps, instance, "gate")
    adventure_runtime.complete_adventure_node(deps, instance, "hall")
    adventure_runtime.complete_adventure_node(deps, instance, "end")

    assert events == [
        {"kind": "run_initialized"},
        {"kind": "milestones_reached", "milestone_ids": ["ms_gate"]},
        {"kind": "milestones_reached", "milestone_ids": ["ms_end"]},
    ]
    progress = adventure_runtime_state.progress(instance)
    assert progress["completed_milestones"] == ["ms_gate", "ms_end"]
    assert progress["ending_node_id"] == "end"


def test_hook_absent_or_returning_none_is_a_noop(tmp_path: Path) -> None:
    resolver = _install(tmp_path)
    for hook in (None, lambda _instance: None):
        deps = _deps(resolver, milestone_hook=hook)
        instance = _instance(resolver)
        adventure_runtime.initialize_adventure_run(deps, instance)
        result = adventure_runtime.complete_adventure_node(deps, instance, "gate")
        assert result["ok"] is True
        assert "ms_gate" in adventure_runtime_state.progress(instance)["completed_milestones"]


def test_completion_hook_failure_rolls_back_all_slots(tmp_path: Path) -> None:
    resolver = _install(tmp_path)
    before_state = {"advancement": {"authority": "ai_gm", "entitlements": {"p1": {"target_level": 2}}}}
    seen_before: dict[str, Any] = {}

    def hook(_instance: Any) -> Any:
        def listener(event: dict[str, Any]) -> None:
            if event["kind"] != "milestones_reached":
                return
            ruleset_runtime.state(_instance)["advancement"] = {
                "authority": "gm", "entitlements": {"p1": {"target_level": 5}},
            }
            economy_state.state(_instance).setdefault("proposals", []).append({"id": "tmp"})
            raise RuntimeError("hook settlement failed")
        return listener

    deps = _deps(resolver, milestone_hook=hook)
    instance = _instance(resolver)
    ruleset_runtime.replace_state(instance, json.loads(json.dumps(before_state)))
    adventure_runtime.initialize_adventure_run(_deps(resolver), instance)
    before_image = adventure_runtime.capture_completion_before_image(instance)
    seen_before.update(ruleset_runtime.read_state(instance))

    with pytest.raises(RuntimeError, match="hook settlement failed"):
        adventure_runtime.complete_adventure_node(deps, instance, "gate")

    progress = adventure_runtime_state.progress(instance)
    assert "gate" in progress["active_nodes"]
    assert progress["completed_milestones"] == []
    assert world_facts(instance.world_state).get("gate.open") is None
    assert economy_state.state(instance) == before_image["economy"]
    assert ruleset_runtime.read_state(instance) == seen_before


def test_init_hook_failure_restores_progress_and_ruleset_state(tmp_path: Path) -> None:
    resolver = _install(tmp_path)
    instance = _instance(resolver)
    ruleset_runtime.replace_state(instance, {"advancement": {"authority": "ai_gm"}})
    before_state = json.loads(json.dumps(ruleset_runtime.read_state(instance)))

    def hook(inst: Any) -> Any:
        def listener(event: dict[str, Any]) -> None:
            ruleset_runtime.state(inst)["advancement"]["authority"] = "gm"
            raise ValueError("init refused")
        return listener

    deps = _deps(resolver, milestone_hook=hook)
    with pytest.raises(ValueError, match="init refused"):
        adventure_runtime.initialize_adventure_run(deps, instance)

    assert adventure_runtime_state.progress(instance) == {}
    assert ruleset_runtime.read_state(instance) == before_state


def test_capture_and_restore_before_image_round_trips_ruleset_state() -> None:
    instance = GameInstance(
        game_key=("test", "t08-restore", "bot"),
        world_id=WORLD_ID, rule_id="test_rule", language="en", gm_uid="gm",
    )
    ruleset_runtime.replace_state(instance, {"advancement": {"entitlements": {"p1": {"target_level": 4}}}})
    before = adventure_runtime.capture_completion_before_image(instance)
    ruleset_runtime.state(instance)["advancement"]["entitlements"]["p1"]["target_level"] = 9

    adventure_runtime.restore_completion_before_image(instance, before)
    assert ruleset_runtime.read_state(instance) == {
        "advancement": {"entitlements": {"p1": {"target_level": 4}}},
    }

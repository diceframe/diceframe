"""R3b-4: free-action consequences and node failure/closure terminal state."""

from __future__ import annotations

import asyncio
import json
from copy import deepcopy
from pathlib import Path

import pytest

from src.adventures import AdventureResolver
from src.adventures.free_actions import FreeActionError, free_action_world_ops, normalize_free_action_facts
from src.adventures.graph_v2 import AdventureGraphV2Error, project_graph_v2, validate_graph_v2
from src.adventures.outcomes import OutcomeError
from src.adventures.progress import (
    CLOSED_NODES_KEY,
    NODE_CLOSURES_KEY,
    ProgressError,
    close_node,
    new_progress,
    node_closure_record,
    validate_closure_state,
)
from src.engine.game_instance import GameInstance
from src.engine.modules import adventure_runtime_state
from src.engine.world.read import world_facts
from src.engine.world_state import apply_world_ops
from src.webui.services import adventure_commands, adventure_runtime
from src.webui.services.adventure_materialization import materialize_world_seed

PACKAGE_ID = "r3b4_quest"
ADVENTURE_ID = "user:r3b4_quest"
WORLD_ID = "r3b4_world"


def _graph() -> dict:
    return {
        "id": PACKAGE_ID,
        "format": "diceframe:adventure-graph-v2",
        "chapters": [{"id": "ch1", "name": "第一章"}],
        "nodes": [
            {
                "id": "tavern", "type": "scene", "chapter_id": "ch1",
                "transitions": [{"to": "main_hall"}],
                "on_complete": [
                    {"type": "world_op", "op": {"op": "set_fact", "key": "complete_reward", "value": "SHOULD_NOT_RUN"}},
                    {"type": "item_reward", "ref": "item:gold", "quantity": 3},
                ],
                "on_close": [
                    {"type": "world_op", "op": {"op": "set_fact", "key": "tavern.closed", "value": True, "visibility": "gm"}},
                ],
            },
            {
                "id": "main_hall", "type": "scene", "chapter_id": "ch1",
                "transitions": [{"to": "ending"}],
            },
            {"id": "ending", "type": "ending", "chapter_id": "ch1", "transitions": []},
        ],
        "objectives": [{"id": "obj_tavern", "name": "酒馆", "node_ids": ["tavern"]}],
        "milestones": [],
        "start_node_ids": ["tavern"],
    }


def _install(tmp_path: Path, graph: dict) -> AdventureResolver:
    root = tmp_path / "adventures"
    package = root / PACKAGE_ID
    files = {
        "manifest.json": {
            "schema_version": 1, "adventure_id": ADVENTURE_ID, "version": "1.0.0",
            "format": "diceframe:adventure-graph-v2", "world_policy": "portable",
            "recommended_world_id": WORLD_ID,
            "required_runtime": {"id": "core:dnd2024", "minimum_version": 1},
            "default_locale": "zh-CN", "supported_locales": ["zh-CN"],
        },
        "adventure.json": {
            "schema_version": 1, "kind": "adventure", "id": PACKAGE_ID,
            "source_ref": "diceframe-test:r3b4", "recommended_world_id": WORLD_ID,
            "automation_level": "guided", **graph,
        },
        "locales/zh-CN/adventure.json": {
            "locale_schema_version": 1, "locale": "zh-CN",
            "target": {"kind": "adventure", "id": PACKAGE_ID},
            "fields": {"tutorial": {"name": "R3b4", "summary": "测试"}},
        },
    }
    for name, payload in files.items():
        target = package / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return AdventureResolver.single_directory(root, source_kind="user")


def _deps(resolver: AdventureResolver, **overrides: object) -> adventure_runtime.AdventureRuntimeDependencies:
    values: dict = {
        "resolve_binding": lambda instance: resolver.resolve_binding(instance.adventure_binding, "zh-CN"),
        "materialize_world_seed": materialize_world_seed,
        "queue_reward_intents": lambda inst, intents: [],
        "reward_converter": lambda inst: (lambda ref, source, recipient: {"ref": ref, "source": source, "recipient_uid": recipient}),
    }
    values.update(overrides)
    return adventure_runtime.AdventureRuntimeDependencies(**values)


def _instance(resolver: AdventureResolver) -> GameInstance:
    instance = GameInstance(
        game_key=("test", "r3b4", "bot"),
        world_id=WORLD_ID, rule_id="dnd2024_srd", language="zh-CN", gm_uid="gm",
    )
    binding = resolver.resolve_with_source(ADVENTURE_ID, "zh-CN").binding(WORLD_ID)
    assert instance.bind_adventure(binding) is True
    adventure_runtime.initialize_adventure_run(_deps(resolver), instance)
    return instance


def _command_deps(resolver: AdventureResolver, instance: GameInstance, *, close=None):
    async def _save(_inst):
        return None
    return adventure_commands.AdventureCommandDependencies(
        save=_save,
        complete=lambda inst, node_id, recipient_uid, actor_uid, choice_id="": (
            adventure_runtime.complete_adventure_node(_deps(resolver), inst, node_id)
        ),
        request_choice=lambda inst, node_id, choice_id, actor_uid: {"ok": True},
        close=close,
        admission=lambda: None,
        binding=lambda: asyncio.sleep(0, result=None),
        get_instance=lambda _key: instance,
    )


def test_on_close_schema_forbids_rewards_and_player_projection(tmp_path) -> None:
    graph = validate_graph_v2(_graph())
    assert graph["nodes"][0]["on_close"] == [{
        "type": "world_op",
        "op": {"op": "set_fact", "key": "tavern.closed", "value": True, "visibility": "gm"},
    }]
    assert "on_close" not in project_graph_v2(graph, viewer_is_gm=False)["nodes"][0]
    assert graph["nodes"][0]["on_close"] == project_graph_v2(graph, viewer_is_gm=True)["nodes"][0]["on_close"]

    bad = _graph()
    bad["nodes"][0]["on_close"] = [{"type": "item_reward", "ref": "item:gold"}]
    with pytest.raises(AdventureGraphV2Error, match="on_close does not allow"):
        validate_graph_v2(bad)
    with pytest.raises(OutcomeError, match="on_close does not allow"):
        from src.adventures.outcomes import validate_close_outcome
        validate_close_outcome({"type": "currency_reward", "amount": 10})


def test_progress_closure_state_is_separate_idempotent_and_old_save_safe(tmp_path) -> None:
    resolver = _install(tmp_path, _graph())
    graph = validate_graph_v2(_graph())
    instance = _instance(resolver)
    progress = adventure_runtime_state.progress(instance)
    assert CLOSED_NODES_KEY not in progress and NODE_CLOSURES_KEY not in progress
    validate_closure_state(progress)
    assert node_closure_record(progress, "tavern") is None

    result = close_node(
        progress, graph, "tavern", outcome="failed", reason="Keeper died",
        world_ops=[{"op": "set_fact", "key": "tavern.closed", "value": True}],
        round_number=3, recorded_at="2027-01-02T00:00:00Z",
    )
    assert result["ok"] is True and result["idempotent"] is False
    assert progress[CLOSED_NODES_KEY] == ["tavern"]
    assert progress["active_nodes"] == []
    assert "tavern" not in progress["completed_nodes"]
    assert "ending_node_id" not in progress
    assert progress["history"][-1] == {
        "kind": "node_closed", "id": "tavern", "outcome": "failed", "reason": "Keeper died",
    }
    record = node_closure_record(progress, "tavern")
    assert record and record["round"] == 3 and len(record["world_ops"]) == 1

    replay = close_node(progress, graph, "tavern", outcome="failed", reason="Keeper died")
    assert replay["idempotent"] is True
    assert len(progress[NODE_CLOSURES_KEY]) == 1
    with pytest.raises(ProgressError, match="different ruling"):
        close_node(progress, graph, "tavern", outcome="closed", reason="Keeper died")
    with pytest.raises(ProgressError, match="not active"):
        close_node(progress, graph, "main_hall", outcome="failed", reason="Other reason")
    completed_graph = validate_graph_v2({
        **_graph(), "start_node_ids": ["main_hall"],
    })
    completed_progress = new_progress(completed_graph)
    from src.adventures.progress import complete_node
    complete_node(completed_progress, completed_graph, "main_hall")
    with pytest.raises(ProgressError, match="completed node cannot be closed"):
        close_node(completed_progress, completed_graph, "main_hall", outcome="failed", reason="nope")

    corrupt = dict(progress)
    corrupt[CLOSED_NODES_KEY] = "tavern"
    with pytest.raises(ProgressError, match="closed_nodes"):
        validate_closure_state(corrupt)


def test_close_adventure_node_transaction_never_runs_on_complete_or_rewards(tmp_path) -> None:
    resolver = _install(tmp_path, _graph())
    instance = _instance(resolver)
    deps = _deps(resolver)

    result = adventure_runtime.close_adventure_node(
        deps, instance, "tavern", outcome="failed", reason="Keeper killed",
        resolution_ref="source_block:keeper_exposure_rule",
    )
    assert result["ok"] is True and result["idempotent"] is False
    assert result["outcome"] == "failed"
    assert result["world_ops"] == 1
    assert world_facts(instance.world_state).get("tavern.closed", {}).get("value") is True
    assert "complete_reward" not in world_facts(instance.world_state)
    progress = adventure_runtime_state.progress(instance)
    assert progress["completed_nodes"] == []
    assert progress["active_nodes"] == []
    assert progress[CLOSED_NODES_KEY] == ["tavern"]
    assert "reward_intents" not in result

    replay = adventure_runtime.close_adventure_node(
        deps, instance, "tavern", outcome="failed", reason="Keeper killed",
    )
    assert replay["idempotent"] is True
    assert len(progress[NODE_CLOSURES_KEY]) == 1
    assert world_revision_value(instance) == result["world_summary"]["revision"]

    # Failed world op inside on_close restores all before-images.
    bad_graph = _graph()
    bad_graph["nodes"][0]["on_close"] = [{
        "type": "world_op", "op": {"op": "set_entity_status", "id": "missing", "status": "dead"},
    }]
    bad_resolver = _install(tmp_path / "bad", bad_graph)
    bad_instance = _instance(bad_resolver)
    before = deepcopy(bad_instance.world_state)
    with pytest.raises(Exception):
        adventure_runtime.close_adventure_node(
            _deps(bad_resolver), bad_instance, "tavern",
            outcome="closed", reason="Invalid op",
        )
    assert bad_instance.world_state == before
    assert adventure_runtime_state.progress(bad_instance).get(CLOSED_NODES_KEY, []) == []


def world_revision_value(instance) -> int:
    from src.engine.world.read import world_revision
    return world_revision(instance.world_state)


def test_free_action_and_closure_commands_are_gm_only_and_auditable(tmp_path) -> None:
    resolver = _install(tmp_path, _graph())
    instance = _instance(resolver)
    deps = _command_deps(
        resolver, instance,
        close=lambda inst, node_id, outcome, reason, resolution_ref="": (
            adventure_runtime.close_adventure_node(
                _deps(resolver), inst, node_id,
                outcome=outcome, reason=reason, resolution_ref=resolution_ref,
            )
        ),
    )

    body = {"type": "adventure.free_action.apply", "facts": [
        {"key": "tavern.regular", "value": "Mira", "visibility": "public"},
    ]}
    denied = asyncio.run(adventure_commands.execute(deps, instance, body, "player1", is_gm=False))
    assert denied["ok"] is False and denied["code"] == "GM_ONLY"
    applied = asyncio.run(adventure_commands.execute(deps, instance, body, "gm", is_gm=True))
    assert applied["ok"] is True
    assert world_facts(instance.world_state)["tavern.regular"]["value"] == "Mira"
    assert adventure_runtime_state.progress(instance)["active_nodes"] == ["tavern"]

    # Round boundary: a fresh snapshot still sees the free-action fact.
    snapshot = adventure_runtime_state.progress_snapshot(instance)
    assert world_facts(instance.world_state)["tavern.regular"]["value"] == "Mira"
    assert snapshot["active_nodes"] == ["tavern"]

    # Alternative completion still works through the authoritative command.
    completed = asyncio.run(adventure_commands.execute(
        deps, instance, {"type": "adventure.node.complete", "node_id": "tavern"},
        "gm", is_gm=True,
    ))
    assert completed["ok"] is True
    assert world_facts(instance.world_state)["tavern.regular"]["value"] == "Mira"
    assert "complete_reward" in world_facts(instance.world_state)

    # New instance with critical fact but no explicit closure: active stays untouched.
    instance2 = _instance(resolver)
    deps2 = _command_deps(
        resolver, instance2,
        close=lambda inst, node_id, outcome, reason, resolution_ref="": (
            adventure_runtime.close_adventure_node(
                _deps(resolver), inst, node_id,
                outcome=outcome, reason=reason, resolution_ref=resolution_ref,
            )
        ),
    )
    apply_world_ops(instance2, [{"op": "set_fact", "key": "keeper.dead", "value": True}])
    assert adventure_runtime_state.progress(instance2)["active_nodes"] == ["tavern"]
    assert CLOSED_NODES_KEY not in adventure_runtime_state.progress(instance2)

    closed = asyncio.run(adventure_commands.execute(
        deps2, instance2,
        {"type": "adventure.node.close", "node_id": "tavern", "outcome": "failed",
         "reason": "Keeper died", "resolution_ref": "source_block:keeper_exposure_rule"},
        "gm", is_gm=True,
    ))
    assert closed["ok"] is True
    assert closed["result"]["adventure_node_closed"]["outcome"] == "failed"
    assert adventure_runtime_state.progress(instance2)["completed_nodes"] == []
    assert adventure_runtime_state.progress(instance2)["active_nodes"] == []
    assert world_facts(instance2.world_state).get("tavern.closed", {}).get("value") is True
    assert "complete_reward" not in world_facts(instance2.world_state)
    assert world_facts(instance2.world_state)["keeper.dead"]["value"] is True

    denied_close = asyncio.run(adventure_commands.execute(
        deps2, instance2,
        {"type": "adventure.node.close", "node_id": "main_hall", "outcome": "closed", "reason": "no"},
        "player1", is_gm=False,
    ))
    assert denied_close["ok"] is False and denied_close["code"] == "GM_ONLY"


def test_free_action_facts_are_bounded_and_fail_closed() -> None:
    assert free_action_world_ops([{"key": "tavern.tab", "value": 12, "visibility": "gm"}]) == [{
        "op": "set_fact", "key": "tavern.tab", "value": 12, "visibility": "gm",
    }]
    with pytest.raises(FreeActionError):
        normalize_free_action_facts([])
    with pytest.raises(FreeActionError):
        normalize_free_action_facts([{"key": "bad key!", "value": 1}])
    with pytest.raises(FreeActionError):
        normalize_free_action_facts([{"key": "a", "value": 1}, {"key": "a", "value": 2}])
    with pytest.raises(FreeActionError):
        normalize_free_action_facts([{"key": "a", "value": 1, "visibility": "secret"}])


@pytest.mark.parametrize("outcome", ["closed", "failed"])
def test_terminal_node_cannot_reopen_on_parallel_transition(outcome):
    from src.adventures.progress import complete_node, new_progress, ProgressError

    graph = _graph()
    graph["start_node_ids"] = ["tavern", "main_hall"]
    state = new_progress(graph)
    close_node(state, graph, "main_hall", outcome=outcome, reason="unavailable")
    assert complete_node(state, graph, "tavern") == []
    assert not state["active_nodes"]
    with pytest.raises(ProgressError):
        complete_node(state, graph, "main_hall")
    state["active_nodes"] = ["main_hall"]
    with pytest.raises(ProgressError):
        validate_closure_state(state)

"""Graph, gate-discrimination and progress-simulation checks for df-import doctor."""

from __future__ import annotations

import copy
import json
from collections import deque
from types import SimpleNamespace
from typing import Any

from src.adventures.gates import gates_satisfied, validate_gates
from src.adventures.graph_v2 import (
    ENDING_NODE_TYPE,
    reachable_nodes,
)
from src.adventures.materialization import MAX_OPS_PER_BATCH, world_seed_ops
from src.adventures.outcomes import outcomes_to_intents
from src.adventures.progress import (
    complete_milestone,
    complete_node,
    complete_objective,
    ending_node_id,
    new_progress,
)
from src.engine.world.read import world_facts
from src.engine.world_state import apply_ops_to_state, fresh_world_state


from tools.df_import.doctor_common import (
    _add,
    _is_gm_reference,
    _is_terminal,
    _node_index,
    _node_map,
)


MAX_SIM_STATES = 4096


def _different_value(value: Any) -> Any:
    if isinstance(value, bool):
        return not value
    if isinstance(value, str):
        return value + "__unmet__"
    if isinstance(value, (int, float)):
        return value + 1
    if value is None:
        return "__unmet__"
    return {"__unmet__": True}


def _gate_fixture(
    gates: list[dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """Build one world state + progress that satisfies every gate (AND)."""

    progress: dict[str, Any] = {
        "active_nodes": [],
        "completed_nodes": [],
        "completed_objectives": [],
        "completed_milestones": [],
        "history": [],
    }
    state = fresh_world_state()
    for gate in gates:
        gate_type = str(gate.get("type") or "")
        expected = gate.get("value")
        if gate_type == "world.fact_equals":
            key = str(gate.get("key") or "")
            existing = state["facts"].get(key)
            if existing is not None and existing.get("value") != expected:
                return state, progress, f"contradictory values required for fact {key!r}"
            state["facts"][key] = {"value": expected, "visibility": "public"}
        elif gate_type == "world.entity_status":
            state["entities"][str(gate.get("id") or "")] = {"status": expected, "visibility": "public"}
        elif gate_type == "world.relation_status":
            state["relations"][str(gate.get("id") or "")] = {"status": expected, "visibility": "public"}
        elif gate_type == "world.process_status":
            state["processes"][str(gate.get("id") or "")] = {"status": expected, "visibility": "public"}
        elif gate_type == "adventure.milestone":
            milestone_id = str(gate.get("id") or "")
            if milestone_id not in progress["completed_milestones"]:
                progress["completed_milestones"].append(milestone_id)
        elif gate_type == "adventure.objective_status":
            objective_id = str(gate.get("id") or "")
            status = str(expected or "")
            if status == "completed":
                if objective_id not in progress["completed_objectives"]:
                    progress["completed_objectives"].append(objective_id)
            elif status == "active":
                if objective_id in progress["completed_objectives"]:
                    return state, progress, f"objective {objective_id!r} is required to be both active and completed"
            else:
                return state, progress, f"objective_status value {expected!r} is not completed/active"
        elif gate_type == "affection.score":
            return state, progress, "affection.score gates cannot be exercised offline"
    return state, progress, ""


def _check_gate_discrimination(
    gates: list[dict[str, Any]],
    base_path: str,
    issues: list[dict[str, str]],
) -> bool:
    state, progress, problem = _gate_fixture(gates)
    if problem:
        _add(
            issues,
            "gate_not_discriminating",
            "blocker",
            base_path,
            f"conditions cannot be satisfied: {problem}",
            expected="a state where every condition holds",
            actual=problem,
            fix="use world.fact_equals on a fact set by on_complete.world_op",
        )
        return False

    def _all_true(gate_type: str, gate_id: str, expected: Any) -> bool:
        return True

    good_instance = SimpleNamespace(world_state=state)
    if not gates_satisfied(
        gates, instance=good_instance, progress=progress, rules_evaluator=_all_true,
    ):
        _add(
            issues,
            "gate_not_discriminating",
            "blocker",
            base_path,
            "conditions cannot all be satisfied together",
            expected="satisfied when every gate holds",
            actual="satisfied=False",
            fix="remove the contradicting condition",
        )
        return False

    ok = True
    for index, gate in enumerate(gates):
        gate_type = str(gate.get("type") or "")
        expected = gate.get("value")
        bad_state = copy.deepcopy(state)
        bad_progress = copy.deepcopy(progress)
        if gate_type == "world.fact_equals":
            key = str(gate.get("key") or "")
            bad_state["facts"][key] = {"value": _different_value(expected), "visibility": "public"}
        elif gate_type == "world.entity_status":
            record = dict(bad_state["entities"].get(str(gate.get("id") or "")) or {})
            record["status"] = _different_value(expected)
            bad_state["entities"][str(gate.get("id") or "")] = record
        elif gate_type == "world.relation_status":
            record = dict(bad_state["relations"].get(str(gate.get("id") or "")) or {})
            record["status"] = _different_value(expected)
            bad_state["relations"][str(gate.get("id") or "")] = record
        elif gate_type == "world.process_status":
            record = dict(bad_state["processes"].get(str(gate.get("id") or "")) or {})
            record["status"] = _different_value(expected)
            bad_state["processes"][str(gate.get("id") or "")] = record
        elif gate_type == "adventure.milestone":
            milestone_id = str(gate.get("id") or "")
            bad_progress["completed_milestones"] = [
                item for item in bad_progress["completed_milestones"] if item != milestone_id
            ]
        elif gate_type == "adventure.objective_status":
            objective_id = str(gate.get("id") or "")
            status = str(expected or "")
            if status == "completed":
                bad_progress["completed_objectives"] = [
                    item for item in bad_progress["completed_objectives"] if item != objective_id
                ]
            else:
                bad_progress["completed_objectives"].append(objective_id)
        signature = (gate_type, str(gate.get("id") or gate.get("key") or ""), expected)

        def _bad_evaluator(
            candidate_type: str,
            candidate_id: str,
            candidate_value: Any,
            *,
            _signature: tuple[str, str, Any] = signature,
        ) -> bool:
            if (
                candidate_type == _signature[0]
                and candidate_id == _signature[1]
                and candidate_value == _signature[2]
            ):
                return False
            return True

        bad_instance = SimpleNamespace(world_state=bad_state)
        if gates_satisfied(
            gates, instance=bad_instance, progress=bad_progress, rules_evaluator=_bad_evaluator,
        ):
            ok = False
            _add(
                issues,
                "gate_not_discriminating",
                "blocker",
                f"{base_path}[{index}]",
                "gate still passes when its own condition is inverted",
                expected="blocked when this condition is not met",
                actual="satisfied",
                fix="use a condition the engine actually evaluates (world.fact_equals / adventure.milestone / adventure.objective_status)",
            )
    return ok


def _check_transition_gates(graph: dict[str, Any], issues: list[dict[str, str]]) -> bool:
    ok = True
    for node_index, node in enumerate(graph.get("nodes") or []):
        for transition_index, transition in enumerate(node.get("transitions") or []):
            conditions = transition.get("conditions") or []
            if not conditions:
                continue
            path = f"adventure.nodes[{node_index}].transitions[{transition_index}].conditions"
            try:
                gates = validate_gates(conditions, label=path)
            except Exception as exc:  # noqa: BLE001 - gate validation errors fail closed
                ok = False
                _add(
                    issues,
                    "gate_not_discriminating",
                    "blocker",
                    path,
                    f"gate is invalid: {exc}",
                    expected="supported structured gate",
                    actual=str(exc),
                    fix="use world.fact_equals or another supported gate type",
                )
                continue
            if not _check_gate_discrimination(gates, path, issues):
                ok = False
    return ok


def _initial_world_state(bundle: Any) -> dict[str, Any]:
    state = fresh_world_state()
    ops = world_seed_ops(bundle)
    for start in range(0, len(ops), MAX_OPS_PER_BATCH):
        state, _summary = apply_ops_to_state(state, ops[start:start + MAX_OPS_PER_BATCH])
    return state


def _branches(node: dict[str, Any]) -> list[dict[str, str]]:
    transitions = node.get("transitions") or []
    if node.get("choice_mode") == "exclusive" and transitions:
        return [{"choice_id": str(item.get("choice_id") or "")} for item in transitions]
    return [{"choice_id": ""}]


def _state_key(state: dict[str, Any]) -> str:
    progress = state["progress"]
    facts = world_facts(state["world_state"])
    fact_values = {str(key): value.get("value") for key, value in facts.items()}
    return json.dumps({
        "active": sorted(progress.get("active_nodes") or []),
        "completed": sorted(progress.get("completed_nodes") or []),
        "objectives": sorted(progress.get("completed_objectives") or []),
        "milestones": sorted(progress.get("completed_milestones") or []),
        "ending": ending_node_id(progress),
        "facts": fact_values,
    }, ensure_ascii=False, sort_keys=True, default=str)


def _complete_state(
    current: dict[str, Any],
    graph: dict[str, Any],
    nodes: dict[str, dict[str, Any]],
    node_id: str,
    choice_id: str,
) -> tuple[dict[str, Any] | None, str]:
    progress = copy.deepcopy(current["progress"])
    world_state = copy.deepcopy(current["world_state"])
    node = nodes[node_id]
    instance = SimpleNamespace(world_state=world_state)
    try:
        intents = outcomes_to_intents(
            node.get("on_complete") or [],
            reward_converter=lambda ref, source, recipient: {
                "ref": ref, "source": source, "recipient": recipient,
            },
            default_source="doctor",
            recipient_uid="",
        )
    except Exception as exc:  # noqa: BLE001 - invalid outcomes fail the simulation
        return None, f"{node_id}: invalid on_complete: {exc}"
    ops = list(intents.get("world_ops") or [])
    try:
        for start in range(0, len(ops), MAX_OPS_PER_BATCH):
            instance.world_state, _summary = apply_ops_to_state(
                instance.world_state, ops[start:start + MAX_OPS_PER_BATCH],
            )
    except Exception as exc:  # noqa: BLE001 - rejected world ops fail the simulation
        return None, f"{node_id}: world_op rejected: {exc}"
    try:
        complete_node(
            progress, graph, node_id,
            instance=instance,
            choice_id=choice_id if node.get("choice_mode") == "exclusive" else "",
        )
    except Exception as exc:  # noqa: BLE001 - ProgressError & friends fail closed
        return None, f"{node_id}: complete_node failed: {exc}"
    for event in intents.get("progress_events") or []:
        kind = str(event.get("kind") or "")
        target = str(event.get("id") or "")
        try:
            if kind == "objective_completed":
                complete_objective(progress, target, graph=graph)
            elif kind == "milestone_reached":
                complete_milestone(progress, target, graph=graph)
        except Exception as exc:  # noqa: BLE001
            return None, f"{node_id}: progress event failed: {exc}"
    return {"progress": progress, "world_state": instance.world_state}, ""


def _simulate(graph: dict[str, Any], initial_state: dict[str, Any]) -> dict[str, Any]:
    nodes = _node_map(graph)
    references = {nid for nid, node in nodes.items() if _is_gm_reference(node)}
    start = {"progress": new_progress(graph), "world_state": copy.deepcopy(initial_state)}
    failures: list[str] = []
    reached_terminals: set[str] = set()
    residual_at_terminal: dict[str, list[str]] = {}
    seen = {_state_key(start)}
    states = [start]
    queue: deque[dict[str, Any]] = deque([start])
    truncated = False
    while queue:
        if len(states) >= MAX_SIM_STATES:
            truncated = True
            break
        current = queue.popleft()
        active = [str(item) for item in (current["progress"].get("active_nodes") or [])]
        candidates = [nid for nid in active if nid in nodes and nid not in references]
        if not candidates:
            continue
        for node_id in candidates:
            node = nodes[node_id]
            for branch in _branches(node):
                nxt, failure = _complete_state(current, graph, nodes, node_id, branch["choice_id"])
                if failure:
                    failures.append(failure)
                    continue
                assert nxt is not None
                if _is_terminal(node):
                    reached_terminals.add(node_id)
                    residual = sorted(
                        item for item in (nxt["progress"].get("active_nodes") or [])
                        if item in nodes and item not in references
                    )
                    if residual and node_id not in residual_at_terminal:
                        residual_at_terminal[node_id] = residual
                key = _state_key(nxt)
                if key in seen:
                    continue
                seen.add(key)
                states.append(nxt)
                queue.append(nxt)
    return {
        "states": states,
        "terminal_reached": reached_terminals,
        "residual_at_terminal": residual_at_terminal,
        "failures": failures,
        "truncated": truncated,
    }


def _forced_encounter(graph: dict[str, Any]) -> str:
    nodes = _node_map(graph)
    for start_id in graph.get("start_node_ids") or []:
        node = nodes.get(str(start_id))
        if node is None or node.get("visibility", "public") == "gm":
            continue
        transitions = node.get("transitions") or []
        if len(transitions) != 1:
            continue
        transition = transitions[0]
        if transition.get("conditions"):
            continue
        target = nodes.get(str(transition.get("to") or ""))
        if target is not None and target.get("type") == "encounter":
            return str(target.get("id") or "")
    return ""


def _reachable_without(graph: dict[str, Any], start_ids: list[str], blocked: str) -> set[str]:
    nodes = _node_map(graph)
    seen: set[str] = set()
    stack = [start_id for start_id in start_ids if start_id != blocked and start_id in nodes]
    while stack:
        node_id = stack.pop()
        if node_id in seen:
            continue
        seen.add(node_id)
        for transition in nodes[node_id].get("transitions") or []:
            target = str(transition.get("to") or "")
            if target and target != blocked and target not in seen and target in nodes:
                stack.append(target)
    return seen


def _check_forced_entry(
    graph: dict[str, Any],
    plan: dict[str, Any],
    issues: list[dict[str, str]],
) -> bool:
    policy = (plan.get("module") or {}).get("source_policy") or {}
    if not policy.get("forced_opening"):
        return True
    nodes = _node_map(graph)
    forced = _forced_encounter(graph)
    if not forced:
        _add(
            issues,
            "forced_entry_bypassable",
            "blocker",
            "adventure.start_node_ids",
            "forced_opening is true but no public start node leads unconditionally to an encounter node",
            expected="the opening public node has one unconditional transition into an encounter node",
            actual="no forced entry found",
            fix="point the opening node's only transition at the forced encounter, or set source_policy.forced_opening=false and record the decision",
        )
        return False
    start_public = [
        str(item) for item in (graph.get("start_node_ids") or [])
        if item in nodes and nodes[str(item)].get("visibility", "public") != "gm"
    ]
    reachable = _reachable_without(graph, start_public, forced)
    bypass = sorted(
        node_id for node_id in reachable
        if node_id != forced
        and node_id not in start_public
        and nodes.get(node_id, {}).get("visibility", "public") != "gm"
        and nodes.get(node_id, {}).get("type") != "reference"
    )
    if bypass:
        _add(
            issues,
            "forced_entry_bypassable",
            "blocker",
            f"adventure.nodes[{_node_index(graph, bypass[0])}].transitions",
            f"nodes are reachable without passing through the forced encounter {forced}",
            expected=f"every public path starts with {forced}",
            actual="reachable without it: " + ", ".join(bypass),
            fix=f"remove transitions that bypass {forced} or mark the side scenes only reachable after it",
        )
        return False
    return True


def _check_graph_structure(
    graph: dict[str, Any],
    plan: dict[str, Any],
    simulation: dict[str, Any],
    issues: list[dict[str, str]],
) -> dict[str, bool]:
    nodes = _node_map(graph)
    checks: dict[str, bool] = {}
    verification = plan.get("verification") or {}
    policy = (plan.get("module") or {}).get("source_policy") or {}
    expected_terminals = [str(item) for item in verification.get("expected_terminal_nodes") or []]

    # reachability
    reachable = reachable_nodes(graph, list(graph.get("start_node_ids") or []))
    unreachable = [
        str(node.get("id")) for node in graph.get("nodes") or []
        if str(node.get("id")) not in reachable
    ]
    reach_ok = not unreachable
    for node_id in unreachable:
        _add(
            issues,
            "node_unreachable",
            "blocker",
            f"adventure.nodes[{_node_index(graph, node_id)}]",
            f"node {node_id} is not reachable from start_node_ids",
            expected="reachable from a start node",
            actual="unreachable",
            fix="connect it with a transition from a reachable node or remove it",
        )
    checks["graph_reachability"] = reach_ok

    # endings
    ending_nodes = [
        str(node.get("id")) for node in graph.get("nodes") or []
        if node.get("type") == ENDING_NODE_TYPE
    ]
    ending_ok = True
    if not policy.get("invent_endings", False) and ending_nodes:
        ending_ok = False
        for node_id in ending_nodes:
            _add(
                issues,
                "ending_unexpected",
                "blocker",
                f"adventure.nodes[{_node_index(graph, node_id)}].type",
                f"ending node {node_id} exists although invent_endings=false",
                expected="no ending node; close with a terminal scene",
                actual=f"ending node {node_id}",
                fix="change the node type to scene and close it with no transitions",
            )
    if verification.get("expected_ending") and not ending_nodes:
        ending_ok = False
        _add(
            issues,
            "terminal_missing",
            "blocker",
            "verification.expected_ending",
            "expected_ending is true but the graph has no ending node",
            expected="an ending node",
            actual="none",
            fix="set verification.expected_ending=false or add the ending node",
        )
    checks["ending"] = ending_ok

    # dead ends & declared terminals
    dead_ok = True
    for index, node in enumerate(graph.get("nodes") or []):
        node_id = str(node.get("id") or "")
        if _is_gm_reference(node) or node.get("transitions"):
            continue
        if node.get("type") == ENDING_NODE_TYPE:
            continue
        if node.get("optional", False):
            continue
        if node_id in expected_terminals:
            continue
        dead_ok = False
        _add(
            issues,
            "dead_end",
            "blocker",
            f"adventure.nodes[{index}]",
            f"node {node_id} has no transitions and is not a declared terminal",
            expected="a transition, optional=true, or listing in verification.expected_terminal_nodes",
            actual="no transitions",
            fix=f"add a transition, mark the node optional, or add {node_id} to verification.expected_terminal_nodes",
        )
    for index, node_id in enumerate(expected_terminals):
        node = nodes.get(node_id)
        if node is None:
            dead_ok = False
            _add(
                issues,
                "terminal_missing",
                "blocker",
                f"verification.expected_terminal_nodes[{index}]",
                f"declared terminal {node_id} does not exist",
                expected="an existing node id",
                actual=node_id,
                fix="remove it from expected_terminal_nodes or add the node",
            )
        elif node.get("transitions"):
            dead_ok = False
            _add(
                issues,
                "dead_end",
                "blocker",
                f"verification.expected_terminal_nodes[{index}]",
                f"declared terminal {node_id} still has outgoing transitions",
                expected="no transitions",
                actual=f"{len(node.get('transitions') or [])} transition(s)",
                fix="remove the transitions or remove it from expected_terminal_nodes",
            )
    checks["graph_dead_end"] = dead_ok

    # terminals exist & reachable
    terminal_ids = [
        str(node.get("id")) for node in graph.get("nodes") or []
        if _is_terminal(node) and not node.get("optional", False)
    ]
    reachable_terminals = [node_id for node_id in terminal_ids if node_id in reachable]
    declared_ok = bool(reachable_terminals) or bool(ending_nodes)
    if not declared_ok:
        _add(
            issues,
            "terminal_missing",
            "blocker",
            "verification.expected_terminal_nodes",
            "graph has no reachable terminal node",
            expected="at least one non-optional node without transitions (or an ending)",
            actual="none",
            fix="declare the closing node in verification.expected_terminal_nodes and leave it without transitions",
        )
    checks["terminal"] = declared_ok

    # progress simulation
    sim_ok = True
    if simulation.get("truncated"):
        sim_ok = False
        _add(
            issues,
            "chapter_progress_sim_failed",
            "blocker",
            "adventure.nodes",
            f"progress simulation exceeded {MAX_SIM_STATES} states",
            expected="a bounded, fully explored progress graph",
            actual=f">{MAX_SIM_STATES} states",
            fix="reduce parallel branches or make optional side scenes mutually exclusive",
        )
    for failure in simulation.get("failures") or []:
        sim_ok = False
        _add(
            issues,
            "chapter_progress_sim_failed",
            "blocker",
            "adventure.nodes",
            f"progress simulation failed: {failure}",
            expected="every active node can be completed through product progress functions",
            actual=failure,
            fix="fix the node's on_complete outcomes or transitions",
        )
    expected_missing = sorted(
        node_id for node_id in expected_terminals
        if node_id in nodes and node_id not in (simulation.get("terminal_reached") or set())
    )
    if expected_missing:
        sim_ok = False
        _add(
            issues,
            "chapter_progress_sim_failed",
            "blocker",
            "verification.expected_terminal_nodes",
            "declared terminals are not reached by the pure-logic simulation",
            expected="every expected terminal node is reachable",
            actual="not reached: " + ", ".join(expected_missing),
            fix="check the gates on the path to those terminals (remember gates on a node's transitions are evaluated before that node's progress events)",
        )
    checks["chapter_progress"] = sim_ok

    # residual active nodes at terminal (known semantics; warning only)
    for terminal_id, residual in sorted((simulation.get("residual_at_terminal") or {}).items()):
        if terminal_id not in expected_terminals:
            continue
        _add(
            issues,
            "terminal_residual_active",
            "warning",
            f"adventure.nodes[{_node_index(graph, terminal_id)}]",
            f"nodes are still active after terminal {terminal_id} is reached",
            expected="optional side scenes may remain open",
            actual=", ".join(sorted(residual)),
            fix="expected for parallel optional branches; recorded only",
        )

    return checks

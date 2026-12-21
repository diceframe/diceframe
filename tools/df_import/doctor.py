"""Doctor: the single deterministic delivery gate for an imported module.

The doctor inspects the *built* plugin directory and the plan it came from.
Every rule check goes through product code (bundle loader, graph validator,
progress / gate / outcome functions, scene-context projection, runtime catalog
and preset resolution, and the real assembly + combat smoke); nothing is
re-implemented here.  The only bespoke part is the pure-logic progress
simulation that walks the graph with product ``complete_node`` and records
what the player/GM projections look like along the way.

Output shape (``doctor_report.json``)::

    {"ok": bool, "issues": [...], "checks": {id: bool},
     "plan_digest": "sha256:...", "package_digest": "sha256:...",
     "smoke": {...}}
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from scripts.validate_content_module import validate_module
from src.adventures.bundle import AdventureBundleError, AdventureBundleLoader
from src.adventures.gates import gates_satisfied, validate_gates
from src.adventures.graph_v2 import (
    ENDING_NODE_TYPE,
    AdventureGraphV2Error,
    project_graph_v2,
    reachable_nodes,
    validate_graph_v2,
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
from src.adventures.scene_context import format_scene_context, project_scene_objectives
from src.engine.world.read import world_facts
from src.engine.world_state import apply_ops_to_state, fresh_world_state
from src.rulesets.dnd2024.combat.preset_enemies import resolve_preset_enemies
from src.rulesets.dnd2024.content.catalog import (
    CatalogLoadError,
    DndContentCatalog,
    load_catalog_dir,
)

from tools.df_import.build import CATALOG_DIR
from tools.df_import.plan import (
    DEGRADATION_WHERE,
    blocker_issues,
    check_plan,
    issue,
    normalize_plan,
    plan_digest,
    require_valid_plan,
)
from tools.df_import.report import scan_report_payload
from tools.df_import.smoke import run_smoke

DOCTOR_SCHEMA_VERSION = 1

MAX_SIM_STATES = 4096
DESCRIPTION_MAX_CHARS = 4096
DESCRIPTION_WARN_CHARS = 700
SCENE_CONTEXT_MAX_CHARS = 4096
SCENE_CONTEXT_WARN_RATIO = 0.9
MAX_SCENE_CONTEXT_PROBE = 65536

_SMOKE_COMBAT_OK = ("ended", "victory", "defeat")


# ---- small helpers ---------------------------------------------------------


def package_digest(build_dir: str | Path) -> str:
    """Stable sha256 over a built plugin directory (relative path + content)."""

    root = Path(build_dir)
    if not root.is_dir():
        return ""
    digest = hashlib.sha256()
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        relative = path.relative_to(root).as_posix()
        file_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(file_hash.encode("ascii"))
        digest.update(b"\n")
    return "sha256:" + digest.hexdigest()


def _add(
    issues: list[dict[str, str]],
    code: str,
    severity: str,
    path: str,
    message: str,
    *,
    expected: str = "",
    actual: str = "",
    fix: str = "",
) -> None:
    issues.append(issue(code, severity, path, message, expected=expected, actual=actual, fix=fix))


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _contains_key(value: Any, key: str) -> bool:
    if isinstance(value, dict):
        if key in value:
            return True
        return any(_contains_key(item, key) for item in value.values())
    if isinstance(value, list):
        return any(_contains_key(item, key) for item in value)
    return False


def _chapter_dir(plan: dict[str, Any]) -> str:
    module = plan.get("module") or {}
    explicit = str(module.get("chapter_dir") or "").strip()
    if explicit:
        return explicit
    chapters = (plan.get("adventure") or {}).get("chapters") or []
    if chapters and isinstance(chapters[0], dict) and chapters[0].get("id"):
        return str(chapters[0]["id"])
    return "chapter"


def _node_map(graph: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(node.get("id") or ""): node
        for node in graph.get("nodes") or []
        if isinstance(node, dict)
    }


def _node_index(graph: dict[str, Any], node_id: str) -> int:
    for index, node in enumerate(graph.get("nodes") or []):
        if isinstance(node, dict) and str(node.get("id") or "") == node_id:
            return index
    return -1


def _is_gm_reference(node: dict[str, Any]) -> bool:
    return node.get("type") == "reference" and node.get("visibility", "public") == "gm"


def _is_terminal(node: dict[str, Any]) -> bool:
    return not (node.get("transitions") or []) and node.get("type") != "reference"


# ---- gate discrimination ---------------------------------------------------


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


# ---- progress simulation ---------------------------------------------------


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


# ---- graph checks ----------------------------------------------------------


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


# ---- visibility & budgets --------------------------------------------------


def _gm_tokens(plan: dict[str, Any]) -> list[str]:
    tokens: list[str] = []

    def add(value: Any, minimum: int) -> None:
        text = str(value or "").strip()
        if len(text) >= minimum and text not in tokens:
            tokens.append(text)

    adventure = plan.get("adventure") or {}
    for node in adventure.get("nodes") or []:
        if not isinstance(node, dict) or node.get("visibility", "public") != "gm":
            continue
        add(node.get("id"), 3)
        add(node.get("name"), 3)
        add(node.get("description"), 8)
    book = ((plan.get("world") or {}).get("book") or {})
    for entry in book.get("entries") or []:
        if not isinstance(entry, dict) or entry.get("visibility", "gm") != "gm":
            continue
        add(entry.get("id"), 3)
        add(entry.get("name"), 3)
        add(entry.get("content"), 12)
    for fact in ((adventure.get("world_seed") or {}).get("facts") or []):
        if isinstance(fact, dict) and fact.get("visibility", "gm") == "gm":
            add(fact.get("key"), 3)
    return tokens


def _check_visibility(
    graph: dict[str, Any],
    plan: dict[str, Any],
    states: list[dict[str, Any]],
    issues: list[dict[str, str]],
) -> tuple[bool, bool]:
    nodes = _node_map(graph)
    tokens = _gm_tokens(plan)
    player_ok = True
    reported_tokens: set[str] = set()

    player_graph = project_graph_v2(graph, viewer_is_gm=False)
    leaked_ids = sorted(
        str(node.get("id"))
        for node in player_graph.get("nodes") or []
        if nodes.get(str(node.get("id")), {}).get("visibility", "public") == "gm"
    )
    for node_id in leaked_ids:
        player_ok = False
        _add(
            issues,
            "player_projection_leak",
            "blocker",
            f"adventure.nodes[{_node_index(graph, node_id)}].visibility",
            f"GM node {node_id} appears in the player graph projection",
            expected="player projection contains public nodes only",
            actual=f"leaked: {node_id}",
            fix="mark the node visibility=gm without public references, or make it public",
        )

    def flag(key: str, message: str, expected: str, actual: str, fix: str) -> None:
        nonlocal player_ok
        player_ok = False
        if key in reported_tokens:
            return
        reported_tokens.add(key)
        _add(issues, "player_projection_leak", "blocker", "scene_context.player", message,
             expected=expected, actual=actual, fix=fix)

    for state in states:
        view = project_scene_objectives(graph, state["progress"], viewer_is_gm=False)
        if not view:
            continue
        for record in view.get("current_nodes") or []:
            extra = set(record) - {"name", "description"}
            if extra:
                flag(f"keys:{','.join(sorted(extra))}", "player scene view carries non-public node fields",
                     "keys subset of ['description', 'name']", str(sorted(extra)),
                     "never expose ids/transitions/refs in the player view")
        for record in view.get("objectives") or []:
            extra = set(record) - {"name", "status"}
            if extra:
                flag(f"keys:{','.join(sorted(extra))}", "player scene view carries non-public objective fields",
                     "keys subset of ['name', 'status']", str(sorted(extra)),
                     "never expose objective ids in the player view")
        ending = view.get("ending")
        if isinstance(ending, dict):
            extra = set(ending) - {"name", "description"}
            if extra:
                flag(f"keys:{','.join(sorted(extra))}", "player scene view carries non-public ending fields",
                     "keys subset of ['description', 'name']", str(sorted(extra)),
                     "never expose ending ids in the player view")
        haystack = json.dumps(view, ensure_ascii=False).casefold()
        for token in tokens:
            if token.casefold() in haystack:
                flag(f"token:{token}", "player scene view repeats a GM-only string",
                     "no GM node/book/fact text in the player view",
                     "a GM-only string is present",
                     "remove GM-only text from public nodes or mark the source visibility=gm")

    gm_ok = True
    declared_refs = [
        str(node.get("id")) for node in graph.get("nodes") or []
        if _is_gm_reference(node)
    ]
    if declared_refs:
        start_ids = {str(item) for item in (graph.get("start_node_ids") or [])}
        opening = project_scene_objectives(graph, new_progress(graph), viewer_is_gm=True)
        visible_ids = {
            str(item.get("id")) for item in opening.get("current_nodes") or []
            if isinstance(item, dict) and item.get("id")
        }
        for node_id in declared_refs:
            if node_id in start_ids and node_id not in visible_ids:
                gm_ok = False
                _add(
                    issues,
                    "gm_reference_not_visible",
                    "blocker",
                    f"adventure.nodes[{_node_index(graph, node_id)}].visibility",
                    f"GM reference node {node_id} is in start_node_ids but absent from the opening GM view",
                    expected="present in GM current_nodes at start",
                    actual="missing",
                    fix="keep the node in start_node_ids with visibility=gm and type=reference",
                )
    return player_ok, gm_ok


def _check_budgets(
    graph: dict[str, Any],
    plan: dict[str, Any],
    states: list[dict[str, Any]],
    language: str,
    issues: list[dict[str, str]],
) -> tuple[bool, bool]:
    description_ok = True
    for index, node in enumerate((plan.get("adventure") or {}).get("nodes") or []):
        if not isinstance(node, dict):
            continue
        length = len(str(node.get("description") or ""))
        if length > DESCRIPTION_MAX_CHARS:
            description_ok = False
            _add(
                issues,
                "description_over_budget",
                "blocker",
                f"adventure.nodes[{index}].description",
                f"node description is {length} characters (hard limit {DESCRIPTION_MAX_CHARS})",
                expected=f"<= {DESCRIPTION_MAX_CHARS}",
                actual=f"{length} chars",
                fix="shorten the description and move long lore into the Book",
            )
        elif length > DESCRIPTION_WARN_CHARS:
            _add(
                issues,
                "description_over_budget",
                "warning",
                f"adventure.nodes[{index}].description",
                f"node description is {length} characters (recommended <= {DESCRIPTION_WARN_CHARS})",
                expected=f"<= {DESCRIPTION_WARN_CHARS}",
                actual=f"{length} chars",
                fix="move long lore into the Book",
            )

    scene_ok = True
    worst = 0
    for state in states:
        view = project_scene_objectives(graph, state["progress"], viewer_is_gm=True)
        if not view:
            continue
        text = format_scene_context(view, language, max_chars=MAX_SCENE_CONTEXT_PROBE)
        worst = max(worst, len(text))
    warn_limit = int(SCENE_CONTEXT_MAX_CHARS * SCENE_CONTEXT_WARN_RATIO)
    if worst > SCENE_CONTEXT_MAX_CHARS:
        scene_ok = False
        _add(
            issues,
            "scene_context_over_budget",
            "blocker",
            "scene_context",
            f"GM scene context reaches {worst} characters (limit {SCENE_CONTEXT_MAX_CHARS})",
            expected=f"<= {SCENE_CONTEXT_MAX_CHARS}",
            actual=f"{worst} chars",
            fix="shorten active node descriptions (move lore into the Book) or reduce parallel active branches",
        )
    elif worst > warn_limit:
        _add(
            issues,
            "scene_context_over_budget",
            "warning",
            "scene_context",
            f"GM scene context reaches {worst} characters (over 90% of {SCENE_CONTEXT_MAX_CHARS})",
            expected=f"<= {warn_limit}",
            actual=f"{worst} chars",
            fix="shorten active node descriptions",
        )
    return description_ok, scene_ok


# ---- provenance / degradations ---------------------------------------------


def _resolve_target(
    target: str,
    nodes: dict[str, dict[str, Any]],
    book_entries: dict[str, dict[str, Any]],
    catalogs: dict[str, Any],
) -> tuple[str, dict[str, Any]] | None:
    parts = target.split(":")
    if len(parts) == 2 and parts[0] == "node" and parts[1] in nodes:
        return "node", nodes[parts[1]]
    if len(parts) == 2 and parts[0] == "book" and parts[1] in book_entries:
        return "book", book_entries[parts[1]]
    if len(parts) == 3 and parts[0] == "catalog":
        mapping = {
            "monster": ("monsters", "profile_id"),
            "npc": ("npcs", "statblock_id"),
            "encounter": ("encounters", "encounter_id"),
        }
        field_pair = mapping.get(parts[1])
        if field_pair is not None:
            field, id_field = field_pair
            for record in catalogs.get(field) or []:
                if isinstance(record, dict) and str(record.get(id_field) or "") == parts[2]:
                    return parts[1], record
    return None


def _check_degradations(
    plan: dict[str, Any],
    graph: dict[str, Any],
    issues: list[dict[str, str]],
) -> bool:
    nodes = _node_map(graph)
    book = ((plan.get("world") or {}).get("book") or {}) if isinstance(plan.get("world"), dict) else {}
    book_entries = {
        str(entry.get("id") or ""): entry
        for entry in book.get("entries") or []
        if isinstance(entry, dict)
    }
    raw_catalogs = plan.get("catalogs")
    catalogs: dict[str, Any] = raw_catalogs if isinstance(raw_catalogs, dict) else {}
    ok = True
    for index, item in enumerate(plan.get("degradations") or []):
        if not isinstance(item, dict):
            continue
        path = f"degradations[{index}]"
        target = str(item.get("target") or "")
        where = str(item.get("where") or "")
        resolved = _resolve_target(target, nodes, book_entries, catalogs)
        if resolved is None:
            ok = False
            _add(
                issues,
                "degradation_orphan",
                "blocker",
                f"{path}.target",
                f"degradation target {target!r} does not exist in the module",
                expected="node:<id> | book:<entry_id> | catalog:monster:<id> | catalog:npc:<id> | catalog:encounter:<id>",
                actual=target or "(empty)",
                fix="point target at an existing node/book/catalog record id or drop the degradation",
            )
            continue
        kind, record = resolved
        if where not in DEGRADATION_WHERE:
            ok = False
            _add(
                issues,
                "degradation_orphan",
                "blocker",
                f"{path}.where",
                f"degradation where is {where!r}",
                expected="/".join(DEGRADATION_WHERE),
                actual=where,
                fix="set where to description/book/gm_node/dropped",
            )
            continue
        if where == "dropped" and not str(item.get("why") or "").strip():
            ok = False
            _add(
                issues,
                "degradation_orphan",
                "blocker",
                f"{path}.why",
                "dropped degradation requires why",
                expected="non-empty why",
                actual="",
                fix="explain why the content was dropped",
            )
            continue
        if where == "book" and kind != "book":
            ok = False
            _add(
                issues,
                "degradation_orphan",
                "blocker",
                f"{path}.where",
                "where=book requires a book:<entry_id> target",
                expected="book:<entry_id>",
                actual=target,
                fix="point the target at the book entry that carries the text",
            )
        elif where == "gm_node" and (kind != "node" or record.get("visibility", "public") != "gm"):
            ok = False
            _add(
                issues,
                "degradation_orphan",
                "blocker",
                f"{path}.where",
                "where=gm_node requires a node:<id> target with visibility gm",
                expected="node:<id> with visibility=gm",
                actual=target,
                fix="point the target at a GM-only node",
            )
        elif where == "description" and (kind == "book" or not str(record.get("description") or "").strip()):
            ok = False
            _add(
                issues,
                "degradation_orphan",
                "blocker",
                f"{path}.where",
                "where=description requires a node or catalog target with a non-empty description",
                expected="node/catalog record with description text",
                actual=target,
                fix="write the degraded text into the record description or change where",
            )
    return ok


def _check_provenance(plan: dict[str, Any], issues: list[dict[str, str]]) -> bool:
    missing = 0
    raw_adventure = plan.get("adventure")
    adventure: dict[str, Any] = raw_adventure if isinstance(raw_adventure, dict) else {}
    for index, node in enumerate(adventure.get("nodes") or []):
        if isinstance(node, dict) and not node.get("source_pages"):
            missing += 1
            _add(
                issues,
                "provenance_missing",
                "warning",
                f"adventure.nodes[{index}].source_pages",
                "node has no source_pages provenance",
                fix="record the source page numbers the node was built from",
            )
    raw_catalogs = plan.get("catalogs")
    catalogs: dict[str, Any] = raw_catalogs if isinstance(raw_catalogs, dict) else {}
    for field in ("monsters", "encounters", "npcs"):
        for index, record in enumerate(catalogs.get(field) or []):
            if isinstance(record, dict) and not record.get("source_pages"):
                missing += 1
                _add(
                    issues,
                    "provenance_missing",
                    "warning",
                    f"catalogs.{field}[{index}].source_pages",
                    "catalog record has no source_pages provenance",
                    fix="record the source page numbers for this stat block",
                )
    raw_world = plan.get("world")
    world: dict[str, Any] = raw_world if isinstance(raw_world, dict) else {}
    raw_book = world.get("book")
    book: dict[str, Any] = raw_book if isinstance(raw_book, dict) else {}
    for index, entry in enumerate(book.get("entries") or []):
        if isinstance(entry, dict) and not entry.get("source_pages"):
            missing += 1
            _add(
                issues,
                "provenance_missing",
                "warning",
                f"world.book.entries[{index}].source_pages",
                "book entry has no source_pages provenance",
                fix="record the source page numbers for this entry",
            )
    return missing == 0


# ---- catalogs / world / book ----------------------------------------------


def _check_catalogs(
    build_path: Path,
    plan: dict[str, Any],
    graph: dict[str, Any],
    plugin_manifest: dict[str, Any],
    issues: list[dict[str, str]],
) -> tuple[dict[str, bool], DndContentCatalog | None]:
    raw_module = plan.get("module")
    module: dict[str, Any] = raw_module if isinstance(raw_module, dict) else {}
    plugin_id = str(module.get("plugin_id") or "")
    checks: dict[str, bool] = {}
    raw_catalogs = plan.get("catalogs")
    catalogs: dict[str, Any] = raw_catalogs if isinstance(raw_catalogs, dict) else {}
    expected_any = any(catalogs.get(field) for field in ("monsters", "encounters", "npcs"))
    catalog: DndContentCatalog | None = None
    contract_ok = True

    if str(plugin_manifest.get("id") or "") != plugin_id:
        contract_ok = False
        _add(
            issues,
            "catalog_contract_invalid",
            "blocker",
            "plugin.json.id",
            "plugin manifest id does not match the plan plugin_id",
            expected=plugin_id,
            actual=str(plugin_manifest.get("id") or ""),
            fix="rebuild with df-import build so the manifest matches the plan",
        )
    if build_path.name != plugin_id:
        contract_ok = False
        _add(
            issues,
            "catalog_contract_invalid",
            "blocker",
            "plugin.json",
            "plugin directory name must equal the plugin id",
            expected=f"directory named {plugin_id}",
            actual=f"directory named {build_path.name}",
            fix=f"build into a directory named {plugin_id} (e.g. run_dir/build/{plugin_id})",
        )

    catalog_dir = build_path / CATALOG_DIR
    if expected_any and not catalog_dir.is_dir():
        contract_ok = False
        _add(
            issues,
            "catalog_contract_invalid",
            "blocker",
            CATALOG_DIR,
            "plan declares catalogs but the built pack has no catalog directory",
            expected=f"{CATALOG_DIR}/ with json records",
            actual="missing",
            fix="rebuild with df-import build",
        )
    elif catalog_dir.is_dir():
        try:
            source = load_catalog_dir(catalog_dir, source_label=f"module:{plugin_id}")
            catalog = DndContentCatalog([source])
        except CatalogLoadError as exc:
            contract_ok = False
            _add(
                issues,
                "catalog_contract_invalid",
                "blocker",
                CATALOG_DIR,
                f"catalog records violate the DnD 2024 contract: {exc}",
                expected="every catalog record passes validate_catalog_record",
                actual=str(exc),
                fix="fix the catalog records in the plan and rebuild",
            )

    if catalog is not None:
        expected_source = f"module:{plugin_id}"
        for source in catalog.sources():
            for (kind, record_id), record in sorted(source.records.items()):
                ref = str(record.get("source_ref") or "")
                if ref != expected_source:
                    contract_ok = False
                    _add(
                        issues,
                        "catalog_contract_invalid",
                        "blocker",
                        f"{CATALOG_DIR} ({kind}:{record_id})",
                        f"catalog record source_ref is {ref!r}",
                        expected=expected_source,
                        actual=ref,
                        fix="rebuild with df-import build so source_ref matches the plugin id",
                    )
    checks["catalog_contract"] = contract_ok

    encounter_records = catalog.records_for("encounter_profile") if catalog is not None else {}
    monster_records = catalog.records_for("monster") if catalog is not None else {}

    encounter_ok = True
    if catalog is not None:
        for index, node in enumerate(graph.get("nodes") or []):
            if node.get("type") != "encounter":
                continue
            ref = str(node.get("encounter_ref") or "")
            prefix, _, record_id = ref.partition(":")
            if prefix != "encounter_profile" or record_id not in encounter_records:
                encounter_ok = False
                _add(
                    issues,
                    "encounter_ref_unresolved",
                    "blocker",
                    f"adventure.nodes[{index}].encounter_ref",
                    f"encounter node references {ref or '(empty)'} which is not in the module catalog",
                    expected="encounter_profile:<id> declared in plan.catalogs.encounters",
                    actual=ref or "(empty)",
                    fix="add the encounter to plan.catalogs.encounters or fix encounter_ref",
                )
    else:
        encounter_ok = not any(node.get("type") == "encounter" for node in graph.get("nodes") or [])
    checks["encounter_refs"] = encounter_ok

    enemy_ok = True
    if catalog is not None:
        raw_encounters = _load_json(build_path / CATALOG_DIR / "encounters.json")
        for record in raw_encounters if isinstance(raw_encounters, list) else []:
            if not isinstance(record, dict):
                continue
            encounter_id = str(record.get("encounter_id") or "")
            for enemy in record.get("enemies") or []:
                if not isinstance(enemy, dict):
                    continue
                ref = str(enemy.get("ref") or "")
                prefix, _, monster_id = ref.partition(":")
                if prefix != "monster" or monster_id not in monster_records:
                    enemy_ok = False
                    _add(
                        issues,
                        "enemy_ref_unresolved",
                        "blocker",
                        f"{CATALOG_DIR}/encounters.json.{encounter_id}.enemies",
                        f"encounter {encounter_id} references enemy {ref or '(empty)'} which is not a monster in this module",
                        expected="monster:<id> present in plan.catalogs.monsters",
                        actual=ref or "(empty)",
                        fix="add the monster to plan.catalogs.monsters or fix the enemy ref",
                    )
    checks["enemy_refs"] = enemy_ok

    preset_ok = True
    if catalog is not None:
        for encounter_id, record in sorted(encounter_records.items()):
            preset = {
                "id": encounter_id,
                "name": str(record.get("name") or encounter_id),
                "description": str(record.get("description") or ""),
                "difficulty": str(record.get("difficulty") or "standard"),
                "source_ref": str(record.get("source_ref") or ""),
                "enemies": copy.deepcopy(record.get("enemies") or []),
            }
            detail = ""
            try:
                expanded = resolve_preset_enemies(
                    preset, {}, content_catalog=catalog, content_source=f"module:{plugin_id}",
                )
            except Exception as exc:  # noqa: BLE001 - preset resolution failure is a doctor issue
                expanded = None
                detail = str(exc)
            else:
                if not expanded:
                    detail = "preset was skipped by the runtime preset table"
            if not expanded:
                preset_ok = False
                _add(
                    issues,
                    "preset_resolution_failed",
                    "blocker",
                    f"{CATALOG_DIR}/encounters.json.{encounter_id}",
                    "encounter preset cannot be resolved by the DnD 2024 runtime",
                    expected="resolve_preset_enemies returns an enemy list",
                    actual=detail or "empty enemy list",
                    fix="fix the encounter enemies so the runtime preset table lists it",
                )
    checks["preset_resolution"] = preset_ok
    return checks, catalog


def _check_world(
    build_path: Path,
    plan: dict[str, Any],
    graph: dict[str, Any],
    plugin_manifest: dict[str, Any],
    adventure_manifest: dict[str, Any],
    chapter_dir: str,
    issues: list[dict[str, str]],
) -> tuple[bool, bool, bool]:
    raw_world = plan.get("world")
    world: dict[str, Any] = raw_world if isinstance(raw_world, dict) else {}
    world_id = str(world.get("world_id") or "")
    raw_contributes = plugin_manifest.get("contributes")
    contributes: dict[str, Any] = raw_contributes if isinstance(raw_contributes, dict) else {}
    template_ok = True
    world_ok = True
    lore_ok = True

    world_patterns = contributes.get("world_templates") or []
    lore_patterns = contributes.get("lorebooks") or []
    template: dict[str, Any] | None = None
    if not world or not world_id:
        template_ok = False
        _add(
            issues,
            "world_template_missing",
            "blocker",
            "world",
            "plan declares no world template",
            expected="world.world_id and world.template",
            actual="missing",
            fix="add the world template to plan.world",
        )
    else:
        if "content/worlds/*.json" not in world_patterns:
            template_ok = False
            _add(
                issues,
                "world_template_missing",
                "blocker",
                "plugin.json.contributes.world_templates",
                "plugin manifest does not declare world_templates",
                expected="content/worlds/*.json",
                actual=str(world_patterns),
                fix="rebuild with df-import build",
            )
        world_dir = build_path / "content" / "worlds"
        if world_dir.is_dir():
            for path in sorted(world_dir.glob("*.json")):
                payload = _load_json(path)
                if isinstance(payload, dict) and str(payload.get("world_id") or "") == world_id:
                    template = payload
                    break
        if template is None:
            template_ok = False
            _add(
                issues,
                "world_template_missing",
                "blocker",
                f"content/worlds/{world_id}.json",
                "world template file for the plan world_id is missing",
                expected=f"content/worlds/{world_id}.json declaring world_id {world_id}",
                actual="missing",
                fix="rebuild with df-import build",
            )
        else:
            if str(template.get("id") or "") != world_id or str(template.get("world_id") or "") != world_id:
                template_ok = False
                _add(
                    issues,
                    "world_template_missing",
                    "blocker",
                    f"content/worlds/{world_id}.json",
                    "world template id fields do not match the world_id",
                    expected=world_id,
                    actual=f"id={template.get('id')!r} world_id={template.get('world_id')!r}",
                    fix="rebuild with df-import build",
                )
            if str(template.get("language") or "") != str((plan.get("module") or {}).get("language") or ""):
                template_ok = False
                _add(
                    issues,
                    "world_template_missing",
                    "blocker",
                    f"content/worlds/{world_id}.json.language",
                    "world template language differs from the module language",
                    expected=str((plan.get("module") or {}).get("language") or ""),
                    actual=str(template.get("language") or ""),
                    fix="rebuild with df-import build",
                )

    if world and world_id:
        manifest_world = str(adventure_manifest.get("recommended_world_id") or "")
        adventure_doc = _load_json(build_path / "adventures" / chapter_dir / "adventure.json")
        adventure_doc = adventure_doc if isinstance(adventure_doc, dict) else {}
        graph_world = str(adventure_doc.get("recommended_world_id") or "")
        if manifest_world != world_id:
            world_ok = False
            _add(
                issues,
                "world_id_mismatch",
                "blocker",
                f"adventures/{chapter_dir}/manifest.json.recommended_world_id",
                "adventure manifest recommended_world_id differs from the world template id",
                expected=world_id,
                actual=manifest_world,
                fix="rebuild with df-import build",
            )
        if graph_world != world_id:
            world_ok = False
            _add(
                issues,
                "world_id_mismatch",
                "blocker",
                f"adventures/{chapter_dir}/adventure.json.recommended_world_id",
                "adventure recommended_world_id differs from the world template id",
                expected=world_id,
                actual=graph_world,
                fix="rebuild with df-import build",
            )
        if str(adventure_manifest.get("world_policy") or "") != str((plan.get("module") or {}).get("world_policy") or "fixed"):
            world_ok = False
            _add(
                issues,
                "world_id_mismatch",
                "blocker",
                f"adventures/{chapter_dir}/manifest.json.world_policy",
                "adventure manifest world_policy differs from the plan",
                expected=str((plan.get("module") or {}).get("world_policy") or "fixed"),
                actual=str(adventure_manifest.get("world_policy") or ""),
                fix="rebuild with df-import build",
            )

    raw_book = world.get("book")
    book: dict[str, Any] = raw_book if isinstance(raw_book, dict) else {}
    entries = book.get("entries") or []
    if entries:
        book_id = str(book.get("id") or "")
        if "content/lorebooks/*.json" not in lore_patterns:
            lore_ok = False
            _add(
                issues,
                "lorebook_not_bound",
                "blocker",
                "plugin.json.contributes.lorebooks",
                "plugin manifest does not declare lorebooks",
                expected="content/lorebooks/*.json",
                actual=str(lore_patterns),
                fix="rebuild with df-import build",
            )
        book_path = build_path / "content" / "lorebooks" / f"{book_id}.json"
        if not book_path.is_file():
            lore_ok = False
            _add(
                issues,
                "lorebook_not_bound",
                "blocker",
                f"content/lorebooks/{book_id}.json",
                "book resource file is missing from the built pack",
                expected=f"content/lorebooks/{book_id}.json",
                actual="missing",
                fix="rebuild with df-import build",
            )
        else:
            payload = _load_json(book_path)
            stored = [
                item for item in (payload or {}).get("entries") or []
                if isinstance(item, dict)
            ]
            if len(stored) != len(entries):
                lore_ok = False
                _add(
                    issues,
                    "lorebook_not_bound",
                    "blocker",
                    f"content/lorebooks/{book_id}.json.entries",
                    "book entry count differs from the plan",
                    expected=str(len(entries)),
                    actual=str(len(stored)),
                    fix="rebuild with df-import build",
                )
            if not any(str(item.get("visibility") or "gm") == "gm" for item in stored):
                lore_ok = False
                _add(
                    issues,
                    "lorebook_not_bound",
                    "blocker",
                    f"content/lorebooks/{book_id}.json.entries",
                    "book has no GM-visible entry",
                    expected="at least one entry with visibility gm",
                    actual="0",
                    fix="mark at least one book entry visibility=gm",
                )
    return template_ok, world_ok, lore_ok


# ---- smoke -----------------------------------------------------------------


def _check_smoke_issues(
    plan: dict[str, Any],
    graph: dict[str, Any],
    smoke_result: dict[str, Any],
    issues: list[dict[str, str]],
) -> tuple[bool, bool]:
    raw_assembly = smoke_result.get("assembly")
    assembly: dict[str, Any] = raw_assembly if isinstance(raw_assembly, dict) else {}
    assembly_ok = bool(assembly.get("ok"))
    steps = [item for item in assembly.get("steps") or [] if isinstance(item, dict)]
    if not steps and smoke_result.get("errors"):
        assembly_ok = False
        _add(
            issues,
            "assembly_failed",
            "blocker",
            "smoke",
            "assembly smoke did not finish",
            expected="install -> enable -> create_game -> load_adventure -> catalog -> presets",
            actual=str((smoke_result.get("errors") or [""])[0])[:400],
            fix="inspect the smoke errors and fix the module package",
        )
    for step in steps:
        if step.get("ok"):
            continue
        name = str(step.get("step") or "")
        detail = str(step.get("message") or step.get("missing") or step.get("result") or "")
        if name == "presets":
            code = "preset_resolution_failed"
            message = f"runtime encounter preset table is missing smoke encounters: {step.get('missing')}"
            fix = "make sure every encounter in plan.catalogs.encounters resolves to a runtime preset"
        elif name == "book_binding":
            code = "lorebook_not_bound"
            message = f"module lorebook failed to materialize or bind to the world: {step}"
            fix = "declare contributes.lorebooks, a book with at least one GM entry, and bind it at game creation"
        elif name in ("create_game", "binding") and "world" in detail.lower():
            code = "world_id_mismatch"
            message = f"game creation/binding did not accept the module world template id: {detail[:300]}"
            fix = "keep recommended_world_id equal to the world template world_id (world_policy: fixed)"
        else:
            code = "assembly_failed"
            message = f"assembly step {name!r} failed: {detail[:300]}"
            fix = "fix the package so the product installation path accepts it"
        _add(issues, code, "blocker", f"smoke.assembly.{name}", message,
             expected="step succeeds", actual=detail[:300] or "failed", fix=fix)

    combat_ok = True
    verification = plan.get("verification") or {}
    smoke_presets = [str(item) for item in verification.get("smoke_encounters") or []]
    encounter_ids = [
        str(record.get("encounter_id"))
        for record in (plan.get("catalogs") or {}).get("encounters") or []
        if isinstance(record, dict)
    ]
    forced = _forced_encounter(graph)
    if not smoke_presets:
        combat_ok = False
        _add(
            issues,
            "combat_smoke_failed",
            "blocker",
            "verification.smoke_encounters",
            "no smoke_encounters declared",
            expected="at least the forced opening encounter",
            actual="[]",
            fix="list at least the forced opening encounter id in verification.smoke_encounters",
        )
    else:
        if forced and forced not in smoke_presets:
            combat_ok = False
            _add(
                issues,
                "combat_smoke_failed",
                "blocker",
                "verification.smoke_encounters",
                "smoke_encounters does not include the forced opening encounter",
                expected=forced,
                actual=", ".join(smoke_presets),
                fix=f"add {forced} to verification.smoke_encounters",
            )
        if len(set(encounter_ids)) >= 2 and len(set(smoke_presets)) < 2:
            combat_ok = False
            _add(
                issues,
                "combat_smoke_failed",
                "blocker",
                "verification.smoke_encounters",
                "only one encounter is covered although the module declares more",
                expected=">= 2 encounters (forced opening + one more)",
                actual=str(smoke_presets),
                fix="add one more encounter id from plan.catalogs.encounters to verification.smoke_encounters",
            )
    if assembly_ok:
        records = {
            str(record.get("preset_id")): record
            for record in smoke_result.get("combat") or []
            if isinstance(record, dict)
        }
        for index, preset_id in enumerate(smoke_presets):
            record = records.get(preset_id)
            if record is None:
                combat_ok = False
                _add(
                    issues,
                    "combat_smoke_failed",
                    "blocker",
                    f"verification.smoke_encounters[{index}]",
                    f"no combat smoke record for {preset_id}",
                    expected="combat starts and settles",
                    actual="missing",
                    fix="check the assembly presets step and the runtime preset table",
                )
                continue
            if not record.get("started"):
                combat_ok = False
                _add(
                    issues,
                    "combat_smoke_failed",
                    "blocker",
                    f"verification.smoke_encounters[{index}]",
                    f"combat for {preset_id} did not start",
                    expected="combat.start accepted",
                    actual=str(record.get("errors") or "")[:300],
                    fix="check enemy refs and catalog resolution",
                )
                continue
            outcome = str(record.get("outcome") or "")
            if record.get("errors") or outcome not in _SMOKE_COMBAT_OK:
                combat_ok = False
                _add(
                    issues,
                    "combat_smoke_failed",
                    "blocker",
                    f"verification.smoke_encounters[{index}]",
                    f"combat for {preset_id} did not settle",
                    expected="outcome ended/victory/defeat with no errors",
                    actual=f"outcome={outcome} errors={str(record.get('errors') or '')[:200]}",
                    fix="inspect smoke.combat for the stuck intent; check monster stats/attacks",
                )
    return assembly_ok, combat_ok


# ---- entry point -----------------------------------------------------------


def _finalize(
    issues: list[dict[str, str]],
    checks: dict[str, bool],
    *,
    plan: dict[str, Any] | None,
    build_path: Path,
    smoke_result: dict[str, Any],
    smoke_required: bool,
) -> dict[str, Any]:
    blockers = [item for item in issues if item.get("severity") == "blocker"]
    if smoke_required:
        gate_ok = bool(smoke_result.get("ok"))
    else:
        gate_ok = True
    return {
        "doctor_schema_version": DOCTOR_SCHEMA_VERSION,
        "ok": not blockers and gate_ok,
        "issues": issues,
        "checks": checks,
        "plan_digest": plan_digest(plan) if isinstance(plan, dict) else "",
        "package_digest": (
            package_digest(build_path)
            if isinstance(plan, dict) and build_path.is_dir() else ""
        ),
        "smoke": smoke_result,
    }


def doctor(
    plan_raw: dict[str, Any],
    build_dir: str | Path,
    *,
    work_root: str | Path | None = None,
    run_dir: str | Path | None = None,
    run_smoke_checks: bool = True,
) -> dict[str, Any]:
    """Run every doctor check on ``plan_raw`` + built plugin directory."""

    build_path = Path(build_dir)
    issues: list[dict[str, str]] = []
    checks: dict[str, bool] = {}
    skipped_smoke: dict[str, Any] = {"ok": False, "skipped": True, "assembly": {"steps": [], "ok": False}, "combat": [], "errors": []}

    plan_issues = check_plan(plan_raw)
    plan_blockers = blocker_issues(plan_issues)
    checks["plan"] = not plan_blockers
    blocking_questions = [
        item for item in plan_issues if item.get("code") == "open_question_blocking"
    ]
    checks["open_questions"] = not blocking_questions
    # Always surface plan warnings in doctor reports; the node provenance warning is
    # superseded by doctor's own provenance_missing check below, so skip only that one
    # to avoid duplicate warnings for the same missing field.
    issues.extend(
        item for item in plan_issues
        if item.get("code") != "plan_source_pages_missing"
    )
    if plan_blockers:
        return _finalize(
            issues, checks, plan=None, build_path=build_path,
            smoke_result=skipped_smoke, smoke_required=False,
        )
    plan = require_valid_plan(plan_raw)
    module = plan.get("module") or {}
    plugin_id = str(module.get("plugin_id") or "")
    adventure_id = str(module.get("adventure_id") or f"plugin:{plugin_id}")
    language = str(module.get("language") or "")
    chapter_dir = _chapter_dir(plan)

    # --- package contract (same path as validate_content_module.py)
    package_ok = build_path.is_dir() and (build_path / "plugin.json").is_file()
    manifest: dict[str, Any] = {}
    adventure_manifest: dict[str, Any] = {}
    if not package_ok:
        _add(
            issues,
            "package_invalid",
            "blocker",
            "plugin.json",
            "build directory is missing or has no plugin.json",
            expected=f"built plugin directory at {build_path}",
            actual="missing",
            fix="run: df-import build plan.json --out run_dir/build/<plugin_id>",
        )
    else:
        manifest_raw = _load_json(build_path / "plugin.json")
        manifest = manifest_raw if isinstance(manifest_raw, dict) else {}
        adventure_manifest_raw = _load_json(
            build_path / "adventures" / chapter_dir / "manifest.json"
        )
        adventure_manifest = (
            adventure_manifest_raw if isinstance(adventure_manifest_raw, dict) else {}
        )
        try:
            report = validate_module(build_path)
        except Exception as exc:  # noqa: BLE001 - validator failures are doctor issues
            report = {"ok": False, "errors": [f"validator raised: {exc}"]}
        if not report.get("ok"):
            package_ok = False
            errors = report.get("errors") or ["validate_content_module rejected the package"]
            for message in errors:
                _add(
                    issues,
                    "package_invalid",
                    "blocker",
                    "plugin.json",
                    str(message),
                    expected="validate_content_module.py passes",
                    actual=str(message),
                    fix="fix the built package so the standard module validator accepts it",
                )
    checks["package"] = package_ok

    # --- media / reference_policy / runtime requirement on the built files
    non_json: list[str] = []
    reference_policy_files: list[str] = []
    if build_path.is_dir():
        for path in sorted(item for item in build_path.rglob("*") if item.is_file()):
            relative = path.relative_to(build_path).as_posix()
            if path.suffix != ".json":
                non_json.append(relative)
                continue
            payload = _load_json(path)
            if payload is not None and _contains_key(payload, "reference_policy"):
                reference_policy_files.append(relative)
    media_ok = not non_json
    for relative in non_json[:8]:
        _add(
            issues,
            "media_in_package",
            "blocker",
            relative,
            "package contains a non-JSON file",
            expected="only .json files inside the plugin",
            actual=relative,
            fix="remove media and source files from the build (keep them in run_dir/media)",
        )
    checks["media"] = media_ok

    ref_ok = not reference_policy_files
    for relative in reference_policy_files:
        _add(
            issues,
            "reference_policy_present",
            "blocker",
            relative,
            "output declares reference_policy",
            expected="no reference_policy key in any output JSON",
            actual=relative,
            fix="remove reference_policy from the plan/build (adventure packages must not carry it)",
        )
    checks["reference_policy"] = ref_ok

    need_dnd = bool((plan.get("catalogs") or {}).get("encounters"))
    for node in (plan.get("adventure") or {}).get("nodes") or []:
        if not isinstance(node, dict):
            continue
        if any(
            isinstance(outcome, dict) and outcome.get("type") == "item_reward"
            for outcome in node.get("on_complete") or []
        ):
            need_dnd = True
        for transition in node.get("transitions") or []:
            if not isinstance(transition, dict):
                continue
            for gate in transition.get("conditions") or []:
                if isinstance(gate, dict) and str(gate.get("type") or "").startswith("rules."):
                    need_dnd = True
    runtime_ok = True
    raw_required_runtime = adventure_manifest.get("required_runtime")
    required_runtime: dict[str, Any] = (
        raw_required_runtime if isinstance(raw_required_runtime, dict) else {}
    )
    if need_dnd and str(required_runtime.get("id") or "") != "core:dnd2024":
        runtime_ok = False
        _add(
            issues,
            "runtime_requirement_wrong",
            "blocker",
            "adventures/" + chapter_dir + "/manifest.json.required_runtime",
            "package uses encounters/rules gates/item rewards but required_runtime is not core:dnd2024",
            expected="core:dnd2024",
            actual=str(required_runtime.get("id") or "(missing)"),
            fix="rebuild with df-import build (it always writes core:dnd2024)",
        )
    checks["runtime_requirement"] = runtime_ok

    # --- bundle loader + graph validation
    graph: dict[str, Any] | None = None
    bundle = None
    if build_path.is_dir():
        loader = AdventureBundleLoader(build_path / "adventures")
        try:
            bundle = loader.load(chapter_dir, language)
        except (AdventureBundleError, ValueError) as exc:
            _add(
                issues,
                "package_invalid",
                "blocker",
                f"adventures/{chapter_dir}",
                f"AdventureBundleLoader rejected the package: {exc}",
                expected="AdventureBundleLoader.load succeeds",
                actual=str(exc),
                fix="fix the adventure package structure/locale/ids",
            )
        if bundle is not None:
            try:
                graph = validate_graph_v2(bundle.adventure)
            except AdventureGraphV2Error as exc:
                _add(
                    issues,
                    "package_invalid",
                    "blocker",
                    f"adventures/{chapter_dir}/adventure.json",
                    f"validate_graph_v2 rejected the graph: {exc}",
                    expected="a valid diceframe:adventure-graph-v2 graph",
                    actual=str(exc),
                    fix="fix the adventure graph fields",
                )
    checks["bundle"] = graph is not None

    # --- catalogs
    if build_path.is_dir():
        catalog_checks, catalog = _check_catalogs(build_path, plan, graph or {"nodes": []}, manifest, issues)
        checks.update(catalog_checks)
    else:
        catalog = None

    if graph is None:
        checks.setdefault("world_template", False)
        smoke_result = skipped_smoke
        if run_smoke_checks and build_path.is_dir():
            try:
                smoke_result = run_smoke(plan, build_path, work_root or build_path.parent)
            except Exception as exc:  # noqa: BLE001 - smoke crashes become issues via errors
                smoke_result = {"ok": False, "assembly": {"steps": [], "ok": False}, "combat": [], "errors": [f"smoke crashed: {exc}"]}
        return _finalize(issues, checks, plan=plan, build_path=build_path,
                         smoke_result=smoke_result, smoke_required=run_smoke_checks)

    # --- world / book
    template_ok, world_ok, lore_ok = _check_world(
        build_path, plan, graph, manifest, adventure_manifest, chapter_dir, issues,
    )
    checks["world_template"] = template_ok
    checks["world_id"] = world_ok
    checks["lorebook"] = lore_ok

    # --- graph structure / gates / simulation
    try:
        initial_state = _initial_world_state(bundle) if bundle is not None else fresh_world_state()
        seed_error = ""
    except Exception as exc:  # noqa: BLE001 - invalid world seed fails the simulation
        initial_state = fresh_world_state()
        seed_error = str(exc)
    if seed_error:
        _add(
            issues,
            "chapter_progress_sim_failed",
            "blocker",
            "adventure.world_seed",
            f"world seed ops were rejected: {seed_error}",
            expected="world_seed facts/entities accepted by the world state",
            actual=seed_error,
            fix="fix world_seed values or keys (facts need string keys and JSON values)",
        )
        simulation: dict[str, Any] = {"states": [], "terminal_reached": set(), "residual_at_terminal": {}, "failures": [], "truncated": False}
    else:
        simulation = _simulate(graph, initial_state)

    structure_checks = _check_graph_structure(graph, plan, simulation, issues)
    checks.update(structure_checks)
    checks["gates"] = _check_transition_gates(graph, issues)
    checks["forced_entry"] = _check_forced_entry(graph, plan, issues)

    player_ok, gm_ok = _check_visibility(graph, plan, simulation["states"], issues)
    checks["visibility_player"] = player_ok
    checks["visibility_gm"] = gm_ok

    description_ok, scene_ok = _check_budgets(graph, plan, simulation["states"], language, issues)
    checks["description_budget"] = description_ok
    checks["scene_context_budget"] = scene_ok

    checks["degradations"] = _check_degradations(plan, graph, issues)
    checks["provenance"] = _check_provenance(plan, issues)

    # --- report spoiler scan (only when a report already exists)
    spoiler_ok = True
    if run_dir is not None:
        report_path = Path(run_dir) / "report.json"
        if report_path.is_file():
            payload = _load_json(report_path)
            if payload is not None:
                found = scan_report_payload(payload, plan)
                if found:
                    spoiler_ok = False
                    _add(
                        issues,
                        "report_contains_spoiler",
                        "blocker",
                        "report.json",
                        f"report repeats {len(found)} item(s) the plan marks as spoilers",
                        expected="zero node/monster/book/secret strings in report.json",
                        actual=f"{len(found)} spoiler token(s)",
                        fix="delete report.json and regenerate it with df-import report",
                    )
    checks["report_spoiler"] = spoiler_ok

    # --- smoke (real product path)
    smoke_result = skipped_smoke
    if run_smoke_checks:
        try:
            smoke_result = run_smoke(plan, build_path, work_root or build_path.parent)
        except Exception as exc:  # noqa: BLE001
            smoke_result = {
                "ok": False,
                "assembly": {"steps": [], "ok": False},
                "combat": [],
                "errors": [f"smoke crashed: {exc}"],
            }
        assembly_ok, combat_ok = _check_smoke_issues(plan, graph, smoke_result, issues)
        checks["assembly"] = assembly_ok
        checks["combat"] = combat_ok

    return _finalize(
        issues, checks, plan=plan, build_path=build_path,
        smoke_result=smoke_result, smoke_required=run_smoke_checks,
    )


__all__ = ["DOCTOR_SCHEMA_VERSION", "doctor", "package_digest"]

"""Adventure v2 progress model (ADV2-06, 母方案 §122/§190).

非铁路式进度：不再是 v1 的 ``current_step_id`` 单指针，而是集合语义：

\`\`\`text
progress
├─ active_nodes            当前开放（等待玩家推进）的节点
├─ completed_nodes         已完成节点（可回流重访）
├─ completed_objectives    并行目标
├─ completed_milestones    里程碑
├─ ending_node_id          已达成的结局节点（仅结束后存在）
└─ history                 有界事件历史（最近 100 条）
\`\`\`

语义：

- **推进经 transition**：完成节点时，其 transitions 的目标在 gate 满足后
  进入 active（gate 评估见 ADV2-02；证据不足的分支不激活，不猜）；
- **回流安全**：目标已在 completed/active 中时 no-op（history 不重复）；
- **幂等**：重复完成同一节点只产生一次效果；
- **结局即终局**（GAL 轨道 P4）：完成 ending 节点记录 ``ending_node_id``，
  关闭其余开放节点与选择请求；此后任何节点都不能再完成；
- **持久化形态是 plain dict**：存放位置由接线方决定（v2 走 application 层
  的 adventure progress state；v1 campaign 的 ruleset_state 路径原样保留，
  两者并存互不迁移——母方案 §71/§122 的 v1 兼容）。
"""

from __future__ import annotations

import re
from typing import Any

from src.adventures.gates import GateError, gates_satisfied
from src.adventures.graph_v2 import ENDING_NODE_TYPE

MAX_HISTORY = 100
NARRATION_ACTIVATIONS_KEY = "narration_activations"
SCENE_ANCHOR_KEY = "scene_anchor_ref"
_SCENE_ANCHOR_RE = re.compile(r"^scene:[a-z0-9][a-z0-9_.-]*$")


class ProgressError(ValueError):
    """A progress mutation is invalid against the graph: fail closed."""


class ChoiceRequired(ProgressError):
    """A choice node is completable, but only a person may pick its route."""


def _valid_activation(record: Any) -> bool:
    return (
        isinstance(record, dict)
        and type(record.get("seq")) is int
        and record["seq"] >= 1
        and type(record.get("presented")) is bool
    )


def _activation_records(progress: dict[str, Any]) -> dict[str, Any]:
    records = progress.get(NARRATION_ACTIVATIONS_KEY)
    if records is None:
        return {}
    if not isinstance(records, dict) or any(
        not isinstance(node_id, str) or not _valid_activation(record)
        for node_id, record in records.items()
    ):
        raise ProgressError(f"saved {NARRATION_ACTIVATIONS_KEY} are invalid")
    return records


def validate_narration_activations(progress: dict[str, Any]) -> None:
    """Saved-shape gate for the activation store; corrupt state fails closed."""

    _activation_records(progress)


def activation_record(progress: dict[str, Any], node_id: str) -> dict[str, Any] | None:
    """Read one node's current activation record (``None`` = never activated)."""

    return _activation_records(progress).get(node_id)


def ensure_activation(progress: dict[str, Any], node_id: str) -> dict[str, Any]:
    """Return the current activation record, creating the first one if missing.

    节点激活时由进度层种子化（``new_progress`` / ``complete_node``）；本函数
    兜底覆盖旧存档/恢复路径缺记录的 active 节点——首 activation 从 seq 1、
    未呈现开始（保守方向：宁可重呈现，不静默吞掉入场）。
    """

    records = _activation_records(progress)
    record = records.get(node_id)
    if record is None:
        record = {"seq": 1, "presented": False}
        progress.setdefault(NARRATION_ACTIVATIONS_KEY, {})[node_id] = record
    return record


def begin_activation(progress: dict[str, Any], node_id: str) -> dict[str, Any]:
    """Start a new activation for ``node_id``: seq increments, presented resets.

    合法重入（重激活）再次呈现入场 narration；首次激活 seq=1。
    """

    records = _activation_records(progress)
    previous = records.get(node_id)
    seq = int(previous["seq"]) + 1 if previous is not None else 1
    record = {"seq": seq, "presented": False}
    progress.setdefault(NARRATION_ACTIVATIONS_KEY, {})[node_id] = record
    return record


def mark_narration_presented(progress: dict[str, Any], node_id: str) -> dict[str, Any]:
    """Record that this activation's entry narration was presented (idempotent).

    呈现确认属于真实回合生成/确认接缝（服务端命令，R3 接线）；不在视图
    formatter 里记录。成功后同一 activation 不逐轮重复；失败重试仍可读。
    """

    record = ensure_activation(progress, node_id)
    record["presented"] = True
    return record


def new_progress(graph: dict[str, Any]) -> dict[str, Any]:
    """Initial progress for one validated v2 graph."""

    start_nodes = list(graph.get("start_node_ids") or [])
    progress: dict[str, Any] = {
        "active_nodes": start_nodes,
        "completed_nodes": [],
        "completed_objectives": [],
        "completed_milestones": [],
        "history": [
            {"kind": "node_activated", "id": node_id} for node_id in start_nodes
        ],
    }
    for node_id in start_nodes:
        ensure_activation(progress, node_id)
    return progress


def ending_node_id(progress: Any) -> str:
    """The reached ending node id, or ``""`` while the adventure continues."""

    value = progress.get("ending_node_id") if isinstance(progress, dict) else None
    return value if isinstance(value, str) else ""


def set_focused_node(progress: dict[str, Any], node_id: str) -> None:
    """Record the GM's explicit focus choice（R1-2 已裁决：写权限只在服务端命令）。

    ``focused_node_id`` 是唯一显式焦点持久字段，可空；节点完成后焦点随
    ``active_nodes`` 失效，投影层回落到权威位置状态，不猜测。AI 模型没有任何
    写该字段的通道；幂等重复设置同值。
    """

    active = progress.setdefault("active_nodes", [])
    if node_id not in active:
        raise ProgressError(f"focused node is not active: {node_id!r}")
    progress["focused_node_id"] = node_id


def clear_focused_node(progress: dict[str, Any]) -> None:
    """Drop the explicit focus; projection falls back to the authoritative position."""

    progress["focused_node_id"] = ""


def scene_anchor_ref(progress: Any) -> str:
    """The GM's explicit scene anchor (``scene:<id>``), or ``""`` when unset.

    R1-5: separate from ``focused_node_id`` — this is the base scene for the
    current scene projection. Missing key is the legacy/default unset state;
    a malformed saved value fails closed instead of being silently ignored.
    """

    if not isinstance(progress, dict) or SCENE_ANCHOR_KEY not in progress:
        return ""
    value = progress.get(SCENE_ANCHOR_KEY)
    if value == "":
        return ""
    if not isinstance(value, str) or not _SCENE_ANCHOR_RE.fullmatch(value):
        raise ProgressError(f"saved {SCENE_ANCHOR_KEY} is invalid")
    return value


def set_scene_anchor(progress: dict[str, Any], scene_ref: str) -> None:
    """Record the GM's explicit scene choice (server command only, idempotent).

    AI models have no channel to write this field; projection verifies the
    referenced scene entity exists in the bundle.
    """

    if not isinstance(scene_ref, str) or not _SCENE_ANCHOR_RE.fullmatch(scene_ref):
        raise ProgressError(f"scene anchor must be a scene ref: {scene_ref!r}")
    progress[SCENE_ANCHOR_KEY] = scene_ref


def clear_scene_anchor(progress: dict[str, Any]) -> None:
    """Drop the explicit scene choice; projection falls back to focus/position."""

    progress[SCENE_ANCHOR_KEY] = ""


def _append_history(progress: dict[str, Any], entry: dict[str, Any]) -> None:
    history = progress.setdefault("history", [])
    history.append(entry)
    if len(history) > MAX_HISTORY:
        del history[:-MAX_HISTORY]


def _node_map(graph: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {node["id"]: node for node in graph.get("nodes", [])}


def validate_choice_state(progress: dict[str, Any], graph: dict[str, Any]) -> None:
    if not isinstance(progress, dict):
        raise ProgressError('adventure progress is invalid')
    validate_closure_state(progress)
    choices = {node['id']: {transition['choice_id'] for transition in node['transitions']} for node in graph['nodes'] if node.get('choice_mode') == 'exclusive'}
    selected = progress.get('selected_choices', {})
    requests = progress.get('choice_requests', [])
    if not isinstance(selected, dict) or len(selected) > 256 or any(node not in choices or not isinstance(choice, str) or choice not in choices[node] for node, choice in selected.items()):
        raise ProgressError('saved selected choices are invalid')
    if any(node in choices and node not in selected for node in progress.get('completed_nodes', [])):
        raise ProgressError('completed exclusive node has no recorded choice')
    if not isinstance(requests, list) or len(requests) > 256:
        raise ProgressError('saved choice requests are invalid')
    for row in requests:
        if not isinstance(row, dict) or set(row) != {'node_id', 'choice_id', 'actor_uid'} or any(not isinstance(value, str) for value in row.values()):
            raise ProgressError('saved choice requests are invalid')
        if row['node_id'] not in choices or row['choice_id'] not in choices[row['node_id']] or not row['actor_uid']:
            raise ProgressError('saved choice request does not match the graph')


def _automatic_choice_id(
    transitions: list[dict[str, Any]], *, node_id: str, progress: dict[str, Any],
    instance: Any, rules_evaluator: Any,
) -> str:
    """The route an automatic completion may take for a choice node.

    A person decides, never the narrator: the branch players asked for wins
    when their requests agree, otherwise the one branch the gates leave open
    does.  Disagreeing requests or several open routes raise
    :class:`ChoiceRequired` so the proposal waits for a person instead of
    being rejected; no open route means the node cannot complete yet.
    """
    requested = list(dict.fromkeys(
        str(row.get("choice_id") or "")
        for row in progress.get("choice_requests") or []
        if isinstance(row, dict) and row.get("node_id") == node_id
    ))
    if len(requested) > 1:
        raise ChoiceRequired("players disagree on the choice")
    if requested:
        return requested[0]
    open_choices: list[dict[str, Any]] = []
    for transition in transitions:
        try:
            satisfied = gates_satisfied(
                transition.get("conditions") or [], instance=instance,
                progress=progress, rules_evaluator=rules_evaluator,
            )
        except GateError:
            satisfied = False  # 坏 gate = 不放行（fail closed）。
        if satisfied:
            open_choices.append(transition)
    if len(open_choices) > 1:
        raise ChoiceRequired("an explicit declared choice is required")
    if not open_choices:
        raise ProgressError("no choice conditions are satisfied")
    return str(open_choices[0]["choice_id"])


def complete_node(
    progress: dict[str, Any],
    graph: dict[str, Any],
    node_id: str,
    *,
    instance: Any = None,
    rules_evaluator: Any = None,
    choice_id: str = "",
    automatic_choice: bool = False,
) -> list[str]:
    """Complete one active node; activate gate-satisfied successors.

    返回本次新激活的节点 id。节点不在 active 中（已完成/未激活/不存在）时
    抛 :class:`ProgressError`——进度推进必须是显式的合法动作，不是 no-op。

    exclusive 节点默认必须带显式 ``choice_id``；仅当调用方声明
    ``automatic_choice``（叙事者提议的引擎自动确认）时，由引擎按
    ``choice_requests``（玩家一致的请求）或 gates（唯一可行分支）选定，
    分支始终由人或 gates 决定，不由叙事者决定。
    """

    nodes = _node_map(graph)
    validate_choice_state(progress, graph)
    validate_narration_activations(progress)
    if "ending_node_id" in progress:
        raise ProgressError(f"adventure has ended: {progress.get('ending_node_id')!r}")
    if node_id not in nodes:
        raise ProgressError(f"node does not exist: {node_id!r}")
    active = progress.setdefault("active_nodes", [])
    if node_id not in active:
        raise ProgressError(
            f"node is not active: {node_id!r} (active: {sorted(active)})"
        )
    node = nodes[node_id]
    transitions = node.get("transitions", [])
    if node.get("choice_mode") == "exclusive":
        selected = next((transition for transition in transitions if transition.get("choice_id") == choice_id), None)
        if selected is None and automatic_choice and not choice_id:
            choice_id = _automatic_choice_id(
                transitions, node_id=node_id, progress=progress, instance=instance,
                rules_evaluator=rules_evaluator,
            )
            selected = next((transition for transition in transitions if transition.get("choice_id") == choice_id), None)
        if selected is None:
            raise ProgressError("an explicit declared choice is required")
        try:
            satisfied = gates_satisfied(selected.get("conditions") or [], instance=instance, progress=progress, rules_evaluator=rules_evaluator)
        except GateError:
            satisfied = False
        if not satisfied:
            raise ProgressError("selected choice conditions are not satisfied")
        transitions = [selected]
    elif choice_id:
        raise ProgressError("parallel nodes do not accept a choice")
    active.remove(node_id)
    completed = progress.setdefault("completed_nodes", [])
    if node_id not in completed:
        completed.append(node_id)
    _append_history(progress, {"kind": "node_completed", "id": node_id})

    if node.get("choice_mode") == "exclusive":
        progress.setdefault("selected_choices", {})[node_id] = choice_id
        _append_history(progress, {"kind": "choice_selected", "id": node_id, "choice_id": choice_id})
        # Requests are advisory; resolution clears all requests for this node.
        progress["choice_requests"] = [request for request in progress.get("choice_requests", []) if request.get("node_id") != node_id]
    if node.get("type") == ENDING_NODE_TYPE:
        progress["ending_node_id"] = node_id
        progress["active_nodes"] = []
        progress["choice_requests"] = []
        _append_history(progress, {"kind": "ending_reached", "id": node_id})
        return []
    activated: list[str] = []
    for transition in transitions:
        target = str(transition.get("to") or "")
        if target in active or target in completed or target in (progress.get(CLOSED_NODES_KEY) or []):
            continue  # 回流/并行边：目标已开放则 no-op。
        conditions = transition.get("conditions") or []
        try:
            satisfied = gates_satisfied(
                conditions, instance=instance, progress=progress,
                rules_evaluator=rules_evaluator,
            )
        except GateError:
            satisfied = False  # 坏 gate = 不放行（fail closed）。
        if satisfied:
            active.append(target)
            activated.append(target)
            begin_activation(progress, target)
            _append_history(progress, {"kind": "node_activated", "id": target})
    return activated


def complete_objective(
    progress: dict[str, Any], objective_id: str, *, graph: dict[str, Any],
) -> bool:
    """Complete one declared objective; unknown ids fail closed (§6.3)."""

    wanted = str(objective_id or "")
    declared = {
        str(item.get("id") or "")
        for item in graph.get("objectives", [])
        if isinstance(item, dict)
    }
    if wanted not in declared:
        raise ProgressError(f"objective does not exist: {wanted!r}")
    completed = progress.setdefault("completed_objectives", [])
    if wanted in completed:
        return False
    completed.append(wanted)
    _append_history(progress, {"kind": "objective_completed", "id": wanted})
    return True


def complete_milestone(
    progress: dict[str, Any], milestone_id: str, *, graph: dict[str, Any],
) -> bool:
    """Reach one declared milestone; unknown ids fail closed (§6.3)."""

    wanted = str(milestone_id or "")
    declared = {
        str(item.get("id") or "")
        for item in graph.get("milestones", [])
        if isinstance(item, dict)
    }
    if wanted not in declared:
        raise ProgressError(f"milestone does not exist: {wanted!r}")
    completed = progress.setdefault("completed_milestones", [])
    if wanted in completed:
        return False
    completed.append(wanted)
    _append_history(progress, {"kind": "milestone_reached", "id": wanted})
    return True


# R3b-4：失败/关闭终态与 completed 严格分离；旧存档缺字段读作空列表。
CLOSED_NODES_KEY = "closed_nodes"
NODE_CLOSURES_KEY = "node_closures"
CLOSURE_OUTCOMES = ("failed", "closed")
MAX_NODE_CLOSURES = 256


def validate_closure_state(progress: Any) -> None:
    """Fail closed on corrupt closure state; missing keys read as empty lists."""

    if not isinstance(progress, dict):
        raise ProgressError("adventure progress is invalid")
    closed = progress.get(CLOSED_NODES_KEY)
    if closed is not None and (
        not isinstance(closed, list)
        or len(closed) > MAX_NODE_CLOSURES
        or any(not isinstance(item, str) or not item for item in closed)
    ):
        raise ProgressError("saved closed_nodes are invalid")
    closures = progress.get(NODE_CLOSURES_KEY)
    if closures is not None and (
        not isinstance(closures, list) or len(closures) > MAX_NODE_CLOSURES
        or any(not isinstance(row, dict) for row in closures)
    ):
        raise ProgressError("saved node_closures are invalid")
    terminal = set(closed or [])
    if len(terminal) != len(closed or []) or any(
        node in (progress.get(key) or []) for node in terminal
        for key in ("active_nodes", "completed_nodes")
    ):
        raise ProgressError("closed node has conflicting progress")
    if any(str(row.get("node_id") or "") not in terminal for row in closures or []):
        raise ProgressError("closure record without terminal node")


def node_closure_record(progress: Any, node_id: str) -> dict[str, Any] | None:
    """Return the recorded closure for *node_id*, or ``None`` for old saves."""

    validate_closure_state(progress)
    for row in progress.get(NODE_CLOSURES_KEY) or []:
        if str(row.get("node_id") or "") == str(node_id or ""):
            return row
    return None


def close_node(
    progress: dict[str, Any],
    graph: dict[str, Any],
    node_id: str,
    *,
    outcome: str,
    reason: str,
    world_ops: list[dict[str, Any]] | None = None,
    resolution_ref: str = "",
    round_number: int = 0,
    recorded_at: str = "",
) -> dict[str, Any]:
    """Close one active node into a non-completed terminal state (R3b-4).

    绝不调用 ``complete_node``、不写 ``completed_nodes`` / ``selected_choices`` /
    ``ending_node_id``、不激活 transition；仅追加可审计的 closure 记录与 history。
    相同 ``node_id + outcome + reason`` 重放为幂等 no-op；不同裁定 fail closed。
    """

    wanted = str(node_id or "")
    if outcome not in CLOSURE_OUTCOMES:
        raise ProgressError(f"closure outcome is invalid: {outcome!r}")
    clean_reason = str(reason or "").strip()
    if not clean_reason or len(clean_reason) > 1000:
        raise ProgressError("closure reason must be 1..1000 characters")
    validate_closure_state(progress)
    validate_choice_state(progress, graph)
    validate_narration_activations(progress)
    if wanted not in _node_map(graph):
        raise ProgressError(f"node does not exist: {wanted!r}")
    if wanted in {str(item) for item in progress.get("completed_nodes") or []}:
        raise ProgressError(f"completed node cannot be closed: {wanted!r}")
    existing = node_closure_record(progress, wanted)
    if existing is not None:
        if (
            str(existing.get("outcome") or "") == outcome
            and str(existing.get("reason") or "") == clean_reason
            and wanted in {str(item) for item in progress.get(CLOSED_NODES_KEY) or []}
        ):
            return {"ok": True, "idempotent": True, "node_id": wanted, "record": dict(existing)}
        raise ProgressError(f"node already closed with a different ruling: {wanted!r}")
    active = progress.get("active_nodes")
    if not isinstance(active, list) or wanted not in {str(item) for item in active}:
        raise ProgressError(f"node is not active: {wanted!r}")

    record = {
        "node_id": wanted,
        "outcome": outcome,
        "reason": clean_reason,
        "resolution_ref": str(resolution_ref or ""),
        "world_ops": [dict(item) for item in (world_ops or []) if isinstance(item, dict)],
        "round": int(round_number),
        "recorded_at": str(recorded_at or ""),
    }
    if len(progress.get(CLOSED_NODES_KEY) or []) >= MAX_NODE_CLOSURES:
        raise ProgressError("closure limit reached")
    active.remove(wanted)
    closed = progress.setdefault(CLOSED_NODES_KEY, [])
    if wanted not in closed:
        closed.append(wanted)
    closures = progress.setdefault(NODE_CLOSURES_KEY, [])
    closures.append(record)
    if len(closures) > MAX_NODE_CLOSURES:
        del closures[:-MAX_NODE_CLOSURES]
    _append_history(progress, {
        "kind": "node_closed", "id": wanted, "outcome": outcome, "reason": clean_reason,
    })
    return {"ok": True, "idempotent": False, "node_id": wanted, "record": record}


__all__ = [
    "CLOSED_NODES_KEY",
    "CLOSURE_OUTCOMES",
    "MAX_HISTORY",
    "MAX_NODE_CLOSURES",
    "NODE_CLOSURES_KEY",
    "NARRATION_ACTIVATIONS_KEY",
    "NARRATION_ACTIVATIONS_KEY",
    "SCENE_ANCHOR_KEY",
    "ChoiceRequired",
    "ProgressError",
    "activation_record",
    "begin_activation",
    "clear_focused_node",
    "close_node",
    "clear_scene_anchor",
    "complete_milestone",
    "complete_node",
    "complete_objective",
    "ending_node_id",
    "ensure_activation",
    "mark_narration_presented",
    "new_progress",
    "node_closure_record",
    "scene_anchor_ref",
    "set_focused_node",
    "set_scene_anchor",
    "validate_closure_state",
    "validate_narration_activations",
]

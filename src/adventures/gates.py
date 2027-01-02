"""Structured adventure gates (ADV2-02, 母方案 §25/§118).

词表与静态校验在 ``src.adventures.gate_syntax``（纯静态叶子，不进 import
环）；本模块只负责**求值语义**：

- 一个 transition 的 conditions 列表是 **AND**：全部满足才开放；
- **证据不足 = 不满足**（rules adapter 缺席 / 读取失败 → False）——gate 永远
  不能凭"不知道"放行（与 §32C 的"未知≠false"分工：legality 阻断的是玩家
  行动矛盾，gate 决定的是剧情分支走向，走向错误比走向保守更危险时选保守）；
- rules.* 条件经调用方注入的 evaluator（可调用）求值，返回值必须为 bool。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from src.adventures.gate_syntax import (
    GATE_TYPES,
    MAX_GATES_PER_TRANSITION,
    GateError,
    validate_gate,
    validate_gates,
)
from src.engine.world.read import (
    fact_value,
    world_entities,
    world_processes,
    world_relations,
)


def _gate_satisfied(
    gate: Mapping[str, Any],
    *,
    instance: Any,
    progress: Mapping[str, Any],
    rules_evaluator: Callable[[str, str, Any], bool] | None,
) -> bool:
    gate_type = str(gate.get("type") or "")
    expected = gate.get("value")
    try:
        if gate_type == "world.fact_equals":
            return fact_value(getattr(instance, "world_state", None), str(gate.get("key") or "")) == expected
        if gate_type == "world.entity_status":
            entity = world_entities(getattr(instance, "world_state", None)).get(str(gate.get("id") or ""))
            return entity is not None and entity.get("status") == expected
        if gate_type == "world.relation_status":
            relation = world_relations(getattr(instance, "world_state", None)).get(str(gate.get("id") or ""))
            return relation is not None and relation.get("status") == expected
        if gate_type == "world.process_status":
            process = world_processes(getattr(instance, "world_state", None)).get(str(gate.get("id") or ""))
            return process is not None and process.get("status") == expected
        if gate_type == "adventure.milestone":
            return str(gate.get("id") or "") in {
                str(item) for item in (progress.get("completed_milestones") or [])
            }
        if gate_type == "adventure.objective_status":
            objective_id = str(gate.get("id") or "")
            completed = {str(item) for item in (progress.get("completed_objectives") or [])}
            status = "completed" if objective_id in completed else "active"
            return status == str(expected or "")
        if gate_type == "affection.score":
            # GAL P2 预告、P10 落地：好感分数阈值（达到才放行）。分数未知
            # （未启用 affection / 未结算过该对象）= 证据不足 = 不放行。
            from src.engine.modules import affection

            current = affection.score(instance, str(gate.get("id") or ""))
            return current is not None and current >= int(expected)
        if gate_type.startswith("rules."):
            if rules_evaluator is None:
                return False  # 证据不足：不满足（不猜）。
            result = rules_evaluator(gate_type, str(gate.get("id") or ""), expected)
            return bool(result)
    except Exception:  # noqa: BLE001 - 读取失败 = 证据不足 = 不满足
        return False
    return False


def gates_satisfied(
    gates: list[dict[str, Any]],
    *,
    instance: Any,
    progress: Mapping[str, Any],
    rules_evaluator: Callable[[str, str, Any], bool] | None = None,
) -> bool:
    """AND over all gates; empty list = open."""

    return all(
        _gate_satisfied(gate, instance=instance, progress=progress, rules_evaluator=rules_evaluator)
        for gate in gates
    )


__all__ = [
    "GATE_TYPES",
    "MAX_GATES_PER_TRANSITION",
    "GateError",
    "gates_satisfied",
    "validate_gate",
    "validate_gates",
]

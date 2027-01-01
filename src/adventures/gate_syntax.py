"""Structured gate syntax: the closed condition vocabulary and static validation.

v2 transition / ``source_refs`` 的条件词表——**有限枚举，不是 DSL**（§25 硬边
界：无 eval / javascript / python / 表达式语言）。每个条件是一个结构化断言：

\`\`\`json
{"type": "world.fact_equals", "key": "location:bridge.passable", "value": false}
\`\`\`

词表（母方案 §25）：

\`\`\`text
world.fact_equals / world.entity_status / world.relation_status / world.process_status
adventure.milestone / adventure.objective_status
rules.outcome / rules.party_level / rules.item_possession   （经 runtime adapter）
\`\`\`

本模块是**纯静态**契约（只依赖 stdlib）：不读世界状态、不求值、不进入任何
import 环。求值语义在 ``src.adventures.gates``（证据不足 = 不满足）。
"""

from __future__ import annotations

from typing import Any

GATE_TYPES = (
    "world.fact_equals",
    "world.entity_status",
    "world.relation_status",
    "world.process_status",
    "adventure.milestone",
    "adventure.objective_status",
    "affection.score",
    "rules.outcome",
    "rules.party_level",
    "rules.item_possession",
)

MAX_GATES_PER_TRANSITION = 8


class GateError(ValueError):
    """A gate is malformed or cannot be evaluated: fail closed."""


def validate_gate(raw: Any) -> dict[str, Any]:
    """Validate one structured gate; unknown fields / types fail closed."""

    if not isinstance(raw, dict):
        raise GateError("gate must be an object")
    gate_type = str(raw.get("type") or "")
    if gate_type not in GATE_TYPES:
        raise GateError(f"gate type is not supported: {gate_type!r}")
    allowed = {"type", "key", "value", "id"}
    extra = sorted(set(raw) - allowed)
    if extra:
        raise GateError(f"gate has unknown field: {extra[0]!r}")
    # 词表字段约定：world.fact_equals 用 key；其余用 id；value 一律必填。
    # affection.score 的 value 是最低分阈值（达到才放行；分数未知 = 不放行）。
    gate = {"type": gate_type, "value": raw.get("value")}
    if gate_type == "world.fact_equals":
        gate["key"] = str(raw.get("key") or "")
        if not gate["key"]:
            raise GateError("world.fact_equals requires key")
    elif gate_type == "affection.score":
        gate["id"] = str(raw.get("id") or "")
        if not gate["id"]:
            raise GateError("affection.score requires id")
        threshold = raw.get("value")
        if type(threshold) is not int or not -100 <= threshold <= 100:
            raise GateError(
                f"affection.score value must be an integer from -100 to 100: {threshold!r}"
            )
    elif gate_type in ("adventure.milestone", "adventure.objective_status", "rules.item_possession", "rules.outcome", "rules.party_level"):
        gate["id"] = str(raw.get("id") or "")
        if not gate["id"]:
            raise GateError(f"{gate_type} requires id")
    else:
        gate["id"] = str(raw.get("id") or "")
        if not gate["id"]:
            raise GateError(f"{gate_type} requires id")
    return gate


def validate_gates(raw: Any, *, label: str) -> list[dict[str, Any]]:
    """Validate a transition's conditions list (bounded, all-or-nothing)."""

    if raw is None:
        return []
    if not isinstance(raw, list):
        raise GateError(f"{label} conditions must be an array")
    if len(raw) > MAX_GATES_PER_TRANSITION:
        raise GateError(f"{label} conditions exceed {MAX_GATES_PER_TRANSITION}")
    return [validate_gate(gate) for gate in raw]


__all__ = [
    "GATE_TYPES",
    "MAX_GATES_PER_TRANSITION",
    "GateError",
    "validate_gate",
    "validate_gates",
]

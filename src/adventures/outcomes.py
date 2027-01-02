"""Adventure outcome declarations → authority intents (ADV2-04, 母方案 §26/§120).

Adventure **不写 authority**（§26）：它只声明 *Outcome Proposal*；本模块把
声明转换为四类 intent，交由既有权威路径执行：

\`\`\`text
{"type": "world_op", ...}        → world ops（engine apply_world_ops 应用）
{"type": "item_reward", ...}     → DNDMOD-03 reward intent（proposal 权威路径）
{"type": "currency_reward", ...} → 规则中立 currency_grant reward intent（proposal 权威路径）
{"type": "progress_event", ...}  → Adventure progress 事件（ADV2-06 进度模型）
{"type": "reveal", ...}          → 手牌/世界事实公开记录（本局 progress 权威路径）
\`\`\`

边界：

- 本模块是**纯声明层**：不碰 GameInstance、不写世界、不发奖励；"是否执行、
  如何执行"由调用方在权威事务内决定（与 DNDMOD-03 的 reward 桥同一分工）。
- world_op 载荷在结构层只校验"有 op 名"；完整校验由唯一写入口
  apply_world_ops fail closed 把关（单一真值，不复制 op 词表）。
- 未知 outcome 类型 / 未知字段 fail closed（防模组偷偷发明新效果类型）。
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

OUTCOME_TYPES = ("world_op", "item_reward", "currency_reward", "progress_event", "reveal")
# R3b-4：失败/关闭终态只允许世界事实与受控进度/揭示后果；禁止发奖与完成转移。
CLOSE_OUTCOME_TYPES = ("world_op", "progress_event", "reveal")

REVEAL_KINDS = ("handout", "fact")
MAX_REVEAL_AUDIENCE_UIDS = 16
MAX_ITEM_REWARD_QUANTITY = 999
# Mirrors economy MAX_ECONOMY_AMOUNT without importing engine currency internals
# into the rule-neutral adventure declaration layer.
MAX_CURRENCY_REWARD_AMOUNT = 10_000_000

_HANDOUT_REF_RE = re.compile(r"^handout:[a-z0-9][a-z0-9_.-]{0,119}$")
_FACT_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$")

# item_reward → reward intent 的转换器由调用方注入（D&D 实现在
# src.rulesets.dnd2024.content.rewards；依赖方向 adventures ⇏ rulesets，
# 见 tests/architecture/test_dependencies.py）。

_PROGRESS_EVENT_KINDS = (
    "node_completed",
    "objective_completed",
    "milestone_reached",
)


class OutcomeError(ValueError):
    """An adventure outcome declaration is invalid: fail closed."""


def validate_outcome(raw: Any) -> dict[str, Any]:
    """Validate one outcome declaration and return it unchanged."""

    if not isinstance(raw, dict):
        raise OutcomeError("outcome must be an object")
    outcome_type = str(raw.get("type") or "")
    if outcome_type not in OUTCOME_TYPES:
        raise OutcomeError(f"outcome type is not supported: {outcome_type!r}")
    if outcome_type == "world_op":
        op = raw.get("op")
        if not isinstance(op, dict) or not str(op.get("op") or ""):
            raise OutcomeError("world_op outcome requires an op payload")
        return {"type": outcome_type, "op": dict(op)}
    if outcome_type == "item_reward":
        extra = sorted(set(raw) - {"type", "ref", "quantity", "recipient_uid"})
        if extra:
            raise OutcomeError(f"item_reward outcome has unknown field: {extra[0]!r}")
        if not raw.get("ref"):
            raise OutcomeError("item_reward outcome requires ref")
        validated_reward: dict[str, Any] = {
            "type": outcome_type,
            "ref": raw.get("ref"),
            "recipient_uid": str(raw.get("recipient_uid") or ""),
        }
        if "quantity" in raw:
            quantity = raw["quantity"]
            if (
                isinstance(quantity, bool)
                or not isinstance(quantity, int)
                or not 1 <= quantity <= MAX_ITEM_REWARD_QUANTITY
            ):
                raise OutcomeError(
                    f"item_reward quantity must be an integer in 1..{MAX_ITEM_REWARD_QUANTITY}"
                )
            validated_reward["quantity"] = quantity
        return validated_reward
    if outcome_type == "currency_reward":
        extra = sorted(set(raw) - {"type", "amount", "recipient_uid"})
        if extra:
            raise OutcomeError(f"currency_reward outcome has unknown field: {extra[0]!r}")
        amount = raw.get("amount")
        if (
            isinstance(amount, bool)
            or not isinstance(amount, int)
            or not 1 <= amount <= MAX_CURRENCY_REWARD_AMOUNT
        ):
            raise OutcomeError(
                f"currency_reward amount must be a positive integer <= {MAX_CURRENCY_REWARD_AMOUNT}"
            )
        # Rule-neutral positive integer amount; the ruleset/settlement layer owns
        # what currency unit this amount denotes (D&D: whole gold coins).
        return {
            "type": outcome_type,
            "amount": amount,
            "recipient_uid": str(raw.get("recipient_uid") or ""),
        }
    if outcome_type == "reveal":
        extra = sorted(set(raw) - {"type", "kind", "ref", "audience"})
        if extra:
            raise OutcomeError(f"reveal outcome has unknown field: {extra[0]!r}")
        kind = raw.get("kind")
        if kind not in REVEAL_KINDS:
            raise OutcomeError(f"reveal kind is invalid: {kind!r}")
        ref = raw.get("ref")
        if not isinstance(ref, str) or not ref:
            raise OutcomeError("reveal outcome requires ref")
        if kind == "handout" and not _HANDOUT_REF_RE.fullmatch(ref):
            raise OutcomeError(f"handout reveal ref is invalid: {ref!r}")
        if kind == "fact" and not _FACT_KEY_RE.fullmatch(ref):
            raise OutcomeError(f"fact reveal ref is invalid: {ref!r}")
        audience = _validate_reveal_audience(raw.get("audience", "party"))
        if kind == "fact" and audience != "party":
            raise OutcomeError("fact reveals require the party audience")
        return {
            "type": outcome_type,
            "kind": kind,
            "ref": ref,
            "audience": audience,
        }
    extra = sorted(set(raw) - {"type", "kind", "id"})
    if extra:
        raise OutcomeError(f"progress_event outcome has unknown field: {extra[0]!r}")
    kind = str(raw.get("kind") or "")
    if kind not in _PROGRESS_EVENT_KINDS:
        raise OutcomeError(f"progress event kind is invalid: {kind!r}")
    return {
        "type": outcome_type,
        "kind": kind,
        "id": str(raw.get("id") or ""),
    }


def _validate_reveal_audience(value: Any) -> Any:
    if value == "party":
        return "party"
    if not isinstance(value, list):
        raise OutcomeError(f"reveal audience is invalid: {value!r}")
    uids: set[str] = set()
    for item in value:
        if not isinstance(item, str) or not item or item != item.strip() or len(item) > 64:
            raise OutcomeError(f"reveal audience uid is invalid: {item!r}")
        uids.add(item)
    if not uids:
        raise OutcomeError("reveal audience must not be empty")
    if len(uids) > MAX_REVEAL_AUDIENCE_UIDS:
        raise OutcomeError(
            f"reveal audience exceeds {MAX_REVEAL_AUDIENCE_UIDS} uids"
        )
    return sorted(uids)


def outcomes_to_intents(
    outcomes: list[dict[str, Any]] | None,
    *,
    reward_converter: Callable[[Any, str, str], dict[str, Any]] | None = None,
    default_source: str,
    recipient_uid: str = "",
) -> dict[str, list[dict[str, Any]]]:
    """Convert outcome declarations into authority intents.

    Returns ``{"world_ops": [...], "reward_intents": [...],
    "progress_events": [...], "reveal_intents": [...]}``。world_ops 的完整校验
    在唯一写入口；item_reward 经注入的 ``reward_converter(ref, default_source, recipient)``
    转换（D&D 实现传入 DNDMOD-03 桥；converter 缺席时 fail closed——
    本模块不 import 具体 ruleset，保持 adventures 规则无关）。
    """

    world_ops: list[dict[str, Any]] = []
    reward_intents: list[dict[str, Any]] = []
    progress_events: list[dict[str, Any]] = []
    reveal_intents: list[dict[str, Any]] = []
    for raw in outcomes or []:
        outcome = validate_outcome(raw)
        outcome_type = outcome["type"]
        if outcome_type == "world_op":
            world_ops.append(outcome["op"])
        elif outcome_type == "item_reward":
            if reward_converter is None:
                raise OutcomeError("item_reward requires a reward converter")
            intent = dict(reward_converter(
                outcome["ref"],
                default_source,
                outcome["recipient_uid"] or recipient_uid,
            ))
            if "quantity" in outcome:
                intent["quantity"] = outcome["quantity"]
            reward_intents.append(intent)
        elif outcome_type == "currency_reward":
            reward_intents.append({
                "kind": "currency_grant",
                "amount": outcome["amount"],
                "recipient_uid": outcome["recipient_uid"] or recipient_uid,
            })
        elif outcome_type == "reveal":
            audience = outcome["audience"]
            reveal_intents.append({
                "kind": outcome["kind"],
                "ref": outcome["ref"],
                "audience": list(audience) if isinstance(audience, list) else audience,
            })
        else:
            progress_events.append({
                "kind": outcome["kind"],
                "id": outcome["id"],
            })
    return {
        "world_ops": world_ops,
        "reward_intents": reward_intents,
        "progress_events": progress_events,
        "reveal_intents": reveal_intents,
    }


def validate_close_outcome(raw: Any) -> dict[str, Any]:
    """Validate one ``on_close`` declaration; rewards and grants are forbidden."""

    cleaned = validate_outcome(raw)
    if cleaned["type"] not in CLOSE_OUTCOME_TYPES:
        raise OutcomeError(f"on_close does not allow outcome type: {cleaned['type']!r}")
    return cleaned


__all__ = [
    "CLOSE_OUTCOME_TYPES", "MAX_CURRENCY_REWARD_AMOUNT", "MAX_ITEM_REWARD_QUANTITY",
    "MAX_REVEAL_AUDIENCE_UIDS", "OUTCOME_TYPES", "REVEAL_KINDS",
    "OutcomeError", "outcomes_to_intents", "validate_close_outcome", "validate_outcome",
]

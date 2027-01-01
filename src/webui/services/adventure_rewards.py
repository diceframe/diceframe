"""Adapt adventure item and currency reward intents to the proposal authority."""

from __future__ import annotations

import math
from typing import Any

from src.engine.currency.constants import MAX_ECONOMY_AMOUNT
from src.engine.economy import queue_proposal

_REASON = "冒险奖励"
_MAX_QUANTITY = 999


def _item_quantity(intent: dict[str, Any]) -> int | None:
    if "quantity" not in intent:
        return None
    value = intent.get("quantity")
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= _MAX_QUANTITY:
        raise ValueError(f"adventure reward quantity must be an integer in 1..{_MAX_QUANTITY}")
    return value


def _unit_value(intent: dict[str, Any]) -> int | float | None:
    value = intent.get("unit_value")
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError("adventure reward unit_value must be a non-negative finite number")
    return value


def queue_adventure_reward_intents(
    instance: Any, intents: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """FIX-08 §10 步骤 12：adventure item/currency reward → 既有奖励提案权威。

    Adventure 的 ``item_reward`` / ``currency_reward`` 只声明"该给什么"（reward
    intent）；发放必须走既有 proposal/settlement 权威，**绝不直接写 inventory 或
    货币**：``kind="reward"``、``approval_policy="gm"`` → 提案 pending，GM 用既有
    的支付确认路径结算，物品才由 ``characters.grant_reward`` 写入角色卡，货币由
    economy 权威入账（带 before-image，整轮回滚可还原）。

    分组与幂等：按 ``recipient_uid`` 分组各建一条提案（同一接收者的物品与货币
    合并进同一条，货币数量累加）；入队前校验接收者属于本局席位（``instance.players``，
    结算层 ``resolve_proposal`` 亦二次把关）。``source_ref`` 纳入来源节点标识
    （intent 上的 ``source_node_id``，缺省沿用纯内容旧形状），保证同一节点完成
    重放幂等、不同节点发同样奖励不会互相吞并。
    """

    groups: dict[str, dict[str, Any]] = {}
    for intent in intents or []:
        kind = str(intent.get("kind") or "")
        if kind not in ("item_grant", "currency_grant"):
            continue
        recipient_uid = str(intent.get("recipient_uid") or "")
        if not recipient_uid:
            raise ValueError("adventure reward intent has no recipient")
        if recipient_uid not in instance.players:
            raise ValueError("adventure reward recipient is not part of the current game")

        group = groups.setdefault(
            recipient_uid,
            {"amount": 0, "rewards": [], "tokens": set(), "node_ids": set()},
        )
        node_id = str(intent.get("source_node_id") or "")
        if node_id:
            group["node_ids"].add(node_id)

        if kind == "currency_grant":
            amount = intent.get("amount")
            if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
                raise ValueError("adventure currency reward amount must be a positive integer")
            group["amount"] += amount
            if group["amount"] > MAX_ECONOMY_AMOUNT:
                raise ValueError("adventure currency reward amount exceeds proposal limit")
            continue

        name = str(intent.get("name") or "")
        if not name.strip():
            continue
        reward: dict[str, Any] = {
            "name": name,
            "category": str(intent.get("category") or ""),
        }
        # 身份映射与价值/数量都是随奖励透传给既有 grant_reward 的 metadata：
        # 通用 webui 层不解释规则含义；缺省时不落键以保持旧提案形状。
        item_ref = str(intent.get("item_ref") or "")
        if item_ref:
            reward["item_ref"] = item_ref
        base_item_ref = str(intent.get("base_item_ref") or "")
        if base_item_ref:
            reward["base_item_ref"] = base_item_ref
        qty = _item_quantity(intent)
        if qty is not None:
            reward["qty"] = qty
        unit_value = _unit_value(intent)
        if unit_value is not None:
            reward["unit_value"] = unit_value
        group["rewards"].append(reward)
        raw_ref = intent.get("ref")
        ref_info: dict[str, Any] = raw_ref if isinstance(raw_ref, dict) else {}
        group["tokens"].add(f"{ref_info.get('source', '')}:{ref_info.get('id', '')}")
        group["tokens"].add(name)

    queued: list[dict[str, Any]] = []
    for recipient_uid in sorted(groups):
        group = groups[recipient_uid]
        if group["amount"] == 0 and not group["rewards"]:
            continue
        token_values = sorted(group["tokens"])
        if group["amount"]:
            token_values.append(f"currency:{group['amount']}")
        tokens = "|".join(token_values)
        scope = ",".join(sorted(group["node_ids"]))
        source_ref = (
            f"adventure_reward:{scope}:{recipient_uid}:{tokens}"
            if scope
            else f"adventure_reward:{recipient_uid}:{tokens}"
        )
        proposal = queue_proposal(
            instance,
            kind="reward",
            amount=group["amount"],
            recipient_uid=recipient_uid,
            reason=_REASON,
            source="adventure",
            source_ref=source_ref,
            approval_policy="gm",
            rewards=group["rewards"],
            visibility="party",
        )
        queued.append({
            "proposal_id": str(proposal.get("id") or ""),
            "status": str(proposal.get("status") or ""),
            "kind": "reward",
        })
    return queued

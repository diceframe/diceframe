"""S0-SP10：状态授予的动词，投影成可用动作行。

怪物把"用附赠动作做 Disengage"写在自己的 stat block 里（S0-MM10A），那份声明
由 `availability` 的 enemy 分支翻译成动作行。法术没有 `actions` 列表，却同样可以
授权一个动词——Expeditious Retreat 的"附赠动作 Dash"。这里翻译的是**同一份
声明**，所以两种来源的投影形状逐字相同：`type` 是客户端真能发的动词，
`action_id` 指向声明，`cost` 说明花哪个池。

放在模块级函数而不是 availability 的 mixin 方法里：它不持有引擎状态，只读目录
与视图，而 `availability.py` 已经在体积棘轮的上限附近——把 60 行投影逻辑塞回去
会让它越界，于是"加一条法术"就必须顺手改基线。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


def granted_action_rows(
    catalog: Any,
    actor: dict[str, Any],
    *,
    current: str,
    version: int,
    economy: dict[str, Any],
    hide_gate: Callable[[], dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """一具带着状态的身体，能发哪些"状态给的"动作。

    门禁按**池子**判：附赠动作有剩才列附赠动作的行，动作有剩才列动作的行。
    stat block 那条通路（S0-MM9A/MM10A）读的是 `has_action` 谓词，两者答案
    在"动作还剩几个"这一点上一致，但不是同一份代码——把它当同一个函数用之前
    先看 §8.4 那条未决记录。一条状态给的是某个池上的动词，与别的池花没花无关。

    ``hide_gate`` 只在声明里出现 ``hide`` 时被调用：转换不改变 Hide 的前提，
    没有遮蔽/掩护照样要标成不可用。传 ``None`` 表示调用方没有这项查询能力，
    此时不额外判断（结算仍会拒）。
    """

    bonus = int(economy.get("bonus_action", 0) or 0)
    action = int(economy.get("action", 0) or 0)
    if bonus < 1 and action < 1:
        return []
    rows: list[dict[str, Any]] = []
    for code, entry in (actor.get("conditions") or {}).items():
        if not isinstance(entry, dict):
            continue
        declared = catalog.effects.get(str(code)) or {}
        for row in declared.get("convert_actions") or []:
            if not isinstance(row, dict):
                continue
            cost = str(row.get("cost") or "action")
            if cost == "bonus_action" and bonus < 1:
                continue
            if cost == "action" and action < 1:
                continue
            # 标签只在声明没给 `name` 时生成；生成了就必须说清花的是哪个池，
            # 否则一条花动作的行会被读成附赠动作。声明给了 `name` 就照抄——
            # 那是写法条的人挑的字。
            suffix = "" if cost == "action" else " (Bonus Action)"
            for verb in row.get("grants") or []:
                item: dict[str, Any] = {
                    "type": str(verb),
                    "label": str(
                        row.get("name")
                        or f"{str(verb).replace('_', ' ').title()}{suffix}"
                    ),
                    "actor_id": current,
                    "expected_version": version,
                    "action_id": str(row.get("id") or ""),
                }
                if cost != "action":
                    item["cost"] = cost
                if str(verb) == "hide" and hide_gate is not None:
                    gate = hide_gate()
                    item["available"] = bool(gate["allowed"])
                    item["unavailable_reason"] = str(gate["reason"])
                rows.append(item)
    return rows

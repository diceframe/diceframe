"""重试身份与熵的分界：哪些字段说明"问了什么"，哪一个只说明"哪只手按的"。

这个模块刻意不 import 任何东西。它要同时被骰子模块（`dice_commit`）和规则集侧
的身份计算（`rulesets/events.py`、`rulesets/sequential_actions.py`、
`rulesets/remote_adapter.py`）引用；任何一条 import 边都会把它们连成环。

判据一句话：**身份回答"问了什么"。** `entropy` / `entropy_source` 回答的是"哪只手
按的"，所以任何重试身份（批次 id、计划摘要、收据载荷）都必须把它们剔除。剔不干净
不是数据错乱，是两种更糟的失败：

* 批次 id 变了 ⇒ 引擎判 `INTENT_ID_CONFLICT`，一次正常网络重试变成一次失败的行动；
* 计划摘要变了 ⇒ 重试不再命中收据，**重新掷骰**，玩家白得一次。
"""

from __future__ import annotations

#: 只描述熵来源的字段。加字段时问一句：它会不会因为"重试"而变？会，就别留。
ENTROPY_KEYS = frozenset({"entropy", "entropy_source"})


def strip_entropy(payload: object) -> object:
    """Return ``payload`` without its entropy fields; non-dicts pass through."""

    if not isinstance(payload, dict):
        return payload
    return {
        key: value for key, value in payload.items()
        if key not in ENTROPY_KEYS
    }

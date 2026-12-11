"""Stable 的 1d4 小时苏醒：掷一次骰，折算成绝对分钟。

2024 / SRD 5.2.1：Stable 的生物在 1d4 小时后恢复 1 点生命值。

**这个骰子必须在"变成 stable"的那一刻掷**，不是等到时间推进时补算：

- 那三个产生点都在战斗或行动解析里，有 rng、有实例、玩家正看着——掷在此处，
  玩家当场就知道"他几小时后会醒"，可以据此决定治疗还是等；
- 骰值随事件入账，重放同一批事件不会重掷；
- 若等到推进时才掷，一次跨六天的旅程要在某个结算点回头补掷一堆骰子，而玩家
  在那几小时里没有任何决策依据。

``wakes_at`` 用绝对分钟而不是"几小时后"：重放时直接写同一个值就是确定性的，
相对分钟还要再解释一次"从哪一刻起算"。
"""

from __future__ import annotations

from typing import Any


def stable_wake(now_minutes: int, rng: Any) -> dict[str, int]:
    """掷 1d4 小时，返回要并进 stable 事件的两个键。

    ``wake_roll`` 是骰面（给玩家看的那一面），``wakes_at`` 是绝对分钟（结算器
    唯一需要读的数）。两者一起存：只存到期时刻会让日志里看不到骰子，只存骰面
    则每次读都要再算一遍基准。
    """

    rolls = int(rng.randint(1, 4))
    return {"wake_roll": rolls, "wakes_at": int(now_minutes) + 60 * rolls}


__all__ = ["stable_wake"]

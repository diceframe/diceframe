"""角色侧的时间语义：时钟走过某个时刻时，谁该改变状态。

`advance_world_time` 结算的是**世界**（facts / scheduled_events / processes），
它够不到角色：`world_state.EVENT_OP_KINDS` 只允许定时事件改事实，角色 sheet 也
不在 world_state 里。所以「stable 的 1d4 小时到点」这类语义必须由这一层补上，
且必须挂在同一条时间推进上——否则会出现两套时钟：世界往前走了六天，队友还
停在他倒下的那一分钟。

**为什么直接写 sheet，而不是发一个事件批次**：结算发生在 `advance_game_time`
内部，而旅行/休息的 own batch 还没提交，此时 `ruleset_runtime.state` 的
``version`` 与 ledger 末尾不同步——在这里发批次会抢版本号（实测：state 说 0、
ledger 说 1，直接被 ``EventBatchError`` 拒绝）。所以沿用休息服务的既有形态：
改 sheet + `ruleset_operation_log` 幂等，不进 ledger。这与营地长休同款局限，
补偿手段也相同。

目前只有一条语义：stable 的 1d4 小时后恢复 1 HP。
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

#: 写进 `ruleset_operation_log` 的 kind。同一 (uid, wakes_at) 只结算一次。
OPERATION_KIND = "stable_wake"


def due_wakes(instance: Any, target_minutes: int) -> list[tuple[int, str]]:
    """``(wakes_at, uid)``，只取已经到期的 stable，按时刻再按 uid 排序。

    没有 ``wakes_at`` 的 stable 不参与：那是本字段出现之前的旧状态，没有起点
    就无法诚实地说「几小时后醒」，追溯补一个骰值等于凭空造一次掷骰。

    顺序按 ``(wakes_at, uid)``，不按字典序、不按调用顺序：同一片内可能有多人
    同时到期，「谁先醒」在状态上等价，在事件流里必须确定。
    """

    due: list[tuple[int, str]] = []
    for uid in getattr(instance, "players", {}) or {}:
        sheet = instance.get_character_sheet(uid) or {}
        canonical = sheet.get("ruleset_character") or {}
        stable = (canonical.get("conditions") or {}).get("stable")
        if not isinstance(stable, dict):
            continue
        wakes_at = stable.get("wakes_at")
        if isinstance(wakes_at, bool) or not isinstance(wakes_at, int):
            continue
        if wakes_at <= int(target_minutes):
            due.append((wakes_at, str(uid)))
    due.sort()
    return due


def settle_character_time(instance: Any, target_minutes: int) -> list[dict[str, Any]]:
    """把到期的 stable 结算成「醒来」，返回这次真正结算了谁。"""

    woken: list[dict[str, Any]] = []
    for wakes_at, uid in due_wakes(instance, target_minutes):
        sheet = instance.get_character_sheet(uid)
        if not isinstance(sheet, dict):
            continue
        canonical = deepcopy(sheet.get("ruleset_character") or {})
        revision = int(sheet.get("ruleset_revision", 0) or 0)
        raw_log = sheet.get("ruleset_operation_log")
        log = deepcopy(raw_log) if isinstance(raw_log, list) else []
        operation_id = f"{OPERATION_KIND}:{uid}:{wakes_at}"
        if any(
            isinstance(entry, dict) and entry.get("operation_id") == operation_id
            for entry in log
        ):
            continue
        conditions = canonical.setdefault("conditions", {})
        roll = int((conditions.get("stable") or {}).get("wake_roll", 0) or 0)
        resources = canonical.setdefault("resources", {})
        # 规则是"恢复 1 点生命值"，不是"回满"：回满是长休的事。
        hp = int(resources.get("hp", 0) or 0) + 1
        maximum = int(resources.get("max_hp", 0) or 0)
        resources["hp"] = min(maximum, hp) if maximum > 0 else hp
        for code in ("dead", "unconscious", "stable", "death_saves"):
            conditions.pop(code, None)
        # `dead` 也一起清：能走到这里的 stable 本来就意味着还没死；真的死了的人
        # 不该挂着 stable（死亡豁免三次失败时 reducer 已按 dead 处理）。
        updated = deepcopy(sheet)
        updated["ruleset_character"] = canonical
        updated["ruleset_revision"] = revision + 1
        log.append({
            "operation_id": operation_id,
            "kind": OPERATION_KIND,
            "wakes_at": wakes_at,
            "wake_roll": roll,
            "revision": revision + 1,
        })
        updated["ruleset_operation_log"] = log[-32:]
        # `put_player` 收的是整条玩家记录（`character_sheet` 只是它的一部分）；
        # 传 sheet 会让下一次 `get_character_sheet` 找不到 `ruleset_character`。
        player = deepcopy(instance.players[uid])
        player["character_sheet"] = updated
        instance.put_player(uid, player)
        woken.append({
            "uid": uid, "wakes_at": wakes_at, "wake_roll": roll, "hp": resources["hp"],
        })
    return woken


__all__ = ["OPERATION_KIND", "due_wakes", "settle_character_time"]

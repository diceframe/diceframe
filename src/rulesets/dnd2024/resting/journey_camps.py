"""营地走完时的那次长休：几何由旅程给，恢复由休息引擎给。

`exploration/travel.py` 早就算出了每个营地的窗口（``CAMP_MINUTES = 960``），
但没有任何人拿它换恢复——营地是时间，恢复一直没人认领。这个模块补那一步，
并且只做两件不越界的事：

- **几何**：哪些营地被真正走完。判定只有一句 ``camp_end <= until_walked``。
  长休是营地**后半段**（先扎营、吃饭、守夜，最后 8 小时睡觉，睡醒即拔营），
  所以「营地走完」与「长休完成」是同一件事，不需要算窗口起点——多一个能算
  错的数没有收益。
- **委托**：每次完成的长休都调 ``runtime.complete_rest(..., "long", ...)``。
  恢复的唯一权威仍是休息引擎；这里不实现任何规则数值，也不替玩家做长休里的
  选择（hunter options / Land / free cast / 形态 / 准备法术全部传默认）。

**每个走完的营地各结算一次，不合并。** ``complete_long_rest`` 里的力竭
``max(0, exhaustion - 1)`` 不幂等，5 个营地就是少 5 级；合并成一次会少减 4 级。
其余字段（HP、生命骰、法术位、充能）幂等，逐次结算只是多一些事件，不改结果。

``until_walked`` 必须是**纯旅程分钟**：halt 时 ``leg["minutes"]`` 含路上事件
耽误的时间，用它筛营地把停点往后推，会多算营地（J11 踩过一次）。
"""

from __future__ import annotations

import inspect
from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import Any

from src.engine.module_state import ModuleStateError
from src.engine.modules import module_selection as sel_mod
from src.rulesets.dnd2024.resting.rituals import RestError

#: 写进 `ruleset_operation_log` 的 kind。同一 (uid, 营地) 只结算一次。
OPERATION_KIND = "journey_rest"


def until_walked_minutes(leg: Mapping[str, Any]) -> int:
    """这次旅程**纯走路**走到了第几分钟；停点时用 ``halt.walked_minutes``。

    没有停点就是整段旅程（``leg["minutes"]`` 本身就是旅程分钟，含营地），
    有停点时才是两者之差——停点的 ``at`` 含路上事件耽误的时间，用它筛营地
    会把停点往后推，多算一个没走完的营地。停点缺 ``walked_minutes`` 时按
    停点分钟算：那是 halt 形状收敛前的旧事件，那时也还没有营地结算。
    """

    halt = leg.get("halt")
    if isinstance(halt, Mapping):
        walked = halt.get("walked_minutes")
        if isinstance(walked, int) and not isinstance(walked, bool) and walked >= 0:
            return walked
        at = halt.get("at")
        if isinstance(at, int) and not isinstance(at, bool) and at >= 0:
            return at
    return max(0, int(leg.get("minutes") or 0))


def camp_windows(
    camps: Sequence[Sequence[int]], until_walked: int,
) -> list[dict[str, int | bool]]:
    """每个营地加上「这次走完了吗」，顺序即地图上的顺序。"""

    windows: list[dict[str, int | bool]] = []
    for index, span in enumerate(camps or ()):
        start, end = int(span[0]), int(span[1])
        windows.append({
            "index": index,
            "start": start,
            "end": end,
            # 后半段口径：营地走完 = 长休完成。停在营地中间一律算未完成，
            # 与「长休被打断须重新开始」一致，取不超发方向。
            "completed": end <= int(until_walked),
        })
    return windows


def plan_camp_rests(
    runtime: Any,
    sheets: Mapping[str, dict[str, Any]],
    camps: Sequence[Sequence[int]],
    until_walked: int,
    *,
    operation_prefix: str,
    start_minute: int | None = None,
    instance: Any = None,
) -> dict[str, Any]:
    """算出营地恢复的落账计划，**不写任何状态**。

    返回 ``{"camps": [...], "sheets": {uid: updated}, "settled": [...],
    "skipped": [...], "events": [...], "rests": [...]}``。``settled`` 是真正
    落账的长休（``{"uid", "camp"}``）：走完了几个营地由 ``camps[].completed``
    表达，这两个数在多角色时要分开看。``rests`` 按结算顺序记录每次长休前
    的角色卡与 operation_id，供调用方在写回角色卡后登记溢出转赠等需要实例
    上下文的后续决策。调用方负责把 ``sheets`` 写回去（与休息服务同款：改
    sheet + ``ruleset_operation_log``，不进 ledger）。

    逐人独立：一个人的失败只进 ``skipped``，不影响其他人，也不中断旅程。
    """

    windows = camp_windows(camps, until_walked)
    done = [window for window in windows if window["completed"]]
    plan: dict[str, Any] = {
        "camps": windows, "sheets": {}, "settled": [], "skipped": [],
        "events": [], "rests": [],
    }
    # 没有长休入口的 ruleset 什么都不做：与 `_rest_duration` 的「未声明即无时间」
    # 同款，而不是替它编一套恢复。
    if not callable(getattr(runtime, "complete_rest", None)) or not done:
        return plan

    scoped_game = instance is not None and (
        getattr(instance, "allowed_package_ids", None) is not None
        or sel_mod.inspect_selection(instance).get("mode") in (
            sel_mod.MODE_EXPLICIT, sel_mod.MODE_PROTECTED_INVALID,
        )
    )

    for uid in sorted(sheets):
        sheet = sheets[uid]
        for window in done:
            operation_id = f"{operation_prefix}:{window['index']}"
            if _already_settled(sheet, operation_id):
                continue
            refusal = _refusal(sheet)
            if refusal is not None:
                plan["skipped"].append({
                    "uid": uid, "camp": window["index"], "reason": refusal,
                })
                continue
            before = deepcopy(sheet)
            try:
                kwargs: dict[str, Any] = {}
                rest_params = inspect.signature(runtime.complete_rest).parameters
                if (
                    isinstance(start_minute, int)
                    and not isinstance(start_minute, bool)
                    and "now_minute" in rest_params
                ):
                    kwargs["now_minute"] = start_minute + int(window["end"])
                if "instance" in rest_params or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in rest_params.values()
                ):
                    kwargs["instance"] = instance
                result = runtime.complete_rest(None, sheet, "long", **kwargs)
            except ModuleStateError:
                # 显式局作用域错误必须回滚整段旅程，不能当成角色个人休息拒绝。
                raise
            except RestError as exc:
                plan["skipped"].append({
                    "uid": uid, "camp": window["index"],
                    "reason": _refusal_code(exc), "error": str(exc)[:200],
                })
                continue
            except ValueError as exc:
                # 显式局里非 RestError 的 ValueError 属于目录/参数异常而非规则拒绝；
                # legacy/无实例局保留历史 ValueError 跳过语义。
                if scoped_game:
                    raise
                plan["skipped"].append({
                    "uid": uid, "camp": window["index"],
                    "reason": _refusal_code(exc), "error": str(exc)[:200],
                })
                continue
            sheet = _landed(sheet, result, operation_id, window["index"])
            # 下一个营地要接着这一份改：覆盖，不是 setdefault——后者会把第二个
            # 营地的结果丢掉，而力竭是逐次递减的，丢掉就少减一级。
            plan["sheets"][uid] = sheet
            plan["settled"].append({"uid": uid, "camp": window["index"]})
            plan["rests"].append({
                "uid": uid, "before": before, "operation_id": operation_id,
            })
            plan["events"].extend(deepcopy(result.get("events") or []))
    return plan


def _already_settled(sheet: Mapping[str, Any], operation_id: str) -> bool:
    """第二道幂等：同一 (uid, 营地) 已经落过账就不再恢复。

    第一道在服务侧（``resolved["replayed"]`` 短路），但重复提交之外还可能发生
    「同一个 intent 分两次 commit」，所以票据要落在 sheet 自己身上。
    """

    raw = sheet.get("ruleset_operation_log")
    if not isinstance(raw, list):
        return False
    return any(
        isinstance(entry, dict) and entry.get("operation_id") == operation_id
        for entry in raw
    )


def _refusal(sheet: Mapping[str, Any]) -> str | None:
    """不用问引擎就知道必然被拒的情形，给一个稳定的 reason 码。"""

    canonical = sheet.get("ruleset_character")
    if not isinstance(canonical, dict):
        return "unbound"
    if (canonical.get("conditions") or {}).get("dead"):
        return "dead"
    return None


def _refusal_code(exc: ValueError) -> str:
    """`RestError` 的文案是我们自己引擎写的，所以可以据此把「没醒」与其它分开。

    只用于**标注**，判断本身仍由引擎做：硬编码一个 HP 下限到这里，就等于把
    ``minimum_hp`` 抄了第二份（正是 J12 §4.6 要修的那类债）。
    """

    return "hp" if "requires at least" in str(exc) else "rest_refused"


def _landed(
    sheet: Mapping[str, Any], result: Mapping[str, Any], operation_id: str, camp: int,
) -> dict[str, Any]:
    """一次长休的落账形状，与 ``ruleset_rest`` 的服务侧写入逐字段同款。"""

    updated = deepcopy(dict(sheet))
    updated.update(deepcopy(result["character"]))
    revision = int(sheet.get("ruleset_revision", 0) or 0) + 1
    updated["ruleset_revision"] = revision
    raw = sheet.get("ruleset_operation_log")
    log = deepcopy(raw) if isinstance(raw, list) else []
    log.append({
        "operation_id": operation_id,
        "kind": OPERATION_KIND,
        "rest": "long",
        "camp": int(camp),
        "events": deepcopy(result.get("events") or []),
        "revision": revision,
    })
    updated["ruleset_operation_log"] = log[-32:]
    return updated


def plan_leg_camps(
    runtime: Any, sheets: Mapping[str, dict[str, Any]], leg: Mapping[str, Any],
    operation_prefix: str, *, start_minute: int | None = None, instance: Any = None,
) -> dict[str, Any]:
    """一条旅程事件的营地计划：几何取自事件，恢复委托给运行时。

    这是组装层唯一要认识的名字——它把「旅程回执」翻译成 `plan_camp_rests` 的
    入参，其它地方（服务、API）都只见到这个函数。
    """

    return plan_camp_rests(
        runtime, sheets, leg.get("camps") or (),
        until_walked_minutes(leg), operation_prefix=operation_prefix,
        start_minute=start_minute, instance=instance,
    )


__all__ = [
    "OPERATION_KIND",
    "camp_windows",
    "plan_camp_rests",
    "plan_leg_camps",
    "until_walked_minutes",
]

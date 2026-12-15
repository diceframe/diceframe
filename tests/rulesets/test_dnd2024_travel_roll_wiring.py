"""S10：掷在旅行事务里，写进权威状态，由叙事层读出来。

这一层守的是接线，不是判据（判据在 ``rhythm`` 与 ``roll_leg`` 的用例里）：

1. **一次旅行掷满，结果进事件与状态。** 事件里的 ``rolled`` / ``triggered``
   与 ``halt`` 不是给人看的摘要，是 reducer 写 ``journey`` 的唯一来源。
2. **停点只有一个形状。** 不再有 ``hit`` / ``halted`` 两个键，也没有第二份"判定记录"。
3. **待确认的请求不关闭场景。** 拒绝开打、打完、什么也没打，队伍都还站在那儿；
   结束它只能靠显式的 ``travel.resume``。
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.travel_graph import parse_network
from src.rulesets.events import EventBatchError

from tests.rulesets.test_dnd2024_journey_travel import (
    RUNTIME,
    _instance,
    _intent,
    _map,
    _network,
)


class _Always:
    """A gate that always answers the same ``random()`` value.

    ``randint`` is the single d100. These cases are about the gate and the
    ledger, so the d100 is pinned to the last row (``crossroads_gallows``: no
    creatures, no time, one fact) instead of being scripted.
    """

    def __init__(self, value: float) -> None:
        self.value = value
        self.calls = 0

    def random(self) -> float:
        self.calls += 1
        return self.value

    def randint(self, minimum: int, maximum: int) -> int:
        return maximum


def _two_day_network():
    """48 hours of road: six travel days once camps are counted, six rolls."""

    return parse_network(
        ["pier", "far"],
        [{"from_ref": "pier", "to_ref": "far", "miles": 144, "surface": "road"}],
    )


def _completed(resolved):
    return next(
        item for item in resolved["event_batch"]["events"]
        if item["type"] == "dnd2024.travel.completed"
    )


def test_the_walk_records_every_roll() -> None:
    from src.webui.services import ruleset_travel

    instance = _instance("u1")
    rng = _Always(0.0)

    result = ruleset_travel.commit_travel(
        instance, RUNTIME, _intent("far"), rng, {"network": _two_day_network()},
    )

    assert result["ok"], result
    # 计划是六段，但第一段就命中：旅程停在那里，后面的段没有发生。
    assert result["journey"]["segments"] == 6
    assert result["journey"]["rolled"] == 1
    assert result["journey"]["triggered"] == 1
    # 一次闸门 + 一次 d100。（段内取点用 ``random()``，与闸门共用计数器。）
    assert rng.calls >= 2

    journey = ruleset_runtime.state(instance)["journey"]
    assert (journey["rolled"], journey["triggered"]) == (1, 1)
    assert set(journey) == {
        # ``scene_minutes`` 是停点欠下、还没进时钟的场景时间：它必须活过读档，
        # 否则续走时那笔账再也补不回来。``seen`` 记录已打开过的随机行 id。
        "segments", "rolled", "triggered", "destination", "halt", "scene_minutes",
        "seen",
    }
    halt = journey["halt"]
    # 停点只说"站在哪、场景是什么"；闸门的出处挂在回执（事件）上。
    assert set(halt) == {
        "at", "at_ref", "walked_minutes", "remaining_minutes", "destination",
        "transport", "pace", "scene_minutes", "scene", "edge",
    }
    assert (halt["transport"], halt["pace"], halt["scene_minutes"]) == ("foot", "normal", 0)
    assert result["travel"]["trigger"]["segment"] == 0


def test_a_quiet_walk_leaves_no_halt() -> None:
    from src.webui.services import ruleset_travel

    instance = _instance("u1")
    rng = _Always(0.99)

    result = ruleset_travel.commit_travel(
        instance, RUNTIME, _intent("far"), rng, {"network": _two_day_network()},
    )

    assert result["ok"], result
    journey = ruleset_runtime.state(instance)["journey"]
    # 不命中也要推进 rolled，否则下一拍会把同一条路再问一遍。
    assert (journey["rolled"], journey["triggered"]) == (6, 0)
    # 键仍在，值是 ``None``：读者不必区分"走到终点"与"旧存档没这个字段"。
    assert journey["halt"] is None
    assert "hit" not in journey


def test_a_halt_at_the_destination_with_road_left_is_refused() -> None:
    instance = _instance("u1")
    resolved = RUNTIME.resolve_intent(
        instance, _intent("beacon"), _Always(0.0),
        travel={
            "network": _network(), "origin": "pier",
            "start_minutes": 0, "markers": {},
        },
    )
    assert resolved["ok"], resolved
    batch = resolved["event_batch"]
    event = _completed(resolved)
    # 站在终点、却还剩路：两份账互相矛盾，拒绝而不是修补。
    event["halt"] = {
        **event["halt"], "at_ref": "beacon", "remaining_minutes": 30,
    }

    with pytest.raises(EventBatchError):
        RUNTIME.apply_event_batch(instance, batch)


def test_a_halt_with_a_string_minute_is_refused() -> None:
    instance = _instance("u1")
    resolved = RUNTIME.resolve_intent(
        instance, _intent("beacon"), _Always(0.0),
        travel={
            "network": _network(), "origin": "pier",
            "start_minutes": 0, "markers": {},
        },
    )
    assert resolved["ok"], resolved
    batch = resolved["event_batch"]
    event = _completed(resolved)
    event["halt"] = {**event["halt"], "at": "early"}

    with pytest.raises(EventBatchError):
        RUNTIME.apply_event_batch(instance, batch)


def test_a_pending_request_does_not_close_the_scene() -> None:
    """请求只是"问 GM 要不要打"，不是"把队伍从这里放走"。"""

    from src.webui.services import ruleset_travel

    instance = _instance("u1")
    assert ruleset_travel.commit_travel(
        instance, RUNTIME, _intent("beacon"), _Always(0.0), _map(),
    )["ok"]
    scene = ruleset_runtime.state(instance)["journey"]["halt"]["scene"]

    assert RUNTIME.apply_narrative_combat_signal(instance, "start", {})

    state = ruleset_runtime.state(instance)
    assert state["encounter_request"]["status"] == "pending"
    # 停点原封不动：结束场景是 ``travel.resume`` 的事，不归叙事信号。
    assert state["journey"]["halt"]["scene"] == scene
    assert state["journey"]["halt"]["scene"]["status"] == "open"

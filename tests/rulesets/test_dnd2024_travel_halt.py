"""J9：旅程是完整的，遭遇把它停在事发那一刻。

守五件事：

1. **时钟停在事发那一分钟**，不是目的地。
2. **位置是最后经过的节点**，不是编造的「路上」地点。
3. **只记走过的路**：没到过的边不算 known。
4. **`halt` 是一个开放场景**，不是快照；结束它只能靠显式 ``travel.resume``。
5. **旅程时间含营地**：48 小时行军是六天，不是两天。

这些用例不碰判据（在 ``rhythm`` 与 ``roll_leg`` 的用例里），只碰接线与写入。
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.travel_graph import parse_network
from src.engine.world_legality import actor_location_fact_key, edge_known_fact_key
from src.engine.world_state import apply_world_ops, clock_to_minutes, world_clock
from src.rulesets.events import EventBatchError
from src.webui.services import ruleset_travel

from tests.rulesets.test_dnd2024_journey_travel import (
    RUNTIME,
    _instance,
    _intent,
)


class _Scripted:
    """Gates and the moment draw, in the order the walk spends them."""

    def __init__(self, values: list[float], d100: list[int] | None = None) -> None:
        self.values = list(values)
        self.d100 = list(d100 or [])

    def random(self) -> float:
        return self.values.pop(0)

    def randint(self, minimum: int, maximum: int) -> int:
        return self.d100.pop(0) if self.d100 else 100  # empty_road


class _Quiet:
    def random(self) -> float:
        return 1.0

    def randint(self, minimum: int, maximum: int) -> int:
        return 100


def _line():
    """pier -> beacon -> mill, no shortcut: the walk must pass through beacon."""

    return parse_network(
        ["pier", "beacon", "mill"],
        [
            {"from_ref": "pier", "to_ref": "beacon", "miles": 3, "surface": "road"},
            {"from_ref": "beacon", "to_ref": "mill", "miles": 12, "surface": "road"},
        ],
    )


def _clock(instance) -> int:
    return clock_to_minutes(world_clock(instance.world_state))


def _set_clock(instance, total_minutes: int) -> None:
    apply_world_ops(instance, [{"op": "advance_time", "minutes": total_minutes}])


def _location(instance, uid: str = "u1") -> str:
    fact = (instance.world_state.get("facts") or {}).get(actor_location_fact_key(uid)) or {}
    return str(fact.get("value") or "")


def _known(instance, left: str, right: str) -> bool:
    fact = (instance.world_state.get("facts") or {}).get(edge_known_fact_key(left, right)) or {}
    return fact.get("value") is True


def _walk(instance, destination: str, rng):
    return ruleset_travel.commit_travel(
        instance, RUNTIME, _intent(destination), rng, {"network": _line(), "markers": {}},
    )


# ----------------------------------------------------------------------
# 停在事发那一刻
# ----------------------------------------------------------------------


def test_a_hit_stops_the_clock_at_that_minute() -> None:
    instance = _instance("u1")
    # 15 英里 = 300 分钟行军，一段（从 00:00 走到 05:00）。闸门命中后，
    # 第二次 random 是段内取点：0.5 × 299 ≈ 149，加 1 得 150 分钟。
    result = _walk(instance, "mill", _Scripted([0.0, 0.5]))

    assert result["ok"], result
    halt = result["journey"]["halt"]
    assert halt is not None
    assert halt["remaining_minutes"] > 0
    assert _clock(instance) == halt["at"]
    assert _clock(instance) == 150
    # 整程 300 分钟行军（3 + 12 英里）；取点在段内 150 分钟处，
    # 队伍已越过 beacon（60 分钟）但还没到 mill（300 分钟），所以停在 beacon。
    assert halt["at_ref"] == "beacon"
    assert _location(instance) == "beacon"


def test_only_the_walked_road_is_remembered() -> None:
    instance = _instance("u1")

    result = _walk(instance, "mill", _Scripted([0.0, 0.5]))

    assert result["ok"], result
    assert _known(instance, "pier", "beacon") is True
    assert _known(instance, "beacon", "mill") is False


def test_the_leg_still_carries_the_whole_route() -> None:
    instance = _instance("u1")

    result = _walk(instance, "mill", _Scripted([0.0, 0.5]))

    assert result["ok"], result
    # 计划路线不变：事件记的是整段旅程，只是时钟与位置走了一半。
    event = next(
        item for item in result["event_batch"]["events"]
        if item["type"] == "dnd2024.travel.completed"
    )
    assert event["route"] == ["pier", "beacon", "mill"]
    assert event["minutes"] == 150
    assert event["segments"] == 1
    assert event["halt"]["at"] == 150
    assert event["halt"]["at_ref"] == "beacon"
    # 闸门的出处不在停点里：停点是"站在哪"，不是"为什么站住"。
    assert "trigger" not in event["halt"]
    assert event["trigger"]["segment"] == 0


def test_the_scene_cost_is_not_charged_at_the_stop() -> None:
    """停在半路时，时钟只走到事发那一刻；场景自己的耗时留到 resume 再结算。

    S10 之前「路上出的事」会在段内悄悄把时钟往前推，于是停点的时间与场景的代价
    互相污染。现在一次停点只发生一件事：走到那里，站住，等桌面处理。
    """

    instance = _instance("u1")
    _set_clock(instance, 1320)
    before = _clock(instance)
    # 22:00 出发走 300 分钟：段 0 = [0,120)，段 1 = [120,300)。
    result = _walk(instance, "mill", _Scripted([0.99, 0.0, 0.5], d100=[50]))

    assert result["ok"], result
    halt = result["journey"]["halt"]
    # 段 1 内取点：120 + 1 + 0.5×178 ≈ 210 分钟处停下。
    assert halt["at"] == 210
    assert halt["at_ref"] == "beacon"
    assert halt["remaining_minutes"] == 90
    # 场景的耗时挂在回执上，没有提前进时钟。
    assert int(result["travel"]["scene_minutes"]) >= 0
    assert _clock(instance) == before + 210


def test_a_quiet_walk_has_no_halt() -> None:
    instance = _instance("u1")

    result = _walk(instance, "mill", _Quiet())

    assert result["ok"], result
    assert result["journey"]["halt"] is None
    assert _clock(instance) == 300
    assert _location(instance) == "mill"
    assert _known(instance, "beacon", "mill") is True


# ----------------------------------------------------------------------
# 段边界与营地
# ----------------------------------------------------------------------


def test_segment_bounds_match_the_count() -> None:
    from src.rulesets.dnd2024.exploration.journey import (
        journey_segments,
        segment_bounds,
    )

    for start, minutes in ((0, 60), (1320, 300), (480, 3120), (0, 1440), (0, 0)):
        bounds = segment_bounds(start, minutes)
        assert len(bounds) == journey_segments(start, minutes)
        assert bounds[0][0] == 0
        assert bounds[-1][1] == minutes
        for (_, high), (low, _) in zip(bounds, bounds[1:]):
            assert high == low


def test_a_walk_exactly_one_day_long_is_one_segment() -> None:
    from src.rulesets.dnd2024.exploration.journey import journey_segments

    # 旧口径把 1440 分钟算成两段：第二段长度为零，却仍掷一次。
    assert journey_segments(0, 1440) == 1


def test_nights_are_counted_as_days() -> None:
    from src.rulesets.dnd2024.exploration.journey import journey_segments

    # 48 小时行军 + 5 次营地 = 7680 分钟 = 6 天。
    assert journey_segments(0, 7680) == 6


# ----------------------------------------------------------------------
# 坏 halt 被拒绝
# ----------------------------------------------------------------------


def _completed(resolved):
    return next(
        item for item in resolved["event_batch"]["events"]
        if item["type"] == "dnd2024.travel.completed"
    )


def test_a_halt_past_the_walk_is_refused() -> None:
    instance = _instance("u1")
    resolved = RUNTIME.resolve_intent(
        instance, _intent("mill"), _Scripted([0.0, 0.5]),
        travel={"network": _line(), "origin": "pier", "start_minutes": 0, "markers": {}},
    )
    assert resolved["ok"], resolved
    event = _completed(resolved)
    event["halt"] = {
        **event["halt"], "at": 9999, "at_ref": "beacon", "remaining_minutes": 0,
    }

    with pytest.raises(EventBatchError):
        RUNTIME.apply_event_batch(instance, resolved["event_batch"])


def test_a_halt_without_a_place_is_refused() -> None:
    instance = _instance("u1")
    resolved = RUNTIME.resolve_intent(
        instance, _intent("mill"), _Scripted([0.0, 0.5]),
        travel={"network": _line(), "origin": "pier", "start_minutes": 0, "markers": {}},
    )
    assert resolved["ok"], resolved
    event = _completed(resolved)
    event["halt"] = {
        **event["halt"], "at": 1, "at_ref": "", "remaining_minutes": 299,
    }

    with pytest.raises(EventBatchError):
        RUNTIME.apply_event_batch(instance, resolved["event_batch"])


def test_a_halt_off_the_route_is_refused() -> None:
    instance = _instance("u1")
    resolved = RUNTIME.resolve_intent(
        instance, _intent("mill"), _Scripted([0.0, 0.5]),
        travel={"network": _line(), "origin": "pier", "start_minutes": 0, "markers": {}},
    )
    assert resolved["ok"], resolved
    event = _completed(resolved)
    # 位置若不在计划路线上，时钟说停在半路、位置却在别处：两份账互相矛盾。
    event["halt"] = {
        **event["halt"], "at": 150, "at_ref": "isle", "remaining_minutes": 150,
    }

    with pytest.raises(EventBatchError, match="not on the route"):
        RUNTIME.apply_event_batch(instance, resolved["event_batch"])


def test_a_halt_without_a_scene_is_refused() -> None:
    instance = _instance("u1")
    resolved = RUNTIME.resolve_intent(
        instance, _intent("mill"), _Scripted([0.0, 0.5]),
        travel={"network": _line(), "origin": "pier", "start_minutes": 0, "markers": {}},
    )
    assert resolved["ok"], resolved
    event = _completed(resolved)
    event["halt"].pop("scene")

    # 停点必须带着"队伍停在什么场景里"：一个只有分钟和地点的停点是快照，不是场景。
    with pytest.raises(EventBatchError, match="no scene"):
        RUNTIME.apply_event_batch(instance, resolved["event_batch"])


def test_the_halt_lands_in_the_replayed_state() -> None:
    instance = _instance("u1")

    result = _walk(instance, "mill", _Scripted([0.0, 0.5]))

    assert result["ok"], result
    journey = ruleset_runtime.state(instance)["journey"]
    halt = journey["halt"]
    assert halt["at"] == 150
    assert halt["at_ref"] == "beacon"
    assert halt["remaining_minutes"] == 150
    # 边内进度：beacon→mill 的 12 英里里走了 4.5，剩 7.5 英里 = 150 分钟。
    assert halt["edge"] == {
        "from": "beacon", "to": "mill",
        "walked_miles": 4.5, "walked_minutes": 90,
    }
    # 场景块只有身份、出处、题眼、在场者、地形、天色与状态：代价与写入在回执上。
    # ``terrain`` 是 S0-TERRAIN 加的：遇战编排只读得到停点里的这个场景，
    # 地形不在场就等于每一战都退回剧院图。空串是"这张表没说地形"。
    # ``night`` 是 M6b 加的：天色在掷出停点的那一刻定下来，不在开战时重算。
    assert set(halt["scene"]) == {
        "occurrence_id", "source", "id", "premise", "present", "terrain",
        "night", "status",
    }
    assert halt["scene"]["status"] == "open"
    assert halt["scene"]["terrain"] == "forest"
    # 02:30 落在夜间（06:00 之前），掷出的天色必须跟着停点落到投影里。
    assert halt["scene"]["night"] is True

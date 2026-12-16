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


# ----------------------------------------------------------------------
# 停点欠下的场景时间，由走出这个场景的那一程补扣
# ----------------------------------------------------------------------


def _stopped(instance):
    """Walk to mill and stop at the washed-out ford (240-minute scene)."""

    # 80 是 ``ford_washed_out`` 那一行（内容片重排后为 78–83）：pier→beacon→mill
    # 共 300 分钟，段内取点在 150 分钟处停下，剩 150 分钟的路。
    result = _walk(instance, "mill", _Scripted([0.0, 0.5], d100=[80]))
    assert result["ok"], result
    return result


def _walk_on(instance, destination: str, intent_id: str, version: int, rng):
    """Walk again as a fresh intent at the new version (only valid with no halt)."""

    return ruleset_travel.commit_travel(
        instance, RUNTIME,
        _intent(destination, intent_id=intent_id, expected_version=version),
        rng, {"network": _line(), "markers": {}},
    )


def _resume_on(instance, destination: str | None = None):
    """Leave the open scene the way the GM does: one explicit ``travel.resume``."""

    intent = {
        "intent_id": "travel-resume-2",
        "type": "travel.resume",
        "submitted_by": "gm",
        "actor_id": "player:u1",
        "expected_version": 1,
    }
    if destination is not None:
        intent["destination"] = destination
    return ruleset_travel.commit_resume(
        instance, RUNTIME, intent, _Quiet(), {"network": _line(), "markers": {}},
    )


def test_the_stop_hands_the_scene_time_to_the_snapshot() -> None:
    """停的那一刻不扣，但也不能丢：这笔账必须活到读档之后。

    时钟停在事发那一分钟，场景的 240 分钟还欠着；只在回执上写一遍而不入快照，
    读档就再也找不到它，那 240 分钟永久消失。
    """

    instance = _instance("u1")

    result = _stopped(instance)

    assert _clock(instance) == 150
    assert int(result["travel"]["scene_minutes"]) == 240
    journey = ruleset_runtime.state(instance)["journey"]
    assert journey["scene_minutes"] == 240


def test_the_next_walk_charges_the_scene_the_halt_left_open() -> None:
    """续走先补扣场景时间，再走剩下的路。两笔分开，各自可核对。

    合进 ``travel.minutes`` 会把「站着不动」算成「走得更慢」，而那个字段是
    英里数的价；这里要的是「时钟先走 240，再走 150」。
    """

    instance = _instance("u1")
    _stopped(instance)

    resumed = _resume_on(instance)

    assert resumed["ok"], resumed
    # 走路本身还是 12 − 4.5 = 7.5 英里 = 150 分钟，没有把场景时间摊进来。
    assert int(resumed["travel"]["minutes"]) == 150
    assert int(resumed["travel"]["scene_minutes"]) == 240
    assert _clock(instance) == 150 + 240 + 150
    # 账已结清：新快照不欠任何人时间。
    assert ruleset_runtime.state(instance)["journey"]["scene_minutes"] == 0


def test_the_scene_time_moves_the_hour_the_next_walk_departs() -> None:
    """段数按午夜切，所以「什么时候动身」必须含欠下的场景时间。

    23:50 停下、欠 240 分钟 = 03:50 才动身。按停在场景里的钟点算，这一程会被
    判成跨了午夜（两段、掷两次骰）；按真实动身时刻算，它一段就够。
    """

    instance = _instance("u1")
    # 19:50 出发：段 0 = [0, 250)（到午夜），段 1 = [250, 300)。取点 0.96 落在
    # 240 分处 = 23:50，剩 60 分钟的路。
    _set_clock(instance, 1190)
    stopped = _walk(instance, "mill", _Scripted([0.0, 0.96], d100=[80]))
    assert stopped["ok"], stopped
    assert stopped["journey"]["halt"]["at"] == 240
    assert stopped["journey"]["halt"]["remaining_minutes"] == 60
    assert _clock(instance) == 1430

    resumed = _resume_on(instance)

    assert resumed["ok"], resumed
    # 03:50 动身，走 60 分钟，一段：没有第二个旅行日可言。
    assert int(resumed["journey"]["segments"]) == 1
    assert _clock(instance) == 1430 + 240 + 60


def test_the_scene_debt_is_counted_once_when_the_walk_crosses_midnight() -> None:
    """欠下的 240 分钟只算一次：出发钟点 = 停点钟点 + 场景时间。

    停点 19:10、欠 240 → 23:10 动身，再走 60 分钟跨过午夜 = 两段。若把债务在
    ``travel_context`` 与续走规划里各加一次，出发会变成 03:10，同样的路只剩
    一段，跨午夜的骰子也少掷一次。
    """

    instance = _instance("u1")
    _set_clock(instance, 910)  # 15:10 出发，段 0 内 240 分处 = 19:10 停在涉水点
    stopped = _walk(instance, "mill", _Scripted([0.0, 0.8], d100=[80]))
    assert stopped["ok"], stopped
    assert _clock(instance) == 1150
    assert stopped["journey"]["halt"]["remaining_minutes"] == 60

    resumed = _resume_on(instance)

    assert resumed["ok"], resumed
    assert int(resumed["journey"]["segments"]) == 2
    assert _clock(instance) == 1150 + 240 + 60


def test_a_settled_scene_is_not_charged_again() -> None:
    """下一程不继承上一程的账：``scene_minutes`` 随快照整份替换，不是累加。"""

    instance = _instance("u1")
    _stopped(instance)
    assert _resume_on(instance)["ok"]

    back = _walk_on(instance, "pier", "travel-3", 2, _Quiet())

    assert back["ok"], back
    assert int(back["scene_settled"]) == 0
    # 补扣过一次的 240 没有再出现：只剩 mill→pier 的 300 分钟行军。
    assert _clock(instance) == 150 + 240 + 150 + 300


def test_a_repeated_walk_does_not_charge_the_scene_twice() -> None:
    """停点未关时普通旅行被拒，也不替任何旧意图补扣场景时间。

    场景时间的唯一出口是显式续走；再投一次普通旅行拿到的是
    ``journey_halted``，时钟与欠账都留在原地。
    """

    instance = _instance("u1")
    _stopped(instance)

    again = ruleset_travel.commit_travel(
        instance, RUNTIME, _intent("mill"), _Quiet(),
        {"network": _line(), "markers": {}},
    )

    assert again["ok"] is False and again["code"] == "journey_halted"
    assert _clock(instance) == 150
    assert ruleset_runtime.state(instance)["journey"]["scene_minutes"] == 240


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


def test_a_journey_cannot_owe_scene_time_without_a_scene() -> None:
    """没有停点就没有场景。一次走到终点的旅程欠时间，是账本自己在编场景。"""

    instance = _instance("u1")
    resolved = RUNTIME.resolve_intent(
        instance, _intent("mill"), _Quiet(),
        travel={"network": _line(), "origin": "pier", "start_minutes": 0, "markers": {}},
    )
    assert resolved["ok"], resolved
    event = _completed(resolved)
    # 走到终点的事件根本不带 ``halt``：没有停点就没有场景。
    assert "halt" not in event
    assert event["scene_minutes"] == 0
    event["scene_minutes"] = 60

    with pytest.raises(EventBatchError, match="cannot owe"):
        RUNTIME.apply_event_batch(instance, resolved["event_batch"])


def test_a_negative_scene_cost_is_refused() -> None:
    instance = _instance("u1")
    resolved = RUNTIME.resolve_intent(
        instance, _intent("mill"), _Scripted([0.0, 0.5], d100=[80]),
        travel={"network": _line(), "origin": "pier", "start_minutes": 0, "markers": {}},
    )
    assert resolved["ok"], resolved
    event = _completed(resolved)
    assert event["scene_minutes"] == 240
    event["scene_minutes"] = -1

    # 负数会让续走把时钟往回拨，等于用一次停点换时间。
    with pytest.raises(EventBatchError, match="scene minutes are invalid"):
        RUNTIME.apply_event_batch(instance, resolved["event_batch"])


def test_a_bad_halt_is_refused_before_an_invalid_scene_cost() -> None:
    """记录构建搬进 journey 后仍先校验停点，再校验场景耗时。"""

    instance = _instance("u1")
    resolved = RUNTIME.resolve_intent(
        instance, _intent("mill"), _Scripted([0.0, 0.5], d100=[80]),
        travel={"network": _line(), "origin": "pier", "start_minutes": 0, "markers": {}},
    )
    assert resolved["ok"], resolved
    event = _completed(resolved)
    event["halt"]["at_ref"] = "nowhere"
    event["scene_minutes"] = -1

    with pytest.raises(EventBatchError, match="not on the route"):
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
    # 纯旅程走了 150 分钟：这次 halt 没有路上事件耽误，所以与 ``at`` 同值。
    # 有耽误时它才是两者之差，营地按这个数筛（见 J12 §2.4）。
    assert halt["walked_minutes"] == 150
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
    # 合成路表里 ``default`` 是公共层：``_walk`` 没指定环境，森林层在 100 点
    # 没有自己的行，落到公共层的 ``crossroads_gallows``；地形记的是实际掷出行
    # 的那张表。
    assert halt["scene"]["terrain"] == "default"
    # 02:30 落在夜间（06:00 之前），掷出的天色必须跟着停点落到投影里。
    assert halt["scene"]["night"] is True

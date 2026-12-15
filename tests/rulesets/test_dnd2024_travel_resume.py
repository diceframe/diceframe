"""J11：停在边中间时，边内进度是账的一部分。

守四件事：

1. **停在边上要记下走了多少英里**，否则续行只能从节点重算，把走过的路再走一遍。
2. **续行只付剩下的路**：4.5 英里已经走过，就从 12 英里的边里扣掉。
3. **换路不折扣**：从同一个节点走别的路，那 4.5 英里买不到任何东西。
4. **英里在行军分钟上插值**，不在旅程分钟上：边内有营地时，睡过去的 16 小时
   不该被折算成走过的路。

用例只碰边内进度与续行计价；判据（取点、段数）在 ``test_dnd2024_travel_halt``。
"""

from __future__ import annotations

import pytest

from src.engine.travel_graph import parse_network
from src.engine.world_legality import actor_location_fact_key
from src.engine.world_state import apply_world_ops, clock_to_minutes, world_clock
from src.rulesets.dnd2024.exploration.travel import TravelError, plan_journey
from src.rulesets.dnd2024.exploration.travel_options import travel_options
from src.webui.services import ruleset_travel

from tests.rulesets.test_dnd2024_journey_travel import RUNTIME, _instance, _intent
from tests.rulesets.test_dnd2024_travel_halt import (
    _Quiet,
    _Scripted,
    _clock,
    _line,
    _location,
    _walk,
)


def _long_road():
    """pier -> mill, 40 miles of road: 800 marching minutes, so one camp."""

    return parse_network(
        ["pier", "mill"],
        [{"from_ref": "pier", "to_ref": "mill", "miles": 40, "surface": "road"}],
    )


def test_a_halt_records_the_miles_walked_into_the_edge() -> None:
    instance = _instance("u1")

    result = _walk(instance, "mill", _Scripted([0.0, 0.5]))

    assert result["ok"], result
    event = next(
        item for item in result["event_batch"]["events"]
        if item["type"] == "dnd2024.travel.completed"
    )
    # 15 英里 = 300 分钟；停在 150 分钟 = beacon（60 分钟）之后又走了 90 分钟，
    # 3 mph 即 4.5 英里。
    assert event["halt"]["edge"] == {
        "from": "beacon", "to": "mill",
        "walked_miles": 4.5, "walked_minutes": 90,
    }


def test_continuing_costs_only_the_road_left() -> None:
    """第二次旅行带着 resume：不是 240 分钟，而是剩下的 150。"""

    resolved = RUNTIME.resolve_intent(
        _instance("u1"), _intent("mill"), _Quiet(),
        travel={
            "network": _line(), "origin": "beacon", "start_minutes": 0,
            "markers": {},
            "resume": {"from": "beacon", "to": "mill", "walked_miles": 4.5},
        },
    )

    assert resolved["ok"], resolved
    event = next(
        item for item in resolved["event_batch"]["events"]
        if item["type"] == "dnd2024.travel.completed"
    )
    assert event["minutes"] == 150
    assert event["miles"] == 7.5
    assert event["route"] == ["beacon", "mill"]


def test_the_second_walk_picks_up_where_the_first_stopped() -> None:
    """停在半路后只有显式 resume 能续：从停点接着走，总时长回到 300。"""

    instance = _instance("u1")
    first = _walk(instance, "mill", _Scripted([0.0, 0.5]))
    assert first["ok"], first
    assert _location(instance) == "beacon"
    assert _clock(instance) == 150

    second = ruleset_travel.commit_resume(
        instance, RUNTIME,
        {
            "intent_id": "travel-resume-2", "type": "travel.resume",
            "submitted_by": "gm", "actor_id": "player:u1", "expected_version": 1,
        },
        _Quiet(), {"network": _line(), "markers": {}},
    )

    assert second["ok"], second
    assert second["travel"]["minutes"] == 150
    assert _location(instance) == "mill"
    assert _clock(instance) == 300


def test_a_different_road_gets_no_discount() -> None:
    """从 beacon 回 pier 只走 3 英里：朝 mill 的那 4.5 英里不抵账。"""

    resolved = RUNTIME.resolve_intent(
        _instance("u1"), _intent("pier"), _Quiet(),
        travel={
            "network": _line(), "origin": "beacon", "start_minutes": 0,
            "markers": {},
            "resume": {"from": "beacon", "to": "mill", "walked_miles": 4.5},
        },
    )

    assert resolved["ok"], resolved
    event = next(
        item for item in resolved["event_batch"]["events"]
        if item["type"] == "dnd2024.travel.completed"
    )
    assert event["minutes"] == 60
    assert event["miles"] == 3.0


def test_a_halt_on_a_node_carries_no_edge() -> None:
    """正好停在 beacon 上：没有进度可续，不写一个 0 英里的边。"""

    instance = _instance("u1")
    # 段 [0,300) 内取点：0.199 × 299 ≈ 59.5 → at = 1 + 59 = 60，正好是 beacon。
    result = _walk(instance, "mill", _Scripted([0.0, 0.199]))

    assert result["ok"], result
    halt = result["journey"]["halt"]
    assert halt["at"] == 60
    assert halt["at_ref"] == "beacon"
    assert "edge" not in halt


def test_a_stop_inside_a_camp_does_not_add_miles() -> None:
    """40 英里 = 800 分钟行军，480 分钟后扎营；停在营地中间仍只走了 24 英里。"""

    instance = _instance("u1")
    # 段 [0,1440)：0.5 × 1439 ≈ 719 → at = 720，落在营地 [480, 1440) 里。
    resolved = RUNTIME.resolve_intent(
        instance, _intent("mill"), _Scripted([0.0, 0.5]),
        travel={"network": _long_road(), "origin": "pier", "start_minutes": 0,
                "markers": {}},
    )

    assert resolved["ok"], resolved
    event = next(
        item for item in resolved["event_batch"]["events"]
        if item["type"] == "dnd2024.travel.completed"
    )
    halt = event["halt"]
    assert halt["at"] == 720
    # 营地不产生里程：行军分钟仍是 480，24 英里，而不是按旅程时间折算的 32.7。
    assert halt["edge"] == {
        "from": "pier", "to": "mill",
        "walked_miles": 24.0, "walked_minutes": 480,
    }


def test_a_resume_past_the_end_of_the_edge_is_refused() -> None:
    with pytest.raises(TravelError) as caught:
        plan_journey(
            _line(), "beacon", "mill",
            resume={"from": "beacon", "to": "mill", "walked_miles": 12.0},
        )

    assert caught.value.code == "resume_off_the_edge"


def test_a_resume_for_another_road_is_ignored_not_refused() -> None:
    plan = plan_journey(
        _line(), "beacon", "pier",
        resume={"from": "beacon", "to": "mill", "walked_miles": 4.5},
    )

    assert plan is not None
    assert plan.minutes == 60


def test_the_preview_charges_what_the_walk_charges() -> None:
    """预览不能是第二套账：带 resume 时 mill 只剩没走过的那段路。"""

    instance = _instance("u1")
    apply_world_ops(
        instance,
        [{"op": "set_fact", "key": actor_location_fact_key("u1"), "value": "beacon"}],
    )
    # 预览只有在整条路都走过时才报分钟数；没走过的路只给约数（`estimate` 是
    # 「约 3 天」这种说法，四舍五入吃掉了要找的那点差额）。所以这里先把两条
    # 路标成走过的，让断言落回真正的账上。
    base = {
        "network": _line(), "origin": "beacon", "start_minutes": 0, "markers": {},
        "known_edges": [("pier", "beacon"), ("beacon", "mill")],
    }
    resume = {"from": "beacon", "to": "mill", "walked_miles": 4.5}

    def minutes(travel):
        options = travel_options(instance, travel)
        row = next(item for item in options["destinations"] if item["ref"] == "mill")
        return row["minutes"]

    # 12 英里 = 240 分钟；已走 4.5 英里，只剩 7.5 英里 = 150 分钟。
    assert minutes(dict(base)) == 240
    assert minutes({**base, "resume": resume}) == 150


def test_a_second_halt_on_the_same_edge_accumulates_walked_miles() -> None:
    """同一条边上续行后再次中途停走，必须累加前一段已走里程，不能覆盖归零。"""

    from src.rulesets.dnd2024.exploration.journey import TravelPlan

    plan = plan_journey(
        _line(), "beacon", "mill",
        resume={"from": "beacon", "to": "mill", "walked_miles": 4.5},
    )
    assert plan is not None
    # 剩 7.5 英里 = 150 分钟（3 mph）；再走 60 分钟 = 3.0 英里，累计 7.5 英里。
    travel_plan = TravelPlan(
        actor_id="player:u1", origin="beacon", destination="mill",
        route=plan.nodes, surfaces=plan.surfaces, miles=plan.miles,
        minutes=plan.minutes, segments=1, transport="foot", pace="normal",
        marker="mill", start_minutes=0, party=("u1",),
        node_minutes=plan.node_minutes, node_march=plan.node_march,
        node_miles=plan.node_miles, camps=plan.camps,
        resume_walked_miles=plan.resume_walked_miles,
    )
    edge = travel_plan.edge_at(60)
    assert edge == {
        "from": "beacon", "to": "mill",
        "walked_miles": 7.5, "walked_minutes": 60,
    }


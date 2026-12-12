"""J2：旅程时长是算出来的，不是叙述出来的。

守三件事：

1. **二维速度**。同一条 3 英里的路，走路的快慢与路面质量各算一遍，
   不是「总距离 / 队伍平均速度」。
2. **按分钟选路，不按英里选路**。10 英里无路荒原比 12 英里官道慢，
   玩家问「多久到」时答案是后者。
3. **走不了 ≠ 不存在**。图里有河不代表步行去邻村出错；只有真的要过河
   才报 surface_not_walkable，而拓扑上不连通才返回 None。
"""

from __future__ import annotations

import pytest

from src.engine.travel_graph import parse_network
from src.rulesets.dnd2024.exploration.travel import (
    JourneyPlan,
    TravelError,
    plan_journey,
    speed_mph,
    travel_minutes,
)


def _line(miles: float, surface: str):
    """两点一线，用来单独量一段路。"""

    return parse_network(
        ["a", "b"],
        [{"from_ref": "a", "to_ref": "b", "miles": miles, "surface": surface}],
    )


@pytest.mark.parametrize(
    ("surface", "pace", "expected"),
    [
        ("road", "normal", 60),
        ("road", "fast", 45),
        ("road", "slow", 90),
        ("trail", "normal", 80),
        ("trackless", "normal", 120),
        ("trail", "fast", 60),
        ("trackless", "slow", 180),
    ],
)
def test_three_miles_cost_the_matrix(surface: str, pace: str, expected: int) -> None:
    network = _line(3, surface)

    assert travel_minutes(network, ["a", "b"], pace=pace) == expected


def test_a_horse_is_not_a_fast_walker() -> None:
    # 6 mph 是 speed/10 的换算（马 speed 60），与步速的 fast 档无关：
    # 骑手用 fast 步速不该让马变成 4 mph。
    network = _line(3, "road")

    assert travel_minutes(network, ["a", "b"], transport="horse") == 30
    assert travel_minutes(network, ["a", "b"], transport="horse", pace="slow") == 30


def test_walking_into_water_is_refused_not_zeroed() -> None:
    network = _line(1, "water")

    with pytest.raises(TravelError) as caught:
        travel_minutes(network, ["a", "b"])

    assert caught.value.code == "surface_not_walkable"
    assert caught.value.detail == {"surface": "water", "transport": "foot"}


def test_a_boat_has_no_authoritative_speed_yet() -> None:
    network = _line(1, "water")

    with pytest.raises(TravelError) as caught:
        plan_journey(network, "a", "b", transport="boat")

    assert caught.value.code == "transport_unsupported"


def test_unknown_pace_is_refused_before_any_walking() -> None:
    network = _line(3, "road")

    with pytest.raises(TravelError) as caught:
        plan_journey(network, "a", "b", pace="sprint")

    assert caught.value.code == "pace_unknown"


def test_speed_table_is_the_product_of_transport_and_ground() -> None:
    assert speed_mph("foot", "road", "normal") == 3.0
    assert speed_mph("foot", "trail", "normal") == 2.25
    assert speed_mph("foot", "trackless", "fast") == 2.0
    assert speed_mph("horse", "trail", "normal") == 4.5


def test_a_leg_that_does_not_exist_cannot_be_walked() -> None:
    network = parse_network(
        ["a", "b", "c"],
        [
            {"from_ref": "a", "to_ref": "b", "miles": 3, "surface": "road"},
            {"from_ref": "b", "to_ref": "c", "miles": 3, "surface": "road"},
        ],
    )

    with pytest.raises(TravelError) as caught:
        travel_minutes(network, ["a", "c"])

    assert caught.value.code == "no_such_edge"
    assert caught.value.detail == {"from_ref": "a", "to_ref": "c"}


def test_standing_still_costs_nothing() -> None:
    network = _line(3, "road")

    assert travel_minutes(network, ["a"]) == 0
    plan = plan_journey(network, "a", "a")
    assert plan is not None
    assert plan.minutes == 0


def test_unknown_location_is_named() -> None:
    network = _line(3, "road")

    with pytest.raises(TravelError) as caught:
        plan_journey(network, "a", "nowhere")

    assert caught.value.code == "unknown_location"
    assert caught.value.detail == {"location": "nowhere"}


def test_the_route_is_chosen_in_minutes_not_in_miles() -> None:
    # 直连 10 英里无路（6.67h）vs 绕路 12 英里官道（4h）。
    # 距离短的那条是更长的下午——这正是「用坐标算距离」会答错的题。
    network = parse_network(
        ["a", "b", "c"],
        [
            {"from_ref": "a", "to_ref": "b", "miles": 10, "surface": "trackless"},
            {"from_ref": "a", "to_ref": "c", "miles": 6, "surface": "road"},
            {"from_ref": "c", "to_ref": "b", "miles": 6, "surface": "road"},
        ],
    )

    plan = plan_journey(network, "a", "b")

    assert isinstance(plan, JourneyPlan)
    assert plan.nodes == ("a", "c", "b")
    assert plan.miles == 12.0
    assert plan.minutes == 240
    assert plan.surfaces == ("road", "road")


def test_equal_routes_are_stable() -> None:
    # 6 英里直连与 3+3 绕路同为 120 分钟。tie-break 必须确定：
    # 同一个问题问两次给出两条不同路线，玩家会以为地图在动。
    network = parse_network(
        ["a", "b", "c"],
        [
            {"from_ref": "a", "to_ref": "b", "miles": 6, "surface": "road"},
            {"from_ref": "a", "to_ref": "c", "miles": 3, "surface": "road"},
            {"from_ref": "c", "to_ref": "b", "miles": 3, "surface": "road"},
        ],
    )

    first = plan_journey(network, "a", "b")
    second = plan_journey(network, "a", "b")

    assert first == second
    assert first is not None
    assert first.minutes == 120


def test_a_river_beside_the_road_does_not_break_the_walk() -> None:
    # 图里有 water 边，但陆路可达：不该因为「地图上存在一条走不了的路」报错。
    network = parse_network(
        ["a", "b", "c"],
        [
            {"from_ref": "a", "to_ref": "b", "miles": 3, "surface": "road"},
            {"from_ref": "b", "to_ref": "c", "miles": 4, "surface": "water"},
        ],
    )

    plan = plan_journey(network, "a", "b")

    assert plan is not None
    assert plan.minutes == 60


def test_a_crossing_that_needs_a_boat_says_so() -> None:
    # 拓扑上 a 能到 b，但只有水路。这时说「不可达」会让 GM 现编一个渡口；
    # 正确的话是「这段得坐船」。
    network = _line(2, "water")

    with pytest.raises(TravelError) as caught:
        plan_journey(network, "a", "b")

    assert caught.value.code == "surface_not_walkable"
    assert caught.value.detail == {"surface": "water", "transport": "foot"}


def test_two_islands_without_a_boat_have_no_route() -> None:
    network = parse_network(
        ["a", "b", "c", "d"],
        [
            {"from_ref": "a", "to_ref": "b", "miles": 3, "surface": "road"},
            {"from_ref": "c", "to_ref": "d", "miles": 3, "surface": "road"},
        ],
        require_connected=False,
    )

    assert plan_journey(network, "a", "d") is None


def test_hours_is_derived_not_stored() -> None:
    plan = plan_journey(_line(3, "road"), "a", "b")

    assert plan is not None
    assert plan.hours == 1.0

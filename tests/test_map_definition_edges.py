"""J2：地图边表在内容校验阶段就要被拒绝，而不是在桌上。

一条坏边在运行时的表现是「GM 说了个奇怪的数字」，没人会把它和
「作者把 8 英里写成 16」联系起来。所以这里逐条钉住拒绝分支，
包括那条不显眼的：**直连比绕路还长**——它不会报错，只会永远不被选中。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.plugin_host.map_validation import validate_map_definition

PATH = Path("maps/definitions/test.json")


def _definition(edges: Any = None, nodes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema_version": 1,
        "mode": "graph",
        "nodes": nodes if nodes is not None else [
            {"location_ref": "a", "x": 0, "y": 0},
            {"location_ref": "b", "x": 10, "y": 0},
            {"location_ref": "c", "x": 5, "y": 10},
        ],
    }
    if edges is not None:
        data["edges"] = edges
    return data


def _edge(left: str, right: str, miles: Any = 3, surface: str = "road") -> dict[str, Any]:
    return {"from_ref": left, "to_ref": right, "miles": miles, "surface": surface}


def test_a_well_formed_triangle_passes() -> None:
    validate_map_definition(_definition([
        _edge("a", "b", 10),
        _edge("b", "c", 8),
        _edge("a", "c", 6),
    ]), PATH)


def test_edges_are_optional() -> None:
    # 没有边 = 这张图不参与旅程，不是缺字段。
    validate_map_definition(_definition(), PATH)
    validate_map_definition(_definition([]), PATH)


def test_edges_must_be_an_array() -> None:
    with pytest.raises(ValueError):
        validate_map_definition(_definition({"a": "b"}), PATH)


def test_an_edge_must_be_an_object() -> None:
    with pytest.raises(ValueError):
        validate_map_definition(_definition(["a-b"]), PATH)


def test_an_edge_must_name_both_ends() -> None:
    with pytest.raises(ValueError):
        validate_map_definition(_definition([{"from_ref": "a", "miles": 3, "surface": "road"}]), PATH)


def test_a_self_loop_is_refused() -> None:
    with pytest.raises(ValueError):
        validate_map_definition(_definition([_edge("a", "a")]), PATH)


def test_an_undeclared_endpoint_is_refused() -> None:
    with pytest.raises(ValueError):
        validate_map_definition(_definition([
            _edge("a", "b"),
            _edge("b", "z"),
            _edge("a", "c"),
        ]), PATH)


@pytest.mark.parametrize("miles", [0, -3, "three", None, True, float("nan"), float("inf")])
def test_miles_must_be_a_positive_finite_number(miles: Any) -> None:
    with pytest.raises(ValueError):
        validate_map_definition(_definition([
            _edge("a", "b", miles),
            _edge("b", "c"),
            _edge("a", "c"),
        ]), PATH)


def test_a_leg_longer_than_any_single_journey_is_refused() -> None:
    with pytest.raises(ValueError):
        validate_map_definition(_definition([
            _edge("a", "b", 501),
            _edge("b", "c"),
            _edge("a", "c"),
        ]), PATH)


@pytest.mark.parametrize("surface", ["", "river", "Road", None])
def test_surface_must_be_one_of_the_four(surface: Any) -> None:
    with pytest.raises(ValueError):
        validate_map_definition(_definition([
            _edge("a", "b", 3, surface),
            _edge("b", "c"),
            _edge("a", "c"),
        ]), PATH)


def test_the_same_edge_written_twice_is_refused() -> None:
    with pytest.raises(ValueError):
        validate_map_definition(_definition([
            _edge("a", "b"),
            _edge("b", "a"),
            _edge("a", "c"),
        ]), PATH)


def test_an_isolated_node_is_refused() -> None:
    # c 没有任何边：这个地点走不到，而旅程权威的全部意义是「走得到，且知道多久」。
    with pytest.raises(ValueError):
        validate_map_definition(_definition([_edge("a", "b")]), PATH)


def test_an_edge_longer_than_its_detour_is_refused() -> None:
    # a—b 直连 20，绕 a—c—b 只要 6。那条直连边永远不会被选中。
    with pytest.raises(ValueError):
        validate_map_definition(_definition([
            _edge("a", "b", 20),
            _edge("a", "c", 3),
            _edge("c", "b", 3),
        ]), PATH)


def test_an_edge_equal_to_its_detour_is_allowed() -> None:
    # 两条一样长的路是真实的选择，不是数据错误。
    validate_map_definition(_definition([
        _edge("a", "b", 6),
        _edge("a", "c", 3),
        _edge("c", "b", 3),
    ]), PATH)


def test_a_longer_road_around_is_allowed() -> None:
    # 直连 6，绕路 10：绕路更长才是正常的地理。
    validate_map_definition(_definition([
        _edge("a", "b", 6),
        _edge("a", "c", 5),
        _edge("c", "b", 5),
    ]), PATH)


def test_a_water_edge_is_legal_in_the_table() -> None:
    # 边表不管「谁能走」，那是规则集的事；河是合法的拓扑。
    validate_map_definition(_definition([
        _edge("a", "b", 3, "water"),
        _edge("b", "c", 3),
        _edge("a", "c", 5),
    ]), PATH)


# ----------------------------------------------------------------------
# J6：节点的到达性质（journey_marker）
# ----------------------------------------------------------------------

def test_a_node_may_declare_a_journey_marker() -> None:
    nodes = [
        {"location_ref": "a", "x": 0, "y": 0, "journey_marker": "story"},
        {"location_ref": "b", "x": 10, "y": 0, "journey_marker": "safe"},
    ]
    validate_map_definition(_definition([_edge("a", "b", 3)], nodes), PATH)


def test_a_node_without_a_marker_is_fine() -> None:
    # 没标就是「到这儿有事没事由闸门掷」，与 J1 的「没标记就没有保护」同一条。
    nodes = [
        {"location_ref": "a", "x": 0, "y": 0},
        {"location_ref": "b", "x": 10, "y": 0},
    ]
    validate_map_definition(_definition([_edge("a", "b", 3)], nodes), PATH)


@pytest.mark.parametrize("marker", ["Story", "STORY", "safe ", "danger", "", 1])
def test_an_unknown_journey_marker_is_refused(marker: Any) -> None:
    # 大小写与首尾空格是写法差异，不是新值；其余是作者笔误，必须当场看见。
    nodes = [
        {"location_ref": "a", "x": 0, "y": 0, "journey_marker": marker},
        {"location_ref": "b", "x": 10, "y": 0},
    ]
    if marker in {"Story", "STORY", "safe "}:
        validate_map_definition(_definition([_edge("a", "b", 3)], nodes), PATH)
        return
    with pytest.raises(ValueError, match="journey_marker"):
        validate_map_definition(_definition([_edge("a", "b", 3)], nodes), PATH)

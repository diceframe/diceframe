"""J6.5：地图的邻接只能有一份。

`connected_to` 决定玩家看见什么，`edges` 决定队伍能走什么。两者不一致时
没有任何运行期报错——玩家要么被指向一条走不了的路，要么根本看不见那条能走的路。
所以这里逐条钉住加载期的拒绝分支。

文案是本地化的，断言只落在**两个来源的名字**（`edges` / `connected_to`）与地点 id 上，
不落在任何一句人话上。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.plugin_host.map_validation import check_journey_connections, validate_map_references
from src.plugin_host.registry import PluginContribution

PATH = Path("maps/definitions/test.json")


def _location(ref: str, name: str, connected: Any = ()) -> dict[str, Any]:
    return {"id": ref, "name": name, "connected_to": list(connected)}


def _definition(edges: Any = None, refs: tuple[str, ...] = ("alpha", "beta")) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema_version": 1,
        "mode": "graph",
        "nodes": [{"location_ref": ref, "x": 0, "y": 0} for ref in refs],
    }
    if edges is not None:
        data["edges"] = edges
    return data


def _edge(left: str, right: str) -> dict[str, Any]:
    return {"from_ref": left, "to_ref": right, "miles": 3, "surface": "road"}


def _locations(**connected: Any) -> dict[str, dict[str, Any]]:
    return {
        ref: _location(ref, ref.title(), value)
        for ref, value in connected.items()
    }


def _check(definition: dict[str, Any], locations: dict[str, dict[str, Any]]) -> None:
    check_journey_connections(definition, locations, relative_path=PATH)


# ----------------------------------------------------------------------
# 一致的情形
# ----------------------------------------------------------------------

def test_a_map_whose_edges_match_its_connections_passes() -> None:
    _check(
        _definition([_edge("alpha", "beta")]),
        _locations(alpha=["beta"], beta=["alpha"]),
    )


def test_writing_only_one_side_is_enough() -> None:
    # 组件用 seen 去重、画线不分方向；作者只写一边是合法的。
    _check(_definition([_edge("alpha", "beta")]), _locations(alpha=["beta"], beta=[]))


def test_a_connection_may_name_a_location_instead_of_its_id() -> None:
    # MapGraph 的 nameIdx 同时按 name 与 id 建索引，校验必须镜像它，
    # 否则「按名字写的图」前端画得出来、加载时却被拒。
    _check(_definition([_edge("alpha", "beta")]), _locations(alpha=["Beta"], beta=["Alpha"]))


def test_a_map_without_edges_is_not_checked() -> None:
    # 没有 edges = 这张图不参与旅程，connected_to 只是绘制用的邻接。
    _check(_definition(), _locations(alpha=["beta"], beta=["alpha"]))


def test_a_connection_to_a_location_outside_this_map_is_ignored() -> None:
    # 一个地点可以同时出现在多张图上；本图不负责校验别的图里的邻接。
    _check(
        _definition([_edge("alpha", "beta")]),
        _locations(alpha=["beta", "elsewhere"], beta=["alpha"]),
    )


def test_a_connection_list_that_is_not_a_list_is_ignored() -> None:
    # 类型错误由 map_location 自己的校验负责；这里只比图，不重复报同一件事。
    _check(
        _definition([_edge("alpha", "beta")]),
        {"alpha": {"id": "alpha", "name": "Alpha", "connected_to": "beta"}, "beta": _location("beta", "Beta", ["alpha"])},
    )


def test_an_edge_may_carry_presentation_fields() -> None:
    # ``group`` 归地图渲染所有；引擎不该持有呈现词汇表的白名单。
    edge = {**_edge("alpha", "beta"), "group": "coastal"}
    _check(_definition([edge]), _locations(alpha=["beta"], beta=["alpha"]))


# ----------------------------------------------------------------------
# 不一致的两种情形
# ----------------------------------------------------------------------

def test_a_drawn_road_without_an_edge_is_refused() -> None:
    # 面板画出这条路，玩家点了得到 no_route。这是玩家真的会踩到的那个。
    with pytest.raises(ValueError) as exc:
        _check(_definition([]), _locations(alpha=["beta"], beta=["alpha"]))
    message = str(exc.value)
    assert "alpha" in message and "beta" in message
    assert "connected_to" not in message


def test_an_edge_without_a_connection_is_refused() -> None:
    # 走得过去但画不出来：玩家不会去点一个看不见的选项。
    with pytest.raises(ValueError) as exc:
        _check(_definition([_edge("alpha", "beta")]), _locations(alpha=[], beta=[]))
    message = str(exc.value)
    assert "alpha" in message and "beta" in message
    assert "connected_to" in message


def test_the_reported_pair_is_stable() -> None:
    # 两条都错时报最小的那对，而不是随 frozenset 的哈希顺序跳。
    with pytest.raises(ValueError) as exc:
        _check(
            _definition([], refs=("alpha", "beta", "gamma")),
            _locations(alpha=["beta", "gamma"], beta=["alpha"], gamma=["alpha"]),
        )
    message = str(exc.value)
    assert "alpha" in message and "beta" in message
    assert "gamma" not in message


# ----------------------------------------------------------------------
# 接线：registry 真的把 map_location 传进来了
# ----------------------------------------------------------------------

def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _contribution(plugin_dir: Path, kind: str, key: str, relative_path: str) -> PluginContribution:
    return PluginContribution(
        plugin_id="starter-adventure",
        plugin_name="Starter",
        plugin_type="adventure",
        kind=kind,
        key=key,
        path=plugin_dir / relative_path,
        relative_path=relative_path,
    )


def _plugin(tmp_path: Path, *, edges: list[dict[str, Any]], connected: dict[str, list[str]]) -> tuple[list[PluginContribution], Path]:
    plugin_dir = tmp_path / "plugin"
    _write(plugin_dir / "maps/definitions/route.json", _definition(edges))
    items = [_contribution(plugin_dir, "map_definition", "route", "maps/definitions/route.json")]
    for ref, links in connected.items():
        relative = f"maps/locations/{ref}.json"
        _write(plugin_dir / relative, _location(ref, ref.title(), links))
        items.append(_contribution(plugin_dir, "map_location", ref, relative))
    return items, plugin_dir


def test_the_registry_check_sees_the_locations(tmp_path: Path) -> None:
    items, plugin_dir = _plugin(
        tmp_path,
        edges=[_edge("alpha", "beta")],
        connected={"alpha": ["beta"], "beta": ["alpha"]},
    )
    validate_map_references(items, plugin_dir)


def test_the_registry_check_catches_a_map_that_draws_what_it_cannot_walk(tmp_path: Path) -> None:
    items, plugin_dir = _plugin(
        tmp_path,
        edges=[],
        connected={"alpha": ["beta"], "beta": ["alpha"]},
    )
    with pytest.raises(ValueError) as exc:
        validate_map_references(items, plugin_dir)
    assert "alpha" in str(exc.value) and "beta" in str(exc.value)

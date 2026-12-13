"""J7：地图的 journey 块只声明两件事，且两件事必须成对。

这里只查形状——环境键合不合法、引用是不是 event_table。至于"那张表存在吗、
覆盖这个环境吗"，需要内容目录，属于规则集侧（见 tests/rulesets/test_dnd2024_event_tables.py
与 scripts/validate_content_module.py 的 issues）。

三条口径值得钉住：

1. **省略 = 完全保留旧行为**（内置表 + 单环境缺省）。
2. **引用与土地必须一起声明**。只给引用不给环境，多环境表就会静默不采样。
3. **空 journey 块是错误**：它看起来配置过了，实际什么也没说。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.plugin_host.map_validation import validate_map_definition

PATH = Path("maps/definitions/harbor-route.json")


def _map(**extra) -> dict:
    definition = {
        "schema_version": 1,
        "id": "harbor-route",
        "name": "Harbor route",
        "mode": "graph",
        "nodes": [
            {"location_ref": "pier", "x": -15, "y": 0},
            {"location_ref": "beacon", "x": 15, "y": 0},
        ],
        "edges": [
            {"from_ref": "pier", "to_ref": "beacon", "miles": 3, "surface": "road"},
        ],
    }
    definition.update(extra)
    return definition


def test_a_map_without_a_journey_block_is_unchanged() -> None:
    validate_map_definition(_map(), PATH)


def test_an_environment_alone_selects_the_builtin_tables_landscape() -> None:
    validate_map_definition(_map(journey={"environment": "forest"}), PATH)


def test_a_reference_and_a_landscape_together_are_legal() -> None:
    validate_map_definition(_map(journey={
        "environment": "coastal_road",
        "event_table_ref": "event_table:harbor_road_events",
    }), PATH)


def test_a_structured_reference_is_legal() -> None:
    validate_map_definition(_map(journey={
        "environment": "coastal_road",
        "event_table_ref": {
            "source": "module:starter-adventure",
            "kind": "event_table",
            "id": "harbor_road_events",
        },
    }), PATH)


def test_an_empty_journey_block_is_refused() -> None:
    with pytest.raises(ValueError, match="journey"):
        validate_map_definition(_map(journey={}), PATH)


def test_an_unknown_journey_field_is_refused() -> None:
    with pytest.raises(ValueError, match="table"):
        validate_map_definition(_map(journey={"environment": "forest", "table": "x"}), PATH)


def test_a_display_name_is_not_an_environment_key() -> None:
    with pytest.raises(ValueError, match="Gray Moor Road"):
        validate_map_definition(_map(journey={"environment": "Gray Moor Road"}), PATH)


def test_a_reference_of_the_wrong_kind_is_refused() -> None:
    with pytest.raises(ValueError, match="event_table:<id>"):
        validate_map_definition(_map(journey={
            "environment": "forest", "event_table_ref": "encounter_table:forest",
        }), PATH)


def test_a_structured_reference_must_name_the_right_kind() -> None:
    with pytest.raises(ValueError, match="event_table:<id>"):
        validate_map_definition(_map(journey={
            "environment": "forest",
            "event_table_ref": {"kind": "monster", "id": "wolf"},
        }), PATH)


def test_a_reference_without_a_landscape_is_refused() -> None:
    # 多环境表没有环境 = 只能猜，而猜错就是整条路都用错的行。
    with pytest.raises(ValueError, match="event_table_ref"):
        validate_map_definition(_map(journey={
            "event_table_ref": "event_table:harbor_road_events",
        }), PATH)


def test_a_reference_that_is_not_a_reference_is_refused() -> None:
    with pytest.raises(ValueError, match="event_table:<id>"):
        validate_map_definition(_map(journey={
            "environment": "forest", "event_table_ref": 12,
        }), PATH)

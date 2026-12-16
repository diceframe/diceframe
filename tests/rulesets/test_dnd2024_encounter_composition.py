"""S10 §4.3：三层合成——同一格由后一层接手，合成后的表必须铺满 d100。

1. 单层可以不满；合成后必须满，每一格有无条件兜底。
2. 同层内两条无条件行重叠仍拒绝；跨层的覆盖是合成的一部分，不是作者错误。
3. 模组行覆盖同格时后者胜；带 ``when`` 的模组行只接手它声明的那个时辰，
   下层无条件的行留下当兜底。
4. 组合表的每一行都带来源层，故预演能说清哪一格被谁挤掉。
"""

from __future__ import annotations

import pytest

from src.rulesets.dnd2024.encounters.composition import (
    ComposedRow,
    TableLayer,
    compose_journey_table,
    compose_table,
)
from src.rulesets.dnd2024.encounters.events import (
    EVENT_TABLE_ID,
    EncounterTable,
    EncounterTableError,
)
from src.rulesets.dnd2024.encounters.loading import load_event_table


def _row(roll: tuple[int, int], row_id: str, **extra) -> dict:
    return {"roll": list(roll), "id": row_id, "premise": f"{row_id} is here.", **extra}


def _table(environment: str, rows: list[dict], *, extra_tiers: dict | None = None) -> EncounterTable:
    tiers = extra_tiers or {"1-4": rows}
    return EncounterTable.from_entity({
        "kind": "event_table",
        "id": "test_composition",
        "tiers": [{"id": "1-4", "levels": [1, 4]}],
        "environments": {environment: tiers},
    })


def _full(row_id: str = "common_road", **extra) -> list[dict]:
    return [_row((1, 100), row_id, **extra)]


def test_three_layers_compile_common_then_biome_then_module() -> None:
    common = _table("default", _full("common_road"))
    biome = _table("forest", [_row((1, 20), "forest_only")])
    module = _table("forest", [_row((1, 10), "module_only")])

    composed = compose_journey_table(
        environment="forest", builtin=common, module=module,
    )

    assert composed.layers == ("common", "module")
    # biome 是同一张内核表的 forest 环境：用显式层把它也放进来验证三级顺序。
    layered = compose_table("forest", [
        TableLayer("common", common, "default"),
        TableLayer("biome", biome, "forest"),
        TableLayer("module", module, "forest"),
    ])

    assert layered.layers == ("common", "biome", "module")
    table = layered.table
    assert table.row_for("forest", "1-4", 5).id == "module_only"
    assert table.row_for("forest", "1-4", 15).id == "forest_only"
    assert table.row_for("forest", "1-4", 30).id == "common_road"
    assert [(row.low, row.high, row.id) for row in table.rows("forest", "1-4")] == [
        (1, 10, "module_only"),
        (11, 20, "forest_only"),
        (21, 100, "common_road"),
    ]
    assert [(row.low, row.high, row.layer) for row in layered.rows] == [
        (1, 10, "module"),
        (11, 20, "biome"),
        (21, 100, "common"),
    ]


def test_the_kernel_biome_layer_is_used_when_the_builtin_has_one() -> None:
    kernel = EncounterTable.from_entity({
        "kind": "event_table",
        "id": "kernel",
        "tiers": [{"id": "1-4", "levels": [1, 4]}],
        "environments": {
            "default": {"1-4": _full("common_road")},
            "forest": {"1-4": [_row((1, 20), "forest_only")]},
        },
    })

    composed = compose_journey_table(environment="forest", builtin=kernel)

    assert composed.layers == ("common", "biome")
    assert composed.table.row_for("forest", "1-4", 10).id == "forest_only"
    assert composed.table.row_for("forest", "1-4", 50).id == "common_road"


def test_a_layer_may_leave_rolls_and_the_stack_refuses_a_hole_nobody_fills() -> None:
    partial = _table("coastal_road", [_row((1, 40), "only_written")])

    # 单层装载没问题。
    assert [row.id for row in partial.rows("coastal_road", "1-4")] == ["only_written"]
    # 没有 lower layer 可以填，合成必须拒绝，而不是掷到空格。
    with pytest.raises(EncounterTableError, match="uncovered, first: 41"):
        compose_table("coastal_road", [TableLayer("module", partial, "coastal_road")])


def test_a_conditional_only_roll_is_refused_without_a_fallback() -> None:
    layer = _table("forest", [
        _row((1, 50), "common_road"),
        _row((1, 100), "night_camp", when={"time": "night"}),
    ])

    with pytest.raises(EncounterTableError, match="51 without a fallback row"):
        compose_table("forest", [TableLayer("biome", layer, "forest")])


def test_a_module_conditional_row_only_replaces_its_own_moment() -> None:
    common = _table("default", _full("common_road"))
    module = _table("forest", [
        _row((20, 30), "night_camp", when={"time": "night"}),
    ])

    composed = compose_journey_table(environment="forest", builtin=common, module=module)
    table = composed.table

    assert table.row_for("forest", "1-4", 25, night=True).id == "night_camp"
    assert table.row_for("forest", "1-4", 25, night=False).id == "common_road"
    assert table.row_for("forest", "1-4", 25, night=None).id == "common_road"
    assert table.row_for("forest", "1-4", 10, night=True).id == "common_road"
    # 条件行自己被标出来源，且排在同格兜底之后。
    conditional = [row for row in composed.rows if row.id == "night_camp"]
    assert conditional == [ComposedRow(
        tier="1-4", low=20, high=30, id="night_camp", layer="module",
        when={"time": "night"},
    )]


def test_a_module_unconditional_row_hides_a_lower_layers_condition_on_that_slot() -> None:
    common = _table("default", [
        _row((1, 100), "common_road"),
        _row((20, 30), "common_night", when={"time": "night"}),
    ])
    module = _table("forest", [_row((20, 30), "module_road")])

    composed = compose_journey_table(environment="forest", builtin=common, module=module)
    table = composed.table

    assert table.row_for("forest", "1-4", 25, night=True).id == "module_road"
    assert table.row_for("forest", "1-4", 25, night=False).id == "module_road"
    assert "common_night" not in {row.id for row in composed.rows}


def test_a_tier_added_by_a_module_must_be_covered_by_that_layer() -> None:
    common = _table("default", _full("common_road"))
    module = EncounterTable.from_entity({
        "kind": "event_table",
        "id": "module",
        "tiers": [
            {"id": "1-4", "levels": [1, 4]},
            {"id": "5-10", "levels": [5, 10]},
        ],
        "environments": {"forest": {
            "1-4": _full("low_road"),
            "5-10": [_row((1, 40), "high_road")],
        }},
    })

    with pytest.raises(EncounterTableError, match="forest/5-10 leaves rolls uncovered, first: 41"):
        compose_journey_table(environment="forest", builtin=common, module=module)


def test_a_tier_fully_covered_by_a_module_joins_the_compiled_bands() -> None:
    common = _table("default", _full("common_road"))
    module = EncounterTable.from_entity({
        "kind": "event_table",
        "id": "module",
        "tiers": [
            {"id": "1-4", "levels": [1, 4]},
            {"id": "5-10", "levels": [5, 10]},
        ],
        "environments": {"forest": {
            "1-4": _full("low_road"),
            "5-10": _full("high_road"),
        }},
    })

    composed = compose_journey_table(environment="forest", builtin=common, module=module)

    assert composed.table.tier_for_levels((7,)) == "5-10"
    assert composed.table.row_for("forest", "5-10", 50).id == "high_road"
    assert composed.table.row_for("forest", "1-4", 50).id == "low_road"


def test_the_common_layer_answers_any_landscape_and_default_is_its_name() -> None:
    kernel = EncounterTable.from_entity({
        "kind": "event_table",
        "id": "kernel",
        "tiers": [{"id": "1-4", "levels": [1, 4]}],
        "environments": {
            "default": {"1-4": _full("common_road")},
            "forest": {"1-4": [_row((1, 20), "forest_only")]},
        },
    })

    assert kernel.default_environment() == "default"
    composed = compose_journey_table(environment="salt_marsh", builtin=kernel)
    assert composed.layers == ("common",)
    assert composed.table.row_for("salt_marsh", "1-4", 40).id == "common_road"


class _Bundle:
    def __init__(self, entity: dict) -> None:
        self._entity = entity

    def list(self, kind: str) -> list[dict]:
        return [self._entity] if kind == "event_table" else []


def test_a_bundled_table_is_checked_after_composition_when_loaded() -> None:
    """装载期查的是合成结果：内核自己的 default + biome 也有填不满的组合。"""

    entity = {
        "kind": "event_table",
        "id": EVENT_TABLE_ID,
        "tiers": [{"id": "1-4", "levels": [1, 4]}],
        "environments": {
            "default": {"1-4": [_row((1, 50), "common_road")]},
            "forest": {"1-4": [_row((1, 20), "forest_only")]},
        },
    }

    with pytest.raises(EncounterTableError, match="uncovered, first: 51"):
        load_event_table(_Bundle(entity), EVENT_TABLE_ID)


def test_composed_rows_keep_the_layer_row_fields_when_sliced() -> None:
    common = _table("default", _full("common_road"))
    module = _table("forest", [
        _row((40, 60), "module_ford", minutes=120, outcomes=[{
            "type": "world_op",
            "op": {"op": "set_fact", "key": "road.ford_wet", "value": True},
        }]),
    ])

    composed = compose_journey_table(environment="forest", builtin=common, module=module)
    table = composed.table
    row = table.row_for("forest", "1-4", 50)

    assert row.id == "module_ford"
    assert (row.low, row.high) == (40, 60)
    assert row.minutes == 120
    assert row.outcomes == ({"op": "set_fact", "key": "road.ford_wet", "value": True},)
    assert row.tiers == ("1-4",)
    assert [item.id for item in table.rows("forest", "1-4")] == [
        "common_road", "module_ford", "common_road",
    ]

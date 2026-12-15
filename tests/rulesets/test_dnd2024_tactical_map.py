"""M1 of the wilderness tactical map slice: the definition schema and geometry.

A map definition is content, so a bad one has to fail when the bundle is read,
not when the encounter starts.  The tests below pin the error *codes* rather
than the prose: the loader, the CLI validator and the encounter service all
branch on the code, and a reworded message must not be able to change behaviour.

The geometry test exists for a second reason.  Wall endpoints are cell
coordinates and the scene layer wants pixels; getting that multiplication wrong
shifts every wall by a fraction of a cell, which no rendered picture can
contradict.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.maps import (
    TacticalMapDeclarationError,
    expand_scene_geometry,
    tactical_map_rows,
    validate_tactical_maps,
)

ROOT = Path(__file__).resolve().parents[2]


class _StubBundle:
    def __init__(self, *definitions: dict[str, Any], terrains: tuple[str, ...] = ("forest",)) -> None:
        self._definitions = list(definitions)
        self._terrains = terrains

    def list(self, kind: str) -> list[dict[str, Any]]:
        if kind == "tactical_map":
            return [dict(row) for row in self._definitions]
        if kind == "event_table":
            return [{"kind": "event_table", "environments": {name: {} for name in self._terrains}}]
        return []


def _definition(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "schema_version": 1,
        "kind": "tactical_map",
        "id": "forest_clearing",
        "source_ref": "homebrew:test",
        "automation_level": "deterministic",
        "terrain": "forest",
        "name": "Forest Clearing",
        "size": "standard",
        "cells": {"width": 24, "height": 24, "pixels": 80, "feet": 5},
        "background": "/v2-assets/ui/maps/wilderness/test.webp",
        "spawns": {"party": [[1, 1], [1, 2]], "enemy": [[20, 20], [20, 21]]},
    }
    row.update(overrides)
    return row


def _code(**overrides: Any) -> str:
    with pytest.raises(TacticalMapDeclarationError) as excinfo:
        validate_tactical_maps(_StubBundle(_definition(**overrides)))
    return excinfo.value.code


def test_shipped_definitions_load_with_their_chinese_names() -> None:
    bundle = RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "zh-CN")
    validate_tactical_maps(bundle)
    rows = tactical_map_rows(bundle, terrain="forest")
    assert {row["id"] for row in rows} == {"forest_clearing", "forest_path"}
    assert {row["name"] for row in rows} == {"林间空地", "林间小径"}


def test_rows_can_be_narrowed_by_terrain() -> None:
    bundle = _StubBundle(_definition(), _definition(id="forest_path", terrain="forest"))
    assert len(tactical_map_rows(bundle)) == 2
    assert tactical_map_rows(bundle, terrain="swamp") == []


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"terrain": "swamp"}, "tactical_map_terrain_unknown"),
        ({"terrain": ""}, "tactical_map_terrain_missing"),
        ({"kind": "map"}, "tactical_map_kind_mismatch"),
        ({"name_extra": 1}, "tactical_map_unknown_field"),
        ({"size": "wide"}, "tactical_map_size_mismatch"),
        ({"size": "huge"}, "tactical_map_size_mismatch"),
        ({"cells": {"width": 24, "height": 24, "pixels": 100, "feet": 5}}, "tactical_map_cells_invalid"),
        ({"cells": {"width": 24, "height": 24, "pixels": 80, "feet": 10}}, "tactical_map_cells_invalid"),
        ({"background": "ui/maps/wilderness/test.webp"}, "tactical_map_asset_missing"),
        (
            {"region": {"x": 0, "y": 0, "width": 12, "height": 12}},
            "tactical_map_region_unsupported",
        ),
        ({"region": {"x": 0, "y": 0}}, "tactical_map_region_unsupported"),
        (
            {"walls": [{"id": "a", "from": [0, 0], "to": [25, 0]}]},
            "tactical_map_wall_out_of_bounds",
        ),
        (
            {"walls": [{"id": "a", "from": [True, 0], "to": [1, 0]}]},
            "tactical_map_wall_out_of_bounds",
        ),
        (
            {"walls": [{"id": "a", "from": [0, 0], "to": [0, 0]}]},
            "tactical_map_wall_invalid",
        ),
        (
            {
                "walls": [
                    {"id": "a", "from": [0, 0], "to": [1, 0]},
                    {"id": "a", "from": [2, 0], "to": [3, 0]},
                ],
            },
            "tactical_map_wall_invalid",
        ),
        (
            {"walls": [{"id": "a", "from": [0, 0], "to": [1, 0], "door": "gate"}]},
            "tactical_map_wall_invalid",
        ),
        ({"difficult": [[24, 0]]}, "tactical_map_cell_out_of_bounds"),
        ({"obscured": [[1, 1, "dim"]]}, "tactical_map_obscurement_invalid"),
        (
            {"water": [{"cells": [[1, 1]], "depth": "deep_sea"}]},
            "tactical_map_water_invalid",
        ),
        (
            {"spawns": {"party": [[1, 1]], "enemy": [[1, 1]]}},
            "tactical_map_spawn_invalid",
        ),
        ({"spawns": {"party": [], "enemy": [[1, 1]]}}, "tactical_map_spawn_invalid"),
        ({"spawns": {"party": [[1, 1]], "enemy": [[2, 2]], "neutral": [[3, 3]]}}, "tactical_map_spawn_invalid"),
        ({"darkness": 1.5}, "tactical_map_darkness_invalid"),
    ],
)
def test_declaration_errors_carry_their_code(overrides: dict[str, Any], code: str) -> None:
    assert _code(**overrides) == code


def test_a_map_naming_a_terrain_nobody_rolls_on_cannot_be_selected() -> None:
    with pytest.raises(TacticalMapDeclarationError) as excinfo:
        validate_tactical_maps(_StubBundle(_definition(), terrains=()))
    assert excinfo.value.code == "tactical_map_terrain_unknown"


def test_geometry_expands_cells_to_pixels_and_folds_shallow_water_in() -> None:
    row = _definition(
        walls=[{
            "id": "w1", "from": [3, 0], "to": [3, 6],
            "move": True, "sight": False, "door": "none",
        }],
        difficult=[[8, 7], [8, 7], [9, 7]],
        water=[
            {"cells": [[6, 10]], "depth": "shallow"},
            {"cells": [[7, 10]], "depth": "deep"},
        ],
    )
    geometry = expand_scene_geometry(row)
    assert geometry["dimensions"] == {"width": 1920, "height": 1920}
    assert geometry["walls"] == [{
        "id": "w1", "x1": 240, "y1": 0, "x2": 240, "y2": 480,
        "move": True, "sight": False, "door": "none",
    }]
    # Shallow water is difficult ground; deep water is its own list, because
    # its price depends on who is crossing it -- a swimmer crosses for free, so
    # folding it into ``difficult`` would charge the shark. Repeats collapse so
    # the board does not carry the same cell twice.
    assert geometry["difficult"] == [[8, 7], [9, 7], [6, 10]]
    assert geometry["deep_water"] == [[7, 10]]
    assert geometry["spawns"]["party"] == [[1, 1], [1, 2]]


def test_geometry_groups_obscurement_by_level_and_the_heavier_cell_wins() -> None:
    row = _definition(obscured=[
        # Heavy first, then light on the same cell: last-write-wins would give
        # "lightly" here, so the order in the file must not decide the answer.
        [2, 3, "heavily"],
        [2, 3, "lightly"],
        [4, 5, "lightly"],
        [1, 1, "heavily"],
    ])

    geometry = expand_scene_geometry(row)

    # One entry per cell, and a cell named twice keeps the heavier level: a
    # bush inside a fog bank is still the fog an observer has to look through.
    assert geometry["obscured"] == {
        "heavily": [[1, 1], [2, 3]],
        "lightly": [[4, 5]],
    }


def test_a_map_that_marks_no_obscurement_carries_no_levels() -> None:
    geometry = expand_scene_geometry(_definition())

    # Empty, not ``{"heavily": [], "lightly": []}``: a level with no cells is
    # the same absence as a map that never mentioned the level, and writing it
    # out would claim the map answered "clear here".
    assert geometry["obscured"] == {}

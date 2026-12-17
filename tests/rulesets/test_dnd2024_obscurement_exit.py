"""S0-GEO12: light, ambient and visibility reach the one obscurement exit.

GEO10 lit cells and GEO11 answered what one observer can see, but neither was
read by a judgement.  This slice closes the chain:

* the scene's ``environment.darkness`` (and its ``global_illumination`` switch)
  is folded into a three-tier ``board.ambient`` once, at ``combat.start``,
  because a replay has no scene to read;
* ``obscurement.cell_obscurement`` is the single per-cell assembly -- ambient
  brightened by lamps, covering ``grid_2d`` zones, and the map's own marks --
  shared by ``visible_cells`` and ``query_obscurement_row``;
* ``effective_obscurement`` therefore answers with light and senses together,
  taking the worst source instead of letting one overwrite another;
* Hide gains its third prerequisite: the hider must be out of every enemy's
  line of sight, answered by ``visible_cells`` and ``effective_obscurement``.

``check_modes`` was not touched: it keeps consuming ``effective_obscurement``
as its only sight answer.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime, tactical_scene
from src.rulesets.dnd2024.combat import light, spatial
from src.rulesets.dnd2024.combat.environment import (
    query_effective_obscurement,
    query_obscurement_row,
)
from src.rulesets.dnd2024.combat.light import board_ambient, brightest_tier
from src.rulesets.dnd2024.combat.obscurement import cell_obscurement
from src.rulesets.dnd2024.combat.vision import visible_cells
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services import ruleset_gameplay
from src.webui.scene_board import scene_ambient

from dnd2024_monk_common import SequenceRng, goblin, monk_draft, monk_instance

RUNTIME = Dnd2024Runtime()
PLAYER = "player:gm"
ENEMY = "enemy:goblin-1"

BASE_BOARD: dict[str, Any] = {
    "id": "scene:geo12", "width": 12, "height": 9, "cell_size": 5,
    "distance_metric": "dnd2024", "walls": [], "lights": [],
}


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


def _at(x: int, y: int, w: int = 1, h: int = 1) -> dict[str, Any]:
    return {"x": x, "y": y, "footprint": {"w": w, "h": h}}


def _observer(actor_id: str = PLAYER, **senses: int) -> dict[str, Any]:
    return {"actor_id": actor_id, "senses": dict(senses)}


def _light(
    x: float, y: float, *, bright: float = 10.0, dim: float = 20.0,
) -> dict[str, Any]:
    return {
        "id": "light:torch", "x": x, "y": y,
        "bright_radius": bright, "dim_radius": dim, "angle": 360.0,
        "provides_vision": False, "blocked_by_walls": True,
    }


def _wall(wall_id: str = "w", *, x: float = 3.0, **overrides: Any) -> dict[str, Any]:
    wall: dict[str, Any] = {
        "id": wall_id, "x0": x, "y0": 0.0, "x1": x, "y1": 9.0,
        "blocks_movement": False, "blocks_sight": True, "blocks_light": False,
    }
    wall.update(overrides)
    return wall


def _zone(
    zone_id: str = "zone:fog", *, level: str = "heavily",
    magical: bool = False, size_ft: int = 60,
) -> dict[str, dict[str, Any]]:
    return {
        zone_id: {
            "projection": "grid_2d", "shape": "sphere", "size_ft": size_ft,
            "origin_point": {"x": 0.5, "y": 0.5},
            "level": level, "magical": magical,
        },
    }


def _combat(
    *, ambient: str | None = "dark", width: int = 12, height: int = 9,
    lights: tuple[dict[str, Any], ...] = (),
    walls: tuple[dict[str, Any], ...] = (),
    terrain: dict[str, Any] | None = None,
    zones: dict[str, dict[str, Any]] | None = None,
    positions: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    raw: dict[str, Any] = {
        **BASE_BOARD, "width": width, "height": height,
        "lights": list(lights), "walls": list(walls),
        **({"terrain": terrain} if terrain is not None else {}),
    }
    if ambient is not None:
        raw["ambient"] = ambient
    board = spatial.normalize_board(raw)
    return {
        "position_mode": "grid", "board": board,
        "spatial_position": positions if positions is not None else {
            PLAYER: _at(0, 0), ENEMY: _at(4, 0),
        },
        "zones": zones or {},
    }


def _scene_document(*, darkness: float, global_illumination: bool = False) -> dict[str, Any]:
    return {
        "schema_version": 1, "kind": "scene", "canonical_id": "scene:ambient",
        "display_name": "Ambient", "ownership": {"default": 0, "gm": 3},
        "dimensions": {"width": 1200, "height": 900},
        "grid": {"type": "square", "size": 100, "distance": 5.0, "units": "ft"},
        "environment": {
            "darkness": darkness,
            "global_illumination": global_illumination,
            "fog": {"exploration": False, "reset_policy": ""},
            "weather": "",
        },
        "placeables": {"tokens": {}, "walls": {}, "lights": {}},
    }


def _start_grid(
    sheet: dict, *, board: dict[str, Any],
    positions: dict[str, dict[str, Any]],
    enemies: list[dict[str, Any]] | None = None,
):
    engine, instance = monk_instance(RUNTIME, deepcopy(sheet), uid="gm")
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": enemies if enemies is not None else [goblin(position=5)],
        "player_positions": {"gm": 0},
        "board": deepcopy(board), "spatial_positions": deepcopy(positions),
    }, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _state(instance) -> dict[str, Any]:
    return ruleset_runtime.state(instance)


def _hide(engine, instance, rolls: tuple[int, ...] = (13,)) -> dict[str, Any]:
    return engine.resolve_intent(instance, {
        "intent_id": "hide-1", "type": "hide",
        "expected_version": int(_state(instance).get("version", 0) or 0),
        "submitted_by": "gm", "actor_id": PLAYER,
    }, SequenceRng(list(rolls)))


def _declare_obscurement(engine, instance, level: str = "heavily") -> None:
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"obs-{level}", "type": "combat.set_obscurement",
        "expected_version": int(_state(instance).get("version", 0) or 0),
        "submitted_by": "gm", "target_id": PLAYER, "level": level,
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    engine.apply_batch(instance, resolved["event_batch"])


def _declare_cover(engine, instance, level: str = "three_quarters") -> None:
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"cover-{level}", "type": "combat.set_cover",
        "expected_version": int(_state(instance).get("version", 0) or 0),
        "submitted_by": "gm", "target_id": PLAYER, "level": level,
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    engine.apply_batch(instance, resolved["event_batch"])


# ---------------------------------------------------------------------------
# 1. ambient vocabulary and scene projection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tier", ["bright", "dim", "dark"])
def test_normalize_board_keeps_a_declared_ambient_tier(tier: str) -> None:
    board = spatial.normalize_board({**BASE_BOARD, "ambient": tier})

    assert board["ambient"] == tier


def test_normalize_board_omits_absent_ambient_and_refuses_unknown() -> None:
    assert "ambient" not in spatial.normalize_board(deepcopy(BASE_BOARD))
    with pytest.raises(spatial.SpatialError) as caught:
        spatial.normalize_board({**BASE_BOARD, "ambient": "twilight"})
    assert caught.value.code == "INVALID_BOARD"
    assert "ambient" in str(caught.value)
    with pytest.raises(spatial.SpatialError):
        spatial.normalize_board({**BASE_BOARD, "ambient": 1})


def test_absent_ambient_reads_as_daylight_for_old_boards() -> None:
    assert board_ambient({}) == "bright"
    assert board_ambient({"ambient": "dark"}) == "dark"
    assert board_ambient({"ambient": "unknown"}) == "bright"


@pytest.mark.parametrize(("first", "second", "expected"), [
    ("dark", "dim", "dim"),
    ("dim", "bright", "bright"),
    ("bright", "dark", "bright"),
    ("dark", None, "dark"),
    (None, None, "dark"),
])
def test_brightest_tier_keeps_the_brighter_light(
    first: str | None, second: str | None, expected: str,
) -> None:
    assert brightest_tier(first, second) == expected


@pytest.mark.parametrize(("darkness", "global_illumination", "expected"), [
    (0.0, False, "bright"),
    (0.5, False, "dim"),
    (1.0, False, "dark"),
    (0.0, True, "bright"),
    (1.0, True, "bright"),
])
def test_scene_ambient_folds_darkness_at_its_endpoints(
    darkness: float, global_illumination: bool, expected: str,
) -> None:
    document = _scene_document(
        darkness=darkness, global_illumination=global_illumination,
    )

    assert scene_ambient(document) == expected


def test_scene_route_projects_night_into_the_board(sheet: dict) -> None:
    """The M6b night switch now reaches rules through the frozen board."""

    _engine, instance = monk_instance(RUNTIME, deepcopy(sheet), uid="gm")
    tactical_scene.apply_op(
        instance,
        {"kind": "tactical_scene_create",
         "scene": _scene_document(darkness=1.0)},
        expected_revision=0,
    )
    tactical_scene.apply_op(
        instance,
        {"kind": "tactical_scene_set_active", "scene_id": "scene:ambient"},
        expected_revision=1,
    )
    raw, _positions = ruleset_gameplay._scene_grid_start(instance, RUNTIME)
    board = spatial.normalize_board(raw)

    assert raw["ambient"] == "dark"
    assert board["ambient"] == "dark"


def test_scene_route_projects_daylight_and_global_illumination(sheet: dict) -> None:
    _engine, instance = monk_instance(RUNTIME, deepcopy(sheet), uid="gm")
    tactical_scene.apply_op(
        instance,
        {"kind": "tactical_scene_create",
         "scene": _scene_document(darkness=0.0)},
        expected_revision=0,
    )
    tactical_scene.apply_op(
        instance,
        {"kind": "tactical_scene_set_active", "scene_id": "scene:ambient"},
        expected_revision=1,
    )
    raw, _positions = ruleset_gameplay._scene_grid_start(instance, RUNTIME)
    assert raw["ambient"] == "bright"


# ---------------------------------------------------------------------------
# 2. the obscurement row reads ambient, lamps, zones and map marks as a ladder
# ---------------------------------------------------------------------------


def test_dark_ambient_makes_the_cell_heavily_obscured() -> None:
    row = query_obscurement_row(_combat(ambient="dark"), PLAYER)

    assert row["level"] == "heavily"
    assert row["blocks_sight"] is True
    assert row["sources"] == ["ambient"]


def test_bright_ambient_leaves_the_cell_clear() -> None:
    row = query_obscurement_row(_combat(ambient="bright"), PLAYER)

    assert row["level"] == "none"
    assert row["sources"] == []


def test_dim_ambient_lightly_obscures_the_cell() -> None:
    row = query_obscurement_row(_combat(ambient="dim"), PLAYER)

    assert row["level"] == "lightly"
    assert row["sources"] == ["ambient"]


def test_a_lamp_brightens_a_dark_cell_and_names_itself_as_source() -> None:
    combat = _combat(
        ambient="dark", lights=(_light(0.5, 0.5, bright=10.0, dim=20.0),),
        positions={PLAYER: _at(3, 0)},
    )

    row = query_obscurement_row(combat, PLAYER)

    # Cell (3, 0) is 15 ft from the lamp: past bright (10), inside dim (20).
    assert row["level"] == "lightly"
    assert row["sources"] == ["light"]

    bright = _combat(
        ambient="dark", lights=(_light(0.5, 0.5, bright=10.0, dim=20.0),),
        positions={PLAYER: _at(1, 0)},
    )
    assert query_obscurement_row(bright, PLAYER)["level"] == "none"
    assert query_obscurement_row(bright, PLAYER)["sources"] == []


def test_ambient_and_lamp_keep_the_brighter_not_the_later_one() -> None:
    dim_day = _combat(
        ambient="dim", lights=(_light(0.5, 0.5, bright=10.0, dim=20.0),),
        positions={PLAYER: _at(1, 0)},
    )
    assert query_obscurement_row(dim_day, PLAYER)["level"] == "none"

    dark_twilight = _combat(
        ambient="dark", lights=(_light(0.5, 0.5, bright=10.0, dim=20.0),),
        positions={PLAYER: _at(3, 0)},
    )
    assert query_obscurement_row(dark_twilight, PLAYER)["level"] == "lightly"


def test_a_map_mark_and_a_zone_cannot_lower_a_darker_source() -> None:
    combat = _combat(
        ambient="dark",
        terrain={"obscured": {"lightly": [[0, 0]]}},
    )

    row = query_obscurement_row(combat, PLAYER)

    assert row["level"] == "heavily"
    assert sorted(row["sources"]) == ["ambient", "board"]


def test_a_zone_cannot_lower_ambient_and_vice_versa() -> None:
    zone_heavy = _combat(ambient="dim", zones=_zone(level="heavily"))
    row = query_obscurement_row(zone_heavy, PLAYER)
    assert row["level"] == "heavily"
    assert sorted(row["sources"]) == ["ambient", "zone:zone:fog"]

    dark_zone_light = _combat(ambient="dark", zones=_zone(level="lightly"))
    row = query_obscurement_row(dark_zone_light, PLAYER)
    assert row["level"] == "heavily"
    assert sorted(row["sources"]) == ["ambient", "zone:zone:fog"]


def test_a_gm_declaration_is_not_lowered_by_bright_ambient() -> None:
    combat = _combat(ambient="bright")
    combat["obscurement"] = {PLAYER: {"level": "heavily", "source": "gm"}}

    row = query_obscurement_row(combat, PLAYER)

    assert row["level"] == "heavily"
    assert row["sources"] == ["gm"]


def test_cell_obscurement_reports_magical_zones_for_darkvision() -> None:
    combat = _combat(
        ambient="dark",
        zones=_zone(level="heavily", magical=True),
        positions={PLAYER: _at(0, 0)},
    )

    parts = cell_obscurement(
        combat, (0, 0), lit=light.lit_cells(combat),
    )

    assert parts.level == "heavily"
    assert parts.magical is True
    assert sorted(parts.sources) == ["ambient", "zone:zone:fog"]
    # 未声明 darkness 的 zone 只按非黑暗遮蔽计（fail closed）。
    assert parts.non_dark_level == "heavily"


# ---------------------------------------------------------------------------
# 3. effective_obscurement: senses meet light at the single exit
# ---------------------------------------------------------------------------


def test_darkness_is_heavy_to_plain_eyes_and_light_to_darkvision() -> None:
    combat = _combat(ambient="dark")
    combat["spatial_position"] = {PLAYER: _at(0, 0), ENEMY: _at(4, 0)}

    plain = query_effective_obscurement(
        combat, PLAYER, observer_senses={}, distance_ft=20,
    )
    assert plain["level"] == "heavily"
    assert plain["blocks_sight"] is True

    darkvision = query_effective_obscurement(
        combat, PLAYER, observer_senses={"darkvision": 60}, distance_ft=20,
    )
    assert darkvision["level"] == "lightly"
    assert darkvision["blocks_sight"] is False
    assert darkvision["bypass"] == "darkvision"

    too_far = query_effective_obscurement(
        combat, PLAYER, observer_senses={"darkvision": 60}, distance_ft=65,
    )
    assert too_far["level"] == "heavily"
    assert too_far["blocks_sight"] is True


def test_magical_darkness_in_a_dark_cell_still_stops_darkvision() -> None:
    combat = _combat(ambient="dark", zones=_zone(level="heavily", magical=True))

    darkvision = query_effective_obscurement(
        combat, PLAYER, observer_senses={"darkvision": 60}, distance_ft=20,
    )
    assert darkvision["level"] == "heavily"
    assert darkvision["blocks_sight"] is True
    assert darkvision["bypass"] == "darkvision_fails_magical_darkness"

    truesight = query_effective_obscurement(
        combat, PLAYER, observer_senses={"truesight": 60}, distance_ft=20,
    )
    assert truesight["level"] == "none"
    assert truesight["blocks_sight"] is False
    assert truesight["bypass"] == "truesight"


def test_fog_lightly_obscures_without_blocking_sight() -> None:
    """Acceptance: in fog you can still be attacked (lightly, not heavily)."""

    combat = _combat(ambient="bright", zones=_zone(level="lightly", magical=False))

    answer = query_effective_obscurement(
        combat, PLAYER, observer_senses={}, distance_ft=20,
    )

    assert answer["level"] == "lightly"
    assert answer["blocks_sight"] is False


def test_a_lamp_in_a_dark_cell_turns_heavy_into_clear_for_plain_eyes() -> None:
    combat = _combat(
        ambient="dark", lights=(_light(0.5, 0.5, bright=10.0, dim=20.0),),
        positions={PLAYER: _at(1, 0)},
    )

    answer = query_effective_obscurement(
        combat, PLAYER, observer_senses={}, distance_ft=20,
    )

    assert answer["level"] == "none"
    assert answer["blocks_sight"] is False


# ---------------------------------------------------------------------------
# 4. visible_cells reads the same cell assembly
# ---------------------------------------------------------------------------


def test_bright_ambient_lights_every_unblocked_cell() -> None:
    combat = _combat(ambient="bright")
    seen = visible_cells(combat, _observer(PLAYER))

    assert (0, 0) in seen
    assert (11, 8) in seen
    assert len(seen) == 12 * 9


def test_dim_ambient_leaves_every_cell_visible() -> None:
    """Dim light is lightly obscured: still visible to plain sight."""

    combat = _combat(ambient="dim")
    seen = visible_cells(combat, _observer(PLAYER))

    assert len(seen) == 12 * 9


def test_dark_ambient_hides_cells_beyond_darkvision() -> None:
    combat = _combat(
        ambient="dark", width=20, height=2,
        positions={PLAYER: _at(0, 0)},
    )

    plain = visible_cells(combat, _observer(PLAYER))
    assert plain == {(0, 0)}

    darkvision = visible_cells(combat, _observer(PLAYER, darkvision=60))
    assert (12, 0) in darkvision  # exactly 60 ft, inclusive
    assert (13, 0) not in darkvision  # 65 ft


def test_a_lamp_makes_a_dark_room_visible_to_plain_sight() -> None:
    combat = _combat(
        ambient="dark", lights=(_light(0.5, 0.5, bright=10.0, dim=20.0),),
        positions={PLAYER: _at(0, 0)},
    )

    seen = visible_cells(combat, _observer(PLAYER))

    assert (1, 0) in seen  # 5 ft from the lamp: bright
    assert (3, 0) in seen  # 15 ft: dim, still visible
    assert (11, 8) not in seen  # unlit darkness


def test_bright_ambient_does_not_let_sight_through_a_wall() -> None:
    combat = _combat(
        ambient="bright", walls=(_wall("wall:mid", x=3.0),),
        positions={PLAYER: _at(0, 0)},
    )

    seen = visible_cells(combat, _observer(PLAYER))

    assert (2, 0) in seen
    assert (4, 0) not in seen


# ---------------------------------------------------------------------------
# 5. Hide's third prerequisite: out of every enemy's line of sight
# ---------------------------------------------------------------------------


def _grid_board(ambient: str, *, walls: tuple = ()) -> dict[str, Any]:
    return {**BASE_BOARD, "ambient": ambient, "walls": list(walls)}


def test_hide_is_allowed_in_darkness_no_enemy_can_see_through(sheet: dict) -> None:
    engine, instance = _start_grid(
        sheet,
        board=_grid_board("dark"),
        positions={PLAYER: _at(1, 1), ENEMY: _at(5, 5)},
    )

    resolved = _hide(engine, instance)

    assert resolved["ok"] is True, resolved


def test_hide_is_denied_when_a_darkvision_enemy_sees_the_hider(sheet: dict) -> None:
    enemy = {**goblin(position=5), "senses": {"darkvision": 60}}
    engine, instance = _start_grid(
        sheet,
        board=_grid_board("dark"),
        positions={PLAYER: _at(1, 1), ENEMY: _at(5, 5)},
        enemies=[enemy],
    )

    resolved = _hide(engine, instance)

    assert resolved["ok"] is False
    assert "in an enemy's line of sight" in str(resolved.get("error"))
    actions = engine.available_intents(instance, "gm")
    hide = next(row for row in actions if row["type"] == "hide")
    assert hide["available"] is False
    assert hide["unavailable_reason"] == "in an enemy's line of sight"


def test_hide_is_allowed_when_darkvision_enemy_is_out_of_range(sheet: dict) -> None:
    enemy = {**goblin(position=13), "senses": {"darkvision": 60}}
    board = {**_grid_board("dark"), "width": 20}
    engine, instance = _start_grid(
        sheet,
        board=board,
        positions={PLAYER: _at(0, 0), ENEMY: _at(13, 0)},
        enemies=[enemy],
    )

    resolved = _hide(engine, instance)

    assert resolved["ok"] is True, resolved


def test_hide_third_gate_respects_a_sight_wall(sheet: dict) -> None:
    """Three-quarters cover opens the attempt; the wall keeps it unseen."""

    engine, instance = _start_grid(
        sheet,
        board=_grid_board("bright", walls=(_wall("wall:mid", x=3.0),)),
        positions={PLAYER: _at(1, 1), ENEMY: _at(5, 1)},
    )
    _declare_cover(engine, instance)

    assert _hide(engine, instance)["ok"] is True


def test_hide_third_gate_denies_plain_sight_across_open_ground(sheet: dict) -> None:
    engine, instance = _start_grid(
        sheet,
        board=_grid_board("bright"),
        positions={PLAYER: _at(1, 1), ENEMY: _at(5, 1)},
    )
    _declare_cover(engine, instance)

    resolved = _hide(engine, instance)

    assert resolved["ok"] is False
    assert "in an enemy's line of sight" in str(resolved.get("error"))


def test_declared_heavy_obscurement_shields_a_hider_in_plain_sight(sheet: dict) -> None:
    engine, instance = _start_grid(
        sheet,
        board=_grid_board("bright"),
        positions={PLAYER: _at(1, 1), ENEMY: _at(5, 1)},
    )
    _declare_obscurement(engine, instance, "heavily")

    assert _hide(engine, instance)["ok"] is True

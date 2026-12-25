"""S0-GEO15 + GEO6 W2: wall-shaped zones on the board's three channels, and
what heavy obscurement does to a lamp.

A wall spell leaves a line on the board.  W2 makes that line a real obstacle on
the ``move`` / ``sight`` / ``light`` channels, with the same three boolean
facts the board's own walls carry (``blocks_movement`` / ``blocks_sight`` /
``blocks_light``), explicitly declared by every wall-shaped area at load time.
Every derived reader that already asked a board wall now also asks the
wall-shaped zones: ``visible_cells``, ``wall_cover_row``, ``check_move``,
``reachable_cells``, ``forced_target_cell``, ``automatic_move_target``,
``lit_cells`` and the area line-of-effect test.  A zone's own wall never blocks
the settlement that emanates from it.

GEO15 adds the cell-level side: a heavily obscuring grid zone covering a cell
ignores lamps there while leaving the board's ambient baseline alone.  The
wall's own settlement, sight, and difficult-terrain pricing are all pinned
here as controls so a later refactor cannot quietly drop one.
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import environment, light, spatial, terrain, vision
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.combat.effect_items import (
    AREA_ORDER,
    normalize_spell_effect,
    validate_effect_item,
)
from src.rulesets.dnd2024.combat.line_of_effect import within_line_of_effect
from src.rulesets.dnd2024.combat.obscurement import (
    actor_light_tier,
    cell_light_tier,
)
from src.rulesets.dnd2024.combat.reducer_spatial import _reduce_zone_created
from src.rulesets.dnd2024.combat.spatial_walls import wall_blocks
from src.rulesets.dnd2024.combat.zone_walls import (
    LEGACY_WALL_CHANNEL_DEFAULTS,
    WALL_CHANNEL_FIELDS,
    combat_zone_walls,
    zone_channel_fields,
    zone_wall_segment,
    zone_wall_segments,
)

from test_dnd2024_wall import (
    PLAYER as WALL_PLAYER,
    _cast as _cast_wall,
    _end_turn,
    _fight,
    _hp,
    _move,
    _of,
    _turn_to,
    _zone,
)

PLAYER = "player:gm"
ENEMY = "enemy:goblin-1"
CATALOG_PATH = Path(__file__).resolve().parents[2] / (
    "templates/rulesets/dnd2024_srd/content/combat_catalogs/srd_combat_core.json"
)


# ---- pure helpers ----------------------------------------------------------


def _at(x: int, y: int, w: int = 1, h: int = 1) -> dict[str, Any]:
    return {"x": x, "y": y, "footprint": {"w": w, "h": h}}


def _board(
    width: int = 12, height: int = 9, cell_size: int = 5, *,
    walls: tuple = (), lights: tuple = (), ambient: str | None = None,
) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "id": "scene:zone-cells", "width": width, "height": height,
        "cell_size": cell_size, "walls": list(walls), "lights": list(lights),
    }
    if ambient is not None:
        raw["ambient"] = ambient
    return spatial.normalize_board(raw)


def _combat(
    *, width: int = 12, height: int = 9, cell_size: int = 5,
    walls: tuple = (), lights: tuple = (), ambient: str | None = None,
    zones: dict[str, dict[str, Any]] | None = None,
    positions: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "position_mode": "grid",
        "board": _board(
            width, height, cell_size, walls=walls, lights=lights,
            ambient=ambient,
        ),
        "spatial_position": positions or {},
        "zones": zones or {},
        "economy": {},
        "enemies": {},
    }


def _wall_zone(
    zone_id: str, *, x: float = 3.0, y0: float = 0.0, y1: float = 9.0,
    movement: bool = False, sight: bool = True, light_channel: bool = True,
    **overrides: Any,
) -> dict[str, Any]:
    """A vertical wall-shaped zone from ``y0`` to ``y1`` at cell-space ``x``."""

    zone: dict[str, Any] = {
        "shape": "wall", "projection": "grid_2d",
        "length_ft": (y1 - y0) * 5, "width_ft": 1,
        "origin_point": {"x": x, "y": (y0 + y1) / 2.0},
        "direction_deg": 90.0,
        "blocks_movement": movement,
        "blocks_sight": sight,
        "blocks_light": light_channel,
    }
    zone.update(overrides)
    return zone


def _torch(
    x: float, y: float, *, bright: float = 20.0, dim: float = 20.0,
    blocked_by_walls: bool = False,
) -> dict[str, Any]:
    return {
        "id": "light:torch", "x": x, "y": y,
        "bright_radius": bright, "dim_radius": dim, "angle": 360.0,
        "provides_vision": False, "blocked_by_walls": blocked_by_walls,
    }


def _heavy_zone(
    origin: tuple[float, float] = (1.5, 1.5), *, level: str = "heavily",
) -> dict[str, dict[str, Any]]:
    return {
        "fog-1": {
            "projection": "grid_2d", "shape": "cube", "size_ft": 5,
            "origin_point": {"x": origin[0], "y": origin[1]},
            "level": level, "magical": False,
        },
    }


def _shipped_wall_effect() -> dict[str, Any]:
    core = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return deepcopy(core["spell_effects"]["wall_of_fire"])


def _wall_declaration(**overrides: Any) -> dict[str, Any]:
    effect: dict[str, Any] = {
        "mode": "area", "shape": "wall", "length_ft": 60, "width_ft": 1,
        "range": 120, "wall_side": "right",
        "blocks_movement": False, "blocks_sight": True, "blocks_light": True,
        "settlements": [{
            "at": "holder_turn_end", "subject": "all", "save": "none",
            "wall_side_reach_ft": 10,
            "effect_items": [{"damage": {"dice": "5d8", "type": "fire"}}],
        }],
    }
    effect.update(overrides)
    return effect


def _sphere_declaration(**overrides: Any) -> dict[str, Any]:
    effect: dict[str, Any] = {
        "mode": "area", "shape": "sphere", "size_ft": 20, "range": 60,
        "settlements": [{
            "at": "on_create", "subject": "all", "save": "dex",
            "effect_items": [{"damage": {"dice": "8d6", "type": "fire"}}],
        }],
    }
    effect.update(overrides)
    return effect


# ---- A. zone to wall-segment conversion -----------------------------------


def test_a_wall_zone_segment_is_its_centre_line() -> None:
    horizontal = {
        "shape": "wall", "length_ft": 30, "width_ft": 1,
        "origin_point": {"x": 4.5, "y": 3.0}, "direction_deg": 0,
        "blocks_movement": False, "blocks_sight": True, "blocks_light": True,
    }
    segment = zone_wall_segment("z", horizontal, cell_size=5)
    assert segment is not None
    assert segment["id"] == "zone:z"
    assert segment["x0"] == pytest.approx(1.5)
    assert segment["y0"] == pytest.approx(3.0)
    assert segment["x1"] == pytest.approx(7.5)
    assert segment["y1"] == pytest.approx(3.0)

    vertical = {
        **horizontal, "length_ft": 45,
        "origin_point": {"x": 3.0, "y": 4.5}, "direction_deg": 90.0,
    }
    turned = zone_wall_segment("v", vertical, cell_size=5)
    assert turned is not None
    assert turned["x0"] == pytest.approx(3.0, abs=1e-9)
    assert turned["y0"] == pytest.approx(0.0, abs=1e-9)
    assert turned["x1"] == pytest.approx(3.0, abs=1e-9)
    assert turned["y1"] == pytest.approx(9.0, abs=1e-9)

    # Thickness and the chosen side affect damage geometry, never the line.
    thick = {
        **horizontal, "width_ft": 10, "wall_side": "left", "wall_reach_ft": 15,
    }
    assert zone_wall_segment("z", thick, cell_size=5) == segment


@pytest.mark.parametrize(
    "shape", ["sphere", "cube", "cylinder", "emanation", "cone", "line"],
)
def test_only_wall_shaped_zones_produce_segments(shape: str) -> None:
    zone = {
        "shape": shape, "size_ft": 20, "length_ft": 45,
        "origin_point": {"x": 3.0, "y": 4.5}, "direction_deg": 90.0,
        "blocks_movement": True, "blocks_sight": True, "blocks_light": True,
    }
    assert zone_wall_segment(shape, zone, cell_size=5) is None
    assert zone_wall_segments({shape: zone}, cell_size=5) == ()


@pytest.mark.parametrize(
    "missing", ["origin_point", "direction_deg", "length_ft"],
)
def test_an_incomplete_wall_zone_produces_no_segment(missing: str) -> None:
    zone: dict[str, Any] = {
        "shape": "wall", "length_ft": 45,
        "origin_point": {"x": 3.0, "y": 4.5}, "direction_deg": 90.0,
        "blocks_movement": False, "blocks_sight": True, "blocks_light": True,
    }
    zone.pop(missing)
    assert zone_wall_segment("z", zone, cell_size=5) is None
    assert zone_wall_segments({"z": zone}, cell_size=5) == ()


def test_legacy_wall_zones_fall_back_to_the_old_fire_wall_channels() -> None:
    base = {
        "shape": "wall", "length_ft": 45, "width_ft": 1,
        "origin_point": {"x": 3.0, "y": 4.5}, "direction_deg": 90.0,
    }
    legacy = zone_wall_segment("old", base, cell_size=5)
    assert legacy is not None
    assert {key: legacy[key] for key in WALL_CHANNEL_FIELDS} == (
        LEGACY_WALL_CHANNEL_DEFAULTS
    )
    assert LEGACY_WALL_CHANNEL_DEFAULTS == {
        "blocks_movement": False, "blocks_sight": True, "blocks_light": True,
    }
    explicit = zone_wall_segment(
        "new",
        {**base, "blocks_movement": True, "blocks_sight": False,
         "blocks_light": False},
        cell_size=5,
    )
    assert explicit is not None
    assert (
        explicit["blocks_movement"], explicit["blocks_sight"],
        explicit["blocks_light"],
    ) == (True, False, False)


def test_zone_wall_history_can_exclude_one_zone_and_tolerates_missing_boards() -> None:
    zones = {
        "one": _wall_zone("one", x=3.0),
        "two": _wall_zone("two", x=5.0),
    }
    assert [
        segment["id"]
        for segment in zone_wall_segments(zones, cell_size=5, exclude_id="two")
    ] == ["zone:one"]
    assert [
        segment["id"] for segment in zone_wall_segments(zones, cell_size=5)
    ] == ["zone:one", "zone:two"]
    assert zone_wall_segments(zones, cell_size=0) == ()
    assert zone_wall_segments([], cell_size=5) == ()

    assert combat_zone_walls({}) == ()
    assert combat_zone_walls({"position_mode": "grid"}) == ()
    assert combat_zone_walls({"board": {"width": 12, "height": 9}}) == ()
    assert combat_zone_walls({"board": {"cell_size": 5}, "zones": []}) == ()
    assert combat_zone_walls(None) == ()

    combat = _combat(zones=zones)
    assert [
        segment["id"]
        for segment in combat_zone_walls(combat, exclude_id="one")
    ] == ["zone:two"]


# ---- B. the channels answer for wall-shaped zones --------------------------


def test_a_sight_wall_zone_hides_the_far_side_from_visible_cells() -> None:
    wall = _wall_zone("zone-wall", x=3.0, sight=True)
    observer = {"actor_id": PLAYER, "senses": {}}
    combat = _combat(
        ambient="bright", zones={"zone-wall": wall},
        positions={PLAYER: _at(0, 4)},
    )
    seen = vision.visible_cells(combat, observer)
    assert (2, 4) in seen
    assert (4, 4) not in seen

    clear = _combat(
        ambient="bright",
        zones={"zone-wall": _wall_zone("zone-wall", x=3.0, sight=False)},
        positions={PLAYER: _at(0, 4)},
    )
    assert (4, 4) in vision.visible_cells(clear, observer)


def test_a_sight_wall_zone_gives_total_cover() -> None:
    wall = _wall_zone("zone-wall", x=3.0, sight=True)
    combat = _combat(
        zones={"zone-wall": wall},
        positions={"near": _at(2, 4), "far": _at(4, 4)},
    )
    row = environment.wall_cover_row(combat, "near", "far")
    assert row is not None
    assert row["level"] == "total"
    assert row["sources"] == ["wall:zone:zone-wall"]

    open_combat = _combat(
        zones={"zone-wall": _wall_zone("zone-wall", x=3.0, sight=False)},
        positions={"near": _at(2, 4), "far": _at(4, 4)},
    )
    assert environment.wall_cover_row(open_combat, "near", "far") is None


def test_a_move_wall_zone_blocks_check_move_only_when_declared() -> None:
    payload = {"target_cell": {"x": 5, "y": 4}}
    blocking = _combat(
        zones={"zone-wall": _wall_zone("zone-wall", x=3.0, movement=True)},
        positions={PLAYER: _at(1, 4)},
    )
    with pytest.raises(spatial.SpatialError) as caught:
        spatial.check_move(blocking, PLAYER, payload, budget_ft=30)
    assert caught.value.code == "GRID_MOVE_BLOCKED_BY_WALL"

    clear = _combat(
        zones={"zone-wall": _wall_zone("zone-wall", x=3.0, movement=False)},
        positions={PLAYER: _at(1, 4)},
    )
    assert spatial.check_move(clear, PLAYER, payload, budget_ft=30) == 20


def test_reachable_cells_uses_the_straight_move_against_a_move_wall_zone() -> None:
    blocking = _combat(
        zones={"zone-wall": _wall_zone("zone-wall", x=3.0, movement=True)},
        positions={PLAYER: _at(0, 3)},
    )
    full = terrain.reachable_cells(blocking, PLAYER, budget_ft=30)
    assert (2, 0) in full
    assert (3, 3) not in full
    assert (4, 3) not in full
    assert all(x < 3 for x, _y in full), "整宽的墙不能穿过去"

    gap = _combat(
        zones={"zone-wall": _wall_zone(
            "zone-wall", x=3.0, y0=1.5, y1=4.5, movement=True,
        )},
        positions={PLAYER: _at(0, 0)},
    )
    through_gap = terrain.reachable_cells(gap, PLAYER, budget_ft=30)
    assert (4, 0) in through_gap, "直线穿过缺口才可达"
    blocked = _combat(
        zones={"zone-wall": _wall_zone(
            "zone-wall", x=3.0, y0=1.5, y1=4.5, movement=True,
        )},
        positions={PLAYER: _at(0, 3)},
    )
    assert (4, 3) not in terrain.reachable_cells(blocked, PLAYER, budget_ft=30), (
        "弯过去是另一次移动，不在这条直线上"
    )

    open_combat = _combat(
        zones={"zone-wall": _wall_zone("zone-wall", x=3.0, movement=False)},
        positions={PLAYER: _at(0, 3)},
    )
    straight = terrain.reachable_cells(open_combat, PLAYER, budget_ft=30)
    assert straight[(4, 3)] == 20, "不挡路的墙区域照常可达"


def test_forced_and_automatic_moves_do_not_cross_a_move_wall_zone() -> None:
    wall = _wall_zone("zone-wall", x=3.0, movement=True)
    forced_combat = _combat(
        positions={PLAYER: _at(0, 2), ENEMY: _at(1, 2)},
        zones={"zone-wall": wall},
    )
    assert spatial.forced_target_cell(
        forced_combat, ENEMY, {"feet": 15, "away_from": PLAYER},
    ) == {"x": 2, "y": 2}

    auto_combat = _combat(
        positions={PLAYER: _at(0, 2), ENEMY: _at(4, 2)},
        zones={"zone-wall": wall},
    )
    assert spatial.automatic_move_target(
        auto_combat, PLAYER, ENEMY, 30,
    ) == {"x": 2, "y": 2}

    open_wall = _wall_zone("zone-wall", x=3.0, movement=False)
    open_forced = _combat(
        positions={PLAYER: _at(0, 2), ENEMY: _at(1, 2)},
        zones={"zone-wall": open_wall},
    )
    assert spatial.forced_target_cell(
        open_forced, ENEMY, {"feet": 15, "away_from": PLAYER},
    ) == {"x": 4, "y": 2}
    open_auto = _combat(
        positions={PLAYER: _at(0, 2), ENEMY: _at(4, 2)},
        zones={"zone-wall": open_wall},
    )
    assert spatial.automatic_move_target(
        open_auto, PLAYER, ENEMY, 30,
    ) == {"x": 3, "y": 2}


def test_a_light_wall_zone_blocks_the_light_channel_independently() -> None:
    torch = _torch(1.5, 4.5, bright=30.0, dim=30.0, blocked_by_walls=True)
    shadow = _wall_zone(
        "zone-wall", x=3.0, sight=False, light_channel=True,
    )
    cells = light.lit_cells(_combat(
        lights=(torch,), zones={"zone-wall": shadow},
    ))
    assert cells[(1, 4)] == "bright"
    assert cells[(2, 4)] == "bright"
    assert (4, 4) not in cells

    clear = _wall_zone("zone-wall", x=3.0, sight=True, light_channel=False)
    lit_through = light.lit_cells(_combat(
        lights=(torch,), zones={"zone-wall": clear},
    ))
    assert lit_through[(4, 4)] == "bright", "不挡光的墙不拦灯，即使它挡视线"


def test_an_area_settlement_excludes_its_own_wall_and_obeys_other_zones() -> None:
    own = _wall_zone("own-wall", x=3.0)
    area = {
        "shape": "sphere", "size_ft": 20, "projection": "grid_2d",
        "origin_point": {"x": 1.0, "y": 4.5},
    }
    combat = _combat(
        positions={PLAYER: _at(4, 4)},
        zones={"own-wall": own, "fireball-zone": area},
    )
    assert within_line_of_effect(
        combat, own, [PLAYER], exclude_id="own-wall",
    ) == [PLAYER]
    assert within_line_of_effect(combat, own, [PLAYER]) == [], (
        "不排除自己时，自己的墙会挡住自己"
    )

    blocker = _wall_zone("blocker", x=5.0)
    spread = _combat(
        positions={"near": _at(2, 4), "far": _at(6, 4)},
        zones={"fireball-zone": area, "blocker": blocker},
    )
    assert within_line_of_effect(
        spread, area, ["near", "far"], exclude_id="fireball-zone",
    ) == ["near"]


def test_a_cast_wall_blocks_sight_and_light_and_still_settles_its_own_turn_end() -> None:
    engine, instance = _fight()
    events = _cast_wall(engine, instance, origin={"x": 3.5, "y": 6.5})
    created = _of(events, "dnd2024.zone.created")
    assert len(created) == 1
    assert [created[0][key] for key in WALL_CHANNEL_FIELDS] == [
        False, True, True,
    ]
    zone = _zone(instance)
    assert [zone[key] for key in WALL_CHANNEL_FIELDS] == [False, True, True]

    combat = ruleset_runtime.state(instance)["combat"]
    _move(instance, WALL_PLAYER, 5, 5)
    _move(instance, ENEMY, 5, 8)
    observer = {"actor_id": WALL_PLAYER, "senses": {}}
    seen = vision.visible_cells(combat, observer)
    assert (5, 5) in seen
    assert (5, 8) not in seen, "火墙不透明：对面格看不见"

    combat["board"] = {
        **combat["board"],
        "lights": [_torch(5.5, 5.5, bright=30.0, dim=30.0, blocked_by_walls=True)],
    }
    lit = light.lit_cells(combat)
    assert lit.get((5, 5)) == "bright"
    assert (5, 8) not in lit, "火墙挡灯：对面格不被火把照亮"

    _move(instance, ENEMY, 5, 7)
    before = _hp(engine, instance, ENEMY)
    _turn_to(engine, instance, ENEMY)
    turn_events = _end_turn(engine, instance)
    settled = _of(turn_events, "dnd2024.zone.settled")
    assert [event["boundary"] for event in settled] == ["holder_turn_end"]
    assert _hp(engine, instance, ENEMY) < before, "自己的墙不挡自己的回合末结算"


# ---- C. heavy obscurement hides lamps (GEO15) ------------------------------


def test_heavy_obscurement_ignores_lamps_and_keeps_the_ambient_baseline() -> None:
    torch = _torch(3.5, 3.5, bright=20.0, dim=20.0, blocked_by_walls=False)
    dark = _combat(
        ambient="dark", lights=(torch,), zones=_heavy_zone((1.5, 1.5)),
    )
    assert cell_light_tier(dark, (1, 1)) == "dark"
    assert cell_light_tier(dark, (3, 3)) == "bright", "未覆盖格不受影响"

    clear = _combat(ambient="dark", lights=(torch,))
    assert cell_light_tier(clear, (1, 1)) == "bright"

    light_mist = _combat(
        ambient="dark", lights=(torch,),
        zones=_heavy_zone((2.5, 2.5), level="lightly"),
    )
    assert cell_light_tier(light_mist, (2, 2)) == "bright", "轻遮蔽不忽略灯"

    daylight = _combat(
        ambient="bright", lights=(torch,), zones=_heavy_zone((1.5, 1.5)),
    )
    assert cell_light_tier(daylight, (1, 1)) == "bright", "ambient 不被雾挡住"


def test_a_torch_inside_heavy_fog_does_not_raise_the_actor_light_tier() -> None:
    torch = _torch(3.5, 3.5, bright=20.0, dim=20.0, blocked_by_walls=False)
    foggy = _combat(
        ambient="dark", lights=(torch,), zones=_heavy_zone((1.5, 1.5)),
        positions={PLAYER: _at(1, 1)},
    )
    assert actor_light_tier(foggy, PLAYER) == "dark"

    clear = _combat(
        ambient="dark", lights=(torch,), positions={PLAYER: _at(1, 1)},
    )
    assert actor_light_tier(clear, PLAYER) == "bright"


def test_lit_cells_still_reports_the_lamp_geometry_under_heavy_fog() -> None:
    torch = _torch(3.5, 3.5, bright=20.0, dim=20.0, blocked_by_walls=False)
    combat = _combat(
        ambient="dark", lights=(torch,), zones=_heavy_zone((1.5, 1.5)),
    )
    assert light.lit_cells(combat)[(1, 1)] == "bright"


# ---- D. validation, normalisation, and the reducer ------------------------


def test_the_loader_requires_the_three_wall_channels_on_a_wall() -> None:
    Dnd2024CombatCatalog._validate_area_effect(_wall_declaration(), "probe")
    for key in WALL_CHANNEL_FIELDS:
        missing = _wall_declaration()
        missing.pop(key)
        with pytest.raises(CombatCatalogError, match=key):
            Dnd2024CombatCatalog._validate_area_effect(missing, "probe")
    for bad in (1, "yes"):
        for key in WALL_CHANNEL_FIELDS:
            with pytest.raises(CombatCatalogError, match=key):
                Dnd2024CombatCatalog._validate_area_effect(
                    _wall_declaration(**{key: bad}), "probe",
                )


def test_the_loader_refuses_wall_channels_outside_a_wall_and_accepts_the_shipped_fire() -> None:
    Dnd2024CombatCatalog._validate_area_effect(_sphere_declaration(), "probe")
    with pytest.raises(CombatCatalogError, match="only applies to a wall"):
        Dnd2024CombatCatalog._validate_area_effect(
            _sphere_declaration(blocks_sight=True), "probe",
        )
    shipped = _shipped_wall_effect()
    Dnd2024CombatCatalog._validate_area_effect(shipped, "wall_of_fire")
    assert (shipped["blocks_movement"], shipped["blocks_sight"],
            shipped["blocks_light"]) == (False, True, True)


def test_a_wall_area_normalises_its_channel_facts_into_the_area_item() -> None:
    effect = _shipped_wall_effect()
    assert AREA_ORDER[-3:] == WALL_CHANNEL_FIELDS
    _, items = normalize_spell_effect(effect)
    area = next(item["area"] for item in items if "area" in item)
    assert list(area) == [key for key in AREA_ORDER if key in effect]
    assert {key: area[key] for key in WALL_CHANNEL_FIELDS} == {
        "blocks_movement": False, "blocks_sight": True, "blocks_light": True,
    }
    validate_effect_item(
        next(item for item in items if "area" in item), "wall_of_fire",
    )


def test_the_reducer_stores_wall_channels_and_leaves_legacy_walls_keyless() -> None:
    snapshot = {"ruleset_state": {"combat": {"zones": {}}}}
    _reduce_zone_created(snapshot, {
        "type": "dnd2024.zone.created", "zone_id": "wall-new", "shape": "wall",
        "blocks_movement": False, "blocks_sight": True, "blocks_light": True,
        "origin_point": {"x": 3.0, "y": 4.5}, "direction_deg": 90.0,
        "length_ft": 45, "width_ft": 1, "projection": "grid_2d",
    }, None)
    stored = snapshot["ruleset_state"]["combat"]["zones"]["wall-new"]
    assert {key: stored[key] for key in WALL_CHANNEL_FIELDS} == {
        "blocks_movement": False, "blocks_sight": True, "blocks_light": True,
    }

    legacy_snapshot = {"ruleset_state": {"combat": {"zones": {}}}}
    _reduce_zone_created(legacy_snapshot, {
        "type": "dnd2024.zone.created", "zone_id": "wall-old", "shape": "wall",
        "origin_point": {"x": 3.0, "y": 4.5}, "direction_deg": 90.0,
        "length_ft": 45, "width_ft": 1, "projection": "grid_2d",
    }, None)
    legacy = legacy_snapshot["ruleset_state"]["combat"]["zones"]["wall-old"]
    assert not any(key in legacy for key in WALL_CHANNEL_FIELDS)

    board = _board()
    start = {"x": 2, "y": 4, "footprint": {"w": 1, "h": 1}}
    end = {"x": 4, "y": 4, "footprint": {"w": 1, "h": 1}}
    segments = combat_zone_walls({
        "position_mode": "grid", "board": board, "zones": {"wall-old": legacy},
    })
    assert len(segments) == 1
    assert wall_blocks(
        board, start, end, channel="move", extra_walls=segments,
    ) is False
    assert wall_blocks(
        board, start, end, channel="sight", extra_walls=segments,
    ) is True
    assert wall_blocks(
        board, start, end, channel="light", extra_walls=segments,
    ) is True


def test_zone_channel_fields_keep_non_walls_unchanged() -> None:
    assert zone_channel_fields(_sphere_declaration(
        blocks_movement=True,
    )) == {}
    assert zone_channel_fields({"shape": "wall", "blocks_movement": False}) == {
        "blocks_movement": False,
    }


# ---- E. difficult terrain regression --------------------------------------


def test_a_difficult_terrain_zone_adds_one_cell_to_move_cost() -> None:
    mud = {
        "projection": "grid_2d", "shape": "cube", "size_ft": 5,
        "origin_point": {"x": 2.5, "y": 0.5}, "level": "none",
        "difficult_terrain": True,
    }
    flat = _combat(positions={PLAYER: _at(0, 0)})
    muddy = _combat(
        positions={PLAYER: _at(0, 0)}, zones={"mud": mud},
    )
    target = {"x": 2, "y": 0}
    assert terrain.move_cost_ft(flat, PLAYER, target) == 10
    assert terrain.move_cost_ft(muddy, PLAYER, target) == 15

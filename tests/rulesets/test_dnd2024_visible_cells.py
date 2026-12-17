"""S0-GEO11: which cells a creature can see, in the six-step priority order.

The three inputs of visibility are now all board facts: the ``sight`` wall
channel (W0, #1101), the per-cell light tiers (GEO10, ``light.lit_cells``) and
the observer's senses (GEO8, ``sense_map``).  This slice is their first
reader.  It answers one observer-relative question and returns a pure set: it
does not fold light into ``effective_obscurement`` (GEO12 owns that exit),
does not wire a consumer, and writes nothing back to ``combat``.

The six steps of the line contract (master spec §4.2 / §2.1) each have their
own case below: blindsight without light, magical darkness against truesight
and darkvision, per-cell lighting, bright light, dim light, and darkness
answered by darkvision in range.  The remaining cases pin the boundaries a
"reasonable looking" implementation gets wrong: walls block on ``sight`` only
(even in bright light, and mentally separating them from ``light``), open
doors, the map's own fog marks, and the shape of lenient inputs.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import light, spatial
from src.rulesets.dnd2024.combat.obscurement import light_obscurement
from src.rulesets.dnd2024.combat.vision import visible_cells
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_actor_view_senses import _sheet
from test_dnd2024_combat import _instance_with_sheet, _start

RUNTIME = Dnd2024Runtime()
PLAYER = "player:gm"


def _at(x: int, y: int, w: int = 1, h: int = 1) -> dict[str, Any]:
    return {"x": x, "y": y, "footprint": {"w": w, "h": h}}


def _observer(actor_id: str = PLAYER, **senses: int) -> dict[str, Any]:
    return {"actor_id": actor_id, "senses": dict(senses)}


def _light(
    x: float, y: float, *, bright: float = 10.0, dim: float = 20.0,
    blocked_by_walls: bool = True,
) -> dict[str, Any]:
    return {
        "id": "light:torch", "x": x, "y": y,
        "bright_radius": bright, "dim_radius": dim, "angle": 360.0,
        "provides_vision": False, "blocked_by_walls": blocked_by_walls,
    }


def _wall(wall_id: str = "w", **overrides: Any) -> dict[str, Any]:
    wall: dict[str, Any] = {
        "id": wall_id, "x0": 3.0, "y0": 0.0, "x1": 3.0, "y1": 9.0,
        "blocks_movement": False, "blocks_sight": True, "blocks_light": False,
    }
    wall.update(overrides)
    return wall


def _darkness(
    *, origin: tuple[float, float] = (0.5, 0.5), size_ft: int = 60,
    magical: bool = True, level: str = "heavily",
) -> dict[str, dict[str, Any]]:
    return {
        "darkness-1": {
            "projection": "grid_2d", "shape": "sphere", "size_ft": size_ft,
            "origin_point": {"x": origin[0], "y": origin[1]},
            "level": level, "magical": magical,
        },
    }


def _combat(
    *, width: int = 12, height: int = 9, cell_size: int = 5,
    walls: tuple[dict[str, Any], ...] = (),
    lights: tuple[dict[str, Any], ...] = (),
    terrain: dict[str, Any] | None = None,
    zones: dict[str, dict[str, Any]] | None = None,
    positions: dict[str, dict[str, Any]] | None = None,
    doors: dict[str, str] | None = None,
    ambient: str | None = "dark",
) -> dict[str, Any]:
    board = spatial.normalize_board({
        "id": "scene:vision", "width": width, "height": height,
        "cell_size": cell_size, "walls": list(walls), "lights": list(lights),
        **({"terrain": terrain} if terrain is not None else {}),
        **({"ambient": ambient} if ambient is not None else {}),
    })
    combat: dict[str, Any] = {
        "position_mode": "grid", "board": board,
        "spatial_position": positions if positions is not None else {PLAYER: _at(0, 0)},
        "zones": zones or {},
    }
    if doors is not None:
        combat["doors"] = doors
    return combat


# ---- the six steps -------------------------------------------------------


def test_step_one_blindsight_sees_without_light_within_range() -> None:
    """A dark board, no lamp, no darkvision: blindsight alone answers."""

    combat = _combat()
    seen = visible_cells(combat, _observer(PLAYER, blindsight=30))

    assert (6, 0) in seen  # 6 cells = 30 ft, inclusive
    assert (6, 6) in seen  # diagonal 6 cells = 30 ft (Chebyshev)
    assert (7, 0) not in seen  # 35 ft
    assert (7, 7) not in seen


def test_step_two_truesight_sees_through_magical_darkness() -> None:
    combat = _combat(zones=_darkness())

    seen = visible_cells(combat, _observer(PLAYER, truesight=60))

    assert (3, 3) in seen  # 15 ft away, inside the magical darkness
    assert (8, 8) in seen  # 40 ft, still within truesight


def test_step_two_magical_darkness_blinds_darkvision_and_plain_sight() -> None:
    """The acceptance pair: darkvision cannot see through magical darkness."""

    combat = _combat(zones=_darkness())

    assert (3, 3) not in visible_cells(combat, _observer(PLAYER, darkvision=60))
    assert (3, 3) not in visible_cells(combat, _observer(PLAYER))


def test_step_one_blindsight_precedes_magical_darkness() -> None:
    """Step 1 is checked before step 2, matching ``effective_obscurement``.

    2024 Blindsight sees anything not behind Total Cover even in Darkness, and
    the shared obscurement exit has always answered it before the magical
    check; visibility must not invent a different priority.
    """

    combat = _combat(zones=_darkness())

    assert (3, 3) in visible_cells(combat, _observer(PLAYER, blindsight=30))


def test_the_light_tier_mapping_has_one_exit() -> None:
    assert light_obscurement("bright") == "none"
    assert light_obscurement("dim") == "lightly"
    assert light_obscurement(None) == "heavily"


def test_a_lamp_does_not_light_magical_darkness() -> None:
    """Light and magical darkness meet at the worst-obscurement merge."""

    combat = _combat(
        lights=(_light(2.5, 2.5, bright=20.0, dim=20.0),),
        zones=_darkness(origin=(2.5, 2.5), size_ft=20),
    )

    # GEO10 knows nothing about zones; visibility must not let the lamp win.
    assert light.lit_cells(combat)[(2, 2)] == "bright"
    assert (2, 2) not in visible_cells(combat, _observer(PLAYER))
    assert (2, 2) not in visible_cells(combat, _observer(PLAYER, darkvision=60))
    assert (2, 2) in visible_cells(combat, _observer(PLAYER, truesight=60))


def test_step_three_light_is_read_per_cell_not_globally() -> None:
    combat = _combat(lights=(_light(1.5, 1.5, bright=10.0, dim=20.0),))
    lit = light.lit_cells(combat)

    assert lit[(1, 1)] == "bright"
    assert (8, 0) not in lit
    seen = visible_cells(combat, _observer(PLAYER))
    assert (1, 1) in seen
    assert (8, 0) not in seen  # clear line of sight, but unlit = darkness


def test_step_four_bright_light_is_visible_without_any_sense() -> None:
    combat = _combat(lights=(_light(4.5, 4.5, bright=10.0, dim=10.0),))
    assert light.lit_cells(combat)[(2, 4)] == "bright"

    assert (2, 4) in visible_cells(combat, _observer(PLAYER))


def test_step_five_dim_light_is_still_visible_without_a_sense() -> None:
    """Dim light is lightly obscured: a Perception penalty, not blindness."""

    combat = _combat(lights=(_light(4.5, 4.5, bright=10.0, dim=20.0),))
    assert light.lit_cells(combat)[(7, 4)] == "dim"

    assert (7, 4) in visible_cells(combat, _observer(PLAYER))


def test_step_six_darkness_opens_to_darkvision_only_within_range() -> None:
    combat = _combat()

    assert (2, 2) not in visible_cells(combat, _observer(PLAYER))
    dwarf = visible_cells(combat, _observer(PLAYER, darkvision=15))
    assert (2, 2) in dwarf  # 10 ft
    assert (3, 3) in dwarf  # 15 ft, inclusive
    assert (4, 4) not in dwarf  # 20 ft, out of range


def test_sense_rows_from_an_actor_view_answer_like_a_stat_block() -> None:
    """``sense_map`` merges row lists and flat maps; both must count."""

    combat = _combat()
    rows = _observer(PLAYER)
    rows["senses"] = [
        {"code": "darkvision", "range_ft": 60, "source": "species:dwarf"},
    ]

    assert visible_cells(combat, rows) == visible_cells(
        combat, _observer(PLAYER, darkvision=60),
    )
    assert (3, 3) in visible_cells(combat, rows)


# ---- what walls do -------------------------------------------------------


def test_a_sight_wall_blocks_even_a_bright_cell() -> None:
    combat = _combat(
        walls=(_wall(),),
        lights=(_light(1.5, 1.5, bright=30.0, dim=30.0),),
        positions={PLAYER: _at(0, 1)},
    )
    # The light passes the wall (blocks_light=False), so the far side is bright.
    assert light.lit_cells(combat)[(4, 1)] == "bright"

    seen = visible_cells(combat, _observer(PLAYER))
    assert (2, 1) in seen
    assert (4, 1) not in seen


def test_a_light_wall_does_not_block_darkvision_sight() -> None:
    """Channels stay independent: this wall stops lamps, not eyes."""

    combat = _combat(
        walls=(_wall(blocks_sight=False, blocks_light=True),),
        positions={PLAYER: _at(0, 1)},
    )

    assert (4, 1) not in visible_cells(combat, _observer(PLAYER))
    assert (4, 1) in visible_cells(combat, _observer(PLAYER, darkvision=60))


def test_a_sight_wall_blocks_even_truesight_and_blindsight() -> None:
    """A wall is Total Cover: none of the senses sees through it."""

    combat = _combat(walls=(_wall(),), positions={PLAYER: _at(0, 1)})

    for senses in ({"truesight": 120}, {"blindsight": 120}, {"darkvision": 120}):
        assert (4, 1) not in visible_cells(combat, _observer(PLAYER, **senses))


def test_an_open_door_lets_sight_through_a_sight_wall() -> None:
    wall = _wall("w-door", door=True, door_state="closed")
    combat = _combat(
        walls=(wall,),
        lights=(_light(1.5, 1.5, bright=30.0, dim=30.0),),
        positions={PLAYER: _at(0, 1)},
    )
    assert (4, 1) not in visible_cells(combat, _observer(PLAYER))

    combat["doors"] = {"w-door": "open"}
    assert (4, 1) in visible_cells(combat, _observer(PLAYER))


# ---- other cell-level facts ----------------------------------------------


def test_a_heavy_map_mark_blocks_sight_even_in_bright_light() -> None:
    combat = _combat(
        lights=(_light(2.5, 2.5, bright=30.0, dim=30.0),),
        terrain={"obscured": {"heavily": [[3, 2]]}},
        positions={PLAYER: _at(0, 2)},
    )
    assert light.lit_cells(combat)[(3, 2)] == "bright"

    seen = visible_cells(combat, _observer(PLAYER))
    assert (2, 2) in seen
    assert (3, 2) not in seen


def test_a_heavy_zone_blocks_sight_even_in_bright_light() -> None:
    fog = {
        "projection": "grid_2d", "shape": "cube", "size_ft": 5,
        "origin_point": {"x": 3.5, "y": 2.5},
        "level": "heavily", "magical": False,
    }
    combat = _combat(
        lights=(_light(2.5, 2.5, bright=30.0, dim=30.0),),
        zones={"fog-1": fog},
        positions={PLAYER: _at(0, 2)},
    )
    assert light.lit_cells(combat)[(3, 2)] == "bright"

    seen = visible_cells(combat, _observer(PLAYER))
    assert (2, 2) in seen
    assert (3, 2) not in seen


def test_a_creature_always_sees_its_own_cells() -> None:
    combat = _combat(positions={PLAYER: _at(2, 2, 2, 2)})

    seen = visible_cells(combat, _observer(PLAYER))

    assert {(2, 2), (3, 2), (2, 3), (3, 3)} <= seen
    assert (0, 0) not in seen


def test_theatres_and_unplaced_tokens_answer_empty_not_an_exception() -> None:
    assert visible_cells(
        {"position_mode": "theater", "positions": {PLAYER: 0}, "board": {}},
        _observer(PLAYER),
    ) == set()
    assert visible_cells(_combat(positions={}), _observer(PLAYER)) == set()
    assert visible_cells(_combat(), {"actor_id": "", "senses": {}}) == set()
    assert visible_cells({}, _observer(PLAYER)) == set()


def test_visible_cells_is_pure_and_repeatable() -> None:
    combat = _combat(
        walls=(_wall(),),
        lights=(_light(1.5, 1.5, bright=30.0, dim=30.0),),
        positions={PLAYER: _at(0, 1)},
    )
    before = deepcopy(combat)

    first = visible_cells(combat, _observer(PLAYER, darkvision=60))
    second = visible_cells(combat, _observer(PLAYER, darkvision=60))

    assert first == second
    assert combat == before
    assert "visible_cells" not in combat


# ---- real actor view -----------------------------------------------------


def _real_view(species_id: str) -> dict[str, Any]:
    engine, instance = _instance_with_sheet(_sheet(species_id))
    _start(engine, instance)
    combat = ruleset_runtime.state(instance)["combat"]
    return engine._actor_view(instance, combat, PLAYER)


def test_species_darkvision_reaches_visible_cells_end_to_end() -> None:
    """A dwarf's 120-ft darkvision crosses the whole board; a human sees none."""

    combat = _combat()

    dwarf = visible_cells(combat, _real_view("dwarf"))
    human = visible_cells(combat, _real_view("human"))

    assert (5, 5) in dwarf
    assert (10, 8) in dwarf  # 50 ft diagonal, inside 120 ft
    assert human == {(0, 0)}

"""GAP-114: scene light facts (``light_sources`` / ``ambient_light``) reach combat.

GEO10-GEO12 read only ``board.lights`` and ``board.ambient`` frozen at
``combat.start``; the field side read scene facts only in
``field/facts_read.py``.  This slice projects the active scene's light facts
into ``combat["scene_light"]`` (initialised at ``combat.start``, re-synced on
every scene event reduced during the fight) and lets the pure light readers
consume them:

* a ``light_sources`` row anchored to a seated actor becomes a lamp at that
  seat's cell centre ``(x + 0.5, y + 0.5)`` and follows the seat when the
  actor moves; a row without a resolvable anchor lights nothing;
* a scene ``ambient_light`` fact replaces the board ambient tier;
* ``cell_obscurement`` / ``cell_light_tier`` / ``actor_light_tier`` keep their
  signatures and agree with the board-only answers when no scene facts exist.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

import test_dnd2024_field_actions as field
import test_dnd2024_spellbook_items as spellbook
from dnd2024_monk_common import SequenceRng
from src.rulesets.dnd2024.combat import light, obscurement, spatial
from src.rulesets.dnd2024.combat.visibility import public_combat_state
from src.rulesets.dnd2024.field import facts as facts_mod
from src.rulesets.dnd2024.field.engine import Dnd2024FieldEngine
from src.rulesets.dnd2024.field.facts_schema import (
    SceneFactError,
    normalize_scene_action,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.adjudications import (
    AdjudicationConfigError,
    validate_adjudication_entry,
)

PLAYER = "player:gm"
ENEMY = "enemy:goblin-1"
ADJUDICATION_REFS = ("spell:light", "spell:continual_flame")


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("en")


def _sheet(runtime: Dnd2024Runtime) -> dict[str, Any]:
    row = deepcopy(spellbook._wizard_sheet(runtime, level=13, prepared=True))
    block = row["ruleset_character"]["spellcasting"]["class"]
    refs = block.setdefault("prepared_spell_refs", [])
    for ref in ADJUDICATION_REFS:
        if ref not in refs:
            refs.append(ref)
    return row


def _goblin() -> dict[str, Any]:
    return {
        "id": "goblin-1", "name": "Goblin", "hp": 18, "armor_class": 12,
        "speed": 30, "position": 5, "initiative_modifier": 2,
        "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
        "saving_throws": {"dex": 2, "wis": -1, "con": 0},
        "attacks": [{
            "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
            "damage": "1d6+2", "damage_type": "slashing", "range": 5,
        }],
    }


# ---------------------------------------------------------------------------
# pure light readers over a combat dict
# ---------------------------------------------------------------------------


def _light_row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": "light.sa_1", "label": "Light", "radius_ft": 20,
        "dim_radius_ft": 40, "level": "bright", "ref": "spell:light",
        "visibility": "public", "anchor_actor_id": PLAYER,
    }
    row.update(overrides)
    return row


def _combat(
    *, ambient: str = "dark", lights: tuple = (), sources: dict | None = None,
    scene_ambient: str | None = None, positions: dict | None = None,
    width: int = 14, height: int = 9, cell_size: int = 5,
) -> dict[str, Any]:
    board = spatial.normalize_board({
        "id": "scene:lit", "width": width, "height": height,
        "cell_size": cell_size, "lights": list(lights), "ambient": ambient,
    })
    combat: dict[str, Any] = {
        "position_mode": "grid", "board": board,
        "spatial_position": deepcopy(positions if positions is not None else {
            PLAYER: {"x": 1, "y": 1, "footprint": {"w": 1, "h": 1}},
        }),
    }
    if sources is not None or scene_ambient is not None:
        combat["scene_light"] = {
            "ambient": scene_ambient,
            "sources": deepcopy(sources or {}),
        }
    return combat


# ---- data + schema --------------------------------------------------------


def test_light_and_continual_flame_declare_the_dim_reach(bundle) -> None:
    for spell_id in ("light", "continual_flame"):
        entry = bundle.get("spell_adjudication", spell_id)
        value = entry["parts"][0]["value"]
        assert value["radius_ft"] == 20
        assert value["dim_radius_ft"] == 40
        assert value["level"] == "bright"


def test_light_value_rejects_a_bad_dim_radius(bundle) -> None:
    for bad in (-1, 301, True, "40", 20.0):
        entry = deepcopy(bundle.get("spell_adjudication", "light"))
        entry["parts"][0]["value"]["dim_radius_ft"] = bad
        with pytest.raises(AdjudicationConfigError, match="dim_radius_ft"):
            validate_adjudication_entry(entry, {"light"})


def test_scene_light_schema_accepts_anchor_and_dim_radius() -> None:
    action = normalize_scene_action(None, {
        "type": "scene.fact.set",
        "fact": {
            "kind": "light_sources", "id": "torch", "radius_ft": 20,
            "level": "bright", "dim_radius_ft": 40,
            "anchor_actor_id": PLAYER,
        },
    })
    assert action["value"]["anchor_actor_id"] == PLAYER
    assert action["value"]["dim_radius_ft"] == 40


@pytest.mark.parametrize("overrides", [
    {"dim_radius_ft": -1},
    {"dim_radius_ft": 301},
    {"dim_radius_ft": True},
    {"dim_radius_ft": "40"},
    {"anchor_actor_id": ""},
    {"anchor_actor_id": "x" * 121},
])
def test_scene_light_schema_refuses_bad_anchor_or_dim_radius(overrides) -> None:
    fact = {
        "kind": "light_sources", "id": "torch", "radius_ft": 20,
        "level": "bright", **overrides,
    }
    with pytest.raises(SceneFactError) as caught:
        normalize_scene_action(None, {"type": "scene.fact.set", "fact": fact})
    assert caught.value.code == "scene_fact_invalid"


# ---- projection -----------------------------------------------------------


def test_projection_reads_the_active_scene_or_falls_back_to_current() -> None:
    state = {
        "scenes": {
            "crypt": {
                "active": False,
                "facts": {"light_sources": {"a": _light_row(id="a")}},
            },
            "hall": {
                "active": True,
                "facts": {
                    "ambient_light": {"level": "dim", "visibility": "public"},
                    "light_sources": {"b": _light_row(id="b")},
                },
            },
        },
    }
    assert facts_mod.scene_light_projection(state) == {
        "ambient": "dim",
        "sources": {"b": _light_row(id="b")},
    }
    # No active flag: the default scene wins over the first-listed crypt.
    state["scenes"]["hall"]["active"] = False
    state["scenes"]["current"] = {
        "facts": {"ambient_light": {"level": "dark", "visibility": "gm"}},
    }
    assert facts_mod.scene_light_projection(state)["ambient"] == "dark"
    del state["scenes"]["current"]
    # No active flag and no default scene: the first scene is read.
    assert set(facts_mod.scene_light_projection(state)["sources"]) == {"a"}
    assert facts_mod.scene_light_projection(None) == {"ambient": None, "sources": {}}
    assert facts_mod.scene_light_projection({"scenes": {}}) == {
        "ambient": None, "sources": {},
    }


def test_sync_scene_light_only_runs_in_active_combat_and_drops_empty_key() -> None:
    state: dict[str, Any] = {
        "scenes": {
            "current": {
                "active": True,
                "facts": {"light_sources": {"a": _light_row(id="a")}},
            },
        },
        "combat": {"status": "active"},
    }
    facts_mod.sync_scene_light(state)
    assert state["combat"]["scene_light"]["sources"] == {"a": _light_row(id="a")}

    snapshot = {"ruleset_state": state}
    facts_mod.reduce_scene_event(snapshot, {
        "type": "dnd2024.scene.fact_cleared", "scene_id": "current",
        "fact_kind": "light_sources", "fact_id": "", "reason": "gm",
    })
    facts_mod.sync_scene_light(state)
    assert "scene_light" not in state["combat"]

    ended = {"status": "ended"}
    facts_mod.sync_scene_light({"scenes": state["scenes"], "combat": ended})
    assert "scene_light" not in ended


# ---- combat_ambient -------------------------------------------------------


def test_combat_light_snapshot_filters_gm_facts_for_players() -> None:
    scene = {
        "active": True,
        "facts": {
            "ambient_light": {"level": "dark", "visibility": "gm"},
            "light_sources": {
                "torch": {"level": "bright", "visibility": "public"},
                "unrevealed": {"level": "dim", "visibility": "gm"},
            },
        },
    }
    combat = {"scene_light": facts_mod.scene_light_projection({"scenes": {"current": scene}})}
    player = public_combat_state(combat, viewer_id="player")
    gm = public_combat_state(combat, viewer_is_gm=True)
    assert player["scene_light"] == {
        "ambient": None, "sources": {"torch": scene["facts"]["light_sources"]["torch"]},
    }
    assert gm["scene_light"]["ambient"] == "dark"
    assert "unrevealed" in gm["scene_light"]["sources"]
    assert gm["scene_light"] == combat["scene_light"]


def test_scene_ambient_overrides_the_board_and_bad_tier_falls_back() -> None:
    assert light.combat_ambient(_combat(ambient="bright")) == "bright"
    assert light.combat_ambient(_combat(ambient="bright", scene_ambient="dark")) == "dark"
    assert light.combat_ambient(_combat(ambient="dark", scene_ambient="dim")) == "dim"
    assert light.combat_ambient(_combat(ambient="dark", scene_ambient="twilight")) == "dark"
    # No board at all: board_ambient's own default (bright) still answers.
    assert light.combat_ambient({}) == "bright"
    assert light.combat_ambient({"scene_light": {"ambient": "dark", "sources": {}}}) == "dark"


# ---- lamps and cells ------------------------------------------------------


def test_anchored_light_lights_cells_at_its_seat_centre() -> None:
    combat = _combat(sources={"light.sa_1": _light_row()})

    cells = light.lit_cells(combat)

    # Lamp at (1.5, 1.5), 20 ft bright / 40 ft dim reach on a 5-ft grid.
    assert cells[(1, 1)] == "bright"
    assert cells[(5, 1)] == "bright"  # centre 20 ft away, inclusive
    assert cells[(9, 1)] == "dim"  # centre 40 ft away, inclusive
    assert (10, 1) not in cells  # 45 ft
    assert cells[(1, 5)] == "bright"  # 4 cells diagonally = 20 ft (Chebyshev)
    assert cells[(5, 5)] == "bright"


def test_anchored_light_follows_the_actor_seat() -> None:
    combat = _combat(sources={"light.sa_1": _light_row()})
    assert light.lit_cells(combat)[(1, 1)] == "bright"

    combat["spatial_position"][PLAYER] = {
        "x": 10, "y": 7, "footprint": {"w": 1, "h": 1},
    }
    cells = light.lit_cells(combat)

    assert (1, 1) not in cells  # 9 cells = 45 ft > 40 ft dim reach
    assert cells[(10, 7)] == "bright"
    assert cells[(13, 7)] == "bright"  # 3 cells = 15 ft


def test_scene_light_without_a_seated_anchor_lights_nothing() -> None:
    no_anchor = _light_row(anchor_actor_id=None)
    del no_anchor["anchor_actor_id"]
    absent = _light_row(id="other", anchor_actor_id="player:absent")
    combat = _combat(sources={
        "light.sa_1": no_anchor,
        "light.sa_2": absent,
    })
    assert light._scene_lamps(combat) == []
    assert light.lit_cells(combat) == {}

    theater = _combat(sources={"light.sa_1": _light_row()})
    del theater["spatial_position"]
    assert light.lit_cells(theater) == {}


def test_dim_source_and_bright_without_dim_reach() -> None:
    dim_only = _combat(
        ambient="dark",
        sources={"candle": _light_row(id="candle", level="dim", radius_ft=20,
                                      anchor_actor_id=PLAYER)},
    )
    del dim_only["scene_light"]["sources"]["candle"]["dim_radius_ft"]
    cells = light.lit_cells(dim_only)
    assert cells[(1, 1)] == "dim"
    assert cells[(5, 1)] == "dim"
    assert (6, 1) not in cells

    bright_no_dim = _combat(
        sources={"torch": _light_row(id="torch", radius_ft=20, anchor_actor_id=PLAYER)},
    )
    del bright_no_dim["scene_light"]["sources"]["torch"]["dim_radius_ft"]
    cells = light.lit_cells(bright_no_dim)
    assert cells[(1, 1)] == "bright"
    assert cells[(5, 1)] == "bright"
    assert (6, 1) not in cells


def test_scene_light_respects_walls_like_a_board_lamp() -> None:
    wall = {"id": "w", "x0": 3.0, "y0": 0.0, "x1": 3.0, "y1": 9.0}
    board = spatial.normalize_board({
        "id": "scene:lit", "width": 14, "height": 9, "cell_size": 5,
        "walls": [wall], "ambient": "dark",
    })
    combat: dict[str, Any] = {
        "position_mode": "grid", "board": board,
        "spatial_position": {PLAYER: {"x": 1, "y": 1, "footprint": {"w": 1, "h": 1}}},
        "scene_light": {"ambient": None, "sources": {"light.sa_1": _light_row()}},
    }
    cells = light.lit_cells(combat)
    assert cells[(2, 1)] == "bright"
    assert (4, 1) not in cells


def test_board_lamps_still_merge_with_scene_lamps() -> None:
    board_light = {
        "id": "board:torch", "x": 9.5, "y": 5.5,
        "bright_radius": 10.0, "dim_radius": 20.0, "angle": 360.0,
        "provides_vision": False, "blocked_by_walls": True,
    }
    combat = _combat(
        lights=(board_light,), sources={"light.sa_1": _light_row()},
    )
    cells = light.lit_cells(combat)
    assert cells[(1, 1)] == "bright"
    assert cells[(9, 5)] == "bright"
    assert cells[(11, 5)] == "bright"  # 2 cells (10 ft) from the board lamp


def test_obscurement_and_actor_tier_read_scene_light() -> None:
    dark = _combat(ambient="dark")
    assert obscurement.cell_obscurement(dark, (1, 1)).level == "heavily"
    assert obscurement.cell_light_tier(dark, (1, 1)) == "dark"
    assert obscurement.actor_light_tier(dark, PLAYER) == "dark"

    lit = _combat(ambient="dark", sources={"light.sa_1": _light_row()})
    assert obscurement.cell_obscurement(lit, (1, 1)).level == "none"
    assert obscurement.cell_light_tier(lit, (1, 1)) == "bright"
    assert obscurement.cell_light_tier(lit, (9, 1)) == "dim"
    assert obscurement.cell_obscurement(lit, (9, 1)).level == "lightly"
    assert obscurement.cell_light_tier(lit, (13, 8)) == "dark"
    assert obscurement.actor_light_tier(lit, PLAYER) == "bright"

    # Scene ambient alone: dark overrides a board without an ambient key.
    scene_dark = _combat(ambient="bright", scene_ambient="dark")
    assert obscurement.cell_light_tier(scene_dark, (1, 1)) == "dark"
    assert obscurement.cell_obscurement(scene_dark, (1, 1)).level == "heavily"


# ---- real engine ----------------------------------------------------------


def _start_grid(
    runtime: Dnd2024Runtime, bundle: Any, *, board_ambient: str | None = None,
) -> tuple[Dnd2024FieldEngine, Any]:
    instance = field._instance(_sheet(runtime))
    engine = Dnd2024FieldEngine(bundle, EncounterAccess.sandbox())
    board: dict[str, Any] = {
        "id": "scene:lit", "width": 14, "height": 9, "cell_size": 5, "walls": [],
    }
    if board_ambient is not None:
        board["ambient"] = board_ambient
    intent = {
        "intent_id": "start-grid", "type": "combat.start",
        "expected_version": field._version(instance),
        "submitted_by": "gm", "enemies": [_goblin()],
        "board": board,
        "spatial_positions": {
            PLAYER: {"x": 1, "y": 1},
            ENEMY: {"x": 5, "y": 5},
        },
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _cast_light(
    engine: Dnd2024FieldEngine, instance: Any, spell_ref: str = "spell:light",
    *, slot_level: int = 0, label: str = "staff",
) -> list[dict[str, Any]]:
    intent = field._intent(
        instance, "cast_spell", spell_ref=spell_ref, slot_level=slot_level,
        declarations=[{"kind": "object", "label": label}],
    )
    resolved = field._resolve(engine, instance, intent)
    return field._apply(engine, instance, resolved)


def test_casting_light_in_combat_lights_the_grid(runtime, bundle) -> None:
    engine, instance = _start_grid(runtime, bundle, board_ambient="dark")
    combat = field._combat(instance)
    assert "scene_light" not in combat
    assert obscurement.actor_light_tier(combat, PLAYER) == "dark"

    events = _cast_light(engine, instance)

    fact = field._of_type(events, "dnd2024.scene.fact_set")[0]
    assert fact["fact_kind"] == "light_sources"
    assert fact["value"]["anchor_actor_id"] == PLAYER
    assert fact["value"]["dim_radius_ft"] == 40
    combat = field._combat(instance)
    assert set(combat["scene_light"]["sources"]) == {fact["fact_id"]}
    assert combat["board"].get("ambient") == "dark"
    assert combat["board"]["lights"] == []

    assert obscurement.actor_light_tier(combat, PLAYER) == "bright"
    assert obscurement.cell_light_tier(combat, (5, 5)) == "bright"
    assert obscurement.cell_light_tier(combat, (9, 1)) == "dim"
    assert obscurement.cell_obscurement(combat, (1, 1)).level == "none"
    dim_row = obscurement.cell_obscurement(combat, (9, 1))
    assert dim_row.level == "lightly"
    assert dim_row.sources == ["light"]


def test_light_lit_before_combat_reaches_the_started_fight(runtime, bundle) -> None:
    instance = field._instance(_sheet(runtime))
    engine = Dnd2024FieldEngine(bundle, EncounterAccess.sandbox())
    cast = field._intent(
        instance, "cast_spell", spell_ref="spell:light", slot_level=0,
        declarations=[{"kind": "object", "label": "lantern"}],
    )
    events = field._apply(engine, instance, field._resolve(engine, instance, cast))
    fact = field._of_type(events, "dnd2024.scene.fact_set")[0]
    assert "scene_light" not in field._state(instance).get("combat", {})

    start = {
        "intent_id": "start-grid", "type": "combat.start",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "enemies": [_goblin()],
        "board": {
            "id": "scene:lit", "width": 14, "height": 9, "cell_size": 5,
            "walls": [], "ambient": "dark",
        },
        "spatial_positions": {
            PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 5, "y": 5},
        },
    }
    resolved = engine.resolve_intent(instance, start, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    combat = field._combat(instance)
    assert set(combat["scene_light"]["sources"]) == {fact["fact_id"]}
    assert obscurement.actor_light_tier(combat, PLAYER) == "bright"
    assert obscurement.cell_light_tier(combat, (9, 1)) == "dim"


def test_scene_ambient_fact_darkens_the_started_fight(runtime, bundle) -> None:
    instance = field._instance(_sheet(runtime))
    engine = Dnd2024FieldEngine(bundle, EncounterAccess.sandbox())
    set_fact = {
        "intent_id": "ambient-dark", "type": "scene.fact.set",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "fact": {"kind": "ambient_light", "level": "dark"},
    }
    events = field._apply(engine, instance, field._resolve(engine, instance, set_fact))
    assert field._of_type(events, "dnd2024.scene.fact_set")[0]["value"]["level"] == "dark"

    start = {
        "intent_id": "start-grid", "type": "combat.start",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "enemies": [_goblin()],
        "board": {
            "id": "scene:lit", "width": 14, "height": 9, "cell_size": 5,
            "walls": [],
        },
        "spatial_positions": {
            PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 5, "y": 5},
        },
    }
    resolved = engine.resolve_intent(instance, start, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    combat = field._combat(instance)
    assert combat["scene_light"] == {"ambient": "dark", "sources": {}}
    assert light.combat_ambient(combat) == "dark"
    assert obscurement.cell_light_tier(combat, (1, 1)) == "dark"
    assert obscurement.cell_obscurement(combat, (1, 1)).level == "heavily"


def test_combat_without_scene_light_keeps_its_old_shape(runtime, bundle) -> None:
    engine, instance = _start_grid(runtime, bundle, board_ambient="bright")
    combat = field._combat(instance)
    assert "scene_light" not in combat
    assert light.combat_ambient(combat) == "bright"
    assert obscurement.cell_obscurement(combat, (1, 1)).level == "none"
    assert obscurement.actor_light_tier(combat, PLAYER) == "bright"

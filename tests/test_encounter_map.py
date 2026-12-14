"""M2 of the wilderness tactical map slice: geometry -> scene -> placed actors.

Three contracts are pinned here, each for a failure that a rendered picture
cannot reveal:

* cell coordinates become pixels exactly once, on the map's own grid, so a wall
  written between column 3 and 4 lands on a cell edge instead of inside a tree;
* an encounter's scene id comes from the encounter, so preparing the same
  ambush twice yields one scene and a byte-identical retry is not a conflict;
* placement seats every actor on a real cell and reports what does not fit,
  because the board later treats these positions as authoritative.

The seat-projection test exists to keep one claim honest.  A hostile token is
*not* anonymous: ``disposition = -1`` is a public disposition, so its
``actor_ref`` survives, and ``display`` carries the name.  What a seat does not
get is the stat block and the HP bar.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import tactical_scene
from src.engine.participant_view import Viewer
from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.maps import (
    choose_variant,
    tactical_map_rows,
    wilderness_map_scene,
)
from src.tactical_scene.projection import project_tactical_scene_player
from src.webui.services.encounter_map import (
    EncounterMapDependencies,
    EncounterMapError,
    compile_scene,
    encounter_rosters,
    place_encounter_actors,
    prepare_encounter_map,
    scene_id_for,
)

ROOT = Path(__file__).resolve().parents[1]
FOOTPRINT = {"tiny": 1, "small": 1, "medium": 1, "large": 2, "huge": 3, "gargantuan": 4}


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


def _geometry(**overrides: Any) -> dict[str, Any]:
    return wilderness_map_scene(_definition(**overrides), occurrence_id="random:120:0:x")


def _shipped_definitions() -> list[dict[str, Any]]:
    bundle = RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "zh-CN")
    return tactical_map_rows(bundle, terrain="forest")


# ---- compilation ----------------------------------------------------------


def test_compiled_shipped_map_carries_pixel_walls_and_terrain_flags() -> None:
    definitions = _shipped_definitions()
    definition = next(row for row in definitions if row["id"] == "forest_clearing")
    geometry = wilderness_map_scene(definition, occurrence_id="random:120:0:forest_wolves")

    scene = compile_scene(geometry, scene_id="wild.forest.abc")

    assert scene["canonical_id"] == "wild.forest.abc"
    # The locale overlay already turned the name into the requested language.
    assert scene["display_name"] == "林间空地"
    assert scene["dimensions"]["width"] == 24 * 80
    assert scene["dimensions"]["height"] == 24 * 80
    # Offsets stay zero: the board derives its columns from width // cell_px.
    assert scene["dimensions"]["offset_x"] == 0
    assert scene["dimensions"]["offset_y"] == 0
    assert scene["grid"]["type"] == "square"
    assert scene["grid"]["size"] == 80
    assert scene["grid"]["distance"] == 5.0

    edge = scene["placeables"]["walls"]["edge_n"]
    assert edge["endpoints"] == {"x0": 0.0, "y0": 0.0, "x1": 1920.0, "y1": 0.0}
    assert edge["restrictions"]["move"] == 20
    assert edge["restrictions"]["sight"] == 20
    assert edge["door"] == 0

    flags = scene["flags"]["dnd2024"]
    difficult = {tuple(cell) for cell in flags["board_terrain"]["difficult"]}
    # Shallow water is difficult ground; the deep centre is its own list,
    # because its price depends on whether the mover can swim.
    assert (11, 17) in difficult
    assert (12, 18) not in difficult
    assert [list(cell) for cell in flags["board_terrain"]["deep_water"]] == [[12, 18]]
    assert (8, 6) in difficult
    obscured = flags["board_terrain"]["obscured"]
    assert {tuple(cell) for cell in obscured["heavily"]} == {
        (19, 3), (20, 3), (19, 4), (20, 4),
    }
    assert {tuple(cell) for cell in obscured["lightly"]} == {(10, 12), (11, 12)}
    assert flags["wilderness_variant"]["terrain"] == "forest"
    assert flags["wilderness_variant"]["map_id"] == "forest_clearing"
    assert flags["wilderness_variant"]["occurrence_id"] == "random:120:0:forest_wolves"

    background = scene["background"]
    assert background["asset_id"] == "forest_clearing"
    assert background["source_path"] == "/v2-assets/ui/maps/wilderness/forest_clearing.webp"
    assert background["mime"] == "image/webp"


def test_compiled_scene_draws_the_night_it_is_given() -> None:
    """The scene opens at the hour the encounter was rolled at.

    ``None`` is a stop that recorded no clock, and it draws daylight: that is
    what every save written before M6b replays as, and what a request that
    never carried a night asks for.
    """

    night = compile_scene(_geometry(), scene_id="wild.forest.night", night=True)
    day = compile_scene(_geometry(), scene_id="wild.forest.day", night=False)
    unknown = compile_scene(_geometry(), scene_id="wild.forest.unknown")

    assert night["environment"]["darkness"] == 1.0
    assert day["environment"]["darkness"] == 0.0
    assert unknown["environment"]["darkness"] == 0.0


def test_the_map_definition_no_longer_decides_the_darkness() -> None:
    """A map's own ``darkness`` is a mood value, not a clock.

    Before M6b it was copied straight into the scene, which made the two
    shipped maps permanently 0.0 -- a constant wearing a clock's clothes.  It
    stays a declaration (a GM editing a scene starts from it), but the stop
    owns the time.
    """

    geometry = _geometry(darkness=0.9)

    day = compile_scene(geometry, scene_id="wild.forest.dim", night=False)
    night = compile_scene(geometry, scene_id="wild.forest.lit", night=True)

    assert day["environment"]["darkness"] == 0.0
    assert night["environment"]["darkness"] == 1.0


def test_a_map_with_no_obscurement_writes_no_obscured_key() -> None:
    scene = compile_scene(_geometry(), scene_id="wild.forest.plain")

    # Absence, not ``{"heavily": []}``: a board that never mentioned
    # obscurement and a board that answered "clear everywhere" are different
    # claims, and only the first one replays like a save written before it.
    assert "obscured" not in scene["flags"]["dnd2024"]["board_terrain"]


def test_a_map_with_no_deep_water_writes_no_deep_water_key() -> None:
    scene = compile_scene(_geometry(), scene_id="wild.forest.dry")

    # Same claim as the obscurement block, one field over: ``[]`` would say
    # "this map has no lake", and a map that never mentioned water said
    # nothing at all.
    assert "deep_water" not in scene["flags"]["dnd2024"]["board_terrain"]


def test_compiled_walls_translate_every_door_kind_and_per_channel_blocking() -> None:
    geometry = _geometry(walls=[
        {"id": "plain", "from": [2, 0], "to": [2, 6], "move": True, "sight": True, "door": "none"},
        {"id": "door", "from": [4, 0], "to": [4, 6], "move": True, "sight": True, "door": "door"},
        {"id": "secret", "from": [6, 0], "to": [6, 6], "move": True, "sight": True, "door": "secret"},
        {"id": "open", "from": [8, 0], "to": [8, 6], "move": True, "sight": True, "door": "open"},
        {"id": "window", "from": [10, 0], "to": [10, 6], "move": True, "sight": False, "door": "none"},
    ])

    walls = compile_scene(geometry, scene_id="wild.forest.doors")["placeables"]["walls"]

    assert (walls["plain"]["door"], walls["plain"]["door_state"]) == (0, 0)
    assert (walls["door"]["door"], walls["door"]["door_state"]) == (1, 0)
    assert (walls["secret"]["door"], walls["secret"]["door_state"]) == (2, 0)
    assert (walls["open"]["door"], walls["open"]["door_state"]) == (1, 1)
    # A window still stops a body but not a line of sight.
    assert walls["window"]["restrictions"]["move"] == 20
    assert walls["window"]["restrictions"]["sight"] == 0


def test_compiled_scene_is_rejected_when_it_breaks_the_scene_contract() -> None:
    with pytest.raises(EncounterMapError) as caught:
        compile_scene(_geometry(background=""), scene_id="wild.forest.broken")
    assert caught.value.code == "tactical_map_scene_invalid"


# ---- variant choice -------------------------------------------------------


def test_variant_choice_is_hashed_by_occurrence_and_ignores_input_order() -> None:
    first = _definition(id="forest_clearing", name="A")
    second = _definition(id="forest_path", name="B")

    chosen = {
        choose_variant([first, second], f"random:{minute}:0:scene")["id"]
        for minute in range(40)
    }
    assert chosen == {"forest_clearing", "forest_path"}
    # Same encounter, different bundle ordering == same picture.
    assert (
        choose_variant([first, second], "random:7:0:x")["id"]
        == choose_variant([second, first], "random:7:0:x")["id"]
    )


def test_single_definition_is_used_without_hashing() -> None:
    only = _definition(id="forest_clearing")
    assert choose_variant([only], "random:anything")["id"] == "forest_clearing"
    assert choose_variant([], "random:anything") is None


def test_scene_id_is_derived_from_the_encounter_not_a_fresh_uuid() -> None:
    assert scene_id_for("forest", "random:120:0:a") == scene_id_for("forest", "random:120:0:a")
    assert scene_id_for("forest", "random:120:0:a") != scene_id_for("forest", "random:120:0:b")
    assert scene_id_for("forest", "random:120:0:a").startswith("wild.forest.")


# ---- placement ------------------------------------------------------------


def test_placement_uses_declared_cells_in_order_and_builds_typed_tokens() -> None:
    placement = place_encounter_actors(
        game_key="web|map|bot",
        spawns={"party": [[1, 10], [1, 11], [1, 12]], "enemy": [[21, 10]]},
        width=24,
        height=24,
        cell_pixels=80,
        size_footprint=FOOTPRINT,
        party=[{"actor_id": "player:u1", "name": "骑士"}, {"actor_id": "player:u2", "name": "法师"}],
        companions=[{"actor_id": "companion:c1", "name": "狼"}],
        enemies=[{"actor_id": "enemy:wolf_1", "name": "狼", "size": "medium"}],
    )

    assert [entry["cell"] for entry in placement["placed"]] == [[1, 10], [1, 11], [1, 12], [21, 10]]
    assert placement["overflow"] == []

    tokens = list(placement["tokens"].values())
    party_token = next(token for token in tokens if token["actor_ref"]["id"] == "u1")
    assert party_token["actor_ref"]["kind"] == "player"
    assert party_token["position"]["x"] == 1 * 80 + 40
    assert party_token["position"]["y"] == 10 * 80 + 40
    assert party_token["disposition"] == 1
    assert party_token["size"] == {"width": 1.0, "height": 1.0}

    enemy_token = next(token for token in tokens if token["actor_ref"]["kind"] == "enemy")
    assert enemy_token["actor_ref"]["id"] == "wolf_1"
    assert enemy_token["disposition"] == -1


def test_large_enemy_reserves_its_footprint_instead_of_overlapping() -> None:
    placement = place_encounter_actors(
        game_key="web|map|bot",
        spawns={"party": [[1, 10]], "enemy": [[10, 10], [10, 11]]},
        width=24,
        height=24,
        cell_pixels=80,
        size_footprint=FOOTPRINT,
        party=[{"actor_id": "player:u1", "name": "骑士"}],
        enemies=[
            {"actor_id": "enemy:bear_1", "name": "熊", "size": "large"},
            {"actor_id": "enemy:bear_2", "name": "熊", "size": "large"},
        ],
    )

    bear_1 = next(token for token in placement["tokens"].values() if token["actor_ref"]["id"] == "bear_1")
    bear_2 = next(token for token in placement["tokens"].values() if token["actor_ref"]["id"] == "bear_2")
    assert bear_1["size"] == {"width": 2.0, "height": 2.0}
    cells_1 = {(10 + dx, 10 + dy) for dx in range(2) for dy in range(2)}
    # The second bear's declared cell (10, 11) is inside the first bear's body.
    assert (10, 11) not in {tuple(entry["cell"]) for entry in placement["placed"] if entry["actor_id"] == "enemy:bear_2"}
    cells_2 = {
        (int(bear_2["position"]["x"] // 80) + dx, int(bear_2["position"]["y"] // 80) + dy)
        for dx in range(2) for dy in range(2)
    }
    assert not (cells_1 & cells_2)


def test_actors_that_do_not_fit_are_reported_rather_than_dropped() -> None:
    placement = place_encounter_actors(
        game_key="web|map|bot",
        spawns={"party": [[0, 0]], "enemy": [[1, 1]]},
        width=2,
        height=2,
        cell_pixels=80,
        size_footprint=FOOTPRINT,
        party=[
            {"actor_id": "player:u1", "name": "A"},
            {"actor_id": "player:u2", "name": "B"},
            {"actor_id": "player:u3", "name": "C"},
            {"actor_id": "player:u4", "name": "D"},
            {"actor_id": "player:u5", "name": "E"},
        ],
        enemies=[{"actor_id": "enemy:wolf_1", "name": "狼"}],
    )

    assert placement["overflow"] == ["player:u5", "enemy:wolf_1"]
    assert len(placement["tokens"]) == 4
    assert all(entry["actor_id"] != "player:u5" for entry in placement["placed"])


def test_placement_refuses_an_actor_kind_the_board_cannot_name() -> None:
    with pytest.raises(EncounterMapError) as caught:
        place_encounter_actors(
            game_key="web|map|bot",
            spawns={"party": [[1, 1]], "enemy": [[2, 2]]},
            width=4,
            height=4,
            cell_pixels=80,
            size_footprint=FOOTPRINT,
            party=[{"actor_id": "npc:merchant", "name": "商人"}],
        )
    assert caught.value.code == "tactical_map_actor_invalid"


# ---- preparation ----------------------------------------------------------


class _MapSource:
    """A ruleset-side geometry source that records what it was asked for."""

    def __init__(self, geometry: dict[str, Any] | None) -> None:
        self._geometry = geometry
        self.calls: list[tuple[str, str, str]] = []

    def __call__(
        self, _instance: Any, terrain: str, occurrence_id: str, locale: str,
    ) -> dict[str, Any] | None:
        self.calls.append((terrain, occurrence_id, locale))
        return self._geometry


def _instance(key: str = "map") -> GameInstance:
    instance = GameInstance(
        game_key=("web", key, "bot"),
        world_id="w1",
        rule_id="dnd2024_srd",
        gm_uid="gm-1",
        language="zh-CN",
    )
    instance.players["gm-1"] = {"character_name": "骑士"}
    instance.players["p2"] = {"character_name": "法师"}
    return instance


def _request(terrain: str = "forest") -> dict[str, Any]:
    return {
        "status": "pending",
        "terrain": terrain,
        "encounter_instance_id": "random:120:0:forest_wolves",
        "enemies": [
            {"id": "wolf_1", "name": "狼", "size": "medium"},
            {"id": "wolf_2", "name": "狼", "size": "medium"},
        ],
    }


def _dependencies(
    instance: GameInstance,
    *,
    pending: dict[str, Any] | None,
    geometry: dict[str, Any] | None = None,
    save: Any = None,
) -> tuple[EncounterMapDependencies, list[bool], _MapSource]:
    saved: list[bool] = []
    source = _MapSource(geometry)

    async def _save(_instance: Any) -> None:
        saved.append(True)
        if save is not None:
            await save(_instance)

    deps = EncounterMapDependencies(
        get_instance=lambda key: instance if key == "web|map|bot" else None,
        save_instance=_save,
        wilderness_map=source,
        encounter_request=lambda _instance: pending,
    )
    return deps, saved, source


@pytest.mark.asyncio
async def test_prepare_creates_one_scene_and_a_retry_is_idempotent() -> None:
    instance = _instance()
    deps, saved, source = _dependencies(instance, pending=_request(), geometry=_geometry())

    first = await prepare_encounter_map(deps, "web|map|bot", Viewer("gm", "gm-1"))

    assert first["ok"] is True
    assert first["scene_id"] == scene_id_for("forest", "random:120:0:forest_wolves")
    assert first["token_count"] == 4  # two players, two wolves
    assert first["idempotent"] is False
    assert saved == [True]
    assert list(tactical_scene.scenes(instance)) == [first["scene_id"]]
    # Default: preparing does not take the active scene away from the party.
    assert tactical_scene.active_scene_ref(instance) is None
    # The geometry is asked for once, in the game's own language.
    assert source.calls == [("forest", "random:120:0:forest_wolves", "zh-CN")]

    second = await prepare_encounter_map(deps, "web|map|bot", Viewer("gm", "gm-1"))
    assert second["ok"] is True
    assert second["idempotent"] is True
    assert saved == [True]  # no second write
    assert list(tactical_scene.scenes(instance)) == [first["scene_id"]]


@pytest.mark.asyncio
async def test_prepare_puts_the_night_the_request_carries_into_the_scene() -> None:
    """The whole hand-off, from the request to the stored document.

    Everything between ``roll_leg`` and this scene is tested one hop at a time
    elsewhere; this is the one place that says the hops are actually connected.
    """

    instance = _instance()
    pending = _request()
    pending["night"] = True
    deps, _saved, _source = _dependencies(
        instance, pending=pending, geometry=_geometry(),
    )

    result = await prepare_encounter_map(deps, "web|map|bot", Viewer("gm", "gm-1"))

    assert result["ok"] is True
    stored = tactical_scene.scenes(instance)[result["scene_id"]]
    assert stored["environment"]["darkness"] == 1.0


@pytest.mark.asyncio
async def test_prepare_ignores_a_night_that_is_not_a_boolean() -> None:
    """A hand-written request must not become "night" through truthiness.

    ``"yes"`` is a plausible thing for an importer to write, and it would put
    a dark veil over a scene nobody rolled at night.  The key is either a real
    boolean or it says nothing.
    """

    instance = _instance()
    pending = _request()
    pending["night"] = "yes"
    deps, _saved, _source = _dependencies(
        instance, pending=pending, geometry=_geometry(),
    )

    result = await prepare_encounter_map(deps, "web|map|bot", Viewer("gm", "gm-1"))

    assert result["ok"] is True
    stored = tactical_scene.scenes(instance)[result["scene_id"]]
    assert stored["environment"]["darkness"] == 0.0


@pytest.mark.asyncio
async def test_prepare_refuses_a_scene_id_already_used_by_other_content() -> None:
    instance = _instance()
    deps, saved, _source = _dependencies(instance, pending=_request(), geometry=_geometry())
    scene_id = scene_id_for("forest", "random:120:0:forest_wolves")
    tactical_scene.apply_op(
        instance,
        {
            "kind": "tactical_scene_create",
            "scene": {
                "schema_version": 1,
                "kind": "scene",
                "canonical_id": scene_id,
                "display_name": "别的东西",
                "dimensions": {"width": 160, "height": 160},
            },
        },
        expected_revision=tactical_scene.revision(instance),
    )

    result = await prepare_encounter_map(deps, "web|map|bot", Viewer("gm", "gm-1"))

    assert result["ok"] is False
    assert result["error_code"] == "tactical_map_scene_conflict"
    assert saved == []


@pytest.mark.asyncio
async def test_prepare_with_activate_records_the_scene_it_displaced() -> None:
    instance = _instance()
    tactical_scene.apply_op(
        instance,
        {
            "kind": "tactical_scene_create",
            "scene": {
                "schema_version": 1,
                "kind": "scene",
                "canonical_id": "dungeon.entry",
                "display_name": "地城入口",
                "dimensions": {"width": 160, "height": 160},
            },
        },
        expected_revision=tactical_scene.revision(instance),
    )
    tactical_scene.apply_op(
        instance,
        {"kind": "tactical_scene_set_active", "scene_id": "dungeon.entry"},
        expected_revision=tactical_scene.revision(instance),
    )
    deps, _saved, _source = _dependencies(instance, pending=_request(), geometry=_geometry())

    result = await prepare_encounter_map(
        deps, "web|map|bot", Viewer("gm", "gm-1"), activate=True,
    )

    assert result["ok"] is True
    assert tactical_scene.active_scene_ref(instance) == result["scene_id"]
    variant = result["scene"]["flags"]["dnd2024"]["wilderness_variant"]
    assert variant["previous_active"] == "dungeon.entry"


@pytest.mark.asyncio
async def test_prepare_rolls_back_the_scene_when_the_save_fails() -> None:
    instance = _instance()

    async def _fail(_instance: Any) -> None:
        raise OSError("disk full")

    deps, _saved, _source = _dependencies(
        instance, pending=_request(), geometry=_geometry(), save=_fail,
    )

    result = await prepare_encounter_map(deps, "web|map|bot", Viewer("gm", "gm-1"))

    assert result["ok"] is False
    assert result["error_code"] == "save_failed"
    assert tactical_scene.scenes(instance) == {}
    assert tactical_scene.active_scene_ref(instance) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("pending", "geometry", "expected"),
    [
        (None, None, "tactical_map_no_pending_encounter"),
        ({**_request(), "status": "resolved"}, None, "tactical_map_no_pending_encounter"),
        ({**_request(), "terrain": ""}, None, "tactical_map_terrain_missing"),
        (_request(), None, "tactical_map_not_found"),
    ],
)
async def test_prepare_degrades_with_a_named_code(
    pending: dict[str, Any] | None,
    geometry: dict[str, Any] | None,
    expected: str,
) -> None:
    instance = _instance()
    deps, saved, _source = _dependencies(instance, pending=pending, geometry=geometry)

    result = await prepare_encounter_map(deps, "web|map|bot", Viewer("gm", "gm-1"))

    assert result["ok"] is False
    assert result["error_code"] == expected
    assert saved == []


@pytest.mark.asyncio
async def test_prepare_is_gm_only() -> None:
    instance = _instance()
    deps, _saved, _source = _dependencies(instance, pending=_request(), geometry=_geometry())

    result = await prepare_encounter_map(deps, "web|map|bot", Viewer("seat", "p2"))

    assert result["ok"] is False
    assert result["error_code"] == "tactical_scene_forbidden"
    assert tactical_scene.scenes(instance) == {}


@pytest.mark.asyncio
async def test_prepare_notifies_once_after_the_save() -> None:
    instance = _instance()
    deps, saved, _source = _dependencies(instance, pending=_request(), geometry=_geometry())
    notified: list[tuple[str, dict[str, Any]]] = []

    async def _notify(game_key: str, _instance: Any, summary: dict[str, Any], document: Any) -> None:
        # The scene must already be committed when the notification goes out.
        assert saved == [True]
        notified.append((game_key, summary))

    deps.notify_scene_changed = _notify
    result = await prepare_encounter_map(deps, "web|map|bot", Viewer("gm", "gm-1"))

    assert result["ok"] is True
    assert [entry[0] for entry in notified] == ["web|map|bot"]
    assert notified[0][1]["scene_id"] == result["scene_id"]


# ---- what a seat actually sees -------------------------------------------


@pytest.mark.asyncio
async def test_seat_sees_placed_tokens_with_name_and_side_but_no_stat_block() -> None:
    instance = _instance()
    deps, _saved, _source = _dependencies(instance, pending=_request(), geometry=_geometry())
    result = await prepare_encounter_map(deps, "web|map|bot", Viewer("gm", "gm-1"))
    document = tactical_scene.scenes(instance)[result["scene_id"]]

    seat = project_tactical_scene_player(
        document, uid="p2", owned_actor_refs={"game:web|map|bot:player:p2"},
    )

    tokens = list(seat["placeables"]["tokens"].values())
    assert len(tokens) == 4
    hostile = [token for token in tokens if token["disposition"] == -1]
    assert len(hostile) == 2
    for token in hostile:
        # -1 is a public disposition, so the reference survives; what a seat
        # cannot read here is the stat block and the HP bar.
        assert token["actor_ref"]["kind"] == "enemy"
        assert token["display"]["name"] == "狼"
        assert "bars" not in token or token["bars"] in ({}, None)
    friendly = [token for token in tokens if token["disposition"] == 1]
    assert {token["actor_ref"]["id"] for token in friendly} == {"gm-1", "p2"}


def test_rosters_read_the_save_the_request_and_nothing_from_a_live_fight() -> None:
    instance = _instance()

    rosters = encounter_rosters(instance, _request())

    assert [entry["actor_id"] for entry in rosters["party"]] == ["player:gm-1", "player:p2"]
    assert rosters["companions"] == []
    assert [entry["actor_id"] for entry in rosters["enemies"]] == ["enemy:wolf_1", "enemy:wolf_2"]
    assert [entry["size"] for entry in rosters["enemies"]] == ["medium", "medium"]


# ---- the seam between this slice and `combat.start` -----------------------
#
# M4 让 `combat.start` 能显式点名 board。它认场景的方式是读 flags，所以这里
# 用**编译器产出的真场景**验证一次：两片对同一个键的理解必须字面一致，手写
# payload 猜不出来。


def test_a_compiled_map_is_accepted_as_an_explicit_battle_board() -> None:
    from src.rulesets.dnd2024.runtime import Dnd2024Runtime
    from src.webui.services import ruleset_gameplay

    definitions = _shipped_definitions()
    definition = next(row for row in definitions if row["id"] == "forest_clearing")
    geometry = wilderness_map_scene(definition, occurrence_id="random:120:0:forest_wolves")
    scene = compile_scene(geometry, scene_id="wild.forest.c0ffee01")

    instance = GameInstance(
        game_key=("test", "encounter-map", "bot"),
        world_id="default_fantasy",
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language="en",
    )
    tactical_scene.apply_op(
        instance, {"kind": "tactical_scene_create", "scene": scene},
        expected_revision=0,
    )
    # 不设 active：这正是「遭遇图不必接管 active」的前提。
    assert not tactical_scene.active_scene_ref(instance)

    intent = {
        "type": "combat.start",
        "position_mode": "grid",
        "scene_ref": "wild.forest.c0ffee01",
    }
    error = ruleset_gameplay._bind_grid_start_input(Dnd2024Runtime(), instance, intent)

    assert error is None, error
    board = intent["board"]
    assert board["id"] == "wild.forest.c0ffee01"
    assert board["width"] == 24 and board["height"] == 24
    # 森林墙进了 board，而且困难格也在（M3 的投影）。
    assert len(board["walls"]) >= 4
    assert {tuple(cell) for cell in board["terrain"]["difficult"]}
    # M5：遮蔽也是同一趟搬运 —— 编译器写进 flags 的等级，开战时原样落到棋盘，
    # 一格都不许改名（board 的读取方按等级分组问「这一格是什么」）。
    assert {tuple(cell) for cell in board["terrain"]["obscured"]["heavily"]} == {
        (19, 3), (20, 3), (19, 4), (20, 4),
    }
    assert {tuple(cell) for cell in board["terrain"]["obscured"]["lightly"]} == {
        (10, 12), (11, 12),
    }
    # M6a：深水也走同一条搬运。它不是困难格（会连会游泳的人一起收钱），
    # 也不是墙（会连会游泳的人一起挡住）——棋盘只记录"这一格很深"。
    assert {tuple(cell) for cell in board["terrain"]["deep_water"]} == {(12, 18)}
    assert (12, 18) not in {tuple(cell) for cell in board["terrain"]["difficult"]}

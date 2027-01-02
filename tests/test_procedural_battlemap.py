"""Tests for the deterministic procedural battlemap generator and its API wiring."""

from __future__ import annotations

from collections import deque
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime, tactical_scene
from src.engine.participant_view import Viewer
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.tactical_scene.codec import decode_tactical_scene_document
from src.tactical_scene.procedural_battlemap import (
    CELL_PIXELS,
    MAP_THEMES,
    compute_board_dimensions,
    generate_procedural_battlemap,
    infer_theme,
    resolve_footprint,
)
from src.tactical_scene.projection import project_tactical_scene_player
from src.webui.routes.tactical_scene import register_tactical_scene
from src.webui.services import encounter_map, ruleset_gameplay
from src.webui.services.encounter_map import (
    EncounterMapDependencies,
    prepare_encounter_map,
    prepare_procedural_encounter_map,
    procedural_scene_id_for,
)

RUNTIME = Dnd2024Runtime()


def _party() -> list[dict[str, Any]]:
    return [
        {"actor_id": "player:p1", "name": "Aria"},
        {"actor_id": "player:p2", "name": "Bram"},
    ]


def _companions() -> list[dict[str, Any]]:
    return [{"actor_id": "companion:c1", "name": "Scout Hawk"}]


def _enemies() -> list[dict[str, Any]]:
    return [
        {"actor_id": "enemy:e1", "name": "Goblin", "size": "medium"},
        {"actor_id": "enemy:e2", "name": "Wolf", "size": "medium"},
    ]


def _token_cells(scene: dict[str, Any]) -> dict[str, set[tuple[int, int]]]:
    cell_px = int(scene["grid"]["size"])
    occupied: dict[str, set[tuple[int, int]]] = {}
    for tid, tok in scene["placeables"]["tokens"].items():
        ax = int(float(tok["position"]["x"]) // cell_px)
        ay = int(float(tok["position"]["y"]) // cell_px)
        w = max(1, int(round(float(tok["size"]["width"]))))
        h = max(1, int(round(float(tok["size"]["height"]))))
        occupied[tid] = {(ax + dx, ay + dy) for dx in range(w) for dy in range(h)}
    return occupied


def _blocked_edges(scene: dict[str, Any]) -> set[tuple[tuple[int, int], tuple[int, int]]]:
    """Return unit grid-cell pairs separated by a non-door blocking wall."""

    cell_px = int(scene["grid"]["size"])
    blocked: set[tuple[tuple[int, int], tuple[int, int]]] = set()
    for wall in scene["placeables"]["walls"].values():
        # Doors are passable when opened.
        if int(wall.get("door") or 0) != 0:
            continue
        if int((wall.get("restrictions") or {}).get("move") or 0) == 0:
            continue
        ep = wall["endpoints"]
        x0 = int(round(float(ep["x0"]) / cell_px))
        y0 = int(round(float(ep["y0"]) / cell_px))
        x1 = int(round(float(ep["x1"]) / cell_px))
        y1 = int(round(float(ep["y1"]) / cell_px))
        if y0 == y1:
            lo, hi = min(x0, x1), max(x0, x1)
            for x in range(lo, hi):
                a, b = (x, y0 - 1), (x, y0)
                blocked.add((a, b))
                blocked.add((b, a))
        elif x0 == x1:
            lo, hi = min(y0, y1), max(y0, y1)
            for y in range(lo, hi):
                a, b = (x0 - 1, y), (x0, y)
                blocked.add((a, b))
                blocked.add((b, a))
    return blocked


def _bfs_reachable(
    scene: dict[str, Any],
    start: tuple[int, int],
    *,
    avoid_deep_water: bool = True,
) -> set[tuple[int, int]]:
    cell_px = int(scene["grid"]["size"])
    cols = int(scene["dimensions"]["width"]) // cell_px
    rows = int(scene["dimensions"]["height"]) // cell_px
    blocked = _blocked_edges(scene)
    deep_water: set[tuple[int, int]] = set()
    if avoid_deep_water:
        bt = ((scene.get("flags") or {}).get("diceframe") or {}).get("board_terrain") or {}
        for cell in bt.get("deep_water") or []:
            deep_water.add((int(cell[0]), int(cell[1])))

    seen = {start}
    queue = deque([start])
    while queue:
        x, y = queue.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = x + dx, y + dy
            if not (0 <= nx < cols and 0 <= ny < rows):
                continue
            if (nx, ny) in seen:
                continue
            if ((x, y), (nx, ny)) in blocked:
                continue
            if (nx, ny) in deep_water:
                continue
            seen.add((nx, ny))
            queue.append((nx, ny))
    return seen


def _assert_all_tokens_connected_and_disjoint(scene: dict[str, Any]) -> None:
    cell_px = int(scene["grid"]["size"])
    cols = int(scene["dimensions"]["width"]) // cell_px
    rows = int(scene["dimensions"]["height"]) // cell_px
    token_cells = _token_cells(scene)
    seen_cells: set[tuple[int, int]] = set()
    anchors: list[tuple[int, int]] = []
    for tid, cells in token_cells.items():
        for cx, cy in cells:
            assert 0 <= cx < cols and 0 <= cy < rows, f"token {tid} out of bounds: {(cx, cy)}"
        assert not (seen_cells & cells), f"token {tid} overlaps existing token"
        seen_cells.update(cells)
        tok = scene["placeables"]["tokens"][tid]
        anchors.append((
            int(float(tok["position"]["x"]) // cell_px),
            int(float(tok["position"]["y"]) // cell_px),
        ))

    if len(anchors) > 1:
        reached = _bfs_reachable(scene, anchors[0], avoid_deep_water=True)
        for anchor in anchors[1:]:
            assert anchor in reached, f"anchor {anchor} is unreachable from {anchors[0]}"


# ---- theme inference & sizing ---------------------------------------------


@pytest.mark.parametrize(
    ("scene_text", "terrain", "expected"),
    [
        ("Dark limestone cavern", "", "cave"),
        ("幽暗的矿洞深处", "", "cave"),
        ("Old roadside tavern hall", "", "interior"),
        ("酒馆大厅", "", "interior"),
        ("Misty pine woods", "", "forest"),
        ("迷雾森林", "", "forest"),
        ("Sinking mud marsh", "", "swamp"),
        ("黑水沼泽", "", "swamp"),
        ("Shallow ford by the river", "", "riverside"),
        ("桥边浅滩", "", "riverside"),
        ("Open meadow road", "", "field"),
        ("", "dungeon", "cave"),
        ("", "tavern", "interior"),
        ("", "deep_forest", "forest"),
        ("", "coast", "riverside"),
        ("Unfamiliar place", "", "field"),
    ],
)
def test_infer_theme(scene_text: str, terrain: str, expected: str) -> None:
    assert infer_theme(scene_text, terrain) == expected


def test_dynamic_dimensions_respect_theme_and_crowd() -> None:
    small_interior = compute_board_dimensions("interior", [1, 1], ambush=True)
    open_field = compute_board_dimensions("field", [1, 1], ambush=False)
    dragon_lair = compute_board_dimensions("cave", [1, 1, 1, 1, 4], ambush=False)

    assert 14 <= small_interior[0] <= 28 and 10 <= small_interior[1] <= 20
    assert 14 <= open_field[0] <= 28 and 10 <= open_field[1] <= 20
    assert small_interior[0] <= open_field[0]
    assert dragon_lair[0] >= 18 and dragon_lair[1] >= 18


# ---- generation across all 6 themes ---------------------------------------


@pytest.mark.parametrize("theme", MAP_THEMES)
def test_all_six_themes_generate_valid_connected_scenes(theme: str) -> None:
    for seed in (1, 42, 999):
        scene = generate_procedural_battlemap(
            game_key="web|proc|bot",
            scene_id=f"proc.{theme}.{seed}",
            theme=theme,
            title=f"Test {theme}",
            seed=seed,
            party=_party(),
            companions=_companions(),
            enemies=_enemies(),
        )
        decoded = decode_tactical_scene_document(scene)
        assert decoded["schema_version"] == 1
        assert decoded["kind"] == "scene"
        assert decoded["grid"]["type"] == "square"
        assert decoded["grid"]["size"] == CELL_PIXELS
        assert decoded["grid"]["distance"] == 5.0
        assert decoded["grid"]["units"] == "ft"
        assert decoded["dimensions"]["offset_x"] == 0
        assert decoded["dimensions"]["offset_y"] == 0
        assert len(decoded["placeables"]["tokens"]) == 5
        assert decoded["placeables"]["walls"]
        for wall in decoded["placeables"]["walls"].values():
            assert wall["door"] in {0, 1}
            assert wall["door_state"] == 0
            for ch in ("move", "sight", "sound", "light"):
                assert wall["restrictions"][ch] in {0, 20}

        meta = decoded["flags"]["diceframe"]["procedural_battlemap"]
        assert meta["theme"] == theme
        assert meta["seed"] == seed
        _assert_all_tokens_connected_and_disjoint(decoded)


def test_theme_specific_features_present() -> None:
    cave = generate_procedural_battlemap(
        game_key="g", scene_id="proc.cave.1", theme="cave", seed=7,
        party=_party(), enemies=_enemies(),
    )
    assert cave["environment"]["darkness"] == 1.0
    assert cave["placeables"]["lights"]

    interior = generate_procedural_battlemap(
        game_key="g", scene_id="proc.int.1", theme="interior", seed=7,
        party=_party(), enemies=_enemies(), one_room=False,
    )
    assert interior["placeables"]["lights"]
    assert any(w["door"] == 1 and w["door_state"] == 0 for w in interior["placeables"]["walls"].values())

    one_room = generate_procedural_battlemap(
        game_key="g", scene_id="proc.int.2", theme="interior", seed=7,
        party=_party(), enemies=_enemies(), one_room=True,
    )
    assert not any(w["door"] == 1 for w in one_room["placeables"]["walls"].values())

    swamp = generate_procedural_battlemap(
        game_key="g", scene_id="proc.swamp.1", theme="swamp", seed=7,
        party=_party(), enemies=_enemies(),
    )
    swamp_bt = swamp["flags"]["diceframe"]["board_terrain"]
    assert swamp_bt.get("deep_water")
    assert swamp_bt.get("difficult")

    riverside = generate_procedural_battlemap(
        game_key="g", scene_id="proc.river.1", theme="riverside", seed=7,
        party=_party(), enemies=_enemies(),
    )
    river_bt = riverside["flags"]["diceframe"]["board_terrain"]
    assert river_bt.get("deep_water")
    assert river_bt.get("difficult")

    day_field = generate_procedural_battlemap(
        game_key="g", scene_id="proc.field.day", theme="field", seed=7,
        party=_party(), enemies=_enemies(), night=False,
    )
    assert day_field["environment"]["darkness"] == 0.0
    assert day_field["placeables"]["lights"] == {}

    night_field = generate_procedural_battlemap(
        game_key="g", scene_id="proc.field.night", theme="field", seed=7,
        party=_party(), enemies=_enemies(), night=True,
    )
    assert night_field["environment"]["darkness"] == 1.0
    assert night_field["placeables"]["lights"]


def test_fixed_seed_is_100_percent_deterministic() -> None:
    kwargs = dict(
        game_key="web|det|bot",
        scene_id="proc.cave.det",
        theme="cave",
        title="Echo Cavern",
        seed="echo-seed-123",
        party=_party(),
        companions=_companions(),
        enemies=_enemies(),
        ambush=True,
        night=True,
    )
    first = generate_procedural_battlemap(**kwargs)
    second = generate_procedural_battlemap(**kwargs)
    other = generate_procedural_battlemap(**{**kwargs, "seed": "echo-seed-456"})

    assert first == second
    assert first != other


@pytest.mark.parametrize("theme", MAP_THEMES)
def test_large_and_gargantuan_enemies_never_overlap_or_clip(theme: str) -> None:
    big_enemies = [
        {"actor_id": "enemy:dragon", "name": "Ancient Dragon", "size": "gargantuan"},
        {"actor_id": "enemy:giant", "name": "Hill Giant", "size": "huge"},
        {"actor_id": "enemy:ogre", "name": "Ogre", "size": "large"},
    ]
    scene = generate_procedural_battlemap(
        game_key="web|big|bot",
        scene_id=f"proc.big.{theme}",
        theme=theme,
        seed=2027,
        party=_party(),
        companions=_companions(),
        enemies=big_enemies,
    )
    _assert_all_tokens_connected_and_disjoint(scene)

    sizes = {
        tok["actor_ref"]["id"]: int(tok["size"]["width"])
        for tok in scene["placeables"]["tokens"].values()
    }
    assert sizes["dragon"] == resolve_footprint("gargantuan") == 4
    assert sizes["giant"] == resolve_footprint("huge") == 3
    assert sizes["ogre"] == resolve_footprint("large") == 2


def test_seat_projection_exposes_walls_lights_and_public_tokens() -> None:
    scene = generate_procedural_battlemap(
        game_key="web|proj|bot",
        scene_id="proc.cave.proj",
        theme="cave",
        genre="wuxia",
        seed=13,
        party=_party(),
        enemies=_enemies(),
        ambush=True,
        previous_active="scene.secret_prev",
    )
    seat = project_tactical_scene_player(
        scene, uid="p1", owned_actor_refs={"game:web|proj|bot:player:p1"},
    )
    assert "flags" not in seat
    assert len(seat["placeables"]["tokens"]) == 4
    assert seat["placeables"]["walls"]
    assert seat["placeables"]["lights"]
    visual = seat.get("procedural_visual")
    assert isinstance(visual, dict)
    assert visual["theme"] == "cave"
    assert visual["genre"] == "wuxia"
    assert visual["seed"] == 13
    assert "ambush" not in visual
    assert "previous_active" not in visual


# ---- seam with ruleset_gameplay._scene_grid_start -------------------------


@pytest.mark.parametrize("theme", ("cave", "swamp", "riverside", "field"))
def test_procedural_scene_binds_to_combat_start_board(theme: str) -> None:
    instance = GameInstance(
        game_key=("web", f"proc-{theme}", "bot"),
        world_id="default_fantasy",
        rule_id="dnd2024_srd",
        gm_uid="p1",
        language="en",
    )
    scene = generate_procedural_battlemap(
        game_key=f"web|proc-{theme}|bot",
        scene_id=f"proc.{theme}.bind",
        theme=theme,
        seed=55,
        party=_party(),
        companions=_companions(),
        enemies=_enemies(),
    )
    tactical_scene.apply_op(
        instance,
        {"kind": "tactical_scene_create", "scene": scene},
        expected_revision=0,
    )
    assert not tactical_scene.active_scene_ref(instance)

    intent = {
        "type": "combat.start",
        "position_mode": "grid",
        "scene_ref": f"proc.{theme}.bind",
    }
    err = ruleset_gameplay._bind_grid_start_input(RUNTIME, instance, intent)
    assert err is None, err

    board = intent["board"]
    positions = intent["spatial_positions"]
    assert board["id"] == f"proc.{theme}.bind"
    assert board["walls"]
    assert set(positions) == {
        "player:p1", "player:p2", "companion:c1", "enemy:e1", "enemy:e2",
    }
    if theme in {"swamp", "riverside"}:
        assert board["terrain"]["deep_water"]
        assert board["terrain"]["difficult"]
    elif theme == "cave":
        assert board["ambient"] == "dark"
        assert board["lights"]


# ---- encounter_map fallback -----------------------------------------------


def _game_instance(key: str = "proc") -> GameInstance:
    inst = GameInstance(
        game_key=("web", key, "bot"),
        world_id="w1",
        rule_id="dnd2024_srd",
        gm_uid="gm-1",
        language="en",
    )
    inst.players["gm-1"] = {"character_name": "Knight"}
    inst.players["p2"] = {"character_name": "Mage"}
    return inst


@pytest.mark.asyncio
async def test_prepare_encounter_map_falls_back_to_procedural_only_when_opted_in() -> None:
    inst = _game_instance()
    saved: list[bool] = []
    pending = {
        "status": "pending",
        "terrain": "swamp",
        "encounter_instance_id": "random:99:0:swamp_hag",
        "night": True,
        "enemies": [{"id": "hag_1", "name": "Bog Hag", "size": "medium"}],
    }

    async def _save(_inst: Any) -> None:
        saved.append(True)

    deps = EncounterMapDependencies(
        get_instance=lambda _key: inst,
        save_instance=_save,
        wilderness_map=lambda _inst, _terrain, _occ, _loc: None,
        encounter_request=lambda _inst: pending,
    )

    strict = await prepare_encounter_map(deps, "web|proc|bot", Viewer("gm", "gm-1"))
    assert strict["ok"] is False
    assert strict["error_code"] == "tactical_map_not_found"
    assert saved == []

    fallback = await prepare_procedural_encounter_map(deps, "web|proc|bot", Viewer("gm", "gm-1"))
    assert fallback["ok"] is True, fallback
    assert fallback["procedural"] is True
    assert fallback["theme"] == "swamp"
    assert fallback["scene_id"] == procedural_scene_id_for("swamp", "random:99:0:swamp_hag")
    assert fallback["token_count"] == 3
    assert saved == [True]
    assert fallback["scene"]["environment"]["darkness"] == 1.0

    retry = await prepare_procedural_encounter_map(deps, "web|proc|bot", Viewer("gm", "gm-1"))
    assert retry["ok"] is True
    assert retry["idempotent"] is True
    assert saved == [True]


@pytest.mark.asyncio
async def test_prepare_procedural_handles_missing_terrain_on_pending_request() -> None:
    inst = _game_instance()
    pending = {
        "status": "pending",
        "terrain": "",
        "encounter_instance_id": "story:1:ambush",
        "ambush": True,
        "enemies": [{"id": "bandit_1", "name": "Bandit", "size": "medium"}],
    }

    async def _save(_inst: Any) -> None:
        return None

    deps = EncounterMapDependencies(
        get_instance=lambda _key: inst,
        save_instance=_save,
        wilderness_map=lambda _inst, _terrain, _occ, _loc: None,
        encounter_request=lambda _inst: pending,
    )
    res = await prepare_encounter_map(
        deps, "web|proc|bot", Viewer("gm", "gm-1"), allow_procedural=True,
    )
    assert res["ok"] is True
    assert res["procedural"] is True
    assert res["scene"]["flags"]["diceframe"]["procedural_battlemap"]["ambush"] is True


# ---- route tests ----------------------------------------------------------


class _RouteApi:
    def __init__(self, instance: GameInstance) -> None:
        self.instance = instance
        self.saved = 0

    def get_game_instance(self, _game_key: str) -> GameInstance:
        return self.instance

    async def save_game_instance(self, _instance: Any) -> None:
        self.saved += 1


@web.middleware
async def _as_gm(request: web.Request, handler: Any) -> web.StreamResponse:
    request["user_id"] = "gm-1"
    return await handler(request)


@web.middleware
async def _as_player(request: web.Request, handler: Any) -> web.StreamResponse:
    request["user_id"] = "p2"
    return await handler(request)


class _Pool:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def broadcast(self, _game_key: str, payload: dict[str, Any], **_kwargs: Any) -> None:
        self.calls.append(payload)


def _app(api: _RouteApi, *, gm: bool = True, pool: Any = None) -> web.Application:
    app = web.Application(middlewares=[_as_gm if gm else _as_player])
    app["api"] = api
    if pool is not None:
        app["connection_pool"] = pool
    register_tactical_scene(app)
    return app


@pytest.mark.asyncio
async def test_procedural_route_requires_gm_role() -> None:
    api = _RouteApi(_game_instance())
    async with TestClient(TestServer(_app(api, gm=False))) as client:
        resp = await client.post(
            "/api/games/web%7Cproc%7Cbot/tactical-scenes/procedural",
            json={"theme": "cave"},
        )
        body = await resp.json()
    assert resp.status == 403
    assert body["error_code"] == "tactical_scene_forbidden"
    assert tactical_scene.scenes(api.instance) == {}


@pytest.mark.asyncio
async def test_procedural_route_creates_activates_and_broadcasts() -> None:
    inst = _game_instance()
    # Attach an active companion to verify party + companion auto-binding.
    state = ruleset_runtime.read_state(inst)
    state["party"] = {"companions": {"scout": {"name": "Scout", "active": True}}}
    ruleset_runtime.replace_state(inst, state)

    api = _RouteApi(inst)
    pool = _Pool()
    async with TestClient(TestServer(_app(api, gm=True, pool=pool))) as client:
        resp = await client.post(
            "/api/games/web%7Cproc%7Cbot/tactical-scenes/procedural",
            json={
                "theme": "riverside",
                "seed": 31415,
                "title": "Ford Crossing",
                "ambush": True,
                "night": True,
                "enemies": [{"id": "ogre_1", "name": "Ogre", "size": "large"}],
                "activate": True,
            },
        )
        body = await resp.json()

    assert resp.status == 200, body
    assert body["ok"] is True
    assert body["theme"] == "riverside"
    assert body["seed"] == 31415
    assert body["revision"] >= 1
    assert body["token_count"] == 4  # 2 players + 1 companion + 1 enemy
    assert body["scene_id"].startswith("proc.riverside.")
    assert tactical_scene.active_scene_ref(inst) == body["scene_id"]
    assert api.saved == 1
    assert [e["event_type"] for e in pool.calls] == [
        "tactical_scene_updated", "tactical_scene_updated",
    ]
    _assert_all_tokens_connected_and_disjoint(body["scene"])

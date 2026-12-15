"""M4c of the wilderness tactical map slice: the route and the wiring.

The route is the only place where the map compiler meets a client, and the
wiring is the only place that knows dnd2024 ships its maps in a bundle.  Both
are pinned here, plus the end-to-end claim of the slice: an encounter staged
with ``terrain = "forest"`` produces a board that carries the forest's walls
and its difficult ground.

The failure this file exists to catch is the quiet one.  A missing map is
never an error at the table -- ``§6.6`` says the fight goes on, the board is
an enhancement -- so every "no map" answer has to come back as a refusal the
caller can notice, not as an empty success that draws a blank board.
"""

from __future__ import annotations

from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.engine.game_instance import GameInstance
from src.engine.modules import tactical_scene
from src.engine.participant_view import Viewer
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.assembly.game_domain import wilderness_geometry_for
from src.webui.routes.tactical_scene import register_tactical_scene
from src.webui.services.encounter_map import EncounterMapDependencies, prepare_encounter_map
from src.webui.services.ruleset_gameplay import _scene_grid_start


def _instance(key: str = "map", *, language: str = "zh-CN") -> GameInstance:
    instance = GameInstance(
        game_key=("web", key, "bot"),
        world_id="w1",
        rule_id="dnd2024_srd",
        gm_uid="gm-1",
        language=language,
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


RUNTIME = Dnd2024Runtime()


def _dependencies(
    instance: GameInstance, *, pending: dict[str, Any] | None,
) -> EncounterMapDependencies:
    """The composed seams, with the real ruleset geometry source.

    Deliberately not a stub: the point of these cases is that the wiring can
    reach the shipped bundle at all.
    """

    async def _save(_instance: Any) -> None:
        return None

    return EncounterMapDependencies(
        get_instance=lambda _key: instance,
        save_instance=_save,
        wilderness_map=lambda inst, terrain, occurrence_id, locale: wilderness_geometry_for(
            inst, terrain, occurrence_id, locale,
            get_runtime=lambda _instance: RUNTIME,
        ),
        encounter_request=lambda _instance: pending,
    )


# ---- the wiring: instance -> bundle -> geometry ---------------------------


def test_the_wiring_reaches_the_shipped_forest_maps() -> None:
    """A real instance and the real runtime produce usable geometry."""

    geometry = wilderness_geometry_for(
        _instance(), "forest", "random:120:0:forest_wolves", "zh-CN",
        get_runtime=lambda _instance: RUNTIME,
    )

    assert geometry is not None
    assert geometry["terrain"] == "forest"
    assert geometry["cells"]["width"] > 0
    # The shipped forest map is not a bare picture: walls and bog are the two
    # facts the board needs from it.
    assert geometry["walls"]
    assert geometry["spawns"]["party"] and geometry["spawns"]["enemy"]


def test_a_terrain_without_a_definition_answers_none_not_empty_geometry() -> None:
    """``None`` is the documented "no map"; an empty dict would be a bad board."""

    assert wilderness_geometry_for(
        _instance(), "swamp", "random:1:0:x", "zh-CN",
        get_runtime=lambda _instance: RUNTIME,
    ) is None


def test_a_runtime_without_a_bundle_loader_degrades_instead_of_raising() -> None:
    """A non-dnd2024 runtime must not fail the encounter; it has no maps."""

    class _Mute:
        pass

    assert wilderness_geometry_for(
        _instance(), "forest", "occ", "zh-CN", get_runtime=lambda _instance: _Mute(),
    ) is None
    assert wilderness_geometry_for(
        _instance(), "forest", "occ", "zh-CN", get_runtime=lambda _instance: None,
    ) is None


def test_the_map_name_follows_the_game_language() -> None:
    """Terrain maps are localized by the bundle overlay, not by the caller."""

    zh = wilderness_geometry_for(
        _instance(language="zh-CN"), "forest", "occ", "",
        get_runtime=lambda _instance: RUNTIME,
    )
    en = wilderness_geometry_for(
        _instance(language="en"), "forest", "occ", "",
        get_runtime=lambda _instance: RUNTIME,
    )

    assert zh is not None and en is not None
    assert zh["display_name"] != en["display_name"]


def _viewer() -> Viewer:
    return Viewer("gm", "gm-1")


# ---- end to end: prepared scene -> the board combat.start reads -----------


@pytest.mark.asyncio
async def test_a_forest_encounter_prepares_a_board_with_walls_and_bog() -> None:
    """The slice's acceptance claim, from the request to the board.

    The scene is prepared with the real geometry source, then read back the way
    ``combat.start`` reads it (``_scene_grid_start`` with an explicit ref).  If
    the wiring, the compiler and the board projection disagree about any cell,
    this is where it shows.
    """

    instance = _instance()
    prepared = await prepare_encounter_map(
        _dependencies(instance, pending=_request()), "web|map|bot", _viewer(),
    )

    assert prepared["ok"] is True, prepared
    assert prepared["variant"]
    assert prepared["token_count"] == 4  # two players, two wolves

    board, positions = _scene_grid_start(
        instance, RUNTIME, scene_ref=prepared["scene_id"],
    )

    assert board["id"] == prepared["scene_id"]
    assert board["walls"], "the forest map's walls did not reach the board"
    difficult = board.get("terrain", {}).get("difficult") or []
    assert difficult, "the forest map's bog did not reach the board"
    # Every actor named by the roster has a seat, or combat.start would refuse
    # with GRID_START_MISSING_POSITION.
    assert set(positions) == {
        "player:gm-1", "player:p2", "enemy:wolf_1", "enemy:wolf_2",
    }


def _viewer():
    from src.engine.participant_view import Viewer

    return Viewer("gm", "gm-1")


# ---- the route ------------------------------------------------------------


class _RouteApi:
    """Just enough of ``WebAPI`` for this route, with the real dependency list."""

    def __init__(self, instance: GameInstance, pending: dict[str, Any] | None) -> None:
        self.instance = instance
        self.encounter_map_dependencies = _dependencies(instance, pending=pending)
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
async def test_the_prepare_route_builds_the_map_and_announces_it() -> None:
    """One GM click: the scene is stored, then the table is told about it."""

    api = _RouteApi(_instance(), _request())
    pool = _Pool()

    async with TestClient(TestServer(_app(api, pool=pool))) as client:
        response = await client.post(
            "/api/games/web%7Cmap%7Cbot/encounter-map/prepare", json={"confirm": True},
        )
        body = await response.json()

    assert response.status == 200, body
    assert body["ok"] is True
    assert body["scene_id"].startswith("wild.forest.")
    assert body["activated"] is False
    assert list(tactical_scene.scenes(api.instance)) == [body["scene_id"]]
    # Announced after the write, through the app-scoped channel.
    assert [event["event_type"] for event in pool.calls] == [
        "tactical_scene_updated", "tactical_scene_updated",
    ]
    assert {event["visibility"] for event in pool.calls} == {"seat", "gm"}


@pytest.mark.asyncio
async def test_preparing_a_map_needs_an_explicit_confirmation() -> None:
    """A stray POST must not fill the table's scene list."""

    api = _RouteApi(_instance(), _request())

    async with TestClient(TestServer(_app(api))) as client:
        missing = await client.post("/api/games/web%7Cmap%7Cbot/encounter-map/prepare", json={})
        wrong = await client.post(
            "/api/games/web%7Cmap%7Cbot/encounter-map/prepare", json={"confirm": "yes"},
        )
        missing_body = await missing.json()
        wrong_body = await wrong.json()

    assert missing.status == 400
    assert missing_body["error_code"] == "encounter_map_unconfirmed"
    assert wrong.status == 400
    assert wrong_body["error_code"] == "encounter_map_unconfirmed"
    assert tactical_scene.scenes(api.instance) == {}


@pytest.mark.asyncio
async def test_only_the_gm_may_prepare_a_map() -> None:
    api = _RouteApi(_instance(), _request())

    async with TestClient(TestServer(_app(api, gm=False))) as client:
        response = await client.post(
            "/api/games/web%7Cmap%7Cbot/encounter-map/prepare", json={"confirm": True},
        )
        body = await response.json()

    assert response.status == 403
    assert body["error_code"] == "tactical_scene_forbidden"
    assert tactical_scene.scenes(api.instance) == {}


@pytest.mark.asyncio
async def test_a_terrain_with_no_map_is_reported_as_not_found() -> None:
    """404, because there is nothing here -- the caller degrades to theater."""

    api = _RouteApi(_instance(), _request("tundra"))

    async with TestClient(TestServer(_app(api))) as client:
        response = await client.post(
            "/api/games/web%7Cmap%7Cbot/encounter-map/prepare", json={"confirm": True},
        )
        body = await response.json()

    assert response.status == 404
    assert body["error_code"] == "tactical_map_not_found"
    assert tactical_scene.scenes(api.instance) == {}


@pytest.mark.asyncio
async def test_an_encounter_without_terrain_never_guesses_one() -> None:
    """A legacy save has no terrain; the map is skipped rather than invented."""

    api = _RouteApi(_instance(), _request(""))

    async with TestClient(TestServer(_app(api))) as client:
        response = await client.post(
            "/api/games/web%7Cmap%7Cbot/encounter-map/prepare", json={"confirm": True},
        )
        body = await response.json()

    assert response.status == 404
    assert body["error_code"] == "tactical_map_terrain_missing"
    assert tactical_scene.scenes(api.instance) == {}


@pytest.mark.asyncio
async def test_a_missing_pending_request_is_its_own_answer() -> None:
    api = _RouteApi(_instance(), None)

    async with TestClient(TestServer(_app(api))) as client:
        response = await client.post(
            "/api/games/web%7Cmap%7Cbot/encounter-map/prepare", json={"confirm": True},
        )
        body = await response.json()

    assert response.status == 404
    assert body["error_code"] == "tactical_map_no_pending_encounter"

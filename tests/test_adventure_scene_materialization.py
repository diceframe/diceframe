"""T05: controlled materialization and re-entry persistence for portable scenes."""

from __future__ import annotations

import json
from copy import deepcopy

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.adventures import AdventureResolver
from src.content_modules.adapters.foundry_scene import scene_entity
from src.engine.game_instance import GameInstance
from src.engine.modules import adventure_runtime_state, tactical_scene
from src.tactical_scene.projection import project_tactical_scene_gm
from src.webui.routes.tactical_scene import register_tactical_scene
from src.webui.services import adventure_runtime, tactical_scene_read
from src.webui.services.adventure_materialization import materialize_world_seed
from src.webui.services.portable_scene_import import materialize_adventure_scene
from src.webui.services.tactical_scene_ops import TacticalSceneOpDependencies

ADVENTURE_ID = "crypt_quest"
PACKAGE_ID = "crypt_quest"
WORLD_ID = "crypt_world"
PLAYER_UID = "p1"

PLAYER_TEXTURE = {
    "asset_id": "a" * 32,
    "digest": "a" * 32,
    "source_path": "avatars/" + "a" * 32,
    "mime": "image/webp",
}
NPC_PORTRAIT = {"kind": "upload", "asset_id": "b" * 32}


def _token(token_id: str, *, actor_ref=None, disposition: int = -1, hidden: bool = False, name: str = ""):
    return {
        "schema_version": 1,
        "kind": "token",
        "canonical_id": token_id,
        "actor_ref": actor_ref,
        "position": {"x": 50.0, "y": 60.0, "elevation": 0.0, "level": 0},
        "size": {"width": 1.0, "height": 1.0},
        "texture": None,
        "display": {"name": name} if name else {},
        "disposition": disposition,
        "hidden": hidden,
    }


def _crypt_template_document() -> dict:
    return {
        "schema_version": 1,
        "kind": "scene",
        "canonical_id": "template_crypt_canonical",
        "display_name": "墓穴大厅",
        "dimensions": {"width": 2000, "height": 1500},
        "grid": {"type": "square", "size": 100, "distance": 5},
        "placeables": {
            "tokens": {
                "tok_player": _token(
                    "tok_player",
                    actor_ref={"source_kind": "foundry", "source_id": "ns", "kind": "player", "id": PLAYER_UID},
                    disposition=1,
                ),
                "tok_unknown_player": _token(
                    "tok_unknown_player",
                    actor_ref={"source_kind": "foundry", "source_id": "ns", "kind": "player", "id": "p_ghost"},
                    disposition=1,
                ),
                "tok_enemy": _token(
                    "tok_enemy",
                    actor_ref={"source_kind": "foundry", "source_id": "ns", "kind": "actor", "id": "shadow"},
                ),
                "tok_named_only": _token(
                    "tok_named_only",
                    actor_ref={"source_kind": "foundry", "source_id": "ns", "kind": "actor", "id": "other_actor"},
                    name="影魔",
                ),
                "tok_hidden": _token("tok_hidden", hidden=True),
            },
            "walls": {
                "wall_secret": {
                    "schema_version": 1,
                    "kind": "wall",
                    "canonical_id": "wall_secret",
                    "endpoints": {"x0": 0, "y0": 0, "x1": 100, "y1": 0},
                    "door": 2,
                    "door_state": 0,
                },
                "wall_door": {
                    "schema_version": 1,
                    "kind": "wall",
                    "canonical_id": "wall_door",
                    "endpoints": {"x0": 0, "y0": 100, "x1": 100, "y1": 100},
                    "door": 1,
                    "door_state": 0,
                },
            },
        },
    }


def _outer_template_document() -> dict:
    return {
        "schema_version": 1,
        "kind": "scene",
        "canonical_id": "template_outer_canonical",
        "display_name": "城外废墟",
        "placeables": {"tokens": {"tok_outer": _token("tok_outer")}},
    }


def _broken_template_document() -> dict:
    return {
        "schema_version": 1,
        "kind": "scene",
        "canonical_id": "template_broken_canonical",
        "placeables": {
            "tokens": {
                "tok_bad": {
                    "schema_version": 1,
                    "kind": "token",
                    "canonical_id": "bad token id with spaces!",
                    "position": {"x": 10, "y": 20},
                }
            }
        },
    }


def _graph() -> dict:
    return {
        "id": PACKAGE_ID,
        "format": "diceframe:adventure-graph-v2",
        "chapters": [{"id": "ch1", "name": "第一章"}],
        "start_node_ids": ["gate"],
        "nodes": [
            {
                "id": "gate", "type": "scene", "chapter_id": "ch1",
                "scene_ref": "scene:crypt_map",
                "transitions": [
                    {"to": "vault"},
                    {"to": "side_prose"},
                    {
                        "to": "timed_node",
                        "conditions": [
                            {"type": "world.fact_equals", "key": "time.unlocked", "value": True}
                        ],
                    },
                ],
                "on_complete": [
                    {"type": "world_op", "op": {"op": "set_fact", "key": "gate.open", "value": True}}
                ],
            },
            {
                "id": "vault", "type": "scene", "chapter_id": "ch1",
                "scene_ref": "scene:crypt_map",
                "transitions": [{"to": "doomed"}],
                "on_complete": [],
            },
            {
                "id": "side_prose", "type": "scene", "chapter_id": "ch1",
                "scene_ref": "scene:prose_room",
                "transitions": [], "on_complete": [],
            },
            {
                "id": "timed_node", "type": "scene", "chapter_id": "ch1",
                "scene_ref": "scene:outer_ruins",
                "transitions": [], "on_complete": [],
            },
            {
                "id": "doomed", "type": "scene", "chapter_id": "ch1",
                "scene_ref": "scene:broken_map",
                "transitions": [], "on_complete": [],
            },
        ],
        "objectives": [], "milestones": [],
    }


def _install_package(tmp_path):
    from src.adventures.bundle import AdventureBundleLoader

    root = tmp_path / "adventures"
    package = root / PACKAGE_ID
    scene_docs = {
        "crypt_map": scene_entity(
            _crypt_template_document(), entity_id="crypt_map",
            source_ref="diceframe-test:crypt-quest", name="墓穴模板",
        ),
        "outer_ruins": scene_entity(
            _outer_template_document(), entity_id="outer_ruins",
            source_ref="diceframe-test:crypt-quest", name="废墟模板",
        ),
        "broken_map": scene_entity(
            _broken_template_document(), entity_id="broken_map",
            source_ref="diceframe-test:crypt-quest", name="损坏模板",
        ),
        "prose_room": {
            "schema_version": 1, "kind": "scene", "id": "prose_room",
            "source_ref": "diceframe-test:crypt-quest", "automation_level": "reference",
            "name": "纯叙事房间", "description": "没有地图的战斗外场景。",
        },
    }
    files: dict[str, dict] = {
        "manifest.json": {
            "schema_version": 1, "adventure_id": ADVENTURE_ID, "version": "1.0.0",
            "format": "diceframe:adventure-graph-v2", "world_policy": "portable",
            "recommended_world_id": WORLD_ID,
            "required_runtime": {"id": "core:dnd2024", "minimum_version": 1},
            "default_locale": "zh-CN", "supported_locales": ["zh-CN"],
            "reference_policy": "adventure-local",
        },
        "adventure.json": {
            "schema_version": 1, "kind": "adventure", "id": PACKAGE_ID,
            "source_ref": "diceframe-test:crypt-quest", "recommended_world_id": WORLD_ID,
            "automation_level": "guided", **_graph(),
        },
        "locales/zh-CN/adventure.json": {
            "locale_schema_version": 1, "locale": "zh-CN",
            "target": {"kind": "adventure", "id": PACKAGE_ID},
            "fields": {"name": "墓穴冒险", "summary": "T05 测试"},
        },
    }
    for entity_id, entity in scene_docs.items():
        files[f"content/scene/{entity_id}.json"] = entity
    for rel, data in files.items():
        target = package / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    loader = AdventureBundleLoader(root)
    return loader, loader.load(PACKAGE_ID, "zh-CN")


def _resolution(bundle):
    from src.adventures.resolver import AdventureResolution

    return AdventureResolution(bundle, "plugin", "crypt-pack")


def _deps(resolution) -> adventure_runtime.AdventureRuntimeDependencies:
    return adventure_runtime.AdventureRuntimeDependencies(
        resolve_binding=lambda _instance: resolution,
        materialize_world_seed=materialize_world_seed,
    )


def _instance(resolution) -> GameInstance:
    instance = GameInstance(
        game_key=("web", "crypt-game", "bot"), world_id=WORLD_ID,
        rule_id="dnd2024_srd", language="zh-CN", gm_uid="gm",
        players={},
    )
    instance.players[PLAYER_UID] = {
        "character_sheet": {
            "portrait": {"kind": "upload", "asset_id": "a" * 32}
        }
    }
    instance.npcs["npc_shadow_1"] = {
        "id": "shadow", "name": "影魔", "portrait": NPC_PORTRAIT,
    }
    binding = resolution.bundle.binding(WORLD_ID)
    assert instance.bind_adventure(binding) is True
    return instance


def _seed_camp_scene(instance: GameInstance) -> None:
    tactical_scene.apply_op(
        instance,
        {
            "kind": "tactical_scene_create",
            "scene": {
                "schema_version": 1, "kind": "scene",
                "canonical_id": "camp_map", "display_name": "营地",
            },
        },
        expected_revision=tactical_scene.revision(instance),
    )


def _only_scene_id(instance: GameInstance, template_entity_id: str) -> str:
    from src.adventures.scene_templates import stable_portable_scene_id

    return stable_portable_scene_id("plugin:crypt-pack", template_entity_id)


# ---- runtime node-triggered materialization --------------------------------


def test_first_entry_materializes_and_binds_exact_ids_without_spawning(tmp_path) -> None:
    _loader, bundle = _install_package(tmp_path)
    resolution = _resolution(bundle)
    deps = _deps(resolution)
    instance = _instance(resolution)
    _seed_camp_scene(instance)
    tactical_scene.apply_op(
        instance, {"kind": "tactical_scene_set_active", "scene_id": "camp_map"},
        expected_revision=tactical_scene.revision(instance),
    )
    npcs_before = deepcopy(instance.npcs)
    npc_count_before = len(instance.npcs)

    result = adventure_runtime.initialize_adventure_run(deps, instance)
    assert result["initialized"] is True

    scene_id = _only_scene_id(instance, "crypt_map")
    scenes = tactical_scene.scenes(instance)
    assert scene_id in scenes
    # Only the start node was active at init; camp + crypt exist, nothing else.
    assert set(scenes) == {"camp_map", scene_id}
    # Start-node materialization never steals the GM/table current map.
    assert tactical_scene.active_scene_ref(instance) == "camp_map"

    doc = scenes[scene_id]
    tokens = doc["placeables"]["tokens"]
    player_ref = tokens["tok_player"]["actor_ref"]
    assert player_ref["kind"] == "player" and player_ref["id"] == PLAYER_UID
    assert tokens["tok_player"]["texture"] == PLAYER_TEXTURE
    # Unknown player uid is never guessed.
    assert tokens["tok_unknown_player"]["actor_ref"]["id"] == "p_ghost"
    # NPC matched by exact declared id -> bound to the npcs dict key.
    npc_ref = tokens["tok_enemy"]["actor_ref"]
    assert npc_ref["kind"] == "npc" and npc_ref["id"] == "npc_shadow_1"
    assert tokens["tok_enemy"]["texture"]["asset_id"] == "b" * 32
    # Same display name as an NPC, different actor_ref id -> not bound by name.
    assert tokens["tok_named_only"]["actor_ref"]["id"] == "other_actor"
    # Template geometry preserved.
    assert doc["dimensions"]["width"] == 2000
    assert tokens["tok_hidden"]["hidden"] is True
    # No monsters spawned, no instance NPC state rewritten, no rewards queued.
    assert instance.npcs == npcs_before
    assert len(instance.npcs) == npc_count_before
    # Slot is JSON-persistable (round-trip survives save encoding).
    round_tripped = json.loads(json.dumps(tactical_scene.slot(instance), ensure_ascii=False))
    assert round_tripped["scenes"][scene_id]["canonical_id"] == scene_id


def test_reentry_and_shared_template_preserve_gm_edits_and_doors(tmp_path) -> None:
    _loader, bundle = _install_package(tmp_path)
    resolution = _resolution(bundle)
    deps = _deps(resolution)
    instance = _instance(resolution)
    adventure_runtime.initialize_adventure_run(deps, instance)
    scene_id = _only_scene_id(instance, "crypt_map")

    # GM edits the map instance: move token, open normal door, rename scene, add token.
    tactical_scene.apply_op(
        instance,
        {
            "kind": "tactical_scene_placeable_update", "scene_id": scene_id,
            "collection": "tokens", "placeable_id": "tok_player",
            "placeable": {
                **tactical_scene.scenes(instance)[scene_id]["placeables"]["tokens"]["tok_player"],
                "position": {"x": 777, "y": 888},
            },
        },
        expected_revision=tactical_scene.revision(instance),
    )
    tactical_scene.apply_op(
        instance,
        {
            "kind": "tactical_scene_placeable_update", "scene_id": scene_id,
            "collection": "walls", "placeable_id": "wall_door",
            "placeable": {
                **tactical_scene.scenes(instance)[scene_id]["placeables"]["walls"]["wall_door"],
                "door_state": 1,
            },
        },
        expected_revision=tactical_scene.revision(instance),
    )
    # GM also switches the table to another scene (leaving the map).
    _seed_camp_scene(instance)
    tactical_scene.apply_op(
        instance, {"kind": "tactical_scene_set_active", "scene_id": "camp_map"},
        expected_revision=tactical_scene.revision(instance),
    )
    edited_snapshot = deepcopy(tactical_scene.scenes(instance)[scene_id])

    # Completing gate activates vault (same scene_ref) and side_prose (prose-only).
    completed = adventure_runtime.complete_adventure_node(deps, instance, "gate")
    assert set(completed["activated_nodes"]) == {"vault", "side_prose"}

    # Same shared instance reused, zero overwrite of GM edits, no duplicate map.
    assert len(tactical_scene.scenes(instance)) == 2
    assert tactical_scene.scenes(instance)[scene_id] == edited_snapshot
    assert tactical_scene.active_scene_ref(instance) == "camp_map"

    # Player re-opens the old map by id without touching global active scene.
    from src.engine.participant_view import Viewer

    seat = Viewer("seat", PLAYER_UID)
    read_deps = tactical_scene_read.TacticalSceneReadDependencies(get_instance=lambda _k: instance)
    read = tactical_scene_read.tactical_scene_read(read_deps, "crypt-game", seat, scene_id)
    assert read["ok"] is True
    assert read["active_scene_ref"] == "camp_map"
    # And returning the table to that scene keeps its state.
    tactical_scene.apply_op(
        instance, {"kind": "tactical_scene_set_active", "scene_id": scene_id},
        expected_revision=tactical_scene.revision(instance),
    )
    assert tactical_scene.active_scene_ref(instance) == scene_id
    assert tactical_scene.scenes(instance)[scene_id]["placeables"]["tokens"]["tok_player"]["position"]["x"] == 777
    assert tactical_scene.scenes(instance)[scene_id]["placeables"]["walls"]["wall_door"]["door_state"] == 1


def test_time_gate_activation_materializes_without_switching_active_map(tmp_path) -> None:
    _loader, bundle = _install_package(tmp_path)
    resolution = _resolution(bundle)
    deps = _deps(resolution)
    instance = _instance(resolution)
    adventure_runtime.initialize_adventure_run(deps, instance)
    _seed_camp_scene(instance)
    tactical_scene.apply_op(
        instance, {"kind": "tactical_scene_set_active", "scene_id": "camp_map"},
        expected_revision=tactical_scene.revision(instance),
    )
    adventure_runtime.complete_adventure_node(deps, instance, "gate")
    # gate.open set, time.unlocked still False -> timed_node not yet active.
    assert "timed_node" not in adventure_runtime_state.progress(instance)["active_nodes"]

    from src.engine.world_state import apply_world_ops

    apply_world_ops(instance, [{"op": "set_fact", "key": "time.unlocked", "value": True}])
    advanced = adventure_runtime.advance_adventure_world(deps, instance)
    assert advanced["activated_nodes"] == ["timed_node"]
    outer_id = _only_scene_id(instance, "outer_ruins")
    assert outer_id in tactical_scene.scenes(instance)
    assert tactical_scene.active_scene_ref(instance) == "camp_map"


def test_corrupt_portable_template_fails_closed_and_rolls_back_everything(tmp_path) -> None:
    _loader, bundle = _install_package(tmp_path)
    resolution = _resolution(bundle)
    deps = _deps(resolution)
    instance = _instance(resolution)
    adventure_runtime.initialize_adventure_run(deps, instance)
    _seed_camp_scene(instance)
    tactical_scene.apply_op(
        instance, {"kind": "tactical_scene_set_active", "scene_id": "camp_map"},
        expected_revision=tactical_scene.revision(instance),
    )
    adventure_runtime.complete_adventure_node(deps, instance, "gate")

    progress_before = deepcopy(adventure_runtime_state.progress(instance))
    scenes_before = deepcopy(tactical_scene.scenes(instance))
    active_before = tactical_scene.active_scene_ref(instance)
    slot_rev_before = tactical_scene.revision(instance)

    with pytest.raises(ValueError):
        adventure_runtime.complete_adventure_node(deps, instance, "vault")

    assert adventure_runtime_state.progress(instance) == progress_before
    assert tactical_scene.scenes(instance) == scenes_before
    assert tactical_scene.active_scene_ref(instance) == active_before
    assert tactical_scene.revision(instance) == slot_rev_before


def test_hidden_tokens_and_secret_doors_stay_private_on_old_map_reads(tmp_path) -> None:
    from src.engine.participant_view import Viewer

    _loader, bundle = _install_package(tmp_path)
    resolution = _resolution(bundle)
    deps = _deps(resolution)
    instance = _instance(resolution)
    adventure_runtime.initialize_adventure_run(deps, instance)
    _seed_camp_scene(instance)
    tactical_scene.apply_op(
        instance, {"kind": "tactical_scene_set_active", "scene_id": "camp_map"},
        expected_revision=tactical_scene.revision(instance),
    )
    scene_id = _only_scene_id(instance, "crypt_map")
    gm_doc = project_tactical_scene_gm(tactical_scene.scenes(instance)[scene_id])
    assert "tok_hidden" in gm_doc["placeables"]["tokens"]
    assert gm_doc["placeables"]["walls"]["wall_secret"]["door"] == 2

    read_deps = tactical_scene_read.TacticalSceneReadDependencies(get_instance=lambda _k: instance)
    seat = Viewer("seat", PLAYER_UID)
    read = tactical_scene_read.tactical_scene_read(read_deps, "crypt-game", seat, scene_id)
    assert read["ok"] is True
    seat_scene = read["scene"]
    assert "tok_hidden" not in seat_scene["placeables"]["tokens"]
    secret_wall = seat_scene["placeables"]["walls"]["wall_secret"]
    assert secret_wall["door"] == 0 and secret_wall["door_state"] == 0
    # Reading the old map by id never activates it globally.
    assert read["active_scene_ref"] == "camp_map"
    assert tactical_scene.active_scene_ref(instance) == "camp_map"


# ---- GM explicit HTTP entry + seat permissions -----------------------------


@web.middleware
async def _identity(request: web.Request, handler):
    request["user_id"] = request.headers.get("X-Test-User", "")
    request["owner_authenticated"] = False
    request["player_preview"] = False
    return await handler(request)


class _Api:
    def __init__(self, instance, resolution) -> None:
        self.instance = instance
        self.resolution = resolution
        self.saves = 0

    def get_game_instance(self, game_key: str):
        return self.instance if self.instance is not None else None

    async def save_game_instance(self, instance) -> None:
        self.saves += 1

    async def tactical_scene_materialize(
        self, game_key, viewer, *, scene_ref, activate=True, broadcast=None,
    ):
        return await materialize_adventure_scene(
            TacticalSceneOpDependencies(
                get_instance=self.get_game_instance, save_instance=self.save_game_instance,
            ),
            lambda _inst: self.resolution,
            game_key, viewer, scene_ref=scene_ref, activate=activate, broadcast=broadcast,
        )

    def tactical_scene_read(self, game_key, viewer, scene_id=None):
        return tactical_scene_read.tactical_scene_read(
            tactical_scene_read.TacticalSceneReadDependencies(get_instance=self.get_game_instance),
            game_key, viewer, scene_id,
        )


@pytest.mark.asyncio
async def test_http_gm_materialize_activate_permissions_and_idempotency(tmp_path) -> None:
    _loader, bundle = _install_package(tmp_path)
    resolution = _resolution(bundle)
    instance = _instance(resolution)
    api = _Api(instance, resolution)

    app = web.Application(middlewares=[_identity])
    app["api"] = api
    register_tactical_scene(app)
    http_path = "/api/games/crypt-game/tactical-scenes/materialize"
    gm = {"X-Test-User": "gm"}
    seat = {"X-Test-User": PLAYER_UID}

    async with TestClient(TestServer(app)) as client:
        denied = await client.post(http_path, json={"scene_ref": "scene:crypt_map"}, headers=seat)
        denied_body = await denied.json()
        assert denied.status == 403
        assert denied_body["error_code"] == "tactical_scene_forbidden"
        assert tactical_scene.scenes(instance) == {}

        first = await client.post(
            http_path, json={"scene_ref": "scene:crypt_map", "activate": True}, headers=gm,
        )
        first_body = await first.json()
        assert first.status == 200
        assert first_body["created"] is True and first_body["activated"] is True
        scene_id = first_body["scene_id"]
        assert api.saves == 1
        assert tactical_scene.active_scene_ref(instance) == scene_id

        # Idempotent re-call: same scene_id, no duplicate creation, no extra save.
        second = await client.post(
            http_path, json={"scene_ref": "scene:crypt_map", "activate": True}, headers=gm,
        )
        second_body = await second.json()
        assert second.status == 200
        assert second_body["created"] is False and second_body["scene_id"] == scene_id
        assert api.saves == 1

        # Unknown / non-portable / malformed refs fail cleanly without writing.
        missing = await client.post(http_path, json={"scene_ref": "scene:nope"}, headers=gm)
        assert missing.status == 404
        prose = await client.post(http_path, json={"scene_ref": "scene:prose_room"}, headers=gm)
        assert prose.status == 404
        malformed = await client.post(http_path, json={"scene_ref": "not-a-ref"}, headers=gm)
        assert malformed.status == 422
        assert len(tactical_scene.scenes(instance)) == 1

        # Materialize a second map without activating it; seat reads it by id
        # over real HTTP while active_scene_ref stays on the first map.
        outer = await client.post(
            http_path,
            json={"scene_ref": "scene:outer_ruins", "activate": False},
            headers=gm,
        )
        outer_body = await outer.json()
        assert outer.status == 200 and outer_body["activated"] is False
        outer_id = outer_body["scene_id"]
        assert tactical_scene.active_scene_ref(instance) == scene_id

        read_resp = await client.get(
            f"/api/games/crypt-game/tactical-scenes/{outer_id}", headers=seat,
        )
        read_body = await read_resp.json()
        assert read_resp.status == 200 and read_body["ok"] is True
        assert read_body["active_scene_ref"] == scene_id
        assert tactical_scene.active_scene_ref(instance) == scene_id



def test_deleted_template_token_does_not_respawn_on_reentry(tmp_path) -> None:
    _loader, bundle = _install_package(tmp_path)
    resolution = _resolution(bundle)
    deps = _deps(resolution)
    instance = _instance(resolution)
    adventure_runtime.initialize_adventure_run(deps, instance)
    scene_id = _only_scene_id(instance, "crypt_map")

    # GM removes a token from the map instance (e.g. cleaned-up decoration).
    tactical_scene.apply_op(
        instance,
        {
            "kind": "tactical_scene_placeable_delete", "scene_id": scene_id,
            "collection": "tokens", "placeable_id": "tok_named_only",
        },
        expected_revision=tactical_scene.revision(instance),
    )
    # Explicit GM materialize re-entry and another node's activation both reuse it.
    result = adventure_runtime.complete_adventure_node(deps, instance, "gate")
    assert "vault" in result["activated_nodes"]
    tokens = tactical_scene.scenes(instance)[scene_id]["placeables"]["tokens"]
    assert "tok_named_only" not in tokens
    assert tactical_scene.active_scene_ref(instance) is None


@pytest.mark.asyncio
async def test_command_save_failure_restores_new_scene_slot(tmp_path) -> None:
    from src.webui.services import adventure_commands

    _loader, bundle = _install_package(tmp_path)
    resolution = _resolution(bundle)
    deps = _deps(resolution)
    instance = _instance(resolution)
    adventure_runtime.initialize_adventure_run(deps, instance)
    # Unlock timed_node before completing gate so gate's completion activates a
    # node whose outer_ruins map has not been materialized yet.
    from src.engine.world_state import apply_world_ops

    apply_world_ops(instance, [{"op": "set_fact", "key": "time.unlocked", "value": True}])
    progress_before = deepcopy(adventure_runtime_state.progress(instance))
    scenes_before = deepcopy(tactical_scene.scenes(instance))
    outer_id = _only_scene_id(instance, "outer_ruins")
    assert outer_id not in scenes_before

    async def failing_save(_instance):
        raise RuntimeError("disk full")

    callback_deps = adventure_commands.AdventureCommandDependencies(
        save=failing_save,
        complete=lambda inst, node_id, *a, **kw: adventure_runtime.complete_adventure_node(
            deps, inst, node_id,
        ),
        request_choice=None,
        admission=lambda: None,
        binding=lambda: _async_none(),
        get_instance=lambda _k: instance,
    )
    # execute calls binding via await deps.binding()
    outcome = await adventure_commands.execute(
        callback_deps, instance,
        {"type": "adventure.node.complete", "node_id": "gate"},
        "gm", is_gm=True,
    )
    assert outcome["ok"] is False
    assert adventure_runtime_state.progress(instance) == progress_before
    assert tactical_scene.scenes(instance) == scenes_before


async def _async_none():
    return None

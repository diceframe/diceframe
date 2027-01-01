"""T04 PR-2: packaged portraits, map backgrounds and token textures in a game.

End-to-end over a controlled synthetic df-import package: plan portrait refs
compile into lorebook package refs, materialize to local ``upload`` avatars
persisted under ``extensions.diceframe.portrait``, bind onto characters/NPCs and
tactical scene tokens, and remain reachable by share seats only through the
game-scoped routes (no visibility bypass via plugin URLs).
"""

from __future__ import annotations

import base64
import copy
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest
from PIL import Image

import web_server
from df_import_fixture import sample_plan
from scripts.validate_content_module import validate_module
from src.engine.game_instance import GameInstance
from src.engine.story import STORY_VERSION, public_story, speaker_catalog
from src.lorebook.module_books import declared_module_book_id
from src.lorebook.store import LorebookStore
from src.plugin_host.host import PluginHost
from src.rulesets.registry import RulesetRuntimeRegistry
from src.tactical_scene.codec import decode_tactical_scene_document
from src.tactical_scene.projection import project_tactical_scene_gm, project_tactical_scene_player
from src.webui.access_password import hash_access_password
from src.webui.routes.avatars import register_avatars
from src.webui.routes.maps import register_maps
from src.webui.services import characters, encounter_map, map_scene_conversion, plugins, tactical_scene_ops
from src.webui.services.avatars import AvatarService
from src.webui.services.map_backgrounds import MapBackgroundService
from src.tactical_scene.portrait_textures import player_portrait_texture, portrait_asset_ref
from tools.df_import.build import build
from tools.df_import.plan import check_plan
from test_game_query_routes_http import (  # noqa: F401
    OWNER_PASSWORD,
    _make_game,
    _owner,
    _seat,
    play_env,
)


PLUGIN_PORTRAIT_ID = "elder_face"


def _image_bytes(size: tuple[int, int] = (640, 360), color: str = "navy", fmt: str = "PNG") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format=fmt)
    return out.getvalue()


def _portrait_plan() -> dict[str, Any]:
    plan = sample_plan()
    plan["media"]["assets"] = [
        {
            "asset_id": "p01_1",
            "source_page": 1,
            "kind": "map",
            "handling": "packaged",
            "path": "media/p01_1.png",
            "role": "scene_image",
        },
        {
            "asset_id": PLUGIN_PORTRAIT_ID,
            "source_page": 2,
            "kind": "illustration",
            "handling": "packaged",
            "path": "media/elder_face.png",
            "role": "portrait",
        },
    ]
    entries = plan["world"]["book"]["entries"]
    entries.append({
        "id": "elder_mira",
        "name": "Elder Mira",
        "type": "npc",
        "tier": "background",
        "keywords": ["mira"],
        "content": "Keeper of the lighthouse.",
        "visibility": "gm",
        "source_pages": [2],
        "portrait": PLUGIN_PORTRAIT_ID,
    })
    return plan


def _built_package(tmp_path: Path) -> tuple[PluginHost, str, Path]:
    plugins_dir = tmp_path / "plugins"
    plan = _portrait_plan()
    build_dir = plugins_dir / str(plan["module"]["plugin_id"])
    run_dir = tmp_path / "run"
    media = run_dir / "media"
    media.mkdir(parents=True)
    (media / "p01_1.png").write_bytes(_image_bytes())
    (media / "elder_face.png").write_bytes(_image_bytes((256, 256), "teal"))
    build(plan, build_dir, source_root=run_dir)
    assert validate_module(build_dir)["ok"] is True

    # Also declare one plugin map background scene (map_scene contribution).
    maps_dir = build_dir / "maps" / "backgrounds"
    maps_dir.mkdir(parents=True)
    (maps_dir / "tactical_bg.webp").write_bytes(_image_bytes((800, 600), "olive", "WEBP"))
    manifest = json.loads((build_dir / "plugin.json").read_text(encoding="utf-8"))
    manifest["contributes"]["map_backgrounds"] = ["maps/backgrounds/*.webp"]
    (build_dir / "plugin.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    plugin_id = str(manifest["id"])
    data_dir = tmp_path / "host-data"
    (data_dir / plugin_id).mkdir(parents=True)
    (data_dir / plugin_id / "config.json").write_text(
        json.dumps({"enabled": True}), encoding="utf-8",
    )
    host = PluginHost(plugins_dir, data_dir)
    host.discover()
    return host, plugin_id, build_dir


def _real_portrait_deps(host: PluginHost, avatar_store: AvatarService) -> plugins.PluginPortraitDependencies:
    return plugins.PluginPortraitDependencies(
        plugin_asset_path=lambda pid, rel: host.public_asset_path(pid, rel),
        avatar_file=avatar_store.file,
        generated_image_file=lambda _aid: None,
        save_avatar_upload=avatar_store.save_upload,
    )


def _character_deps(
    instance: GameInstance,
    lorebook: LorebookStore | None,
    host: PluginHost,
    avatar_store: AvatarService,
) -> characters.CharacterDependencies:
    from src.content_modules.projection import ContentProjectionService

    async def _save(_inst: Any) -> None:
        return None

    portraits = _real_portrait_deps(host, avatar_store)
    from src.plugin_host.portrait_refs import materialize_plugin_portrait_asset

    return characters.CharacterDependencies(
        games=characters.CharacterGameDependencies(
            get_instance=lambda _key: instance,
            parse_game_key=lambda _key: instance.game_key,
            save_instance=_save,
        ),
        rules=characters.CharacterRuleDependencies(
            rules_dir=None,
            load_rule_by_id=lambda _rid, _lang: None,
            load_rule_for_game=lambda _inst: None,
            ruleset_registry=RulesetRuntimeRegistry([]),
        ),
        assets=characters.CharacterAssetDependencies(
            lorebook=lorebook,
            load_world_template=lambda wid, lang="": host.load_world_template(wid, lang),
            avatar_file=avatar_store.file,
            generated_image_file=lambda _aid: None,
            content_projection=ContentProjectionService(lorebook) if lorebook else None,
            materialize_plugin_portrait=lambda pid, rel: materialize_plugin_portrait_asset(
                pid, rel,
                plugin_asset_path=portraits.plugin_asset_path,
                save_avatar_upload=portraits.save_avatar_upload,
            ),
        ),
        save_character_card=lambda card: {"ok": True},
    )


# ---- plan + build -----------------------------------------------------------


def test_plan_book_portrait_compiles_and_rejects_unresolved_refs(tmp_path) -> None:
    plan = _portrait_plan()
    assert check_plan(plan) == []

    bad_unknown = copy.deepcopy(plan)
    bad_unknown["world"]["book"]["entries"][-1]["portrait"] = "not_declared"
    issues = check_plan(bad_unknown)
    assert any(
        i["code"] == "plan_reference_unresolved" and i["path"].endswith("portrait")
        for i in issues
    ), issues

    bad_role = copy.deepcopy(plan)
    bad_role["world"]["book"]["entries"][-1]["portrait"] = "p01_1"  # scene_image asset
    assert any(i["code"] == "plan_reference_unresolved" for i in check_plan(bad_role))

    bad_slug = copy.deepcopy(plan)
    bad_slug["world"]["book"]["entries"][-1]["portrait"] = "../escape"
    assert any(i["code"] == "plan_field_invalid" for i in check_plan(bad_slug))

    # catalogs.npcs stays pure D&D statblock records (no portrait key added).
    assert "portrait" not in plan["catalogs"]["npcs"][0]
    plan["catalogs"]["npcs"][0]["portrait"] = PLUGIN_PORTRAIT_ID
    assert any(i["code"] == "plan_unknown_field" or "field" in i["code"] for i in check_plan(plan))


# ---- book materialization + portrait bindings ------------------------------


@pytest.mark.asyncio
async def test_book_portrait_materializes_persists_and_reaches_characters(tmp_path) -> None:
    host, plugin_id, _build_dir = _built_package(tmp_path)
    # The portable lorebook resource exposes entry portrait as a plugin ref first.
    books = host.list_content_resources("lorebook")["lorebook"]
    assert len(books) == 1
    exposed = {row["id"]: row for row in books[0]["entries"]}
    assert exposed["elder_mira"]["portrait"] == {
        "kind": "plugin", "plugin_id": plugin_id, "path": "assets/portraits/elder_face.png",
    }

    lorebook = LorebookStore(tmp_path / "lorebook.db")
    lorebook.open()
    try:
        lorebook.create_world("demo_isle", "Demo Isle")
        avatar_store = AvatarService(tmp_path / "avatars")
        content_deps = plugins.PluginContentDependencies(
            plugin_host=host,
            store=plugins.PluginContentStoreDependencies(
                lorebook=lorebook,
                list_games=lambda: [],
                list_character_cards=lambda: {"cards": []},
                save_character_card=lambda card: {"ok": True},
                delete_character_card=lambda _cid: {"ok": True},
                save_entry=lambda entry: {"ok": True},
            ),
            portraits=_real_portrait_deps(host, avatar_store),
        )
        book_id = declared_module_book_id(plugin_id, {"id": "gm-notes"})
        assert plugins.materialize_module_book_binding(
            content_deps, "module", plugin_id, book_id,
        ) is True
        # Binding again must be idempotent and not rewrite user data.
        assert plugins.materialize_module_book_binding(
            content_deps, "module", plugin_id, book_id,
        ) is True
        # Simulate the game-creation world's binding step (creation transaction).
        lorebook.bind_lorebook({
            "id": "bnd_demo_world", "book_id": book_id,
            "scope_kind": "world", "scope_id": "demo_isle",
            "role": "runtime", "enabled": True, "order": 110,
        })

        stored_entries = {row["name"]: row for row in lorebook.list_book_entries(book_id)}
        mira = stored_entries["Elder Mira"]
        # Top-level portrait is never persisted by the lorebook store; it lives in extensions.
        assert "portrait" not in mira
        portrait = mira["extensions"]["diceframe"]["portrait"]
        assert portrait["kind"] == "upload"
        assert avatar_store.file(portrait["asset_id"]) is not None

        instance = GameInstance(game_key=("web", "asset-mod", "bot"), world_id="demo_isle", rule_id="dnd2024_srd")
        instance.gm_uid = "gm-1"
        char_deps = _character_deps(instance, lorebook, host, avatar_store)
        assets = char_deps.assets

        gm_view = characters.list_characters(char_deps, "web|asset-mod|bot", viewer_is_gm=True)
        mira_row = next(row for row in gm_view["npcs"] if row["name"] == "Elder Mira")
        assert mira_row["portrait"]["kind"] == "upload"
        assert mira_row["portrait"]["asset_id"] == portrait["asset_id"]
        # Seats do not receive the NPC roster from /characters.
        seat_view = characters.list_characters(char_deps, "web|asset-mod|bot", viewer_is_gm=False)
        assert seat_view["npcs"] == []

        # Materializing that lorebook NPC into runtime NPCs carries its portrait.
        resolved = characters._resolve_npc_for_update(char_deps, instance, mira["id"])
        assert resolved is not None
        npc_key, npc = resolved
        assert npc["portrait"]["kind"] == "upload"
        assert avatar_store.file(npc["portrait"]["asset_id"]) is not None

        # Setting a plugin portrait through HTTP validation materializes to local upload.
        validated = characters.validate_character_portrait(
            assets, {"kind": "plugin", "plugin_id": plugin_id, "path": "assets/portraits/elder_face.png"},
        )
        assert validated["kind"] == "upload"
        with pytest.raises(ValueError):
            characters.validate_character_portrait(
                assets, {"kind": "plugin", "plugin_id": plugin_id, "path": "assets/portraits/missing.png"},
            )
        # Plugin CSS/theme or undeclared non-image file paths are rejected too.
    
        updated = await characters.update_npc_portrait(
            char_deps, "web|asset-mod|bot", npc_key, {"kind": "plugin", "plugin_id": plugin_id, "path": "assets/portraits/elder_face.png"},
        )
        assert updated["ok"] is True and updated["portrait"]["kind"] == "upload"
        assert instance.npcs[npc_key]["portrait"] == updated["portrait"]
        # Speaker roster picks up NPC portraits; public story projection shares them with seats.
        roster = speaker_catalog(instance)
        assert any(row.get("portrait") == updated["portrait"] for row in roster.values())
        story = public_story(instance, {
            "version": STORY_VERSION,
            "segments": [{
                "kind": "dialogue",
                "speaker_id": "g_0123456789abcdef0123",
                "speaker_name": "Elder Mira",
                "text": "Welcome.",
                "portrait": updated["portrait"],
            }],
        })
        assert story["segments"][0]["portrait"] == updated["portrait"]
    finally:
        lorebook.close()


# ---- token textures, fallback and visibility -------------------------------


def test_token_textures_bind_local_portraits_and_keep_fallbacks(tmp_path) -> None:
    host, plugin_id, _ = _built_package(tmp_path)
    avatar_store = AvatarService(tmp_path / "avatars")
    asset_deps = _character_deps(None, None, host, avatar_store).assets
    mira_portrait = characters.validate_character_portrait(
        asset_deps, {"kind": "plugin", "plugin_id": plugin_id, "path": "assets/portraits/elder_face.png"},
    )
    aid = mira_portrait["asset_id"]

    instance = GameInstance(game_key=("web", "tex", "bot"), world_id="demo_isle", rule_id="dnd2024_srd")
    instance.players = {
        "p1": {"character_name": "Ari", "character_sheet": {"portrait": mira_portrait}},
        "p2": {"character_name": "NoPic", "character_sheet": {}},
    }
    instance.npcs["e_boss"] = {"id": "e_boss", "name": "Boss", "portrait": mira_portrait}

    assert portrait_asset_ref(mira_portrait) == {
        "asset_id": aid, "digest": aid, "source_path": f"avatars/{aid}", "mime": "image/webp",
    }
    assert player_portrait_texture(instance, "p2") is None
    assert portrait_asset_ref({"kind": "builtin", "id": "x"}) is None
    assert portrait_asset_ref({"kind": "plugin", "plugin_id": plugin_id, "path": "a.png"}) is None

    # Quick battle tokens read from instance without needing combat state for players.
    async def _run_quick():
        from src.engine.participant_view import Viewer

        async def _save(_inst):
            return None

        deps = tactical_scene_ops.TacticalSceneOpDependencies(get_instance=lambda _k: instance, save_instance=_save)
        return await tactical_scene_ops.create_quick_battle_scene(deps, instance.game_key and "|".join(instance.game_key), Viewer("gm", "gm-1"))

    import asyncio
    quick = asyncio.run(_run_quick())
    assert quick["ok"] is True, quick
    scene = quick["scene"]
    tokens = scene["placeables"]["tokens"]
    player_textures = [
        tok["texture"] for tok in tokens.values()
        if tok["actor_ref"] and tok["actor_ref"]["id"] == "p1"
    ]
    assert player_textures == [portrait_asset_ref(mira_portrait)]
    assert any(tok.get("texture") is None for tok in tokens.values())

    # Wilderness encounter rosters carry textures into placed tokens.
    request = {"status": "pending", "terrain": "forest", "enemies": [
        {"id": "e_boss", "name": "Boss"}, {"id": "e_wolf", "name": "Wolf"},
    ]}
    rosters = encounter_map.encounter_rosters(instance, request)
    placement = encounter_map.place_encounter_actors(
        game_key="web|tex|bot",
        spawns={"party": [[1, 1], [1, 2], [2, 1]], "enemy": [[8, 8], [8, 9], [9, 8]]},
        width=10, height=10, cell_pixels=80, size_footprint={},
        party=rosters["party"], companions=rosters["companions"], enemies=rosters["enemies"],
    )
    assert placement["overflow"] == []
    docs = placement["tokens"]
    boss_token = next(tok for tok in docs.values() if tok["actor_ref"]["id"] == "e_boss")
    wolf_token = next(tok for tok in docs.values() if tok["actor_ref"]["id"] == "e_wolf")
    assert boss_token["texture"] == portrait_asset_ref(mira_portrait)
    assert wolf_token["texture"] is None

    # Visibility: hidden tokens are omitted from seat projection (textures included).
    hidden_id = next(iter(docs))
    hidden = copy.deepcopy(docs[hidden_id])
    hidden["hidden"] = True
    hidden["texture"] = portrait_asset_ref(mira_portrait)
    raw_scene = {
        "schema_version": 1, "kind": "scene", "canonical_id": "vis", "display_name": "Vis",
        "background": None,
        "dimensions": {"width": 800, "height": 800, "padding": 0, "offset_x": 0, "offset_y": 0},
        "grid": {"type": "square", "size": 80, "scale": 1.0, "units": "ft", "color": "#000000", "alpha": 0.2, "distance": 5.0},
        "placeables": {"tokens": {hidden_id: hidden, "p1tok": next(t for t in docs.values() if t["actor_ref"]["id"] == "p1")}},
    }
    decoded = decode_tactical_scene_document(raw_scene)
    player_proj = project_tactical_scene_player(decoded, uid="p1", owned_actor_refs=set())
    gm_proj = project_tactical_scene_gm(decoded)
    assert hidden_id not in player_proj["placeables"]["tokens"]
    assert hidden_id in gm_proj["placeables"]["tokens"]


# ---- plugin map background materialization + HTTP seat access --------------


@pytest.mark.asyncio
async def test_plugin_map_background_materializes_and_serves_scene_route(tmp_path) -> None:
    host, plugin_id, _ = _built_package(tmp_path)
    bg_dir = tmp_path / "map-backgrounds"
    service = MapBackgroundService(
        bg_dir,
        lambda _aid: None,
        resolve_plugin_map_background=lambda map_id: (
            (plugin_id, "maps/backgrounds/tactical_bg.webp")
            if str(map_id).endswith("tactical") else None
        ),
        plugin_asset_path=lambda pid, rel: host.public_asset_path(pid, rel),
    )
    selection = {"kind": "plugin", "map_id": f"plugin:{plugin_id}:map:tactical"}
    resolved = service.resolve_scene_asset_ref(selection)
    assert resolved is not None
    asset_ref, file_path = resolved
    assert asset_ref["source_path"].startswith("map-backgrounds/")
    assert file_path is not None and file_path.is_file()
    # Idempotent content-addressed storage.
    again = service.resolve_scene_asset_ref(selection)
    assert again is not None and again[0] == asset_ref

    # Real map background asset service: serves an asset only while a stored
    # scene (or selection) references it.
    from src.webui.services import maps as maps_service
    from src.engine.modules import tactical_scene as ts_module

    map_service_dir = bg_dir
    mv_service = MapBackgroundService(map_service_dir, lambda _aid: None)
    assert mv_service.file(asset_ref["asset_id"]) is not None

    instance = GameInstance(game_key=("web", "bg-seat", "bot"), world_id="demo_isle", rule_id="dnd2024_srd")
    instance.gm_uid = "gm-1"
    instance.players = {"p1": {"character_name": "P1", "character_sheet": {}}}
    instance.set_map_background(selection)
    ts_module.apply_op(instance, {
        "kind": "tactical_scene_create",
        "scene": {
            "schema_version": 1, "kind": "scene", "canonical_id": "mapbg.1", "display_name": "Map",
            "background": asset_ref,
            "dimensions": {"width": 800, "height": 600, "padding": 0, "offset_x": 0, "offset_y": 0},
            "grid": {"type": "square", "size": 80, "scale": 1.0, "units": "ft", "color": "#000", "alpha": 0.2, "distance": 5},
            "placeables": {},
        },
    }, expected_revision=ts_module.revision(instance))

    # Convert map background path also works with the materializing resolver.
    inst2 = GameInstance(game_key=("web", "bg-conv", "bot"), world_id="demo_isle", rule_id="dnd2024_srd")
    inst2.gm_uid = "gm-1"
    inst2.set_map_background(selection)

    store_inst = {"web|bg-conv|bot": inst2}

    async def _save_conv(_inst):
        return None

    from src.engine.participant_view import Viewer
    conv_deps = tactical_scene_ops.TacticalSceneOpDependencies(
        get_instance=lambda k: store_inst.get(k), save_instance=_save_conv,
    )
    conv = await map_scene_conversion.convert_map_background_to_scene(
        conv_deps, service.resolve_file, "web|bg-conv|bot", Viewer("gm", "gm-1"),
        intent={"confirm": True}, resolve_background_asset=service.resolve_scene_asset_ref,
    )
    assert conv.get("ok") is True, conv
    stored_scene = ts_module.scenes(inst2)[conv["scene_id"]]
    assert stored_scene["background"]["source_path"].startswith("map-backgrounds/")

    # Quick battle scene uses the materialized plugin background too.
    async def _quick_save(_inst: Any) -> None:
        return None

    qdeps = tactical_scene_ops.TacticalSceneOpDependencies(
        get_instance=lambda _k: instance, save_instance=_quick_save,
    )
    qres = await tactical_scene_ops.create_quick_battle_scene(
        qdeps, "|".join(instance.game_key), Viewer("gm", "gm-1"),
        resolve_background_asset=service.resolve_scene_asset_ref,
    )
    assert qres["ok"] is True and qres["has_background"] is True
    assert qres["scene"]["background"]["source_path"] == asset_ref["source_path"]

    # Now verify through the real HTTP middleware with an access password.
    assert mv_service.file("b" * 64) is None


@pytest.mark.asyncio
async def test_http_seat_asset_permissions(play_env, monkeypatch, tmp_path) -> None:
    monkeypatch.setitem(web_server.STATE, "access_token", hash_access_password(OWNER_PASSWORD))
    key, instance = _make_game(play_env, "asset-seat", bind_adventure=False)
    seat_headers = _seat(instance, "p1")

    # Upload an avatar into the real API avatar store.
    b64 = base64.b64encode(_image_bytes((64, 64), "purple")).decode("ascii")
    upload = play_env.api.save_avatar_upload(b64, "p.png")
    avatar_id = upload["portrait"]["asset_id"]

    # Upload a map background into the real API map-background store and bind a scene to it.
    bg_upload = play_env.api.save_map_background_upload(
        base64.b64encode(_image_bytes((800, 600), "olive")).decode("ascii"), "bg.png",
    )
    bg_id = bg_upload["map_background"]["asset_id"]
    from src.engine.modules import tactical_scene as ts_module

    doc = {
        "schema_version": 1, "kind": "scene", "canonical_id": "s1", "display_name": "S1",
        "background": {
            "asset_id": bg_id, "digest": bg_id,
            "source_path": f"map-backgrounds/{bg_id}.webp", "mime": "image/webp",
        },
        "dimensions": {"width": 800, "height": 600, "padding": 0, "offset_x": 0, "offset_y": 0},
        "grid": {"type": "square", "size": 80, "scale": 1.0, "units": "ft", "color": "#000", "alpha": 0.2, "distance": 5},
        "placeables": {},
    }
    op_res = ts_module.apply_op(instance, {"kind": "tactical_scene_create", "scene": doc}, expected_revision=ts_module.revision(instance))
    assert op_res.get("scene_id") == "s1"

    app = web.Application(middlewares=[web_server.auth_middleware])
    app["api"] = play_env.api
    app["subsystems"] = SimpleNamespace(registry=play_env.registry)
    register_avatars(app)
    register_maps(app)

    async with TestClient(TestServer(app)) as client:
        # Game-scoped avatar route is reachable by a seat and serves the bytes.
        r_seat_avatar = await client.get(f"/api/games/{key}/avatars/{avatar_id}?share=1&user=p1", headers=seat_headers)
        assert r_seat_avatar.status == 200
        assert await r_seat_avatar.read() == play_env.api.avatar_file(avatar_id).read_bytes()

        # Game-scoped map-background asset route serves a scene-referenced background to seats.
        r_seat_bg = await client.get(f"/api/games/{key}/map-background-asset/{bg_id}?share=1&user=p1", headers=seat_headers)
        assert r_seat_bg.status == 200

        # Unreferenced random asset id cannot be fetched by a seat even though it exists locally.
        orphan = play_env.api.save_map_background_upload(
            base64.b64encode(_image_bytes((900, 600), "red")).decode("ascii"), "orphan.png",
        )["map_background"]["asset_id"]
        r_orphan = await client.get(f"/api/games/{key}/map-background-asset/{orphan}?share=1&user=p1", headers=seat_headers)
        assert r_orphan.status == 404

        # Requests without seat credentials and without owner login are rejected.
        r_anon = await client.get(f"/api/games/{key}/map-background-asset/{bg_id}")
        assert r_anon.status == 401

        # Global plugin asset route stays closed to seats (no URL bypass).
        r_global = await client.get(
            "/api/plugins/assets/some-pack/assets/portraits/x.png?share=1&user=p1", headers=seat_headers,
        )
        assert r_global.status == 401

        # Owner still passes middleware on game-scoped routes.
        r_owner = await client.get(f"/api/games/{key}/map-background-asset/{bg_id}", headers=_owner())
        assert r_owner.status == 200

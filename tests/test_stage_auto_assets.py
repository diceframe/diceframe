"""Tests for the stage_assets module slot, StageAutoAssetsService, and HTTP routes."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from pathlib import Path
import re
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.engine import module_hooks
from src.engine.game_instance import GameInstance
from src.engine.module_state import ModuleStateError
from src.engine.modules import media, stage_assets
from src.imagegen.contracts import ImageGenerationResult
from src.webui.routes.stage_assets import register_stage_assets_routes
from src.webui.services.stage_auto_assets import (
    StageAutoAssetsDependencies,
    StageAutoAssetsService,
)

CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff]")


def _hex_id(seed: int) -> str:
    return f"{seed:064x}"


def _make_game(language: str = "en", *, solo_mode: bool = True) -> GameInstance:
    inst = GameInstance(("test", "stage_assets", "bot"), language=language)
    inst.gm_uid = "player_1"
    inst.set_solo_mode(solo_mode)
    inst.world_name = "Harbor Mist" if language == "en" else "雾港町"
    inst.npcs = {
        "lin": {
            "name": "Lin" if language == "en" else "林晚晴",
            "persona": "Calm lighthouse archivist" if language == "en" else "安静的灯塔档案员",
        }
    }
    return inst


class FakeImageGen:
    def __init__(self, *, delay: float = 0.0) -> None:
        self.available = True
        self.delay = delay
        self.calls: list = []
        self._counter = 100

    async def generate(self, request):
        self.calls.append(request)
        if self.delay > 0:
            await asyncio.sleep(self.delay)
        self._counter += 1
        asset_id = _hex_id(self._counter)
        return ImageGenerationResult(
            generation_id=f"gen_{self._counter}",
            asset_id=asset_id,
            purpose=request.purpose,
            prompt=request.prompt,
            revised_prompt=request.prompt,
            provider="fake",
            model="fake-img",
            created_at="2027-01-01T00:00:00Z",
        )


def _make_service(
    inst: GameInstance,
    *,
    imagegen: FakeImageGen | None = None,
    portrait_delay: float = 0.0,
    avatar_file=None,
    generated_image_file=None,
    portrait_result_fn=None,
):
    saved: list[GameInstance] = []
    portrait_calls: list[dict] = []
    counter = {"n": 0}

    async def fake_gen_portrait(**kwargs):
        portrait_calls.append(kwargs)
        if portrait_delay > 0:
            await asyncio.sleep(portrait_delay)
        if portrait_result_fn is not None:
            override = portrait_result_fn(kwargs, len(portrait_calls))
            if override is not None:
                return override
        counter["n"] += 1
        return {
            "ok": True,
            "standing_portrait": {"kind": "upload", "asset_id": _hex_id(counter["n"])},
        }

    def save_instance(g):
        saved.append(g)

    deps = StageAutoAssetsDependencies(
        get_instance=lambda gk: inst if gk == "g1" else None,
        save_instance=save_instance,
        generate_standing_portrait=fake_gen_portrait,
        imagegen=imagegen or FakeImageGen(),
        standing_portrait_file=None,
        avatar_file=avatar_file,
        generated_image_file=generated_image_file,
    )
    return StageAutoAssetsService(deps), saved, portrait_calls


def test_module_slot_defaults_hooks_and_unknown_schema():
    inst = _make_game()
    assert inst.modules["stage_assets"] == {
        "schema_version": 1,
        "auto_portrait_policy": "manual",
        "scene_bg_cache": {},
        "max_scene_cache": 64,
    }
    assert stage_assets.normalize_scene_key("  Old   Lighthouse \n Hall ") == "old lighthouse hall"
    assert stage_assets.get_policy(inst) == "manual"
    assert module_hooks.ask(module_hooks.STATE_READ, inst, stage_assets.STATE_KEY_POLICY, default=None) == "manual"

    stage_assets.set_policy(inst, "auto_full")
    ref = {"kind": "generated", "asset_id": _hex_id(1)}
    stage_assets.put_cached_scene_bg(inst, "Old Lighthouse", ref)
    assert stage_assets.get_cached_scene_bg(inst, "  old   lighthouse ") == ref
    assert module_hooks.ask(module_hooks.STATE_READ, inst, stage_assets.STATE_KEY_SCENE_CACHE, default=None) == {
        "old lighthouse": ref
    }

    with pytest.raises(ValueError):
        stage_assets.set_policy(inst, "invalid_policy")

    module_hooks.run(module_hooks.INSTANCE_RESET_PREFLIGHT, inst)
    module_hooks.run(module_hooks.INSTANCE_RESET, inst)
    assert stage_assets.get_policy(inst) == "manual"
    assert stage_assets.list_scene_bg_cache(inst) == {}

    inst.modules["stage_assets"] = {"schema_version": 99, "opaque": {"k": "v"}}
    snapshot = deepcopy(inst.modules["stage_assets"])
    assert stage_assets.ensure(inst.modules["stage_assets"]) == snapshot
    assert module_hooks.ask(module_hooks.STATE_READ, inst, stage_assets.STATE_KEY_POLICY, default=None) is None
    with pytest.raises(ModuleStateError):
        stage_assets.set_policy(inst, "auto_main")
    with pytest.raises(ModuleStateError):
        module_hooks.run(module_hooks.INSTANCE_RESET_PREFLIGHT, inst)
    assert inst.modules["stage_assets"] == snapshot


def test_scene_cache_evicts_oldest_when_full():
    inst = _make_game()
    inst.modules["stage_assets"]["max_scene_cache"] = 2
    stage_assets.put_cached_scene_bg(inst, "A", {"kind": "generated", "asset_id": _hex_id(1)})
    stage_assets.put_cached_scene_bg(inst, "B", {"kind": "generated", "asset_id": _hex_id(2)})
    stage_assets.put_cached_scene_bg(inst, "C", {"kind": "generated", "asset_id": _hex_id(3)})
    assert stage_assets.get_cached_scene_bg(inst, "A") is None
    assert stage_assets.get_cached_scene_bg(inst, "B") == {"kind": "generated", "asset_id": _hex_id(2)}
    assert stage_assets.get_cached_scene_bg(inst, "C") == {"kind": "generated", "asset_id": _hex_id(3)}


@pytest.mark.asyncio
async def test_scene_bg_a_b_a_reuses_cache_and_single_language_prompt():
    inst = _make_game(language="en")
    imagegen = FakeImageGen()
    service, saved, _ = _make_service(inst, imagegen=imagegen)

    res_a1 = await service.ensure_scene_bg("g1", "Harbor Pier")
    assert res_a1["ok"] is True
    assert res_a1["status"] == "generated"
    assert media.scene_image(inst) == res_a1["scene_image"]
    assert not CJK_RE.search(imagegen.calls[0].prompt)

    res_b = await service.ensure_scene_bg("g1", "Library")
    assert res_b["ok"] is True
    assert res_b["status"] == "generated"
    assert res_b["scene_image"] != res_a1["scene_image"]

    res_a2 = await service.ensure_scene_bg("g1", "  harbor   pier ")
    assert res_a2["ok"] is True
    assert res_a2["status"] == "cached"
    assert res_a2["scene_image"] == res_a1["scene_image"]
    assert len(imagegen.calls) == 2
    assert len(saved) == 3
    assert media.scene_image(inst) == res_a1['scene_image']


@pytest.mark.asyncio
async def test_npc_portrait_policies_transient_and_expressions():
    inst = _make_game(language="en")
    service, saved, calls = _make_service(inst)

    # Transient NPC absent from instance.npcs is always skipped.
    skipped = await service.ensure_npc_portrait("g1", "random_passerby", force_manual=True)
    assert skipped["ok"] is True
    assert skipped["status"] == "skipped_transient"
    assert len(calls) == 0

    # Default policy is manual -> blocks automatic generation.
    manual_res = await service.ensure_npc_portrait("g1", "lin")
    assert manual_res["ok"] is True
    assert manual_res["status"] == "manual_required"
    assert len(calls) == 0

    # Asking for an expression before main portrait exists returns main_portrait_required.
    need_main = await service.ensure_npc_portrait("g1", "lin", emotion="happy", force_manual=True)
    assert need_main["ok"] is True
    assert need_main["status"] == "main_portrait_required"

    # auto_main generates main portrait once, then caches subsequent requests forever.
    assert (await service.set_policy("g1", "auto_main"))["ok"] is True
    gen_main = await service.ensure_npc_portrait("g1", "lin")
    assert gen_main["ok"] is True
    assert gen_main["status"] == "generated"
    assert inst.npcs["lin"]["standing_portrait"] == gen_main["standing_portrait"]
    assert not CJK_RE.search(calls[0]["prompt"])

    # Simulate save/reload roundtrip and confirm locked portrait stays cached.
    cached_main = await service.ensure_npc_portrait("g1", "lin")
    assert cached_main["status"] == "cached"
    assert cached_main["standing_portrait"] == gen_main["standing_portrait"]
    assert len(calls) == 1

    # auto_main disables automatic expression generation.
    disabled_expr = await service.ensure_npc_portrait("g1", "lin", emotion="happy")
    assert disabled_expr["ok"] is True
    assert disabled_expr["status"] == "policy_disabled"
    assert len(calls) == 1

    # auto_full generates expression using base portrait as reference_asset_id, then caches it.
    assert (await service.set_policy("g1", "auto_full"))["ok"] is True
    gen_expr = await service.ensure_npc_portrait("g1", "lin", emotion="happy")
    assert gen_expr["ok"] is True
    assert gen_expr["status"] == "generated"
    assert calls[1]["reference_asset_id"] == gen_main["standing_portrait"]["asset_id"]
    assert calls[1]["emotion"] == "happy"
    assert inst.npcs["lin"]["standing_portrait_expressions"]["happy"] == gen_expr["standing_portrait"]

    cached_expr = await service.ensure_npc_portrait("g1", "lin", emotion="happy")
    assert cached_expr["ok"] is True
    assert cached_expr["status"] == "cached"
    assert cached_expr["standing_portrait"] == gen_expr["standing_portrait"]
    assert len(calls) == 2
    assert len(saved) >= 4


@pytest.mark.asyncio
async def test_avatar_reference_gating_never_passes_builtin_preset(tmp_path: Path):
    upload_id = _hex_id(77)
    generated_id = _hex_id(88)
    upload_file = tmp_path / f"{upload_id}.webp"
    upload_file.write_bytes(b"fake-upload")
    generated_file = tmp_path / f"{generated_id}.webp"
    generated_file.write_bytes(b"fake-generated")

    inst = _make_game(language="en")
    inst.npcs = {
        "builtin_npc": {"name": "Clara", "portrait": {"kind": "builtin", "id": "mystery"}},
        "upload_npc": {"name": "Maya", "portrait": {"kind": "upload", "asset_id": upload_id}},
        "gen_npc": {"name": "Nora", "portrait": {"kind": "generated", "asset_id": generated_id}},
        "missing_file_npc": {"name": "Iris", "portrait": {"kind": "upload", "asset_id": _hex_id(99)}},
    }
    service, _, calls = _make_service(
        inst,
        avatar_file=lambda aid: upload_file if aid == upload_id else None,
        generated_image_file=lambda aid: generated_file if aid == generated_id else None,
    )
    await service.set_policy("g1", "auto_main")

    # Builtin avatar MUST NOT be passed as reference_asset_id.
    res_builtin = await service.ensure_npc_portrait("g1", "builtin_npc")
    assert res_builtin["status"] == "generated"
    assert res_builtin["used_avatar_reference"] is False
    assert "reference_asset_id" not in calls[0]

    # Valid uploaded avatar IS passed as reference_asset_id.
    res_upload = await service.ensure_npc_portrait("g1", "upload_npc")
    assert res_upload["status"] == "generated"
    assert res_upload["used_avatar_reference"] is True
    assert calls[1]["reference_asset_id"] == upload_id

    # Valid generated avatar IS passed as reference_asset_id.
    res_gen = await service.ensure_npc_portrait("g1", "gen_npc")
    assert res_gen["status"] == "generated"
    assert res_gen["used_avatar_reference"] is True
    assert calls[2]["reference_asset_id"] == generated_id

    # Upload ref whose backing file does not exist MUST NOT be passed.
    res_missing = await service.ensure_npc_portrait("g1", "missing_file_npc")
    assert res_missing["status"] == "generated"
    assert res_missing["used_avatar_reference"] is False
    assert "reference_asset_id" not in calls[3]


@pytest.mark.asyncio
async def test_unrevealed_and_monster_mobs_skipped_in_auto_mode():
    inst = _make_game(language="zh-CN")
    inst.npcs = {
        "m1": {"name": "林晚晴", "identity_revealed": False},
        "m2": {"name": "夜行者", "hidden_identity": True},
        "m3": {"name": "神秘人"},
        "m4": {"name": "黑衣人甲"},
        "m5": {"name": "蒙面人"},
        "m6": {"name": "???"},
        "m7": {"name": "Masked Stranger"},
        "mob1": {"name": "深渊触手", "is_monster": True},
        "mob2": {"name": "荒原巨狼", "kind": "beast"},
        "mob3": {"name": "腐烂行尸", "category": "undead"},
        "mob4": {"name": "星之彩", "creature_type": "aberration"},
        "mob5": {"name": "哥布林 #1"},
        "mob6": {"name": "食尸鬼A"},
        "mob7": {"name": "强盗甲"},
        "mob8": {"name": "Goblin A"},
        "mob9": {"name": "Bandit #2"},
        "human_ok": {"name": "艾琳", "creature_type": "humanoid"},
    }
    service, _, calls = _make_service(inst)
    await service.set_policy("g1", "auto_full")

    for npc_id in ("m1", "m2", "m3", "m4", "m5", "m6", "m7"):
        res = await service.ensure_npc_portrait("g1", npc_id)
        assert res["ok"] is True
        assert res["status"] == "skipped_unrevealed", f"expected skipped_unrevealed for {npc_id}, got {res}"

    for npc_id in ("mob1", "mob2", "mob3", "mob4", "mob5", "mob6", "mob7", "mob8", "mob9"):
        res = await service.ensure_npc_portrait("g1", npc_id)
        assert res["ok"] is True
        assert res["status"] == "skipped_non_humanoid_or_mob", f"expected mob skip for {npc_id}, got {res}"

    assert len(calls) == 0

    # Explicit humanoid passes auto mode.
    ok_res = await service.ensure_npc_portrait("g1", "human_ok")
    assert ok_res["status"] == "generated"
    assert len(calls) == 1

    # Explicit manual override lets the player force-generate even a monster or mystery figure.
    manual_mob = await service.ensure_npc_portrait("g1", "mob1", force_manual=True)
    assert manual_mob["status"] == "generated"
    manual_mystery = await service.ensure_npc_portrait("g1", "m3", force_manual=True)
    assert manual_mystery["status"] == "generated"
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_multiplayer_four_players_dedup_single_generation():
    inst = _make_game(language="zh-CN", solo_mode=False)
    imagegen = FakeImageGen(delay=0.05)
    service, _, portrait_calls = _make_service(inst, imagegen=imagegen, portrait_delay=0.05)
    await service.set_policy("g1", "auto_full")

    results = await asyncio.gather(
        service.ensure_npc_portrait("g1", "lin"),
        service.ensure_npc_portrait("g1", "lin"),
        service.ensure_npc_portrait("g1", "lin"),
        service.ensure_npc_portrait("g1", "lin"),
    )
    statuses = [r["status"] for r in results]
    assert statuses.count("generated") == 1
    assert statuses.count("in_progress") == 3
    assert len(portrait_calls) == 1

    bg_results = await asyncio.gather(
        service.ensure_scene_bg("g1", "旧灯塔"),
        service.ensure_scene_bg("g1", " 旧灯塔 "),
        service.ensure_scene_bg("g1", "旧灯塔\n"),
        service.ensure_scene_bg("g1", "旧灯塔"),
    )
    bg_statuses = [r["status"] for r in bg_results]
    assert bg_statuses.count("generated") == 1
    assert bg_statuses.count("in_progress") == 3
    assert len(imagegen.calls) == 1


@pytest.mark.asyncio
async def test_routes_503_when_unwired_200_solo_and_403_multiplayer_non_gm():
    # Unwired -> 503
    app_unwired = web.Application()
    app_unwired["api"] = SimpleNamespace()
    register_stage_assets_routes(app_unwired)
    async with TestClient(TestServer(app_unwired)) as client:
        resp = await client.get("/api/games/g1/stage-assets")
        assert resp.status == 503
        body = await resp.json()
        assert body["error_code"] == "stage_assets_service_unavailable"

    # Solo mode -> allowed without GM auth header
    solo_inst = _make_game(language="en", solo_mode=True)
    solo_service, _, _ = _make_service(solo_inst)
    solo_app = web.Application()
    solo_app["api"] = SimpleNamespace(stage_auto_assets_service=solo_service)
    register_stage_assets_routes(solo_app)
    async with TestClient(TestServer(solo_app)) as client:
        get_resp = await client.get("/api/games/g1/stage-assets")
        assert get_resp.status == 200
        state = await get_resp.json()
        assert state["ok"] is True
        assert state["policy"] == "manual"
        assert state["scene_bg_cache"] == {}

        put_resp = await client.put("/api/games/g1/stage-assets/policy", json={"policy": "auto_main"})
        assert put_resp.status == 200
        assert (await put_resp.json())["policy"] == "auto_main"

        npc_resp = await client.post(
            "/api/games/g1/stage-assets/ensure-npc-portrait",
            json={"npc_id": "lin"},
        )
        assert npc_resp.status == 200
        assert (await npc_resp.json())["status"] == "generated"

        bg_resp = await client.post(
            "/api/games/g1/stage-assets/ensure-scene-bg",
            json={"scene_name": "Harbor Pier"},
        )
        assert bg_resp.status == 200
        assert (await bg_resp.json())["status"] == "generated"

        bg_cached = await client.post(
            "/api/games/g1/stage-assets/ensure-scene-bg",
            json={"scene_name": "harbor pier"},
        )
        assert bg_cached.status == 200
        assert (await bg_cached.json())["status"] == "cached"

    # Non-solo multiplayer room -> ordinary seat gets 403 on policy & scene-bg, GM gets 200
    mp_inst = _make_game(language="en", solo_mode=False)
    mp_inst.players = {"player_2": SimpleNamespace(name="Bob")}
    mp_service, _, _ = _make_service(mp_inst)

    @web.middleware
    async def inject_user(request, handler):
        request["user_id"] = request.headers.get("X-Test-User", "")
        return await handler(request)

    mp_app = web.Application(middlewares=[inject_user])
    mp_app["api"] = SimpleNamespace(stage_auto_assets_service=mp_service)
    register_stage_assets_routes(mp_app)
    async with TestClient(TestServer(mp_app)) as client:
        denied_policy = await client.put(
            "/api/games/g1/stage-assets/policy",
            json={"policy": "auto_full"},
            headers={"X-Test-User": "player_2"},
        )
        assert denied_policy.status == 403
        assert (await denied_policy.json())["error_code"] == "gm_only"

        denied_bg = await client.post(
            "/api/games/g1/stage-assets/ensure-scene-bg",
            json={"scene_name": "Harbor Pier"},
            headers={"X-Test-User": "player_2"},
        )
        assert denied_bg.status == 403
        assert (await denied_bg.json())["error_code"] == "gm_only"

        gm_policy = await client.put(
            "/api/games/g1/stage-assets/policy",
            json={"policy": "auto_full"},
            headers={"X-Test-User": "player_1"},
        )
        assert gm_policy.status == 200

        gm_bg = await client.post(
            "/api/games/g1/stage-assets/ensure-scene-bg",
            json={"scene_name": "Harbor Pier"},
            headers={"X-Test-User": "player_1"},
        )
        assert gm_bg.status == 200
        assert (await gm_bg.json())["status"] == "generated"


@pytest.mark.asyncio
async def test_standing_portrait_auto_binds_cropped_avatar_without_clobbering_custom(tmp_path):
    """Generating a standing portrait crops a headshot avatar when NPC has no custom avatar."""
    from PIL import Image
    from src.engine.modules import stage_assets as stage_assets_mod
    from src.webui.services.avatars import save_avatar_upload

    portraits_dir = tmp_path / "standing"
    avatars_dir = tmp_path / "avatars"
    portraits_dir.mkdir()
    avatars_dir.mkdir()

    asset_id = "e" * 64
    img = Image.new("RGBA", (256, 512), (0, 0, 0, 0))
    for y in range(40, 480):
        for x in range(60, 196):
            img.putpixel((x, y), (220, 180, 160, 255))
    img.save(portraits_dir / f"{asset_id}.webp", format="WEBP")

    inst = _make_game(language="en")
    inst.npcs = {
        "alice": {"name": "Alice", "portrait": {"kind": "builtin", "id": "dnd5e:0"}},
        "bob": {"name": "Bob", "portrait": {"kind": "upload", "asset_id": "f" * 64}},
    }
    stage_assets_mod.set_policy(inst, "auto_main")

    async def fake_gen(**_kwargs):
        return {"ok": True, "standing_portrait": {"kind": "upload", "asset_id": asset_id}}

    deps = StageAutoAssetsDependencies(
        get_instance=lambda key: inst if key == "g1" else None,
        save_instance=lambda _i: None,
        generate_standing_portrait=fake_gen,
        standing_portrait_file=lambda aid: (portraits_dir / f"{aid}.webp") if aid == asset_id else None,
        save_avatar_upload=lambda data, name="": save_avatar_upload(avatars_dir, data, name),
    )
    service = StageAutoAssetsService(deps)

    # Alice had only a builtin placeholder -> auto-binds cropped upload avatar from standing portrait.
    res_alice = await service.ensure_npc_portrait("g1", "alice")
    assert res_alice["ok"] is True
    assert res_alice["avatar_bound"] is True
    assert inst.npcs["alice"]["portrait"]["kind"] == "upload"
    alice_avatar_id = inst.npcs["alice"]["portrait"]["asset_id"]
    assert (avatars_dir / f"{alice_avatar_id}.webp").is_file()

    # Bob already had a custom upload avatar -> never overwritten.
    res_bob = await service.ensure_npc_portrait("g1", "bob")
    assert res_bob["ok"] is True
    assert res_bob["avatar_bound"] is False
    assert inst.npcs["bob"]["portrait"] == {"kind": "upload", "asset_id": "f" * 64}


@pytest.mark.asyncio
async def test_pending_portrait_preserves_manual_binding():
    inst = _make_game()
    service, _, calls = _make_service(inst, portrait_delay=0.08)
    await service.set_policy("g1", "auto_main")
    task = asyncio.create_task(service.ensure_npc_portrait("g1", "lin"))
    await asyncio.sleep(0)
    assert calls
    manual = {"kind": "upload", "asset_id": _hex_id(99)}
    inst.npcs["lin"]["standing_portrait"] = manual
    await task
    assert inst.npcs["lin"]["standing_portrait"] == manual

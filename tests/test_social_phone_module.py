"""Tests for the pluggable social_phone module slot, service, and routes."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import re
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from src.engine import module_hooks
from src.engine.game_instance import GameInstance, GameState
from src.engine.module_state import ModuleStateError
from src.engine.modules import affection, social_phone
from src.imagegen.contracts import ImageGenerationResult
from src.rules.affection_config import AffectionConfig
from src.webui.routes.social_phone import register_social_phone_routes
from src.webui.services import social_phone as phone_service

CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff]")


def _make_game(language: str = "en") -> GameInstance:
    inst = GameInstance(("test", "social_phone", "bot"), language=language)
    inst.set_solo_mode(True)
    inst.gm_uid = "player_1"
    inst.npcs = {
        "lin_wanqing": {
            "name": "Lin Wanqing" if language == "en" else "林晚晴",
            "persona": "Quiet lighthouse librarian" if language == "en" else "旧灯塔图书管理员",
        }
    }
    return inst


def _make_deps(inst: GameInstance, *, llm=None, imagegen=None, affection_cap: int = 3, avatar_file=None):
    saved: list[GameInstance] = []
    rule = SimpleNamespace(affection=AffectionConfig(max_delta_per_round=affection_cap))

    def save_instance(g):
        saved.append(g)

    deps = phone_service.SocialPhoneDependencies(
        get_instance=lambda gk: inst if gk == "g1" else None,
        save_instance=save_instance,
        get_llm_client=lambda: llm,
        llm_configuration_error=lambda _lang="": None,
        load_rule_for_game=lambda _inst: rule,
        imagegen=imagegen,
        avatar_file=avatar_file,
    )
    return deps, saved


def test_fresh_slot_and_unread_state_read_hook():
    inst = _make_game()
    assert inst.modules["social_phone"] == {
        "schema_version": 1,
        "enabled": True,
        "unread_count": 0,
        "threads": {},
        "inboxes": {},
        "moments": [],
        "schedule": {},
    }
    assert module_hooks.ask(module_hooks.STATE_READ, inst, "social_phone_unread", default=None) == 0

    social_phone.append_dm(inst, "lin_wanqing", sender="npc", text="Hey!", emotion="happy", increment_unread=True)
    assert social_phone.unread_count(inst) == 1
    assert module_hooks.ask(module_hooks.STATE_READ, inst, "social_phone_unread", default=None) == 1
    social_phone.mark_read(inst)
    assert module_hooks.ask(module_hooks.STATE_READ, inst, "social_phone_unread", default=None) == 0


def test_unknown_schema_is_preserved_and_fails_closed():
    inst = _make_game()
    inst.modules["social_phone"] = {"schema_version": 99, "opaque": {"x": 1}}
    before = deepcopy(inst.modules["social_phone"])
    assert social_phone.unread_count(inst) == 0
    with pytest.raises(ModuleStateError):
        social_phone.snapshot(inst)
    with pytest.raises(ModuleStateError):
        social_phone.append_dm(inst, "lin_wanqing", sender="player", text="hi")
    with pytest.raises(ModuleStateError):
        module_hooks.run(module_hooks.INSTANCE_RESET_PREFLIGHT, inst)
    with pytest.raises(ModuleStateError):
        module_hooks.run(module_hooks.ROUND_RECOVERY_PREFLIGHT, inst)
    assert inst.modules["social_phone"] == before


def test_ensure_prunes_malformed_entries_and_persists_roundtrip():
    inst = _make_game()
    social_phone.append_dm(inst, "lin_wanqing", sender="npc", text="Hello", emotion="unknown_mood")
    post = social_phone.add_moment(
        inst,
        author_type="npc",
        author_id="lin_wanqing",
        author_name="Lin",
        content="Found an old bookmark.",
        photo_description="Bookmark on wooden desk",
        increment_unread=True,
    )
    social_phone.toggle_like(inst, post["id"], author_type="player", author_id="u1", author_name="Protagonist")
    social_phone.add_comment(
        inst, post["id"], author_type="player", author_id="u1", author_name="Protagonist", content="Nice!"
    )
    social_phone.replace_schedule(
        inst, "lin_wanqing", [{"day_label": "Sat", "start_time": "10:00", "end_time": "12:00", "location": "Pier", "emoji": "🌊", "title": "Sketch"}]
    )

    restored = GameInstance.from_dict(deepcopy(inst.to_dict()))
    snap = social_phone.snapshot(restored)
    assert snap["threads"]["lin_wanqing"][0]["emotion"] == "neutral"
    assert snap["unread_count"] == 1
    assert len(snap["moments"]) == 1
    assert len(snap["moments"][0]["likes"]) == 1
    assert len(snap["moments"][0]["comments"]) == 1
    assert snap["schedule"]["lin_wanqing"][0]["title"] == "Sketch"

    damaged = social_phone.ensure({
        "schema_version": 1,
        "enabled": True,
        "unread_count": -5,
        "threads": {"bad": [{"sender": "alien", "text": "nope"}]},
        "moments": [{"author_type": "invalid", "content": "x"}],
        "schedule": {"npc": [{"title": ""}]},
        "_before_round": "corrupt",
    })
    assert damaged["unread_count"] == 0
    assert damaged["threads"] == {}
    assert damaged["moments"] == []
    assert damaged["schedule"] == {}
    assert "_before_round" not in damaged


@pytest.mark.asyncio
async def test_round_hooks_commit_abort_rewind_and_reset():
    inst = _make_game()
    social_phone.append_dm(inst, "lin_wanqing", sender="npc", text="Round 0 message", increment_unread=True)

    # Begin round, mutate, then abort -> reverts to Round 0.
    module_hooks.run(module_hooks.ROUND_PROCESSING_BEGIN, inst)
    social_phone.append_dm(inst, "lin_wanqing", sender="player", text="Aborted draft")
    assert module_hooks.run_any(module_hooks.ROUND_ABORT, inst) is True
    assert len(social_phone.snapshot(inst)["threads"]["lin_wanqing"]) == 1

    # Commit round via GameInstance and rollback.
    inst.state = GameState.ACTIVE_JUDGMENT
    inst.begin_round_processing()
    social_phone.append_dm(inst, "lin_wanqing", sender="npc", text="Round 1 message", increment_unread=True)
    await inst.finish_judgment("Scene progresses.")
    assert len(social_phone.snapshot(inst)["threads"]["lin_wanqing"]) == 2
    assert "pre_social_phone" in inst.log[-1]

    # Swipe rewind hook restores the pre-round snapshot.
    entry = deepcopy(inst.log[-1])
    await inst.rollback_last_round()
    assert len(social_phone.snapshot(inst)["threads"]["lin_wanqing"]) == 1
    assert social_phone.unread_count(inst) == 1

    # Direct swipe restore works identically.
    social_phone.append_dm(inst, "lin_wanqing", sender="npc", text="Another branch")
    module_hooks.run(module_hooks.ROUND_REWIND_RESTORE, inst, entry, 1, module_hooks.REWIND_SOURCE_SWIPE)
    assert len(social_phone.snapshot(inst)["threads"]["lin_wanqing"]) == 1

    # Reset clears the slot.
    module_hooks.run(module_hooks.INSTANCE_RESET, inst)
    assert social_phone.snapshot(inst)["threads"] == {}
    assert social_phone.unread_count(inst) == 0


@pytest.mark.asyncio
async def test_service_dm_multibubble_affection_clamp_and_english_purity():
    captured: list[dict] = []

    class FakeLLM:
        async def call(self, **kwargs):
            captured.append(kwargs)
            return json.dumps({
                "messages": [
                    {"text": "Wait, really?", "emotion": "surprised"},
                    {"text": "I can meet at the pier.", "emotion": "shy"},
                ],
                "affection_delta": 10,  # exceeds cap=3 -> must clamp!
                "affection_reason": "Sweet invitation",
            })

    inst = _make_game("en")
    deps, saved = _make_deps(inst, llm=FakeLLM(), affection_cap=3)
    res = await phone_service.send_dm(deps, "g1", "lin_wanqing", "Want to watch the sunset?")
    assert res["ok"] is True
    assert len(res["replies"]) == 2
    assert res["replies"][1]["emotion"] == "shy"
    assert res["unread_count"] == 2
    assert res["affection_changes"] == [{"subject": "lin_wanqing", "delta": 3, "score": 3}]
    assert affection.score(inst, "lin_wanqing") == 3
    assert len(saved) == 1
    assert not CJK_RE.search(captured[0]["system_prompt"])
    assert not CJK_RE.search(captured[0]["user_message"])


@pytest.mark.asyncio
async def test_service_moments_like_comment_photo_and_schedule_lock(tmp_path: Path):
    class FakeLLM:
        async def call(self, *, system_prompt: str, user_message: str, **_kw):
            assert not CJK_RE.search(system_prompt)
            assert not CJK_RE.search(user_message)
            if "social feed post" in system_prompt:
                return json.dumps({
                    "content": "Sea breeze on the balcony today.",
                    "location": "Old Lighthouse",
                    "photo_description": "Sunlight over wooden lighthouse balcony and ocean",
                })
            if "Decide whether to like" in system_prompt:
                return json.dumps({"like": True, "comment": "Looks peaceful!"})
            if "commented on your" in system_prompt:
                return json.dumps({"content": "Save me a seat next time."})
            if "schedule" in system_prompt:
                return (
                    "Sat|19:00|21:30|Breakwater|🎆|Fireworks festival\n"
                    "Sun|09:00|11:00|Library|📚|Catalog books"
                )
            return "{}"

    avatar_path = tmp_path / "avatar.webp"
    Image.new("RGB", (64, 64), (100, 120, 140)).save(avatar_path, format="WEBP")
    photo_requests: list = []

    class FakeImageGen:
        available = True

        async def generate(self, req):
            photo_requests.append(req)
            return ImageGenerationResult(
                generation_id="g" * 32,
                asset_id="b" * 64,
                purpose=req.purpose,
                prompt=req.prompt,
                revised_prompt="",
                provider="fake",
                model="fake",
                created_at="2027-01-01T00:00:00Z",
            )

    inst = _make_game("en")
    deps, _saved = _make_deps(
        inst,
        llm=FakeLLM(),
        imagegen=FakeImageGen(),
        avatar_file=lambda _id: avatar_path,
    )
    inst.npcs["lin_wanqing"]["portrait"] = {"kind": "upload", "asset_id": "c" * 64}

    # 1. Generate NPC moment (does not auto-call imagegen).
    npc_mom = await phone_service.generate_npc_moment(deps, "g1", npc_key="lin_wanqing")
    assert npc_mom["ok"] is True
    assert photo_requests == []
    post_id = npc_mom["post"]["id"]

    # 2. Like toggle on/off.
    like_on = await phone_service.toggle_moment_like(deps, "g1", post_id, actor_uid="player_1")
    assert like_on["liked"] is True and len(like_on["post"]["likes"]) == 1
    like_off = await phone_service.toggle_moment_like(deps, "g1", post_id, actor_uid="player_1")
    assert like_off["liked"] is False and len(like_off["post"]["likes"]) == 0

    # 3. Comment triggers NPC reply.
    cmt = await phone_service.add_moment_comment(deps, "g1", post_id, "Beautiful view!", actor_uid="player_1")
    assert cmt["ok"] is True
    assert cmt["reply"] is not None
    assert cmt["reply"]["author_id"] == "lin_wanqing"

    # 4. Generate moment photo on demand with NPC reference image.
    photo = await phone_service.generate_moment_photo(deps, "g1", post_id)
    assert photo["ok"] is True
    assert photo["photo_asset_id"] == "b" * 64
    assert len(photo_requests) == 1
    assert photo_requests[0].purpose == "scene"
    assert len(photo_requests[0].reference_images) == 1

    # 5. Player moment triggers NPC reaction.
    pmom = await phone_service.create_player_moment(deps, "g1", content="Morning coffee at the harbor", location="Harbor")
    assert pmom["ok"] is True
    assert len(pmom["reactions"]) == 1
    assert pmom["reactions"][0]["liked"] is True

    # 6. Schedule generation preserves manual_locked items.
    social_phone.add_schedule_item(
        inst,
        "lin_wanqing",
        {
            "id": "sch_locked",
            "day_label": "Fri",
            "start_time": "17:00",
            "end_time": "18:00",
            "location": "Cafe",
            "emoji": "☕",
            "title": "Locked meetup",
            "manual_locked": True,
        },
    )
    sched = await phone_service.generate_npc_schedule(deps, "g1", "lin_wanqing")
    assert sched["ok"] is True
    titles = [item["title"] for item in sched["items"]]
    assert "Locked meetup" in titles
    assert "Fireworks festival" in titles
    assert "Catalog books" in titles


@pytest.mark.asyncio
async def test_social_phone_routes_unwired_and_wired():
    app_unwired = web.Application()
    app_unwired["api"] = SimpleNamespace()
    register_social_phone_routes(app_unwired)
    async with TestClient(TestServer(app_unwired)) as client:
        resp = await client.get("/api/games/g1/phone")
        assert resp.status == 503

    inst = _make_game("en")

    class FakeLLM:
        async def call(self, **_kw):
            return json.dumps({"messages": [{"text": "Hi there!", "emotion": "happy"}], "affection_delta": 1})

    deps, _ = _make_deps(inst, llm=FakeLLM())
    app = web.Application()
    app["api"] = SimpleNamespace(social_phone_service=phone_service.SocialPhoneService(deps))
    register_social_phone_routes(app)

    async with TestClient(TestServer(app)) as client:
        r_view = await client.get("/api/games/g1/phone")
        assert r_view.status == 200
        assert (await r_view.json())["ok"] is True

        r_dm = await client.post("/api/games/g1/phone/dm/lin_wanqing", json={"text": "Hello"})
        assert r_dm.status == 200
        data = await r_dm.json()
        assert data["ok"] is True
        assert data["unread_count"] == 1

        r_read = await client.post("/api/games/g1/phone/read")
        assert r_read.status == 200
        assert (await r_read.json())["unread_count"] == 0


@pytest.mark.asyncio
async def test_multiplayer_inboxes_and_legacy_quarantine():
    inst = _make_game()
    inst.set_solo_mode(False)
    inst.players = {"a": {}, "b": {}}
    social_phone.append_dm(inst, "lin_wanqing", sender="player", text="legacy")

    class Model:
        async def call(self, **kwargs):
            return json.dumps({"messages": ["reply"]})

    deps, _ = _make_deps(inst, llm=Model())

    @web.middleware
    async def identity(request, handler):
        request["user_id"] = request.headers.get("X-Seat", "")
        return await handler(request)

    app = web.Application(middlewares=[identity])
    app["api"] = SimpleNamespace(social_phone_service=phone_service.SocialPhoneService(deps))
    register_social_phone_routes(app)
    url = "/api/games/g1/phone"
    async with TestClient(TestServer(app)) as client:
        for uid in ("a", "b"):
            response = await client.post(url + "/dm/lin_wanqing", headers={"X-Seat": uid},
                                         json={"text": uid, "actor_uid": "other"})
            assert response.status == 200
        await client.post(url + "/read", headers={"X-Seat": "a"})
        for uid in ("a", "b"):
            view = await (await client.get(url, headers={"X-Seat": uid})).json()
            assert [m["text"] for m in view["threads"]["lin_wanqing"]] == [uid, "reply"]
            assert view["unread_count"] == int(uid == "b")
        assert (await client.get(url)).status == 403

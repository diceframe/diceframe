"""Regression tests for play-page backend contracts and GM authorization fixes."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.commands.swipe_generator import SwipeGenerator
from src.engine import module_hooks
from src.engine.game_instance import GameInstance, GameRegistry, GameState
from src.engine.modules import checks, media, session_stats
from src.engine.participant_view import Viewer
from src.llm.client import LLMResponse
from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui.routes.assistant_agent import register_agent
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.webui.routes.bot import api_get_bind_token, api_get_bot_binding
from src.webui.routes.game_control_routes import (
    api_set_away_control_policy,
    api_set_dice_reveal_mode,
    api_set_luck_timeout,
    api_set_player_access,
    api_set_player_away,
    api_set_player_control,
    api_set_reward_policy,
    api_set_room_password,
)
from src.webui.routes.game_gameplay_routes import (
    api_advance,
    api_gm_command,
    api_swipe,
)
from src.webui.routes.game_lorebooks import api_game_lorebooks
from src.webui.routes.manual_roll_routes import (
    api_manual_roll_cancel,
    api_manual_roll_create,
    api_manual_roll_list,
    api_manual_roll_quick,
    api_manual_roll_resolve,
)
from src.webui.routes.maps import api_map_background_update
from src.webui.routes.run_story import register as register_run_story
from src.webui.services.game_master import GameMasterDependencies, GameMasterService
from src.webui.services.manual_rolls import ManualRollDependencies, ManualRollService
from src.webui.services.tactical_scene_ops import (
    TacticalSceneOpDependencies,
    create_quick_battle_scene,
)
from src.webui.services.turns import TurnDependencies, advance_round


def _json_body(resp: web.Response) -> dict:
    return json.loads(resp.text)


def _fake_request(
    api,
    *,
    match_info: dict | None = None,
    body: dict | None = None,
    method: str = "POST",
    user_id: str = "",
    owner_authenticated: bool = False,
    player_preview: bool = False,
    player_delegate: bool = False,
    access_password_configured: bool | None = None,
    query: dict | None = None,
    headers: dict | None = None,
    pool=None,
):
    store: dict = {
        "user_id": user_id,
        "owner_authenticated": owner_authenticated,
        "player_preview": player_preview,
        "player_delegate": player_delegate,
    }
    if access_password_configured is not None:
        store[ACCESS_PASSWORD_CONFIGURED_KEY] = access_password_configured
    req_headers = dict(headers or {})
    req_query = dict(query or {})
    req_app = {"api": api}
    if pool is not None:
        req_app["connection_pool"] = pool

    class FakeRequest:
        app = req_app
        headers = req_headers
        query = req_query
        content_length = 1 if body is not None else 0

        def __init__(self):
            self.method = method
            self.match_info = dict(match_info or {"game_key": "web|room|bot"})

        def get(self, key, default=None):
            return store.get(key, default)

        def __getitem__(self, key):
            return store[key]

        async def json(self):
            return {} if body is None else body

    return FakeRequest()


# ---------------------------------------------------------------------------
# 1. Passwordless local mode for game_lorebooks & assistant_agent (P0-15)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_game_lorebooks_allows_passwordless_local_host_and_blocks_share_and_password_mode():
    called = []
    api = SimpleNamespace(
        game_lorebook_selection=lambda owner, gk: (called.append((owner, gk)) or {"ok": True, "books": []}),
    )

    # Passwordless local host (ACCESS_PASSWORD_CONFIGURED_KEY=False, no share params) -> allowed
    req = _fake_request(
        api,
        method="GET",
        user_id="local-host",
        owner_authenticated=False,
        access_password_configured=False,
    )
    resp = await api_game_lorebooks(req)
    assert resp.status == 200
    assert _json_body(resp)["ok"] is True
    assert called == [("local-host", "web|room|bot")]

    # Password configured, unauthenticated -> 403
    req_pw = _fake_request(
        api,
        method="GET",
        user_id="local-host",
        owner_authenticated=False,
        access_password_configured=True,
    )
    assert (await api_game_lorebooks(req_pw)).status == 403

    # Passwordless, but share link (?user=p1) -> 403
    req_share = _fake_request(
        api,
        method="GET",
        user_id="p1",
        owner_authenticated=False,
        access_password_configured=False,
        query={"user": "p1"},
    )
    assert (await api_game_lorebooks(req_share)).status == 403

    # Passwordless, but player_preview -> 403
    req_preview = _fake_request(
        api,
        method="GET",
        user_id="p1",
        owner_authenticated=True,
        player_preview=True,
        access_password_configured=False,
    )
    assert (await api_game_lorebooks(req_preview)).status == 403


@pytest.mark.asyncio
async def test_assistant_agent_allows_passwordless_local_host_and_blocks_password_or_share():
    async def run_client(*, owner: bool, pw_configured: bool | None, query_user: str = ""):
        @web.middleware
        async def auth(request, handler):
            request["owner_authenticated"] = owner
            request["user_id"] = "local-owner"
            if pw_configured is not None:
                request[ACCESS_PASSWORD_CONFIGURED_KEY] = pw_configured
            return await handler(request)

        api = SimpleNamespace(
            assistant_content_operations=lambda u: {"ok": True, "owner": u},
        )
        app = web.Application(middlewares=[auth])
        app["api"] = api
        register_agent(app)
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            url = "/api/assistant/agent/content-operations"
            if query_user:
                url += f"?user={query_user}"
            resp = await client.get(url)
            return resp.status, await resp.json()
        finally:
            await client.close()

    # Passwordless local host -> 200
    status, data = await run_client(owner=False, pw_configured=False)
    assert status == 200
    assert data == {"ok": True, "owner": "local-owner"}

    # Passwordless share link (?user=p1) -> 401
    status, _ = await run_client(owner=False, pw_configured=False, query_user="p1")
    assert status == 401

    # Password configured without owner auth -> 401
    status, _ = await run_client(owner=False, pw_configured=True)
    assert status == 401

    # Password configured with owner auth -> 200
    status, data = await run_client(owner=True, pw_configured=True)
    assert status == 200
    assert data["ok"] is True


# ---------------------------------------------------------------------------
# 2. GM /pause and /resume real state transitions + broadcast (P0-16)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gm_pause_and_resume_transitions_state_without_adding_directives(tmp_path: Path):
    registry = GameRegistry(tmp_path)
    key = ("web", "room", "bot")
    inst = GameInstance(game_key=key, gm_uid="gm-1", state=GameState.ACTIVE_ACTION)
    registry.register(inst)

    service = GameMasterService(GameMasterDependencies(
        parse_game_key=lambda gk: tuple(gk.split("|")),
        get_instance=registry.get,
        save_instance=registry.save,
        load_rule=lambda _inst: None,
    ))

    # /pause switches ACTIVE_ACTION -> PAUSED and persists, never queuing a directive
    paused = await service.command("web|room|bot", "/pause")
    assert paused["ok"] is True
    assert paused["kind"] == "pause"
    assert paused["state"] == "paused"
    assert inst.state == GameState.PAUSED
    assert module_hooks.read(inst, module_hooks.GM_DIRECTIVES) == []

    # /pause again while already paused -> rejected
    again = await service.command("web|room|bot", "/pause")
    assert again["ok"] is False
    assert again["error_code"] == "game_already_paused"

    # /resume switches PAUSED -> ACTIVE_ACTION
    resumed = await service.command("web|room|bot", "/resume")
    assert resumed["ok"] is True
    assert resumed["kind"] == "resume"
    assert resumed["state"] == "active_action"
    assert inst.state == GameState.ACTIVE_ACTION
    assert module_hooks.read(inst, module_hooks.GM_DIRECTIVES) == []

    # /resume while not paused -> rejected
    not_paused = await service.command("web|room|bot", "/resume")
    assert not_paused["ok"] is False
    assert not_paused["error_code"] == "game_not_paused"

    # Reject /pause during ACTIVE_JUDGMENT
    inst.state = GameState.ACTIVE_JUDGMENT
    in_judgment = await service.command("web|room|bot", "/pause")
    assert in_judgment["ok"] is False
    assert in_judgment["error_code"] == "cannot_pause_during_judgment"
    assert inst.state == GameState.ACTIVE_JUDGMENT

    # Reject /pause and /resume when ENDED
    inst.state = GameState.ENDED
    pause_ended = await service.command("web|room|bot", "/pause")
    resume_ended = await service.command("web|room|bot", "/resume")
    assert pause_ended["ok"] is False
    assert resume_ended["ok"] is False
    assert resume_ended["error_code"] == "cannot_resume_ended_game"
    assert module_hooks.read(inst, module_hooks.GM_DIRECTIVES) == []


@pytest.mark.asyncio
async def test_gm_command_route_broadcasts_pause_resume_and_accepts_owner(tmp_path: Path):
    registry = GameRegistry(tmp_path)
    key = ("web", "room", "bot")
    inst = GameInstance(game_key=key, gm_uid="gm-1", state=GameState.ACTIVE_ACTION)
    registry.register(inst)
    service = GameMasterService(GameMasterDependencies(
        parse_game_key=lambda gk: tuple(gk.split("|")),
        get_instance=registry.get,
        save_instance=registry.save,
        load_rule=lambda _inst: None,
    ))
    api = SimpleNamespace(
        get_game_instance=lambda gk: registry.get(tuple(gk.split("|"))),
        gm_command=service.command,
    )
    pool = SimpleNamespace(broadcast=AsyncMock())

    # Cross-device authenticated owner with different user_id can run /pause
    req = _fake_request(
        api,
        user_id="device-owner",
        owner_authenticated=True,
        body={"command": "/pause"},
        pool=pool,
    )
    resp = await api_gm_command(req)
    assert resp.status == 200
    payload = _json_body(resp)
    assert payload["ok"] is True and payload["kind"] == "pause"
    pool.broadcast.assert_awaited_once_with(
        "web|room|bot",
        {"type": "game_state_changed", "state": "paused", "kind": "pause"},
    )

    # Preview mode must still be blocked (403)
    preview_req = _fake_request(
        api,
        user_id="p1",
        owner_authenticated=True,
        player_preview=True,
        body={"command": "/resume"},
        pool=pool,
    )
    assert (await api_gm_command(preview_req)).status == 403


# ---------------------------------------------------------------------------
# 3. Dialogue edit/continue invalidates stale story & swipe broadcasts (P0-17 + P1-6)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_edit_and_continue_narration_invalidate_stale_story_and_swipe_stories():
    inst = GameInstance(game_key=("web", "room", "bot"), gm_uid="gm-1", state=GameState.ACTIVE_ACTION)
    inst.log.append({
        "round": 1,
        "gm_response": "Old text",
        "story": {"segments": [{"type": "narration", "text": "Old segment"}]},
        "swipes": ["Old text", "Alt text"],
        "swipe_stories": [
            {"segments": [{"type": "narration", "text": "Old segment"}]},
            {"segments": [{"type": "narration", "text": "Alt segment"}]},
        ],
        "current_swipe": 0,
    })

    saved = []

    async def save(target):
        saved.append(target)

    async def fake_llm_call(**_kwargs):
        return LLMResponse(
            content="Continued prose.",
            narration="Continued prose.",
            state_update=None,
            memory_delta=None,
            info_asymmetry=None,
            plot_update=None,
            total_tokens=10,
            is_narration_only=True,
            provider_used="fake",
        )

    prompt = SimpleNamespace(
        load_swipe_rule_context=lambda _inst, _loader: SimpleNamespace(rule_appendix="", world_data={}),
        compose_gm_prompt=lambda *_args, **_kwargs: "sys",
    )
    gen = SwipeGenerator(
        llm_client=SimpleNamespace(call=fake_llm_call),
        matcher=None,
        prompt=prompt,
        state_applier=None,
        load_world_template=lambda *_a: None,
        ensure_matcher_for_world=lambda *_a: None,
        narrative_max_tokens=600,
        save_instance=save,
    )

    edited = await gen.edit_narration(inst, 1, "Edited text")
    assert edited == "Edited text"
    assert inst.log[0]["gm_response"] == "Edited text"
    assert "story" not in inst.log[0]
    assert inst.log[0]["swipes"][0] == "Edited text"
    assert inst.log[0]["swipe_stories"][0] is None
    assert inst.log[0]["swipe_stories"][1] is not None

    # Restore a stale story on current swipe and verify continue_narration clears it too
    inst.log[0]["story"] = {"segments": [{"type": "narration", "text": "Stale"}]}
    inst.log[0]["swipe_stories"][0] = {"segments": [{"type": "narration", "text": "Stale"}]}
    continued = await gen.continue_narration(inst, 1)
    assert continued == "Edited text\n\nContinued prose."
    assert "story" not in inst.log[0]
    assert inst.log[0]["swipes"][0] == "Edited text\n\nContinued prose."
    assert inst.log[0]["swipe_stories"][0] is None
    assert len(saved) == 2


@pytest.mark.asyncio
async def test_switch_swipe_touches_session_stats_and_broadcasts(tmp_path: Path):
    registry = GameRegistry(tmp_path)
    key = ("web", "room", "bot")
    inst = GameInstance(game_key=key, gm_uid="gm-1", state=GameState.ACTIVE_ACTION)
    inst.log.append({
        "round": 1,
        "gm_response": "First",
        "swipes": ["First", "Second"],
        "current_swipe": 0,
    })
    session_stats.replace_last_activity(inst, "2020-01-01T00:00:00+00:00")
    registry.register(inst)

    pool = SimpleNamespace(broadcast=AsyncMock())
    api = SimpleNamespace(
        get_game_instance=lambda gk: registry.get(tuple(gk.split("|"))),
        save_game_instance=registry.save,
    )
    req = _fake_request(
        api,
        match_info={"game_key": "web|room|bot", "round": "1"},
        body={"swipe_index": 1},
        user_id="other-device",
        owner_authenticated=True,
        pool=pool,
    )
    resp = await api_swipe(req)
    assert resp.status == 200
    assert _json_body(resp)["ok"] is True
    assert inst.log[0]["gm_response"] == "Second"
    assert session_stats.last_activity(inst) != "2020-01-01T00:00:00+00:00"
    pool.broadcast.assert_awaited_once_with(
        "web|room|bot",
        {"type": "swipe_changed", "round": 1, "swipe_index": 1},
    )


# ---------------------------------------------------------------------------
# 4. Cross-device owner GM authorization across routes & services (P0-18a)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cross_device_owner_gm_auth_for_control_bot_maps_routes(tmp_path: Path):
    registry = GameRegistry(tmp_path)
    key = ("web", "room", "bot")
    inst = GameInstance(game_key=key, gm_uid="gm-orig", state=GameState.ACTIVE_ACTION)
    inst.players["p1"] = {"character_name": "Alice"}
    registry.register(inst)

    api = SimpleNamespace(
        get_game_instance=lambda gk: registry.get(tuple(gk.split("|"))),
        save_game_instance=registry.save,
        game_detail=lambda gk: {"gm_uid": "gm-orig"},
        set_economy_reward_policy=AsyncMock(return_value={"ok": True}),
        set_player_away=AsyncMock(return_value={"ok": True}),
        set_player_control=AsyncMock(return_value={"ok": True}),
        set_away_control_policy=AsyncMock(return_value={"ok": True}),
        set_player_access=AsyncMock(return_value={"ok": True}),
        get_bot_bind_token=AsyncMock(return_value={"ok": True, "token": "tok"}),
        bot_binding_status=lambda gk: {"ok": True, "bound": False},
        update_map_background=AsyncMock(return_value={"ok": True}),
    )

    owner_kwargs = {"user_id": "new-device-uid", "owner_authenticated": True}
    preview_kwargs = {"user_id": "p1", "owner_authenticated": True, "player_preview": True}
    player_kwargs = {"user_id": "p2", "owner_authenticated": False}

    # Control routes allow cross-device owner, block player_preview and unrelated player
    cases = [
        (api_set_dice_reveal_mode, {"mode": "click"}, {"game_key": "web|room|bot"}),
        (api_set_luck_timeout, {"seconds": 30}, {"game_key": "web|room|bot"}),
        (api_set_reward_policy, {"mode": "gm_confirm"}, {"game_key": "web|room|bot"}),
        (api_set_player_away, {"away": True}, {"game_key": "web|room|bot", "user_id": "p1"}),
        (api_set_player_control, {"mode": "ai"}, {"game_key": "web|room|bot", "user_id": "p1"}),
        (api_set_away_control_policy, {"away_control_policy": "pause"}, {"game_key": "web|room|bot"}),
        (api_set_player_access, {"open": False}, {"game_key": "web|room|bot"}),
        (api_set_room_password, {"password": "secret"}, {"game_key": "web|room|bot"}),
        (api_get_bind_token, {}, {"game_key": "web|room|bot"}),
        (api_get_bot_binding, None, {"game_key": "web|room|bot"}),
        (api_map_background_update, {"map_background": {"kind": "auto"}}, {"game_key": "web|room|bot"}),
    ]
    for handler, body, match in cases:
        method = "GET" if handler is api_get_bot_binding else "POST"
        ok_resp = await handler(_fake_request(api, match_info=match, body=body, method=method, **owner_kwargs))
        assert ok_resp.status == 200, f"{handler.__name__} failed for cross-device owner: {ok_resp.text}"

        prev_resp = await handler(_fake_request(api, match_info=match, body=body, method=method, **preview_kwargs))
        assert prev_resp.status == 403, f"{handler.__name__} allowed player_preview!"

        non_gm_resp = await handler(_fake_request(api, match_info=match, body=body, method=method, **player_kwargs))
        assert non_gm_resp.status == 403, f"{handler.__name__} allowed non-GM!"


@pytest.mark.asyncio
async def test_cross_device_owner_can_advance_turn_and_preview_cannot(tmp_path: Path):
    registry = GameRegistry(tmp_path)
    key = ("web", "room", "bot")
    inst = GameInstance(game_key=key, gm_uid="gm-orig", state=GameState.ACTIVE_ACTION)
    inst.players["p1"] = {"character_name": "Alice"}
    registry.register(inst)

    deps = TurnDependencies(
        get_instance=registry.get,
        parse_game_key=lambda gk: tuple(gk.split("|")),
        ruleset_registry=RulesetRuntimeRegistry([]),
        load_rule_for_game=lambda _inst: None,
        prepare_round_checks_ai=None,
        prepare_round_checks=lambda _inst: [],
        resolve_pending_dice=AsyncMock(return_value={"ok": True}),
        roll_for_game=lambda _gk: {"ok": True, "value": 10},
        save_instance=registry.save,
        process_round=AsyncMock(return_value=("Narration", None)),
        resolve_luck_decision=AsyncMock(return_value={"ok": True}),
        decline_pending_luck=AsyncMock(return_value={"ok": True}),
    )

    # Service-level check: cross-device owner passes GM gate (reaches "no actions yet" instead of 403)
    res_owner = await advance_round(deps, "web|room|bot", "new-device-uid", force=True, owner_authenticated=True)
    assert res_owner["status"] == 200
    assert res_owner["payload"]["ok"] is False
    assert res_owner["payload"].get("error_code") != "turns_advance_gm_only"

    # Non-GM rejected with 403
    res_player = await advance_round(deps, "web|room|bot", "p1", force=True, owner_authenticated=False)
    assert res_player["status"] == 403
    assert res_player["payload"]["error_code"] == "turns_advance_gm_only"

    # Route-level: player_preview must be passed as is_gm=False and rejected with 403
    api = SimpleNamespace(
        get_game_instance=lambda gk: registry.get(tuple(gk.split("|"))),
        advance_turn=lambda gk, actor_uid, **kw: advance_round(deps, gk, actor_uid, **kw),
    )
    preview_req = _fake_request(
        api,
        user_id="p1",
        owner_authenticated=True,
        player_preview=True,
        body={"force": True},
    )
    resp = await api_advance(preview_req)
    assert resp.status == 403


@pytest.mark.asyncio
async def test_cross_device_owner_manual_roll_lifecycle_and_preview_boundary(tmp_path: Path):
    registry = GameRegistry(tmp_path)
    key = ("web", "room", "bot")
    inst = GameInstance(game_key=key, gm_uid="gm-orig", state=GameState.ACTIVE_ACTION)
    inst.players["p1"] = {"character_name": "Alice"}
    registry.register(inst)

    service = ManualRollService(ManualRollDependencies(
        parse_game_key=lambda gk: tuple(gk.split("|")),
        get_instance=registry.get,
        save_instance=registry.save,
    ))
    api = SimpleNamespace(
        get_game_instance=lambda gk: registry.get(tuple(gk.split("|"))),
        manual_roll_requests=service.list,
        create_manual_roll_request=service.create,
        resolve_manual_roll_request=service.resolve,
        cancel_manual_roll_request=service.cancel,
        quick_manual_roll=service.quick_roll,
    )
    owner_kw = {"user_id": "device-owner", "owner_authenticated": True}
    preview_kw = {"user_id": "p1", "owner_authenticated": True, "player_preview": True}

    # 1. Cross-device owner creates a private roll request for p1
    create_resp = await api_manual_roll_create(_fake_request(
        api,
        body={
            "operation_id": "op-owner-1",
            "run_id": inst.run_id,
            "target_uids": ["p1"],
            "formula": "d20",
            "visibility": "private",
        },
        **owner_kw,
    ))
    assert create_resp.status == 200
    req_id = _json_body(create_resp)["request"]["id"]

    # 2. Cross-device owner can see private roll requests, and also sees private roll targeting p2
    inst.players["p2"] = {"character_name": "Bob"}
    create_p2 = await api_manual_roll_create(_fake_request(
        api,
        body={
            "operation_id": "op-owner-2",
            "run_id": inst.run_id,
            "target_uids": ["p2"],
            "formula": "d20",
            "visibility": "private",
        },
        **owner_kw,
    ))
    assert create_p2.status == 200
    p2_req_id = _json_body(create_p2)["request"]["id"]

    list_owner = await api_manual_roll_list(_fake_request(api, method="GET", **owner_kw))
    assert list_owner.status == 200
    assert {r["id"] for r in _json_body(list_owner)["requests"]} == {req_id, p2_req_id}

    # Previewing p1 must NOT inherit GM visibility to see p2's private roll
    list_preview = await api_manual_roll_list(_fake_request(api, method="GET", **preview_kw))
    assert list_preview.status == 200
    assert {r["id"] for r in _json_body(list_preview)["requests"]} == {req_id}

    # Previewing p1 cannot create or cancel requests
    assert (await api_manual_roll_create(_fake_request(api, body={}, **preview_kw))).status == 403
    assert (await api_manual_roll_cancel(_fake_request(
        api, match_info={"game_key": "web|room|bot", "request_id": req_id}, body={}, **preview_kw,
    ))).status == 403

    # 3. Cross-device owner resolves p1's roll on behalf of GM
    resolve_resp = await api_manual_roll_resolve(_fake_request(
        api,
        match_info={"game_key": "web|room|bot", "request_id": req_id},
        body={"run_id": inst.run_id, "target_uid": "p1"},
        **owner_kw,
    ))
    assert resolve_resp.status == 200
    assert _json_body(resolve_resp)["ok"] is True

    # 4. Cross-device owner cancels p2's pending roll
    cancel_resp = await api_manual_roll_cancel(_fake_request(
        api,
        match_info={"game_key": "web|room|bot", "request_id": p2_req_id},
        body={"run_id": inst.run_id, "reason": "skipped"},
        **owner_kw,
    ))
    assert cancel_resp.status == 200
    assert _json_body(cancel_resp)["request"]["status"] == "cancelled"

    # 5. Cross-device owner can perform a quick roll
    quick_resp = await api_manual_roll_quick(_fake_request(
        api,
        body={"operation_id": "op-quick-1", "run_id": inst.run_id, "formula": "2d6"},
        **owner_kw,
    ))
    assert quick_resp.status == 200
    assert _json_body(quick_resp)["ok"] is True


# ---------------------------------------------------------------------------
# 5. Quick battle accepts 64-hex SHA256 asset_id (P0-18b)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_quick_battle_accepts_64_hex_sha256_asset_id(tmp_path: Path):
    from PIL import Image

    asset_id = "f" * 64
    inst = GameInstance(
        game_key=("web", "quick-64", "bot"),
        world_id="w1",
        rule_id="dnd2024_srd",
        gm_uid="gm-1",
    )
    inst.players["gm-1"] = {"character_name": "Hero"}
    media.replace_map_background(inst, {"kind": "upload", "asset_id": asset_id})

    img_path = tmp_path / f"{asset_id}.webp"
    Image.new("RGB", (1280, 720), color=(10, 20, 30)).save(img_path)

    async def _save(_inst):
        return None

    deps = TacticalSceneOpDependencies(
        get_instance=lambda key: inst if key == "web|quick-64|bot" else None,
        save_instance=_save,
    )
    result = await create_quick_battle_scene(
        deps,
        "web|quick-64|bot",
        Viewer("gm", "gm-1"),
        resolve_background_file=lambda _sel: img_path,
    )
    assert result["ok"] is True
    assert result["has_background"] is True
    assert result["scene"]["background"]["asset_id"] == asset_id
    assert result["scene"]["background"]["source_path"] == f"map-backgrounds/{asset_id}.webp"
    assert result["scene"]["dimensions"]["width"] == 1280
    assert result["scene"]["dimensions"]["height"] == 720


# ---------------------------------------------------------------------------
# 6. run_story generate SSE propagates semantic error_code (P0-18c)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("exc", "expected_code"),
    [
        (ValueError("only a writable free game can create a plan"), "RUN_STORY_PLAN_UNAVAILABLE"),
        (ValueError("stale finale preparation; reload this run"), "RUN_STORY_FINALE_NOT_PREPARED"),
        (ValueError("AI provider is not configured"), "AI_NOT_CONFIGURED"),
        (ValueError("stale run"), "STALE_RUN"),
        (PermissionError("GM only"), "run_story_forbidden"),
        (RuntimeError("unexpected boom"), "run_story_failed"),
    ],
)
async def test_run_story_generate_sse_propagates_expected_errors(exc, expected_code):
    inst = GameInstance(game_key=("web", "room", "bot"), gm_uid="gm-1", state=GameState.ACTIVE_ACTION)

    async def failing_generate(*_args, **_kwargs):
        raise exc

    @web.middleware
    async def identity(request, handler):
        request["user_id"] = "gm-1"
        request["owner_authenticated"] = True
        return await handler(request)

    app = web.Application(middlewares=[identity])
    app["api"] = SimpleNamespace(
        get_game_instance=lambda _key: inst,
        run_story=SimpleNamespace(generate=failing_generate),
    )
    register_run_story(app)
    client = TestClient(TestServer(app))
    await client.start_server()
    try:
        resp = await client.post(
            "/api/games/web|room|bot/run-story/generate/plan",
            json={"token_consent": True, "run_id": inst.run_id},
        )
        assert resp.status == 200
        lines = [json.loads(line) for line in (await resp.text()).splitlines() if line.strip()]
        error_events = [item for item in lines if item.get("type") == "error"]
        assert len(error_events) == 1
        assert error_events[0]["error_code"] == expected_code
        assert error_events[0]["error"]
    finally:
        await client.close()

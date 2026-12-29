"""End-to-end tests for Stage C GM review interception, persistence, and unified settlement."""
from __future__ import annotations

import json
from copy import deepcopy
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.commands.check_planner import DICE_CHECKS_TOOL_NAME
from src.engine.game_instance import GameInstance, GameState
from src.engine.modules import gm_review, progression_state
from src.llm.client import LLMToolResponse
from src.webui.routes import game_query_routes, stage_c_multiplayer
from tests.test_state_consistency_phase4 import _llm_text, _setup_fantasy_game
from webapi_harness import web_api  # noqa: F401


def _build_review_app(api, gm_uid: str):
    class _Pool:
        def __init__(self) -> None:
            self.events: list[tuple[str, dict]] = []

        async def broadcast(self, game_key: str, event: dict) -> None:
            self.events.append((game_key, dict(event)))

    @web.middleware
    async def _auth_mw(request, handler):
        uid = request.query.get("user", "")
        request["user_id"] = uid
        request["owner_authenticated"] = uid == gm_uid
        request["player_preview"] = request.query.get("preview") == "1"
        return await handler(request)

    app = web.Application(middlewares=[_auth_mw])
    pool = _Pool()
    app["api"] = api
    app["connection_pool"] = pool
    app.router.add_get("/api/games/{game_key}", game_query_routes.api_detail)
    app.router.add_get("/api/games/{game_key}/log", game_query_routes.api_log)
    stage_c_multiplayer.register(app)
    return app, pool


async def _add_second_seat(game: GameInstance, uid: str = "player_b", name: str = "Beta") -> None:
    game.players[uid] = {
        "user_id": uid,
        "character_name": name,
        "character_sheet": {
            "character_name": name,
            "hp": 12,
            "max_hp": 12,
            "gold": 10,
            "inventory": [],
            "attributes": {"STR": 10, "DEX": 10, "CON": 10, "INT": 10, "WIS": 10, "CHA": 10},
        },
    }


@pytest.mark.asyncio
async def test_gm_review_intercepts_round_isolates_players_and_approves_once(web_api, tmp_path, monkeypatch):
    api, key, _, llm, game, player_uid = await _setup_fantasy_game(web_api, tmp_path, "GM Review Approve")
    gm_uid = "gm_owner"
    game.gm_uid = gm_uid
    await _add_second_seat(game, "player_b", "Beta")
    # Solo mode so player_uid submitting triggers judgment immediately.
    from src.engine.modules import game_config
    game_config.replace_solo_mode(game, True)

    hp_before = game.get_character_sheet(player_uid)["hp"]
    xp_before = int(game.get_character_sheet(player_uid).get("xp", 0) or 0)
    round_before = progression_state.round_value(game)
    log_before = len(game.log)

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse([{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": []}}], 5, "fake")

    async def fake_call(*args, **kwargs):
        return _llm_text(
            "A hidden dart grazes your shoulder as the secret panel clicks open.",
            [
                f"XP:{player_uid}:25",
                "SCENE:Secret Study",
                f"PRIVATE:{player_uid}:You notice a cipher carved inside the drawer.",
            ],
        )

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    app, pool = _build_review_app(api, gm_uid)
    async with TestClient(TestServer(app)) as client:
        # Enable human_review mode as GM.
        r_mode = await client.post(
            f"/api/games/{key}/gm-review/mode?user={gm_uid}",
            json={"mode": "human_review"},
        )
        assert r_mode.status == 200
        assert (await r_mode.json())["takeover_mode"] == "human_review"

        # Normal player submits action; capture any streamed deltas to ensure ZERO leak.
        streamed_deltas: list[str] = []

        async def on_delta(chunk: str) -> None:
            streamed_deltas.append(chunk)

        submit_res = await api.submit_action(key, player_uid, "Search the antique desk", on_delta=on_delta)
        assert submit_res["status"] == 200
        assert submit_res["payload"]["ok"] is True
        assert submit_res["payload"]["phase"] == "gm_review"
        assert submit_res["payload"]["advanced"] is False
        assert "dart" not in json.dumps(submit_res["payload"], ensure_ascii=False)
        assert streamed_deltas == []

        # State MUST NOT be settled yet.
        assert len(game.log) == log_before
        assert progression_state.round_value(game) == round_before
        assert game.get_character_sheet(player_uid)["hp"] == hp_before
        assert int(game.get_character_sheet(player_uid).get("xp", 0) or 0) == xp_before
        assert api.private_log_for_user(key, player_uid)["messages"] == []

        # Permission isolation: ordinary player cannot access /gm-review or see pending draft in detail/log.
        assert (await client.get(f"/api/games/{key}/gm-review?user={player_uid}")).status == 403
        r_player_detail = await client.get(f"/api/games/{key}?user={player_uid}")
        assert r_player_detail.status == 200
        player_detail = await r_player_detail.json()
        assert player_detail.get("gm_review") is None
        assert "hidden dart" not in json.dumps(player_detail, ensure_ascii=False)
        assert "cipher carved" not in json.dumps(player_detail, ensure_ascii=False)

        # GM CAN see pending draft in both /gm-review and game detail.
        r_gm_review = await client.get(f"/api/games/{key}/gm-review?user={gm_uid}")
        assert r_gm_review.status == 200
        gm_review_data = (await r_gm_review.json())["gm_review"]
        assert gm_review_data["takeover_mode"] == "human_review"
        assert len(gm_review_data["drafts"]) == 1
        draft = gm_review_data["drafts"][0]
        draft_id = draft["draft_id"]
        assert draft["status"] == "pending"
        assert "hidden dart" in draft["public_narration"]
        assert "cipher carved" in draft["private_deliveries"].get(player_uid, "")

        r_gm_detail = await client.get(f"/api/games/{key}?user={gm_uid}")
        assert r_gm_detail.status == 200
        assert (await r_gm_detail.json())["gm_review"]["drafts"][0]["draft_id"] == draft_id

        # Approve draft once -> unified settlement runs (HP deducted, scene updated, private msg stored, log appended).
        r_approve = await client.post(
            f"/api/games/{key}/gm-review/drafts/{draft_id}/decide?user={gm_uid}",
            json={
                "decision": "approve",
                "public_narration": "A concealed needle grazes your sleeve as the secret panel opens.",
            },
        )
        assert r_approve.status == 200
        approve_body = await r_approve.json()
        assert approve_body["ok"] is True
        assert approve_body["already_decided"] is False
        assert approve_body["draft"]["status"] == "approved"
        assert len(game.log) == log_before + 1
        assert "concealed needle" in game.log[-1]["gm_response"]
        assert progression_state.round_value(game) == round_before + 1
        xp_after_first = int(game.get_character_sheet(player_uid).get("xp", 0) or 0)
        assert xp_after_first >= xp_before + 25
        priv_msgs = api.private_log_for_user(key, player_uid)["messages"]
        assert any("cipher carved" in m["text"] for m in priv_msgs)
        assert game.state == GameState.ACTIVE_ACTION

        # Second approve MUST be idempotently rejected with snake_case error code and ZERO duplicate effects!
        r_approve2 = await client.post(
            f"/api/games/{key}/gm-review/drafts/{draft_id}/decide?user={gm_uid}",
            json={"decision": "approve"},
        )
        assert r_approve2.status == 409
        approve2_body = await r_approve2.json()
        assert approve2_body["ok"] is False
        assert approve2_body["error_code"] == "draft_already_resolved"
        assert len(game.log) == log_before + 1
        assert int(game.get_character_sheet(player_uid).get("xp", 0) or 0) == xp_after_first
        assert len(api.private_log_for_user(key, player_uid)["messages"]) == len(priv_msgs)


@pytest.mark.asyncio
async def test_gm_review_reject_leaves_zero_state_residue_and_supports_regenerate(web_api, tmp_path, monkeypatch):
    api, key, _, llm, game, player_uid = await _setup_fantasy_game(web_api, tmp_path, "GM Review Reject")
    gm_uid = "gm_owner"
    game.gm_uid = gm_uid
    from src.engine.modules import game_config
    game_config.replace_solo_mode(game, True)

    hp_before = game.get_character_sheet(player_uid)["hp"]
    inv_before = deepcopy(game.get_character_sheet(player_uid).get("inventory") or [])
    round_before = progression_state.round_value(game)
    log_before = len(game.log)

    prompts_seen: list[str] = []
    call_count = 0

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse([{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": []}}], 5, "fake")

    async def fake_call(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        prompts_seen.append(json.dumps({"args": args, "kwargs": kwargs}, ensure_ascii=False, default=str))
        if call_count == 1:
            return _llm_text(
                "A trap explodes and injures you heavily!",
                [f"XP:{player_uid}:40", "SCENE:Ruined Hall"],
            )
        return _llm_text(
            "You hear a faint click and step back safely before the trap springs.",
            ["SCENE:Quiet Hall"],
        )

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    app, _ = _build_review_app(api, gm_uid)
    async with TestClient(TestServer(app)) as client:
        await client.post(f"/api/games/{key}/gm-review/mode?user={gm_uid}", json={"mode": "human_review"})
        submit_res = await api.submit_action(key, player_uid, "Open the iron chest")
        assert submit_res["payload"]["phase"] == "gm_review"

        draft1 = (await (await client.get(f"/api/games/{key}/gm-review?user={gm_uid}")).json())["gm_review"]["drafts"][0]
        assert draft1["status"] == "pending"
        assert game.get_character_sheet(player_uid).get("inventory") == inv_before

        # Reject draft1 -> ZERO state changes, back to ACTIVE_ACTION.
        r_rej = await client.post(
            f"/api/games/{key}/gm-review/drafts/{draft1['draft_id']}/decide?user={gm_uid}",
            json={"decision": "reject", "reason": "Too lethal"},
        )
        assert r_rej.status == 200
        assert (await r_rej.json())["draft"]["status"] == "rejected"
        assert game.state == GameState.ACTIVE_ACTION
        assert len(game.log) == log_before
        assert progression_state.round_value(game) == round_before
        assert game.get_character_sheet(player_uid)["hp"] == hp_before
        assert list(game.get_character_sheet(player_uid).get("inventory") or []) == inv_before

        # Regenerate with GM review guidance -> stages a brand-new pending draft.
        r_regen = await client.post(
            f"/api/games/{key}/gm-review/regenerate?user={gm_uid}",
            json={"guidance": "Avoid HP damage; make it a tense near-miss."},
        )
        assert r_regen.status == 200
        regen_body = await r_regen.json()
        assert regen_body["ok"] is True
        draft2 = regen_body["draft"]
        assert draft2["draft_id"] != draft1["draft_id"]
        assert draft2["status"] == "pending"
        assert "step back safely" in draft2["public_narration"]
        assert "Avoid HP damage" in prompts_seen[-1]
        assert len(game.log) == log_before

        # Approve draft2 -> settles cleanly with no HP damage!
        r_app2 = await client.post(
            f"/api/games/{key}/gm-review/drafts/{draft2['draft_id']}/decide?user={gm_uid}",
            json={"decision": "approve"},
        )
        assert r_app2.status == 200
        assert len(game.log) == log_before + 1
        assert "step back safely" in game.log[-1]["gm_response"]
        assert game.get_character_sheet(player_uid)["hp"] == hp_before


@pytest.mark.asyncio
async def test_gm_manual_takeover_and_resume_ai(web_api, tmp_path, monkeypatch):
    api, key, _, llm, game, player_uid = await _setup_fantasy_game(web_api, tmp_path, "GM Manual Takeover")
    gm_uid = "gm_owner"
    game.gm_uid = gm_uid
    from src.engine.modules import game_config
    game_config.replace_solo_mode(game, True)

    hp_before = game.get_character_sheet(player_uid)["hp"]
    log_before = len(game.log)
    llm_calls = 0

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse([{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": []}}], 5, "fake")

    async def fake_call(*args, **kwargs):
        nonlocal llm_calls
        llm_calls += 1
        return _llm_text("The AI resumes narration smoothly as the tavern door swings open.", [])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    app, _ = _build_review_app(api, gm_uid)
    async with TestClient(TestServer(app)) as client:
        # Switch to human_full takeover mode.
        r_mode = await client.post(f"/api/games/{key}/gm-review/mode?user={gm_uid}", json={"mode": "human_full"})
        assert r_mode.status == 200

        # Player submits action -> AI MUST NOT run.
        sub = await api.submit_action(key, player_uid, "Knock on the cellar door")
        assert sub["status"] == 200
        assert sub["payload"]["phase"] == "human_takeover"
        assert sub["payload"]["advanced"] is False
        assert llm_calls == 0

        # Non-GM cannot submit manual turn.
        r_forbidden = await client.post(
            f"/api/games/{key}/gm-review/manual-turn?user={player_uid}",
            json={"public_narration": "Unauthorized narration"},
        )
        assert r_forbidden.status == 403

        # GM submits manual turn through the unified settlement boundary.
        r_manual = await client.post(
            f"/api/games/{key}/gm-review/manual-turn?user={gm_uid}",
            json={
                "public_narration": "The keeper himself describes the cellar groaning open.",
                "private_deliveries": {player_uid: "Cold mist smells of brine."},
                "state_update": {"players": {player_uid: {"hp_delta": -2}}},
            },
        )
        assert r_manual.status == 200
        assert (await r_manual.json())["ok"] is True
        assert len(game.log) == log_before + 1
        assert "cellar groaning open" in game.log[-1]["gm_response"]
        assert game.get_character_sheet(player_uid)["hp"] == hp_before - 2
        assert any("smells of brine" in m["text"] for m in api.private_log_for_user(key, player_uid)["messages"])
        assert game.state == GameState.ACTIVE_ACTION

        # Resume AI mode -> next round auto-publishes via AI LLM!
        r_ai = await client.post(f"/api/games/{key}/gm-review/mode?user={gm_uid}", json={"mode": "ai"})
        assert r_ai.status == 200
        sub2 = await api.submit_action(key, player_uid, "Step back into the tavern")
        assert sub2["status"] == 200
        assert sub2["payload"]["advanced"] is True
        assert "AI resumes narration smoothly" in sub2["payload"]["narration"]
        assert llm_calls == 1
        assert len(game.log) == log_before + 2


@pytest.mark.asyncio
async def test_gm_review_persisted_draft_recovers_after_reload(web_api, tmp_path, monkeypatch):
    api, key, _, llm, game, player_uid = await _setup_fantasy_game(web_api, tmp_path, "GM Review Persistence")
    gm_uid = "gm_owner"
    game.gm_uid = gm_uid
    from src.engine.modules import game_config
    game_config.replace_solo_mode(game, True)
    hp_before = game.get_character_sheet(player_uid)["hp"]
    log_before = len(game.log)
    xp_before = int(game.get_character_sheet(player_uid).get("xp", 0) or 0)

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse([{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": []}}], 5, "fake")

    async def fake_call(*args, **kwargs):
        return _llm_text(
            "The spectral hand brushes your brow.",
            [f"XP:{player_uid}:15", f"PRIVATE:{player_uid}:A memory surfaces."],
        )

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    gm_review.set_takeover_mode(game, "human_review")
    await api.save_game_instance(game)

    sub = await api.submit_action(key, player_uid, "Touch the mirror")
    assert sub["payload"]["phase"] == "gm_review"
    pending_before = gm_review.project_for_gm(game)["drafts"]
    assert len(pending_before) == 1
    draft_id = pending_before[0]["draft_id"]

    # Simulate real server restart/reload from persisted disk state via registry.recover_all().
    registry = api._handler.registry
    registry._instances.clear()
    recovered = await registry.recover_all()
    assert len(recovered) >= 1
    reloaded = api.get_game_instance(key)
    assert reloaded is not None and reloaded is not game

    # Reloaded draft is visible to GM, hidden from player, and still settles cleanly on approve!
    assert reloaded.state == GameState.ACTIVE_JUDGMENT
    gm_proj = gm_review.project_for_gm(reloaded)
    assert gm_proj["takeover_mode"] == "human_review"
    assert len(gm_proj["drafts"]) == 1
    assert gm_proj["drafts"][0]["draft_id"] == draft_id
    assert gm_proj["drafts"][0]["status"] == "pending"

    player_detail = api.game_detail(key, player_uid, viewer_is_gm=False)
    assert player_detail["gm_review"] is None
    assert "spectral hand" not in json.dumps(player_detail, ensure_ascii=False)

    res = await api.decide_gm_draft(key, draft_id, decision="approve")
    assert res["status"] == 200
    assert res["payload"]["ok"] is True
    assert len(reloaded.log) == log_before + 1
    assert "spectral hand" in reloaded.log[-1]["gm_response"]
    assert int(reloaded.get_character_sheet(player_uid).get("xp", 0) or 0) >= xp_before + 15
    assert any("memory surfaces" in m["text"] for m in api.private_log_for_user(key, player_uid)["messages"])

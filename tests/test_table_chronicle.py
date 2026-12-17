"""Tests for ruleset-agnostic table_chronicle module and HTTP routes."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.engine.game_instance import GameInstance
from src.engine.modules import narrative_notes, table_chronicle
from src.webui.routes.table_chronicle import register


def _make_instance() -> GameInstance:
    inst = GameInstance(game_key=("web", "c1", "bot"), gm_uid="gm")
    inst.log = [
        {"round": 1, "gm_response": "Rain patters against the tavern glass.", "swipes": ["Rain patters against the tavern glass."], "current_swipe": 0},
    ]
    return inst


def test_table_chronicle_pins_budget_director_and_backstory():
    inst = _make_instance()
    pin = table_chronicle.add_pin(inst, text="Swore an oath to protect Silverbrook.", round_num=1, created_by="gm")
    assert pin["id"].startswith("pin_")
    assert table_chronicle.total_pin_tokens(inst) > 0

    with pytest.raises(ValueError, match="pin_budget_exceeded"):
        for idx in range(30):
            table_chronicle.add_pin(inst, text=("重要伏笔" * 120) + str(idx), round_num=1)

    assert table_chronicle.remove_pin(inst, pin["id"]) is True
    assert table_chronicle.remove_pin(inst, "missing") is False

    steer = table_chronicle.arm_director_steer(inst, preset="clue", text="Reveal a bloodstained ledger.", armed_by="gm")
    assert steer["preset"] == "clue"
    assert table_chronicle.projection(inst, is_gm=False)["director"] == {"armed": True}
    assert table_chronicle.projection(inst, is_gm=True)["director"]["text"] == "Reveal a bloodstained ledger."

    consumed = table_chronicle.consume_director_steer(inst)
    assert consumed is not None and consumed["preset"] == "clue"
    assert table_chronicle.director_steer(inst) is None

    bg = table_chronicle.set_party_backstory(inst, text="Met during the flood of 1924.", updated_by="p1")
    assert bg["text"] == "Met during the flood of 1924."

    table_chronicle.record_context_trace(inst, {"prompt_tokens": 500, "limit_tokens": 16000})
    assert table_chronicle.last_context_trace(inst)["prompt_tokens"] == 500


@pytest.mark.asyncio
async def test_table_chronicle_routes_enforce_gm_and_roundtrip():
    inst = _make_instance()
    inst.players["p1"] = SimpleNamespace(user_id="p1", character_name="Aria", character_sheet={})
    saved: list[GameInstance] = []

    class StubApi:
        def get_game_instance(self, gk: str):
            return inst if gk == "web|c1|bot" else None

        async def save_game_instance(self, target):
            saved.append(target)

        async def continue_round_narration(self, target, round_num: int):
            target.log[-1]["gm_response"] += "\n\nA shadow crosses the door."
            return target.log[-1]["gm_response"]

        async def edit_round_narration(self, target, round_num: int, text: str):
            target.log[-1]["gm_response"] = text
            return text

        async def draft_party_backstory(self, target, current: str = ""):
            return "Bound together by a missing lantern."

    @web.middleware
    async def auth_mw(request: web.Request, handler):
        role = request.headers.get("X-Role", "gm")
        request["user_id"] = "gm" if role == "gm" else "p1"
        request["owner_authenticated"] = role == "gm"
        return await handler(request)

    app = web.Application(middlewares=[auth_mw])
    app["api"] = StubApi()
    register(app)

    async with TestClient(TestServer(app)) as client:
        # GM adds pin and fact
        r_pin = await client.post("/api/games/web|c1|bot/pins", json={"text": "The innkeeper fears bells.", "round": 1})
        assert r_pin.status == 200
        pin_id = (await r_pin.json())["pin"]["id"]

        r_fact = await client.post("/api/games/web|c1|bot/facts", json={"text": "Bridge to the north collapsed.", "round": 1})
        assert r_fact.status == 200
        assert any(f.get("content") == "Bridge to the north collapsed." for f in narrative_notes.key_facts(inst))

        # Player cannot arm director or read full director text
        r_arm_denied = await client.post("/api/games/web|c1|bot/director", headers={"X-Role": "player"}, json={"preset": "twist"})
        assert r_arm_denied.status == 403

        r_arm = await client.post("/api/games/web|c1|bot/director", json={"preset": "twist", "text": "An ally is a spy."})
        assert r_arm.status == 200
        r_dir_player = await client.get("/api/games/web|c1|bot/director", headers={"X-Role": "player"})
        assert await r_dir_player.json() == {"ok": True, "armed": True}

        # Continue & Edit narration
        r_cont = await client.post("/api/games/web|c1|bot/rounds/1/continue")
        assert r_cont.status == 200
        assert "shadow crosses" in (await r_cont.json())["narration"]

        r_edit = await client.patch("/api/games/web|c1|bot/rounds/1/narration", json={"text": "Corrected prose."})
        assert r_edit.status == 200
        assert (await r_edit.json())["narration"] == "Corrected prose."

        # Party backstory draft + save
        r_draft = await client.post("/api/games/web|c1|bot/party-backstory", headers={"X-Role": "player"}, json={"action": "draft"})
        assert r_draft.status == 200
        assert (await r_draft.json())["text"] == "Bound together by a missing lantern."

        r_save = await client.post("/api/games/web|c1|bot/party-backstory", headers={"X-Role": "player"}, json={"action": "save", "text": "Shared origin."})
        assert r_save.status == 200
        assert table_chronicle.party_backstory_view(inst)["text"] == "Shared origin."

        # Delete pin & clear director
        assert (await client.delete("/api/games/web|c1|bot/pins", json={"pin_id": pin_id})).status == 200
        assert (await client.delete("/api/games/web|c1|bot/director")).status == 200
        assert saved

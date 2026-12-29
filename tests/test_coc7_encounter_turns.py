"""Issue #1515 regression tests: CoC 7e Combat turn/defense state machine, Chase AP/rounds, and HTTP permissions."""
from __future__ import annotations

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.rules.rule_system import RuleSystem
from src.rulesets.coc7.runtime import Coc7AdvancedRuntime
from src.webui.access_control import WebAccessControl
from src.webui.routes import coc7_stage_b, stage_d_systems


def _make_inst() -> tuple[GameInstance, Coc7AdvancedRuntime]:
    rule = RuleSystem({
        "rule_id": "coc7_advanced_test",
        "name": "CoC 7e Advanced",
        "gm_title": "Keeper",
        "dice_system": "d100",
        "has_sanity": True,
        "has_luck": True,
    })
    rt = Coc7AdvancedRuntime()
    inst = GameInstance("coc7-enc-test", rule.rule_id, "gm_owner")
    inst.gm_uid = "gm_owner"
    inst.state = GameState.ACTIVE_JUDGMENT
    rt.bind_game(inst, rule, "zh-CN")
    inst.players["player_fast"] = {
        "user_id": "player_fast",
        "character_name": "Fast Investigator",
        "character_sheet": {
            "character_id": "c_fast",
            "attributes": {"STR": 55, "CON": 60, "SIZ": 55, "DEX": 75, "INT": 70, "POW": 60, "EDU": 70},
            "derived": {"mov": 8},
            "hp": 12,
            "max_hp": 12,
            "mp": 12,
            "max_mp": 12,
            "sanity": 60,
            "max_sanity": 99,
            "luck": 55,
            "skills": [
                {"key": "fighting_brawl", "name": "Fighting (Brawl)", "value": 60},
                {"key": "dodge", "name": "Dodge", "value": 45},
                {"key": "firearms_handgun", "name": "Handgun", "value": 55},
                {"key": "climb", "name": "Climb", "value": 50},
            ],
        },
    }
    inst.players["player_slow"] = {
        "user_id": "player_slow",
        "character_name": "Slow Investigator",
        "character_sheet": {
            "character_id": "c_slow",
            "attributes": {"STR": 50, "CON": 55, "SIZ": 50, "DEX": 40, "INT": 65, "POW": 55, "EDU": 65},
            "derived": {"mov": 8},
            "hp": 10,
            "max_hp": 10,
            "mp": 11,
            "max_mp": 11,
            "sanity": 55,
            "max_sanity": 99,
            "luck": 50,
            "skills": [
                {"key": "fighting_brawl", "name": "Fighting (Brawl)", "value": 50},
                {"key": "dodge", "name": "Dodge", "value": 30},
            ],
        },
    }
    return inst, rt


def _make_app(inst: GameInstance) -> web.Application:
    class _StubApi:
        def get_game_instance(self, gk: str):
            return inst if gk == inst.game_key else None

        async def save_game_instance(self, _inst):
            return None

    @web.middleware
    async def _auth_mw(request: web.Request, handler):
        uid = request.query.get("user", "")
        request["user_id"] = uid
        request["owner_authenticated"] = uid == "gm_owner"
        request["player_preview"] = request.query.get("preview") == "1"
        return await handler(request)

    app = web.Application(middlewares=[_auth_mw])
    app["api"] = _StubApi()
    coc7_stage_b.register(app)
    stage_d_systems.register(app)
    return app


def test_repro1_combat_preemptive_attack_blocked_and_defender_responds():
    """Issue #1515 Repro 1: lower-DEX actor cannot preempt higher-DEX actor; melee uses defender response."""
    inst, rt = _make_inst()
    cbt = rt.start_combat(inst, [
        {"actor_id": "player_fast", "side": "player"},
        {"actor_id": "player_slow", "side": "player"},
    ])
    assert cbt["turn_order"] == ["player_fast", "player_slow"]
    assert cbt["round"] == 1
    assert cbt["current_actor_id"] == "player_fast"

    # Lower-DEX actor attempts two preemptive melee strikes -> both rejected, state stays Round 1 / player_fast!
    for _ in range(2):
        res = rt.declare_melee(
            inst,
            attacker_id="player_slow",
            defender_id="player_fast",
            attacker_skill=50,
            attacker_roll=20,
        )
        assert res["ok"] is False and res["reason"] == "not_actor_turn"
        view = rt.gameplay_view(inst, viewer_id="gm_owner", viewer_is_gm=True)["combat"]
        assert view["round"] == 1 and view["current_actor_id"] == "player_fast"

    # Higher-DEX actor declares melee -> pending_defense opens for defender (player_slow).
    decl = rt.declare_melee(
        inst,
        attacker_id="player_fast",
        defender_id="player_slow",
        attacker_skill=60,
        attacker_roll=30,
        attacker_damage=4,
    )
    assert decl["ok"] is True and decl["awaiting_defense"] is True

    # While defense is pending, attacker cannot act again and non-defender cannot respond.
    blocked_again = rt.pass_combat_turn(inst, actor_id="player_fast")
    assert blocked_again["ok"] is False and blocked_again["reason"] == "defense_pending"
    wrong_def = rt.defend_melee(inst, defender_id="player_fast", defense_mode="dodge", defender_roll=10)
    assert wrong_def["ok"] is False and wrong_def["reason"] == "not_defender"

    # Projections show actions ONLY to defender while defense is pending.
    fast_view = rt.gameplay_view(inst, viewer_id="player_fast", viewer_is_gm=False)["combat"]
    slow_view = rt.gameplay_view(inst, viewer_id="player_slow", viewer_is_gm=False)["combat"]
    assert fast_view["viewer_role"] == "waiting" and fast_view["available_actions"] == []
    assert slow_view["viewer_role"] == "defending"
    assert [a["action"] for a in slow_view["available_actions"]] == ["combat_defend"]

    # Defender responds with Fight Back and beats attacker (Extreme 5 <= 10 vs Regular 30 <= 60) -> counter-attack!
    settled = rt.defend_melee(
        inst,
        defender_id="player_slow",
        defense_mode="fight_back",
        defender_skill=50,
        defender_roll=5,
        defender_damage=3,
    )
    assert settled["ok"] is True
    assert settled["winner"] == "defender_counter"
    assert inst.get_character_sheet("player_fast")["hp"] == 9
    assert settled["next_actor_id"] == "player_slow" and settled["next_round"] == 1

    # Now player_slow passes -> Round advances to 2, back to player_fast!
    after_pass = rt.pass_combat_turn(inst, actor_id="player_slow")
    assert after_pass["next_round"] == 2 and after_pass["next_actor_id"] == "player_fast"


def test_repro2_chase_single_ap_cannot_move_twice_and_replenishes_next_round():
    """Issue #1515 Repro 2: 1-AP runner cannot move twice in same round; AP deducts & replenishes on round wrap."""
    inst, rt = _make_inst()
    chs = rt.start_chase(
        inst,
        mode="on_foot",
        track_length=6,
        participants=[
            {"actor_id": "player_fast", "role": "quarry", "mov": 8, "dex": 75, "position": 2},
            {"actor_id": "hound", "role": "pursuer", "mov": 9, "dex": 60, "position": 0},
        ],
    )
    assert chs["turn_order"] == ["player_fast", "hound"]
    assert chs["participants"]["player_fast"]["action_points"] == 1
    assert chs["participants"]["player_fast"]["max_action_points"] == 1
    assert chs["participants"]["hound"]["action_points"] == 2
    assert chs["participants"]["hound"]["max_action_points"] == 2

    # First 1-step move spends the 1 AP and advances turn to hound.
    m1 = rt.move_chase(inst, actor_id="player_fast", steps=1)
    assert m1["ok"] is True
    assert m1["new_position"] == 3
    assert m1["ap_spent"] == 1
    assert m1["action_points_remaining"] == 0
    assert m1["next_actor_id"] == "hound"

    # Second 1-step move in the same round is REJECTED! Position stays 3, AP stays 0.
    m2 = rt.move_chase(inst, actor_id="player_fast", steps=1)
    assert m2["ok"] is False and m2["reason"] == "not_actor_turn"
    state_mid = rt.gameplay_view(inst, viewer_id="gm_owner", viewer_is_gm=True)["chase"]
    assert state_mid["participants"]["player_fast"]["position"] == 3
    assert state_mid["participants"]["player_fast"]["action_points"] == 0

    # Hound (2 AP) spends 1 AP, then tries to spend 2 AP -> rejected (insufficient_action_points)!
    h1 = rt.move_chase(inst, actor_id="hound", steps=1)
    assert h1["ok"] is True and h1["new_position"] == 1 and h1["action_points_remaining"] == 1
    assert h1["next_actor_id"] == "hound"  # still has 1 AP remaining
    h_over = rt.move_chase(inst, actor_id="hound", steps=2)
    assert h_over["ok"] is False and h_over["reason"] == "insufficient_action_points"

    # Hound spends its remaining 1 AP -> Round wraps to 2 and BOTH participants replenish AP!
    h2 = rt.move_chase(inst, actor_id="hound", steps=1)
    assert h2["ok"] is True and h2["new_position"] == 2 and h2["round_replenished"] is True
    assert h2["next_round"] == 2 and h2["next_actor_id"] == "player_fast"

    r2 = rt.gameplay_view(inst, viewer_id="gm_owner", viewer_is_gm=True)["chase"]
    assert r2["round"] == 2
    assert r2["participants"]["player_fast"]["action_points"] == 1
    assert r2["participants"]["hound"]["action_points"] == 2


@pytest.mark.asyncio
async def test_http_encounter_player_turn_actions_defense_and_security():
    """HTTP end-to-end: GM starts/ends, seated players act in turn & respond to melee, anti-cheat enforced."""
    inst, _rt = _make_inst()
    app = _make_app(inst)

    # Confirm share_endpoint_kind allows seated players to POST /coc7/encounter
    class _FakeReq:
        method = "POST"
        path = "/api/games/coc7-enc-test/coc7/encounter"

    assert WebAccessControl.share_endpoint_kind(_FakeReq()) == "seat"  # type: ignore[arg-type]

    async with TestClient(TestServer(app)) as client:
        # 1. Player cannot start combat (403 gm_only)
        p_start = await client.post(
            "/api/games/coc7-enc-test/coc7/encounter?user=player_fast",
            json={"action": "combat_start", "payload": {"participants": [{"actor_id": "player_fast"}, {"actor_id": "cultist", "side": "enemy"}]}},
        )
        assert p_start.status == 403

        # 2. GM starts combat: player_fast (DEX 75) vs cultist (DEX 50)
        gm_start = await client.post(
            "/api/games/coc7-enc-test/coc7/encounter?user=gm_owner",
            json={
                "action": "combat_start",
                "payload": {
                    "participants": [
                        {"actor_id": "player_fast", "side": "player", "ammo": 1, "max_ammo": 6},
                        {"actor_id": "cultist", "name": "Cultist", "side": "enemy", "dex": 50, "hp": 10, "max_hp": 10},
                    ],
                },
            },
        )
        assert gm_start.status == 200
        start_body = await gm_start.json()
        assert start_body["coc7"]["combat"]["current_actor_id"] == "player_fast"

        # 3. Preview mode cannot submit player action (403)
        prev = await client.post(
            "/api/games/coc7-enc-test/coc7/encounter?user=player_fast&preview=1",
            json={"action": "combat_pass", "payload": {}},
        )
        assert prev.status == 403

        # 4. Seated player declares melee; client-injected defense_mode is ignored (must wait for defender!)
        atk = await client.post(
            "/api/games/coc7-enc-test/coc7/encounter?user=player_fast",
            json={
                "action": "combat_melee",
                "payload": {"defender_id": "cultist", "defense_mode": "dodge", "attacker_roll": 1},
            },
        )
        assert atk.status == 200
        atk_body = await atk.json()
        assert atk_body["result"]["awaiting_defense"] is True
        assert atk_body["coc7"]["combat"]["pending_defense"]["defender_id"] == "cultist"

        # 5. Player cannot answer Cultist's defense prompt (409 not_defender)
        hijack = await client.post(
            "/api/games/coc7-enc-test/coc7/encounter?user=player_fast",
            json={"action": "combat_defend", "payload": {"defender_id": "cultist", "defense_mode": "dodge"}},
        )
        assert hijack.status == 409
        assert (await hijack.json())["error_code"] == "not_defender"

        # 6. GM resolves Cultist's defense response -> turn advances to Cultist
        gm_def = await client.post(
            "/api/games/coc7-enc-test/coc7/encounter?user=gm_owner",
            json={"action": "combat_defend", "payload": {"defender_id": "cultist", "defense_mode": "dodge", "defender_roll": 90}},
        )
        assert gm_def.status == 200
        assert (await gm_def.json())["coc7"]["combat"]["current_actor_id"] == "cultist"

        # 7. Cultist (GM) attacks player_fast without defense_mode -> player_fast gets pending defense prompt!
        c_atk = await client.post(
            "/api/games/coc7-enc-test/coc7/encounter?user=gm_owner",
            json={"action": "combat_melee", "payload": {"attacker_id": "cultist", "defender_id": "player_fast", "attacker_roll": 40}},
        )
        assert c_atk.status == 200
        assert (await c_atk.json())["result"]["awaiting_defense"] is True

        # 8. Seated player_fast responds with Dodge -> settles and advances to Round 2 / player_fast!
        p_def = await client.post(
            "/api/games/coc7-enc-test/coc7/encounter?user=player_fast",
            json={"action": "combat_defend", "payload": {"defense_mode": "dodge"}},
        )
        assert p_def.status == 200
        p_def_body = await p_def.json()
        assert p_def_body["coc7"]["combat"]["round"] == 2
        assert p_def_body["coc7"]["combat"]["current_actor_id"] == "player_fast"

        # 9. Reload action restores ammo to max_ammo (6) and advances turn
        reloaded = await client.post(
            "/api/games/coc7-enc-test/coc7/encounter?user=player_fast",
            json={"action": "combat_reload", "payload": {}},
        )
        assert reloaded.status == 200
        assert (await reloaded.json())["coc7"]["combat"]["participants"]["player_fast"]["ammo"] == 6

        # 10. GM ends combat
        ended = await client.post(
            "/api/games/coc7-enc-test/coc7/encounter?user=gm_owner",
            json={"action": "combat_end", "payload": {}},
        )
        assert ended.status == 200
        assert (await ended.json())["coc7"]["combat"]["active"] is False

        # 11. HTTP Chase: GM starts, player_fast moves 1 step (uses 1 AP), second move rejected (409)
        ch_start = await client.post(
            "/api/games/coc7-enc-test/coc7/encounter?user=gm_owner",
            json={
                "action": "chase_start",
                "payload": {
                    "mode": "on_foot",
                    "track_length": 5,
                    "participants": [
                        {"actor_id": "player_fast", "role": "quarry", "position": 3},
                        {"actor_id": "cultist", "name": "Cultist", "role": "pursuer", "mov": 8, "dex": 50, "position": 0},
                    ],
                },
            },
        )
        assert ch_start.status == 200
        m1 = await client.post(
            "/api/games/coc7-enc-test/coc7/encounter?user=player_fast",
            json={"action": "chase_move", "payload": {"steps": 1}},
        )
        assert m1.status == 200
        assert (await m1.json())["coc7"]["chase"]["participants"]["player_fast"]["position"] == 4
        m2 = await client.post(
            "/api/games/coc7-enc-test/coc7/encounter?user=player_fast",
            json={"action": "chase_move", "payload": {"steps": 1}},
        )
        assert m2.status == 409


def test_adversarial_edge_cases_stabilize_chase_roles_and_zero_hp_death():
    inst, rt = _make_inst()
    # 1. Chase without both pursuer and quarry is rejected.
    with pytest.raises(ValueError, match="pursuer and one quarry"):
        rt.start_chase(
            inst,
            mode="on_foot",
            track_length=5,
            participants=[
                {"actor_id": "player_fast", "role": "quarry", "mov": 8, "position": 2},
                {"actor_id": "player_slow", "role": "quarry", "mov": 8, "position": 1},
            ],
        )

    # 2. Boolean steps rejected in chase_move.
    rt.start_chase(
        inst,
        mode="on_foot",
        track_length=5,
        participants=[
            {"actor_id": "player_fast", "role": "quarry", "mov": 8, "dex": 75, "position": 2},
            {"actor_id": "hound", "role": "pursuer", "mov": 9, "dex": 50, "position": 0},
        ],
    )
    with pytest.raises(ValueError, match="integer"):
        rt.move_chase(inst, actor_id="player_fast", steps=True)

    # 3. Stabilize on non-dying target fails without wasting turn; 0-HP instant death still marks deceased.
    rt.start_combat(inst, [
        {"actor_id": "player_fast", "side": "player", "dex": 75},
        {"actor_id": "cultist", "side": "enemy", "dex": 80, "hp": 10, "max_hp": 10},
    ])
    bad_stab = rt.stabilize_combatant(inst, actor_id="cultist", target_id="player_fast", check_passed=True)
    assert bad_stab["ok"] is False and bad_stab["reason"] == "target_not_dying"
    assert rt.gameplay_view(inst, viewer_id="gm_owner", viewer_is_gm=True)["combat"]["current_actor_id"] == "cultist"

    # Drop player_fast to 0 HP (not dead, dying), then hit for >= max_hp (12) -> must mark deceased on sheet!
    rt.resolve_melee(
        inst, attacker_id="cultist", defender_id="player_fast", defense_mode="fight_back",
        attacker_skill=60, defender_skill=40, attacker_roll=20, defender_roll=90,
        attacker_damage=6, con_value=60, con_roll=80,
    )
    rt.resolve_melee(
        inst, attacker_id="cultist", defender_id="player_fast", defense_mode="fight_back",
        attacker_skill=60, defender_skill=40, attacker_roll=20, defender_roll=90,
        attacker_damage=6,
    )
    assert inst.get_character_sheet("player_fast")["hp"] == 0
    assert not inst.is_dead("player_fast")
    rt.resolve_melee(
        inst, attacker_id="cultist", defender_id="player_fast", defense_mode="fight_back",
        attacker_skill=60, defender_skill=40, attacker_roll=20, defender_roll=90,
        attacker_damage=12,
    )
    assert inst.is_dead("player_fast")

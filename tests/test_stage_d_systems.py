"""Comprehensive Stage D tests: CoC 7e Combat, Chase, Mythos, Puzzles, and Personal Epilogue."""
from __future__ import annotations

import asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.engine.modules import investigation, perception, personal_epilogue, puzzles
from src.rules.rule_system import RuleSystem
from src.rulesets.coc7.runtime import Coc7AdvancedRuntime
from src.webui.routes import stage_d_systems


def _make_inst() -> tuple[GameInstance, Coc7AdvancedRuntime]:
    rule = RuleSystem({
        "rule_id": "coc7_advanced_test",
        "name": "CoC 7e Advanced Test",
        "gm_title": "Keeper",
        "dice_system": "d100",
        "has_sanity": True,
        "has_luck": True,
    })
    rt = Coc7AdvancedRuntime()
    inst = GameInstance("stage-d-test", rule.rule_id, "gm_owner")
    inst.gm_uid = "gm_owner"
    inst.state = GameState.ACTIVE_JUDGMENT
    rt.bind_game(inst, rule, "en")
    inst.players["player_a"] = {
        "user_id": "player_a",
        "character_name": "Alpha",
        "character_sheet": {
            "character_id": "c_a",
            "attributes": {"STR": 55, "CON": 60, "SIZ": 60, "DEX": 65, "APP": 50, "INT": 70, "POW": 50, "EDU": 75},
            "hp": 12,
            "max_hp": 12,
            "mp": 10,
            "max_mp": 10,
            "sanity": 50,
            "max_sanity": 99,
            "luck": 55,
            "skills": [
                {"id": "cthulhu_mythos", "key": "cthulhu_mythos", "name": "Cthulhu Mythos", "value": 0},
            ],
        },
    }
    inst.players["player_b"] = {
        "user_id": "player_b",
        "character_name": "Beta",
        "character_sheet": {
            "character_id": "c_b",
            "attributes": {"STR": 50, "CON": 50, "SIZ": 50, "DEX": 50, "APP": 55, "INT": 65, "POW": 55, "EDU": 70},
            "hp": 10,
            "max_hp": 10,
            "mp": 11,
            "max_mp": 11,
            "sanity": 55,
            "max_sanity": 99,
            "luck": 45,
            "skills": [],
        },
    }
    return inst, rt


def test_d1_combat_initiative_fight_back_dodge_firearms_and_major_wound():
    inst, rt = _make_inst()
    cbt = rt.start_combat(inst, [
        {"actor_id": "player_a", "name": "Alpha", "side": "player", "dex": 55, "firearm_ready": True, "hp": 12, "max_hp": 12, "ammo": 2, "malfunction": 98},
        {"actor_id": "cultist", "name": "Cultist", "side": "enemy", "dex": 70, "firearm_ready": False, "hp": 10, "max_hp": 10},
    ])
    # Ready firearm adds +50 DEX (55+50=105 > 70) -> Alpha acts first!
    assert cbt["turn_order"] == ["player_a", "cultist"]
    assert cbt["current_actor_id"] == "player_a"

    # Preemptive attack by slower Cultist is rejected while it is Alpha's turn.
    preemptive = rt.resolve_melee(
        inst, attacker_id="cultist", defender_id="player_a",
        attacker_skill=50, defender_skill=50, defense_mode="dodge",
        attacker_roll=40, defender_roll=45, attacker_damage=4,
    )
    assert preemptive["ok"] is False and preemptive["reason"] == "not_actor_turn"

    # Round 1 Turn 1 (Alpha): Firearm malfunction on roll >= 98 jams weapon, consumes ammo, advances turn to Cultist.
    jam = rt.resolve_firearm(
        inst, attacker_id="player_a", defender_id="cultist", firearm_skill=60, roll_value=98,
    )
    assert jam["malfunctioned"] is True
    assert jam["ammo_remaining"] == 1
    assert jam["next_actor_id"] == "cultist"

    # Round 1 Turn 2 (Cultist): Dodge wins tie (both regular success: 40 <= 50 and 45 <= 50).
    dodge_tie = rt.resolve_melee(
        inst, attacker_id="cultist", defender_id="player_a",
        attacker_skill=50, defender_skill=50, defense_mode="dodge",
        attacker_roll=40, defender_roll=45, attacker_damage=4,
    )
    assert dodge_tie["winner"] == "defender_dodged"
    assert dodge_tie["next_round"] == 2 and dodge_tie["next_actor_id"] == "player_a"

    # Round 2 Turn 1 (Alpha): Jammed firearm is rejected without losing turn; Alpha passes turn.
    blocked = rt.resolve_firearm(
        inst, attacker_id="player_a", defender_id="cultist", firearm_skill=60, roll_value=10,
    )
    assert blocked["ok"] is False and blocked["reason"] == "weapon_jammed"
    passed = rt.pass_combat_turn(inst, actor_id="player_a")
    assert passed["ok"] is True and passed["next_actor_id"] == "cultist"

    # Round 2 Turn 2 (Cultist): Fight Back loses tie to attacker (attacker wins equal rank!).
    fb_tie = rt.resolve_melee(
        inst, attacker_id="cultist", defender_id="player_a",
        attacker_skill=50, defender_skill=50, defense_mode="fight_back",
        attacker_roll=40, defender_roll=45, attacker_damage=6, con_value=60, con_roll=80,
    )
    assert fb_tie["winner"] == "attacker"
    assert fb_tie["damage_report"]["major_wound"] is True
    assert fb_tie["damage_report"]["unconscious"] is True  # failed CON 80 > 60
    # Alpha is now unconscious -> Round 3 skips Alpha directly to Cultist!
    assert fb_tie["next_round"] == 3 and fb_tie["next_actor_id"] == "cultist"

    assert inst.get_character_sheet("player_a")["hp"] == 6
    assert rt.resolve_melee(
        inst, attacker_id="player_a", defender_id="cultist", defense_mode="dodge",
        attacker_skill=50, defender_skill=50,
    )["reason"] == "attacker_incapacitated"

    # Round 3 (Cultist): Second blow drops unconscious Alpha to 0 HP with Major Wound -> Dying -> First Aid stabilizes!
    dying_hit = rt.resolve_melee(
        inst, attacker_id="cultist", defender_id="player_a",
        attacker_skill=50, defender_skill=50, defense_mode="fight_back",
        attacker_roll=20, defender_roll=90, attacker_damage=6,
    )
    assert dying_hit["damage_report"]["dying"] is True
    stab = rt.stabilize_combatant(inst, target_id="player_a", check_passed=True)
    assert stab["ok"] is True and stab["target"]["dying"] is False and stab["target"]["stabilized"] is True

    ended = rt.finish_combat_encounter(inst)
    assert ended["active"] is False
    assert inst.get_character_sheet("player_a")["hp"] == 1


def test_d2_chase_on_foot_hazards_escape_and_capture():
    inst, rt = _make_inst()
    chs = rt.start_chase(
        inst,
        mode="on_foot",
        track_length=5,
        participants=[
            {"actor_id": "pursuer", "role": "pursuer", "mov": 9, "dex": 50, "position": 0},
            {"actor_id": "player_a", "role": "quarry", "mov": 8, "dex": 65, "position": 3},
        ],
        hazards={4: {"label": "Locked Fence", "skill_key": "climb", "difficulty": "regular"}},
    )
    assert chs["participants"]["pursuer"]["action_points"] == 2
    assert chs["participants"]["player_a"]["action_points"] == 1
    assert chs["turn_order"] == ["player_a", "pursuer"]

    # Round 1 (player_a): Quarry fails fence hazard -> stays at slot 3, spends 1 AP, turn moves to pursuer.
    m1 = rt.move_chase(inst, actor_id="player_a", steps=1, hazard_skill_value=50, hazard_roll=80)
    assert m1["new_position"] == 3 and m1["hazard"]["passed"] is False and m1["action_points_remaining"] == 0
    assert m1["next_actor_id"] == "pursuer"

    # Same-round duplicate move by player_a is rejected!
    dup = rt.move_chase(inst, actor_id="player_a", steps=1)
    assert dup["ok"] is False and dup["reason"] == "not_actor_turn"

    # Pursuer moves 1 step then passes -> Round 2 starts with AP replenished!
    p1 = rt.move_chase(inst, actor_id="pursuer", steps=1)
    assert p1["new_position"] == 1 and p1["action_points_remaining"] == 1
    p_end = rt.pass_chase_turn(inst, actor_id="pursuer")
    assert p_end["next_round"] == 2 and p_end["next_actor_id"] == "player_a" and p_end["round_replenished"] is True

    # Round 2 (player_a): Quarry passes fence -> slot 4; pursuer advances; Round 3 quarry reaches slot 5 -> quarry_escaped!
    m2 = rt.move_chase(inst, actor_id="player_a", steps=1, hazard_skill_value=50, hazard_roll=20)
    assert m2["new_position"] == 4 and m2["hazard"]["passed"] is True
    rt.pass_chase_turn(inst, actor_id="pursuer")
    m3 = rt.move_chase(inst, actor_id="player_a", steps=1)
    assert m3["outcome"] == "quarry_escaped" and m3["active"] is False


def test_d3_mythos_tome_study_and_spellcasting_costs():
    inst, rt = _make_inst()
    # Full study grants Cthulhu Mythos, lowers max_sanity, deducts SAN, unlocks spell (idempotent!).
    st1 = rt.study_tome(
        inst, actor_uid="player_a", tome_id="harbor_grimoire", stage="full",
        san_loss=4, mythos_gain=5, study_weeks=6, unlocked_spells=["summon_mist"],
    )
    assert st1["ok"] is True and st1["already_studied"] is False
    assert st1["receipt"]["mythos_after"] == 5
    assert "summon_mist" in st1["receipt"]["learned_spells"]
    assert inst.get_character_sheet("player_a")["max_sanity"] == 94

    st2 = rt.study_tome(inst, actor_uid="player_a", tome_id="harbor_grimoire", stage="full", san_loss=4, mythos_gain=5)
    assert st2["already_studied"] is True

    # Unknown spell rejected.
    bad_cast = rt.cast_spell(inst, actor_uid="player_a", spell_id="unknown_hex", mp_cost=2, san_cost=1)
    assert bad_cast["ok"] is False and bad_cast["reason"] == "spell_not_known"

    # Known spell spends MP + optional HP burn + SAN cost!
    cast = rt.cast_spell(
        inst, actor_uid="player_a", spell_id="summon_mist", mp_cost=12, san_cost=2, allow_hp_burn=True,
    )
    assert cast["ok"] is True
    assert cast["cast"]["mp_spent"] == 10
    assert cast["cast"]["hp_burned"] == 2
    assert inst.get_character_sheet("player_a")["mp"] == 0
    assert inst.get_character_sheet("player_a")["hp"] == 10
    resources = inst.get_character_sheet("player_a")["resources"]
    assert resources["hp"]["current"] == 10 and resources["mp"]["current"] == 0


def test_d4_interactive_puzzles_solution_privacy_lockout_and_unique_reward():
    inst, _rt = _make_inst()
    investigation.register_catalog(inst, {
        "vault_ledger": {"title": "Vault Ledger", "facets": {"inside": {"label": "Inside", "text": "SMUGGLER_MANIFEST", "version": 1}}},
    })
    puz = puzzles.register_puzzle(inst, {
        "puzzle_id": "safe_dial",
        "kind": "code_lock",
        "title": "Harbor Safe",
        "prompt": "Enter the 4-digit cargo bay code.",
        "solution": "17B7",
        "max_attempts": 2,
        "reward": {"flag": "safe_opened", "grant_item_id": "vault_ledger", "grant_facet_id": "inside"},
    })
    assert puz["puzzle_id"] == "safe_dial"

    # Non-GM projection MUST NOT contain solution!
    player_view = puzzles.project_for_viewer(inst, viewer_is_gm=False)
    assert "solution" not in player_view["puzzles"][0]
    gm_view = puzzles.project_for_viewer(inst, viewer_is_gm=True)
    assert gm_view["puzzles"][0]["solution"] == "17B7"

    # Wrong attempt increments counter; correct attempt grants evidence ONCE.
    wrong = puzzles.submit_attempt(inst, puzzle_id="safe_dial", actor_uid="player_a", answer="0000")
    assert wrong["solved"] is False and wrong["attempts_remaining"] == 1

    ok1 = puzzles.submit_attempt(inst, puzzle_id="safe_dial", actor_uid="player_a", answer="17b7")
    assert ok1["solved"] is True and ok1["reward_granted"] is True
    assert ok1["reward"]["evidence_grant"]["granted"] is True

    # Repeat submit does NOT grant reward a second time.
    ok2 = puzzles.submit_attempt(inst, puzzle_id="safe_dial", actor_uid="player_a", answer="17b7")
    assert ok2["already_solved"] is True and ok2["reward_granted"] is False

    # Clue synthesis verifies the actor actually holds authorization for every cited item!
    puzzles.register_puzzle(inst, {
        "puzzle_id": "synth_1",
        "kind": "clue_synthesis",
        "title": "Connect the Smuggling",
        "solution": ["vault_ledger"],
        "max_attempts": 3,
    })
    # Player B does NOT hold vault_ledger -> fails even if guessing the item_id!
    b_guess = puzzles.submit_attempt(inst, puzzle_id="synth_1", actor_uid="player_b", answer=["vault_ledger"])
    assert b_guess["solved"] is False
    # Player A holds vault_ledger -> succeeds!
    a_solve = puzzles.submit_attempt(inst, puzzle_id="synth_1", actor_uid="player_a", answer=["vault_ledger"])
    assert a_solve["solved"] is True


def test_d5_personal_epilogue_strict_seat_isolation_and_http_routes():
    async def _run():
        inst, _rt = _make_inst()
        investigation.register_catalog(inst, {
            "stub_17": {
                "title": "Ticket Stub #17",
                "facets": {
                    "front": {"label": "Front", "text": "Stamp #17", "version": 1},
                    "back": {"label": "Back", "text": "CANARY_SECRET_B7", "version": 1},
                },
            },
        })
        investigation.grant_evidence_facet(inst, item_id="stub_17", facet_id="front", recipient_uid="player_a")
        investigation.grant_evidence_facet(inst, item_id="stub_17", facet_id="back", recipient_uid="player_a")
        investigation.add_private_note(inst, "player_a", "stub_17", "ALPHA_PRIVATE_NOTE")
        investigation.grant_evidence_facet(inst, item_id="stub_17", facet_id="front", recipient_uid="player_b")
        perception.add_personal_overlay(inst, actor_uid="player_a", distorted_text="ALPHA_HALLUCINATION")

        puzzles.register_puzzle(inst, {
            "puzzle_id": "p_ord",
            "kind": "ordering",
            "title": "Timeline",
            "solution": ["17:50", "18:00"],
            "max_attempts": 2,
        })

        # Epilogue for B must NEVER contain A's back facet, private note, or hallucination.
        ep_b = personal_epilogue.build_personal_epilogue(inst, "player_b")
        ep_b_str = str(ep_b)
        assert "Stamp #17" in ep_b_str
        assert "CANARY_SECRET_B7" not in ep_b_str
        assert "ALPHA_PRIVATE_NOTE" not in ep_b_str
        assert "ALPHA_HALLUCINATION" not in ep_b_str

        class _StubApi:
            def get_game_instance(self, gk: str):
                return inst if gk == "stage-d-test" else None

            async def save_game_instance(self, _inst):
                return None

        @web.middleware
        async def _auth_mw(request, handler):
            uid = request.query.get("user", "")
            request["user_id"] = uid
            request["owner_authenticated"] = uid == "gm_owner"
            request["player_preview"] = request.query.get("preview") == "1"
            return await handler(request)

        app = web.Application(middlewares=[_auth_mw])
        app["api"] = _StubApi()
        stage_d_systems.register(app)

        async with TestClient(TestServer(app)) as client:
            # Player B cannot read Player A's epilogue.
            assert (await client.get("/api/games/stage-d-test/epilogue?user=player_b&target_uid=player_a")).status == 403
            r_ep_a = await client.get("/api/games/stage-d-test/epilogue?user=player_a")
            assert r_ep_a.status == 200
            assert "ALPHA_HALLUCINATION" in str(await r_ep_a.json())

            # Preview mode cannot submit puzzle attempts; seated player can.
            assert (await client.post("/api/games/stage-d-test/puzzles/p_ord/attempt?user=player_a&preview=1", json={"answer": ["17:50", "18:00"]})).status == 403
            r_try = await client.post("/api/games/stage-d-test/puzzles/p_ord/attempt?user=player_a", json={"answer": ["17:50", "18:00"]})
            assert r_try.status == 200 and (await r_try.json())["solved"] is True

            # Non-GM cannot invoke CoC encounter actions.
            assert (await client.post("/api/games/stage-d-test/coc7/encounter?user=player_a", json={"action": "combat_end"})).status == 403

            enc = "/api/games/stage-d-test/coc7/encounter?user=gm_owner"
            start = await client.post(enc, json={"action": "combat_start", "payload": {"participants": [
                {"actor_id": "player_a", "ammo": 0}, {"actor_id": "enemy", "side": "enemy"},
            ]}})
            assert start.status == 200
            empty = await client.post(enc, json={"action": "combat_firearm", "payload": {
                "attacker_id": "player_a", "defender_id": "enemy", "firearm_skill": 60,
            }})
            assert empty.status == 409 and (await empty.json())["ok"] is False

            # Review P1-1: GM reading another seat's epilogue MUST NOT see that player's private notes.
            r_gm_ep = await client.get("/api/games/stage-d-test/epilogue?user=gm_owner&target_uid=player_a")
            assert r_gm_ep.status == 200
            assert "ALPHA_PRIVATE_NOTE" not in str(await r_gm_ep.json())

    asyncio.run(_run())


def test_d6_stage_d_adversarial_review_regressions():
    import pytest

    inst, rt = _make_inst()
    # P1-2: Non-GM gameplay_view hides enemy combat stats and unreached chase hazards.
    rt.start_combat(inst, [
        {"actor_id": "player_a", "side": "player", "dex": 60, "hp": 12, "max_hp": 12, "ammo": 6},
        {"actor_id": "ghoul", "side": "enemy", "dex": 75, "hp": 15, "max_hp": 15, "ammo": 0},
    ])
    rt.start_chase(
        inst, mode="on_foot", track_length=6,
        participants=[
            {"actor_id": "pursuer", "role": "pursuer", "mov": 9, "position": 0},
            {"actor_id": "player_a", "role": "quarry", "mov": 8, "position": 2},
            {"actor_id": "player_b", "role": "quarry", "mov": 8, "position": 1},
        ],
        hazards={5: {"label": "Hidden Trap", "skill_key": "spot_hidden", "difficulty": "hard"}},
    )
    player_view = rt.gameplay_view(inst, viewer_id="player_a", viewer_is_gm=False)
    assert "hp" not in player_view["combat"]["participants"]["ghoul"]
    assert "5" not in player_view["chase"]["hazards"]
    gm_view = rt.gameplay_view(inst, viewer_id="gm_owner", viewer_is_gm=True)
    assert gm_view["combat"]["participants"]["ghoul"]["hp"] == 15
    assert "5" in gm_view["chase"]["hazards"]

    # P1-3: Mixed escape/capture finishes cleanly with partial_escape; caught quarry cannot move.
    rt.end_chase(inst)
    rt.start_chase(
        inst, mode="on_foot", track_length=3,
        participants=[
            {"actor_id": "pursuer", "role": "pursuer", "mov": 8, "dex": 55, "position": 0},
            {"actor_id": "player_a", "role": "quarry", "mov": 8, "dex": 65, "position": 2},
            {"actor_id": "player_b", "role": "quarry", "mov": 8, "dex": 40, "position": 1},
        ],
    )
    rt.move_chase(inst, actor_id="player_a", steps=1)  # escapes at 3 -> advances to pursuer
    m_catch = rt.move_chase(inst, actor_id="pursuer", steps=1)  # catches player_b at 1
    assert m_catch["outcome"] == "partial_escape" and m_catch["active"] is False

    # P1-4: Unknown defender does NOT consume attacker ammo; dead target stays dead (not dying).
    rt.pass_combat_turn(inst, actor_id="ghoul")
    with pytest.raises(ValueError, match="unknown defender"):
        rt.resolve_firearm(inst, attacker_id="player_a", defender_id="nonexistent", firearm_skill=60, roll_value=10)
    assert rt.gameplay_view(inst, viewer_id="gm_owner", viewer_is_gm=True)["combat"]["participants"]["player_a"]["ammo"] == 6

    # P1-6: Rewind with no snapshot cleanly clears Stage D combat/chase state.
    from src.rulesets.coc7.runtime import _on_coc7_round_rewind

    _on_coc7_round_rewind(inst, {}, target_round=0, source="rollback")
    after_rewind = rt.gameplay_view(inst, viewer_id="gm_owner", viewer_is_gm=True)
    assert after_rewind["combat"] is None
    assert after_rewind["chase"] is None


def test_unconscious_shooter_keeps_ammo_and_sheet_hp_is_authoritative():
    inst, rt = _make_inst()
    rt.start_combat(inst, [{"actor_id": "player_a", "hp": 99, "max_hp": 99, "ammo": 2},
                           {"actor_id": "enemy", "side": "enemy", "dex": 80}])
    rt.resolve_melee(inst, attacker_id="enemy", defender_id="player_a", defense_mode="fight_back",
                     attacker_skill=50, defender_skill=50, attacker_roll=20, defender_roll=90,
                     attacker_damage=6, con_value=60, con_roll=80)
    shot = rt.resolve_firearm(inst, attacker_id="player_a", defender_id="enemy", firearm_skill=60, roll_value=15)
    assert shot == {"ok": False, "reason": "attacker_incapacitated"}
    assert rt.finish_combat_encounter(inst)["participants"]["player_a"]["ammo"] == 2
    assert inst.get_character_sheet("player_a")["hp"] == 6


def test_correct_puzzle_can_retry_if_evidence_is_missing():
    import pytest

    inst, _rt = _make_inst()
    spec = dict(puzzle_id="safe", kind="code_lock", solution="123", title="Safe", max_attempts=1,
                reward={"grant_item_id": "letter", "grant_facet_id": "front"})
    puzzles.register_puzzle(inst, spec)

    def attempt():
        return puzzles.submit_attempt(inst, puzzle_id="safe", actor_uid="player_a", answer="123")

    failed = attempt()
    assert not failed["ok"] and not failed["solved"] and not failed["reward_granted"]
    assert puzzles.project_for_viewer(inst)["puzzles"][0]["attempts_used"] == 0
    investigation.register_catalog(inst, {"letter": {"title": "Letter", "facets": {"front": {"text": "hi"}}}})
    assert attempt()["reward"]["evidence_grant"]["ok"]
    assert attempt()["already_solved"]
    with pytest.raises(ValueError):
        puzzles.register_puzzle(inst, spec)


def test_fatal_blow_updates_character_life_and_resource_state():
    inst, rt = _make_inst()
    rt.start_combat(inst, [{"actor_id": "player_a"}, {"actor_id": "enemy", "side": "enemy", "dex": 80}])
    rt.resolve_melee(inst, attacker_id="enemy", defender_id="player_a", attacker_skill=50,
                     defender_skill=50, attacker_roll=20, defender_roll=90, attacker_damage=12)
    assert inst.is_dead("player_a")
    assert inst.get_character_sheet("player_a")["resources"]["hp"]["current"] == 0


def test_invalid_melee_roll_cannot_crit():
    import pytest

    inst, rt = _make_inst()
    rt.start_combat(inst, [{"actor_id": "player_a"}, {"actor_id": "enemy", "side": "enemy", "dex": 80}])
    with pytest.raises(ValueError):
        rt.resolve_melee(inst, attacker_id="enemy", defender_id="player_a", attacker_skill=50,
                         defender_skill=50, attacker_roll=0, defender_roll=90, attacker_damage=12)
    assert inst.get_character_sheet("player_a")["hp"] == 12


def test_code_zero_does_not_accept_omitted_answer():
    inst, _rt = _make_inst()
    puzzles.register_puzzle(inst, dict(kind="code_lock", title="Safe", puzzle_id="p", solution=0))
    assert not puzzles.submit_attempt(inst, puzzle_id="p", actor_uid="player_a", answer=None)["solved"]
    assert puzzles.submit_attempt(inst, puzzle_id="p", actor_uid="player_a", answer="0")["solved"]

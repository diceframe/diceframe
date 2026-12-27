"""Comprehensive Stage B test suite for Advanced CoC 7e mechanics & Personal Perception."""
from __future__ import annotations

import asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.engine.modules import investigation, perception
from src.rules.rule_system import RuleSystem
from src.rulesets.coc7.creation import (
    apply_age_modifiers,
    builder_options,
    derive_investigator,
    diff_and_import_legacy_character,
    validate_investigator,
)
from src.rulesets.coc7.runtime import COC7_RUNTIME_ID, Coc7AdvancedRuntime
from src.webui.routes import coc7_stage_b, perception as perception_routes


def _make_coc7_rule() -> RuleSystem:
    return RuleSystem({
        "rule_id": "coc7_advanced_test",
        "name": "CoC 7e Advanced Test",
        "gm_title": "Keeper",
        "dice_system": "d100",
        "has_sanity": True,
        "has_luck": True,
    })


def _make_instance() -> tuple[GameInstance, RuleSystem, Coc7AdvancedRuntime]:
    rule = _make_coc7_rule()
    rt = Coc7AdvancedRuntime()
    inst = GameInstance("stage-b-test", rule.rule_id, "gm_owner")
    inst.gm_uid = "gm_owner"
    inst.state = GameState.ACTIVE_JUDGMENT
    rt.bind_game(inst, rule, "en")
    inst.players["player_a"] = {
        "user_id": "player_a",
        "character_name": "Investigator A",
        "character_sheet": {
            "character_id": "char_alpha",
            "occupation_id": "investigator",
            "age": 32,
            "credit_rating": 25,
            "attributes": {"STR": 55, "CON": 60, "SIZ": 60, "DEX": 65, "APP": 50, "INT": 70, "POW": 50, "EDU": 75},
            "hp": 12,
            "max_hp": 12,
            "mp": 10,
            "max_mp": 10,
            "sanity": 50,
            "max_sanity": 99,
            "luck": 55,
            "skills": [
                {"id": "spot_hidden", "key": "spot_hidden", "name": "Spot Hidden", "value": 60},
                {"id": "library_use", "key": "library_use", "name": "Library Use", "value": 50},
                {"id": "cthulhu_mythos", "key": "cthulhu_mythos", "name": "Cthulhu Mythos", "value": 5},
                {"id": "credit_rating", "key": "credit_rating", "name": "Credit Rating", "value": 25},
            ],
        },
    }
    inst.players["player_b"] = {
        "user_id": "player_b",
        "character_name": "Investigator B",
        "character_sheet": {
            "character_id": "char_beta",
            "occupation_id": "doctor",
            "age": 41,
            "credit_rating": 55,
            "attributes": {"STR": 45, "CON": 55, "SIZ": 55, "DEX": 50, "APP": 60, "INT": 75, "POW": 60, "EDU": 80},
            "hp": 11,
            "max_hp": 11,
            "mp": 12,
            "max_mp": 12,
            "sanity": 60,
            "max_sanity": 99,
            "luck": 35,
            "skills": [
                {"id": "medicine", "key": "medicine", "name": "Medicine", "value": 65},
                {"id": "first_aid", "key": "first_aid", "name": "First Aid", "value": 50},
            ],
        },
    }
    return inst, rule, rt


# ---- B1: Formal 7e Character Creation & Legacy Import Diff ----

def test_b1_age_modifiers_and_derived_stats():
    base = {"STR": 60, "CON": 60, "SIZ": 60, "DEX": 60, "APP": 60, "INT": 70, "POW": 55, "EDU": 70}
    young = apply_age_modifiers(base, age=17, physical_deductions={"STR": 3, "SIZ": 2})
    assert young["attributes"]["EDU"] == 65
    assert young["attributes"]["STR"] == 57
    assert young["attributes"]["SIZ"] == 58
    assert young["bracket"]["luck_roll_twice"] is True

    older = apply_age_modifiers(
        base,
        age=45,
        physical_deductions={"STR": 2, "CON": 2, "DEX": 1},
        edu_improvement_rolls=[(80, 6), (50, 9)],
    )
    assert older["attributes"]["APP"] == 55
    assert older["attributes"]["EDU"] == 76  # first roll > 70 (+6), second roll 50 <= 76 (+0)
    assert older["bracket"]["mov_penalty"] == 1

    derived = derive_investigator({
        "age": 45,
        "occupation_id": "doctor",
        "credit_rating": 50,
        "attributes": older["attributes"],
        "skills": [
            {"key": "credit_rating", "value": 50},
            {"key": "cthulhu_mythos", "value": 10},
        ],
    })
    assert derived["max_hp"] == (58 + 60) // 10
    assert derived["max_mp"] == 55 // 5
    assert derived["max_sanity"] == 89
    assert derived["derived"]["major_wound_threshold"] == derived["max_hp"] // 2
    assert derived["derived"]["living_standard"] == "wealthy"
    # After age-45 deductions: STR=58 < SIZ=60 and DEX=59 < SIZ=60 -> base MOV 7 - age45 penalty 1 = 6.
    assert derived["derived"]["mov"] == 6
    assert derived["derived"]["occupation_skill_points"] == 76 * 4
    assert derived["derived"]["personal_interest_points"] == 70 * 2


def test_b1_validation_rejects_budget_and_credit_rating_violations():
    opts = builder_options()
    assert len(opts["occupations"]) >= 8

    bad_draft = {
        "age": 30,
        "occupation_id": "investigator",
        "credit_rating": 85,  # investigator max is 30
        "attributes": {"STR": 50, "CON": 50, "SIZ": 50, "DEX": 50, "APP": 50, "INT": 50, "POW": 50, "EDU": 50},
        "occupation_allocations": {"spot_hidden": 250},  # budget is 200
        "personal_allocations": {"stealth": 120},  # budget is 100
        "skills": [{"key": "credit_rating", "value": 85}],
    }
    errors = validate_investigator(bad_draft)
    assert any(e.startswith("credit_rating_out_of_range") for e in errors)
    assert any(e.startswith("occupation_points_exceeded") for e in errors)
    assert any(e.startswith("personal_points_exceeded") for e in errors)


def test_b1_legacy_import_diffs_without_guessing_unknown_history():
    legacy = {
        "character_name": "Old Investigator",
        "attributes": {"STR": 55, "CON": 50, "SIZ": 60, "DEX": 55, "APP": 45, "INT": 65, "POW": 50},  # missing EDU
        "hp": 99,
        "max_hp": 99,
    }
    res = diff_and_import_legacy_character(legacy)
    assert res["ok"] is True
    assert "attributes.EDU" in res["unknown_fields"]
    assert "occupation_id" in res["unknown_fields"]
    assert "daily_san_loss" in res["unknown_fields"]
    assert "growth_history" in res["unknown_fields"]
    assert res["imported_sheet"]["max_hp"] == (50 + 60) // 10
    assert legacy["max_hp"] == 99  # source untouched


# ---- B2: Occupational Contacts ----

def test_b2_contacts_adjudication_and_failed_request_never_grants_favor():
    inst, _rule, rt = _make_instance()
    # Investigator A has domain 'police', CR 25.
    in_dom = rt.evaluate_and_record_contact(
        inst, actor_uid="player_a", domain="police", tier="routine", check_succeeded=True, contact_name="Sgt. Cole",
    )
    assert in_dom["adjudication"]["in_occupation_domain"] is True
    assert in_dom["adjudication"]["required_difficulty"] == "regular"
    assert in_dom["outcome"]["favor_granted"] is True

    # Out of domain + sensitive + CR 25 (<30) -> extreme, failed -> favor_granted MUST be False!
    out_fail = rt.evaluate_and_record_contact(
        inst, actor_uid="player_a", domain="university", tier="sensitive", check_succeeded=False, contact_name="Dean",
    )
    assert out_fail["adjudication"]["in_occupation_domain"] is False
    assert out_fail["adjudication"]["required_difficulty"] == "extreme"
    assert out_fail["outcome"]["favor_granted"] is False
    assert out_fail["outcome"]["cost_note"] == "none"


# ---- B3: Combined Roll & Group Luck ----

def test_b3_combined_roll_and_group_luck():
    inst, _rule, rt = _make_instance()
    # Roll 55: Spot Hidden (60) PASSES, Library Use (50) FAILS.
    comb_all = rt.resolve_combined_roll(
        inst, actor_uid="player_a", skill_keys=["spot_hidden", "library_use"], mode="all", roll_value=55,
    )
    assert comb_all["natural"] == 55
    assert comb_all["evaluations"][0]["passed"] is True
    assert comb_all["evaluations"][1]["passed"] is False
    assert comb_all["overall_passed"] is False

    comb_any = rt.resolve_combined_roll(
        inst, actor_uid="player_a", skill_keys=["spot_hidden", "library_use"], mode="any", roll_value=55,
    )
    assert comb_any["overall_passed"] is True

    # Group Luck between A (55) and B (35) MUST pick B (35).
    gluck = rt.resolve_group_luck(inst, present_uids=["player_a", "player_b"], roll_value=40)
    assert gluck["selected_uid"] == "player_b"
    assert gluck["selected_luck"] == 35
    assert gluck["passed"] is False


# ---- B4: Complete Sanity & Madness State Machine ----

def test_b4_sanity_daily_indefinite_habituation_therapy_and_zero_san_not_dead():
    inst, _rule, rt = _make_instance()
    # Day 1 start SAN = 50 -> indefinite threshold = 50 // 5 = 10.
    # Hit 1: raw_loss 5, INT roll 40 <= 70 -> temporary_insanity
    r1 = rt.apply_sanity_loss(
        inst, actor_uid="player_a", raw_loss=5, source_key="deep_one", source_max_loss=6,
        int_roll=40, phobia="thalassophobia",
    )
    assert r1["event"]["effective_loss"] == 5
    assert r1["event"]["triggered"] == "temporary_insanity"
    assert r1["recommend_perception_overlay"] is True
    assert "thalassophobia" in r1["state"]["phobias"]

    # Hit 2 from SAME source deep_one (cap 6, already took 5) -> effective loss capped to 1!
    r2 = rt.apply_sanity_loss(
        inst, actor_uid="player_a", raw_loss=4, source_key="deep_one", source_max_loss=6, int_roll=20,
    )
    assert r2["event"]["effective_loss"] == 1
    assert r2["event"]["habituated_capped"] is True
    assert r2["state"]["daily_loss"] == 6

    # Hit 3 from new source (4 loss) -> daily_loss reaches 10 >= threshold 10 -> indefinite_insanity!
    r3 = rt.apply_sanity_loss(
        inst, actor_uid="player_a", raw_loss=4, source_key="star_spawn", source_max_loss=10,
    )
    assert r3["event"]["triggered"] == "indefinite_insanity"
    assert r3["state"]["madness_state"] == "indefinite_insanity"
    assert inst.get_character_sheet("player_a")["sanity"] == 40

    # Psychotherapy success recovers 1d3 (3), capped at 99 - 5 (Cthulhu Mythos) = 94, clears indefinite_insanity!
    th = rt.apply_psychotherapy(
        inst, actor_uid="player_a", check_passed=True, gain_roll=3, clear_phobia="thalassophobia",
    )
    assert th["ok"] is True
    assert th["receipt"]["after_san"] == 43
    assert th["receipt"]["cleared_indefinite"] is True
    assert th["state"]["madness_state"] == "sane"
    assert "thalassophobia" not in th["state"]["phobias"]

    # Advance to Day 2 resets daily_loss.
    day2 = rt.advance_game_day(inst, actor_uid="player_a", new_day=2)
    assert day2["game_day"] == 2
    assert day2["daily_loss"] == 0
    assert day2["day_start_san"] == 43

    # Dropping SAN to 0 sets permanent_insanity=True while deceased MUST stay False!
    r_zero = rt.apply_sanity_loss(inst, actor_uid="player_a", raw_loss=60, source_key="elder_god")
    assert r_zero["event"]["after_san"] == 0
    assert r_zero["event"]["triggered"] == "permanent_insanity"
    assert r_zero["event"]["permanent_insanity"] is True
    assert r_zero["event"]["deceased"] is False
    assert inst.get_character_sheet("player_a").get("deceased", False) is False

    # Permanent insanity cannot recover via normal psychotherapy.
    th_fail = rt.apply_psychotherapy(inst, actor_uid="player_a", check_passed=True, gain_roll=3)
    assert th_fail["ok"] is False
    assert th_fail["reason"] == "permanent_insanity_cannot_recover"


# ---- B5: Growth Eligibility Reasons & Cross-Campaign Carryover ----

def test_b5_growth_reasons_and_carryover_strips_scenario_secrets():
    inst, _rule, rt = _make_instance()
    sheet = inst.get_character_sheet("player_a")
    ev_ok = rt.evaluate_growth_check(
        inst, actor_uid="player_a",
        check={"check_id": "c1", "dice": "d100", "skill_key": "spot_hidden", "roll": 30, "threshold": 60},
    )
    assert ev_ok["eligible"] is True
    assert ev_ok["reason_code"] == "eligible_success"

    ev_luck = rt.evaluate_growth_check(
        inst, actor_uid="player_a",
        check={"check_id": "c2", "dice": "d100", "skill_key": "spot_hidden", "roll": 30, "threshold": 60, "luck_decision": "spent"},
    )
    assert ev_luck["eligible"] is False
    assert ev_luck["reason_code"] == "luck_spent_excluded"

    ev_mythos = rt.evaluate_growth_check(
        inst, actor_uid="player_a",
        check={"check_id": "c3", "dice": "d100", "skill_key": "cthulhu_mythos", "roll": 2, "threshold": 5},
    )
    assert ev_mythos["eligible"] is False
    assert ev_mythos["reason_code"] == "excluded_skill_id"

    # Seed a canary secret in investigation evidence & private notes + a phobia in sanity.
    investigation.register_catalog(inst, {
        "secret_stub": {
            "title": "Secret Stub",
            "facets": {
                "back": {"label": "Back", "text": "TOP_SECRET_CANARY_B7", "version": 1},
            },
        },
    })
    investigation.grant_evidence_facet(
        inst, item_id="secret_stub", facet_id="back", recipient_uid="player_a",
    )
    investigation.add_private_note(inst, "player_a", "secret_stub", "PRIVATE_NOTE_CANARY_99")
    rt.apply_sanity_loss(inst, actor_uid="player_a", raw_loss=5, int_roll=20, phobia="acrophobia")

    carryover = rt.export_carryover(inst, actor_uid="player_a", target_campaign_id="next_module")
    serialized = str(carryover)
    assert "TOP_SECRET_CANARY_B7" not in serialized
    assert "PRIVATE_NOTE_CANARY_99" not in serialized
    assert "acrophobia" in carryover["coc7_carryover"]["phobias"]
    assert "investigation_grants" in carryover["stripped_categories"]
    assert carryover["investigator"]["character_id"] == sheet["character_id"]


# ---- B6: Rule-Neutral Personal Perception Layer ----

def test_b6_personal_perception_isolation_and_readable_mode():
    inst, _rule, _rt = _make_instance()
    ov = perception.add_personal_overlay(
        inst,
        actor_uid="player_a",
        distorted_text="The ticket clerk's eyes blink sideways like a harbor crab.",
        reality_anchor="The tired clerk blinks slowly behind thick spectacles.",
        kind="madness_hallucination",
        source_reason="temporary_insanity",
    )
    assert ov["actor_uid"] == "player_a"

    # Seat A sees it; Seat B MUST NOT see Seat A's personal perception; GM sees all.
    view_a = perception.project_for_viewer(inst, "player_a")
    view_b = perception.project_for_viewer(inst, "player_b")
    view_gm = perception.project_for_viewer(inst, "gm_owner", viewer_is_gm=True)
    assert len(view_a["overlays"]) == 1
    assert view_b["overlays"] == []
    assert len(view_gm["overlays"]) == 1

    # Toggle readable_mode per seat without mutating overlay text.
    assert perception.set_readable_mode(inst, "player_a", True) is True
    assert perception.project_for_viewer(inst, "player_a")["readable_mode"] is True
    assert perception.project_for_viewer(inst, "player_b")["readable_mode"] is False


# ---- B7: HTTP Route Isolation & Authorization ----

def test_b7_http_routes_enforce_viewer_isolation():
    async def _run():
        inst, _rule, rt = _make_instance()
        rt.apply_sanity_loss(inst, actor_uid="player_a", raw_loss=5, int_roll=20, phobia="nyctophobia")
        perception.add_personal_overlay(
            inst, actor_uid="player_a", distorted_text="HALLUCINATION_A_ONLY", reality_anchor="Normal room",
        )

        class _StubApi:
            def get_game_instance(self, gk: str):
                return inst if gk == "stage-b-test" else None

            async def save_game_instance(self, _inst):
                return None

        @web.middleware
        async def _auth_mw(request, handler):
            uid = request.query.get("user", "")
            request["user_id"] = uid
            request["owner_authenticated"] = uid == "gm_owner"
            return await handler(request)

        app = web.Application(middlewares=[_auth_mw])
        app["api"] = _StubApi()
        perception_routes.register(app)
        coc7_stage_b.register(app)

        async with TestClient(TestServer(app)) as client:
            # Builder options & validation work cleanly.
            r_opts = await client.get("/api/rulesets/coc7/builder-options")
            assert r_opts.status == 200
            assert len((await r_opts.json())["builder"]["occupations"]) >= 8

            # Seat B cannot see Seat A's sanity or perception or carryover.
            r_stat_b = await client.get("/api/games/stage-b-test/coc7/status?user=player_b")
            assert r_stat_b.status == 200
            stat_b = (await r_stat_b.json())["coc7"]["sanity"]
            assert "player_b" in stat_b and "player_a" not in stat_b

            r_perc_b = await client.get("/api/games/stage-b-test/perception?user=player_b")
            assert (await r_perc_b.json())["perception"]["overlays"] == []

            r_carry_forbid = await client.get("/api/games/stage-b-test/coc7/carryover/player_a?user=player_b")
            assert r_carry_forbid.status == 403

            # Seat A can see own status, carryover, and toggle own readable_mode.
            r_carry_a = await client.get("/api/games/stage-b-test/coc7/carryover/player_a?user=player_a")
            assert r_carry_a.status == 200
            assert "nyctophobia" in (await r_carry_a.json())["carryover"]["coc7_carryover"]["phobias"]

            r_rm = await client.post("/api/games/stage-b-test/perception/readable-mode?user=player_a", json={"enabled": True})
            assert r_rm.status == 200
            assert (await r_rm.json())["readable_mode"] is True

            # Non-GM cannot invoke GM-only sanity-loss or overlay injection.
            r_forbid_san = await client.post(
                "/api/games/stage-b-test/coc7/sanity-loss?user=player_a",
                json={"actor_uid": "player_b", "raw_loss": 5},
            )
            assert r_forbid_san.status == 403

            r_forbid_ov = await client.post(
                "/api/games/stage-b-test/perception/overlays?user=player_a",
                json={"actor_uid": "player_b", "distorted_text": "hack"},
            )
            assert r_forbid_ov.status == 403

            # Non-GM cannot forge roll_value on combined-roll (review P1-2).
            r_forbid_roll = await client.post(
                "/api/games/stage-b-test/coc7/combined-roll?user=player_a",
                json={"skill_keys": ["spot_hidden", "library_use"], "roll_value": 1},
            )
            assert r_forbid_roll.status == 403

    asyncio.run(_run())


def test_b8_adversarial_review_regressions():
    inst, _rule, rt = _make_instance()

    # P0-1: unknown future perception schema preserved on ensure() without crashing load; reset clears overlays.
    future = {"schema_version": 99, "overlays": [{"overlay_id": "x"}]}
    assert perception.ensure(future)["schema_version"] == 99
    perception.add_personal_overlay(inst, actor_uid="player_a", distorted_text="Foggy", reality_anchor="Clear")
    perception._on_instance_reset(inst)
    assert perception.project_for_viewer(inst, "player_a")["overlays"] == []

    # P1-4: psychotherapy fumble dropping SAN to 0 sets permanent_insanity=True (deceased stays False).
    sheet = inst.get_character_sheet("player_a")
    sheet["sanity"] = 2
    inst.set_character_sheet("player_a", sheet)
    th = rt.apply_psychotherapy(inst, actor_uid="player_a", check_passed=False, fumble=True, fumble_loss_roll=4)
    assert th["ok"] is True
    assert th["receipt"]["after_san"] == 0
    assert th["state"]["permanent_insanity"] is True
    assert inst.get_character_sheet("player_a").get("deceased", False) is False

    # P1-5: failed Hard check (45 > 60//2=30) must NOT be eligible for skill growth.
    ev_hard = rt.evaluate_growth_check(
        inst, actor_uid="player_a",
        check={"check_id": "ch1", "dice": "d100", "skill_key": "spot_hidden", "roll": 45, "threshold": 60, "difficulty": "hard"},
    )
    assert ev_hard["eligible"] is False
    assert ev_hard["reason_code"] == "check_failed"

    # P1-6: mythos & non-occupation skill allocations rejected.
    errs = validate_investigator({
        "age": 30,
        "occupation_id": "investigator",
        "credit_rating": 20,
        "attributes": {"STR": 50, "CON": 50, "SIZ": 50, "DEX": 50, "APP": 50, "INT": 50, "POW": 50, "EDU": 50},
        "occupation_allocations": {"cthulhu_mythos": 10, "medicine": 10},
        "personal_allocations": {"cthulhu_mythos": 5},
    })
    assert "mythos_allocation_forbidden" in errs
    assert "non_occupation_skill_allocated:medicine" in errs

    # P1-7: 0% skill must NOT be elevated to 20% in combined roll.
    s = inst.get_character_sheet("player_a")
    s["skills"].append({"id": "zero_skill", "key": "zero_skill", "name": "Zero Skill", "value": 0})
    inst.set_character_sheet("player_a", s)
    comb = rt.resolve_combined_roll(inst, actor_uid="player_a", skill_keys=["spot_hidden", "zero_skill"], roll_value=10)
    assert comb["evaluations"][1]["threshold"] == 0
    assert comb["evaluations"][1]["passed"] is False


def test_creation_budget_must_match_final_skill_values_and_derived_sheet():
    inst, _, _ = _make_instance()
    draft = {
        "attributes": inst.get_character_sheet("player_a")["attributes"],
        "age": 32, "occupation_id": "investigator", "credit_rating": 25,
        "occupation_allocations": {}, "personal_allocations": {},
        "skills": [{"key": "cthulhu_mythos", "value": 99}, {"key": "spot_hidden", "value": 99}],
    }
    assert validate_investigator(draft)
    draft.pop("occupation_allocations")
    draft.pop("personal_allocations")
    assert validate_investigator(draft)
    draft.update(occupation_allocations={"spot_hidden": 15, "credit_rating": 25},
                 personal_allocations={"spot_hidden": 5}, skills=[])
    assert validate_investigator(draft) == []
    sheet = derive_investigator(draft)
    values = {row["key"]: row["value"] for row in sheet["skills"]}
    assert values == {"spot_hidden": 45, "credit_rating": 25}
    assert derive_investigator(sheet)["skills"] == sheet["skills"]
    assert validate_investigator(sheet) == []
    draft["skills"] = [{"key": "spot_hidden", "value": 99}]
    assert validate_investigator(draft)


def test_combined_roll_uses_registered_bases_and_distinct_canonical_ids():
    import pytest
    inst, _, rt = _make_instance()
    result = rt.resolve_combined_roll(inst, actor_uid="player_a", skill_keys=["medicine", "spot_hidden"], roll_value=10)
    assert result["evaluations"][0]["threshold"] == 1
    assert result["overall_passed"] is False
    for skills in (["spot_hidden", "SPOT_HIDDEN"], ["spot_hidden", "unknown_skill"]):
        with pytest.raises(ValueError):
            rt.resolve_combined_roll(inst, actor_uid="player_a", skill_keys=skills, roll_value=10)

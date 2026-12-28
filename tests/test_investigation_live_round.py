"""Real package loading and round processing. Only the model transport is replaced."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.commands.check_planner import DICE_CHECKS_TOOL_NAME
from src.engine.game_instance import GameInstance
from src.engine.modules import investigation, npc_schedules, personal_epilogue, puzzles
from src.llm.client import LLMToolResponse
from src.rulesets.sanity import apply_sanity_loss
from src.webui.services.adventure_runtime import initialize_adventure_run
from tests.test_adventure_v2_runtime import _deps, _graph, _install, _instance
from tests.test_coc7_investigation_review_regressions import _setup_coc7
from tests.test_state_consistency_phase4 import _llm_text, _setup_fantasy_game
from webapi_harness import web_api  # noqa: F401


def tag(**proposal):
    return "DISCOVERY:" + json.dumps(proposal, ensure_ascii=False)


def test_pack_bootstraps_investigation(tmp_path):
    block = {
        "catalog": {"ticket": {"title": "Ticket", "facets": {
            "back": {"text": "Secret number", "label": "Back"},
        }}},
        "puzzles": [{"puzzle_id": "lock", "kind": "code_lock", "title": "Locker",
                     "prompt": "Enter digits", "solution": "0134",
                     "reward": {"grant_item_id": "ticket", "grant_facet_id": "back"}}],
        "agendas": [{"npc_id": "clerk", "location": "dock", "start_minute": 60,
                     "end_minute": 120, "action_label": "close"}],
    }
    resolver = _install(tmp_path, _graph(investigation=block))
    game = _instance(resolver)
    initialize_adventure_run(_deps(resolver), game)
    game.players["p"] = {"character_name": "A"}
    game.players["q"] = {"character_name": "B"}
    assert not investigation.project_for_viewer(game, "p")["items"]
    assert npc_schedules.project_for_gm(game)["agendas"]
    from src.commands.investigation_round import keeper_context, settle_discoveries
    view = keeper_context(game)
    assert "Secret number" not in str(view) and "0134" not in str(view)
    settle_discoveries(game, {"discoveries": [
        {"op": "reveal", "item": "ticket", "facet": "back", "uid": "p"},
    ]}, "Search", [{"user_id": "p", "text": "Search"}], {}, {"p"})
    assert not investigation.project_for_viewer(game, "p")["items"]
    view = puzzles.project_for_viewer(game)
    assert len(view["puzzles"]) == 1 and "0134" not in str(view)
    assert puzzles.submit_attempt(game, actor_uid="p", puzzle_id="lock", answer="0134")["solved"]
    restored = GameInstance.from_dict(game.to_dict())
    assert "Secret number" in str(personal_epilogue.build_personal_epilogue(restored, "p"))
    assert "Secret number" not in str(personal_epilogue.build_personal_epilogue(restored, "q"))


def test_advanced_sanity_consequence_does_not_kill_or_deduct_twice():
    game, _, runtime = _setup_coc7()
    uid = next(iter(game.players))
    sheet = game.get_character_sheet(uid)
    sheet["sanity"] = 0
    apply_sanity_loss(game, uid, sheet, 5)
    assert not sheet.get("deceased")
    assert sheet["sanity"] == 0 and sheet["madness_state"] == "permanent_insanity"


@pytest.mark.asyncio
async def test_web_round_creates_and_rewinds_discoveries(web_api, tmp_path, monkeypatch):
    api, key, _, llm, game, uid = await _setup_fantasy_game(web_api, tmp_path, "Records")
    prompts = []

    async def plan(*args, **kwargs):
        return LLMToolResponse([{"name": DICE_CHECKS_TOOL_NAME, "arguments": {
            "checks": [], "state_mutations": []}}], 10, "fake")

    async def respond(*args, **kwargs):
        prompts.append(str((args, kwargs)))
        record = tag(op="record", uid=uid, title="Newspaper", quote="Newspaper dated June 4")
        return _llm_text("Newspaper dated June 4. Locker at dock.", [
            record, record, tag(op="record", uid=uid, title="Forged", quote="Missing quote"),
            tag(op="puzzle", uid=uid, title="Locker", quote="Locker at dock", solution="0142"),
        ])

    monkeypatch.setattr(llm, "call_tools", plan, raising=False)
    monkeypatch.setattr(llm, "call", respond)
    await game.add_action(uid, "Search the dock")
    assert await game.try_advance()
    await api._handler.process_round(game)
    assert "DISCOVERY" in str(prompts)
    cards = investigation.project_for_viewer(game, uid)["items"]
    assert len(cards) == 1 and cards[0]["title"] == "Newspaper"
    assert not investigation.project_for_viewer(game, "")["items"]
    view = puzzles.project_for_viewer(game)
    assert len(view["puzzles"]) == 1 and "0142" not in str(view)
    assert "DISCOVERY" not in game.log[-1]["gm_response"]

    async def rewrite(*args, **kwargs):
        return _llm_text("Map of the dock", [
            tag(op="record", uid=uid, title="Map", quote="Map of the dock")])

    monkeypatch.setattr(llm, "call", rewrite)
    assert await api._handler.generate_swipe(game, game.log[-1]["round"])
    assert [i["title"] for i in investigation.project_for_viewer(game, uid)["items"]] == ["Map"]
    assert not puzzles.project_for_viewer(game)["puzzles"]
    assert (await api.rollback_round(key))["ok"]
    assert not investigation.project_for_viewer(game, uid)["items"]
    assert not puzzles.project_for_viewer(game)["puzzles"]

    async def key_only(*args, **kwargs):
        return _llm_text("手里多出一张旧报纸，上面印着四月九日。", [f"KEY_ITEM:{uid}:旧报纸"])

    monkeypatch.setattr(llm, "call", key_only)
    await game.add_action(uid, "拿走报纸")
    assert await game.try_advance()
    await api._handler.process_round(game)
    assert "四月九日" in str(investigation.project_for_viewer(game, uid)["items"])


def test_builtin_advanced_profile_is_separate():
    from src.rules.rule_system import RuleSystem
    from src.engine.modules import skill_growth
    root = Path(__file__).parents[1] / "templates" / "rules"
    rule = RuleSystem.load(root / "coc7_advanced.json")
    assert rule.template["runtime"]["id"] == "coc7:advanced"
    assert skill_growth.supported(rule)
    for lang in ("en", "ja"):
        localized = RuleSystem.load(RuleSystem.path_for(root, "coc7_advanced", lang))
        assert localized.template["runtime"] == rule.template["runtime"]
        assert localized.template["skill_improvement"] == rule.template["skill_improvement"]
        assert localized.rule_name != rule.rule_name
    assert not RuleSystem.load(root / "freeform_coc.json").template.get("runtime")


@pytest.mark.asyncio
async def test_web_advanced_profile_create_run_and_zero_san(web_api, tmp_path, monkeypatch):
    from shutil import copyfile
    from src.engine.modules import perception, ruleset_runtime
    from webapi_harness import write_world

    api, _, reg, llm, _ = web_api
    for name in ("intents_base", "freeform_coc", "coc7_advanced"):
        copyfile(Path("templates/rules") / f"{name}.json", tmp_path / "rules" / f"{name}.json")
    write_world(tmp_path / "worlds", "template_world", default_rule="coc7_advanced")
    created = await api.create_game(
        "template_world", "Sanity", rule_id="coc7_advanced",
        players=[{"character_name": "A", "attributes": {"INT": 60, "POW": 50}, "sanity": 5}],
    )
    assert created.get("ok"), created
    game = reg.get(api._parse_key(created["game_key"]))
    uid = next(iter(game.players))
    game.gm_uid = uid
    assert ruleset_runtime.bound_runtime_id(game) == "coc7:advanced"
    await game.activate()
    game.get_character_sheet(uid)["sanity"] = 5
    await game.start_round()

    async def plan(*args, **kwargs):
        return LLMToolResponse([{"name": DICE_CHECKS_TOOL_NAME, "arguments": {
            "checks": [], "state_mutations": []}}], 10, "fake")

    async def respond(*args, **kwargs):
        return _llm_text("Night falls.", [f"SAN_CHECK:{uid}:5/5"])

    monkeypatch.setattr(llm, "call_tools", plan, raising=False)
    monkeypatch.setattr(llm, "call", respond)
    await game.add_action(uid, "Observe")
    assert await game.try_advance()
    await api._handler.process_round(game)
    sheet = game.get_character_sheet(uid)
    assert sheet["sanity"] == 0 and not sheet.get("deceased")
    assert sheet["madness_state"] == "permanent_insanity"
    assert len(perception.project_for_viewer(game, uid)["overlays"]) == 1
    assert not perception.project_for_viewer(game, "")["overlays"]


def test_actor_check_is_final_and_consumed_once():
    from src.commands.investigation_round import settle_discoveries
    from src.engine.modules import checks

    game, _, _ = _setup_coc7()
    a, b = list(game.players)[:2]
    investigation.register_catalog(game, {
        "dock": {"facets": {key: {"text": key, "requires_check": True, "required_skill": "spot"}
                            for key in ("one", "two")}}})
    row = {"op": "reveal", "uid": a, "item": "dock", "facet": "one", "verdict": "success"}
    actions = [{"user_id": a, "action_id": "act_dock", "target_text": "dock", "text": "Search"}]
    check = {
        "actor_uid": a, "action_id": "act_dock", "target_ref": "dock",
        "skill_key": "spot", "skill": "spot", "check_id": "test", "verdict_code": "regular_success",
        "roll": 35, "threshold": 50, "dice": "d100",
    }

    def submit(*proposals):
        settle_discoveries(game, {"discoveries": proposals}, "Search", actions, {}, {a})
        return investigation.project_for_viewer(game, a)["items"]

    for change in (
        {"actor_uid": b}, {"skill_key": "listen"}, {"verdict_code": "failure"},
        {"luck_decision": "pending"}, {"push": {"status": "requested"}},
        {"target_ref": "other"}, {"target_ref": ""}, {"action_id": ""}, {"action_id": "other_act"},
    ):
        checks.replace_last_checks(game, [{**check, **change}])
        assert not submit(row)
    checks.replace_last_checks(game, [check])
    result = submit({**row, "uid": b}, row, {**row, "facet": "two"})
    assert [f["facet_id"] for f in result[0]["facets"]] == ["one"]
    assert not investigation.project_for_viewer(game, b)["items"]


@pytest.mark.asyncio
async def test_ai_player_sees_own_excerpt_but_not_notes_or_other_seats():
    from src.llm.context_builder import build_player_safe_context
    game, _, _ = _setup_coc7()
    a, b = list(game.players)[:2]
    investigation.record_excerpt(game, a, "Receipt", "Handwritten receipt 0142", "", "a")
    iid = investigation.project_for_viewer(game, a)["items"][0]["item_id"]
    investigation.add_private_note(game, a, iid, "OPERATOR-SECRET")
    own = await build_player_safe_context(game, "", [], "Look", a)
    other = await build_player_safe_context(game, "", [], "Look", b)
    public = await build_player_safe_context(game, "", [], "Look", a, visibility="party")
    assert "Handwritten receipt 0142" in own and "OPERATOR-SECRET" not in own
    assert "Handwritten receipt 0142" not in other + public


def test_party_requires_all_actors_and_uses_world_time():
    from src.commands.investigation_round import settle_discoveries
    from src.engine.modules import party_splits
    game, _, _ = _setup_coc7()
    a, b, companion = list(game.players)
    game.world_state["clock"] = {"day": 1, "minute": 600}
    row = {"op": "party", "destinations": {a: "Dock", b: "Bank", companion: "Bank"}}
    actions = [{"user_id": a, "text": "Go Dock"}, {"user_id": b, "text": "Go Bank"},
               {"user_id": companion, "text": "Go Bank"}]
    settle_discoveries(game, {"discoveries": [row]}, "Dock and Bank", actions[:1], {}, None)
    assert not party_splits.project_for_viewer(game, a)["split_active"]
    settle_discoveries(game, {"discoveries": [row]}, "Dock and Bank", actions, {}, None)
    groups = party_splits.project_for_viewer(game, a)["groups"]
    assert len(groups) == 1 and next(iter(groups.values()))["clock_minute"] == 600
    from src.engine import module_hooks
    party_splits.send_remote_message(game, sender_uid=a, recipient_uid=b, text="Found", delay_minutes=5)
    game.world_state["clock"]["minute"] += 10
    module_hooks.run(module_hooks.ROUND_COMMIT, game, {"round": 1, "actions": actions[:1]}, None)
    assert not party_splits.project_for_viewer(game, b)["messages"]
    module_hooks.run(module_hooks.ROUND_COMMIT, game, {"round": 2, "actions": actions[1:]}, None)
    assert party_splits.project_for_viewer(game, b)["messages"][0]["text"] == "Found"
    for action in actions:
        action["text"] = "Meet at Station"
    row["destinations"] = {a: "Station", b: "Station", companion: "Station"}
    settle_discoveries(game, {"discoveries": [row]}, "Station", actions, {}, None)
    assert not party_splits.project_for_viewer(game, a)["split_active"]


def test_settled_key_item_fallback_and_deferred_tags():
    from src.commands.investigation_round import settle_discoveries

    game, _, _ = _setup_coc7()
    uid = next(iter(game.players))
    actions = [{"user_id": uid, "text": "read"}]
    data = {"discoveries": [{"op": "record", "uid": uid, "title": "Bill", "quote": "Bill of sale"}]}
    before = {uid: {"key_items": {}}}
    settle_discoveries(game, data, "Bill of sale", actions, before, {uid}, deferred=True)
    assert not investigation.project_for_viewer(game, uid)["items"]
    game.get_character_sheet(uid)["key_items"] = [{"name": "Letter", "category": "key_item"}]
    settle_discoveries(game, {}, "Letter from a friend", actions, before, {uid})
    items = investigation.project_for_viewer(game, uid)["items"]
    assert [i["title"] for i in items] == ["Letter"]
    assert items[0]["facets"][0]["text"] == "Letter from a friend"


def test_invalid_investigation_graph_fails_before_world_creation():
    from src.adventures.graph_v2 import validate_graph_v2, AdventureGraphV2Error

    for block in ({"catalog": []}, {"catalog": {"a": {"facets": {"one": {"requires_check": "no"}}}}},
                  {"puzzles": [{"puzzle_id": "lock", "title": "Test", "kind": "code_lock",
                                "solution": "33", "reward": {"grant_item_id": "absent"}}]},
                  {"catalog": {"a": {"facets": {"one": {"prerequisite_facets": ["a:one"]}}}}}):
        with pytest.raises(AdventureGraphV2Error):
            validate_graph_v2(_graph(investigation=block))


def test_advanced_skill_difficulty_and_finale_once():
    from src.engine import module_hooks
    from src.engine.game_instance import GameState
    from src.engine.modules import run_finale, skill_growth
    from src.rules.rule_system import RuleSystem
    from tests.test_stage_d_systems import _make_inst

    game, runtime = _make_inst()
    game.state = GameState.ACTIVE_ACTION
    game.get_character_sheet("player_a")["skills"] = [{"id": "spot", "name": "Spot", "value": 40}]
    rule = RuleSystem.load("templates/rules/coc7_advanced.json")
    row = {"actor_uid": "player_a", "check_id": "failed", "dice": "d100", "roll": 30,
           "skill": "Spot", "threshold": 40, "difficulty": "hard", "verdict_code": "regular_success"}
    module_hooks.run(module_hooks.SETTLED_SKILL_USE, game, rule, [row])
    assert not skill_growth.view(game)["pending"]
    passed = {**row, "check_id": "ok", "roll": 11, "verdict_code": "hard_success"}
    module_hooks.run(module_hooks.SETTLED_SKILL_USE, game, rule, [passed, passed])
    assert len(skill_growth.view(game)["pending"]) == 1
    assert runtime.gameplay_view(game, "player_a")["growth_evaluations"][-1]["eligible"]
    runtime.start_combat(game, [
        {"actor_id": "player_a", "name": "A", "side": "player", "dex": 55},
        {"actor_id": "npc", "name": "NPC", "side": "enemy", "dex": 50, "hp": 10, "max_hp": 10},
    ])
    with pytest.raises(ValueError):
        run_finale.prepare(game, runtime)
    runtime.finish_combat_encounter(game)
    job = run_finale.prepare(game, runtime)
    run_finale.materials(game, {"job_id": job["id"], "job_revision": 0, "epilogue": "End", "recap": "Story"})
    skill_growth.reserve_entropy(game)
    body = {"job_id": job["id"], "job_revision": 1, "confirmed": True}
    receipt = run_finale.commit(game, body, rule, runtime)["receipt"]
    assert len(receipt["skill_growth"]["changes"]) == 1
    assert run_finale.commit(game, body, rule, runtime)["receipt"] == receipt


def test_localized_skill_name_uses_an_unambiguous_canonical_key():
    from src.engine.checks import resolve_check_request
    game, rule, _ = _setup_coc7()
    uid = next(iter(game.players))
    row = {"id": "spot_hidden", "name": "侦查", "value": 70}
    game.get_character_sheet(uid)["skills"] = [row]
    action = {"user_id": uid, "text": "搜查", "dice_value": 10,
              "check_request": {"skill": "侦查", "dice_system": "d100", "check_id": "a"}}
    check = resolve_check_request(game, action, rule)
    assert check and check.get("skill_key") == "spot_hidden"
    game.get_character_sheet(uid)["skills"].append({**row, "id": "other"})
    ambiguous = resolve_check_request(game, action, rule)
    assert ambiguous and not ambiguous.get("skill_key")


def test_one_host_check_cannot_be_rebound_to_two_facets():
    from src.engine.check_resolution import build_check_resolution_ref

    game, _, _ = _setup_coc7()
    uid = next(iter(game.players))
    investigation.register_catalog(game, {"photo": {"facets": {
        key: {"text": key, "requires_check": True} for key in ("front", "back")
    }}})
    check = {"actor_uid": uid, "check_id": "same", "roll": 20, "threshold": 70,
             "dice": "d100", "verdict_code": "regular_success"}
    for fid in ("front", "back"):
        ref = build_check_resolution_ref(game, check, action_id="read", target_ref=f"photo:{fid}")
        result = investigation.grant_evidence_facet(game, item_id="photo", facet_id=fid, recipient_uid=uid,
                                                    source_action_id="read", resolution_ref=ref)
        assert result["ok"] == (fid == "front")


def test_therapy_and_bout_expiry_remove_only_their_own_overlay():
    from src.engine import module_hooks
    from src.engine.modules import perception, progression_state

    game, _, runtime = _setup_coc7()
    uid = next(iter(game.players))
    sheet = game.get_character_sheet(uid)
    sheet["sanity"] = 50
    perception.add_personal_overlay(game, actor_uid=uid, distorted_text="Unrelated")
    runtime.apply_sanity_loss(game, actor_uid=uid, raw_loss=10, symptom="Fog")
    runtime.apply_psychotherapy(game, actor_uid=uid, check_passed=True)
    def visible():
        return [o["distorted_text"] for o in perception.project_for_viewer(game, uid)["overlays"]]
    assert visible() == ["Unrelated"]
    runtime.apply_sanity_loss(game, actor_uid=uid, raw_loss=5, int_roll=1, bout_duration=2,
                              symptom="Thunder", game_day=2)
    assert "Thunder" in visible()
    progression_state.set_round_value(game, 2)
    module_hooks.run(module_hooks.ROUND_PROCESSING_BEGIN, game)
    module_hooks.run(module_hooks.ROUND_PROCESSING_BEGIN, game)
    assert "Thunder" in visible()
    progression_state.set_round_value(game, 3)
    module_hooks.run(module_hooks.ROUND_PROCESSING_BEGIN, game)
    assert visible() == ["Unrelated"]

"""Tests for strict (action_id, actor_uid, target_ref) binding on investigation checks."""
from __future__ import annotations

import json
import pytest

from src.commands.check_planner import DICE_CHECKS_TOOL_NAME
from src.commands.investigation_round import settle_discoveries
from src.engine.game_instance import GameState
from src.engine.modules import checks, game_config, investigation
from src.llm.client import LLMToolResponse
from tests.test_coc7_investigation_review_regressions import _load_coc_rule, _setup_coc7
from tests.test_state_consistency_phase4 import _llm_text, _setup_fantasy_game
from webapi_harness import web_api  # noqa: F401


def _dtag(**proposal: object) -> str:
    return "DISCOVERY:" + json.dumps(proposal, ensure_ascii=False)


def _register_floor_and_cabinet(game) -> None:
    investigation.register_catalog(game, {
        "floor": {
            "title": "Floorboards",
            "source_location": "Study",
            "facets": {
                "scratch": {
                    "label": "Drag Marks",
                    "text": "Fresh scratches lead toward the hearth.",
                    "requires_check": True,
                    "required_skill": "spot_hidden",
                },
            },
        },
        "cabinet": {
            "title": "Locked Cabinet",
            "source_location": "Study",
            "facets": {
                "hidden_note": {
                    "label": "Cabinet Cipher",
                    "text": "Hidden ledger key 4419 inside the cabinet.",
                    "requires_check": True,
                    "required_skill": "spot_hidden",
                },
                "hard_seal": {
                    "label": "Micro-Etched Seal",
                    "text": "Requires a hard Spot Hidden check.",
                    "requires_check": True,
                    "required_skill": "spot_hidden",
                    "required_difficulty": "hard",
                },
            },
        },
    })


def test_unbound_or_mismatched_target_check_cannot_unlock_cabinet_clue():
    """Core regression: checking the floor (or an unbound check) must NEVER unlock a cabinet clue."""
    game, _, _ = _setup_coc7()
    a, b = list(game.players)[:2]
    _register_floor_and_cabinet(game)

    # 1. Check with NO target_ref at all (same actor + same skill) MUST be rejected!
    unbound_check = {
        "check_id": "chk_unbound",
        "actor_uid": a,
        "action_id": "act_floor_1",
        "skill_key": "spot_hidden",
        "skill": "Spot Hidden",
        "verdict_code": "regular_success",
        "roll": 15,
        "threshold": 70,
        "dice": "d100",
    }
    checks.replace_last_checks(game, [unbound_check])
    settle_discoveries(
        game,
        {"discoveries": [{"op": "reveal", "uid": a, "item": "cabinet", "facet": "hidden_note"}]},
        "You inspect the room.",
        [{"user_id": a, "action_id": "act_floor_1", "text": "Inspect the floor"}],
        {},
        {a},
    )
    assert investigation.project_for_viewer(game, a)["items"] == []

    # 2. Check bound to "floor" MUST NOT unlock "cabinet:hidden_note"!
    floor_check = {**unbound_check, "check_id": "chk_floor", "target_ref": "floor"}
    checks.replace_last_checks(game, [floor_check])
    settle_discoveries(
        game,
        {"discoveries": [{"op": "reveal", "uid": a, "item": "cabinet", "facet": "hidden_note"}]},
        "You glance at the floorboards.",
        [{"user_id": a, "action_id": "act_floor_1", "target_text": "floor", "text": "Inspect the floor"}],
        {},
        {a},
    )
    assert investigation.project_for_viewer(game, a)["items"] == []

    # 3. Same check bound to "floor" DOES unlock "floor:scratch"!
    settle_discoveries(
        game,
        {"discoveries": [{"op": "reveal", "uid": a, "item": "floor", "facet": "scratch"}]},
        "You notice drag marks on the floorboards.",
        [{"user_id": a, "action_id": "act_floor_1", "target_text": "floor", "text": "Inspect the floor"}],
        {},
        {a},
    )
    items_a = investigation.project_for_viewer(game, a)["items"]
    assert [(i["item_id"], [f["facet_id"] for f in i["facets"]]) for i in items_a] == [
        ("floor", ["scratch"]),
    ]

    # 4. Different action_id with same actor + same skill + cabinet target cannot reuse stale action check!
    stale_action_check = {
        "check_id": "chk_cab_stale",
        "actor_uid": a,
        "action_id": "act_old_action",
        "target_ref": "cabinet:hidden_note",
        "skill_key": "spot_hidden",
        "skill": "Spot Hidden",
        "verdict_code": "regular_success",
        "roll": 12,
        "threshold": 70,
        "dice": "d100",
    }
    checks.replace_last_checks(game, [stale_action_check])
    settle_discoveries(
        game,
        {"discoveries": [{"op": "reveal", "uid": a, "item": "cabinet", "facet": "hidden_note"}]},
        "You inspect the cabinet.",
        [{"user_id": a, "action_id": "act_new_action", "target_text": "cabinet", "text": "Inspect cabinet"}],
        {},
        {a},
    )
    assert [i["item_id"] for i in investigation.project_for_viewer(game, a)["items"]] == ["floor"]

    # 5. Matching (action_id, actor_uid, target_ref) unlocks cabinet:hidden_note cleanly (and stays private from seat b).
    valid_cab_check = {**stale_action_check, "check_id": "chk_cab_valid", "action_id": "act_new_action"}
    checks.replace_last_checks(game, [valid_cab_check])
    settle_discoveries(
        game,
        {"discoveries": [
            {"op": "reveal", "uid": a, "item": "cabinet", "facet": "hidden_note"},
            # Duplicate submission of the exact same clue must not create duplicate grants.
            {"op": "reveal", "uid": a, "item": "cabinet", "facet": "hidden_note"},
        ]},
        "You find a hidden cipher note inside the cabinet.",
        [{"user_id": a, "action_id": "act_new_action", "target_text": "cabinet", "text": "Inspect cabinet"}],
        {},
        {a},
    )
    items_after = investigation.project_for_viewer(game, a)["items"]
    by_id = {i["item_id"]: [f["facet_id"] for f in i["facets"]] for i in items_after}
    assert by_id == {"floor": ["scratch"], "cabinet": ["hidden_note"]}
    assert investigation.project_for_viewer(game, b)["items"] == []


def test_insufficient_difficulty_and_unsettled_checks_are_rejected():
    game, _, _ = _setup_coc7()
    a = next(iter(game.players))
    _register_floor_and_cabinet(game)
    action = [{"user_id": a, "action_id": "act_seal", "target_text": "cabinet", "text": "Inspect seal"}]
    proposal = {"discoveries": [{"op": "reveal", "uid": a, "item": "cabinet", "facet": "hard_seal"}]}
    base = {
        "check_id": "chk_seal",
        "actor_uid": a,
        "action_id": "act_seal",
        "target_ref": "cabinet:hard_seal",
        "skill_key": "spot_hidden",
        "skill": "Spot Hidden",
        "threshold": 70,
        "dice": "d100",
    }

    # Regular success (not hard), failure, pending luck, and open push MUST all be rejected.
    for variant in (
        {"verdict_code": "regular_success", "roll": 45},
        {"verdict_code": "failure", "roll": 85},
        {"verdict_code": "hard_success", "roll": 20, "luck_decision": "pending"},
        {"verdict_code": "hard_success", "roll": 20, "push": {"status": "requested"}},
    ):
        checks.replace_last_checks(game, [{**base, **variant}])
        settle_discoveries(game, proposal, "Inspecting seal.", action, {}, {a})
        assert investigation.project_for_viewer(game, a)["items"] == []

    # Finalized hard_success with matching triple unlocks cleanly.
    checks.replace_last_checks(game, [{**base, "verdict_code": "hard_success", "roll": 20}])
    settle_discoveries(game, proposal, "You spot the micro-etched seal.", action, {}, {a})
    items = investigation.project_for_viewer(game, a)["items"]
    assert [(i["item_id"], [f["facet_id"] for f in i["facets"]]) for i in items] == [
        ("cabinet", ["hard_seal"]),
    ]


@pytest.mark.parametrize("explicit_target", [True, False])
@pytest.mark.asyncio
async def test_live_round_floor_check_cannot_unlock_cabinet_and_supports_rollback_and_rewrite(
    web_api, tmp_path, monkeypatch, explicit_target
):
    from shutil import copyfile
    from pathlib import Path
    from src.rulesets.coc7.runtime import Coc7AdvancedRuntime

    api, key, _, llm, game, uid = await _setup_fantasy_game(web_api, tmp_path, "Target Binding Live")
    for name in ("intents_base", "freeform_coc", "coc7_advanced"):
        copyfile(Path("templates/rules") / f"{name}.json", tmp_path / "rules" / f"{name}.json")
    rule = _load_coc_rule()
    game.rule_id = "coc7_advanced"
    Coc7AdvancedRuntime().bind_game(game, rule, locale="en")
    game_config.replace_solo_mode(game, True)
    sheet = game.get_character_sheet(uid)
    sheet["skills"] = [{"id": "spot_hidden", "key": "spot_hidden", "name": "Spot Hidden", "value": 95}]
    sheet["luck"] = 0
    game.set_character_sheet(uid, sheet)
    _register_floor_and_cabinet(game)

    # Force deterministic low d100 roll so Spot Hidden always succeeds.
    monkeypatch.setattr("src.engine.checks.roll", lambda *_a, **_kw: type("R", (), {"natural": 10, "rolls": [10]})())

    planner_target = "cabinet:hidden_note"  # Even if planner tries to hijack player's explicit target_text="floor"!

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [{
                        "player": uid,
                        "skill": "Spot Hidden",
                        "target_ref": planner_target,
                    }],
                    "state_mutations": [],
                },
            }],
            10,
            "fake",
        )

    async def fake_respond_cross_target(*args, **kwargs):
        return _llm_text(
            "You inspect the floorboards, yet the model tries to hand you the cabinet note.",
            [_dtag(op="reveal", uid=uid, item="cabinet", facet="hidden_note")],
        )

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_respond_cross_target)

    # Round 1: player explicitly targets "floor" -> server binds check to "floor", NOT "cabinet"!
    await game.add_action(uid, "Inspect the floorboards", target_text="floor" if explicit_target else "")
    assert await game.try_advance()
    await api._handler.process_round(game)

    # Verify check stored in log has triple binding (actor_uid, action_id, target_ref="floor").
    last_checks = game.log[-1]["check_results"]
    assert len(last_checks) == 1
    assert last_checks[0]["actor_uid"] == uid
    assert last_checks[0]["action_id"]
    assert last_checks[0]["target_ref"] == "floor"
    # Cabinet clue MUST NOT be unlocked by the floor check!
    assert investigation.project_for_viewer(game, uid)["items"] == []

    # Rewrite (swipe) Round 1: trying to unlock cabinet STILL fails; unlocking floor:scratch SUCCEEDS!
    async def fake_rewrite(*args, **kwargs):
        return _llm_text(
            "You spot deep scratches on the floorboards.",
            [
                _dtag(op="reveal", uid=uid, item="cabinet", facet="hidden_note"),
                _dtag(op="reveal", uid=uid, item="floor", facet="scratch"),
            ],
        )

    monkeypatch.setattr(llm, "call", fake_rewrite)
    round1_num = game.log[-1]["round"]
    assert await api._handler.generate_swipe(game, round1_num)
    items_after_swipe = investigation.project_for_viewer(game, uid)["items"]
    assert [(i["item_id"], [f["facet_id"] for f in i["facets"]]) for i in items_after_swipe] == [
        ("floor", ["scratch"]),
    ]

    # Edit narration on Round 1: injected DISCOVERY tag is stripped and cannot unlock cabinet!
    edited = await api._handler.edit_round_narration(
        game,
        round1_num,
        "Edited prose.\n---\n" + _dtag(op="reveal", uid=uid, item="cabinet", facet="hidden_note"),
    )
    assert edited == "Edited prose."
    assert [i["item_id"] for i in investigation.project_for_viewer(game, uid)["items"]] == ["floor"]

    # Rollback Round 1 -> floor:scratch is cleanly revoked!
    rb = await api.rollback_round(key)
    assert rb["ok"] is True
    assert investigation.project_for_viewer(game, uid)["items"] == []

    # Round 2: now player genuinely inspects the "cabinet" -> cabinet:hidden_note unlocks cleanly!
    async def fake_respond_cabinet(*args, **kwargs):
        return _llm_text(
            "Inside the cabinet you uncover the hidden cipher note.",
            [_dtag(op="reveal", uid=uid, item="cabinet", facet="hidden_note")],
        )

    monkeypatch.setattr(llm, "call", fake_respond_cabinet)
    await game.add_action(uid, "Search the locked cabinet", target_text="cabinet" if explicit_target else "")
    assert await game.try_advance()
    await api._handler.process_round(game)
    items_r2 = investigation.project_for_viewer(game, uid)["items"]
    assert [(i["item_id"], [f["facet_id"] for f in i["facets"]]) for i in items_r2] == [
        ("cabinet", ["hidden_note"]),
    ]


def test_two_seats_same_skill_different_targets_never_cross_wire():
    """Seat A checks floor, Seat B checks cabinet in the same round with the same skill: zero cross-wiring."""
    game, _, _ = _setup_coc7()
    a, b = list(game.players)[:2]
    _register_floor_and_cabinet(game)

    actions = [
        {"user_id": a, "action_id": "act_a_floor", "target_text": "floor", "text": "Inspect floorboards"},
        {"user_id": b, "action_id": "act_b_cab", "target_text": "cabinet", "text": "Search cabinet"},
    ]
    checks.replace_last_checks(game, [
        {
            "check_id": "chk_a", "actor_uid": a, "action_id": "act_a_floor", "target_ref": "floor",
            "skill_key": "spot_hidden", "skill": "Spot Hidden",
            "verdict_code": "regular_success", "roll": 15, "threshold": 70, "dice": "d100",
        },
        {
            "check_id": "chk_b", "actor_uid": b, "action_id": "act_b_cab", "target_ref": "cabinet",
            "skill_key": "spot_hidden", "skill": "Spot Hidden",
            "verdict_code": "regular_success", "roll": 18, "threshold": 70, "dice": "d100",
        },
    ])

    # Cross-target proposals MUST fail while matching-target proposals succeed with strict seat privacy.
    settle_discoveries(
        game,
        {"discoveries": [
            {"op": "reveal", "uid": a, "item": "cabinet", "facet": "hidden_note"},  # wrong target for a
            {"op": "reveal", "uid": b, "item": "floor", "facet": "scratch"},        # wrong target for b
            {"op": "reveal", "uid": a, "item": "floor", "facet": "scratch"},        # valid for a
            {"op": "reveal", "uid": b, "item": "cabinet", "facet": "hidden_note"},  # valid for b
        ]},
        "A examines the floor while B inspects the cabinet.",
        actions,
        {},
        {a, b},
    )
    items_a = investigation.project_for_viewer(game, a)["items"]
    items_b = investigation.project_for_viewer(game, b)["items"]
    assert [(i["item_id"], [f["facet_id"] for f in i["facets"]]) for i in items_a] == [("floor", ["scratch"])]
    assert [(i["item_id"], [f["facet_id"] for f in i["facets"]]) for i in items_b] == [("cabinet", ["hidden_note"])]


def test_free_text_target_is_unique_and_keeps_canonical_identity():
    from src.engine.investigation_targets import bind_check_target

    game, _, _ = _setup_coc7()
    investigation.register_catalog(game, {
        "cabinet": {"title": "档案柜", "facets": {"note": {"text": "A"}}},
        "floor": {"title": "地板", "facets": {"scratch": {"text": "B"}}},
    })
    assert bind_check_target(game, {"text": "我仔细检查档案柜。"}) == "cabinet"
    assert bind_check_target(game, {"text": "我检查地板和档案柜。"}) == ""
    assert bind_check_target(game, {"text": "I look around", "target_text": "floor"}) == "floor"
    assert bind_check_target(game, {"text": "I inspect a cabinetmaker's tools"}) == ""
    assert bind_check_target(game, {"text": "I look around"}) == ""

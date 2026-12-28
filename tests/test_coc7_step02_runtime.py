"""Work Order 02 tests: minimal Advanced CoC 7e runtime (R01-R06, R14, locale invariance)."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from src.engine import check_verdict
from src.engine.check_resolution import validate_resolution_for_instance
from src.engine.game_instance import GameInstance, GameState
from src.engine.game_state_codec import GameStateCodec
from src.engine.modules import checks, progression_state, round_safety, ruleset_runtime
from src.engine.round_snapshots import snapshot_players
from src.rules.rule_system import RuleSystem
from src.rulesets.builtin import build_default_ruleset_registry
from src.rulesets.coc7 import COC7_RUNTIME_ID, Coc7AdvancedRuntime
from src.rulesets.coc7.runtime import Coc7StateError
from src.rulesets.contracts import VersionedStateRuntime
from tests.fixtures.suspended_ferry_fixture import (
    INVESTIGATOR_A_UID,
    INVESTIGATOR_B_UID,
    KEEPER_UID,
    suspended_ferry_players,
)


def _load_coc_rule() -> RuleSystem:
    root = Path(__file__).resolve().parents[1]
    raw = json.loads((root / "templates" / "rules" / "freeform_coc.json").read_text(encoding="utf-8"))
    return RuleSystem(raw)


def _setup_coc7_game(language: str = "en") -> tuple[GameInstance, RuleSystem, Coc7AdvancedRuntime]:
    rule = _load_coc_rule()
    registry = build_default_ruleset_registry()
    runtime = registry.get(COC7_RUNTIME_ID)
    assert isinstance(runtime, Coc7AdvancedRuntime)
    assert isinstance(runtime, VersionedStateRuntime)

    inst = GameInstance(
        game_key=("test", f"coc7_step02_{language}"),
        rule_id="coc7_advanced",
        world_name="Suspended Ferry Day",
        state=GameState.ACTIVE_ACTION,
        players=suspended_ferry_players(),
        gm_uid=KEEPER_UID,
        language=language,
    )
    runtime.bind_game(inst, rule, locale=language)
    progression_state.set_round_value(inst, 1)
    inst.begin_round_processing()
    round_safety.capture_players(inst, snapshot_players(inst))
    inst.capture_round_entity_snapshot()
    inst.state = GameState.ACTIVE_JUDGMENT
    return inst, rule, runtime


def test_step02_registry_and_legacy_coexistence():
    registry = build_default_ruleset_registry()
    assert COC7_RUNTIME_ID in registry.runtime_ids()
    # Legacy freeform_coc stays untouched on core:legacy.
    freeform = _load_coc_rule()
    assert registry.resolve(freeform.template).runtime_id == "core:legacy"
    # Explicit binding resolves to coc7:advanced without checking translated names.
    resolved = registry.resolve({
        "rule_id": "custom_name",
        "rule_name": "克苏鲁的呼唤进阶",
        "runtime": {"id": COC7_RUNTIME_ID, "minimum_version": 1},
    })
    assert resolved.runtime_id == COC7_RUNTIME_ID
    assert resolved.capabilities.versioned_state is True
    assert resolved.capabilities.deterministic_combat is False  # Honest capability advertisement.


@pytest.mark.asyncio
async def test_step02_r01_r02_hard_spot_49_vs_27_luck_55_to_33_and_stable_resolution():
    inst, rule, runtime = _setup_coc7_game("en")

    staged = runtime.stage_skill_check(
        inst,
        rule,
        actor_uid=INVESTIGATOR_A_UID,
        skill_key="spot_hidden",
        difficulty="hard",
        roll_value=49,
        check_id="chk-b7-01",
        action_id="act-inspect-back",
        target_ref="ticket_stub_17:back",
    )
    # R01: awaiting decision -> finalized=False, Luck untouched at 55.
    assert staged["resolution"]["finalized"] is False
    assert staged["resolution"]["original_roll"] == 49
    assert staged["resolution"]["required_threshold"] == 27
    assert inst.get_character_sheet(INVESTIGATOR_A_UID)["luck"] == 55
    assert runtime.get_final_resolution(inst, "chk-b7-01") is None

    # R02: spend 22 Luck -> Luck becomes 33, verdict becomes hard_success, original_roll preserved.
    decided = await runtime.decide_post_roll(
        inst,
        rule,
        check_id="chk-b7-01",
        actor_uid=INVESTIGATOR_A_UID,
        decision="spend_luck",
    )
    assert decided["ok"] is True
    assert decided["already_resolved"] is False
    ref = decided["resolution"]
    assert ref["finalized"] is True
    assert ref["passed"] is True
    assert ref["original_roll"] == 49
    assert ref["final_roll"] == 49
    assert ref["verdict_code"] == check_verdict.HARD_SUCCESS
    assert ref["luck_spent"] == 22
    assert inst.get_character_sheet(INVESTIGATOR_A_UID)["luck"] == 33
    assert runtime.get_final_resolution(inst, "chk-b7-01")["resolution_id"] == ref["resolution_id"]


@pytest.mark.asyncio
async def test_step02_r03_decline_finalizes_failure_without_spending_luck():
    inst, rule, runtime = _setup_coc7_game("en")
    runtime.stage_skill_check(
        inst, rule,
        actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden",
        difficulty="hard", roll_value=49, check_id="chk-decline",
        action_id="act-2", target_ref="ticket_stub_17:back",
    )
    decided = await runtime.decide_post_roll(
        inst, rule, check_id="chk-decline", actor_uid=INVESTIGATOR_A_UID, decision="decline",
    )
    assert decided["ok"] is True
    ref = decided["resolution"]
    assert ref["finalized"] is True
    assert ref["passed"] is False
    assert ref["verdict_code"] == check_verdict.FAILURE
    assert ref["luck_spent"] == 0
    assert inst.get_character_sheet(INVESTIGATOR_A_UID)["luck"] == 55


@pytest.mark.asyncio
async def test_step02_r04_r05_reload_and_concurrent_duplicate_or_competing_decisions():
    inst, rule, runtime = _setup_coc7_game("en")
    runtime.stage_skill_check(
        inst, rule,
        actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden",
        difficulty="hard", roll_value=49, check_id="chk-reload",
        action_id="act-reload", target_ref="ticket_stub_17:back",
    )
    # R04: Save & reload while pending; no reroll, Luck still 55.
    reloaded = GameStateCodec.decode(
        GameStateCodec.encode(inst), instance_type=GameInstance, state_type=GameState,
    )
    assert reloaded.get_character_sheet(INVESTIGATOR_A_UID)["luck"] == 55
    assert reloaded.pending_luck_checks(INVESTIGATOR_A_UID)[0]["roll"] == 49

    # R05a: Concurrent spend_luck + decline -> exactly one wins, Luck consistent with winner.
    res_a, res_b = await asyncio.gather(
        runtime.decide_post_roll(
            reloaded, rule, check_id="chk-reload", actor_uid=INVESTIGATOR_A_UID, decision="spend_luck",
        ),
        runtime.decide_post_roll(
            reloaded, rule, check_id="chk-reload", actor_uid=INVESTIGATOR_A_UID, decision="decline",
        ),
    )
    winners = [r for r in (res_a, res_b) if r["ok"]]
    losers = [r for r in (res_a, res_b) if not r["ok"]]
    assert len(winners) == 1 and len(losers) == 1
    assert losers[0]["code"] == "DECISION_ALREADY_RESOLVED"

    # R05b: Repeat winning decision returns already_resolved=True and does not double-charge.
    winner_decision = "spend_luck" if res_a["ok"] else "decline"
    luck_after = reloaded.get_character_sheet(INVESTIGATOR_A_UID)["luck"]
    repeat = await runtime.decide_post_roll(
        reloaded, rule, check_id="chk-reload", actor_uid=INVESTIGATOR_A_UID, decision=winner_decision,
    )
    assert repeat["ok"] is True
    assert repeat["already_resolved"] is True
    assert reloaded.get_character_sheet(INVESTIGATOR_A_UID)["luck"] == luck_after
    assert repeat["resolution"]["resolution_id"] == winners[0]["resolution"]["resolution_id"]


@pytest.mark.asyncio
async def test_step02_r06_rollback_invalidates_old_branch_resolution_and_isolates_actors():
    inst, rule, runtime = _setup_coc7_game("en")
    runtime.stage_skill_check(
        inst, rule,
        actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden",
        difficulty="hard", roll_value=49, check_id="chk-a",
        action_id="act-a", target_ref="ticket_stub_17:back",
    )
    runtime.stage_skill_check(
        inst, rule,
        actor_uid=INVESTIGATOR_B_UID, skill_key="spot_hidden",
        difficulty="regular", roll_value=15, check_id="chk-b",
        action_id="act-b", target_ref="warehouse:crates",
    )
    res_a = await runtime.decide_post_roll(
        inst, rule, check_id="chk-a", actor_uid=INVESTIGATOR_A_UID, decision="spend_luck",
    )
    ref_a = res_a["resolution"]
    ref_b = runtime.get_final_resolution(inst, "chk-b")
    assert ref_b is not None and ref_b["actor_uid"] == INVESTIGATOR_B_UID
    assert ref_a["resolution_id"] != ref_b["resolution_id"]

    # Wrong actor / wrong target cannot reuse ref_a.
    ok_actor, reason_actor = validate_resolution_for_instance(
        inst, ref_a, expected_actor_uid=INVESTIGATOR_B_UID,
    )
    assert ok_actor is False and reason_actor == "actor_mismatch"
    ok_target, reason_target = validate_resolution_for_instance(
        inst, ref_a, expected_target_ref="channel_log:manifest_entry",
    )
    assert ok_target is False and reason_target == "target_mismatch"

    # Commit round then roll back -> branch_epoch bumps and old ref_a is invalidated!
    await inst.finish_judgment("Found B7.")
    epoch_before = checks.branch_epoch(inst)
    await inst.rollback_last_round()
    assert checks.branch_epoch(inst) == epoch_before + 1
    assert inst.get_character_sheet(INVESTIGATOR_A_UID)["luck"] == 55
    assert runtime.get_final_resolution(inst, "chk-a") is None
    ok_branch, reason_branch = validate_resolution_for_instance(inst, ref_a)
    assert ok_branch is False and reason_branch == "branch_expired"


@pytest.mark.asyncio
async def test_step02_r14_locale_invariance_and_fail_closed_on_unknown_binding_or_schema():
    # Locale invariance: zh-CN, en, ja produce identical mechanics, costs, and verdict codes.
    outcomes = {}
    for lang in ("zh-CN", "en", "ja"):
        inst, rule, runtime = _setup_coc7_game(lang)
        runtime.stage_skill_check(
            inst, rule,
            actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden",
            difficulty="hard", roll_value=49, check_id="chk-locale",
            action_id="act-1", target_ref="ticket_stub_17:back",
        )
        res = await runtime.decide_post_roll(
            inst, rule, check_id="chk-locale", actor_uid=INVESTIGATOR_A_UID, decision="spend_luck",
        )
        ref = res["resolution"]
        outcomes[lang] = (
            ref["verdict_code"],
            ref["verdict_rank"],
            ref["original_roll"],
            ref["required_threshold"],
            ref["luck_spent"],
            inst.get_character_sheet(INVESTIGATOR_A_UID)["luck"],
        )
    assert outcomes["zh-CN"] == outcomes["en"] == outcomes["ja"]

    # Fail closed on mismatched binding or unsupported future schema version.
    inst_bad, rule_bad, runtime = _setup_coc7_game("en")
    ruleset_runtime.replace_state(inst_bad, {"state_schema_version": 999})
    with pytest.raises(Coc7StateError):
        runtime.stage_skill_check(
            inst_bad, rule_bad, actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden", roll_value=20,
        )

    unbound = GameInstance(
        game_key=("test", "unbound_legacy"),
        rule_id="freeform_coc",
        state=GameState.ACTIVE_JUDGMENT,
        players=suspended_ferry_players(),
    )
    with pytest.raises(ruleset_runtime.RulesetBindingError):
        runtime.stage_skill_check(
            unbound, rule_bad, actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden", roll_value=20,
        )

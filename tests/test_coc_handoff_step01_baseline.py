"""Work Order 01 baseline verification: trace real DF check/luck/push/save/rollback paths on 《停航日》."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from src.commands.round_checks import _complete_preparation
from src.engine import check_decisions, check_verdict
from src.engine.checks import resolve_check_request
from src.engine.game_instance import GameInstance, GameState
from src.engine.game_state_codec import GameStateCodec
from src.engine.modules import checks, progression_state, round_safety
from src.engine.round_snapshots import snapshot_players
from src.rules.rule_system import RuleSystem
from tests.fixtures.suspended_ferry_fixture import (
    INVESTIGATOR_A_UID,
    INVESTIGATOR_B_UID,
    KEEPER_UID,
    suspended_ferry_players,
)


def _load_freeform_coc_rule() -> RuleSystem:
    root = Path(__file__).resolve().parents[1]
    raw = json.loads((root / "templates" / "rules" / "freeform_coc.json").read_text(encoding="utf-8"))
    return RuleSystem(raw)


def _build_ferry_instance() -> tuple[GameInstance, RuleSystem]:
    rule = _load_freeform_coc_rule()
    inst = GameInstance(
        game_key=("test", "suspended_ferry_01"),
        rule_id="freeform_coc",
        world_name="Suspended Ferry Day",
        state=GameState.ACTIVE_ACTION,
        players=suspended_ferry_players(),
        gm_uid=KEEPER_UID,
        language="en",
    )
    progression_state.set_round_value(inst, 1)
    inst.begin_round_processing()
    round_safety.capture_players(inst, snapshot_players(inst))
    inst.capture_round_entity_snapshot()
    inst.state = GameState.ACTIVE_JUDGMENT
    return inst, rule


def _stage_ticket_back_hard_spot_check(
    inst: GameInstance,
    rule: RuleSystem,
    *,
    roll_value: int = 49,
    actor_uid: str = INVESTIGATOR_A_UID,
    check_id: str = "chk-ticket-back-01",
) -> dict:
    action = {
        "user_id": actor_uid,
        "text": "Hold Ticket Stub #17 against the lamp to inspect the back impression.",
        "selected_skill": "Spot Hidden",
        "dice_value": roll_value,
        "dice_rolls": [roll_value],
        "dice_system": "d100",
        "dice_roll_source": "system",
        "check_request": {
            "check_id": check_id,
            "required": True,
            "actor_uid": actor_uid,
            "actor_name": inst.players[actor_uid]["character_name"],
            "dice_system": "d100",
            "label": "Spot Hidden (Ticket Back)",
            "skill": "Spot Hidden",
            "attribute": "",
            "difficulty": "hard",
            "advantage_mode": "",
            "kind": "check",
            "planner_source": "ai",
        },
    }
    inst.action_queue = [action]
    result = resolve_check_request(inst, action, rule)
    assert result is not None
    inst.record_check(result)
    prepared = _complete_preparation(inst, rule)
    return prepared[-1]


def test_step01_r01_hard_spot_49_vs_27_waits_without_spending_luck():
    inst, rule = _build_ferry_instance()
    check = _stage_ticket_back_hard_spot_check(inst, rule, roll_value=49)

    assert check["roll"] == 49
    assert check["threshold"] == 55
    assert check["difficulty"] == "hard"
    assert check["required_threshold"] == 27
    assert check["verdict_code"] == check_verdict.FAILURE
    assert check["achieved_verdict"] == check_verdict.REGULAR_SUCCESS
    assert check["luck_cost"] == 22
    assert check["luck_spend_available"] is True
    assert check["luck_decision"] == "pending"
    assert check["push"]["status"] == "pending"
    # While awaiting decision, Luck must remain 55.
    assert inst.get_character_sheet(INVESTIGATOR_A_UID)["luck"] == 55


@pytest.mark.asyncio
async def test_step01_r02_spend_22_luck_upgrades_to_hard_success_preserving_original_roll():
    inst, rule = _build_ferry_instance()
    check = _stage_ticket_back_hard_spot_check(inst, rule, roll_value=49)

    res = await inst.resolve_luck_decision(check["check_id"], INVESTIGATOR_A_UID, spend=True, rule=rule)
    assert res["ok"] is True
    settled = res["check_result"]
    assert settled["roll"] == 49  # Original roll preserved.
    assert settled["verdict_code"] == check_verdict.HARD_SUCCESS
    assert settled["luck_spent"] == 22
    assert settled["luck_remaining"] == 33
    assert settled["luck_decision"] == "spent"
    assert settled["push"]["status"] == "declined"  # Spending luck closes push.
    assert inst.get_character_sheet(INVESTIGATOR_A_UID)["luck"] == 33


@pytest.mark.asyncio
async def test_step01_r03_decline_luck_and_push_preserves_luck_and_closes_pending():
    inst, rule = _build_ferry_instance()
    check = _stage_ticket_back_hard_spot_check(inst, rule, roll_value=49)

    res = await inst.resolve_luck_decision(check["check_id"], INVESTIGATOR_A_UID, spend=False, rule=rule)
    assert res["ok"] is True
    assert res["check_result"]["luck_decision"] == "declined"
    # Declining Luck still leaves Push open until explicitly declined.
    assert check_decisions.pending(inst)
    push_res = check_decisions.change(
        inst,
        check["check_id"],
        INVESTIGATOR_A_UID,
        "decline",
        run_id=inst.run_id,
        round_number=progression_state.round_value(inst),
        expected_revision=0,
    )
    assert push_res["push"]["status"] == "declined"
    assert not check_decisions.pending_any(inst)
    assert inst.get_character_sheet(INVESTIGATOR_A_UID)["luck"] == 55


def test_step01_r04_pending_luck_survives_save_reload_without_reroll():
    inst, rule = _build_ferry_instance()
    check = _stage_ticket_back_hard_spot_check(inst, rule, roll_value=49)

    encoded = GameStateCodec.encode(inst)
    reloaded = GameStateCodec.decode(encoded, instance_type=GameInstance, state_type=GameState)

    assert reloaded.state == GameState.ACTIVE_JUDGMENT
    assert checks.round_checks_prepared(reloaded) is True
    pending_luck = reloaded.pending_luck_checks(INVESTIGATOR_A_UID)
    assert len(pending_luck) == 1
    assert pending_luck[0]["check_id"] == check["check_id"]
    assert pending_luck[0]["roll"] == 49
    assert pending_luck[0]["required_threshold"] == 27
    assert reloaded.get_character_sheet(INVESTIGATOR_A_UID)["luck"] == 55


@pytest.mark.asyncio
async def test_step01_r05_duplicate_and_competing_luck_decisions_charge_once():
    inst, rule = _build_ferry_instance()
    check = _stage_ticket_back_hard_spot_check(inst, rule, roll_value=49)

    # Concurrent duplicate spend requests charge Luck strictly once.
    r1, r2 = await asyncio.gather(
        inst.resolve_luck_decision(check["check_id"], INVESTIGATOR_A_UID, spend=True, rule=rule),
        inst.resolve_luck_decision(check["check_id"], INVESTIGATOR_A_UID, spend=True, rule=rule),
    )
    assert r1["ok"] is True and r2["ok"] is True
    assert inst.get_character_sheet(INVESTIGATOR_A_UID)["luck"] == 33
    assert any(r.get("already_resolved") for r in (r1, r2))

    # Subsequent decline after spend is rejected cleanly.
    r3 = await inst.resolve_luck_decision(check["check_id"], INVESTIGATOR_A_UID, spend=False, rule=rule)
    assert r3["ok"] is False
    assert r3["code"] == "LUCK_ALREADY_RESOLVED"


@pytest.mark.asyncio
async def test_step01_r06_baseline_gap_same_round_number_reused_after_rollback():
    """Document Work Order 01 Gap G1/G4: core rollback reuses (run_id, round) without a branch epoch."""
    inst, rule = _build_ferry_instance()
    check_a = _stage_ticket_back_hard_spot_check(inst, rule, roll_value=49, actor_uid=INVESTIGATOR_A_UID)
    # Also verify a second actor's check in the same round has distinct check_id and actor_uid.
    action_b = {
        "user_id": INVESTIGATOR_B_UID,
        "text": "Look around warehouse",
        "selected_skill": "Spot Hidden",
        "dice_value": 80,
        "dice_rolls": [80],
        "dice_system": "d100",
        "dice_roll_source": "system",
        "check_request": {
            "check_id": "chk-warehouse-b",
            "required": True,
            "actor_uid": INVESTIGATOR_B_UID,
            "actor_name": inst.players[INVESTIGATOR_B_UID]["character_name"],
            "dice_system": "d100",
            "label": "Spot Hidden (Warehouse)",
            "skill": "Spot Hidden",
            "difficulty": "regular",
            "kind": "check",
            "planner_source": "ai",
        },
    }
    check_b = resolve_check_request(inst, action_b, rule)
    assert check_b is not None
    inst.record_check(check_b)
    assert check_a["check_id"] != check_b["check_id"]
    assert check_a["actor_uid"] != check_b["actor_uid"]

    await inst.resolve_luck_decision(check_a["check_id"], INVESTIGATOR_A_UID, spend=True, rule=rule)
    round_before = progression_state.round_value(inst)
    await inst.finish_judgment("Investigator A found B7.")
    assert progression_state.round_value(inst) == round_before + 1

    # Roll back: run_id stays identical and round resets back to round_before (Gap G1).
    rewound = await inst.rollback_last_round()
    assert rewound == round_before
    assert progression_state.round_value(inst) == round_before
    # Also luck was rolled back to 55 via round_start_snapshot, and last_checks cleared.
    assert inst.get_character_sheet(INVESTIGATOR_A_UID)["luck"] == 55
    assert checks.last_checks(inst) == []

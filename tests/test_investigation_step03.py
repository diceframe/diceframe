"""Work Order 03 tests: generic investigation module, rollback invalidation, and dual-runtime decoupling."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.engine.game_instance import GameInstance, GameState
from src.engine.game_state_codec import GameStateCodec
from src.engine.modules import investigation, progression_state, round_safety
from src.engine.round_snapshots import snapshot_players
from src.rules.rule_system import RuleSystem
from src.rulesets.builtin import build_default_ruleset_registry
from src.rulesets.coc7 import COC7_RUNTIME_ID, Coc7AdvancedRuntime
from tests.fixtures.suspended_ferry_fixture import (
    INVESTIGATOR_A_UID,
    INVESTIGATOR_B_UID,
    KEEPER_UID,
    SECRET_BACK_CANARY,
    suspended_ferry_evidence_catalog,
    suspended_ferry_players,
)


def _load_rule(name: str) -> RuleSystem:
    root = Path(__file__).resolve().parents[1]
    raw = json.loads((root / "templates" / "rules" / f"{name}.json").read_text(encoding="utf-8"))
    return RuleSystem(raw)


def _setup_game(*, use_coc7: bool) -> tuple[GameInstance, RuleSystem, Coc7AdvancedRuntime | None]:
    rule = _load_rule("freeform_coc")
    inst = GameInstance(
        game_key=("test", f"inv_step03_{'coc7' if use_coc7 else 'legacy'}"),
        rule_id="coc7_advanced" if use_coc7 else "freeform_coc",
        world_name="Suspended Ferry Day",
        state=GameState.ACTIVE_ACTION,
        players=suspended_ferry_players(),
        gm_uid=KEEPER_UID,
        language="en",
    )
    runtime = None
    if use_coc7:
        runtime = build_default_ruleset_registry().get(COC7_RUNTIME_ID)
        assert isinstance(runtime, Coc7AdvancedRuntime)
        runtime.bind_game(inst, rule, locale="en")
    investigation.register_catalog(inst, suspended_ferry_evidence_catalog())
    progression_state.set_round_value(inst, 1)
    inst.begin_round_processing()
    round_safety.capture_players(inst, snapshot_players(inst))
    inst.capture_round_entity_snapshot()
    inst.state = GameState.ACTIVE_JUDGMENT
    return inst, rule, runtime


@pytest.mark.asyncio
async def test_step03_single_player_discovery_review_and_rejection_paths():
    inst, rule, runtime = _setup_game(use_coc7=True)
    assert runtime is not None

    # 1) Passive public notice is visible to all seats.
    notice = investigation.grant_evidence_facet(
        inst, item_id="notice_suspension", facet_id="notice_body", recipient_uid=INVESTIGATOR_A_UID,
    )
    assert notice["ok"] is True

    # 2) R07: Investigator A only asked for directions -> proposing ticket back is rejected with ZERO leak.
    wrong_action = investigation.grant_evidence_facet(
        inst,
        item_id="ticket_stub_17",
        facet_id="back",
        recipient_uid=INVESTIGATOR_A_UID,
        action_tag="ask_directions",
    )
    assert wrong_action["ok"] is False
    assert wrong_action["reason"] == "action_mismatch"
    assert SECRET_BACK_CANARY not in json.dumps(wrong_action)

    # 3) Trying to get ticket back before getting ticket front -> missing_prerequisite.
    no_prereq = investigation.grant_evidence_facet(
        inst,
        item_id="ticket_stub_17",
        facet_id="back",
        recipient_uid=INVESTIGATOR_A_UID,
        action_tag="inspect_ticket_back",
    )
    assert no_prereq["ok"] is False and no_prereq["reason"] == "missing_prerequisite"

    # 4) Active inspection of shift log yields Ticket Front without needing a check.
    front = investigation.grant_evidence_facet(
        inst,
        item_id="ticket_stub_17",
        facet_id="front",
        recipient_uid=INVESTIGATOR_A_UID,
        action_tag="inspect_shift_log",
        source_action_id="act-front-1",
    )
    assert front["ok"] is True and front["already_granted"] is False

    # 5) Stage Hard Spot Hidden (49 vs 27): while pending Luck, ticket back MUST be rejected!
    staged = runtime.stage_skill_check(
        inst, rule,
        actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden",
        difficulty="hard", roll_value=49, check_id="chk-b7",
        action_id="act-back-1", target_ref="ticket_stub_17:back",
    )
    while_pending = investigation.grant_evidence_facet(
        inst,
        item_id="ticket_stub_17",
        facet_id="back",
        recipient_uid=INVESTIGATOR_A_UID,
        action_tag="inspect_ticket_back",
        resolution_ref=staged["resolution"],
    )
    assert while_pending["ok"] is False and while_pending["reason"] == "check_not_finalized"

    # 6) Spend 22 Luck -> finalized hard_success -> ticket back granted cleanly and idempotently.
    decided = await runtime.decide_post_roll(
        inst, rule, check_id="chk-b7", actor_uid=INVESTIGATOR_A_UID, decision="spend_luck",
    )
    back = investigation.grant_evidence_facet(
        inst,
        item_id="ticket_stub_17",
        facet_id="back",
        recipient_uid=INVESTIGATOR_A_UID,
        action_tag="inspect_ticket_back",
        resolution_ref=decided["resolution"],
    )
    assert back["ok"] is True and back["already_granted"] is False
    assert SECRET_BACK_CANARY in back["grant"]["snapshot_text"]

    # Repeat same grant with same finalized resolution is idempotent (no duplicate grant).
    back_dup = investigation.grant_evidence_facet(
        inst,
        item_id="ticket_stub_17",
        facet_id="back",
        recipient_uid=INVESTIGATOR_A_UID,
        action_tag="inspect_ticket_back",
        resolution_ref=decided["resolution"],
    )
    assert back_dup["ok"] is True and back_dup["already_granted"] is True

    # Save & reload preserves Investigator A's ticket front+back, while B only sees public notice.
    reloaded = GameStateCodec.decode(
        GameStateCodec.encode(inst), instance_type=GameInstance, state_type=GameState,
    )
    view_a = investigation.project_for_viewer(reloaded, INVESTIGATOR_A_UID)
    ticket_a = next(i for i in view_a["items"] if i["item_id"] == "ticket_stub_17")
    assert [f["facet_id"] for f in ticket_a["facets"]] == ["front", "back"]

    view_b = investigation.project_for_viewer(reloaded, INVESTIGATOR_B_UID)
    assert [i["item_id"] for i in view_b["items"]] == ["notice_suspension"]
    assert SECRET_BACK_CANARY not in json.dumps(view_b)


@pytest.mark.asyncio
async def test_step03_r11_rollback_revokes_grants_and_blocks_replaying_old_resolution():
    inst, rule, runtime = _setup_game(use_coc7=True)
    assert runtime is not None

    investigation.grant_evidence_facet(
        inst, item_id="ticket_stub_17", facet_id="front",
        recipient_uid=INVESTIGATOR_A_UID, action_tag="inspect_shift_log",
    )
    runtime.stage_skill_check(
        inst, rule,
        actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden",
        difficulty="hard", roll_value=49, check_id="chk-rb",
        action_id="act-rb", target_ref="ticket_stub_17:back",
    )
    decided = await runtime.decide_post_roll(
        inst, rule, check_id="chk-rb", actor_uid=INVESTIGATOR_A_UID, decision="spend_luck",
    )
    old_ref = decided["resolution"]
    assert investigation.grant_evidence_facet(
        inst, item_id="ticket_stub_17", facet_id="back",
        recipient_uid=INVESTIGATOR_A_UID, action_tag="inspect_ticket_back", resolution_ref=old_ref,
    )["ok"] is True

    await inst.finish_judgment("Found ticket front and back.")
    await inst.rollback_last_round()

    # After rollback, grants from the rolled-back round are gone.
    view_a = investigation.project_for_viewer(inst, INVESTIGATOR_A_UID)
    assert view_a["items"] == []
    assert SECRET_BACK_CANARY not in json.dumps(view_a)

    # Replaying old_ref from discarded branch fails closed with branch_expired.
    investigation.grant_evidence_facet(
        inst, item_id="ticket_stub_17", facet_id="front",
        recipient_uid=INVESTIGATOR_A_UID, action_tag="inspect_shift_log",
    )
    replay = investigation.grant_evidence_facet(
        inst, item_id="ticket_stub_17", facet_id="back",
        recipient_uid=INVESTIGATOR_A_UID, action_tag="inspect_ticket_back", resolution_ref=old_ref,
    )
    assert replay["ok"] is False and replay["reason"] == "branch_expired"


def test_step03_decoupling_legacy_and_dnd_work_without_coc7_runtime():
    # 1) Legacy freeform_coc uses the exact same investigation module for public & active no-check grants.
    legacy_inst, _rule, _rt = _setup_game(use_coc7=False)
    res_pub = investigation.grant_evidence_facet(
        legacy_inst, item_id="notice_suspension", facet_id="notice_body", recipient_uid=INVESTIGATOR_A_UID,
    )
    res_front = investigation.grant_evidence_facet(
        legacy_inst, item_id="ticket_stub_17", facet_id="front",
        recipient_uid=INVESTIGATOR_A_UID, action_tag="inspect_shift_log",
    )
    assert res_pub["ok"] is True and res_front["ok"] is True
    view = investigation.project_for_viewer(legacy_inst, INVESTIGATOR_A_UID)
    assert {i["item_id"] for i in view["items"]} == {"notice_suspension", "ticket_stub_17"}

    # 2) D&D / old save with no investigation slot loads cleanly with empty items and no mutations.
    dnd_inst = GameInstance(
        game_key=("test", "dnd_no_investigation"),
        rule_id="dnd_5e_2024",
        world_name="Sword Coast",
        state=GameState.ACTIVE_ACTION,
        players={"p1": {"user_id": "p1", "character_name": "Hero", "character_sheet": {"hp": 12}}},
    )
    reloaded_dnd = GameStateCodec.decode(
        GameStateCodec.encode(dnd_inst), instance_type=GameInstance, state_type=GameState,
    )
    assert investigation.project_for_viewer(reloaded_dnd, "p1")["items"] == []


def test_final_check_cannot_be_spent_by_a_different_action():
    inst, rule, runtime = _setup_game(use_coc7=True)
    grant = investigation.grant_evidence_facet
    assert grant(inst, item_id="ticket_stub_17", facet_id="front",
                 recipient_uid=INVESTIGATOR_A_UID, action_tag="inspect_shift_log", source_action_id="front")["ok"]
    ref = runtime.stage_skill_check(
        inst, rule, actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden", difficulty="hard",
        roll_value=12, check_id="x1", action_id="original", target_ref="ticket_stub_17:back",
    )["resolution"]
    kwargs = dict(item_id="ticket_stub_17", facet_id="back", recipient_uid=INVESTIGATOR_A_UID,
                  action_tag="inspect_ticket_back", resolution_ref=ref)
    assert grant(inst, **kwargs, source_action_id="other")["reason"] == "action_mismatch"
    assert grant(inst, **kwargs)["grant"]["source_action_id"] == "original"


def test_keeper_proposal_cannot_supply_its_own_receipt():
    from src.engine.investigation_projection import validate_keeper_candidate_grants

    inst, rule, runtime = _setup_game(use_coc7=True)
    assert investigation.grant_evidence_facet(
        inst, item_id="ticket_stub_17", facet_id="front", recipient_uid=INVESTIGATOR_A_UID,
        action_tag="inspect_shift_log", source_action_id="front",
    )["ok"]
    ref = runtime.stage_skill_check(
        inst, rule, actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden", difficulty="hard",
        roll_value=12, check_id="x2", action_id="inspect", target_ref="ticket_stub_17:back",
    )["resolution"]
    candidate = {"recipient_uid": INVESTIGATOR_A_UID, "item_id": "ticket_stub_17", "facet_id": "back",
                 "check_id": "x2", "action_tag": "inspect_ticket_back", "resolution_ref": ref}
    assert not validate_keeper_candidate_grants(inst, [candidate])["accepted"]
    assert validate_keeper_candidate_grants(inst, [candidate], resolutions_by_check_id={"x2": ref})["accepted"]

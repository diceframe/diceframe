"""Work Order 04 tests: cross-channel privacy, canary leak checks, seat handover, and bounded Keeper repair (R07, R08, R10, R11)."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.engine.game_instance import GameInstance, GameState
from src.engine.game_state_codec import GameStateCodec
from src.engine.investigation_projection import (
    build_authorized_prompt_facts,
    filter_memory_recall_for_viewer,
    prepare_translation_payload,
    rebind_seat_operator,
    validate_keeper_candidate_grants,
)
from src.engine.modules import checks, investigation, progression_state, round_safety
from src.engine.round_snapshots import snapshot_players
from src.rules.rule_system import RuleSystem
from src.rulesets.builtin import build_default_ruleset_registry
from src.rulesets.coc7 import COC7_RUNTIME_ID, Coc7AdvancedRuntime
from src.webui.routes.investigation import register as register_investigation
from tests.fixtures.suspended_ferry_fixture import (
    AI_COMPANION_UID,
    INVESTIGATOR_A_UID,
    INVESTIGATOR_B_UID,
    KEEPER_UID,
    SECRET_BACK_CANARY,
    SECRET_BACK_PARAPHRASE,
    SPECTATOR_UID,
    suspended_ferry_evidence_catalog,
    suspended_ferry_players,
)


def _load_coc_rule() -> RuleSystem:
    root = Path(__file__).resolve().parents[1]
    raw = json.loads((root / "templates" / "rules" / "freeform_coc.json").read_text(encoding="utf-8"))
    return RuleSystem(raw)


async def _setup_ferry_with_a_having_b7() -> tuple[GameInstance, dict]:
    rule = _load_coc_rule()
    runtime = build_default_ruleset_registry().get(COC7_RUNTIME_ID)
    assert isinstance(runtime, Coc7AdvancedRuntime)
    inst = GameInstance(
        game_key=("test", "ferry_privacy_04"),
        rule_id="coc7_advanced",
        world_name="Suspended Ferry Day",
        state=GameState.ACTIVE_ACTION,
        players=suspended_ferry_players(),
        gm_uid=KEEPER_UID,
        language="en",
    )
    runtime.bind_game(inst, rule, locale="en")
    investigation.register_catalog(inst, suspended_ferry_evidence_catalog())
    progression_state.set_round_value(inst, 1)
    inst.begin_round_processing()
    round_safety.capture_players(inst, snapshot_players(inst))
    inst.capture_round_entity_snapshot()
    inst.state = GameState.ACTIVE_JUDGMENT

    # Public notice + A discovers Ticket Front + A passes Hard Spot Hidden (49 -> 27 via 22 Luck) for Ticket Back.
    investigation.grant_evidence_facet(
        inst, item_id="notice_suspension", facet_id="notice_body", recipient_uid=INVESTIGATOR_A_UID,
    )
    investigation.grant_evidence_facet(
        inst, item_id="ticket_stub_17", facet_id="front",
        recipient_uid=INVESTIGATOR_A_UID, action_tag="inspect_shift_log",
    )
    runtime.stage_skill_check(
        inst, rule,
        actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden",
        difficulty="hard", roll_value=49, check_id="chk-b7-priv",
        action_id="act-b7", target_ref="ticket_stub_17:back",
    )
    decided = await runtime.decide_post_roll(
        inst, rule, check_id="chk-b7-priv", actor_uid=INVESTIGATOR_A_UID, decision="spend_luck",
    )
    grant_res = investigation.grant_evidence_facet(
        inst, item_id="ticket_stub_17", facet_id="back",
        recipient_uid=INVESTIGATOR_A_UID, action_tag="inspect_ticket_back",
        resolution_ref=decided["resolution"],
    )
    assert grant_res["ok"] is True
    investigation.add_private_note(inst, INVESTIGATOR_A_UID, "ticket_stub_17", "PRIVATE-NOTE-ALPHA-ONLY")
    return inst, decided["resolution"]


@pytest.mark.asyncio
async def test_step04_r08_canary_zero_leak_across_all_channels_with_positive_control():
    inst, _ref = await _setup_ferry_with_a_having_b7()

    # Positive control: Investigator A DOES see both canary and paraphrase + own private note.
    a_view = investigation.project_for_viewer(inst, INVESTIGATOR_A_UID)
    a_dump = json.dumps(a_view)
    assert SECRET_BACK_CANARY in a_dump
    assert SECRET_BACK_PARAPHRASE in a_dump
    assert "PRIVATE-NOTE-ALPHA-ONLY" in a_dump

    a_prompt = build_authorized_prompt_facts(inst, INVESTIGATOR_A_UID, role="player")
    assert SECRET_BACK_CANARY in json.dumps(a_prompt)
    assert "PRIVATE-NOTE-ALPHA-ONLY" not in json.dumps(a_prompt)

    # Unauthorized viewers: Investigator B, AI companion, and Spectator must NEVER receive B7 or notes.
    for uid, role in (
        (INVESTIGATOR_B_UID, "player"),
        (AI_COMPANION_UID, "companion"),
        (SPECTATOR_UID, "spectator"),
    ):
        proj = investigation.project_for_viewer(inst, uid)
        prompt_bundle = build_authorized_prompt_facts(inst, uid, role=role)
        tr_payload = prepare_translation_payload(inst, uid, target_locale="zh-CN")
        for surface in (proj, prompt_bundle, tr_payload):
            raw = json.dumps(surface)
            assert SECRET_BACK_CANARY not in raw, f"leak in {role} surface"
            assert SECRET_BACK_PARAPHRASE not in raw, f"paraphrase leak in {role} surface"
            assert "PRIVATE-NOTE-ALPHA-ONLY" not in raw
            assert "ticket_stub_17" not in raw  # Neither front nor back granted to B/AI/spectator yet.

    # Translation cache keys must never collide across audiences.
    tr_a = prepare_translation_payload(inst, INVESTIGATOR_A_UID, target_locale="zh-CN")
    tr_b = prepare_translation_payload(inst, INVESTIGATOR_B_UID, target_locale="zh-CN")
    assert tr_a["cache_key"] != tr_b["cache_key"]

    # Memory recall filter blocks unauthorized B7 for B/AI and blocks stale branch memories for A after rollback.
    recalled = [
        {"id": "m1", "text": f"Found {SECRET_BACK_CANARY}", "evidence_item_id": "ticket_stub_17", "evidence_facet_id": "back", "branch_epoch": checks.branch_epoch(inst)},
        {"id": "m2", "text": "Notice at pier gate", "evidence_item_id": "notice_suspension", "evidence_facet_id": "notice_body", "branch_epoch": checks.branch_epoch(inst)},
    ]
    assert [m["id"] for m in filter_memory_recall_for_viewer(inst, recalled, INVESTIGATOR_A_UID)] == ["m1", "m2"]
    assert [m["id"] for m in filter_memory_recall_for_viewer(inst, recalled, INVESTIGATOR_B_UID)] == ["m2"]
    assert [m["id"] for m in filter_memory_recall_for_viewer(inst, recalled, AI_COMPANION_UID)] == ["m2"]

    # After rollback, even Investigator A's old-branch m1 memory is filtered out (R11).
    await inst.finish_judgment("Round committed.")
    await inst.rollback_last_round()
    assert filter_memory_recall_for_viewer(inst, recalled, INVESTIGATOR_A_UID) == []


@pytest.mark.asyncio
async def test_step04_r08_http_route_enforces_server_viewer_identity_not_client_query():
    inst, _ref = await _setup_ferry_with_a_having_b7()
    current_user = {"uid": INVESTIGATOR_B_UID, "owner": False}

    @web.middleware
    async def auth_mw(request, handler):
        request["user_id"] = current_user["uid"]
        request["owner_authenticated"] = current_user["owner"]
        return await handler(request)

    app = web.Application(middlewares=[auth_mw])
    app["api"] = SimpleNamespace(get_game_instance=lambda key: inst if key == "ferry" else None)
    register_investigation(app)

    async with TestClient(TestServer(app)) as client:
        # B tries to spoof viewer_id=player_a in query string -> server ignores query and returns B's view only.
        resp_b = await client.get("/api/games/ferry/investigation?viewer_id=player_a")
        assert resp_b.status == 200
        body_b = await resp_b.json()
        assert SECRET_BACK_CANARY not in json.dumps(body_b)
        assert [i["item_id"] for i in body_b["investigation"]["items"]] == ["notice_suspension"]

        # Spectator sees public notice only and no share recipients.
        current_user["uid"] = SPECTATOR_UID
        resp_spec = await client.get("/api/games/ferry/investigation")
        assert resp_spec.status == 200
        body_spec = await resp_spec.json()
        assert SECRET_BACK_CANARY not in json.dumps(body_spec)
        assert body_spec["share_recipients"] == []

        # Positive control: A sees ticket front + back + own private note.
        current_user["uid"] = INVESTIGATOR_A_UID
        resp_a = await client.get("/api/games/ferry/investigation")
        assert resp_a.status == 200
        body_a = await resp_a.json()
        assert SECRET_BACK_CANARY in json.dumps(body_a)


@pytest.mark.asyncio
async def test_step04_r10_seat_handover_transfers_character_evidence_not_operator_notes():
    inst, _ref = await _setup_ferry_with_a_having_b7()

    rebind_seat_operator(inst, old_uid=INVESTIGATOR_A_UID, new_uid="player_a_replacement")
    # Save/reload after seat handover to verify persistence.
    reloaded = GameStateCodec.decode(
        GameStateCodec.encode(inst), instance_type=GameInstance, state_type=GameState,
    )
    new_view = investigation.project_for_viewer(reloaded, "player_a_replacement")
    # Character's discovered ticket front+back transfer with char_alpha.
    assert SECRET_BACK_CANARY in json.dumps(new_view)
    # Previous operator's private note does NOT transfer to the replacement operator!
    assert "PRIVATE-NOTE-ALPHA-ONLY" not in json.dumps(new_view)


@pytest.mark.asyncio
async def test_step04_r07_keeper_partial_candidate_repair_and_bounded_retries():
    rule = _load_coc_rule()
    inst = GameInstance(
        game_key=("test", "ferry_repair"),
        rule_id="freeform_coc",
        world_name="Suspended Ferry Day",
        state=GameState.ACTIVE_JUDGMENT,
        players=suspended_ferry_players(),
        gm_uid=KEEPER_UID,
    )
    investigation.register_catalog(inst, suspended_ferry_evidence_catalog())

    # Keeper proposes 1 valid grant (public notice) + 1 unauthorized grant (ticket back without check/action).
    res1 = validate_keeper_candidate_grants(
        inst,
        [
            {"item_id": "notice_suspension", "facet_id": "notice_body", "recipient_uid": INVESTIGATOR_A_UID},
            {"item_id": "ticket_stub_17", "facet_id": "back", "recipient_uid": INVESTIGATOR_A_UID, "action_tag": "ask_directions"},
        ],
        attempt=0,
        max_retries=2,
    )
    assert res1["ok"] is False
    assert len(res1["accepted"]) == 1
    assert len(res1["rejected"]) == 1
    assert res1["rejected"][0]["reason"] == "action_mismatch"
    assert res1["retry_allowed"] is True
    assert SECRET_BACK_CANARY not in json.dumps(res1)

    # Once attempt reaches max_retries, retry_allowed becomes False to stop retry loops.
    res_cap = validate_keeper_candidate_grants(
        inst,
        [{"item_id": "ticket_stub_17", "facet_id": "back", "recipient_uid": INVESTIGATOR_A_UID, "action_tag": "ask_directions"}],
        attempt=2,
        max_retries=2,
    )
    assert res_cap["retry_allowed"] is False
    # Earlier accepted public notice remains intact.
    assert [i["item_id"] for i in investigation.project_for_viewer(inst, INVESTIGATOR_A_UID)["items"]] == ["notice_suspension"]

"""Adversarial review regression tests for CoC 7e runtime & investigation system (P0-2..P0-5, P1-1..P1-6)."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.adventures.investigation_validator import validate_investigation_package
from src.engine.game_instance import GameInstance, GameState
from src.engine.module_state import ModuleStateError
from src.engine.modules import investigation, progression_state, room_access, round_safety, ruleset_runtime
from src.engine.round_snapshots import snapshot_players
from src.rules.rule_system import RuleSystem
from src.rulesets.builtin import build_default_ruleset_registry
from src.rulesets.coc7 import COC7_RUNTIME_ID, Coc7AdvancedRuntime
from src.webui.access_control import WebAccessControl
from src.webui.routes.investigation import register as register_investigation
from tests.fixtures.suspended_ferry_fixture import (
    INVESTIGATOR_A_UID,
    INVESTIGATOR_B_UID,
    KEEPER_UID,
    SECRET_BACK_CANARY,
    SPECTATOR_UID,
    suspended_ferry_evidence_catalog,
    suspended_ferry_players,
)


def _load_coc_rule() -> RuleSystem:
    root = Path(__file__).resolve().parents[1]
    raw = json.loads((root / "templates" / "rules" / "freeform_coc.json").read_text(encoding="utf-8"))
    return RuleSystem(raw)


def _setup_coc7() -> tuple[GameInstance, RuleSystem, Coc7AdvancedRuntime]:
    rule = _load_coc_rule()
    runtime = build_default_ruleset_registry().get(COC7_RUNTIME_ID)
    assert isinstance(runtime, Coc7AdvancedRuntime)
    inst = GameInstance(
        game_key=("test", "review_reg"),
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
    return inst, rule, runtime


@pytest.mark.asyncio
async def test_review_p0_2_ordinary_player_cannot_self_push_without_keeper_authority():
    inst, rule, runtime = _setup_coc7()
    runtime.stage_skill_check(
        inst, rule, actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden",
        difficulty="hard", roll_value=49, check_id="chk-push-auth",
    )
    # Ordinary player cannot bypass Keeper arbitration via push_self.
    denied = await runtime.decide_post_roll(
        inst, rule, check_id="chk-push-auth", actor_uid=INVESTIGATOR_A_UID,
        decision="push_self", push_reason="look closer", push_consequence="none", reroll_value=10,
    )
    assert denied["ok"] is False and denied["code"] == "FORBIDDEN"

    # Keeper-authorized self-push succeeds cleanly.
    allowed = await runtime.decide_post_roll(
        inst, rule, check_id="chk-push-auth", actor_uid=KEEPER_UID,
        decision="push_self", push_reason="look closer under lantern",
        push_consequence="burn fingers", reroll_value=20, allow_gm=True,
    )
    assert allowed["ok"] is True and allowed["resolution"]["final_roll"] == 20


@pytest.mark.asyncio
async def test_review_p0_3_share_endpoint_kind_and_owner_player_preview_zero_leak():
    # 1) AccessControl classifies all 5 investigation routes as "seat".
    for method, path in (
        ("GET", "/api/games/ferry/investigation"),
        ("POST", "/api/games/ferry/investigation/notes"),
        ("POST", "/api/games/ferry/investigation/hypotheses"),
        ("POST", "/api/games/ferry/investigation/share/preview"),
        ("POST", "/api/games/ferry/investigation/share"),
    ):
        req = SimpleNamespace(method=method, path=path)
        assert WebAccessControl.share_endpoint_kind(req) == "seat", (method, path)

    # 2) Owner previewing player_b (owner_authenticated=True, player_preview=True) MUST NOT leak A's canary!
    inst, rule, runtime = _setup_coc7()
    investigation.grant_evidence_facet(
        inst, item_id="ticket_stub_17", facet_id="front",
        recipient_uid=INVESTIGATOR_A_UID, action_tag="inspect_shift_log",
    )
    runtime.stage_skill_check(
        inst, rule, actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden",
        difficulty="hard", roll_value=49, check_id="chk-prev", target_ref="ticket_stub_17:back",
    )
    decided = await runtime.decide_post_roll(
        inst, rule, check_id="chk-prev", actor_uid=INVESTIGATOR_A_UID, decision="spend_luck",
    )
    assert investigation.grant_evidence_facet(
        inst, item_id="ticket_stub_17", facet_id="back",
        recipient_uid=INVESTIGATOR_A_UID, action_tag="inspect_ticket_back",
        resolution_ref=decided["resolution"],
    )["ok"] is True

    req_ctx = {"uid": INVESTIGATOR_B_UID, "owner": True, "preview": True}

    @web.middleware
    async def auth_mw(request, handler):
        request["user_id"] = req_ctx["uid"]
        request["owner_authenticated"] = req_ctx["owner"]
        request["player_preview"] = req_ctx["preview"]
        return await handler(request)

    app = web.Application(middlewares=[auth_mw])
    app["api"] = SimpleNamespace(get_game_instance=lambda key: inst if key == "ferry" else None)
    register_investigation(app)

    async with TestClient(TestServer(app)) as client:
        resp = await client.get("/api/games/ferry/investigation")
        assert resp.status == 200
        body = await resp.json()
        assert SECRET_BACK_CANARY not in json.dumps(body)
        assert body["investigation"]["items"] == []

        # P1-1: Password-protected room blocks unauthenticated outsiders.
        room_access.set_room_password(inst, "secret123")
        req_ctx.update(uid=SPECTATOR_UID, owner=False, preview=False)
        resp_locked = await client.get("/api/games/ferry/investigation")
        assert resp_locked.status == 403

        # P1-2: Player B cannot write private note to A's unauthorized item_id.
        req_ctx.update(uid=INVESTIGATOR_B_UID, owner=False, preview=False)
        resp_note = await client.post(
            "/api/games/ferry/investigation/notes",
            json={"item_id": "ticket_stub_17", "text": "probing"},
        )
        assert resp_note.status == 403

        # P1-3: Share without expected_recipient_character_id is rejected (400).
        req_ctx.update(uid=INVESTIGATOR_A_UID, owner=False, preview=False)
        resp_missing_cid = await client.post(
            "/api/games/ferry/investigation/share",
            json={"recipient_uid": INVESTIGATOR_B_UID, "item_id": "ticket_stub_17", "facet_ids": ["front"]},
        )
        assert resp_missing_cid.status == 400


@pytest.mark.asyncio
async def test_review_p0_4_and_p0_5_rollback_clears_coc7_decisions_and_external_luck_not_overwritten():
    # P0-5: External resolve_luck_decision(spend=True) cannot be overwritten by decide_post_roll(decline).
    inst, rule, runtime = _setup_coc7()
    runtime.stage_skill_check(
        inst, rule, actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden",
        difficulty="hard", roll_value=49, check_id="chk-ext",
    )
    ext = await inst.resolve_luck_decision("chk-ext", INVESTIGATOR_A_UID, spend=True, rule=rule)
    assert ext["ok"] is True
    conflict = await runtime.decide_post_roll(
        inst, rule, check_id="chk-ext", actor_uid=INVESTIGATOR_A_UID, decision="decline",
    )
    assert conflict["ok"] is False and conflict["code"] == "DECISION_ALREADY_RESOLVED"

    # P0-4: Rollback clears coc7 decisions, resolutions, and ledger; replaying same check_id works cleanly on new branch.
    await inst.finish_judgment("Round 1 done.")
    await inst.rollback_last_round()
    coc_state = ruleset_runtime.read_state(inst).get("coc7", {})
    assert coc_state.get("decisions") == {}
    assert coc_state.get("resolutions") == {}
    assert ruleset_runtime.read_event_ledger(inst) == []

    # Replay round 1 with same check_id on the new branch -> fresh resolution succeeds!
    inst.begin_round_processing()
    round_safety.capture_players(inst, snapshot_players(inst))
    inst.capture_round_entity_snapshot()
    inst.state = GameState.ACTIVE_JUDGMENT
    runtime.stage_skill_check(
        inst, rule, actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden",
        difficulty="hard", roll_value=49, check_id="chk-ext",
    )
    new_dec = await runtime.decide_post_roll(
        inst, rule, check_id="chk-ext", actor_uid=INVESTIGATOR_A_UID, decision="decline",
    )
    assert new_dec["ok"] is True and new_dec["already_resolved"] is False
    assert new_dec["resolution"]["branch_epoch"] == 1


@pytest.mark.asyncio
async def test_review_p1_4_p1_5_preflight_unknown_schema_and_fail_closed_clock_and_prereq():
    inst, _rule, _runtime = _setup_coc7()

    inst.world_state["clock"] = {"day": 2, "minute": 5}
    assert investigation._read_world_clock_minute(inst) == 1445
    inst.world_state.pop("clock")
    # P1-5: Missing clock with blocked_after_minute fails closed.
    no_clock = investigation.grant_evidence_facet(
        inst, item_id="boatman_statement", facet_id="testimony",
        recipient_uid=INVESTIGATOR_B_UID, action_tag="question_boatman",
    )
    assert no_clock["ok"] is False and no_clock["reason"] == "world_clock_required"

    # P1-5: Malformed prerequisite without ":" fails closed.
    investigation.register_catalog(inst, {
        "bad_item": {
            "item_id": "bad_item",
            "visibility": "recipient_only",
            "facets": {"f1": {"facet_id": "f1", "prerequisite_facets": ["malformed_no_colon"]}},
        },
    })
    bad_prereq = investigation.grant_evidence_facet(
        inst, item_id="bad_item", facet_id="f1", recipient_uid=INVESTIGATOR_A_UID,
    )
    assert bad_prereq["ok"] is False and bad_prereq["reason"] == "invalid_prerequisite"

    # P1-4: Unknown investigation schema_version fails closed on rollback preflight (no partial rollback!).
    await inst.finish_judgment("Done.")
    inst.modules["investigation"]["schema_version"] = 99
    log_len_before = len(inst.log)
    with pytest.raises(ModuleStateError):
        await inst.rollback_last_round()
    assert len(inst.log) == log_len_before  # Log was NOT popped before preflight rejected!


def test_review_p1_6_linear_diamond_dag_and_chained_bottleneck_detection():
    # 1) 25-layer diamond DAG (51 facets) must finish almost instantaneously (no 2^25 blowup).
    catalog: dict = {
        "root": {"facets": {"f0": {"facet_id": "f0"}}},
    }
    prev_keys = ["root:f0"]
    for layer in range(1, 26):
        left = f"l{layer}"
        right = f"r{layer}"
        catalog[left] = {"facets": {"f": {"prerequisite_facets": list(prev_keys)}}}
        catalog[right] = {"facets": {"f": {"prerequisite_facets": list(prev_keys)}}}
        prev_keys = [f"{left}:f", f"{right}:f"]
    catalog["sink"] = {"facets": {"f": {"prerequisite_facets": list(prev_keys), "supports_hypotheses": ["h"]}}}
    res = validate_investigation_package({"investigation": {"required_hypotheses": ["h"], "catalog": catalog}})
    assert res["ok"] is True

    # 2) Chained supporters (A -> B, both supporting H) MUST report A as SHARED_BOTTLENECK_DEPENDENCY!
    chained = {
        "investigation": {
            "required_hypotheses": ["truth"],
            "catalog": {
                "clue_a": {"facets": {"f": {"supports_hypotheses": ["truth"]}}},
                "clue_b": {"facets": {"f": {"prerequisite_facets": ["clue_a:f"], "supports_hypotheses": ["truth"]}}},
            },
        },
    }
    chained_res = validate_investigation_package(chained)
    bottlenecks = [w for w in chained_res["warnings"] if w["code"] == "SHARED_BOTTLENECK_DEPENDENCY"]
    assert len(bottlenecks) == 1
    assert bottlenecks[0]["shared_prerequisites"] == ["clue_a:f"]

"""Work Order 05 tests: two-player copy sharing, timed shift-change interruption, alternative path, and cross-locale stability (R09, R10, R12, R13)."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.engine.game_instance import GameInstance, GameState
from src.engine.investigation_projection import (
    build_authorized_prompt_facts,
    prepare_translation_payload,
    rebind_seat_operator,
)
from src.engine.modules import investigation, progression_state, round_safety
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
    suspended_ferry_evidence_catalog,
    suspended_ferry_players,
    suspended_ferry_world_clock_start,
)


def _load_coc_rule() -> RuleSystem:
    root = Path(__file__).resolve().parents[1]
    raw = json.loads((root / "templates" / "rules" / "freeform_coc.json").read_text(encoding="utf-8"))
    return RuleSystem(raw)


async def _setup_coop_ferry() -> GameInstance:
    rule = _load_coc_rule()
    runtime = build_default_ruleset_registry().get(COC7_RUNTIME_ID)
    assert isinstance(runtime, Coc7AdvancedRuntime)
    inst = GameInstance(
        game_key=("test", "ferry_coop_05"),
        rule_id="coc7_advanced",
        world_name="Suspended Ferry Day",
        state=GameState.ACTIVE_ACTION,
        players=suspended_ferry_players(),
        gm_uid=KEEPER_UID,
        language="zh-CN",
    )
    runtime.bind_game(inst, rule, locale="zh-CN")
    investigation.register_catalog(inst, suspended_ferry_evidence_catalog())
    progression_state.set_round_value(inst, 1)
    inst.begin_round_processing()
    round_safety.capture_players(inst, snapshot_players(inst))
    inst.capture_round_entity_snapshot()
    inst.state = GameState.ACTIVE_JUDGMENT

    # A gets Ticket Front + Hard Spot Hidden (49 -> 27 via 22 Luck) -> Ticket Back.
    investigation.grant_evidence_facet(
        inst, item_id="ticket_stub_17", facet_id="front",
        recipient_uid=INVESTIGATOR_A_UID, action_tag="inspect_shift_log",
    )
    runtime.stage_skill_check(
        inst, rule,
        actor_uid=INVESTIGATOR_A_UID, skill_key="spot_hidden",
        difficulty="hard", roll_value=49, check_id="chk-coop-b7",
        action_id="act-back", target_ref="ticket_stub_17:back",
    )
    decided = await runtime.decide_post_roll(
        inst, rule, check_id="chk-coop-b7", actor_uid=INVESTIGATOR_A_UID, decision="spend_luck",
    )
    assert investigation.grant_evidence_facet(
        inst, item_id="ticket_stub_17", facet_id="back",
        recipient_uid=INVESTIGATOR_A_UID, action_tag="inspect_ticket_back",
        resolution_ref=decided["resolution"],
    )["ok"] is True
    return inst


@pytest.mark.asyncio
async def test_step05_r09_share_front_copy_only_isolates_back_notes_and_hypotheses():
    inst = await _setup_coop_ferry()
    investigation.add_private_note(inst, INVESTIGATOR_A_UID, "ticket_stub_17", "A-SECRET-NOTE-BEFORE")

    # Preview strictly shows selected front facet only, copy-only, no private notes.
    preview = investigation.project_share_preview(
        inst,
        sender_uid=INVESTIGATOR_A_UID,
        recipient_uid=INVESTIGATOR_B_UID,
        item_id="ticket_stub_17",
        facet_ids=["front"],
    )
    assert preview["ok"] is True
    assert preview["copy_only"] is True
    assert preview["includes_private_notes"] is False
    assert [f["facet_id"] for f in preview["facets"]] == ["front"]
    assert SECRET_BACK_CANARY not in json.dumps(preview)
    assert "A-SECRET-NOTE-BEFORE" not in json.dumps(preview)

    # Commit copy share to B.
    delivered = investigation.share_evidence_copy(
        inst,
        sender_uid=INVESTIGATOR_A_UID,
        recipient_uid=INVESTIGATOR_B_UID,
        item_id="ticket_stub_17",
        facet_ids=["front"],
        expected_recipient_character_id="char_beta",
        delivery_id="share-front-01",
    )
    assert delivered["ok"] is True and delivered["already_delivered"] is False and delivered["copy_only"] is True

    # A adds another private note AFTER sharing -> B still sees only the shared front copy.
    investigation.add_private_note(inst, INVESTIGATOR_A_UID, "ticket_stub_17", "A-SECRET-NOTE-AFTER")
    view_b = investigation.project_for_viewer(inst, INVESTIGATOR_B_UID)
    ticket_b = next(i for i in view_b["items"] if i["item_id"] == "ticket_stub_17")
    assert [f["facet_id"] for f in ticket_b["facets"]] == ["front"]
    assert ticket_b["facets"][0]["acquisition_mode"] == "shared_copy"
    raw_b = json.dumps(view_b)
    assert SECRET_BACK_CANARY not in raw_b
    assert "A-SECRET-NOTE-BEFORE" not in raw_b
    assert "A-SECRET-NOTE-AFTER" not in raw_b

    # AI companion following B does NOT automatically know ticket_stub_17 until explicitly shared!
    ai_facts_before = build_authorized_prompt_facts(inst, AI_COMPANION_UID, role="companion")
    assert ai_facts_before["facts"] == []

    # B guesses "B7" as a hypothesis -> recorded as unverified hypothesis, NOT an authorized grant!
    hyp = investigation.record_hypothesis(
        inst, INVESTIGATOR_B_UID, "Maybe the cargo bay is B7.", supporting_item_ids=["ticket_stub_17"],
    )
    assert hyp["status"] == "hypothesis" and hyp["verified"] is False
    assert [f["facet_id"] for f in investigation.project_for_viewer(inst, INVESTIGATOR_B_UID)["items"][0]["facets"]] == ["front"]


@pytest.mark.asyncio
async def test_step05_r10_share_idempotency_seat_change_conflict_and_safe_broadcast():
    inst = await _setup_coop_ferry()
    broadcasts: list[dict] = []

    class FakePool:
        async def broadcast(self, game_key: str, payload: dict) -> None:
            broadcasts.append({"game_key": game_key, "payload": payload})

    @web.middleware
    async def auth_mw(request, handler):
        request["user_id"] = INVESTIGATOR_A_UID
        request["owner_authenticated"] = False
        return await handler(request)

    app = web.Application(middlewares=[auth_mw])
    app["api"] = SimpleNamespace(get_game_instance=lambda key: inst if key == "ferry" else None)
    app["connection_pool"] = FakePool()
    register_investigation(app)

    async with TestClient(TestServer(app)) as client:
        # 1) First share succeeds; duplicate retry is idempotent; broadcast carries ZERO secret text.
        payload = {
            "recipient_uid": INVESTIGATOR_B_UID,
            "expected_recipient_character_id": "char_beta",
            "item_id": "ticket_stub_17",
            "facet_ids": ["front"],
            "delivery_id": "dlv-1",
        }
        r1 = await client.post("/api/games/ferry/investigation/share", json=payload)
        assert r1.status == 200
        b1 = await r1.json()
        assert b1["already_delivered"] is False

        r2 = await client.post("/api/games/ferry/investigation/share", json=payload)
        assert r2.status == 200
        b2 = await r2.json()
        assert b2["already_delivered"] is True
        assert broadcasts and all(
            SECRET_BACK_CANARY not in json.dumps(evt) and "Blue departure stamp" not in json.dumps(evt)
            for evt in broadcasts
        )

        # 2) Recipient seat changes character before share commit -> 409 recipient_seat_changed.
        inst.players[INVESTIGATOR_B_UID]["character_sheet"]["character_id"] = "char_new_occupant"
        r_conflict = await client.post("/api/games/ferry/investigation/share", json={
            "recipient_uid": INVESTIGATOR_B_UID,
            "expected_recipient_character_id": "char_beta",
            "item_id": "ticket_stub_17",
            "facet_ids": ["back"],
        })
        assert r_conflict.status == 409
        body_conflict = await r_conflict.json()
        assert body_conflict["reason"] == "recipient_seat_changed"
        assert SECRET_BACK_CANARY not in json.dumps(investigation.project_for_viewer(inst, INVESTIGATOR_B_UID))


@pytest.mark.asyncio
async def test_step05_r12_r13_timed_shift_change_alternative_path_and_cross_locale_exchange():
    inst = await _setup_coop_ferry()
    clock = suspended_ferry_world_clock_start()  # 17:50 -> 1070
    minute = clock["total_minutes"]

    # 17:52: A shares front with B.
    minute += 2  # 17:52 (1072)
    investigation.share_evidence_copy(
        inst, sender_uid=INVESTIGATOR_A_UID, recipient_uid=INVESTIGATOR_B_UID,
        item_id="ticket_stub_17", facet_ids=["front"],
    )
    # 17:52 -> 18:02: A takes a 10-minute effort; shift change at 18:00 (1080) fires strictly ONCE.
    minute += 10  # 18:02 (1082)
    ev1 = investigation.trigger_timed_event(
        inst, "boatman_shift_change", current_minute=minute, trigger_minute=18 * 60,
        summary="Boatman leaves warehouse at 18:00 shift change.",
    )
    ev2 = investigation.trigger_timed_event(
        inst, "boatman_shift_change", current_minute=minute + 5, trigger_minute=18 * 60,
        summary="Duplicate attempt.",
    )
    assert ev1["triggered"] is True and ev2["triggered"] is False and ev2["already_triggered"] is True

    # After 18:00, questioning the boatman is blocked (window_expired), but B can still follow the alternative channel_log route!
    late_boatman = investigation.grant_evidence_facet(
        inst, item_id="boatman_statement", facet_id="testimony",
        recipient_uid=INVESTIGATOR_B_UID, action_tag="question_boatman", current_minute=minute,
    )
    assert late_boatman["ok"] is False and late_boatman["reason"] == "window_expired"

    alt_log = investigation.grant_evidence_facet(
        inst, item_id="channel_log", facet_id="manifest_entry",
        recipient_uid=INVESTIGATOR_B_UID, action_tag="check_channel_log", current_minute=minute,
    )
    assert alt_log["ok"] is True

    # R13: Cross-locale views (zh-CN vs ja vs en) reference identical item_id/facet_id/version and leak zero unauthorized facets.
    tr_zh = prepare_translation_payload(inst, INVESTIGATOR_B_UID, target_locale="zh-CN")
    tr_ja = prepare_translation_payload(inst, INVESTIGATOR_B_UID, target_locale="ja")
    tr_en = prepare_translation_payload(inst, INVESTIGATOR_B_UID, target_locale="en")
    ids_zh = [(e["item_id"], e["facet_id"], e["version"]) for e in tr_zh["entries"]]
    ids_ja = [(e["item_id"], e["facet_id"], e["version"]) for e in tr_ja["entries"]]
    ids_en = [(e["item_id"], e["facet_id"], e["version"]) for e in tr_en["entries"]]
    assert ids_zh == ids_ja == ids_en == [
        ("ticket_stub_17", "front", 1),
        ("channel_log", "manifest_entry", 1),
    ]
    for payload in (tr_zh, tr_ja, tr_en):
        assert SECRET_BACK_CANARY not in json.dumps(payload)

    # Seat handover check after sharing: B's new operator inherits ticket front & channel log, never A's back.
    rebind_seat_operator(inst, old_uid=INVESTIGATOR_B_UID, new_uid="player_b_new")
    b_new_view = investigation.project_for_viewer(inst, "player_b_new")
    assert {i["item_id"] for i in b_new_view["items"]} == {"ticket_stub_17", "channel_log"}
    assert SECRET_BACK_CANARY not in json.dumps(b_new_view)

"""Comprehensive Stage C tests: NPC schedules, split-party clocks, GM review, and campaign eval."""
from __future__ import annotations

import asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.engine.modules import campaign_eval, gm_review, investigation, npc_schedules, party_splits, perception
from src.webui.routes import stage_c_multiplayer


def _make_inst() -> GameInstance:
    inst = GameInstance("stage-c-test", "coc7_advanced", "gm_owner")
    inst.gm_uid = "gm_owner"
    inst.state = GameState.ACTIVE_JUDGMENT
    inst.players["player_a"] = {"user_id": "player_a", "character_name": "Alpha", "character_sheet": {"character_id": "c_a"}}
    inst.players["player_b"] = {"user_id": "player_b", "character_name": "Beta", "character_sheet": {"character_id": "c_b"}}
    return inst


def test_c1_npc_schedules_single_location_invariant_and_disruption():
    inst = _make_inst()
    # Register NPC agenda at dock 17:50-18:00 (minutes 1070..1080)
    r1 = npc_schedules.register_agenda(
        inst,
        npc_id="ferry_hand",
        location="dock",
        start_minute=1070,
        end_minute=1080,
        action_label="Shift change",
        agenda_id="ag_shift",
        trace_on_complete="Ferry hand left dock at 18:00.",
        trace_on_disrupt="Ferry hand stayed to answer questions.",
        fallback_route="harbor_logbook",
    )
    assert r1["ok"] is True

    # Overlapping agenda for SAME NPC at a DIFFERENT location MUST be rejected!
    r_conflict = npc_schedules.register_agenda(
        inst,
        npc_id="ferry_hand",
        location="warehouse",
        start_minute=1075,
        end_minute=1085,
        action_label="Smuggle crate",
    )
    assert r_conflict["ok"] is False
    assert r_conflict["reason"] == "location_conflict"

    # Unique item location conflict when expected_previous_location mismatches.
    assert npc_schedules.set_entity_location(
        inst, entity_id="brass_key", entity_kind="unique_item", location="ticket_office", minute=1070,
    )["ok"] is True
    move_conflict = npc_schedules.set_entity_location(
        inst, entity_id="brass_key", entity_kind="unique_item", location="warehouse", minute=1072,
        expected_previous_location="dock",
    )
    assert move_conflict["ok"] is False
    assert move_conflict["reason"] == "location_conflict"

    # Advance to 1072 -> in_progress; disrupt -> leaves trace and exposes fallback_route.
    adv = npc_schedules.advance_schedules(inst, 1072)
    assert "ag_shift" in adv["started"]
    dis = npc_schedules.disrupt_agenda(inst, agenda_id="ag_shift", actor_uid="player_a", minute=1074, reason="Detained by Alpha")
    assert dis["ok"] is True
    assert dis["agenda"]["status"] == "disrupted"
    assert dis["fallback_route"] == "harbor_logbook"
    assert len(npc_schedules.project_for_gm(inst)["traces"]) == 1

    # Unknown future schema preserved on ensure(), reset clears cleanly.
    assert npc_schedules.ensure({"schema_version": 99})["schema_version"] == 99
    npc_schedules._on_instance_reset(inst)
    assert npc_schedules.project_for_gm(inst)["agendas"] == {}


def test_c2_split_party_clocks_late_action_guard_and_remote_messaging():
    inst = _make_inst()
    sp = party_splits.split_party(
        inst,
        [
            {"group_id": "dock_team", "location": "dock", "member_uids": ["player_a"], "clock_minute": 1070},
            {"group_id": "archive_team", "location": "archives", "member_uids": ["player_b"], "clock_minute": 1070},
        ],
    )
    assert sp["ok"] is True
    epoch1 = sp["fact_epoch"]

    # Group A advances 10 mins and commits a fact -> fact_epoch increments.
    adv_a = party_splits.advance_group_clock(
        inst, group_id="dock_team", delta_minutes=10, committed_fact="Found manifest at dock", expected_fact_epoch=epoch1,
    )
    assert adv_a["ok"] is True
    assert adv_a["group"]["clock_minute"] == 1080
    epoch2 = adv_a["fact_epoch"]
    assert epoch2 > epoch1

    # Late-arriving action using stale epoch1 MUST be rejected (cannot overwrite committed facts!).
    stale = party_splits.advance_group_clock(
        inst, group_id="archive_team", delta_minutes=5, committed_fact="Stale edit", expected_fact_epoch=epoch1,
    )
    assert stale["ok"] is False
    assert stale["reason"] == "stale_fact_epoch"

    # Seat A sends a telegram to Seat B with 5-minute delay (sent at 1080 -> deliver_at 1085).
    msg = party_splits.send_remote_message(
        inst, sender_uid="player_a", recipient_uid="player_b", text="Meet at warehouse B7", delay_minutes=5,
    )
    assert msg["delivered"] is False

    # Seat B is still at 1070 -> cannot see undelivered message AND cannot see dock_team!
    view_b_before = party_splits.project_for_viewer(inst, "player_b")
    assert list(view_b_before["groups"].keys()) == ["archive_team"]
    assert view_b_before["messages"] == []

    # Advance archive_team to 1085 -> telegram is delivered to Seat B!
    adv_b = party_splits.advance_group_clock(inst, group_id="archive_team", delta_minutes=15, expected_fact_epoch=epoch2)
    assert adv_b["ok"] is True
    assert msg["message_id"] in adv_b["delivered_message_ids"]
    view_b_after = party_splits.project_for_viewer(inst, "player_b")
    assert len(view_b_after["messages"]) == 1
    assert view_b_after["messages"][0]["text"] == "Meet at warehouse B7"

    # Reunite synchronizes clock to max(1080, 1085) = 1085.
    reun = party_splits.reunite_party(inst, location="warehouse")
    assert reun["reunited_minute"] == 1085
    assert party_splits.project_for_viewer(inst, "player_a")["split_active"] is False


def test_c3_gm_review_preview_and_idempotent_single_decision():
    inst = _make_inst()
    assert gm_review.set_takeover_mode(inst, "human_review") == "human_review"
    drf = gm_review.stage_draft(
        inst,
        public_narration="Fog settles over the quay.",
        private_deliveries={"player_a": "You spot a glint behind crate B7."},
        draft_id="draft_1",
    )
    assert drf["status"] == "pending"

    prev_a = gm_review.preview_draft_for_recipient(inst, "draft_1", "player_a")
    prev_b = gm_review.preview_draft_for_recipient(inst, "draft_1", "player_b")
    assert "B7" in prev_a["private_text"]
    assert prev_b["private_text"] == ""

    # Approve once -> succeeds; second approve is idempotent; conflicting reject is refused.
    d1 = gm_review.decide_draft(inst, draft_id="draft_1", decision="approve", edited_public_narration="Dense fog settles.")
    assert d1["ok"] is True and d1["already_decided"] is False
    d2 = gm_review.decide_draft(inst, draft_id="draft_1", decision="approve")
    assert d2["ok"] is True and d2["already_decided"] is True
    d_bad = gm_review.decide_draft(inst, draft_id="draft_1", decision="reject")
    assert d_bad["ok"] is False and d_bad["reason"] == "draft_already_decided"


def test_c4_campaign_eval_telemetry_and_visibility_diff():
    inst = _make_inst()
    investigation.register_catalog(inst, {
        "stub_17": {"title": "Stub 17", "facets": {"back": {"label": "Back", "text": "B7", "version": 1}}},
    })
    investigation.grant_evidence_facet(inst, item_id="stub_17", facet_id="back", recipient_uid="player_a")
    perception.add_personal_overlay(inst, actor_uid="player_b", distorted_text="Shadows whisper.")
    campaign_eval.record_turn_telemetry(inst, round_number=1, llm_requests=2, retry_count=1, prompt_tokens=1200, completion_tokens=300)
    campaign_eval.record_turn_telemetry(inst, round_number=2, llm_requests=1, retry_count=0, prompt_tokens=1000, completion_tokens=250)

    summary = campaign_eval.summarize_campaign_eval(inst)
    assert summary["total_turns"] == 2
    assert summary["total_llm_requests"] == 3
    assert summary["avg_requests_per_turn"] == 1.5
    assert summary["total_retries"] == 1
    diff = summary["visibility_diff"]
    assert diff["distinct_view_count"] == 2
    assert "stub_17:back" in diff["seats"]["player_a"]["evidence_facets"]
    assert diff["seats"]["player_b"]["evidence_facets"] == []


def test_c5_http_routes_isolation_and_permissions():
    async def _run():
        inst = _make_inst()
        party_splits.split_party(
            inst,
            [
                {"group_id": "g_a", "location": "dock", "member_uids": ["player_a"], "clock_minute": 10},
                {"group_id": "g_b", "location": "inn", "member_uids": ["player_b"], "clock_minute": 10},
            ],
        )

        class _StubApi:
            def get_game_instance(self, gk: str):
                return inst if gk == "stage-c-test" else None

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
        stage_c_multiplayer.register(app)

        async with TestClient(TestServer(app)) as client:
            # Player A sees only own subgroup g_a.
            r_a = await client.get("/api/games/stage-c-test/party-splits?user=player_a")
            assert r_a.status == 200
            assert list((await r_a.json())["party_splits"]["groups"].keys()) == ["g_a"]

            # Non-GM cannot access npc-schedules, gm-review, or campaign-eval.
            assert (await client.get("/api/games/stage-c-test/npc-schedules?user=player_a")).status == 403
            assert (await client.get("/api/games/stage-c-test/gm-review?user=player_a")).status == 403
            assert (await client.get("/api/games/stage-c-test/campaign-eval?user=player_a")).status == 403

            # Preview mode cannot send remote messages.
            r_prev = await client.post(
                "/api/games/stage-c-test/party-splits/messages?user=player_a&preview=1",
                json={"recipient_uid": "player_b", "text": "blocked"},
            )
            assert r_prev.status == 403

            # Seat A sends real message; GM can read eval & gm-review.
            r_msg = await client.post(
                "/api/games/stage-c-test/party-splits/messages?user=player_a",
                json={"recipient_uid": "player_b", "text": "On my way", "delay_minutes": 0},
            )
            assert r_msg.status == 200
            msg_json = (await r_msg.json())["message"]
            assert msg_json["delivered"] is True
            # Review P1-5: sender must NEVER receive recipient's private clock via delivered_minute.
            assert msg_json["delivered_minute"] is None
            assert (await client.get("/api/games/stage-c-test/campaign-eval?user=gm_owner")).status == 200

            # Review P1-6: malformed non-dict group spec returns 400 (never 500).
            r_bad_split = await client.post(
                "/api/games/stage-c-test/party-splits/split?user=gm_owner",
                json={"groups": ["bad", "bad"]},
            )
            assert r_bad_split.status == 400

    asyncio.run(_run())


def test_c6_stage_c_adversarial_review_regressions():
    import pytest

    inst = _make_inst()
    # P1-4: CAS check rejects non-empty expected_previous_location when entity has no location yet.
    res_cas = npc_schedules.set_entity_location(
        inst, entity_id="missing_key", entity_kind="unique_item", location="vault",
        expected_previous_location="dock",
    )
    assert res_cas["ok"] is False and res_cas["reason"] == "location_conflict"

    # P1-4: advance_schedules processes chronologically regardless of random/lexicographic agenda_id order.
    npc_schedules.register_agenda(
        inst, npc_id="watchman", location="gate", start_minute=10, end_minute=20,
        action_label="Early patrol", agenda_id="zzz_early",
    )
    npc_schedules.register_agenda(
        inst, npc_id="watchman", location="tower", start_minute=25, end_minute=35,
        action_label="Late patrol", agenda_id="aaa_late",
    )
    npc_schedules.advance_schedules(inst, 40)
    assert npc_schedules.project_for_gm(inst)["entity_locations"]["watchman"]["location"] == "tower"

    # P1-6: duplicate group_id rejected.
    with pytest.raises(ValueError, match="duplicate"):
        party_splits.split_party(inst, [
            {"group_id": "g1", "location": "dock", "member_uids": ["player_a"]},
            {"group_id": "g1", "location": "inn", "member_uids": ["player_b"]},
        ])

    # P1-3: rewind to round without snapshot cleanly resets state instead of leaking future branch.
    party_splits.split_party(inst, [
        {"group_id": "g1", "location": "dock", "member_uids": ["player_a"]},
        {"group_id": "g2", "location": "inn", "member_uids": ["player_b"]},
    ])
    party_splits._on_round_rewind(inst, {}, target_round=0, source="rollback")
    assert party_splits.project_for_viewer(inst, "gm_owner", viewer_is_gm=True)["split_active"] is False


def test_reunion_clock_delivers_once_and_advances_npc():
    from src.engine import module_hooks

    inst = _make_inst()
    inst.world_state["clock"] = {"day": 1, "minute": 100}
    party_splits.split_party(inst, [
        dict(group_id="a", location="hall", member_uids=["player_a"]),
        dict(group_id="b", location="room", member_uids=["player_b"]),
    ], base_minute=100)
    party_splits.send_remote_message(inst, sender_uid="player_a", recipient_uid="player_b", text="hello", delay_minutes=5)
    party_splits.reunite_party(inst)
    npc_schedules.register_agenda(inst, npc_id="watchman", location="gate", start_minute=101,
                                  end_minute=110, action_label="patrol", agenda_id="watch")
    for minute, count in [(104, 0), (105, 1), (106, 1)]:
        inst.world_state["clock"]["minute"] = minute
        module_hooks.run(module_hooks.ROUND_COMMIT, inst, {"round": minute}, None)
        assert len(party_splits.project_for_viewer(inst, "player_b")["messages"]) == count
    assert npc_schedules.project_for_gm(inst)["entity_locations"]["watchman"]["location"] == "gate"


def test_missing_or_rewound_epoch_cannot_commit():
    from src.engine import module_hooks

    inst = _make_inst()
    groups = [dict(group_id="a", location="hall", member_uids=["player_a"]),
              dict(group_id="b", location="room", member_uids=["player_b"])]
    epoch = party_splits.split_party(inst, groups)["fact_epoch"]
    kwargs = dict(group_id="a", delta_minutes=3, committed_fact="new")
    assert party_splits.advance_group_clock(inst, **kwargs)["ok"] is False
    module_hooks.run(module_hooks.ROUND_REWIND_RESTORE, inst, {}, 1, "rewind")
    party_splits.split_party(inst, groups)
    assert party_splits.advance_group_clock(inst, expected_fact_epoch=epoch, **kwargs)["ok"] is False


def test_no_overwrite_after_approval():
    import pytest

    inst = _make_inst()
    gm_review.stage_draft(inst, public_narration="original", draft_id="d")
    assert gm_review.decide_draft(inst, draft_id="d", decision="approve")["ok"]
    with pytest.raises(ValueError):
        gm_review.stage_draft(inst, public_narration="replacement", draft_id="d")
    assert gm_review.project_for_gm(inst)["drafts"][0]["public_narration"] == "original"

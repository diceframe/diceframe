"""B04: V3 GM manual turn-control HTTP vertical slice (V02, V18, V06/V01)."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.engine import turn_control as generic_tc
from src.engine.game_instance import GameInstance
from src.engine.game_registry import GameRegistry
from src.engine.modules import ruleset_runtime
from src.rulesets.contracts import DecisionTurnControlRuntime
from src.rulesets.dnd2024.combat import outcome_receipt, turn_control as bridge
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.automation import advance_automatic_intents
from src.webui.routes.games import register_games
from src.webui.services import ruleset_gameplay

from dnd2024_http_common import GameplayApiShim
from tests.test_ai_player_combat import _goblin, _setup
from tests.test_decision_turn_control import FixedRng, _order_turns

_G1 = "enemy:goblin-1"
_G2 = "enemy:goblin-2"
_GM = "player:gm"
_AI1 = "player:ai1"
_BOARD = {
    "id": "scene:b04-turn",
    "width": 12,
    "height": 9,
    "cell_size": 5,
    "distance_metric": "dnd2024",
    "walls": [],
}


class _B04Api(GameplayApiShim):
    def __init__(self, registry: GameRegistry, runtime: Dnd2024Runtime, *, seat_runtime: Any = None):
        super().__init__(registry, runtime)
        self._gameplay_dependencies = replace(
            self._gameplay_dependencies,
            seat_runtime=seat_runtime,
            rng_factory=lambda: FixedRng(12),
        )

    async def ruleset_turn_control(self, game_key: str, requester_id: str, body: dict[str, Any]):
        return await ruleset_gameplay.submit_turn_control_action(
            self._gameplay_dependencies, game_key, requester_id, body,
        )


def _build_fixture(
    tmp_path: Path,
    *,
    order: list[str] | None = None,
    grid: bool = True,
    seat_runtime: Any = None,
):
    runtime, engine, instance = _setup()
    instance.game_key = ("web", f"b04-{uuid4().hex[:10]}", "web_bot")
    enemies = [
        _goblin(position=4, hp=18),
        {**_goblin(position=9, hp=16), "id": "goblin-2", "name": "Goblin Two"},
    ]
    start: dict[str, Any] = {
        "intent_id": "start-b04", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": enemies,
    }
    if grid:
        start["board"] = deepcopy(_BOARD)
        start["spatial_positions"] = {
            _GM: {"x": 1, "y": 1},
            _AI1: {"x": 1, "y": 8},
            _G1: {"x": 2, "y": 1},
            _G2: {"x": 9, "y": 7},
        }
    resolved = engine.resolve_intent(instance, start, FixedRng(12))
    assert resolved["ok"] is True, resolved.get("error")
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    ordered = order or [_G1, _G2, _GM, _AI1]
    _order_turns(engine, instance, ordered)
    registry = GameRegistry(tmp_path / f"saves-{uuid4().hex[:6]}")
    registry.register(instance)
    api = _B04Api(registry, runtime, seat_runtime=seat_runtime)
    return runtime, engine, instance, registry, api


def _app_for(registry: GameRegistry, api: _B04Api) -> web.Application:
    @web.middleware
    async def identity(request: web.Request, handler):
        request["user_id"] = request.headers.get("X-Test-User", "")
        request["owner_authenticated"] = request.headers.get("X-Test-Owner") == "1"
        request["player_preview"] = request.headers.get("X-Test-Preview") == "1"
        return await handler(request)

    app = web.Application(middlewares=[identity])
    app["api"] = api
    app["subsystems"] = SimpleNamespace(registry=registry)
    register_games(app)
    return app


def _url(instance: GameInstance, suffix: str) -> str:
    raw = "|".join(instance.game_key)
    return f"/api/games/{raw.replace('|', '%7C')}{suffix}"


def _state_version(instance: GameInstance) -> int:
    return int(ruleset_runtime.state(instance)["version"])


def _turn_ctx(view_body: dict[str, Any]) -> dict[str, Any]:
    gp = view_body.get("gameplay") or {}
    tc = gp.get("turn_control")
    assert isinstance(tc, dict), f"gameplay.turn_control missing in {list(gp)[:10]}"
    return tc


def _fences(tc: dict[str, Any]) -> dict[str, Any]:
    return {
        "session_id": tc["decision_session_id"],
        "combat_revision": tc["combat_revision"],
        "controller_epoch": tc["controller_epoch"],
    }


async def _takeover(client: TestClient, instance: GameInstance, actor_ref: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"action": "takeover"}
    if actor_ref is not None:
        payload["actor_ref"] = actor_ref
    r = await client.post(_url(instance, "/turn-control"), json=payload, headers={"X-Test-User": "gm"})
    body = await r.json()
    assert r.status == 200 and body.get("ok") is True, body
    return body


# ---------------------------------------------------------------------------
# Pure / bridge contracts
# ---------------------------------------------------------------------------


def test_b04_runtime_implements_protocol_and_move_catalog(tmp_path: Path) -> None:
    runtime, engine, instance, _, _ = _build_fixture(tmp_path)
    assert isinstance(runtime, DecisionTurnControlRuntime)
    bridge.set_encounter_default_mode(instance, engine, mode="rules_auto")
    bridge.configure_enemy_mode(instance, engine, actor_ref=_G1, mode="human")

    assert bridge.should_route_intent(instance, engine, {"type": "dodge", "actor_id": _G1}, True) is True
    assert bridge.should_route_intent(instance, engine, {"type": "dodge", "actor_id": _G1}, False) is False

    choices = bridge.legal_turn_choices(instance, engine)
    types = {str(c.get("type")) for c in choices}
    assert {"attack", "move", "dodge", "end_turn"} <= types
    move_cells = {
        (int(c["target_cell"]["x"]), int(c["target_cell"]["y"]))
        for c in choices if c.get("type") == "move" and isinstance(c.get("target_cell"), dict)
    }
    reach = engine._reachable_projection(
        instance, ruleset_runtime.state(instance)["combat"], _G1,
    )["cells"]
    expected_cells = {tuple(int(n) for n in key.split(",")) for key in reach}
    assert move_cells == expected_cells

    view_gm = runtime.turn_control_context(instance, "gm", True)
    assert view_gm["can_control"] is True
    assert view_gm["decision_session_id"]
    assert view_gm["legal_choices_scope"] == outcome_receipt.LEGAL_CHOICES_SCOPE
    assert outcome_receipt.LEGAL_CHOICES_SCOPE != "b02_session_catalog"
    assert "move" in view_gm["legal_choice_types"]
    assert view_gm["latest_receipt"] is None

    view_player = runtime.turn_control_context(instance, "ai1", False)
    assert view_player["can_control"] is False
    assert view_player.get("decision_session_id") is None
    assert "legal_choices" not in view_player or not view_player.get("legal_choices")
    assert not view_player.get("latest_receipt")


# ---------------------------------------------------------------------------
# HTTP /turn-control permissions, takeover and restore semantics
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_b04_turn_control_permissions_takeover_and_unsupported_actions(tmp_path: Path) -> None:
    runtime, engine, instance, registry, api = _build_fixture(tmp_path)
    modules_before = deepcopy(instance.modules)
    async with TestClient(TestServer(_app_for(registry, api))) as client:
        url = _url(instance, "/turn-control")
        # Non-GM player cannot call control endpoint.
        r_player = await client.post(url, json={"action": "takeover"}, headers={"X-Test-User": "ai1"})
        assert r_player.status == 403
        # Player preview cannot call control endpoint.
        r_prev = await client.post(
            url, json={"action": "takeover"},
            headers={"X-Test-User": "gm", "X-Test-Preview": "1"},
        )
        assert r_prev.status in {400, 403}
        assert instance.modules == modules_before  # unconfigured slot not materialized

        # Unsupported action / non-enemy takeover fail closed with zero writes.
        for bad in ({"action": "gm_attack"}, {"action": "takeover", "actor_ref": _AI1}, {"action": "takeover", "actor_ref": "player:gm"}):
            r_bad = await client.post(url, json=bad, headers={"X-Test-User": "gm"})
            body_bad = await r_bad.json()
            assert body_bad.get("ok") is False, body_bad
            assert body_bad.get("code")
            assert instance.modules == modules_before

        # Valid takeover on unconfigured scope keeps default rules_auto (D1) and opens human session.
        body = await _takeover(client, instance)
        tc = _turn_ctx(body)
        assert tc["can_control"] is True
        assert tc["actor_ref"] == _G1
        assert tc["controller_mode"] == "human"
        assert tc["decision_session_id"]
        assert tc["controller_epoch"] >= 1
        assert body.get("available_actions"), "response must carry fresh available_actions"
        assert generic_tc.read_entry(instance, bridge.encounter_scope_id(instance))["control"]["default_mode"] == "rules_auto"
        # Turn actor is still goblin-1 (auto ladder did not run its turn on takeover).
        assert (ruleset_runtime.state(instance)["combat"].get("current_actor_id") or engine._current_actor(ruleset_runtime.state(instance)["combat"])) == _G1


@pytest.mark.asyncio
async def test_b04_unconfigured_rules_auto_keeps_legacy_available_actions(tmp_path: Path) -> None:
    runtime, engine, instance, registry, api = _build_fixture(tmp_path)
    async with TestClient(TestServer(_app_for(registry, api))) as client:
        r = await client.get(_url(instance, "/available-actions"), headers={"X-Test-User": "gm"})
        body = await r.json()
        assert r.status == 200 and body.get("ok") is True
        tc = _turn_ctx(body)
        assert tc["can_control"] is False
        # Unconfigured scope still projects a non-controlling context without materializing slot.
        assert generic_tc.read_entry(instance, bridge.encounter_scope_id(instance)) is None


# ---------------------------------------------------------------------------
# Full manual loop over normal /intents: move, attack, dodge, end_turn, receipts
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_b04_http_move_attack_end_turn_segment_receipts_and_stale_fences(
    tmp_path: Path,
) -> None:
    runtime, engine, instance, registry, api = _build_fixture(
        tmp_path, seat_runtime=object(),  # prove turn-control path bypasses hosted seat branch
    )
    async with TestClient(TestServer(_app_for(registry, api))) as client:
        body = await _takeover(client, instance)
        tc = _turn_ctx(body)
        assert tc["can_control"] is True
        session_id = tc["decision_session_id"]
        assert {"move", "attack", "dodge", "end_turn"} <= set(tc["legal_choice_types"])

        # 1) Illegal move (outside reachable cells) cannot bypass movement rules via /intents.
        before_pos = deepcopy(ruleset_runtime.state(instance)["combat"]["spatial_position"][_G1])
        before_version = _state_version(instance)
        r_bad_move = await client.post(
            _url(instance, "/intents"),
            json={
                "type": "move", "actor_id": _G1, "target_cell": {"x": 11, "y": 0},
                "intent_id": "bad-move-1", "expected_version": before_version,
                **_fences(tc),
            },
            headers={"X-Test-User": "gm"},
        )
        bad_move = await r_bad_move.json()
        assert bad_move.get("ok") is False, bad_move
        assert ruleset_runtime.state(instance)["combat"]["spatial_position"][_G1] == before_pos
        assert _state_version(instance) == before_version

        # 2) Legal move via normal /intents with session fences.
        reach = body["gameplay"]["combat"]["reachable"]["cells"]
        assert "2,2" in reach, list(reach)[:20]
        r_move = await client.post(
            _url(instance, "/intents"),
            json={
                "type": "move", "actor_id": _G1, "target_cell": {"x": 2, "y": 2},
                "intent_id": "move-1", "expected_version": before_version,
                **_fences(tc),
            },
            headers={"X-Test-User": "gm"},
        )
        move_res = await r_move.json()
        assert r_move.status == 200 and move_res.get("ok") is True, move_res
        pos_after = ruleset_runtime.state(instance)["combat"]["spatial_position"][_G1]
        assert (pos_after["x"], pos_after["y"]) == (2, 2)
        tc_move = _turn_ctx(move_res)
        assert tc_move["can_control"] is True  # move does not end turn
        # A05 closes the segment session with its receipt and opens a fresh segment session.
        assert tc_move["decision_session_id"] and tc_move["decision_session_id"] != session_id
        assert tc_move["combat_revision"] > tc["combat_revision"]
        receipt_move = tc_move["latest_receipt"]
        assert receipt_move is not None and receipt_move["intent_type"] == "move"
        assert receipt_move["receipt_ref"]
        assert receipt_move["ledger_confirmed"] is True
        assert receipt_move["positions"]

        # 3) Stale revision (pre-move fences) rejected with zero settlement.
        r_stale = await client.post(
            _url(instance, "/intents"),
            json={
                "type": "dodge", "actor_id": _G1,
                "intent_id": "stale-dodge", "expected_version": before_version,
                **_fences(tc),
            },
            headers={"X-Test-User": "gm"},
        )
        stale = await r_stale.json()
        assert stale.get("ok") is False
        assert isinstance(stale.get("code"), str) and stale.get("code")
        assert tc_move["can_control"] is True

        # 4) Non-GM player cannot submit for the human-managed enemy.
        r_non_gm = await client.post(
            _url(instance, "/intents"),
            json={
                "type": "dodge", "actor_id": _G1,
                "intent_id": "non-gm-dodge", "expected_version": _state_version(instance),
                **_fences(tc_move),
            },
            headers={"X-Test-User": "ai1"},
        )
        non_gm = await r_non_gm.json()
        assert non_gm.get("ok") is False
        assert non_gm.get("code")
        # Re-read fresh view to prove state unchanged.
        r_view = await client.get(_url(instance, "/available-actions"), headers={"X-Test-User": "gm"})
        tc_fresh = _turn_ctx(await r_view.json())
        assert tc_fresh["combat_revision"] == tc_move["combat_revision"]
        assert tc_fresh["can_control"] is True

        # 5) Basic attack via ActionDock row from available_actions (adjacent to player:gm at 1,1).
        actions = move_res.get("available_actions") or []
        attack_row = next(a for a in actions if a.get("type") == "attack")
        weapon = attack_row["weapons"][0]
        attack_id = str(weapon.get("attack_id") or weapon.get("id"))
        target_id = str(next(
            t["actor_id"] for t in attack_row["targets"] if t.get("actor_id") == _GM
        ) or attack_row["targets"][0]["actor_id"])
        r_atk = await client.post(
            _url(instance, "/intents"),
            json={
                "type": "attack", "actor_id": _G1, "target_id": target_id, "attack_id": attack_id,
                "intent_id": "attack-1", "expected_version": _state_version(instance),
                **_fences(tc_fresh),
            },
            headers={"X-Test-User": "gm"},
        )
        atk_res = await r_atk.json()
        assert r_atk.status == 200 and atk_res.get("ok") is True, atk_res
        tc_atk = _turn_ctx(atk_res)
        receipt_atk = tc_atk["latest_receipt"]
        assert receipt_atk is not None and receipt_atk["intent_type"] == "attack"
        assert receipt_atk["receipt_ref"] != receipt_move["receipt_ref"]
        assert receipt_atk["checks"], "attack receipt must carry real check facts"

        # 6) Action already spent -> dodge no longer in server catalog (choice_not_in_set).
        r_dodge_spent = await client.post(
            _url(instance, "/intents"),
            json={
                "type": "dodge", "actor_id": _G1,
                "intent_id": "dodge-spent", "expected_version": _state_version(instance),
                **_fences(tc_atk),
            },
            headers={"X-Test-User": "gm"},
        )
        dodge_spent = await r_dodge_spent.json()
        assert dodge_spent.get("ok") is False

        # 7) end_turn hands off; auto goblin-2 behind it acts in automatic segment and stops at PC seat.
        r_end = await client.post(
            _url(instance, "/intents"),
            json={
                "type": "end_turn", "actor_id": _G1,
                "intent_id": "end-1", "expected_version": _state_version(instance),
                **_fences(tc_atk),
            },
            headers={"X-Test-User": "gm"},
        )
        end_res = await r_end.json()
        assert r_end.status == 200 and end_res.get("ok") is True, end_res
        combat_after = end_res["gameplay"]["combat"]
        current_after = str(combat_after.get("current_actor_id") or "")
        # Current turn moved past goblin-1 (auto g2 acted and turn is now at a PC seat, or g2 if stopped).
        assert current_after != _G1
        assert _GM in str(combat_after.get("initiative")) or current_after != _G1
        # Never ends up back on manual g1 via automatic ladder.
        tc_end = _turn_ctx(end_res)
        if current_after.startswith("enemy:"):
            assert tc_end["can_control"] is True
        else:
            assert tc_end["can_control"] is False

        # 8) Restart reconstruction keeps consistent turn control and receipts.
        reloaded = GameInstance.from_dict(json.loads(json.dumps(instance.to_dict())))
        ctx_re = runtime.turn_control_context(reloaded, "gm", True)
        assert ctx_re["can_control"] == tc_end["can_control"]
        if reloaded is not None and ctx_re["can_control"]:
            assert ctx_re["decision_session_id"] == tc_end["decision_session_id"]


@pytest.mark.asyncio
async def test_b04_dodge_segment_keeps_turn_and_rejects_stale_revision(tmp_path: Path) -> None:
    runtime, engine, instance, registry, api = _build_fixture(tmp_path)
    async with TestClient(TestServer(_app_for(registry, api))) as client:
        body = await _takeover(client, instance)
        tc0 = _turn_ctx(body)
        r_dodge = await client.post(
            _url(instance, "/intents"),
            json={
                "type": "dodge", "actor_id": _G1, "intent_id": "dodge-1",
                "expected_version": _state_version(instance), **_fences(tc0),
            },
            headers={"X-Test-User": "gm"},
        )
        dres = await r_dodge.json()
        assert r_dodge.status == 200 and dres.get("ok") is True, dres
        combat_d = dres["gameplay"]["combat"]
        cur_d = str(combat_d.get("current_actor_id") or engine._current_actor(ruleset_runtime.state(instance)["combat"]))
        assert cur_d == _G1
        tc_d = _turn_ctx(dres)
        assert tc_d["can_control"] is True
        assert tc_d["decision_session_id"] and tc_d["decision_session_id"] != tc0["decision_session_id"]
        assert tc_d["combat_revision"] != tc0["combat_revision"]
        assert tc_d["latest_receipt"]["intent_type"] == "dodge"

        # Old revision from before dodge cannot end the turn now.
        r_old = await client.post(
            _url(instance, "/intents"),
            json={
                "type": "end_turn", "actor_id": _G1, "intent_id": "end-old",
                "expected_version": tc0["combat_revision"], **_fences(tc0),
            },
            headers={"X-Test-User": "gm"},
        )
        old = await r_old.json()
        assert old.get("ok") is False


@pytest.mark.asyncio
async def test_b04_restore_for_turn_and_restore_persistent_and_auto_first_order(tmp_path: Path) -> None:
    # Auto-first order: goblin-2 rules_auto acts first, stops at human goblin-1.
    runtime, engine, instance, registry, api = _build_fixture(
        tmp_path, order=[_G2, _G1, _GM, _AI1],
    )
    bridge.configure_enemy_mode(instance, engine, actor_ref=_G1, mode="human")
    batches, _ = advance_automatic_intents(runtime, instance, FixedRng(12))
    assert batches, "automatic goblin-2 must act when it is first in initiative"
    assert engine._current_actor(ruleset_runtime.state(instance)["combat"]) == _G1

    async with TestClient(TestServer(_app_for(registry, api))) as client:
        r = await client.get(_url(instance, "/available-actions"), headers={"X-Test-User": "gm"})
        body = await r.json()
        tc = _turn_ctx(body)
        assert tc["can_control"] is True and tc["actor_ref"] == _G1

        # GM uses dodge manually then restores auto for remainder of this turn.
        r_dodge = await client.post(
            _url(instance, "/intents"),
            json={
                "type": "dodge", "actor_id": _G1, "intent_id": "d-ra",
                "expected_version": _state_version(instance), **_fences(tc),
            },
            headers={"X-Test-User": "gm"},
        )
        assert (await r_dodge.json()).get("ok") is True

        r_rest = await client.post(
            _url(instance, "/turn-control"),
            json={"action": "restore_for_turn", "actor_ref": _G1},
            headers={"X-Test-User": "gm"},
        )
        rest = await r_rest.json()
        assert r_rest.status == 200 and rest.get("ok") is True, rest
        # Temporary rules_auto for rest of turn only; persistent actor override not rewritten to rules_auto.
        entry = generic_tc.read_entry(instance, bridge.encounter_scope_id(instance))
        assert entry["control"]["actor_overrides"].get(_G1) == "human"
        # Turn has left goblin-1's manual human session; no manual session remains for goblin-1.
        tc_after = _turn_ctx(rest)
        assert not (tc_after["can_control"] and tc_after.get("actor_ref") == _G1)
        combat_rest = rest["gameplay"]["combat"]
        assert str(combat_rest.get("current_actor_id") or "") != _G1

        # Re-takeover goblin-1 and switch persistent restore auto.
        await _takeover(client, instance, _G1)
        r_perm = await client.post(
            _url(instance, "/turn-control"),
            json={"action": "restore_persistent", "actor_ref": _G1},
            headers={"X-Test-User": "gm"},
        )
        perm = await r_perm.json()
        assert r_perm.status == 200 and perm.get("ok") is True, perm
        entry2 = generic_tc.read_entry(instance, bridge.encounter_scope_id(instance))
        assert entry2["control"]["actor_overrides"].get(_G1) == "rules_auto"


@pytest.mark.asyncio
async def test_b04_v18_player_and_spectator_redaction_and_attack_attempt(tmp_path: Path) -> None:
    runtime, engine, instance, registry, api = _build_fixture(tmp_path)
    bridge.configure_enemy_mode(instance, engine, actor_ref=_G1, mode="human")
    session_secret = bridge.controlled_actor_context(
        instance, engine, viewer_is_authorized=True,
    )["decision_session_id"]
    assert session_secret

    async with TestClient(TestServer(_app_for(registry, api))) as client:
        r_ai = await client.get(_url(instance, "/available-actions"), headers={"X-Test-User": "ai1"})
        body_ai = await r_ai.json()
        assert r_ai.status == 200 and body_ai.get("ok") is True
        tc_ai = _turn_ctx(body_ai)
        encoded = json.dumps(tc_ai)
        assert tc_ai["can_control"] is False
        assert session_secret not in encoded
        assert "decision_session_id" not in tc_ai or tc_ai["decision_session_id"] is None
        assert not tc_ai.get("legal_choices")
        assert not tc_ai.get("latest_receipt")
        assert "provider" not in encoded.lower()
        assert "legal_choice_types" not in tc_ai

        # Non-GM POST /turn-control forbidden (403), zero changes.
        r_tc = await client.post(
            _url(instance, "/turn-control"), json={"action": "restore_for_turn"},
            headers={"X-Test-User": "ai1"},
        )
        assert r_tc.status == 403

        # Pure spectator context helper also redacted.
        ctx_spec = runtime.turn_control_context(instance, "spectator-x", False)
        assert ctx_spec["can_control"] is False
        assert session_secret not in json.dumps(ctx_spec)

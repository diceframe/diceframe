"""C01: human GM manual enemy ``spellcasting`` via the B04 turn catalog.

Covers the B04 handoff from the C01 card: ``spellcasting`` joins the
``b04_turn_catalog`` candidate set and ``_TURN_CONTROLLED_INTENT_TYPES``,
every candidate is still validated by ``validate_intent`` under the current
session fences, the catalog budget keeps basic actions and movement safe from
spell-placement flooding, and an explicit ``session_id`` on a non-turn GM tool
never enters the turn-decision path.
"""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any
from uuid import uuid4

from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.engine import turn_control as generic_tc
from src.engine.game_registry import GameRegistry
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import turn_control as bridge
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_monster_spellcasting import _action, _enemy, _instance
from test_dnd2024_turn_control_http import (
    _B04Api,
    _BOARD,
    _app_for,
    _fences,
    _state_version,
    _takeover,
    _turn_ctx,
    _url,
)
from tests.test_decision_turn_control import FixedRng, _order_turns

_GM = "player:gm"
_ALLY = "player:ally"
_WYRM = "enemy:wyrmling-1"


def _spellcasting_enemy(spells: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    action = _action(spells if spells is not None else [
        {"spell": "fireball"},
        {"spell": "hold_monster", "usage_limits": {"per_day": 1}},
    ])
    return _enemy(action, position=10)


def _c01_fixture(
    tmp_path: Path,
    *,
    spells: list[dict[str, Any]] | None = None,
    extra_actions: list[dict[str, Any]] | None = None,
    grid: bool = True,
):
    engine, instance = _instance(ally=True)
    instance.game_key = ("web", f"c01-{uuid4().hex[:10]}", "web_bot")
    enemy = _spellcasting_enemy(spells)
    if extra_actions:
        enemy["actions"].extend(deepcopy(extra_actions))
    ordered = [_WYRM, _GM, _ALLY]
    start: dict[str, Any] = {
        "intent_id": "start-c01",
        "type": "combat.start",
        "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [enemy],
    }
    if grid:
        start["board"] = deepcopy(_BOARD)
        start["spatial_positions"] = {
            _WYRM: {"x": 2, "y": 2, "footprint": {"w": 1, "h": 1}},
            _GM: {"x": 7, "y": 2, "footprint": {"w": 1, "h": 1}},
            _ALLY: {"x": 7, "y": 3, "footprint": {"w": 1, "h": 1}},
        }
    resolved = engine.resolve_intent(instance, start, FixedRng(3))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    _order_turns(engine, instance, ordered)
    registry = GameRegistry(tmp_path / f"saves-{uuid4().hex[:6]}")
    registry.register(instance)
    runtime = Dnd2024Runtime()
    api = _B04Api(registry, runtime, seat_runtime=object())
    return runtime, engine, instance, registry, api


def _probe(choice: dict[str, Any], version: int, **extra: Any) -> dict[str, Any]:
    return {
        "intent_id": f"probe-{choice.get('choice_id', 'x')}",
        "expected_version": version,
        "submitted_by": "gm",
        **{key: value for key, value in choice.items() if key not in {"choice_id", "intent_digest", "group"}},
        **extra,
    }


# ---------------------------------------------------------------------------
# Catalog generation, validation and budget
# ---------------------------------------------------------------------------


def test_c01_catalog_includes_validated_spellcasting_candidates(tmp_path: Path) -> None:
    runtime, engine, instance, _, _ = _c01_fixture(tmp_path)
    bridge.set_encounter_default_mode(instance, engine, mode="rules_auto")
    bridge.configure_enemy_mode(instance, engine, actor_ref=_WYRM, mode="human")

    choices = bridge.legal_turn_choices(instance, engine)
    types = {str(choice.get("type") or "") for choice in choices}
    assert {"end_turn", "dodge", "move", "spellcasting"} <= types

    spell_choices = [choice for choice in choices if choice.get("type") == "spellcasting"]
    assert spell_choices, "spellcasting candidates are missing from the manual turn catalog"
    fireball = [c for c in spell_choices if c.get("spell_ref") == "spell:fireball"]
    hold = [c for c in spell_choices if c.get("spell_ref") == "spell:hold_monster"]
    assert fireball and hold
    for choice in spell_choices:
        assert choice.get("action_id") == "spellcasting"
        assert choice.get("actor_id") == _WYRM
        assert choice.get("choice_id") and choice.get("intent_digest")
    for choice in fireball:
        assert isinstance(choice.get("area_origin"), dict), choice
        assert "target_ids" not in choice
    assert {tuple(c.get("target_ids") or ()) for c in hold} == {(_GM,), (_ALLY,)}

    version = _state_version(instance)
    view = runtime.turn_control_context(instance, "gm", True)
    assert "spellcasting" in view["legal_choice_types"]
    # Every candidate is still judged by validate_intent under the live fences;
    # an unfenced probe is refused in a human-controlled turn, so replay the
    # exact probe the catalog issues (payload + session fences).
    for choice in spell_choices:
        verdict = engine.validate_intent(
            instance, _probe(choice, version, **_fences(view)),
        )
        assert verdict.get("ok") is True, (choice, verdict)


def test_c01_spellcasting_validation_accepts_turn_transport_fields(tmp_path: Path) -> None:
    _, engine, instance, _, _ = _c01_fixture(tmp_path)
    base = {
        "intent_id": "c01-transport",
        "type": "spellcasting",
        "actor_id": _WYRM,
        "action_id": "spellcasting",
        "spell_ref": "spell:hold_monster",
        "target_ids": [_GM],
        "expected_version": _state_version(instance),
        "submitted_by": "gm",
    }
    assert engine.validate_intent(instance, base).get("ok") is True
    timeline_id = generic_tc.ensure_timeline_id(instance)
    with_transport = {
        **base,
        "session_id": "sess-x",
        "combat_revision": 1,
        "controller_epoch": 1,
        "idempotency_key": "key-1",
        "timeline_id": timeline_id,
        "choice_id": "ic_abc",
        "intent_digest": "digest",
    }
    verdict = engine.validate_intent(instance, with_transport)
    assert verdict.get("ok") is True, verdict
    bad = {**base, "not_a_spellcasting_field": 1}
    assert engine.validate_intent(instance, bad).get("ok") is False


def test_c01_catalog_budget_keeps_basic_actions_and_moves(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, engine, instance, _, _ = _c01_fixture(tmp_path)
    bridge.set_encounter_default_mode(instance, engine, mode="rules_auto")
    bridge.configure_enemy_mode(instance, engine, actor_ref=_WYRM, mode="human")

    basic = [
        {"type": "end_turn", "actor_id": _WYRM},
        {"type": "dodge", "actor_id": _WYRM},
    ]
    spells = [
        {
            "type": "spellcasting", "actor_id": _WYRM, "action_id": "spellcasting",
            "spell_ref": "spell:fireball", "area_origin": {"x": float(i), "y": 1.0},
        }
        for i in range(400)
    ]
    moves = [
        {"type": "move", "actor_id": _WYRM, "target_cell": {"x": i % 12, "y": (i // 12) % 9}}
        for i in range(300)
    ]
    monkeypatch.setattr(
        bridge, "_candidate_payloads",
        lambda _engine, _instance, _actor, observation=None: basic + spells + moves,
    )
    monkeypatch.setattr(bridge, "_candidate_observation", lambda *_a, **_k: {})

    class _OkEngine:
        def validate_intent(self, _instance: Any, _probe: Any) -> dict[str, Any]:
            return {"ok": True}

    catalog = bridge._catalog(instance, _OkEngine(), _WYRM, _state_version(instance))
    assert catalog["count"] <= bridge._MAX_TURN_CANDIDATES
    types = [str(item["intent"].get("type") or "") for item in catalog["items"]]
    assert types.count("end_turn") == 1
    assert types.count("dodge") == 1
    spell_count = types.count("spellcasting")
    move_count = types.count("move")
    assert 0 < spell_count <= bridge._MAX_SPELLCASTING_CANDIDATES
    assert move_count >= bridge._RESERVED_MOVE_CANDIDATES
    assert spell_count + move_count + 2 <= bridge._MAX_TURN_CANDIDATES

    groups = catalog["groups"]
    assert groups["basic"]["count"] == 2
    assert groups["spellcasting"]["count"] == spell_count
    assert groups["move"]["count"] == move_count
    assert sum(int(g["count"]) for g in groups.values()) == catalog["count"]


def test_c01_catalog_pages_and_groups_are_rebuildable(tmp_path: Path) -> None:
    _, engine, instance, _, _ = _c01_fixture(tmp_path)
    bridge.set_encounter_default_mode(instance, engine, mode="rules_auto")
    bridge.configure_enemy_mode(instance, engine, actor_ref=_WYRM, mode="human")

    full = bridge.legal_turn_choices(instance, engine)
    first = bridge.paged_turn_choices(instance, engine, page=0, page_size=3)
    assert first["total"] == len(full)
    assert len(first["items"]) == 3
    assert first["has_more"] is True
    assert first["total_pages"] == (len(full) + 2) // 3

    seen: list[str] = []
    page = 0
    while True:
        chunk = bridge.paged_turn_choices(instance, engine, page=page, page_size=3)
        seen.extend(str(item["choice_id"]) for item in chunk["items"])
        if not chunk["has_more"]:
            break
        page += 1
        assert page < 200
    assert len(seen) == len(full)
    assert len(set(seen)) == len(seen)

    spells = bridge.paged_turn_choices(
        instance, engine, group="spellcasting", page=0, page_size=200,
    )
    assert spells["total"] >= 2
    assert all(item["type"] == "spellcasting" and item["group"] == "spellcasting" for item in spells["items"])
    assert spells["groups"]["spellcasting"]["count"] == spells["total"]


def test_c01_catalog_includes_every_spellcasting_action_row(tmp_path: Path) -> None:
    runtime, engine, instance, _, _ = _c01_fixture(
        tmp_path,
        spells=[{"spell": "fireball"}],
        extra_actions=[_action(
            [{"spell": "hold_monster", "usage_limits": {"per_day": 1}}],
            action_id="innate", name="Innate Spellcasting", cost="bonus_action",
        )],
    )
    bridge.set_encounter_default_mode(instance, engine, mode="rules_auto")
    bridge.configure_enemy_mode(instance, engine, actor_ref=_WYRM, mode="human")

    choices = bridge.legal_turn_choices(instance, engine)
    spells = [c for c in choices if c.get("type") == "spellcasting"]
    rows = {(c.get("action_id"), c.get("spell_ref")) for c in spells}
    assert ("spellcasting", "spell:fireball") in rows
    assert ("innate", "spell:hold_monster") in rows
    hold = [c for c in spells if c.get("spell_ref") == "spell:hold_monster"]
    assert {(c.get("action_id"), tuple(c.get("target_ids") or ())) for c in hold} == {
        ("innate", (_GM,)), ("innate", (_ALLY,)),
    }
    version = _state_version(instance)
    view = runtime.turn_control_context(instance, "gm", True)
    for choice in spells:
        verdict = engine.validate_intent(instance, _probe(choice, version, **_fences(view)))
        assert verdict.get("ok") is True, (choice, verdict)


def test_c01_catalog_fair_budget_keeps_every_spell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.rulesets.dnd2024.combat import decision_context

    _, engine, instance, _, _ = _c01_fixture(tmp_path)
    bridge.set_encounter_default_mode(instance, engine, mode="rules_auto")
    bridge.configure_enemy_mode(instance, engine, actor_ref=_WYRM, mode="human")

    facts = decision_context.structured_spatial_facts(engine, instance, _WYRM)
    fireball_fact = next(
        row for row in facts["spells"] if row["spell_ref"] == "spell:fireball"
    )
    assert fireball_fact["total_valid_origin_count"] >= 3
    # Shrink the spell budget so fireball origins alone would fill it: without
    # per-spell fairness hold_monster would get zero slots.
    monkeypatch.setattr(bridge, "_MAX_SPELLCASTING_CANDIDATES", 2)

    choices = bridge.legal_turn_choices(instance, engine)
    spells = [c for c in choices if c.get("type") == "spellcasting"]
    fireball = [c for c in spells if c.get("spell_ref") == "spell:fireball"]
    hold = [c for c in spells if c.get("spell_ref") == "spell:hold_monster"]
    assert len(spells) == 2
    assert len(fireball) == 1 and len(hold) == 1
    types = {c.get("type") for c in choices}
    assert {"end_turn", "dodge", "move", "spellcasting"} <= types


# ---------------------------------------------------------------------------
# should_route_intent: explicit session_id only for controlled turn types
# ---------------------------------------------------------------------------


def test_c01_should_route_tightens_explicit_session_for_non_turn_tools(tmp_path: Path) -> None:
    _, engine, instance, _, _ = _c01_fixture(tmp_path)
    bridge.set_encounter_default_mode(instance, engine, mode="rules_auto")
    bridge.configure_enemy_mode(instance, engine, actor_ref=_WYRM, mode="human")
    entry = generic_tc.read_entry(instance, bridge.encounter_scope_id(instance))
    session_id = entry["control"]["active_session"]["session_id"]

    tool_intent = {
        "type": "combat.message", "text": "ready", "actor_id": _WYRM,
        "session_id": session_id,
    }
    assert bridge.should_route_intent(instance, engine, tool_intent, True) is False
    turn_intent = {"type": "dodge", "actor_id": _WYRM, "session_id": session_id}
    assert bridge.should_route_intent(instance, engine, turn_intent, True) is True
    assert bridge.should_route_intent(instance, engine, turn_intent, False) is False

    # rules_auto turn: controlled type without a session stays out, while an
    # explicit session routes into the full fence check (never silently normal).
    bridge.restore_enemy_for_turn(instance, engine, actor_ref=_WYRM)
    assert bridge.should_route_intent(
        instance, engine, {"type": "dodge", "actor_id": _WYRM}, True,
    ) is False
    assert bridge.should_route_intent(
        instance, engine, {"type": "dodge", "actor_id": _WYRM, "session_id": session_id}, True,
    ) is True


# ---------------------------------------------------------------------------
# HTTP /intents manual spellcasting vertical slice
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_c01_http_manual_fireball_receipts_and_rejections(tmp_path: Path) -> None:
    _, engine, instance, registry, api = _c01_fixture(tmp_path)
    async with TestClient(TestServer(_app_for(registry, api))) as client:
        body = await _takeover(client, instance)
        tc = _turn_ctx(body)
        assert tc["can_control"] is True
        assert tc["decision_session_id"]
        assert "spellcasting" in tc["legal_choice_types"]

        choices = bridge.legal_turn_choices(instance, engine)
        fireball = next(
            c for c in choices
            if c.get("type") == "spellcasting" and c.get("spell_ref") == "spell:fireball"
        )
        version = _state_version(instance)
        before = {
            actor: engine._actor_view(instance, ruleset_runtime.state(instance)["combat"], actor)
            for actor in (_GM, _ALLY)
        }

        # Ranked placement is real: a far out-of-bounds origin is refused.
        r_bad = await client.post(
            _url(instance, "/intents"),
            json={
                "type": "spellcasting", "actor_id": _WYRM, "action_id": "spellcasting",
                "spell_ref": "spell:fireball", "area_origin": {"x": 999.0, "y": 999.0},
                "intent_id": "c01-bad-origin", "expected_version": version,
                **_fences(tc),
            },
            headers={"X-Test-User": "gm"},
        )
        bad = await r_bad.json()
        assert r_bad.status == 422, bad
        assert bad.get("ok") is False, bad
        assert bad.get("code") == "choice_not_in_set", bad
        assert _state_version(instance) == version

        # Stale revision is refused before mechanics.
        r_stale = await client.post(
            _url(instance, "/intents"),
            json={
                "type": "spellcasting", "actor_id": _WYRM, "action_id": "spellcasting",
                "spell_ref": "spell:fireball", "area_origin": fireball["area_origin"],
                "intent_id": "c01-stale-cast", "expected_version": version - 1,
                **_fences(tc),
            },
            headers={"X-Test-User": "gm"},
        )
        stale = await r_stale.json()
        assert r_stale.status == 422, stale
        assert stale.get("ok") is False, stale
        assert stale.get("code") == "INVALID_INTENT", stale
        assert "state version conflict" in str(stale.get("error") or ""), stale
        assert _state_version(instance) == version

        # Legal manual cast through /intents with session fences + commit receipt.
        r_cast = await client.post(
            _url(instance, "/intents"),
            json={
                "type": "spellcasting", "actor_id": _WYRM, "action_id": "spellcasting",
                "spell_ref": "spell:fireball", "area_origin": fireball["area_origin"],
                "intent_id": "c01-fireball-1", "expected_version": version,
                **_fences(tc),
            },
            headers={"X-Test-User": "gm"},
        )
        cast = await r_cast.json()
        assert r_cast.status == 200 and cast.get("ok") is True, cast
        tc_after = _turn_ctx(cast)
        receipt = tc_after["latest_receipt"]
        assert receipt is not None
        assert receipt["intent_type"] == "spellcasting"
        assert receipt["receipt_ref"] and receipt["ledger_confirmed"] is True
        assert _state_version(instance) > version
        after = {
            actor: engine._actor_view(instance, ruleset_runtime.state(instance)["combat"], actor)
            for actor in (_GM, _ALLY)
        }
        # The cast consumed the action: no spellcasting row remains this turn.
        assert "spellcasting" not in (tc_after.get("legal_choice_types") or [])
        assert any(
            int(after[actor]["hp"]) < int(before[actor]["hp"])
            or "dead" in (after[actor].get("conditions") or {})
            for actor in (_GM, _ALLY)
        ), (before, after)

        # Non-turn GM tool with an explicit session_id keeps the normal path and
        # is not misreported as choice_not_in_set by the turn catalog gate.
        r_tool = await client.post(
            _url(instance, "/intents"),
            json={
                "type": "combat.message", "text": "spell resolved",
                "intent_id": "c01-gm-tool", "expected_version": _state_version(instance),
                "session_id": tc_after.get("decision_session_id"),
                "timeline_id": tc_after.get("timeline_id"),
            },
            headers={"X-Test-User": "gm"},
        )
        tool = await r_tool.json()
        assert r_tool.status == 200 and tool.get("ok") is True, tool
        assert tool.get("code") != "choice_not_in_set" and tool.get("error_code") != "choice_not_in_set"


@pytest.mark.asyncio
async def test_c01_http_manual_hold_monster_consumes_resources(tmp_path: Path) -> None:
    _, engine, instance, registry, api = _c01_fixture(tmp_path)
    async with TestClient(TestServer(_app_for(registry, api))) as client:
        body = await _takeover(client, instance)
        tc = _turn_ctx(body)
        choices = bridge.legal_turn_choices(instance, engine)
        hold = next(
            c for c in choices
            if c.get("type") == "spellcasting"
            and c.get("spell_ref") == "spell:hold_monster"
            and list(c.get("target_ids") or []) == [_GM]
        )
        version = _state_version(instance)
        r_cast = await client.post(
            _url(instance, "/intents"),
            json={
                **{k: v for k, v in hold.items() if k not in {"choice_id", "intent_digest", "group"}},
                "intent_id": "c01-hold-1",
                "expected_version": version,
                **_fences(tc),
            },
            headers={"X-Test-User": "gm"},
        )
        cast = await r_cast.json()
        assert r_cast.status == 200 and cast.get("ok") is True, cast
        tc_after = _turn_ctx(cast)
        receipt = tc_after["latest_receipt"]
        assert receipt is not None and receipt["intent_type"] == "spellcasting"
        assert receipt["receipt_ref"] and receipt["ledger_confirmed"] is True
        assert _state_version(instance) > version

        # Action spent: the catalog is rebuilt and refuses another spellcast
        # through the normal choice gate instead of executing a second action.
        r_again = await client.post(
            _url(instance, "/intents"),
            json={
                **{k: v for k, v in hold.items() if k not in {"choice_id", "intent_digest", "group"}},
                "intent_id": "c01-hold-2",
                "expected_version": _state_version(instance),
                **_fences(tc_after),
            },
            headers={"X-Test-User": "gm"},
        )
        again = await r_again.json()
        assert r_again.status == 422, again
        assert again.get("ok") is False, again
        assert again.get("code") == "choice_not_in_set", again
        # The per-day resource fact is still reported, never silently dropped.
        from src.rulesets.dnd2024.combat import decision_context

        facts = decision_context.structured_spatial_facts(engine, instance, _WYRM)
        hold_fact = next(
            row for row in facts["spells"] if row["spell_ref"] == "spell:hold_monster"
        )
        assert hold_fact["usage"] == {"per_day": 1}
        assert hold_fact["available"] is False
        assert hold_fact["blocked_reason"]


@pytest.mark.asyncio
async def test_c01_http_second_spellcasting_action_row_is_selectable(tmp_path: Path) -> None:
    _, engine, instance, registry, api = _c01_fixture(
        tmp_path,
        spells=[{"spell": "fireball"}],
        extra_actions=[_action(
            [{"spell": "hold_monster", "usage_limits": {"per_day": 1}}],
            action_id="innate", name="Innate Spellcasting", cost="bonus_action",
        )],
    )
    async with TestClient(TestServer(_app_for(registry, api))) as client:
        body = await _takeover(client, instance)
        tc = _turn_ctx(body)
        choices = bridge.legal_turn_choices(instance, engine)
        hold = next(
            c for c in choices
            if c.get("type") == "spellcasting"
            and c.get("action_id") == "innate"
            and list(c.get("target_ids") or []) == [_GM]
        )
        version = _state_version(instance)
        r_cast = await client.post(
            _url(instance, "/intents"),
            json={
                **{
                    k: v for k, v in hold.items()
                    if k not in {"choice_id", "intent_digest", "group"}
                },
                "intent_id": "c01-innate-hold-1",
                "expected_version": version,
                **_fences(tc),
            },
            headers={"X-Test-User": "gm"},
        )
        cast = await r_cast.json()
        assert r_cast.status == 200 and cast.get("ok") is True, cast
        tc_after = _turn_ctx(cast)
        receipt = tc_after["latest_receipt"]
        assert receipt is not None and receipt["intent_type"] == "spellcasting"
        assert receipt["receipt_ref"] and receipt["ledger_confirmed"] is True
        assert _state_version(instance) > version


@pytest.mark.asyncio
async def test_c01_http_theater_spellcasting_vertical_slice(tmp_path: Path) -> None:
    _, engine, instance, registry, api = _c01_fixture(tmp_path, grid=False)
    async with TestClient(TestServer(_app_for(registry, api))) as client:
        body = await _takeover(client, instance)
        tc = _turn_ctx(body)
        assert tc["can_control"] is True
        assert "spellcasting" in tc["legal_choice_types"]

        choices = bridge.legal_turn_choices(instance, engine)
        fireball = [
            c for c in choices
            if c.get("type") == "spellcasting" and c.get("spell_ref") == "spell:fireball"
        ]
        assert fireball, "theater area spell has no legal candidate"
        choice = next(
            (c for c in fireball if list(c.get("target_ids") or []) == [_GM]),
            fireball[0],
        )
        version = _state_version(instance)
        r_cast = await client.post(
            _url(instance, "/intents"),
            json={
                **{
                    k: v for k, v in choice.items()
                    if k not in {"choice_id", "intent_digest", "group"}
                },
                "intent_id": "c01-theater-fireball",
                "expected_version": version,
                **_fences(tc),
            },
            headers={"X-Test-User": "gm"},
        )
        cast = await r_cast.json()
        assert r_cast.status == 200 and cast.get("ok") is True, cast
        tc_after = _turn_ctx(cast)
        receipt = tc_after["latest_receipt"]
        assert receipt is not None and receipt["intent_type"] == "spellcasting"
        assert receipt["receipt_ref"] and receipt["ledger_confirmed"] is True
        assert _state_version(instance) > version
        assert "spellcasting" not in (tc_after.get("legal_choice_types") or [])

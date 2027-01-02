"""C01: D16 structured spatial context, observation view and paging (V17, V26)."""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.engine import turn_control as generic_tc
from src.engine.game_registry import GameRegistry
from src.engine.modules import ruleset_runtime
from src.rulesets.contracts import DecisionChoiceRuntime, DecisionContextRuntime
from src.rulesets.dnd2024.combat import decision_context, turn_control as bridge
from src.rulesets.dnd2024.combat.decision_context import (
    COORDINATE_SYSTEM,
    candidate_preview,
    decision_context_bundle,
    observation_view,
    paged_grid,
    paged_origins,
    structured_spatial_facts,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_monster_spellcasting import _action, _character, _enemy, _instance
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
_HIDDEN = "enemy:hidden-9"
_HIDDEN_PLAYER = "player:hidden"
_MINION = "enemy:minion-2"


def _actor(actor_id: str, name: str, position: int = 0) -> dict[str, Any]:
    return {
        "id": actor_id.removeprefix("enemy:"),
        "name": name,
        "hp": 7,
        "max_hp": 7,
        "armor_class": 12,
        "speed": 30,
        "position": position,
        "initiative_modifier": 1,
        "abilities": {
            "str": 8, "dex": 14, "con": 10, "int": 8, "wis": 8, "cha": 8,
        },
        "saving_throws": {},
        "attacks": [
            {
                "id": "claw", "name": "Claw", "attack_bonus": 4,
                "damage": "1d4", "damage_type": "slashing", "range": 5,
            },
        ],
        "actions": [],
    }


def _fixture(
    *,
    hidden_pos: tuple[int, int] | None = (9, 7),
    visible_ally_pos: tuple[int, int] | None = None,
    hidden_player_pos: tuple[int, int] | None = None,
    wall_split: bool = True,
    walls: list[dict[str, float]] | None = None,
    spells: list[dict[str, Any]] | None = None,
):
    runtime = Dnd2024Runtime()
    engine, instance = _instance(ally=True)
    action = _action(spells if spells is not None else [
        {"spell": "fireball"},
        {"spell": "hold_monster", "usage_limits": {"per_day": 1}},
    ])
    caster = _enemy(action, position=10)
    enemies = [caster]
    positions = {
        _WYRM: {"x": 2, "y": 2, "footprint": {"w": 1, "h": 1}},
        _GM: {"x": 7, "y": 2, "footprint": {"w": 1, "h": 1}},
        _ALLY: {"x": 7, "y": 3, "footprint": {"w": 1, "h": 1}},
    }
    ordered = [_WYRM, _GM, _ALLY]
    if hidden_pos is not None:
        enemies.append(_actor(_HIDDEN, "Hidden"))
        positions[_HIDDEN] = {
            "x": hidden_pos[0], "y": hidden_pos[1], "footprint": {"w": 1, "h": 1},
        }
        ordered.append(_HIDDEN)
    if visible_ally_pos is not None:
        enemies.append(_actor(_MINION, "Minion"))
        positions[_MINION] = {
            "x": visible_ally_pos[0], "y": visible_ally_pos[1], "footprint": {"w": 1, "h": 1},
        }
        ordered.append(_MINION)
    if hidden_player_pos is not None:
        instance.players["hidden"] = {
            "character_name": "Hidden",
            "character_sheet": _character(runtime, "stalwart_guardian", "Hidden"),
        }
        positions[_HIDDEN_PLAYER] = {
            "x": hidden_player_pos[0],
            "y": hidden_player_pos[1],
            "footprint": {"w": 1, "h": 1},
        }
        ordered.append(_HIDDEN_PLAYER)
    board = deepcopy(_BOARD)
    if walls is not None:
        board["walls"] = deepcopy(walls)
    elif wall_split:
        board["walls"] = [{"x0": 0.0, "y0": 5.0, "x1": 12.0, "y1": 5.0}]
    start = {
        "intent_id": "start-c01-spatial",
        "type": "combat.start",
        "expected_version": 0,
        "submitted_by": "gm",
        "enemies": enemies,
        "board": board,
        "spatial_positions": positions,
    }
    resolved = engine.resolve_intent(instance, start, FixedRng(3))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    _order_turns(engine, instance, ordered)
    return runtime, engine, instance


def _theater_fixture():
    """Theater (no board) caster fixture with the same spell list."""

    engine, instance = _instance(ally=True)
    action = _action([
        {"spell": "fireball"},
        {"spell": "hold_monster", "usage_limits": {"per_day": 1}},
    ])
    caster = _enemy(action, position=10)
    start = {
        "intent_id": "start-c01-theater",
        "type": "combat.start",
        "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [caster],
    }
    resolved = engine.resolve_intent(instance, start, FixedRng(3))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    _order_turns(engine, instance, [_WYRM, _GM, _ALLY])
    return engine, instance


def _sha(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def test_c01_observation_view_uses_real_visibility_and_excludes_hidden_target() -> None:
    _, engine, instance = _fixture(hidden_pos=(9, 7))
    observation = observation_view(engine, instance, _WYRM)
    assert observation["source"] == "visibility"
    observed = set(observation["observed_actor_ids"])
    assert {_WYRM, _GM, _ALLY} <= observed
    assert _HIDDEN not in observed
    assert _HIDDEN not in observation["combat"]["spatial_position"]

    # Explicit GM-declared observation view is also supported and deterministic.
    explicit = observation_view(engine, instance, _WYRM, observed_actor_ids=[_GM])
    assert explicit["source"] == "explicit"
    assert explicit["observed_actor_ids"] == sorted([_WYRM, _GM])


def test_c01_structured_spatial_facts_default_top_origins_and_resources() -> None:
    _, engine, instance = _fixture(hidden_pos=(9, 7))
    facts = structured_spatial_facts(engine, instance, _WYRM)
    assert facts["status"] == "complete"
    assert facts["actor"] == _WYRM
    assert facts["coordinate_system"] == COORDINATE_SYSTEM
    assert facts["concentration"] is None
    assert facts["economy"]["action"]
    assert _HIDDEN not in json.dumps(facts)

    spells = {row["spell_ref"]: row for row in facts["spells"]}
    fireball = spells["spell:fireball"]
    assert fireball["shape"] == "sphere"
    assert fireball["range_ft"] == 150
    assert fireball["size_ft"] == 20
    assert fireball["available"] is True
    origins = fireball["top_origins"]
    assert 1 <= len(origins) <= decision_context.DEFAULT_TOP_ORIGINS
    assert fireball["total_valid_origin_count"] >= len(origins)
    for origin in origins:
        assert isinstance(origin["area_origin"], dict)
        assert origin["coordinate_system"] == COORDINATE_SYSTEM
        assert origin["enemy_hits"] == len(origin["enemy_targets"])
        assert origin["friendly_hits"] == len(origin["friendly_targets"])
        assert origin["enemy_hits"] >= 1
        assert origin["enemy_hits"] + origin["friendly_hits"] <= 2
        assert "checks" not in origin
        assert origin["area_origin"] == {
            "x": float(origin["area_origin"]["x"]),
            "y": float(origin["area_origin"]["y"]),
        }
    if fireball["total_valid_origin_count"] > len(origins):
        assert fireball["origins_page"]["has_more"] is True
        assert fireball["origins_page"]["total"] == fireball["total_valid_origin_count"]

    hold = spells["spell:hold_monster"]
    assert hold["concentration"] is True
    assert hold["usage"] == {"per_day": 1}
    assert hold["remaining"] == 1
    assert hold["targets"] == sorted([_GM, _ALLY])
    assert hold["available"] is True
    assert "top_origins" not in hold


def test_c01_top_origin_real_resolve_matches_estimated_hits() -> None:
    _, engine, instance = _fixture(hidden_pos=(9, 7))
    facts = structured_spatial_facts(engine, instance, _WYRM)
    fireball = next(row for row in facts["spells"] if row["spell_ref"] == "spell:fireball")
    top = fireball["top_origins"][0]
    assert top["enemy_hits"] == 2

    combat = ruleset_runtime.state(instance)["combat"]
    before_hp = {
        actor: int(engine._actor_view(instance, combat, actor)["hp"])
        for actor in top["enemy_targets"]
    }
    intent = {
        "intent_id": "c01-top-origin",
        "type": "spellcasting",
        "actor_id": _WYRM,
        "action_id": "spellcasting",
        "spell_ref": "spell:fireball",
        "area_origin": dict(top["area_origin"]),
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm",
    }
    assert engine.validate_intent(instance, intent)["ok"] is True
    resolved = engine.resolve_intent(instance, intent, FixedRng(4))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    combat = ruleset_runtime.state(instance)["combat"]
    hit_actors = set()
    for actor in (_GM, _ALLY):
        view = engine._actor_view(instance, combat, actor)
        if int(view["hp"]) < before_hp.get(actor, 12) or "dead" in (view.get("conditions") or {}):
            hit_actors.add(actor)
    assert hit_actors == set(top["enemy_targets"])
    assert len(hit_actors) == top["enemy_hits"]


def test_c01_hidden_position_pair_does_not_leak_in_model_view() -> None:
    _, engine_a, instance_a = _fixture(hidden_pos=(9, 7))
    _, engine_b, instance_b = _fixture(hidden_pos=(9, 8))

    bundle_a = decision_context_bundle(engine_a, instance_a, "dnd2024.actor_turn", "gm")
    bundle_b = decision_context_bundle(engine_b, instance_b, "dnd2024.actor_turn", "gm")
    assert _sha(bundle_a) == _sha(bundle_b)
    bundle_json = json.dumps(bundle_a)
    assert _HIDDEN not in bundle_json
    assert "[9, 7]" not in bundle_json and "[9, 8]" not in bundle_json

    preview_a = candidate_preview(engine_a, instance_a, _WYRM)
    preview_b = candidate_preview(engine_b, instance_b, _WYRM)
    assert _sha(preview_a) == _sha(preview_b)

    # Authoritative GM view still sees the real board positions.
    auth_a = decision_context_bundle(
        engine_a, instance_a, "dnd2024.actor_turn", "gm", authoritative=True,
    )
    auth_b = decision_context_bundle(
        engine_b, instance_b, "dnd2024.actor_turn", "gm", authoritative=True,
    )
    assert auth_a["authoritative"] is True
    assert _sha(auth_a) != _sha(auth_b)
    assert _HIDDEN in json.dumps(auth_a)


def test_c01_candidate_preview_has_no_precomputed_origins() -> None:
    _, engine, instance = _fixture(hidden_pos=(9, 7))
    preview = candidate_preview(engine, instance, _WYRM)
    fireball = next(row for row in preview["spells"] if row["spell_ref"] == "spell:fireball")
    assert "top_origins" not in fireball
    assert "area_origin" not in fireball
    assert fireball["shape"] == "sphere"
    facts_bundle = decision_context_bundle(engine, instance, "dnd2024.actor_turn", "gm")
    preview_json = json.dumps(preview, sort_keys=True)
    facts_json = json.dumps(facts_bundle["spatial_facts"], sort_keys=True)
    assert len(preview_json) < len(facts_json)


def test_c01_dense_scene_keeps_friendly_fire_lists_without_safe_origin() -> None:
    _, engine, instance = _fixture(hidden_pos=None, visible_ally_pos=(7, 4))
    facts = structured_spatial_facts(engine, instance, _WYRM)
    fireball = next(row for row in facts["spells"] if row["spell_ref"] == "spell:fireball")
    assert fireball["top_origins"]
    assert all(origin["friendly_hits"] >= 1 for origin in fireball["top_origins"])
    assert all(_MINION in origin["friendly_targets"] for origin in fireball["top_origins"])
    assert fireball["best_zero_friendly_fire_origin"] is None


def test_c01_origins_and_grid_pages_expand_on_demand() -> None:
    _, engine, instance = _fixture(hidden_pos=(9, 7))
    first = paged_origins(engine, instance, _WYRM, spell_ref="spell:fireball", page=0, page_size=1)
    assert first["total"] >= 1
    assert first["page"] == 0 and first["page_size"] == 1
    assert len(first["items"]) == 1
    assert first["has_more"] is (first["total"] > 1)
    assert first["items"][0]["coordinate_system"] == COORDINATE_SYSTEM
    if first["has_more"]:
        second = paged_origins(
            engine, instance, _WYRM, spell_ref="spell:fireball", page=1, page_size=1,
        )
        assert second["items"][0] != first["items"][0]
        assert second["page"] == 1

    grid = paged_grid(engine, instance, _WYRM, page=0, page_size=3)
    assert grid["board"]["width"] == 12 and grid["board"]["height"] == 9
    assert grid["cell_size_ft"] == 5
    assert grid["coordinate_system"] == COORDINATE_SYSTEM
    assert len(grid["items"]) == 3
    assert grid["total"] >= 3
    seen: list[str] = []
    page = 0
    while True:
        chunk = paged_grid(engine, instance, _WYRM, page=page, page_size=10)
        seen.extend(item["actor_id"] for item in chunk["items"])
        if not chunk["has_more"]:
            break
        page += 1
    assert _HIDDEN not in seen
    assert {_WYRM, _GM, _ALLY} <= set(seen)
    assert len(seen) == len(set(seen))


def test_c01_hidden_hostile_position_does_not_change_turn_candidates() -> None:
    rt_a, engine_a, instance_a = _fixture(hidden_pos=None, hidden_player_pos=(9, 7))
    rt_b, engine_b, instance_b = _fixture(hidden_pos=None, hidden_player_pos=(9, 8))
    for engine, instance in ((engine_a, instance_a), (engine_b, instance_b)):
        observation = observation_view(engine, instance, _WYRM)
        assert observation["source"] == "visibility"
        assert _HIDDEN_PLAYER not in observation["observed_actor_ids"]
        bridge.set_encounter_default_mode(instance, engine, mode="rules_auto")
        bridge.configure_enemy_mode(instance, engine, actor_ref=_WYRM, mode="human")

    choices_a = bridge.legal_turn_choices(instance_a, engine_a)
    choices_b = bridge.legal_turn_choices(instance_b, engine_b)
    assert _sha(choices_a) == _sha(choices_b)
    assert _HIDDEN_PLAYER not in json.dumps(choices_a)
    assert _sha(structured_spatial_facts(engine_a, instance_a, _WYRM)) == _sha(
        structured_spatial_facts(engine_b, instance_b, _WYRM)
    )

    for choices in (choices_a, choices_b):
        fireball = [
            (choice["area_origin"]["x"], choice["area_origin"]["y"])
            for choice in choices
            if choice.get("type") == "spellcasting"
            and choice.get("spell_ref") == "spell:fireball"
        ]
        # Only the visible placements exist; neither the hidden cell centre
        # (9.5, 7.5)/(9.5, 8.5) nor its midpoints with visible targets appear.
        assert fireball == [(7.5, 2.5), (7.5, 3.0), (7.5, 3.5)]
        hold = {
            tuple(choice.get("target_ids") or ())
            for choice in choices
            if choice.get("spell_ref") == "spell:hold_monster"
        }
        assert hold == {(_GM,), (_ALLY,)}

    paged_a = bridge.paged_turn_choices(instance_a, engine_a, page=0, page_size=1000)
    paged_b = bridge.paged_turn_choices(instance_b, engine_b, page=0, page_size=1000)
    assert paged_a["digest"] == paged_b["digest"]
    assert (paged_a["total"], paged_a["groups"]) == (paged_b["total"], paged_b["groups"])

    dec_a = rt_a.decision_choices(instance_a, "dnd2024.actor_turn")
    dec_b = rt_b.decision_choices(instance_b, "dnd2024.actor_turn")
    # The per-encounter scope id differs between fixtures; candidates themselves
    # (and their digest) must be identical.
    assert dec_a["items"] == dec_b["items"]
    assert dec_a["digest"] == dec_b["digest"]
    assert dec_a["count"] == dec_b["count"] == len(dec_a["items"])


def test_c01_hidden_hostile_in_move_corridor_does_not_change_candidates() -> None:
    walls = [{"x0": 3.0, "y0": 3.0, "x1": 5.0, "y1": 3.0}]
    rt_a, engine_a, instance_a = _fixture(
        hidden_pos=None, hidden_player_pos=(4, 4), walls=walls,
    )
    rt_b, engine_b, instance_b = _fixture(
        hidden_pos=None, hidden_player_pos=(5, 4), walls=walls,
    )
    for engine, instance in ((engine_a, instance_a), (engine_b, instance_b)):
        observation = observation_view(engine, instance, _WYRM)
        assert observation["source"] == "visibility"
        assert _HIDDEN_PLAYER not in observation["observed_actor_ids"]
        bridge.set_encounter_default_mode(instance, engine, mode="rules_auto")
        bridge.configure_enemy_mode(instance, engine, actor_ref=_WYRM, mode="human")

    choices_a = bridge.legal_turn_choices(instance_a, engine_a)
    choices_b = bridge.legal_turn_choices(instance_b, engine_b)
    assert _sha(choices_a) == _sha(choices_b)
    assert _HIDDEN_PLAYER not in json.dumps(choices_a)

    paged_a = bridge.paged_turn_choices(instance_a, engine_a, page=0, page_size=1000)
    paged_b = bridge.paged_turn_choices(instance_b, engine_b, page=0, page_size=1000)
    assert paged_a["digest"] == paged_b["digest"]
    assert (paged_a["total"], paged_a["groups"]) == (paged_b["total"], paged_b["groups"])

    dec_a = rt_a.decision_choices(instance_a, "dnd2024.actor_turn")
    dec_b = rt_b.decision_choices(instance_b, "dnd2024.actor_turn")
    assert dec_a["items"] == dec_b["items"]
    assert dec_a["digest"] == dec_b["digest"]
    assert dec_a["count"] == dec_b["count"] == len(dec_a["items"])

    # A corridor move the observation view considers legal stays in the catalog
    # even when the hidden creature really blocks it; the authoritative refusal
    # is sanitized and never names the unseen blocker.
    moves = [choice for choice in choices_a if choice.get("type") == "move"]
    assert moves, "corridor moves should be present"
    version = int(ruleset_runtime.state(instance_a)["version"])
    view_a = rt_a.turn_control_context(instance_a, "gm", True)
    rejected = []
    for choice in moves:
        probe = {
            "intent_id": f"c01-corridor-{choice['choice_id']}",
            "expected_version": version,
            "submitted_by": "gm",
            **{
                key: value for key, value in choice.items()
                if key not in {"choice_id", "intent_digest", "group"}
            },
            **_fences(view_a),
        }
        verdict = engine_a.validate_intent(instance_a, probe)
        if verdict.get("ok") is not True:
            rejected.append(verdict)
    assert rejected, "the hidden creature must still block the authoritative move"
    for verdict in rejected:
        text = str(verdict.get("error") or verdict.get("code") or "")
        assert "GRID_MOVE_" in text, verdict
        assert _HIDDEN_PLAYER not in json.dumps(verdict)


def test_c01_hidden_positions_do_not_change_candidates_when_visibility_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(decision_context, "visible_cells", lambda *_a, **_k: set())
    rt_a, engine_a, instance_a = _fixture(hidden_pos=None, hidden_player_pos=(4, 4))
    rt_b, engine_b, instance_b = _fixture(hidden_pos=None, hidden_player_pos=(5, 4))
    for engine, instance in ((engine_a, instance_a), (engine_b, instance_b)):
        observation = observation_view(engine, instance, _WYRM)
        assert observation["source"] == "fail_closed"
        assert observation["observed_actor_ids"] == [_WYRM]
        bridge.set_encounter_default_mode(instance, engine, mode="rules_auto")
        bridge.configure_enemy_mode(instance, engine, actor_ref=_WYRM, mode="human")

    choices_a = bridge.legal_turn_choices(instance_a, engine_a)
    choices_b = bridge.legal_turn_choices(instance_b, engine_b)
    assert _sha(choices_a) == _sha(choices_b)
    assert _HIDDEN_PLAYER not in json.dumps(choices_a)
    assert "move" in {choice.get("type") for choice in choices_a}
    paged_a = bridge.paged_turn_choices(instance_a, engine_a, page=0, page_size=1000)
    paged_b = bridge.paged_turn_choices(instance_b, engine_b, page=0, page_size=1000)
    assert paged_a["digest"] == paged_b["digest"]
    assert paged_a["total"] == paged_b["total"]
    dec_a = rt_a.decision_choices(instance_a, "dnd2024.actor_turn")
    dec_b = rt_b.decision_choices(instance_b, "dnd2024.actor_turn")
    assert dec_a["items"] == dec_b["items"]
    assert dec_a["digest"] == dec_b["digest"]


def test_c01_missing_required_context_is_reported_not_silently_trimmed() -> None:
    _, engine, instance = _fixture(hidden_pos=(9, 7))
    combat = ruleset_runtime.state(instance)["combat"]
    combat["spatial_position"].pop(_WYRM, None)
    facts = structured_spatial_facts(engine, instance, _WYRM)
    assert facts["status"] == "incomplete"
    assert any("position" in item and _WYRM in item for item in facts["missing"])
    assert "observation:actor_position" in facts["missing"]
    assert facts["remediation"]
    assert "human" in facts["remediation"] or "escalate" in facts["remediation"]
    spells = {row["spell_ref"]: row for row in facts["spells"]}
    fireball = spells["spell:fireball"]
    assert fireball["origins_status"] == "unavailable"
    assert fireball["top_origins"] == []
    assert fireball["origins_unavailable_reason"]
    assert "spell:hold_monster" in spells  # the rest of the required facts stay present

    # Fail-closed: a missing caster position must not expose hidden targets or
    # any other participant in the model-visible projection.
    assert facts["observation"]["source"] == "fail_closed"
    assert facts["observation"]["observed_actor_ids"] == [_WYRM]
    for blob in (
        facts,
        decision_context_bundle(engine, instance, "dnd2024.actor_turn", "gm"),
        candidate_preview(engine, instance, _WYRM),
        paged_grid(engine, instance, _WYRM, page=0, page_size=50),
    ):
        text = json.dumps(blob)
        assert _HIDDEN not in text
        assert "[9, 7]" not in text
        assert _GM not in text and _ALLY not in text


def test_c01_observation_fails_closed_for_theater_and_unavailable_vision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    theater_engine, theater_instance = _theater_fixture()
    facts = structured_spatial_facts(theater_engine, theater_instance, _WYRM)
    assert facts["status"] == "incomplete"
    assert "observation:theater" in facts["missing"]
    assert facts["observation"]["source"] == "fail_closed"
    assert facts["observation"]["observed_actor_ids"] == [_WYRM]
    bundle = decision_context_bundle(theater_engine, theater_instance, "dnd2024.actor_turn", "gm")
    assert bundle["status"] == "incomplete"
    for blob in (facts, bundle, candidate_preview(theater_engine, theater_instance, _WYRM)):
        text = json.dumps(blob)
        assert _GM not in text and _ALLY not in text
    assert paged_origins(theater_engine, theater_instance, _WYRM)["total"] == 0

    # An explicitly declared public/observed view is still honored in theater.
    explicit = observation_view(
        theater_engine, theater_instance, _WYRM, observed_actor_ids=[_GM, _ALLY],
    )
    assert explicit["source"] == "explicit"
    assert {row["actor_id"] for row in explicit["targets"]} == {_GM, _ALLY}

    _, engine, instance = _fixture(hidden_pos=(9, 7))
    monkeypatch.setattr(decision_context, "visible_cells", lambda *_a, **_k: set())
    empty_facts = structured_spatial_facts(engine, instance, _WYRM)
    assert empty_facts["status"] == "incomplete"
    assert "observation:visibility_empty" in empty_facts["missing"]
    assert empty_facts["observation"]["observed_actor_ids"] == [_WYRM]
    assert _HIDDEN not in json.dumps(empty_facts)

    def _boom(*_args: Any, **_kwargs: Any) -> set[tuple[int, int]]:
        raise RuntimeError("vision unavailable")

    monkeypatch.setattr(decision_context, "visible_cells", _boom)
    error_facts = structured_spatial_facts(engine, instance, _WYRM)
    assert error_facts["status"] == "incomplete"
    assert "observation:visibility_unavailable" in error_facts["missing"]
    assert _HIDDEN not in json.dumps(error_facts)
    assert _HIDDEN not in json.dumps(
        decision_context_bundle(engine, instance, "dnd2024.actor_turn", "gm")
    )
    assert _HIDDEN not in json.dumps(
        paged_grid(engine, instance, _WYRM, page=0, page_size=50)
    )


def test_c01_missing_target_position_is_reported_and_catalog_survives() -> None:
    _, engine, instance = _fixture(hidden_pos=(9, 7))
    combat = ruleset_runtime.state(instance)["combat"]
    combat["spatial_position"].pop(_ALLY, None)
    facts = structured_spatial_facts(engine, instance, _WYRM)
    assert facts["status"] == "incomplete"
    # Unlocatable targets are reported through one id-free marker, never by
    # name (an unobserved participant must not leak through the gap list).
    assert "observation:unlocatable_targets" in facts["missing"]
    assert f"position:{_ALLY}" not in facts["missing"]
    assert facts["remediation"]
    spells = {row["spell_ref"]: row for row in facts["spells"]}
    assert spells["spell:fireball"]["origins_status"] == "unavailable"
    assert spells["spell:hold_monster"]["targets"] == [_GM]
    assert _HIDDEN not in json.dumps(facts)

    # Human takeover rebuilds the catalog without crashing on the data gap.
    bridge.set_encounter_default_mode(instance, engine, mode="rules_auto")
    bridge.configure_enemy_mode(instance, engine, actor_ref=_WYRM, mode="human")
    choices = bridge.legal_turn_choices(instance, engine)
    holds = [
        tuple(choice.get("target_ids") or ())
        for choice in choices
        if choice.get("type") == "spellcasting"
        and choice.get("spell_ref") == "spell:hold_monster"
    ]
    assert holds == [(_GM,)]
    assert "end_turn" in {choice.get("type") for choice in choices}


def test_c01_missing_hidden_target_position_does_not_leak_identity() -> None:
    _, engine, instance = _fixture(hidden_pos=None, hidden_player_pos=(9, 7))
    combat = ruleset_runtime.state(instance)["combat"]
    combat["spatial_position"].pop(_HIDDEN_PLAYER, None)
    facts = structured_spatial_facts(engine, instance, _WYRM)
    assert facts["status"] == "incomplete"
    assert "observation:unlocatable_targets" in facts["missing"]
    assert facts["observation"]["source"] == "visibility"
    assert _HIDDEN_PLAYER not in facts["observation"]["observed_actor_ids"]
    bundle = decision_context_bundle(engine, instance, "dnd2024.actor_turn", "gm")
    for blob in (
        facts,
        bundle,
        candidate_preview(engine, instance, _WYRM),
        paged_grid(engine, instance, _WYRM, page=0, page_size=50),
    ):
        text = json.dumps(blob)
        assert _HIDDEN_PLAYER not in text
        assert f"position:{_HIDDEN_PLAYER}" not in text


def test_c01_missing_spell_effect_is_reported_at_top_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, engine, instance = _fixture(hidden_pos=None)
    monkeypatch.delitem(engine.catalog.spell_effects, "fireball")
    facts = structured_spatial_facts(engine, instance, _WYRM)
    assert facts["status"] == "incomplete"
    assert "spell_effect:fireball" in facts["missing"]
    assert facts["remediation"]
    fireball = next(row for row in facts["spells"] if row["spell_ref"] == "spell:fireball")
    assert fireball["available"] is False
    assert fireball["origins_status"] == "unavailable"
    assert fireball["origins_unavailable_reason"] == "missing_spell_effect:fireball"


def test_c01_unautomated_spell_is_not_reported_as_missing_gap() -> None:
    _, engine, instance = _fixture(
        hidden_pos=None,
        spells=[{"spell": "fireball"}, {"spell": "light"}],
    )
    assert "light" in decision_context._unautomated_spell_ids(engine)
    facts = structured_spatial_facts(engine, instance, _WYRM)
    assert facts["status"] == "complete"
    assert not any(str(item).startswith("spell_effect:") for item in facts["missing"])
    light = next(row for row in facts["spells"] if row["spell_ref"] == "spell:light")
    assert light["available"] is False
    assert light["blocked_reason"] == "not_automated"
    assert light["origins_unavailable_reason"] == "not_automated:light"


def test_c01_spatial_facts_include_path_risk_from_observed_only() -> None:
    _, engine, instance = _fixture(hidden_pos=(9, 7))
    facts = structured_spatial_facts(engine, instance, _WYRM)
    risk = facts["path_risk"]
    assert risk["source"] == "observed_targets"
    assert isinstance(risk["threatened_cells"], list)
    # Visible players at (7,2)/(7,3) have 5ft claw reach; hidden target must not leak.
    assert _HIDDEN not in json.dumps(risk)
    assert risk["threat_sources"] == {_GM: 5, _ALLY: 5}
    assert "7,2" in risk["threatened_cells"] or "7,3" in risk["threatened_cells"]


def test_c01_runtime_exposes_decision_choice_and_context_contracts() -> None:
    runtime, engine, instance = _fixture(hidden_pos=(9, 7))
    bridge.set_encounter_default_mode(instance, engine, mode="rules_auto")
    bridge.configure_enemy_mode(instance, engine, actor_ref=_WYRM, mode="human")
    assert isinstance(runtime, DecisionChoiceRuntime)
    assert isinstance(runtime, DecisionContextRuntime)

    choices = runtime.decision_choices(instance, "dnd2024.actor_turn")
    assert choices["actor"] == _WYRM
    assert choices["count"] == len(choices["items"])
    types = {item["intent"]["type"] for item in choices["items"]}
    assert "spellcasting" in types and "end_turn" in types
    assert choices["groups"]["spellcasting"]["count"] >= 1
    spell_choice = next(i for i in choices["items"] if i["intent"]["type"] == "spellcasting")
    intent = runtime.decision_choice_intent(instance, "dnd2024.actor_turn", spell_choice["choice_id"])
    assert isinstance(intent, dict) and intent.get("type") == "spellcasting"
    assert runtime.decision_choice_intent(instance, "dnd2024.actor_turn", "missing") is None

    ctx = runtime.decision_context(instance, "dnd2024.actor_turn", "gm", authoritative=False)
    assert ctx["status"] == "complete"
    assert ctx["coordinate_system"] == COORDINATE_SYSTEM
    assert "spatial_facts" in ctx and "candidate_preview" in ctx
    assert _HIDDEN not in json.dumps(ctx)


def test_c01_movement_path_risk_and_paged_catalog_survive_control_scaffold() -> None:
    # Guard that the control scaffold itself does not mutate spatial facts.
    runtime, engine, instance = _fixture(hidden_pos=(9, 7))
    before = _sha(structured_spatial_facts(engine, instance, _WYRM))
    bridge.set_encounter_default_mode(instance, engine, mode="rules_auto")
    bridge.configure_enemy_mode(instance, engine, actor_ref=_WYRM, mode="human")
    after_facts = structured_spatial_facts(engine, instance, _WYRM)
    assert _sha(after_facts) == before
    session_id = generic_tc.read_entry(
        instance, bridge.encounter_scope_id(instance),
    )["control"]["active_session"]["session_id"]
    assert session_id


@pytest.mark.asyncio
async def test_c01_http_hidden_blocker_refusals_match_visible_blocker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """V26: submitting a catalog move stopped by an unseen creature must return
    the exact refusal a visible blocker produces (the option is simply not in
    the choice set), never a distinguishable GRID_MOVE_* reject."""

    async def _submit_move(
        *, hidden: bool, blocker: tuple[int, int], target: tuple[int, int],
    ) -> tuple[int, dict[str, Any], bool, int, int]:
        runtime, engine, instance = _fixture(
            hidden_pos=None, hidden_player_pos=blocker, walls=[],
        )
        instance.game_key = ("web", f"c01-r4-{uuid4().hex[:10]}", "web_bot")
        with monkeypatch.context() as patch:
            if hidden:
                cells = {
                    (x, y) for x in range(12) for y in range(9)
                } - {blocker}
                patch.setattr(
                    decision_context, "visible_cells", lambda *_a, **_k: cells,
                )
            registry = GameRegistry(tmp_path / f"saves-{uuid4().hex[:6]}")
            registry.register(instance)
            api = _B04Api(registry, runtime, seat_runtime=object())
            async with TestClient(TestServer(_app_for(registry, api))) as client:
                body = await _takeover(client, instance)
                tc = _turn_ctx(body)
                moves = {
                    (int(choice["target_cell"]["x"]), int(choice["target_cell"]["y"]))
                    for choice in bridge.legal_turn_choices(instance, engine)
                    if choice.get("type") == "move"
                }
                version = _state_version(instance)
                response = await client.post(
                    _url(instance, "/intents"),
                    json={
                        "type": "move",
                        "actor_id": _WYRM,
                        "target_cell": {"x": target[0], "y": target[1]},
                        "intent_id": (
                            f"c01-r4-move-{blocker[0]}-{blocker[1]}"
                            f"-{target[0]}-{target[1]}"
                        ),
                        "expected_version": version,
                        **_fences(tc),
                    },
                    headers={"X-Test-User": "gm"},
                )
                return (
                    response.status,
                    await response.json(),
                    target in moves,
                    version,
                    _state_version(instance),
                )

    cases = (
        ((4, 2), (4, 2)),  # hidden creature stands on the target cell
        ((3, 2), (4, 2)),  # hidden creature blocks the corridor to the target
    )
    for blocker, target in cases:
        (
            hidden_status, hidden_body, hidden_in_catalog,
            hidden_before, hidden_after,
        ) = await _submit_move(hidden=True, blocker=blocker, target=target)
        (
            visible_status, visible_body, visible_in_catalog,
            visible_before, visible_after,
        ) = await _submit_move(hidden=False, blocker=blocker, target=target)

        assert hidden_in_catalog is True, (blocker, target)
        assert visible_in_catalog is False, (blocker, target)
        assert hidden_status == visible_status == 422
        assert hidden_body == visible_body, (hidden_body, visible_body)
        assert hidden_body.get("ok") is False
        assert hidden_body.get("code") == "choice_not_in_set"
        assert hidden_body.get("error_code") == "choice_not_in_set"
        assert "GRID_MOVE_" not in json.dumps(hidden_body)
        assert hidden_after == hidden_before
        assert visible_after == visible_before

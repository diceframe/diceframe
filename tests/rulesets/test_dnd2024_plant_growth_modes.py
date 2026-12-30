"""Selectable casting-time modes primitive and Plant Growth adjudication."""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
from typing import Any

import pytest

import test_dnd2024_spellbook_items as spellbook
from dnd2024_monk_common import SequenceRng
from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.adjudication_spells import (
    adjudication_spell_row,
    validate_combat_adjudication_cast,
)
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.field.adjudication_views import adjudications_view
from src.rulesets.dnd2024.field.adjudications import REQUESTED_EVENT
from src.rulesets.dnd2024.field.engine import Dnd2024FieldEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.adjudications import (
    adjudication_entry,
    validate_adjudication_entities,
)
from src.rulesets.dnd2024.spells.casting_time_modes import (
    CASTING_TIME_MODES,
    casting_time_mode_refusal,
    casting_time_mode_rows,
    field_casting_time_seconds,
    has_casting_time_modes,
)
from src.rulesets.dnd2024.spells.wish import normalize_wish_cast, replicated_cast_intent
from src.rulesets.dnd2024.timeunits import action_clock_advance_minutes

SPELL_REF = "spell:plant_growth"
RUNTIME = Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime = RUNTIME) -> Any:
    return runtime.load_bundle("en")


@lru_cache(maxsize=None)
def _base_sheet(runtime: Dnd2024Runtime) -> dict[str, Any]:
    return spellbook._wizard_sheet(runtime, level=17, prepared=True)


def _sheet() -> dict[str, Any]:
    row = deepcopy(_base_sheet(RUNTIME))
    block = row["ruleset_character"]["spellcasting"]["class"]
    for ref in (SPELL_REF, "spell:light"):
        for key in ("prepared_spell_refs", "spellbook_refs"):
            values = block.setdefault(key, [])
            if ref not in values:
                values.append(ref)
    cantrips = block.setdefault("cantrip_refs", [])
    if "spell:light" not in cantrips:
        cantrips.append("spell:light")
    return row


def _state(instance: GameInstance) -> dict[str, Any]:
    return ruleset_runtime.state(instance)


def _version(instance: GameInstance) -> int:
    return int(_state(instance).get("version", 0) or 0)


def _instance() -> GameInstance:
    sheet = _sheet()
    instance = GameInstance(
        game_key=("test", "dnd2024-plant-growth-modes", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Mira", "character_sheet": deepcopy(sheet),
    }
    assert instance.bind_ruleset_runtime(sheet["ruleset_character"]["rule_binding"])
    return instance


def _resolve(engine: Any, instance: GameInstance, intent: dict[str, Any]) -> dict[str, Any]:
    return engine.resolve_intent(instance, intent, SequenceRng([]))


def _apply(engine: Any, instance: GameInstance, resolved: dict[str, Any]) -> list[dict[str, Any]]:
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _of_type(events: list[dict[str, Any]], event_type: str) -> list[dict[str, Any]]:
    return [event for event in events if event.get("type") == event_type]


_IDS = [0]


def _uid(prefix: str) -> str:
    _IDS[0] += 1
    return f"{prefix}-{_IDS[0]}"


def _field_intent(instance: GameInstance, spell_ref: str, **extra: Any) -> dict[str, Any]:
    spell_level = 0 if spell_ref == "spell:light" else 3
    return {
        "intent_id": _uid("cast"),
        "type": "cast_spell", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": spell_ref, "slot_level": spell_level,
        **extra,
    }


def test_pure_mode_helpers_fail_closed_and_never_guess() -> None:
    assert has_casting_time_modes("plant_growth") is True
    assert has_casting_time_modes("knock") is False
    assert list(CASTING_TIME_MODES) == ["plant_growth"]

    # Non-mode spell refuses a non-empty mode key, accepts None / empty.
    assert casting_time_mode_refusal("knock", {}) is None
    assert casting_time_mode_refusal("knock", {"casting_time_mode": ""}) is None
    bad = casting_time_mode_refusal("knock", {"casting_time_mode": "overgrowth"})
    assert bad is not None and bad[0] == "casting_time_mode_not_allowed"

    # Mode spell demands explicit valid string mode.
    assert casting_time_mode_refusal("plant_growth", {})[0] == "casting_time_mode_required"
    assert casting_time_mode_refusal("plant_growth", {"casting_time_mode": ""})[0] == "casting_time_mode_required"
    for junk in (None, 1, True, ["overgrowth"], {"id": "overgrowth"}, "overgrowth_x"):
        refusal = casting_time_mode_refusal("plant_growth", {"casting_time_mode": junk})
        assert refusal is not None and refusal[0] in {
            "casting_time_mode_required", "casting_time_mode_invalid",
        }

    assert field_casting_time_seconds("plant_growth", "ignored", {"casting_time_mode": "overgrowth"}) == 6
    assert field_casting_time_seconds("plant_growth", "ignored", {"casting_time_mode": "enrichment"}) == 28800
    assert field_casting_time_seconds("plant_growth", "ignored", {}) is None
    assert field_casting_time_seconds("knock", "1 action", {}) == 6
    assert field_casting_time_seconds("knock", "1 action", {"casting_time_mode": "overgrowth"}) == 6
    # Pure row projection for combat only carries Overgrowth.
    assert casting_time_mode_rows("plant_growth") == [
        {"id": "overgrowth", "casting_time": "Action", "time_cost_seconds": 6},
        {"id": "enrichment", "casting_time": "8 hours", "time_cost_seconds": 28800},
    ]
    assert casting_time_mode_rows("plant_growth", combat_only=True) == [
        {"id": "overgrowth", "casting_time": "Action", "time_cost_seconds": 6},
    ]


def test_adjudication_declaration_contract_and_pure_gm_text(bundle) -> None:
    validate_adjudication_entities(bundle)
    entry = adjudication_entry(bundle, "plant_growth")
    assert entry is not None
    assert entry["spell"] == "plant_growth"
    assert entry["targets"] == {"kind": "object", "required": True, "max": 1}
    assert entry["parts"] == [{"kind": "gm_text"}]
    assert entry["hint"] and len(entry["hint"]) <= 400
    assert "100-ft-radius Sphere" in entry["hint"]
    assert "365 days" in entry["hint"]
    zh_bundle = RUNTIME.load_bundle("zh-CN")
    zh_entry = adjudication_entry(zh_bundle, "plant_growth")
    assert zh_entry is not None and "100 尺半径球体" in zh_entry["hint"]


def test_field_rows_project_modes_only_for_mode_spell(bundle) -> None:
    engine, instance = Dnd2024FieldEngine(bundle, EncounterAccess.sandbox()), _instance()
    actions = engine.available_intents(instance, "gm")
    rows = {
        row["spell_ref"]: row
        for action in actions if action.get("type") == "cast_spell"
        for row in action.get("spells") or []
    }
    pg = rows[SPELL_REF]
    assert pg["mode"] == "adjudication" and pg["adjudication"] is True
    assert pg["target_kind"] == "object"
    assert pg["casting_time_modes"] == casting_time_mode_rows("plant_growth")
    for ref, row in rows.items():
        if ref != SPELL_REF:
            assert "casting_time_modes" not in row


@pytest.mark.parametrize(
    ("mode", "seconds", "minutes", "label"),
    [
        ("overgrowth", 6, 0, "overgrowth (Action)"),
        ("enrichment", 28800, 480, "enrichment (8 hours)"),
    ],
)
def test_field_cast_settles_selected_mode_and_stamps_gm_mode_line(
    bundle, mode: str, seconds: int, minutes: int, label: str,
) -> None:
    engine, instance = Dnd2024FieldEngine(bundle, EncounterAccess.sandbox()), _instance()
    slots_before = int((engine._actor_view(instance, _state(instance).get("combat") or {}, "player:gm").get("slots") or {}).get("3", 0))
    resolved = _resolve(engine, instance, _field_intent(
        instance, SPELL_REF, slot_level=3, casting_time_mode=mode,
        declarations=[{"kind": "object", "label": "the mossy glade"}],
    ))
    events = _apply(engine, instance, resolved)
    assert resolved["time_cost_seconds"] == seconds
    assert action_clock_advance_minutes(int(resolved["time_cost_seconds"])) == minutes
    assert len(_of_type(events, "dnd2024.spell.slot_spent")) == 1

    requests = _of_type(events, REQUESTED_EVENT)
    assert len(requests) == 1
    decls = requests[0]["declarations"]
    assert {"kind": "casting_time", "label": label} in decls
    assert any(d.get("kind") == "object" and d.get("label") == "the mossy glade" for d in decls)
    assert len(decls) == 2

    pending = [r for r in _state(instance)["adjudications"].values() if r["status"] == "pending"]
    assert len(pending) == 1 and len(pending[0]["declarations"]) == 2
    view = adjudications_view(engine.read_state(instance), bundle, engine.spells, viewer_is_gm=True)
    assert view[0]["declarations"] == decls
    slots_after = int((engine._actor_view(instance, _state(instance).get("combat") or {}, "player:gm").get("slots") or {}).get("3", 0))
    assert slots_after == slots_before - 1


def test_field_refusals_do_not_spend_or_queue_anything(bundle) -> None:
    for extra, expected_code in (
        ({}, "casting_time_mode_required"),
        ({"casting_time_mode": ""}, "casting_time_mode_required"),
        ({"casting_time_mode": "wild"}, "casting_time_mode_invalid"),
        ({"casting_time_mode": 7}, "casting_time_mode_invalid"),
        ({"declarations": [{"kind": "casting_time", "label": "forged"}]}, None),
    ):
        engine, instance = Dnd2024FieldEngine(bundle, EncounterAccess.sandbox()), _instance()
        fields: dict[str, Any] = {
            "slot_level": 3, "declarations": [{"kind": "object", "label": "the hollow"}],
        }
        if "declarations" in extra:
            fields.pop("declarations")
        fields.update(extra)
        version_before = _version(instance)
        ledger_before = len(ruleset_runtime.read_event_ledger(instance))
        resolved = _resolve(engine, instance, _field_intent(instance, SPELL_REF, **fields))
        assert resolved["ok"] is False, (extra, resolved)
        if expected_code is not None:
            assert resolved.get("code") == expected_code, (extra, resolved)
        assert _version(instance) == version_before
        assert len(ruleset_runtime.read_event_ledger(instance)) == ledger_before
        assert not _state(instance).get("adjudications")


def test_non_mode_spell_rejects_casting_time_mode_in_field(bundle) -> None:
    engine, instance = Dnd2024FieldEngine(bundle, EncounterAccess.sandbox()), _instance()
    resolved = _resolve(engine, instance, _field_intent(
        instance, "spell:light", slot_level=0, casting_time_mode="overgrowth",
        declarations=[{"kind": "object", "label": "the gate"}],
    ))
    assert resolved["ok"] is False
    assert resolved.get("code") == "casting_time_mode_not_allowed"


def test_exploration_delegates_both_modes_and_rejects_missing_mode(bundle) -> None:
    engine = Dnd2024ExplorationEngine(bundle, locale="en")
    for mode, seconds in (("overgrowth", 6), ("enrichment", 28800)):
        instance = _instance()
        intent = {
            "intent_id": f"exp-{mode}", "type": "exploration.cast_spell",
            "expected_version": _version(instance), "submitted_by": "gm",
            "actor_id": "player:gm", "spell_ref": SPELL_REF, "slot_level": 3,
            "casting_time_mode": mode,
            "declarations": [{"kind": "object", "label": "the deep woods"}],
        }
        resolved = engine.resolve_intent(instance, intent, SequenceRng([]))
        assert resolved["ok"] is True, (mode, resolved)
        assert resolved["time_cost_seconds"] == seconds
        _apply(engine, instance, resolved)
        assert _state(instance)["adjudications"]

    instance = _instance()
    missing = engine.resolve_intent(instance, {
        "intent_id": "exp-missing", "type": "exploration.cast_spell",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "spell_ref": SPELL_REF, "slot_level": 3,
        "declarations": [{"kind": "object", "label": "the deep woods"}],
    }, SequenceRng([]))
    assert missing["ok"] is False
    assert missing.get("code") == "casting_time_mode_required"


def _combat_start(bundle: Any) -> tuple[Dnd2024CombatEngine, GameInstance]:
    instance = _instance()
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox())
    goblin = {
        "id": "goblin-1", "name": "Goblin", "hp": 18, "armor_class": 12,
        "speed": 30, "position": 5, "initiative_modifier": 2,
        "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
        "saving_throws": {"dex": 2, "wis": -1, "con": 0},
        "attacks": [{
            "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
            "damage": "1d6+2", "damage_type": "slashing", "range": 5,
        }],
    }
    start = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start",
        "expected_version": _version(instance),
        "submitted_by": "gm", "enemies": [goblin],
    }, SequenceRng([20, 1]))
    assert start["ok"] is True, start
    assert engine.apply_batch(instance, start["event_batch"])["applied"] is True
    # Ensure it is the player character's turn so cast_spell is legal.
    return engine, instance


def _combat_cast(instance: GameInstance, **extra: Any) -> dict[str, Any]:
    return {
        "intent_id": _uid("ccast"),
        "type": "cast_spell", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": SPELL_REF, "slot_level": 3, "target_id": "player:gm",
        "declarations": [{"kind": "object", "label": "the clearing"}],
        **extra,
    }


def test_combat_overgrowth_action_casts_and_enrichment_refused(bundle) -> None:
    engine, instance = _combat_start(bundle)
    actions = engine.available_intents(instance, "gm")
    cast_action = next(a for a in actions if a.get("type") == "cast_spell")
    rows = {row["spell_ref"]: row for row in cast_action["spells"]}
    assert SPELL_REF in rows
    assert rows[SPELL_REF]["casting_time_modes"] == [
        {"id": "overgrowth", "casting_time": "Action", "time_cost_seconds": 6},
    ]

    # Enrichment (8 hours) refused without touching economy or slots.
    refused = _resolve(engine, instance, _combat_cast(instance, casting_time_mode="enrichment"))
    assert refused["ok"] is False
    assert refused.get("code") == "adjudication_casting_time_not_available_in_combat"

    missing = _resolve(engine, instance, _combat_cast(instance))
    assert missing["ok"] is False and missing.get("code") == "casting_time_mode_required"

    # Overgrowth casts paying exactly the Action pool.
    before_action = _state(instance)["combat"]["economy"]["action"]
    assert before_action == 1
    ok = _resolve(engine, instance, _combat_cast(instance, casting_time_mode="overgrowth"))
    events = _apply(engine, instance, ok)
    spent = [e for e in _of_type(events, "dnd2024.action.spent") if e.get("resource") == "action"]
    assert len(spent) == 1
    assert _state(instance)["combat"]["economy"]["action"] == 0
    requests = _of_type(events, REQUESTED_EVENT)
    assert requests and {"kind": "casting_time", "label": "overgrowth (Action)"} in requests[0]["declarations"]

    # Action already spent -> row hidden and second cast refused.
    again = _resolve(engine, instance, _combat_cast(instance, casting_time_mode="overgrowth"))
    assert again["ok"] is False


def test_combat_adjudication_row_and_direct_validator_modes(bundle) -> None:
    engine, instance = _combat_start(bundle)
    spell = engine.spells.get(SPELL_REF)
    actor = engine._actor_view(instance, _state(instance)["combat"], "player:gm")
    economy = _state(instance)["combat"]["economy"]
    row = adjudication_spell_row(engine, instance, actor, economy, SPELL_REF, spell)
    assert row is not None and row["casting_time_modes"][0]["id"] == "overgrowth"
    entry = adjudication_entry(bundle, "plant_growth")
    # Direct pure validation call with explicit mode mapping never raises on overgrowth.
    validate_combat_adjudication_cast(
        engine, instance, _state(instance)["combat"], _combat_cast(instance, casting_time_mode="overgrowth"),
        actor, economy, spell, SPELL_REF, entry, slot_level=3, target_ids=[],
    )


def test_wish_duplicate_intent_carries_mode_and_field_options_skip_modes(bundle) -> None:
    # replicate payload passes casting_time_mode through replicated_cast_intent.
    entry = adjudication_entry(bundle, "wish")
    wish_intent = {
        "branch": "duplicate_spell",
        "replicate": {
            "spell_ref": SPELL_REF, "casting_time_mode": "enrichment",
            "declarations": [{"kind": "object", "label": "the far meadow"}],
        },
    }
    wish_cast = normalize_wish_cast(wish_intent, entry=entry, spells=Dnd2024FieldEngine(bundle, EncounterAccess.sandbox()).spells)
    dup_intent = replicated_cast_intent(wish_cast, actor_id="player:gm", slot_level=3)
    assert dup_intent["casting_time_mode"] == "enrichment"

    engine, instance = Dnd2024FieldEngine(bundle, EncounterAccess.sandbox()), _instance()
    from src.rulesets.dnd2024.field.availability import _field_wish_replicate_options

    opts = _field_wish_replicate_options(engine, engine._actor_view(instance, _state(instance).get("combat") or {}, "player:gm"))
    assert all(row["spell_ref"] != SPELL_REF for row in opts)


def test_combat_wish_replicate_options_skip_casting_time_modes(bundle, monkeypatch) -> None:
    from src.rulesets.dnd2024.combat import adjudication_spells

    engine, instance = _combat_start(bundle)
    actor = engine._actor_view(instance, _state(instance)["combat"], "player:gm")
    # Even if a spell declares an Action casting_time, multi-mode spells stay excluded symmetrically.
    real_ok = adjudication_spells.adjudication_casting_time_ok
    monkeypatch.setattr(
        adjudication_spells, "adjudication_casting_time_ok",
        lambda spell: True if spell.get("id") == "plant_growth" else real_ok(spell),
    )
    opts = adjudication_spells.combat_wish_replicate_options(engine, instance, actor)
    assert all(row["spell_ref"] != SPELL_REF for row in opts)

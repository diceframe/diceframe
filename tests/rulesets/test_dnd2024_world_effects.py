"""OPEN-S4 (E2): planar/world-layer spells and the world effect registry."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
import yaml

import test_dnd2024_field_actions as field
import test_dnd2024_gm_field_tools as gm_tools
import test_dnd2024_spell_adjudications as s1
import test_dnd2024_spellbook_items as spellbook
from src.engine.world_events import advance_game_time
from src.rulesets.dnd2024.combat.visibility import public_event_batch
from src.rulesets.dnd2024.field.adjudication_views import attach_gameplay_views
from src.rulesets.dnd2024.field.adjudications import REQUESTED_EVENT
from src.rulesets.dnd2024.field.world_effects import (
    CLEAR_INTENT_TYPE,
    ENDED_EVENT,
    MAX_ACTIVE,
    MAX_ENDED,
    SET_INTENT_TYPE,
    STARTED_EVENT,
    active_world_effect_count,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.adjudications import (
    AdjudicationConfigError,
    validate_adjudication_entry,
    world_effect_part,
)

SPELL_IDS = (
    "planar_ally", "planar_binding", "gate", "awaken", "imprisonment", "sequester",
)
SPELL_REFS = tuple(f"spell:{spell_id}" for spell_id in SPELL_IDS)

#: id -> (targets.kind, slot-level, visibility|None, detail)
ENTRY_TABLE: dict[str, tuple[str, int, str | None, dict[str, Any]]] = {
    "planar_ally": ("other", 6, "public", {}),
    "planar_binding": ("creature", 5, "public", {"save": "charisma"}),
    "gate": ("place", 9, "public", {}),
    "awaken": ("creature", 5, "public", {"charm_days": 30}),
    "imprisonment": ("creature", 9, "gm", {"save": "wisdom"}),
    "sequester": ("other", 7, "gm", {"undetectable": True}),
}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("en")


@pytest.fixture(scope="module")
def sheet(runtime: Dnd2024Runtime) -> dict[str, Any]:
    row = deepcopy(spellbook._wizard_sheet(runtime, level=17, prepared=True))
    block = row["ruleset_character"]["spellcasting"]["class"]
    for ref in (*SPELL_REFS, "spell:detect_magic"):
        for key in ("prepared_spell_refs", "spellbook_refs"):
            if ref not in (block.get(key) or []):
                block.setdefault(key, []).append(ref)
    return row


def _effects(instance: Any) -> dict[str, Any]:
    return field._state(instance).get("world_effects") or {}


def _set_intent(
    instance: Any, suffix: str, world_effect: dict[str, Any], *,
    submitted_by: str = "gm",
) -> dict[str, Any]:
    return {
        "intent_id": f"we-set-{suffix}",
        "type": SET_INTENT_TYPE,
        "expected_version": field._version(instance),
        "submitted_by": submitted_by,
        "world_effect": world_effect,
    }


def _clear_intent(
    instance: Any, effect_id: str, *, suffix: str = "1",
    submitted_by: str = "gm",
) -> dict[str, Any]:
    return {
        "intent_id": f"we-clear-{suffix}",
        "type": CLEAR_INTENT_TYPE,
        "expected_version": field._version(instance),
        "submitted_by": submitted_by,
        "effect_id": effect_id,
    }


def _set_ok(engine: Any, instance: Any, world_effect: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    suffix = f"{field._version(instance)}-{world_effect.get('effect', '')}"
    resolved = field._resolve(engine, instance, _set_intent(instance, suffix, world_effect))
    return resolved, field._apply(engine, instance, resolved)


def _cast_world(engine: Any, instance: Any, spell_ref: str, **kwargs: Any):
    return s1._cast_ok(engine, instance, spell_ref, **kwargs)


# ---------------------------------------------------------------------------
# data contract
# ---------------------------------------------------------------------------


def test_entries_declare_world_effect_part_with_expected_values(bundle) -> None:
    for spell_id, (kind, level, visibility, detail) in ENTRY_TABLE.items():
        entry = bundle.get("spell_adjudication", spell_id)
        assert entry is not None, spell_id
        assert entry["spell"] == spell_id
        assert entry["targets"]["kind"] == kind
        assert entry["targets"]["max"] == 1
        assert entry["targets"]["required"] is True
        parts = entry["parts"]
        assert [part["kind"] for part in parts] == ["world_effect", "gm_text"]
        part = world_effect_part(entry)
        assert part is not None
        assert part["effect"] == spell_id
        assert part["visibility"] == visibility
        if detail:
            assert part["detail"] == detail
        else:
            assert "detail" not in part
        spell = bundle.get("spell_catalog", "srd_spells")
        row = next(item for item in spell["spells"] if item["id"] == spell_id)
        assert int(row["level"]) == level

    binding = world_effect_part(bundle.get("spell_adjudication", "planar_binding"))
    assert binding["duration_by_slot"] == {
        "5": 1440, "6": 14400, "7": 43200, "8": 259200, "9": 527040,
    }
    assert "duration_from" not in binding
    assert world_effect_part(bundle.get("spell_adjudication", "gate"))["duration_from"] == "catalog"
    assert world_effect_part(bundle.get("spell_adjudication", "imprisonment"))["duration_from"] == "catalog"
    assert world_effect_part(bundle.get("spell_adjudication", "sequester"))["duration_from"] == "catalog"
    assert "duration_from" not in world_effect_part(bundle.get("spell_adjudication", "planar_ally"))
    assert "duration_from" not in world_effect_part(bundle.get("spell_adjudication", "awaken"))


def test_locale_hints_exist_distinct_and_within_limit(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    for spell_id in SPELL_IDS:
        en_hint = en.get("spell_adjudication", spell_id)["hint"]
        zh_hint = zh.get("spell_adjudication", spell_id)["hint"]
        assert en_hint != zh_hint, spell_id
        assert any("\u4e00" <= char <= "\u9fff" for char in zh_hint), spell_id
        assert len(en_hint) <= 400 and len(zh_hint) <= 400, spell_id


def test_world_effect_part_validation_rejects_malformed_config(bundle) -> None:
    catalog = bundle.get("spell_catalog", "srd_spells")
    spell_ids = {str(row["id"]) for row in catalog["spells"]}
    base = deepcopy(bundle.get("spell_adjudication", "planar_binding"))

    def bad(mutate) -> None:
        entry = deepcopy(base)
        mutate(entry)
        with pytest.raises(AdjudicationConfigError):
            validate_adjudication_entry(entry, spell_ids)

    bad(lambda entry: entry["parts"][0]["duration_by_slot"].pop("7"))
    bad(lambda entry: entry["parts"][0].__setitem__("duration_from", "catalog"))
    bad(lambda entry: entry["parts"][0].__setitem__("visibility", "secret"))
    bad(lambda entry: entry["parts"][0].__setitem__("effect", "planar_ally"))
    bad(lambda entry: entry["parts"][0]["duration_by_slot"].__setitem__("5", "1440"))
    bad(lambda entry: entry["parts"][0]["duration_by_slot"].__setitem__("05", 1440))
    bad(lambda entry: entry["parts"][0].__setitem__("detail", []))
    bad(lambda entry: entry["parts"].append(deepcopy(entry["parts"][0])))
    bad(lambda entry: entry["parts"].insert(0, {
        "kind": "auto_fact", "slot": "scene.object_effects", "target": "scene",
        "id": "binding", "value": {"effect": "binding"},
    }))
    bad(lambda entry: entry["parts"].__setitem__(0, {"kind": "world_effect"}))


# ---------------------------------------------------------------------------
# cast settlement
# ---------------------------------------------------------------------------


def test_planar_ally_cast_records_public_until_cleared_effect(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    before = field._clock(instance)
    slots_before = int(
        field._canonical(instance)["spellcasting"]["class"]["slots_current"]["6"]
    )
    _resolved, events = _cast_world(
        engine, instance, "spell:planar_ally",
        declarations=s1._declaration("other", "the courier of dawn"),
    )
    slots_after = int(
        field._canonical(instance)["spellcasting"]["class"]["slots_current"]["6"]
    )
    assert slots_after == slots_before - 1
    started = field._of_type(events, STARTED_EVENT)
    assert len(started) == 1
    event = started[0]
    cast = field._of_type(events, "dnd2024.spell.cast")[0]
    assert event["effect_id"] == f"{cast['adjudication_id']}:we:0"
    assert event["effect"] == "planar_ally"
    assert event["spell_ref"] == "spell:planar_ally"
    assert event["actor_id"] == "player:gm"
    assert event["slot_level"] == 6
    assert event["adjudication_id"] == cast["adjudication_id"]
    assert event["source"] == "cast"
    assert event["visibility"] == "public"
    assert event["duration_kind"] == "until_cleared"
    assert "expires_at_minute" not in event
    assert event["created_at_minute"] == before + 10
    assert event["declarations"][0]["kind"] == "other"
    assert event["declarations"][0]["label"] == "the courier of dawn"
    assert event["detail"] == {}
    requested = field._of_type(events, REQUESTED_EVENT)
    assert len(requested) == 1
    assert requested[0]["auto_facts"] == []
    record = _effects(instance)[event["effect_id"]]
    assert record["status"] == "active"
    assert record["source"] == "cast"
    assert record["duration_kind"] == "until_cleared"


def test_planar_binding_duration_follows_the_slot_level(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    before = field._clock(instance)
    _resolved, events = _cast_world(
        engine, instance, "spell:planar_binding", slot_level=5,
        declarations=s1._declaration("creature", "the bound archmage"),
    )
    started = field._of_type(events, STARTED_EVENT)[0]
    assert started["slot_level"] == 5
    assert started["duration_kind"] == "timed"
    assert started["created_at_minute"] == before + 60
    assert started["expires_at_minute"] == before + 60 + 1440
    assert started["detail"] == {"save": "charisma"}

    engine2, instance2 = field._setup(bundle, sheet)
    before2 = field._clock(instance2)
    _resolved2, events2 = _cast_world(
        engine2, instance2, "spell:planar_binding", slot_level=7,
        declarations=s1._declaration("creature", "the bound archmage"),
    )
    upgraded = field._of_type(events2, STARTED_EVENT)[0]
    assert upgraded["slot_level"] == 7
    assert upgraded["expires_at_minute"] == before2 + 60 + 43200


def test_gate_records_one_minute_effect_and_concentration(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    before = field._clock(instance)
    _resolved, events = _cast_world(
        engine, instance, "spell:gate",
        declarations=s1._declaration("place", "the iron gate of Dis"),
    )
    started = field._of_type(events, STARTED_EVENT)[0]
    assert started["duration_kind"] == "timed"
    assert started["created_at_minute"] == before
    assert started["expires_at_minute"] == before + 1
    assert len(field._of_type(events, "dnd2024.concentration.started")) == 1
    assert _effects(instance)[started["effect_id"]]["status"] == "active"


def test_gate_place_target_is_refused_inside_combat(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    gm_tools._start_combat(engine, instance)
    resolved = s1._cast(
        engine, instance, "spell:gate",
        declarations=s1._declaration("place", "the iron gate of Dis"),
    )
    assert resolved["ok"] is False
    assert resolved["code"] == "adjudication_target_kind_not_supported_in_combat"


def test_awaken_takes_eight_hours_and_records_charm_detail(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    before = field._clock(instance)
    _resolved, events = _cast_world(
        engine, instance, "spell:awaken",
        declarations=s1._declaration("creature", "the old oak"),
    )
    started = field._of_type(events, STARTED_EVENT)[0]
    assert started["visibility"] == "public"
    assert started["duration_kind"] == "until_cleared"
    assert "expires_at_minute" not in started
    assert started["created_at_minute"] == before + 480
    assert started["detail"] == {"charm_days": 30}
    assert field._of_type(events, "dnd2024.concentration.started") == []


def test_imprisonment_and_sequester_are_gm_until_dispelled(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    _resolved, events = _cast_world(
        engine, instance, "spell:imprisonment",
        declarations=s1._declaration("creature", "the traitor prince"),
    )
    imprisoned = field._of_type(events, STARTED_EVENT)[0]
    assert imprisoned["visibility"] == "gm"
    assert imprisoned["duration_kind"] == "until_dispelled"
    assert "expires_at_minute" not in imprisoned
    assert imprisoned["detail"] == {"save": "wisdom"}

    engine2, instance2 = field._setup(bundle, sheet)
    _resolved2, events2 = _cast_world(
        engine2, instance2, "spell:sequester",
        declarations=s1._declaration("object", "the sealed crown"),
    )
    sequestered = field._of_type(events2, STARTED_EVENT)[0]
    assert sequestered["visibility"] == "gm"
    assert sequestered["duration_kind"] == "until_dispelled"
    assert "expires_at_minute" not in sequestered
    assert sequestered["detail"] == {"undetectable": True}

    engine3, instance3 = field._setup(bundle, sheet)
    _resolved3, events3 = _cast_world(
        engine3, instance3, "spell:sequester",
        declarations=s1._declaration("creature", "the sleeping sage"),
    )
    assert field._of_type(events3, STARTED_EVENT)[0]["declarations"][0]["kind"] == "creature"


# ---------------------------------------------------------------------------
# concentration, expiry and GM clear
# ---------------------------------------------------------------------------


def test_concentration_end_marks_gate_effect_ended_without_extra_event(
    bundle, sheet,
) -> None:
    engine, instance = field._setup(bundle, sheet)
    _resolved, events = _cast_world(
        engine, instance, "spell:gate",
        declarations=s1._declaration("place", "the iron gate of Dis"),
    )
    gate_id = field._of_type(events, STARTED_EVENT)[0]["effect_id"]
    _manual_resolved, manual_events = _set_ok(
        engine, instance, {"effect": "planar_ally"},
    )
    manual_id = field._of_type(manual_events, STARTED_EVENT)[0]["effect_id"]
    assert _effects(instance)[gate_id]["status"] == "active"

    _next, next_events = _cast_world(engine, instance, "spell:detect_magic")
    assert len(field._of_type(next_events, "dnd2024.concentration.ended")) == 1
    assert field._of_type(next_events, ENDED_EVENT) == []
    gate_record = _effects(instance)[gate_id]
    assert gate_record["status"] == "ended"
    assert gate_record["end_reason"] == "concentration_ended"
    assert gate_record["ended_at_minute"] == field._clock(instance)
    assert _effects(instance)[manual_id]["status"] == "active"


def test_expiry_sweep_ends_timed_world_effects_only(bundle, sheet, runtime) -> None:
    engine, instance = field._setup(bundle, sheet)
    _resolved, events = _cast_world(
        engine, instance, "spell:planar_binding", slot_level=5,
        declarations=s1._declaration("creature", "the bound archmage"),
    )
    binding = field._of_type(events, STARTED_EVENT)[0]
    _imprisoned, prison_events = _cast_world(
        engine, instance, "spell:imprisonment",
        declarations=s1._declaration("creature", "the traitor prince"),
    )
    prison_id = field._of_type(prison_events, STARTED_EVENT)[0]["effect_id"]
    _manual, manual_events = _set_ok(
        engine, instance, {"effect": "planar_ally", "duration_minutes": 30},
    )
    manual_id = field._of_type(manual_events, STARTED_EVENT)[0]["effect_id"]

    current = field._clock(instance)
    advance_game_time(instance, int(binding["expires_at_minute"]) - current)
    swept = runtime.expire_world_clock(instance)
    assert swept["ok"] is True and swept["applied"] is True
    ended = field._of_type(swept["event_batches"][0]["events"], ENDED_EVENT)
    assert [(row["effect_id"], row["reason"]) for row in ended] == [
        (binding["effect_id"], "expired"),
        (manual_id, "expired"),
    ]
    assert ended[0]["ended_at_minute"] == binding["expires_at_minute"]
    assert ended[0]["visibility"] == "public"
    binding_record = _effects(instance)[binding["effect_id"]]
    assert binding_record["status"] == "ended"
    assert binding_record["end_reason"] == "expired"
    assert binding_record["ended_at_minute"] == binding["expires_at_minute"]
    assert _effects(instance)[manual_id]["status"] == "ended"
    assert _effects(instance)[prison_id]["status"] == "active"

    again = runtime.expire_world_clock(instance)
    assert again["applied"] is False


def test_gm_clear_intent_ends_effects_and_replays_idempotently(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    _resolved, events = _cast_world(
        engine, instance, "spell:planar_ally",
        declarations=s1._declaration("other", "the courier of dawn"),
    )
    effect_id = field._of_type(events, STARTED_EVENT)[0]["effect_id"]

    first = _clear_intent(instance, effect_id, suffix="first")
    cleared = field._resolve(engine, instance, deepcopy(first))
    assert cleared["ok"] is True, cleared
    assert cleared["time_cost_seconds"] is None
    cleared_events = field._apply(engine, instance, cleared)
    ended = field._of_type(cleared_events, ENDED_EVENT)
    assert len(ended) == 1
    assert ended[0] == {
        "type": ENDED_EVENT,
        "effect_id": effect_id,
        "reason": "cleared",
        "ended_at_minute": field._clock(instance),
        "visibility": "public",
    }
    record = _effects(instance)[effect_id]
    assert record["status"] == "ended"
    assert record["end_reason"] == "cleared"

    replay = field._resolve(engine, instance, deepcopy(first))
    assert replay["ok"] is True and replay.get("replayed") is True
    assert replay["event_batch"] == cleared["event_batch"]

    again = field._resolve(
        engine, instance, _clear_intent(instance, effect_id, suffix="second"),
    )
    assert again["ok"] is False
    assert again["code"] == "world_effect_not_active"

    missing = field._resolve(
        engine, instance, _clear_intent(instance, "missing-id", suffix="third"),
    )
    assert missing["ok"] is False
    assert missing["code"] == "world_effect_missing"

    forbidden = field._resolve(engine, instance, _clear_intent(
        instance, effect_id, suffix="fourth", submitted_by="hero",
    ))
    assert forbidden["ok"] is False
    assert forbidden["code"] == "world_effect_gm_only"


def test_clear_works_while_combat_is_active(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    _resolved, events = _set_ok(engine, instance, {"effect": "planar_ally"})
    effect_id = field._of_type(events, STARTED_EVENT)[0]["effect_id"]
    gm_tools._start_combat(engine, instance)
    assert field._combat(instance)["status"] == "active"
    cleared = field._resolve(
        engine, instance, _clear_intent(instance, effect_id, suffix="combat"),
    )
    assert cleared["ok"] is True, cleared
    cleared_events = field._apply(engine, instance, cleared)
    assert field._of_type(cleared_events, ENDED_EVENT)[0]["reason"] == "cleared"


# ---------------------------------------------------------------------------
# GM manual registration
# ---------------------------------------------------------------------------


def test_manual_set_planar_binding_records_gm_entry(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    before = field._clock(instance)
    intent = _set_intent(
        instance, "binding", {
            "effect": "planar_binding", "slot_level": 7, "label": "被缚的大法师",
        },
    )
    resolved = field._resolve(engine, instance, deepcopy(intent))
    assert resolved["ok"] is True, resolved
    assert resolved["time_cost_seconds"] is None
    events = field._apply(engine, instance, resolved)
    submitted = field._of_type(events, "intent.submitted")[0]
    assert submitted["intent_type"] == SET_INTENT_TYPE
    assert submitted["actor_id"] == ""
    started = field._of_type(events, STARTED_EVENT)
    assert len(started) == 1
    event = started[0]
    assert event["effect_id"] == "manual:we-set-binding"
    assert event["source"] == "gm"
    assert event["adjudication_id"] == ""
    assert event["slot_level"] == 7
    assert event["visibility"] == "public"
    assert event["duration_kind"] == "timed"
    assert event["created_at_minute"] == before
    assert event["expires_at_minute"] == before + 43200
    assert event["declarations"][0]["kind"] == "creature"
    assert event["declarations"][0]["label"] == "被缚的大法师"
    assert event["declarations"][0]["gm_confirmed"] is True
    assert event["detail"] == {"save": "charisma"}
    assert field._of_type(events, REQUESTED_EVENT) == []
    record = _effects(instance)["manual:we-set-binding"]
    assert record["source"] == "gm"
    assert record["status"] == "active"

    replay = field._resolve(engine, instance, deepcopy(intent))
    assert replay["ok"] is True and replay.get("replayed") is True
    assert replay["event_batch"] == resolved["event_batch"]
    assert list(_effects(instance)) == ["manual:we-set-binding"]


def test_manual_set_defaults_and_overrides(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    _r1, events1 = _set_ok(engine, instance, {"effect": "imprisonment"})
    prison = field._of_type(events1, STARTED_EVENT)[0]
    assert prison["visibility"] == "gm"
    assert prison["duration_kind"] == "until_dispelled"
    assert "expires_at_minute" not in prison
    assert prison["detail"] == {"save": "wisdom"}
    assert prison["declarations"] == []
    assert prison["slot_level"] == 9

    _r2, events2 = _set_ok(
        engine, instance, {"effect": "imprisonment", "visibility": "public"},
    )
    assert field._of_type(events2, STARTED_EVENT)[0]["visibility"] == "public"

    _r3, events3 = _set_ok(engine, instance, {"effect": "gate"})
    gate = field._of_type(events3, STARTED_EVENT)[0]
    assert gate["duration_kind"] == "timed"
    assert gate["expires_at_minute"] == gate["created_at_minute"] + 1

    _r4, events4 = _set_ok(engine, instance, {"effect": "planar_ally"})
    assert field._of_type(events4, STARTED_EVENT)[0]["duration_kind"] == "until_cleared"

    _r5, events5 = _set_ok(engine, instance, {"effect": "awaken"})
    assert field._of_type(events5, STARTED_EVENT)[0]["detail"] == {"charm_days": 30}

    _r6, events6 = _set_ok(engine, instance, {
        "effect": "imprisonment", "duration_minutes": 1440,
        "actor_id": "npc:archmage", "detail": {"note": "sealed"},
    })
    timed = field._of_type(events6, STARTED_EVENT)[0]
    assert timed["duration_kind"] == "timed"
    assert timed["expires_at_minute"] == timed["created_at_minute"] + 1440
    assert timed["detail"] == {"note": "sealed"}
    assert timed["actor_id"] == "npc:archmage"


def test_manual_set_validation_refusals(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)

    forbidden = field._resolve(
        engine, instance, _set_intent(instance, "hero", {"effect": "planar_ally"}, submitted_by="hero"),
    )
    assert forbidden["ok"] is False and forbidden["code"] == "world_effect_gm_only"

    unknown = field._resolve(engine, instance, _set_intent(instance, "wish", {"effect": "wish"}))
    assert unknown["ok"] is False and unknown["code"] == "world_effect_unknown"
    assert "planar_binding" in str(unknown["error"])

    invalid_cases: list[dict[str, Any]] = [
        {"effect": "planar_ally", "bogus": 1},
        {"effect": "planar_ally", "visibility": "secret"},
        {"effect": "planar_binding", "slot_level": 4},
        {"effect": "planar_binding", "slot_level": 10},
        {"effect": "planar_binding", "slot_level": True},
        {"effect": "planar_ally", "duration_minutes": 0},
        {"effect": "planar_ally", "duration_minutes": 527041},
        {"effect": "planar_ally", "duration_minutes": True},
        {"effect": "planar_ally", "detail": []},
        {"effect": "planar_ally", "detail": {"save_ref": "cha"}},
        {"effect": "planar_ally", "detail": {str(i): i for i in range(17)}},
        {"effect": "planar_ally", "detail": {"a": {"b": {"c": {"d": 1}}}}},
        {"effect": "planar_ally", "label": "x" * 81},
        {"effect": "planar_ally", "actor_id": "x" * 121},
        {},
    ]
    for index, world_effect in enumerate(invalid_cases):
        resolved = field._resolve(
            engine, instance, _set_intent(instance, f"invalid-{index}", world_effect),
        )
        assert resolved["ok"] is False, world_effect
        assert resolved["code"] == "world_effect_invalid", (world_effect, resolved)

    extra_top = _set_intent(instance, "extra", {"effect": "planar_ally"})
    extra_top["extra"] = 1
    resolved = field._resolve(engine, instance, extra_top)
    assert resolved["ok"] is False and resolved["code"] == "world_effect_invalid"

    # Fail closed when the game has no GM bound.
    instance.gm_uid = ""
    no_gm = field._resolve(
        engine, instance, _set_intent(instance, "nogm", {"effect": "planar_ally"}),
    )
    assert no_gm["ok"] is False and no_gm["code"] == "world_effect_gm_only"


def test_manual_set_works_while_combat_is_active(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    gm_tools._start_combat(engine, instance)
    assert field._combat(instance)["status"] == "active"
    resolved, events = _set_ok(engine, instance, {"effect": "planar_ally"})
    assert resolved["ok"] is True, resolved
    assert field._of_type(events, STARTED_EVENT)[0]["source"] == "gm"


# ---------------------------------------------------------------------------
# capacity and retention
# ---------------------------------------------------------------------------


def test_active_cap_refuses_cast_and_manual_set(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    for index in range(MAX_ACTIVE):
        resolved, _events = _set_ok(engine, instance, {"effect": "planar_ally"})
        assert resolved["ok"] is True, resolved
    assert active_world_effect_count(field._state(instance)) == MAX_ACTIVE

    full_set = field._resolve(
        engine, instance, _set_intent(instance, "overflow", {"effect": "planar_ally"}),
    )
    assert full_set["ok"] is False
    assert full_set["code"] == "world_effects_full"

    cast = s1._cast(
        engine, instance, "spell:planar_ally",
        declarations=s1._declaration("other", "the courier of dawn"),
    )
    assert cast["ok"] is False
    assert cast["code"] == "world_effects_full"


def test_ended_world_effects_are_pruned_to_the_recent_limit(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    for index in range(MAX_ENDED + 1):
        suffix = f"prune-{index}"
        resolved = field._resolve(
            engine, instance, _set_intent(instance, suffix, {"effect": "planar_ally"}),
        )
        assert resolved["ok"] is True, resolved
        events = field._apply(engine, instance, resolved)
        effect_id = field._of_type(events, STARTED_EVENT)[0]["effect_id"]
        cleared = field._resolve(
            engine, instance, _clear_intent(instance, effect_id, suffix=suffix),
        )
        assert cleared["ok"] is True, cleared
        field._apply(engine, instance, cleared)

    records = _effects(instance)
    assert len(records) == MAX_ENDED
    assert "manual:we-set-prune-0" not in records
    assert "manual:we-set-prune-20" in records
    assert all(record["status"] == "ended" for record in records.values())


# ---------------------------------------------------------------------------
# projection and redaction
# ---------------------------------------------------------------------------


def test_gameplay_view_filters_gm_records_and_options(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    _resolved, events = _cast_world(
        engine, instance, "spell:planar_binding", slot_level=5,
        declarations=s1._declaration("creature", "the bound archmage"),
    )
    binding_started = field._of_type(events, STARTED_EVENT)[0]
    _imprisoned, prison_events = _cast_world(
        engine, instance, "spell:imprisonment",
        declarations=s1._declaration("creature", "the traitor prince"),
    )
    prison_started = field._of_type(prison_events, STARTED_EVENT)[0]

    gm_view: dict[str, Any] = {}
    attach_gameplay_views(
        gm_view, field._state(instance), bundle, engine.spells,
        viewer_id="gm", viewer_is_gm=True,
    )
    gm_world = gm_view["world_effects"]
    assert {row["effect"] for row in gm_world["effects"]} == {
        "planar_binding", "imprisonment",
    }
    binding_row = next(
        row for row in gm_world["effects"] if row["effect"] == "planar_binding"
    )
    assert binding_row["spell_name"]
    assert binding_row["source"] == "cast"
    assert binding_row["duration_kind"] == "timed"
    assert binding_row["declarations"][0]["label"] == "the bound archmage"
    options = {row["effect"]: row for row in gm_world["options"]}
    assert set(SPELL_IDS) <= set(options)
    assert options["planar_binding"]["slot_levels"] == [5, 6, 7, 8, 9]
    assert options["planar_binding"]["visibility"] == "public"
    assert options["planar_binding"]["target_kind"] == "creature"
    assert options["imprisonment"]["visibility"] == "gm"

    player_view: dict[str, Any] = {}
    attach_gameplay_views(
        player_view, field._state(instance), bundle, engine.spells,
        viewer_id="hero", viewer_is_gm=False,
    )
    player_world = player_view["world_effects"]
    assert [row["effect"] for row in player_world["effects"]] == ["planar_binding"]
    assert player_world["options"] == []

    batch = {"events": [deepcopy(prison_started), deepcopy(binding_started)]}
    player_batch = public_event_batch(batch, viewer_id="hero", viewer_is_gm=False)
    assert [event["effect"] for event in player_batch["events"]] == ["planar_binding"]
    gm_batch = public_event_batch(batch, viewer_id="gm", viewer_is_gm=True)
    assert len(gm_batch["events"]) == 2


# ---------------------------------------------------------------------------
# Agent GM tools
# ---------------------------------------------------------------------------


def test_agent_world_effect_tools_register_submit_and_refuse() -> None:
    engine, instance = gm_tools._setup()
    calls: list[dict[str, Any]] = []
    tools = gm_tools._tools(engine, instance, calls)
    assert {"set_world_effect", "clear_world_effect"} <= set(tools)
    set_schema = tools["set_world_effect"].schema
    assert set_schema["required"] == ["game_key", "run_id", "world_effect"]
    effect_schema = set_schema["properties"]["world_effect"]
    assert effect_schema["required"] == ["effect"]
    assert effect_schema["properties"]["visibility"]["enum"] == ["public", "gm"]
    assert effect_schema["properties"]["detail"]["maxProperties"] == 16
    assert tools["clear_world_effect"].schema["required"] == [
        "game_key", "run_id", "effect_id",
    ]

    forbidden_set = gm_tools._call(
        tools, "set_world_effect", owner="hero", run_id=instance.run_id,
        world_effect={"effect": "planar_ally"},
    )
    assert forbidden_set["ok"] is False
    assert forbidden_set["error_code"] == "FORBIDDEN"
    forbidden_clear = gm_tools._call(
        tools, "clear_world_effect", owner="hero", run_id=instance.run_id,
        effect_id="manual:x",
    )
    assert forbidden_clear["ok"] is False
    assert forbidden_clear["error_code"] == "FORBIDDEN"
    assert calls == []

    invalid = gm_tools._call(
        tools, "set_world_effect", run_id=instance.run_id,
        world_effect={"visibility": "public"},
    )
    assert invalid["ok"] is False
    assert invalid["error_code"] == "world_effect_invalid"
    assert calls == []

    unknown = gm_tools._call(
        tools, "set_world_effect", run_id=instance.run_id,
        world_effect={"effect": "wish"},
    )
    assert unknown["ok"] is False
    assert unknown["code"] == "world_effect_unknown"
    assert calls[-1]["intent"]["type"] == "world_effect.set"

    created = gm_tools._call(
        tools, "set_world_effect", run_id=instance.run_id,
        world_effect={"effect": "planar_binding", "slot_level": 7, "label": "the bound archmage"},
    )
    assert created["ok"] is True, created
    intent = calls[-1]["intent"]
    assert intent["type"] == "world_effect.set"
    assert intent["world_effect"]["effect"] == "planar_binding"
    assert intent["world_effect"]["slot_level"] == 7
    effect_id = f"manual:{intent['intent_id']}"
    assert effect_id in _effects(instance)

    missing = gm_tools._call(
        tools, "clear_world_effect", run_id=instance.run_id, effect_id="nope",
    )
    assert missing["ok"] is False
    assert missing["error_code"] == "world_effect_missing"
    assert missing["active"] == [{
        "effect_id": effect_id,
        "effect": "planar_binding",
        "spell_ref": "spell:planar_binding",
        "visibility": "public",
    }]

    cleared = gm_tools._call(
        tools, "clear_world_effect", run_id=instance.run_id,
        effect_id=f"  {effect_id}  ",
    )
    assert cleared["ok"] is True, cleared
    assert calls[-1]["intent"]["type"] == "world_effect.clear"
    assert calls[-1]["intent"]["effect_id"] == effect_id
    assert _effects(instance)[effect_id]["status"] == "ended"

    stale = gm_tools._call(
        tools, "clear_world_effect", run_id=instance.run_id, effect_id=effect_id,
    )
    assert stale["ok"] is False
    assert stale["error_code"] == "world_effect_not_active"
    assert stale["active"] == []


def test_world_effect_tool_localization_keys_exist() -> None:
    root = Path(__file__).resolve().parents[2]
    expected = {
        "world_effect_gm_only", "world_effect_missing", "world_effect_not_active",
        "world_effect_invalid",
    }
    for locale in ("en", "zh-CN"):
        path = root / "src/localization/locales/webui/services" / f"assistant_ruleset_tools.{locale}.yml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))[locale]
        assert expected <= set(data), locale


# ---------------------------------------------------------------------------
# review follow-ups
# ---------------------------------------------------------------------------


def test_gate_natural_expiry_ends_once_through_concentration(
    bundle, sheet, runtime,
) -> None:
    engine, instance = field._setup(bundle, sheet)
    _resolved, events = _cast_world(
        engine, instance, "spell:gate",
        declarations=s1._declaration("place", "the iron gate of Dis"),
    )
    started = field._of_type(events, STARTED_EVENT)[0]
    effect_id = started["effect_id"]
    expired_at = started["expires_at_minute"]
    assert expired_at == field._clock(instance) + 1
    advance_game_time(instance, 1)

    swept = runtime.expire_world_clock(instance)
    assert swept["ok"] is True and swept["applied"] is True
    batch_events = swept["event_batches"][0]["events"]
    # The concentration end is the single ending event; no duplicate world_effect.ended.
    assert field._of_type(batch_events, ENDED_EVENT) == []
    ended = field._of_type(batch_events, "dnd2024.concentration.ended")
    assert len(ended) == 1
    assert ended[0]["reason"] == "duration expired"

    record = _effects(instance)[effect_id]
    assert record["status"] == "ended"
    assert record["end_reason"] == "expired"
    assert record["ended_at_minute"] == expired_at
    assert runtime.expire_world_clock(instance)["applied"] is False


def test_world_effect_detail_is_bounded_and_rejects_forbidden_keys(bundle) -> None:
    catalog = bundle.get("spell_catalog", "srd_spells")
    spell_ids = {str(row["id"]) for row in catalog["spells"]}
    base = deepcopy(bundle.get("spell_adjudication", "sequester"))
    bad_details = [
        {"save_ref": "cha"},
        {"k": float("nan")},
        {str(index): index for index in range(17)},
        {"a": {"b": {"c": {"d": 1}}}},
        {"blob": "x" * 5000},
        {"q": [0] * 33},
        {"": 1},
    ]
    for detail in bad_details:
        entry = deepcopy(base)
        entry["parts"][0]["detail"] = detail
        with pytest.raises(AdjudicationConfigError):
            validate_adjudication_entry(entry, spell_ids)
    ok = deepcopy(base)
    ok["parts"][0]["detail"] = {"note": "sealed", "tags": ["a", "b"], "days": 1.5}
    validate_adjudication_entry(ok, spell_ids)


def test_world_effect_metadata_checks_base_level_and_catalog_duration(bundle) -> None:
    catalog = bundle.get("spell_catalog", "srd_spells")
    rows = {str(row["id"]): dict(row) for row in catalog["spells"]}
    spell_ids = set(rows)
    binding = deepcopy(bundle.get("spell_adjudication", "planar_binding"))
    binding["parts"][0]["duration_by_slot"] = {
        "4": 1440, **binding["parts"][0]["duration_by_slot"],
    }
    with pytest.raises(AdjudicationConfigError):
        validate_adjudication_entry(binding, spell_ids, rows)

    gate = deepcopy(bundle.get("spell_adjudication", "gate"))
    no_duration = dict(rows)
    no_duration["gate"] = {**rows["gate"], "duration": ""}
    with pytest.raises(AdjudicationConfigError):
        validate_adjudication_entry(gate, spell_ids, no_duration)
    validate_adjudication_entry(gate, spell_ids, rows)


def test_world_effect_free_cast_uses_base_level_duration(bundle, sheet) -> None:
    from src.rulesets.dnd2024.field.adjudications import adjudication_effect_events

    engine, instance = field._setup(bundle, sheet)
    entry = bundle.get("spell_adjudication", "planar_binding")
    spell = next(
        dict(row) for row in bundle.get("spell_catalog", "srd_spells")["spells"]
        if row["id"] == "planar_binding"
    )
    events = adjudication_effect_events(
        engine, instance,
        {"declarations": [{"kind": "creature", "label": "the archmage"}]},
        actor_id="player:gm", spell_ref="spell:planar_binding", spell=spell,
        entry=entry, slot_level=0, target_ids=["player:gm"],
        adjudication_id="adj-free", now_minute=100,
        clock_offset_minutes=0, scene_id="scene-1",
    )
    started = next(event for event in events if event["type"] == STARTED_EVENT)
    assert started["duration_kind"] == "timed"
    assert started["expires_at_minute"] == 100 + 1440


def test_world_effect_event_privacy_and_gm_guard_precede_replay(
    bundle, sheet,
) -> None:
    from src.rulesets.dnd2024.field.world_effects import public_world_effect_event

    base = {
        "type": ENDED_EVENT, "effect_id": "e", "reason": "cleared",
        "ended_at_minute": 5,
    }
    assert public_world_effect_event(
        {**base, "visibility": "public"}, viewer_is_gm=False,
    ) is not None
    assert public_world_effect_event(
        {**base, "visibility": "gm"}, viewer_is_gm=False,
    ) is None
    assert public_world_effect_event(base, viewer_is_gm=False) is None
    assert public_world_effect_event(base, viewer_is_gm=True) == base

    engine, instance = field._setup(bundle, sheet)
    intent = _set_intent(instance, "probe", {"effect": "planar_ally"})
    resolved = field._resolve(engine, instance, deepcopy(intent))
    field._apply(engine, instance, resolved)
    probe = {
        **intent, "submitted_by": "hero",
        "expected_version": field._version(instance),
    }
    refused = field._resolve(engine, instance, probe)
    assert refused["ok"] is False
    assert refused["code"] == "world_effect_gm_only"

    prepared = Dnd2024Runtime().prepare_intent_submission(
        {"type": SET_INTENT_TYPE, "intent_id": "x",
         "world_effect": {"effect": "planar_ally"}},
        "hero", False,
    )
    assert "actor_id" not in prepared

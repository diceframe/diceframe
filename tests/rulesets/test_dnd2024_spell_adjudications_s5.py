"""OPEN-S5: pure gm_text narrative adjudication batch (24 SRD narrative spells)."""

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
from src.rulesets.dnd2024.field.adjudication_views import adjudications_view
from src.rulesets.dnd2024.field.adjudications import (
    REQUESTED_EVENT,
    RESOLVE_INTENT_TYPE,
)
from src.rulesets.dnd2024.field.engine import Dnd2024FieldEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.adjudications import (
    adjudication_entry,
    spell_adjudication_ids,
    validate_adjudication_entities,
)

COMBAT_REFS = (
    "spell:comprehend_languages", "spell:detect_evil_and_good",
    "spell:detect_poison_and_disease", "spell:knock", "spell:rope_trick",
    "spell:meld_into_stone", "spell:secret_chest", "spell:stone_shape",
)
NOT_COMBAT_REFS = (
    "spell:elementalism", "spell:mage_hand", "spell:message",
    "spell:create_or_destroy_water", "spell:floating_disk",
    "spell:purify_food_and_drink", "spell:darkvision",
    "spell:create_food_and_water", "spell:tongues",
    "spell:water_breathing", "spell:water_walk", "spell:private_sanctum",
    "spell:heroes_feast", "spell:instant_summons",
    "spell:magnificent_mansion", "spell:demiplane",
)
COMBAT_IDS = frozenset(ref.removeprefix("spell:") for ref in COMBAT_REFS)
NOT_COMBAT_IDS = frozenset(ref.removeprefix("spell:") for ref in NOT_COMBAT_REFS)

MANIFEST: dict[str, tuple[str, int]] = {
    "elementalism": ("place", 1),
    "mage_hand": ("place", 1),
    "message": ("creature", 1),
    "comprehend_languages": ("self", 1),
    "create_or_destroy_water": ("place", 1),
    "detect_evil_and_good": ("self", 1),
    "detect_poison_and_disease": ("self", 1),
    "floating_disk": ("place", 1),
    "purify_food_and_drink": ("place", 1),
    "darkvision": ("creature", 1),
    "knock": ("object", 1),
    "rope_trick": ("object", 1),
    "create_food_and_water": ("place", 1),
    "meld_into_stone": ("self", 1),
    "tongues": ("creature", 1),
    "water_breathing": ("creature", 8),
    "water_walk": ("creature", 8),
    "private_sanctum": ("place", 1),
    "secret_chest": ("object", 1),
    "stone_shape": ("object", 1),
    "heroes_feast": ("self", 1),
    "instant_summons": ("object", 1),
    "magnificent_mansion": ("place", 1),
    "demiplane": ("place", 1),
}
S5_IDS = frozenset(MANIFEST)
ALL_REFS = tuple(f"spell:{spell_id}" for spell_id in MANIFEST)


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return RUNTIME


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime) -> Any:
    return runtime.load_bundle("en")


RUNTIME = Dnd2024Runtime()


@lru_cache(maxsize=None)
def _base_sheet(runtime: Dnd2024Runtime, level: int = 17) -> dict[str, Any]:
    return spellbook._wizard_sheet(runtime, level=level, prepared=True)


def _sheet() -> dict[str, Any]:
    row = deepcopy(_base_sheet(RUNTIME, 17))
    block = row["ruleset_character"]["spellcasting"]["class"]
    for ref in ALL_REFS:
        for key in ("prepared_spell_refs", "spellbook_refs"):
            values = block.setdefault(key, [])
            if ref not in values:
                values.append(ref)
    cantrips = block.setdefault("cantrip_refs", [])
    if "spell:elementalism" not in cantrips:
        cantrips.append("spell:elementalism")
    return row


def _state(instance: GameInstance) -> dict[str, Any]:
    return ruleset_runtime.state(instance)


def _version(instance: GameInstance) -> int:
    return int(_state(instance).get("version", 0) or 0)


def _instance(sheet: dict[str, Any], others: dict[str, dict[str, Any]] | None = None) -> GameInstance:
    instance = GameInstance(
        game_key=("test", "dnd2024-open-s5", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Mira", "character_sheet": deepcopy(sheet),
    }
    assert instance.bind_ruleset_runtime(sheet["ruleset_character"]["rule_binding"])
    for uid, other in (others or {}).items():
        instance.players[uid] = {
            "character_name": "Ally", "character_sheet": deepcopy(other),
        }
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


def _setup_field(bundle: Any, sheet: dict[str, Any], others: dict[str, dict[str, Any]] | None = None):
    return Dnd2024FieldEngine(bundle, EncounterAccess.sandbox()), _instance(sheet, others)


def _cast_field(
    engine: Dnd2024FieldEngine, instance: GameInstance, spell_ref: str, *,
    ritual: bool = False, slot_level: int | None = None,
    declarations: Any = None, intent_id: str | None = None,
) -> dict[str, Any]:
    spell = engine.spells.get(spell_ref)
    fields: dict[str, Any] = {"spell_ref": spell_ref, "ritual": ritual}
    if slot_level is not None:
        fields["slot_level"] = slot_level
    elif not ritual:
        fields["slot_level"] = int(spell["level"])
    if declarations is not None:
        fields["declarations"] = declarations
    intent = {
        "intent_id": intent_id or f"cast-{spell_ref}-{_version(instance)}",
        "type": "cast_spell", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": "player:gm", **fields,
    }
    return _resolve(engine, instance, intent)


def _declaration(kind: str, label: str) -> list[dict[str, str]]:
    return [{"kind": kind, "label": label}]


def _decl_for(spell_id: str) -> list[dict[str, str]] | None:
    kind = MANIFEST[spell_id][0]
    if kind == "self":
        return None
    if spell_id in {"water_breathing", "water_walk"}:
        return [{"kind": "creature", "label": f"ally {index}"} for index in range(1, 9)]
    label = "the iron-bound gate" if kind == "object" else "the old stone circle"
    return _declaration(kind, label)


def test_s5_manifest_matches_bundle_and_pure_gm_text_only(runtime, bundle) -> None:
    ids = spell_adjudication_ids(bundle)
    assert len(ids) == 80
    assert S5_IDS <= ids
    assert COMBAT_IDS | NOT_COMBAT_IDS == S5_IDS
    assert len(COMBAT_IDS) == 8 and len(NOT_COMBAT_IDS) == 16
    validate_adjudication_entities(bundle)

    catalog = bundle.get("spell_catalog", "srd_spells")["spells"]
    assert len(catalog) == 339
    sources = {str(row["id"]): str(row["source_ref"]) for row in catalog}
    effects = bundle.get("combat_catalog", "srd_combat_core")["spell_effects"]
    zh_bundle = runtime.load_bundle("zh-CN")
    for spell_id, (kind, mx) in MANIFEST.items():
        entry = adjudication_entry(bundle, spell_id)
        zh_entry = adjudication_entry(zh_bundle, spell_id)
        assert entry is not None and zh_entry is not None
        assert entry["targets"] == {
            "kind": kind, "required": kind != "self", "max": mx,
        }
        assert entry["parts"] == [{"kind": "gm_text"}]
        assert entry["source_ref"] == sources[spell_id]
        assert spell_id not in effects
        assert len(entry["hint"]) <= 400
        assert entry["hint"] != zh_entry["hint"]
        assert any("\u4e00" <= ch <= "\u9fff" for ch in zh_entry["hint"])


def test_every_s5_spell_casts_from_field_entry_and_asks_gm(bundle) -> None:
    for spell_id in sorted(S5_IDS):
        engine, instance = _setup_field(bundle, _sheet())
        kind = MANIFEST[spell_id][0]
        decls = _decl_for(spell_id)
        resolved = _cast_field(
            engine, instance, f"spell:{spell_id}", declarations=decls,
        )
        assert resolved["ok"] is True, (spell_id, resolved)
        events = _apply(engine, instance, resolved)
        assert resolved["time_cost_seconds"] is not None
        cast_events = _of_type(events, "dnd2024.spell.cast")
        assert len(cast_events) == 1 and cast_events[0]["spell_ref"] == f"spell:{spell_id}"
        requested = _of_type(events, REQUESTED_EVENT)
        assert len(requested) == 1
        aid = cast_events[0]["adjudication_id"]
        record = _state(instance)["adjudications"][aid]
        assert record["status"] == "pending"
        if kind == "self":
            assert record["declarations"] == []
        else:
            assert len(record["declarations"]) == len(decls or [])
        assert _of_type(events, "dnd2024.scene.fact_set") == []
        assert _of_type(events, "dnd2024.long_effect.applied") == []
        if int(engine.spells.get(f"spell:{spell_id}")["level"]) > 0:
            assert _of_type(events, "dnd2024.spell.slot_spent")
        else:
            assert _of_type(events, "dnd2024.spell.slot_spent") == []


def test_declaration_requirements_and_ten_creature_schema_cap(bundle) -> None:
    engine, instance = _setup_field(bundle, _sheet())
    for spell_id, (kind, _) in MANIFEST.items():
        if kind == "self":
            bad = _cast_field(
                engine, instance, f"spell:{spell_id}",
                declarations=_declaration("other", "not allowed"),
            )
            assert bad["ok"] is False and bad["code"] == "adjudication_declarations_not_allowed"
        else:
            bad = _cast_field(engine, instance, f"spell:{spell_id}")
            assert bad["ok"] is False and bad["code"] == "adjudication_declarations_required"

    nine = [{"kind": "creature", "label": f"ally {i}"} for i in range(9)]
    for spell_id in ("water_breathing", "water_walk"):
        too_many = _cast_field(
            engine, instance, f"spell:{spell_id}", declarations=nine,
        )
        assert too_many["ok"] is False
    eight = _decl_for("water_breathing")
    ok_eight = _cast_field(
        engine, instance, "spell:water_breathing", declarations=eight,
    )
    assert ok_eight["ok"] is True, ok_eight
    assert _of_type(ok_eight["event_batch"]["events"], "dnd2024.spell.cast")


def test_ritual_pricing_and_plant_growth_still_unscheduled(bundle) -> None:
    engine, instance = _setup_field(bundle, _sheet())
    blocked = _cast_field(
        engine, instance, "spell:plant_growth",
        declarations=_declaration("place", "the bramble hollow"),
    )
    assert blocked["ok"] is False and blocked["code"] == "spell_not_declared_for_field"
    assert adjudication_entry(bundle, "plant_growth") is None
    assert _state(instance).get("adjudications") in (None, {})

    ritual_res = _cast_field(
        engine, instance, "spell:comprehend_languages", ritual=True, slot_level=0,
    )
    assert ritual_res["ok"] is True, ritual_res
    assert ritual_res["time_cost_seconds"] == 6 + 10 * 60
    ritual_events = _apply(engine, instance, ritual_res)
    assert _of_type(ritual_events, "dnd2024.spell.slot_spent") == []
    cast = _of_type(ritual_events, "dnd2024.spell.cast")[0]
    assert cast["ritual"] is True and cast["slot_level"] == 0


def test_privacy_and_gm_resolve_close_the_loop(bundle) -> None:
    engine, instance = _setup_field(bundle, _sheet(), others={"hero": _sheet()})
    resolved = _cast_field(
        engine, instance, "spell:knock",
        declarations=_declaration("object", "the iron-bound gate"),
    )
    _apply(engine, instance, resolved)
    adjudication_id = next(iter(_state(instance)["adjudications"]))
    gm_view = adjudications_view(
        _state(instance), engine.bundle, engine.spells,
        viewer_id="gm", viewer_is_gm=True,
    )
    hero_view = adjudications_view(
        _state(instance), engine.bundle, engine.spells,
        viewer_id="hero", viewer_is_gm=False,
    )
    assert len(gm_view) == 1 and gm_view[0]["adjudication_id"] == adjudication_id
    assert gm_view[0]["hint"]
    assert gm_view[0]["declarations"][0]["label"] == "the iron-bound gate"
    assert hero_view == []

    answered = _resolve(engine, instance, {
        "intent_id": f"resolve-{_version(instance)}",
        "type": RESOLVE_INTENT_TYPE, "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": "player:gm",
        "adjudication_id": adjudication_id, "text": "The lock clicks open.",
    })
    assert answered["ok"] is True, answered
    events = _apply(engine, instance, answered)
    assert _state(instance)["adjudications"][adjudication_id]["status"] == "resolved"
    assert _of_type(events, "dnd2024.long_effect.applied") == []
    assert _of_type(events, "dnd2024.scene.fact_set") == []


def test_field_action_rows_expose_all_24_with_correct_target_kinds(bundle) -> None:
    engine, instance = _setup_field(bundle, _sheet())
    actions = engine.available_intents(instance, "gm")
    rows = {
        row["spell_ref"]: row
        for action in actions if action.get("type") == "cast_spell"
        for row in action.get("spells") or []
    }
    for ref in ALL_REFS:
        row = rows[ref]
        assert row["mode"] == "adjudication" and row["adjudication"] is True
        assert row["target_kind"] == MANIFEST[ref.removeprefix("spell:")][0]
        assert row["needs_gm_reply"] is True
        assert row["description"] and row["casting_time"] and row["duration"]


def _combat_start(bundle: Any) -> tuple[Dnd2024CombatEngine, GameInstance]:
    instance = _instance(_sheet())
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
    return engine, instance


def _cast_combat(
    engine: Dnd2024CombatEngine, instance: GameInstance, spell_id: str,
) -> dict[str, Any]:
    return _resolve(engine, instance, {
        "intent_id": f"combat-cast-{_version(instance)}",
        "type": "cast_spell", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": f"spell:{spell_id}",
        "slot_level": int(engine.spells.get(f"spell:{spell_id}")["level"]),
        "target_id": "player:gm",
        "declarations": _decl_for(spell_id),
    })


def test_combat_adjudication_matrix_for_s5(bundle) -> None:
    engine, instance = _combat_start(bundle)
    action_before = _state(instance)["combat"]["economy"]["action"]
    for spell_id in sorted(NOT_COMBAT_IDS):
        refused = _cast_combat(engine, instance, spell_id)
        assert refused["ok"] is False, spell_id
        assert refused.get("code") in {
            "adjudication_target_kind_not_supported_in_combat",
            "adjudication_casting_time_not_available_in_combat",
        }, (spell_id, refused)
    assert _state(instance)["combat"]["economy"]["action"] == action_before
    assert _state(instance).get("adjudications") in (None, {})

    for spell_id in sorted(COMBAT_IDS):
        engine_c, instance_c = _combat_start(bundle)
        resolved = _cast_combat(engine_c, instance_c, spell_id)
        assert resolved["ok"] is True, (spell_id, resolved)
        events = _apply(engine_c, instance_c, resolved)
        cast_events = _of_type(events, "dnd2024.spell.cast")
        assert cast_events and cast_events[0]["spell_ref"] == f"spell:{spell_id}"
        assert _state(instance_c)["adjudications"]

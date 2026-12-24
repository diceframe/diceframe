"""Elven Trance: four-hour long rest, conscious rest, and magic-sleep immunity.

The species declares three effects on its ``trance`` trait:
``rest_duration`` (long rest 240 minutes), ``rest_awareness`` (the elf remains
conscious during an active long rest), and ``magic_sleep_immunity`` (blocks any ``condition.applied`` tagged
``meta.magic_sleep: true``, which the 2024 Sleep spell puts on its conditions).
A mixed party stops the shared clock at the elf's 4-hour mark, settles the elf,
and leaves the other plans to settle later.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.bundle import LoadedRulesetBundle, RulesetBundleLoader
from src.rulesets.dnd2024.character.species_rules import (
    SpeciesTraitResolver,
    species_rest_duration_minutes,
)
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import stable_batch_id
from src.webui import rest_plans
from src.webui.api import WebAPI
from src.webui.services import ruleset_rest
from tests.rulesets import test_dnd2024_combat_start_features as starts
from tests.rulesets.test_dnd2024_character_lifecycle import professional_context  # noqa: F401
from tests.rulesets.test_dnd2024_monster_spellcasting import (
    SequenceRng as _EnemyRng,
    _action as _enemy_action,
    _cast_intent as _enemy_cast_intent,
    _enemy,
    _start as _start_combat,
)
from tests.rulesets.test_dnd2024_rest_decision import (
    KEY,
    _both_submit,
    _clock,
    _party,
    _revision,
    _sheet_with,
)
from tests.rulesets.test_dnd2024_survivor import _sheet

_ELF_TRAIT_RULE = {
    "id": "trance",
    "trait_id": "trance",
    "trigger": "passive",
    "effects": [
        {"kind": "rest_duration", "rest": "long", "minutes": 240},
        {"kind": "rest_awareness"},
        {"kind": "magic_sleep_immunity"},
    ],
}


@pytest.fixture(scope="module")
def bundle() -> LoadedRulesetBundle:
    return RulesetBundleLoader("templates/rulesets").load("dnd2024_srd", "en")


def _canonical(species_ref: str, **extra) -> dict:
    return {
        "identity": {"species_ref": species_ref},
        "build": {
            "level": 1,
            "class_levels": [{"class_ref": "class:fighter", "level": 1}],
        },
        "locale": "en",
        **extra,
    }


def _elf_ruleset_character(runtime: Dnd2024Runtime) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "woodland_guide")
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Trance Elf"},
    )["ruleset_character"]


def test_elf_content_declares_complete_trance_and_is_deterministic(
    bundle: LoadedRulesetBundle,
) -> None:
    species = bundle.get("species", "elf")
    assert species is not None
    trance = next(row for row in species["traits"] if row["id"] == "trance")
    assert trance["automation_level"] == "deterministic"
    assert species["automation_level"] == "deterministic"
    rules = [rule for rule in species["trait_rules"] if rule["trait_id"] == "trance"]
    assert rules == [_ELF_TRAIT_RULE]


def test_resolver_returns_the_declared_length_only_for_its_rest_kind(
    bundle: LoadedRulesetBundle,
) -> None:
    resolver = SpeciesTraitResolver(bundle)
    elf = _canonical("species:elf")
    assert resolver.rest_duration_minutes(elf, "long") == 240
    assert resolver.rest_duration_minutes(elf, "short") is None
    assert resolver.rest_duration_minutes(_canonical("species:human"), "long") is None
    assert resolver.rest_duration_minutes(None, "long") is None
    assert resolver.rest_awareness_source(elf) == "species:elf:trance"
    assert resolver.magic_sleep_immunity_source(elf) == "species:elf:trance"
    human = _canonical("species:human")
    assert resolver.rest_awareness_source(human) == ""
    assert resolver.magic_sleep_immunity_source(human) == ""


def test_shortest_declaration_wins_regardless_of_rule_order(
    bundle: LoadedRulesetBundle,
) -> None:
    species = dict(bundle.get("species", "elf") or {})
    species["trait_rules"] = [
        {
            "id": "trance_long",
            "trait_id": "trance",
            "trigger": "passive",
            "effects": [{"kind": "rest_duration", "rest": "long", "minutes": 300}],
        },
        _ELF_TRAIT_RULE,
        {
            "id": "trance_short",
            "trait_id": "trance",
            "trigger": "passive",
            "effects": [{"kind": "rest_duration", "rest": "short", "minutes": 30}],
        },
    ]
    entities = dict(bundle.entities)
    entities["species"] = {**entities["species"], "elf": species}
    modified = replace(bundle, entities=entities)
    resolver = SpeciesTraitResolver(modified)
    assert resolver.rest_duration_minutes(_canonical("species:elf"), "long") == 240
    assert resolver.rest_duration_minutes(_canonical("species:elf"), "short") == 30


def test_runtime_rest_duration_reads_the_character_sheet() -> None:
    runtime = Dnd2024Runtime()
    elf = _canonical("species:elf")
    assert runtime.rest_duration_minutes("long", {"ruleset_character": elf}) == 240
    assert runtime.rest_duration_minutes("long", elf) == 240
    assert runtime.rest_duration_minutes("short", {"ruleset_character": elf}) == 60
    # No character, and characters without the declaration, keep the default.
    assert runtime.rest_duration_minutes("long") == 480
    assert runtime.rest_duration_minutes("long", {"ruleset_character": _canonical("species:human")}) == 480
    with pytest.raises(ValueError):
        runtime.rest_duration_minutes("nap", {"ruleset_character": elf})


def test_helper_falls_back_on_non_mapping_character() -> None:
    called: list[str] = []

    def loader(locale: str) -> object:
        called.append(locale)
        raise AssertionError("no bundle should be loaded without a character")

    assert species_rest_duration_minutes(loader, None, "long", 480) == 480
    assert called == []


@pytest.mark.asyncio
async def test_party_long_rest_stops_at_the_elfs_four_hours_then_settles_the_human(
    professional_context,  # noqa: F811
) -> None:
    api, instance = _party(professional_context)
    base = instance.get_character_sheet("gm")
    elf = _elf_ruleset_character(api._runtime)
    instance.players["gm"]["character_sheet"] = _sheet_with(base, elf, "Trance Elf")
    before = _clock(instance)

    done = await _both_submit(api, instance, "long", tag="elf")
    assert done["rest_session"]["status"] == "awaiting_approval"
    decided = await WebAPI.ruleset_rest_decide(
        api, KEY, "gm", True, {"approve": True, "operation_id": "elf-decide"},
    )
    assert decided["ok"] is True and decided["resolved"] is True
    # The shared clock stops at the elf's 4-hour Trance, not the human's 8 hours.
    assert decided["duration_minutes"] == 240
    assert _clock(instance) == before + 240
    assert _revision(instance, "gm") == 1 and _revision(instance, "ally") == 0

    plans = ruleset_runtime.read_state(instance).get("rest_plans") or {}
    assert plans["gm"]["status"] == "completed"
    assert plans["gm"]["ends_tick"] == before + 240
    assert plans["ally"]["status"] == "active"
    assert plans["ally"]["ends_tick"] == before + 480
    public = WebAPI.ruleset_rest_options(api, KEY, "ally")
    remaining = {
        row["user_id"]: row["remaining_minutes"] for row in public["rest_plans"]
    }
    assert remaining == {"gm": 0, "ally": 240}

    # The human's remaining 4 hours settle when the shared clock reaches them.
    ruleset_rest._advance_rest_time(api._live_ruleset_rest_dependencies, instance, 240)
    assert _clock(instance) == before + 480
    assert _revision(instance, "ally") == 1
    plans = ruleset_runtime.read_state(instance).get("rest_plans") or {}
    assert plans["ally"]["status"] == "completed"


def _elf_combat(
    preset_id: str,
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-elf-trance", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    sheet = _sheet(runtime, 1, preset_id)
    instance.players["gm"] = {
        "character_name": str(sheet.get("character_name") or "Hero"),
        "character_sheet": sheet,
    }
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    return engine, instance


def _cast_applied(engine, instance, rng, *, spell_ref: str) -> list[dict]:
    intent = _enemy_cast_intent(
        instance, spell_ref=spell_ref, target_ids=["player:gm"],
    )
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True
    return applied["event_batch"]["events"]


def test_2024_sleep_spell_cannot_put_the_elf_to_sleep() -> None:
    engine, instance = _elf_combat("woodland_guide")
    _start_combat(engine, instance, _enemy(_enemy_action([{"spell": "sleep"}])))

    events = _cast_applied(engine, instance, _EnemyRng([1]), spell_ref="spell:sleep")

    receipts = [event for event in events if event["type"] == "condition.blocked"]
    assert receipts == [{
        "type": "condition.blocked",
        "target_id": "player:gm",
        "condition": "incapacitated",
        "reason": "immune",
        "blocked_by": "species:elf:trance",
        "source_actor_id": "enemy:wyrmling-1",
    }]
    assert not [
        event for event in events
        if event["type"] == "condition.applied" and event.get("target_id") == "player:gm"
    ]
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    conditions = canonical.get("conditions") or {}
    assert "incapacitated" not in conditions
    assert "unconscious" not in conditions


def test_a_non_elf_still_falls_asleep_under_the_same_cast() -> None:
    engine, instance = _elf_combat("stalwart_guardian")
    _start_combat(engine, instance, _enemy(_enemy_action([{"spell": "sleep"}])))

    events = _cast_applied(engine, instance, _EnemyRng([1]), spell_ref="spell:sleep")

    assert [event["type"] for event in events if event["type"] in {
        "condition.applied", "condition.blocked",
    }] == ["condition.applied"]
    applied = next(
        event for event in events
        if event["type"] == "condition.applied" and event.get("target_id") == "player:gm"
    )
    assert applied["condition"] == "incapacitated"


def test_any_producer_tagged_magic_sleep_is_blocked_not_only_the_sleep_spell() -> None:
    engine, instance = _elf_combat("woodland_guide")
    _start_combat(engine, instance, _enemy(_enemy_action([{"spell": "hold_monster"}])))
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"inject-{version}", "type": "combat.message",
        "expected_version": version,
    }
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": [{
            "type": "condition.applied", "target_id": "player:gm",
            "condition": "unconscious", "source_actor_id": "enemy:wyrmling-1",
            "magic_sleep": True,
        }],
        "source_ref": "test:other-sleep-magic",
    }
    result = engine.apply_batch(instance, batch)

    assert result["applied"] is True
    blocked = [
        event for event in result["event_batch"]["events"]
        if event["type"] == "condition.blocked"
    ]
    assert blocked == [{
        "type": "condition.blocked",
        "target_id": "player:gm",
        "condition": "unconscious",
        "reason": "immune",
        "blocked_by": "species:elf:trance",
        "source_actor_id": "enemy:wyrmling-1",
    }]
    conditions = instance.get_character_sheet("gm")["ruleset_character"].get("conditions") or {}
    assert "unconscious" not in conditions


def _install_plan(instance: GameInstance, *, rest: str = "long", status: str = "active") -> None:
    minutes = 480 if rest == "long" else 60
    rest_plans.install_plans(instance, {"gm": {
        "user_id": "gm", "session_id": "s", "rest": rest, "status": status,
        "started_tick": 0, "ends_tick": minutes, "total_minutes": minutes,
        "remaining_minutes": minutes, "operation_id": "elf-plan",
        "hit_dice": {}, "options": {}, "error": "",
    }})


def test_a_hidden_ambusher_can_surprise_a_conscious_trancing_elf() -> None:
    runtime = Dnd2024Runtime()
    engine, instance = starts._setup(_sheet(runtime, 1, "woodland_guide"))
    _install_plan(instance, rest="long", status="active")

    resolved = starts._try_start(
        engine, instance, [18, 5, 10],
        surprise={"actor_ids": ["player:gm"], "reason": "ambusher hidden from the elf"},
    )

    assert resolved["ok"] is True, resolved
    start = next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "dnd2024.combat.started"
    )
    elf = next(row for row in start["initiative_rolls"] if row["actor_id"] == "player:gm")
    assert elf["advantage_mode"] == "disadvantage"
    assert elf["roll"] == 5


def test_a_resting_human_short_rester_or_finished_elf_can_still_be_surprised() -> None:
    runtime = Dnd2024Runtime()
    human_engine, human_instance = starts._setup(_sheet(runtime, 1, "stalwart_guardian"))
    _install_plan(human_instance, rest="long", status="active")
    human = starts._try_start(
        human_engine, human_instance, [18, 5, 10],
        surprise={"actor_ids": ["player:gm"], "reason": "ambushed in camp"},
    )
    assert human["ok"] is True, human

    short_engine, short_instance = starts._setup(_sheet(runtime, 1, "woodland_guide"))
    _install_plan(short_instance, rest="short", status="active")
    short = starts._try_start(
        short_engine, short_instance, [18, 5, 10],
        surprise={"actor_ids": ["player:gm"], "reason": "ambushed during a short rest"},
    )
    assert short["ok"] is True, short

    awake_engine, awake_instance = starts._setup(_sheet(runtime, 1, "woodland_guide"))
    _install_plan(awake_instance, rest="long", status="completed")
    awake = starts._try_start(
        awake_engine, awake_instance, [18, 5, 10],
        surprise={"actor_ids": ["player:gm"], "reason": "ambushed after trance"},
    )
    assert awake["ok"] is True, awake

"""Elven Trance: a long rest finishes in four hours for the elf alone.

The species declares ``{"kind": "rest_duration", "rest": "long", "minutes": 240}``
on its ``trance`` trait; the ruleset runtime answers
``rest_duration_minutes(rest, character)`` from that declaration, and the rest
service has already asked per character.  A mixed party therefore stops the
shared clock at the elf's 4-hour mark, settles the elf, and leaves the other
characters' plans to settle later.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.bundle import LoadedRulesetBundle, RulesetBundleLoader
from src.rulesets.dnd2024.character.species_rules import (
    SpeciesTraitResolver,
    species_rest_duration_minutes,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.api import WebAPI
from src.webui.services import ruleset_rest
from tests.rulesets.test_dnd2024_character_lifecycle import professional_context  # noqa: F401
from tests.rulesets.test_dnd2024_rest_decision import (
    KEY,
    _both_submit,
    _clock,
    _party,
    _revision,
    _sheet_with,
)

_ELF_TRAIT_RULE = {
    "id": "trance",
    "trait_id": "trance",
    "trigger": "passive",
    "effects": [{"kind": "rest_duration", "rest": "long", "minutes": 240}],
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


def test_elf_content_declares_four_hour_long_rest_and_stays_guided(
    bundle: LoadedRulesetBundle,
) -> None:
    species = bundle.get("species", "elf")
    assert species is not None
    trance = next(row for row in species["traits"] if row["id"] == "trance")
    # 4h rest is implemented; the sleep clauses still have no 2024 consumer.
    assert trance["automation_level"] == "guided"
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

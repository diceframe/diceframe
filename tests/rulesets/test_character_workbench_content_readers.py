"""CWB2 content readers: spell descriptions and persona suggestions.

The bundled spell description catalog already existed; these tests pin its one
reader and the three projections that must consume it (plan options, evaluate
sheet entries, and the locale overlay path through ``descriptions``) plus the
display-only persona suggestion projection from a background's locale overlay.
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from src.rulesets.bundle import RulesetBundleError, RulesetBundleLoader
from src.rulesets.dnd2024.character.authoring.evaluate import validate_persona
from src.rulesets.dnd2024.character.authoring.plan import creation_requirements
from src.rulesets.dnd2024.character.authoring.sheet import projection_revision
from src.rulesets.dnd2024.character.persona_suggestions import (
    SUGGESTION_SLOTS,
    persona_suggestions,
)
from src.rulesets.dnd2024.narrative_profile import FIELD_LIMITS, TOTAL_LIMIT
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.catalog import Dnd2024SpellCatalog
from src.rulesets.dnd2024.spells.descriptions import (
    CATALOG_ID,
    CATALOG_KIND,
    SpellDescriptionError,
    spell_description,
    spell_descriptions,
    validate_spell_descriptions,
)

RULE = {"rule_id": "dnd2024_srd"}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("en")


def _copy_entities(bundle) -> dict[str, dict[str, dict[str, Any]]]:
    return {
        kind: {
            entity_id: copy.deepcopy(entity)
            for entity_id, entity in rows.items()
        }
        for kind, rows in bundle.entities.items()
    }


def _synthetic_bundle(bundle, mutate) -> Any:
    entities = _copy_entities(bundle)
    mutate(entities)
    return replace(bundle, entities=entities)


def _preset_draft(runtime: Dnd2024Runtime, preset_id: str) -> dict[str, Any]:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return copy.deepcopy({**preset["draft"], "locale": "en", "name": "Arden"})


# ---- spell description reader ----------------------------------------------


def test_spell_descriptions_reader_exposes_every_bundled_spell(bundle) -> None:
    texts = spell_descriptions(bundle)

    assert len(texts) == 339
    assert set(texts) == {
        str(row["id"])
        for row in bundle.get("spell_catalog", "srd_spells")["spells"]
    }
    # 2024 text, not the 2014 "explosion of flame" wording.
    assert "fiery explosion" in texts["fireball"]
    assert (
        "The damage increases by 1d6 for each spell slot level above 3."
        in texts["fireball"]
    )
    assert spell_description(bundle, "fireball") == texts["fireball"]
    assert spell_description(bundle, "not_a_spell") is None


def test_spell_catalog_projection_carries_description_without_touching_mechanics(
    runtime: Dnd2024Runtime,
) -> None:
    english = Dnd2024SpellCatalog.from_bundle(runtime.load_bundle("en"))
    chinese = Dnd2024SpellCatalog.from_bundle(runtime.load_bundle("zh-CN"))
    reader = spell_descriptions(runtime.load_bundle("en"))

    fireball = english.get("spell:fireball")
    assert fireball is not None
    assert fireball["description"] == reader["fireball"]
    assert fireball["level"] == 3 and fireball["school"] == "evocation"
    assert fireball["source_ref"] == "srd-5.2.1:p131:fireball"
    # Mechanic rows stay free of prose: description is projection-only.
    assert "description" not in next(iter(english.spells.values()))
    assert english.spells == chinese.spells
    # The bundled zh-CN overlay carries its own translation; mechanic rows match,
    # but the presentation text differs by locale.
    assert english.descriptions != chinese.descriptions
    assert "fiery explosion" in english.descriptions["fireball"]
    assert "火" in chinese.descriptions["fireball"]
    assert projection_revision(runtime.load_bundle("en")) != projection_revision(
        runtime.load_bundle("zh-CN"),
    )

    rows = english.list_for_class("class:wizard", maximum_level=1)
    assert rows
    assert all(row["description"] == reader[row["id"]] for row in rows)
    assert english.list_for_class("class:wizard", maximum_level=1) == rows


def test_description_locale_overlay_flows_through_reader_and_catalog(
    bundle, runtime: Dnd2024Runtime,
) -> None:
    def add_overlay(entities: dict[str, Any]) -> None:
        catalog = entities[CATALOG_KIND][CATALOG_ID]
        catalog["descriptions"] = {
            str(spell_id): f"ZH {spell_id}"
            for spell_id in catalog["spells"]
        }

    localized = _synthetic_bundle(bundle, add_overlay)
    english = Dnd2024SpellCatalog.from_bundle(bundle)
    translated = Dnd2024SpellCatalog.from_bundle(localized)

    assert localized.manifest.content_version == bundle.manifest.content_version
    assert localized.manifest.content_version == "srd-5.2.1+r5"
    assert spell_description(localized, "fireball") == "ZH fireball"
    assert spell_descriptions(localized)["acid_arrow"] == "ZH acid_arrow"
    assert translated.spells == english.spells
    assert translated.get("spell:fireball")["description"] == "ZH fireball"
    wizard_row = next(
        row for row in translated.list_for_class("class:wizard")
        if row["ref"] == "spell:fireball"
    )
    assert wizard_row["description"] == "ZH fireball"
    # Localized display text changes the projection digest, never content_version.
    assert projection_revision(localized) != projection_revision(bundle)


def test_validate_spell_descriptions_accepts_bundled_locales(
    runtime: Dnd2024Runtime, bundle,
) -> None:
    validate_spell_descriptions(runtime.load_bundle("en"))
    validate_spell_descriptions(runtime.load_bundle("zh-CN"))

    def add_overlay(entities: dict[str, Any]) -> None:
        catalog = entities[CATALOG_KIND][CATALOG_ID]
        catalog["descriptions"] = {
            str(spell_id): f"ZH {spell_id}" for spell_id in catalog["spells"]
        }

    validate_spell_descriptions(_synthetic_bundle(bundle, add_overlay))


def _unknown_catalog_field(catalog: dict[str, Any]) -> None:
    catalog["unexpected"] = 1


def _unknown_row_field(catalog: dict[str, Any]) -> None:
    catalog["spells"]["fireball"]["extra"] = "nope"


def _empty_desc(catalog: dict[str, Any]) -> None:
    catalog["spells"]["fireball"]["desc"] = []


def _blank_desc(catalog: dict[str, Any]) -> None:
    catalog["spells"]["fireball"]["desc"] = ["   "]


def _missing_spells(catalog: dict[str, Any]) -> None:
    catalog["spells"] = {}


def _partial_overlay(catalog: dict[str, Any]) -> None:
    catalog["descriptions"] = {"fireball": "ZH fireball"}


def _extra_overlay_key(catalog: dict[str, Any]) -> None:
    full = {str(spell_id): f"ZH {spell_id}" for spell_id in catalog["spells"]}
    full["not_a_spell"] = "ZH nope"
    catalog["descriptions"] = full


def _blank_overlay_text(catalog: dict[str, Any]) -> None:
    full = {str(spell_id): f"ZH {spell_id}" for spell_id in catalog["spells"]}
    full["fireball"] = "   "
    catalog["descriptions"] = full


@pytest.mark.parametrize(
    "mutate",
    [
        _unknown_catalog_field,
        _unknown_row_field,
        _empty_desc,
        _blank_desc,
        _missing_spells,
        _partial_overlay,
        _extra_overlay_key,
        _blank_overlay_text,
    ],
    ids=[
        "unknown catalog field",
        "unknown row field",
        "empty desc array",
        "blank desc text",
        "empty spells map",
        "partial descriptions overlay",
        "extra descriptions key",
        "blank descriptions text",
    ],
)
def test_validate_spell_descriptions_rejects_unknown_fields_and_bad_overlays(
    bundle, mutate,
) -> None:
    validate_spell_descriptions(bundle)
    mutated = _synthetic_bundle(
        bundle,
        lambda entities: mutate(entities[CATALOG_KIND][CATALOG_ID]),
    )
    with pytest.raises(SpellDescriptionError):
        validate_spell_descriptions(mutated)


def test_runtime_load_bundle_runs_spell_description_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import src.rulesets.dnd2024.spells.descriptions as descriptions_module

    calls: list[Any] = []
    original = descriptions_module.validate_spell_descriptions

    def spy(loaded):
        calls.append(loaded)
        return original(loaded)

    monkeypatch.setattr(
        descriptions_module, "validate_spell_descriptions", spy,
    )
    fresh = Dnd2024Runtime()
    loaded = fresh.load_bundle("en")

    assert calls == [loaded]


def test_bundle_loader_accepts_descriptions_locale_overlay_and_rejects_mechanics(
    tmp_path: Path,
) -> None:
    overlay_dir = tmp_path / "locales" / "zh-CN"
    overlay_dir.mkdir(parents=True)
    overlay_path = overlay_dir / "srd_spell_descriptions.json"

    def entities() -> dict[str, dict[str, dict[str, Any]]]:
        return {
            CATALOG_KIND: {
                CATALOG_ID: {
                    "id": CATALOG_ID,
                    "kind": CATALOG_KIND,
                    "spells": {"fireball": {"desc": ["English"]}},
                },
            },
        }

    overlay_path.write_text(json.dumps({
        "locale_schema_version": 1,
        "locale": "zh-CN",
        "target": {"kind": CATALOG_KIND, "id": CATALOG_ID},
        "fields": {"descriptions": {"fireball": "ZH fireball"}},
    }), encoding="utf-8")
    allowed = entities()
    RulesetBundleLoader._apply_locale(tmp_path, "zh-CN", allowed)
    assert allowed[CATALOG_KIND][CATALOG_ID]["descriptions"] == {
        "fireball": "ZH fireball",
    }

    overlay_path.write_text(json.dumps({
        "locale_schema_version": 1,
        "locale": "zh-CN",
        "target": {"kind": CATALOG_KIND, "id": CATALOG_ID},
        "fields": {"spells": {"fireball": {"desc": ["ZH"]}}},
    }), encoding="utf-8")
    forbidden = entities()
    with pytest.raises(RulesetBundleError, match="cannot override mechanics"):
        RulesetBundleLoader._apply_locale(tmp_path, "zh-CN", forbidden)


# ---- spell descriptions reach plan / evaluate / sheet ----------------------


def test_creation_plan_spell_options_carry_descriptions(
    runtime: Dnd2024Runtime, bundle,
) -> None:
    draft = _preset_draft(runtime, "curious_arcanist")
    response = runtime.workbench_plan(RULE, {"mode": "creation", "draft": draft})
    assert response["ok"] is True, response
    requirements = response["result"]["requirements"]
    spell_requirements = [
        requirement for requirement in requirements
        if requirement["kind"] == "spell"
    ]
    assert spell_requirements
    checked = 0
    for requirement in spell_requirements:
        for option in requirement["options"]:
            if not str(option["ref"]).startswith("spell:"):
                continue
            spell_id = str(option["ref"]).split(":", 1)[1]
            expected = spell_description(bundle, spell_id)
            assert expected
            assert option["description"] == expected
            checked += 1
    assert checked >= 45


def test_advancement_plan_spell_options_carry_descriptions(
    runtime: Dnd2024Runtime, bundle,
) -> None:
    draft = _preset_draft(runtime, "curious_arcanist")
    canonical = runtime.finalize_character(None, draft)["ruleset_character"]
    advancement_draft = {
        "class_ref": "class:wizard",
        "species_ref": "species:human",
        "background_ref": "background:sage",
        "locale": "en",
    }
    response = runtime.workbench_plan(
        RULE,
        {
            "mode": "advancement",
            "target_level": 2,
            "target": {"kind": "card", "card_id": "card:target"},
            "draft": advancement_draft,
        },
        target_character={"ruleset_character": canonical, "ruleset_revision": 1},
    )
    assert response["ok"] is True, response
    requirement = next(
        item for item in response["result"]["requirements"]
        if item["id"] == "class_spell_choices"
    )
    assert requirement["options"]
    for option in requirement["options"]:
        expected = spell_description(bundle, str(option["ref"]).split(":", 1)[1])
        assert expected
        assert option["description"] == expected


def test_evaluate_and_sheet_spell_entries_carry_description_details(
    runtime: Dnd2024Runtime, bundle,
) -> None:
    draft = _preset_draft(runtime, "curious_arcanist")
    plan = runtime.workbench_plan(RULE, {"mode": "creation", "draft": draft})
    assert plan["ok"] is True, plan
    evaluation = runtime.workbench_evaluate(
        RULE,
        {
            "plan_id": plan["result"]["plan_id"],
            "draft_revision": 1,
            "draft": draft,
        },
    )
    assert evaluation["ok"] is True, evaluation
    assert evaluation["result"]["readiness"] == "ready"

    sections = {
        section["id"]: section for section in evaluation["result"]["sheet"]["sections"]
    }
    spell_section = sections["spells"]
    assert spell_section["entries"]
    for entry in spell_section["entries"]:
        spell_id = entry["id"].split(":", 1)[1]
        assert entry["detail"] == spell_description(bundle, spell_id)
        assert " · " in entry["value"]

    character = runtime.finalize_character(None, draft)
    sheet = runtime.workbench_sheet(RULE, {"character": character})
    assert sheet["ok"] is True, sheet
    sheet_sections = {
        section["id"]: section for section in sheet["result"]["sheet"]["sections"]
    }
    assert {
        entry["id"]: entry["detail"] for entry in sheet_sections["spells"]["entries"]
    } == {
        entry["id"]: entry["detail"] for entry in spell_section["entries"]
    }

    fighter_draft = _preset_draft(runtime, "stalwart_guardian")
    fighter = runtime.finalize_character(None, fighter_draft)
    fighter_sheet = runtime.workbench_sheet(RULE, {"character": fighter})
    assert fighter_sheet["ok"] is True
    assert "spells" not in {
        section["id"] for section in fighter_sheet["result"]["sheet"]["sections"]
    }


# ---- persona suggestions projection ----------------------------------------


def test_bundled_backgrounds_project_four_slot_persona_suggestions(
    runtime: Dnd2024Runtime,
) -> None:
    for locale in ("en", "zh-CN"):
        for background_id in ("acolyte", "criminal", "sage", "soldier"):
            draft = {
                "class_ref": "class:wizard",
                "species_ref": "species:human",
                "background_ref": f"background:{background_id}",
                "locale": locale,
            }
            response = runtime.workbench_plan(
                RULE, {"mode": "creation", "draft": draft},
            )
            assert response["ok"] is True, response
            persona = next(
                item for item in response["result"]["requirements"]
                if item["id"] == "persona"
            )
            suggestions = persona["persona"]["suggestions"]
            assert suggestions, (locale, background_id)
            assert {row["slot"] for row in suggestions} == set(SUGGESTION_SLOTS)
            assert all(
                row["source_ref"]
                == f"original:{background_id}:suggested-characteristics"
                for row in suggestions
            )


def test_persona_suggestions_reader_projects_original_table_by_background(
    bundle,
) -> None:
    suggestions = {
        "personality": ["Curious", "Practical", "  "],
        "ideals": ["Knowledge"],
        "bonds": ["Mentor", 7],
        "flaws": ["Reckless"],
        "appearance": ["Ignored slot"],
        "unknown": ["Ignored slot"],
    }

    def add_table(entities: dict[str, Any]) -> None:
        entities["background"]["sage"]["persona_suggestions"] = suggestions

    synthetic = _synthetic_bundle(bundle, add_table)
    rows = persona_suggestions(synthetic, "background:sage")

    assert rows == [
        {
            "slot": "personality",
            "text": "Curious",
            "source_ref": "original:sage:suggested-characteristics",
        },
        {
            "slot": "personality",
            "text": "Practical",
            "source_ref": "original:sage:suggested-characteristics",
        },
        {
            "slot": "ideals",
            "text": "Knowledge",
            "source_ref": "original:sage:suggested-characteristics",
        },
        {
            "slot": "bonds",
            "text": "Mentor",
            "source_ref": "original:sage:suggested-characteristics",
        },
        {
            "slot": "flaws",
            "text": "Reckless",
            "source_ref": "original:sage:suggested-characteristics",
        },
    ]
    assert SUGGESTION_SLOTS == ("personality", "ideals", "bonds", "flaws")
    assert persona_suggestions(synthetic, "sage") == rows
    assert {
        row["slot"] for row in persona_suggestions(synthetic, "background:acolyte")
    } == set(SUGGESTION_SLOTS)
    assert persona_suggestions(synthetic, "") == []
    assert persona_suggestions(synthetic, None) == []
    bundled = persona_suggestions(bundle, "background:sage")
    assert bundled
    assert {row["slot"] for row in bundled} == set(SUGGESTION_SLOTS)
    assert all(
        row["source_ref"] == "original:sage:suggested-characteristics"
        for row in bundled
    )


def test_persona_suggestions_tolerates_malformed_tables(bundle) -> None:
    for value in (None, ["not", "a", "map"], {"personality": "single"}, 7):
        synthetic = _synthetic_bundle(
            bundle,
            lambda entities, value=value: entities["background"]["sage"].update(
                {"persona_suggestions": value},
            ),
        )
        assert persona_suggestions(synthetic, "background:sage") == []


def test_creation_plan_projects_persona_suggestions_for_the_draft_background(
    runtime: Dnd2024Runtime, bundle, monkeypatch: pytest.MonkeyPatch,
) -> None:
    table = {
        "personality": ["Curious"],
        "ideals": ["Knowledge"],
        "bonds": ["Mentor"],
        "flaws": ["Reckless"],
    }
    synthetic = _synthetic_bundle(
        bundle,
        lambda entities: entities["background"]["sage"].update(
            {"persona_suggestions": table},
        ),
    )
    expected = [
        ("personality", "Curious", "original:sage:suggested-characteristics"),
        ("ideals", "Knowledge", "original:sage:suggested-characteristics"),
        ("bonds", "Mentor", "original:sage:suggested-characteristics"),
        ("flaws", "Reckless", "original:sage:suggested-characteristics"),
    ]

    choices = runtime.builder_choices(None, {"locale": "en"})
    requirements = creation_requirements(
        choices, synthetic, background_ref="background:sage",
    )
    direct = next(item for item in requirements if item.id == "persona")
    assert direct.persona is not None
    assert [
        (row.slot.value, row.text, row.source_ref)
        for row in direct.persona.suggestions
    ] == expected
    assert [
        row.source_ref for row in
        creation_requirements(choices, synthetic).pop().persona.suggestions
    ] == []

    fresh = Dnd2024Runtime()
    monkeypatch.setattr(fresh, "load_bundle", lambda locale="": synthetic)
    response = fresh.workbench_plan(
        RULE,
        {
            "mode": "creation",
            "draft": {
                "class_ref": "class:wizard",
                "species_ref": "species:human",
                "background_ref": "background:sage",
                "locale": "en",
            },
        },
    )
    assert response["ok"] is True, response
    persona = next(
        item for item in response["result"]["requirements"]
        if item["id"] == "persona"
    )
    assert [
        (row["slot"], row["text"], row["source_ref"])
        for row in persona["persona"]["suggestions"]
    ] == expected


def test_bundle_loader_accepts_persona_suggestions_locale_overlay(
    tmp_path: Path,
) -> None:
    overlay_dir = tmp_path / "locales" / "zh-CN"
    overlay_dir.mkdir(parents=True)
    (overlay_dir / "sage.json").write_text(json.dumps({
        "locale_schema_version": 1,
        "locale": "zh-CN",
        "target": {"kind": "background", "id": "sage"},
        "fields": {
            "name": "智者",
            "persona_suggestions": {"personality": ["好奇"]},
        },
    }), encoding="utf-8")
    entities: dict[str, dict[str, dict[str, Any]]] = {
        "background": {"sage": {"id": "sage", "kind": "background"}},
    }
    RulesetBundleLoader._apply_locale(tmp_path, "zh-CN", entities)
    assert entities["background"]["sage"]["persona_suggestions"] == {
        "personality": ["好奇"],
    }


# ---- UI caps come from FIELD_LIMITS ----------------------------------------


def test_persona_requirement_and_warning_caps_match_field_limits(
    runtime: Dnd2024Runtime, bundle,
) -> None:
    choices = runtime.builder_choices(None, {"locale": "en"})
    requirements = creation_requirements(
        choices, bundle, background_ref="background:sage",
    )
    persona = next(item for item in requirements if item.id == "persona")
    assert persona.persona is not None
    assert [
        (slot.key.value, slot.limit) for slot in persona.persona.slots
    ] == list(FIELD_LIMITS)
    assert persona.persona.total_limit == TOTAL_LIMIT

    limit = dict(FIELD_LIMITS)["personality"]
    issues = validate_persona(
        {"persona": {"personality": "x" * (limit + 1)}}, "en",
    )
    assert [
        (issue.code, issue.severity.value, issue.params) for issue in issues
    ] == [("persona_over_limit", "warning", {"limit": limit, "actual": limit + 1})]

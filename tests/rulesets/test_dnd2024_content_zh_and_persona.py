"""CWB3a: Chinese content layer (spell descriptions, feature summaries) and persona prompts."""

from __future__ import annotations

import copy
import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from src.rulesets.bundle import (
    LOCALE_FIELDS,
    RulesetBundleError,
    RulesetBundleLoader,
)
from src.rulesets.dnd2024.character.authoring.sheet import projection_revision
from src.rulesets.dnd2024.character.builder import Dnd2024CharacterBuilder
from src.rulesets.dnd2024.character.persona_suggestions import (
    SUGGESTION_SLOTS,
    persona_suggestions,
)
from src.rulesets.dnd2024.features import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.features.feature_summaries import (
    feature_summaries,
    feature_summary,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.catalog import Dnd2024SpellCatalog
from src.rulesets.dnd2024.spells.descriptions import (
    CATALOG_ID,
    CATALOG_KIND,
    spell_description,
    spell_descriptions,
    validate_spell_descriptions,
)

RULE = {"rule_id": "dnd2024_srd"}
ROOT = Path(__file__).resolve().parents[2] / "templates" / "rulesets" / "dnd2024_srd"
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
BACKGROUND_IDS = ("acolyte", "criminal", "sage", "soldier")
MISSING_FEATURE_LABEL_IDS = (
    "armor_of_shadows",
    "ascendant_step",
    "deft_explorer_languages",
    "divine_order_protector",
    "divine_order_thaumaturge",
    "divine_strike",
    "mask_of_many_faces",
    "master_of_myriad_forms",
    "misty_visions",
    "one_with_shadows",
    "otherworldly_leap",
    "pact_of_the_tome",
    "potent_spellcasting",
    "primal_order_magician",
    "primal_order_warden",
    "primal_strike",
    "visions_of_distant_realms",
    "whispers_of_the_grave",
)


def _has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text))


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def en_bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("en")


@pytest.fixture(scope="module")
def zh_bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("zh-CN")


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


def _feature_rows() -> list[tuple[str, str, str]]:
    """(owner:id, owner, canonical English summary) in catalog order."""

    content = json.loads(
        (ROOT / "content" / "class_feature_catalogs" / "srd_class_features.json")
        .read_text(encoding="utf-8"),
    )
    rows: list[tuple[str, str, str]] = []
    for class_id, block in content["classes"].items():
        for feature in block["features"]:
            owner = str(feature.get("owner") or f"class:{class_id}")
            rows.append((f"{owner}:{feature['id']}", owner, feature["summary"]))
    return rows


def _composed_description(row: dict[str, Any]) -> str:
    paragraphs = [
        part.strip() for part in row.get("desc", [])
        if isinstance(part, str) and part.strip()
    ]
    higher = [
        part.strip() for part in row.get("higher_level", [])
        if isinstance(part, str) and part.strip()
    ]
    return "\n\n".join([*paragraphs, *higher])


# ---- 1. zh spell descriptions ------------------------------------------------


def test_zh_spell_descriptions_cover_every_spell_with_chinese_prose(
    runtime: Dnd2024Runtime,
    en_bundle,
    zh_bundle,
) -> None:
    content = json.loads(
        (ROOT / "content" / "spell_catalogs" / "srd_spell_descriptions.json")
        .read_text(encoding="utf-8"),
    )
    spell_ids = set(content["spells"])
    zh_catalog = zh_bundle.get(CATALOG_KIND, CATALOG_ID)
    en_catalog = en_bundle.get(CATALOG_KIND, CATALOG_ID)
    zh_raw = zh_catalog["descriptions"]
    en_raw = en_catalog["descriptions"]

    assert len(spell_ids) == 339
    assert set(zh_raw) == spell_ids
    assert set(en_raw) == spell_ids
    assert all(isinstance(text, str) and _has_cjk(text) for text in zh_raw.values())
    assert all(isinstance(text, str) and not _has_cjk(text) for text in en_raw.values())

    # en overlay is an exact English mirror of the canonical catalog composition.
    for spell_id, row in content["spells"].items():
        assert en_raw[spell_id] == _composed_description(row), spell_id

    zh_texts = spell_descriptions(zh_bundle)
    en_texts = spell_descriptions(en_bundle)
    assert len(zh_texts) == len(en_texts) == 339
    assert set(zh_texts) == spell_ids
    assert zh_texts != en_texts
    assert _has_cjk(zh_texts["fireball"])
    assert len(zh_texts["fireball"].split("\n\n")) >= 2
    assert "fiery explosion" in en_texts["fireball"]
    assert (
        "The damage increases by 1d6 for each spell slot level above 3."
        in en_texts["fireball"]
    )
    assert spell_description(zh_bundle, "fireball") == zh_texts["fireball"]

    validate_spell_descriptions(zh_bundle)
    validate_spell_descriptions(en_bundle)
    assert zh_bundle.manifest.content_version == "srd-5.2.1+r5"
    assert projection_revision(zh_bundle) != projection_revision(en_bundle)

    english = Dnd2024SpellCatalog.from_bundle(en_bundle)
    chinese = Dnd2024SpellCatalog.from_bundle(zh_bundle)
    assert english.spells == chinese.spells
    assert chinese.get("spell:fireball")["description"] == zh_texts["fireball"]
    assert english.get("spell:fireball")["description"] == en_texts["fireball"]


# ---- 2. feature summaries and missing labels --------------------------------


def test_feature_summaries_and_labels_cover_owner_scoped_catalog(
    en_bundle,
    zh_bundle,
) -> None:
    rows = _feature_rows()
    keys = {key for key, _owner, _summary in rows}
    assert len(rows) == len(keys) == 238

    zh = feature_summaries(zh_bundle)
    en = feature_summaries(en_bundle)
    assert set(zh) == set(en) == keys
    assert all(text.strip() and _has_cjk(text) for text in zh.values())
    assert en == {key: summary.strip() for key, _owner, summary in rows}
    assert all(not _has_cjk(text) for text in en.values())

    zh_labels = zh_bundle.get("class_feature_catalog", "srd_class_features")["labels"]
    en_labels = en_bundle.get("class_feature_catalog", "srd_class_features")["labels"]
    for feature_id in MISSING_FEATURE_LABEL_IDS:
        assert zh_labels.get(feature_id, "").strip()
        assert _has_cjk(zh_labels[feature_id])
        assert en_labels.get(feature_id, "").strip()
        assert not _has_cjk(en_labels[feature_id])

    # Shared ids stay distinct by owner.
    cleric_text = feature_summary(zh_bundle, "class:cleric", "potent_spellcasting")
    druid_text = feature_summary(zh_bundle, "class:druid", "potent_spellcasting")
    assert cleric_text and druid_text and cleric_text != druid_text
    assert cleric_text == zh["class:cleric:potent_spellcasting"]
    assert druid_text == zh["class:druid:potent_spellcasting"]

    # Resolver views expose the localized summary per owner.
    choice = Dnd2024ClassFeatureResolver(zh_bundle).catalog.features_by_key[
        ("class:cleric", "blessed_strikes")
    ].choice
    assert choice is not None
    cleric_character = {
        "build": {"class_levels": [{"class_ref": "class:cleric", "level": 10}]},
        "features": {"feature_choices": [{
            "owner": "class:cleric",
            "feature_id": "blessed_strikes",
            "choice_id": choice.id,
            "selected_refs": ["feature:potent_spellcasting"],
        }]},
    }
    zh_resolver = Dnd2024ClassFeatureResolver(zh_bundle)
    zh_view = next(
        view for view in zh_resolver.feature_views(cleric_character)
        if view.id == "potent_spellcasting"
    )
    assert zh_view.summary == cleric_text
    assert zh_view.name == zh_labels["potent_spellcasting"]

    en_resolver = Dnd2024ClassFeatureResolver(en_bundle)
    en_view = next(
        view for view in en_resolver.feature_views(cleric_character)
        if view.id == "potent_spellcasting"
    )
    assert en_view.summary == feature_summary(
        en_bundle, "class:cleric", "potent_spellcasting",
    )
    assert en_view.summary == en["class:cleric:potent_spellcasting"]

    druid_choice = Dnd2024ClassFeatureResolver(zh_bundle).catalog.features_by_key[
        ("class:druid", "elemental_fury")
    ].choice
    assert druid_choice is not None
    druid_character = {
        "build": {"class_levels": [{"class_ref": "class:druid", "level": 10}]},
        "features": {"feature_choices": [{
            "owner": "class:druid",
            "feature_id": "elemental_fury",
            "choice_id": druid_choice.id,
            "selected_refs": ["feature:potent_spellcasting"],
        }]},
    }
    druid_view = next(
        view for view in zh_resolver.feature_views(druid_character)
        if view.id == "potent_spellcasting"
    )
    assert druid_view.summary == druid_text

    monk_view = next(
        view for view in zh_resolver.feature_views(
            {"build": {"class_levels": [{"class_ref": "class:monk", "level": 1}]}},
        )
        if view.id == "martial_arts"
    )
    assert monk_view.summary == zh["class:monk:martial_arts"]
    assert _has_cjk(monk_view.summary)

    # Unknown keys and malformed tables fall back to the caller's default.
    assert feature_summary(
        zh_bundle, "class:wizard", "no_such_feature", "fallback",
    ) == "fallback"

    for malformed in (
        ["not", "a", "map"],
        {"class:monk:martial_arts": 7},
        {"class:monk:martial_arts": "   "},
        {"malformed-key": "text"},
    ):
        synthetic = _synthetic_bundle(
            zh_bundle,
            lambda entities, malformed=malformed: entities[
                "class_feature_catalog"
            ]["srd_class_features"].update({"summaries": malformed}),
        )
        summaries = feature_summaries(synthetic)
        assert "class:monk:martial_arts" not in summaries
        assert feature_summary(
            synthetic, "class:monk", "martial_arts", "fallback",
        ) == "fallback"


def test_builder_feature_option_summaries_are_localized(
    en_bundle,
    zh_bundle,
) -> None:
    zh_choices = Dnd2024CharacterBuilder(zh_bundle).choices(
        {"class_ref": "class:cleric", "locale": "zh-CN"},
    )
    option_group = next(
        item for item in zh_choices["feature_option_choices"]
        if item["feature_id"] == "divine_order"
    )
    assert option_group["options"]
    for option in option_group["options"]:
        option_id = option["value"].removeprefix("feature:")
        expected = feature_summary(zh_bundle, "class:cleric", option_id)
        assert option["summary"] == expected
        assert _has_cjk(option["summary"])

    en_choices = Dnd2024CharacterBuilder(en_bundle).choices(
        {"class_ref": "class:cleric", "locale": "en"},
    )
    en_group = next(
        item for item in en_choices["feature_option_choices"]
        if item["feature_id"] == "divine_order"
    )
    for option in en_group["options"]:
        option_id = option["value"].removeprefix("feature:")
        assert option["summary"] == feature_summary(
            en_bundle, "class:cleric", option_id,
        )
        assert not _has_cjk(option["summary"])


# ---- 3. persona suggestions --------------------------------------------------


def test_persona_suggestions_cover_four_backgrounds_in_both_locales(
    runtime: Dnd2024Runtime,
    en_bundle,
    zh_bundle,
) -> None:
    for locale, bundle, want_cjk in (
        ("en", en_bundle, False),
        ("zh-CN", zh_bundle, True),
    ):
        for background_id in BACKGROUND_IDS:
            rows = persona_suggestions(bundle, f"background:{background_id}")
            assert rows, (locale, background_id)
            assert {row["slot"] for row in rows} == set(SUGGESTION_SLOTS)
            assert all(
                row["source_ref"]
                == f"original:{background_id}:suggested-characteristics"
                for row in rows
            )
            for slot in SUGGESTION_SLOTS:
                texts = [row["text"] for row in rows if row["slot"] == slot]
                assert len(texts) >= 3, (locale, background_id, slot)
                for text in texts:
                    assert text.strip()
                    assert _has_cjk(text) is want_cjk, (locale, text)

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
            assert suggestions
            assert {row["slot"] for row in suggestions} == set(SUGGESTION_SLOTS)
            assert all(
                row["source_ref"]
                == f"original:{background_id}:suggested-characteristics"
                for row in suggestions
            )


# ---- 4. LOCALE_FIELDS and locale overlay injection ---------------------------


def test_locale_fields_carry_summaries_without_opening_promise(
    en_bundle,
    zh_bundle,
    tmp_path: Path,
) -> None:
    assert "summaries" in LOCALE_FIELDS
    assert "opening_promise" not in LOCALE_FIELDS
    for bundle in (en_bundle, zh_bundle):
        catalog = bundle.get("class_feature_catalog", "srd_class_features")
        assert len(catalog["summaries"]) == 238

    overlay_dir = tmp_path / "locales" / "zh-CN"
    overlay_dir.mkdir(parents=True)
    overlay_path = overlay_dir / "srd_class_features.json"

    def entities() -> dict[str, dict[str, dict[str, Any]]]:
        return {
            "class_feature_catalog": {
                "srd_class_features": {
                    "id": "srd_class_features",
                    "kind": "class_feature_catalog",
                    "labels": {},
                },
            },
        }

    overlay_path.write_text(json.dumps({
        "locale_schema_version": 1,
        "locale": "zh-CN",
        "target": {"kind": "class_feature_catalog", "id": "srd_class_features"},
        "fields": {"summaries": {"class:cleric:potent_spellcasting": "强力施法"}},
    }, ensure_ascii=False), encoding="utf-8")
    allowed = entities()
    RulesetBundleLoader._apply_locale(tmp_path, "zh-CN", allowed)
    assert allowed["class_feature_catalog"]["srd_class_features"]["summaries"] == {
        "class:cleric:potent_spellcasting": "强力施法",
    }

    overlay_path.write_text(json.dumps({
        "locale_schema_version": 1,
        "locale": "zh-CN",
        "target": {"kind": "class_feature_catalog", "id": "srd_class_features"},
        "fields": {"classes": {}},
    }), encoding="utf-8")
    forbidden = entities()
    with pytest.raises(RulesetBundleError, match="cannot override mechanics"):
        RulesetBundleLoader._apply_locale(tmp_path, "zh-CN", forbidden)


# ---- 5. preset boundary regression ------------------------------------------


def test_quick_presets_stay_unchanged(runtime: Dnd2024Runtime) -> None:
    expected_keys = {
        "ref",
        "id",
        "name",
        "summary",
        "automation_level",
        "source_ref",
        "difficulty",
        "fantasy_tags",
        "recommendation_reason",
        "draft",
    }
    for locale in ("en", "zh-CN"):
        choices = runtime.builder_choices(None, {"locale": locale})
        presets = choices["quick_presets"]
        assert len(presets) == 6
        assert len({preset["id"] for preset in presets}) == 6
        for preset in presets:
            assert set(preset) == expected_keys
            assert "preview" not in preset
            assert "fantasy_tag_labels" not in preset
        bundle = runtime.load_bundle(locale)
        assert len(bundle.list("quick_character_preset")) == 6

    for locale in ("en", "zh-CN"):
        presets_dir = ROOT / "locales" / locale / "presets" / "characters"
        files = sorted(presets_dir.glob("*.json"))
        assert len(files) == 6
        for path in files:
            fields = json.loads(path.read_text(encoding="utf-8"))["fields"]
            assert set(fields) == {"name", "summary", "recommendation_reason"}

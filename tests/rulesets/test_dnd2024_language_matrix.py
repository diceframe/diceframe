"""Language matrix: rule templates, bundle locale fallback and zh/en parity.

Covers CWB3a (spell descriptions, feature summaries, persona suggestions, rule
templates) and the CWB3b content families (feat summaries, subclass intros,
species trait texts, item names and descriptions).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from src.rules.loader import RuleBundleLoader
from src.rules.rule_system import RuleSystem
from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.character.item_descriptions import item_description
from src.rulesets.dnd2024.character.persona_suggestions import (
    SUGGESTION_SLOTS,
    persona_suggestions,
)
from src.rulesets.dnd2024.character.species_traits import species_trait_rows
from src.rulesets.dnd2024.features.feature_summaries import feature_summaries
from src.rulesets.dnd2024.progression.catalog import Dnd2024ProgressionCatalog
from src.rulesets.dnd2024.spells.descriptions import spell_descriptions

ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = ROOT / "templates" / "rules"
RULESETS_DIR = ROOT / "templates" / "rulesets"
BUNDLE_ROOT = RULESETS_DIR / "dnd2024_srd"
LOCALES = ("zh-CN", "en", "ja", "de", "ru")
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


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def test_rule_templates_share_mechanics_and_fall_back_to_english() -> None:
    loader = RuleBundleLoader()
    rules = {
        locale: loader.load_rule(RULES_DIR, "dnd2024_srd", locale)
        for locale in LOCALES
    }
    snapshots = {
        locale: RuleSystem(rules[locale]).mechanics_snapshot()
        for locale in LOCALES
    }
    assert len(set(json.dumps(snapshot, sort_keys=True) for snapshot in snapshots.values())) == 1

    zh = rules["zh-CN"]
    en = rules["en"]
    assert zh["active_locale"] == "zh-CN"
    assert en["active_locale"] == "en"
    assert _has_cjk(zh["rule_name"])
    assert not _has_cjk(en["rule_name"])

    for locale in ("ja", "de", "ru"):
        assert rules[locale]["active_locale"] == "en"
        assert rules[locale]["rule_name"] == en["rule_name"]
        assert not _has_cjk(rules[locale]["rule_name"])

    zh_difficulty = zh["difficulty_instructions"]
    en_difficulty = en["difficulty_instructions"]
    assert set(zh_difficulty) == set(en_difficulty) == {"easy", "standard", "hard"}
    assert all(_has_cjk(value) for value in zh_difficulty.values())
    assert all(not _has_cjk(value) for value in en_difficulty.values())

    zh_attributes = {item["key"]: item["name"] for item in zh["attributes"]}
    en_attributes = {item["key"]: item["name"] for item in en["attributes"]}
    assert zh_attributes["str"] == "力量"
    assert en_attributes["str"] == "Strength"
    assert zh_attributes != en_attributes


def test_bundle_locales_fall_back_to_english_for_unsupported_languages() -> None:
    loader = RulesetBundleLoader(RULESETS_DIR)
    assert loader.load("dnd2024_srd", "zh-CN").locale == "zh-CN"
    assert loader.load("dnd2024_srd", "en").locale == "en"
    for language in ("ja", "de", "ru"):
        assert loader.load("dnd2024_srd", language).locale == "en"


def _check_display_fields_no_cross_language_leak() -> None:
    loader = RulesetBundleLoader(RULESETS_DIR)
    en = loader.load("dnd2024_srd", "en")
    zh = loader.load("dnd2024_srd", "zh-CN")

    en_spells = spell_descriptions(en)
    zh_spells = spell_descriptions(zh)
    assert len(en_spells) == len(zh_spells) == 339
    assert all(not _has_cjk(text) for text in en_spells.values())
    assert all(_has_cjk(text) for text in zh_spells.values())

    en_summaries = feature_summaries(en)
    zh_summaries = feature_summaries(zh)
    assert len(en_summaries) == len(zh_summaries) == 238
    assert all(not _has_cjk(text) for text in en_summaries.values())
    assert all(_has_cjk(text) for text in zh_summaries.values())

    for background_id in BACKGROUND_IDS:
        en_rows = persona_suggestions(en, f"background:{background_id}")
        zh_rows = persona_suggestions(zh, f"background:{background_id}")
        assert en_rows and zh_rows
        assert all(not _has_cjk(row["text"]) for row in en_rows)
        assert all(_has_cjk(row["text"]) for row in zh_rows)

    for bundle, expect_cjk in ((en, False), (zh, True)):
        presets = bundle.list("quick_character_preset")
        assert len(presets) == 6
        for preset in presets:
            for field in ("name", "summary", "recommendation_reason"):
                value = str(preset.get(field) or "")
                assert value.strip()
                assert _has_cjk(value) is expect_cjk, (bundle.locale, preset["id"], field)

        feats = bundle.list("feat")
        assert len(feats) == 21
        for feat in feats:
            summary = str(feat.get("summary") or "")
            assert summary.strip(), (bundle.locale, feat["id"])
            assert _has_cjk(summary) is expect_cjk, (bundle.locale, feat["id"])

        catalog = Dnd2024ProgressionCatalog.from_bundle(bundle)
        assert len(catalog.subclass_summaries) == 12
        for subclass_id, summary in catalog.subclass_summaries.items():
            assert summary.strip(), (bundle.locale, subclass_id)
            assert _has_cjk(summary) is expect_cjk, (bundle.locale, subclass_id)

        trait_rows = 0
        for species in bundle.list("species"):
            for row in species_trait_rows(bundle, f"species:{species['id']}"):
                trait_rows += 1
                assert row["name"].strip() and row["description"].strip()
                assert _has_cjk(row["description"]) is expect_cjk, (
                    bundle.locale, species["id"], row["id"],
                )
        assert trait_rows == 33

        items = bundle.list("item")
        assert len(items) == 370
        for item in items:
            description = item_description(bundle, f"item:{item['id']}")
            assert description is not None, (bundle.locale, item["id"])
            assert _has_cjk(description) is expect_cjk, (bundle.locale, item["id"])
            name = str(item.get("name") or "")
            assert name.strip(), (bundle.locale, item["id"])
            if not expect_cjk:
                assert not _has_cjk(name), (bundle.locale, item["id"], name)


def test_bundle_display_fields_do_not_leak_across_languages() -> None:
    _check_display_fields_no_cross_language_leak()


def test_chinese_and_english_overlays_share_key_sets() -> None:
    spell_locales = {}
    for locale in ("zh-CN", "en"):
        fields = _read_json(
            BUNDLE_ROOT
            / "locales"
            / locale
            / "spell_catalogs"
            / "srd_spell_descriptions.json",
        )["fields"]
        spell_locales[locale] = fields["descriptions"]
    assert set(spell_locales["zh-CN"]) == set(spell_locales["en"])
    assert len(spell_locales["zh-CN"]) == 339
    assert all(_has_cjk(text) for text in spell_locales["zh-CN"].values())
    assert all(not _has_cjk(text) for text in spell_locales["en"].values())

    feature_fields = {}
    for locale in ("zh-CN", "en"):
        feature_fields[locale] = _read_json(
            BUNDLE_ROOT
            / "locales"
            / locale
            / "class_feature_catalogs"
            / "srd_class_features.json",
        )["fields"]
    zh_feature = feature_fields["zh-CN"]
    en_feature = feature_fields["en"]
    assert set(zh_feature["summaries"]) == set(en_feature["summaries"])
    assert len(zh_feature["summaries"]) == 238
    assert all(_has_cjk(text) for text in zh_feature["summaries"].values())
    assert all(not _has_cjk(text) for text in en_feature["summaries"].values())
    assert set(zh_feature["labels"]) == set(en_feature["labels"])
    for feature_id in MISSING_FEATURE_LABEL_IDS:
        assert _has_cjk(zh_feature["labels"][feature_id])
        assert not _has_cjk(en_feature["labels"][feature_id])

    for background_id in BACKGROUND_IDS:
        zh_bg = _read_json(
            BUNDLE_ROOT / "locales" / "zh-CN" / "backgrounds" / f"{background_id}.json",
        )["fields"]
        en_bg = _read_json(
            BUNDLE_ROOT / "locales" / "en" / "backgrounds" / f"{background_id}.json",
        )["fields"]
        assert set(zh_bg["persona_suggestions"]) == set(
            en_bg["persona_suggestions"],
        ) == set(SUGGESTION_SLOTS)
        for slot in SUGGESTION_SLOTS:
            zh_texts = zh_bg["persona_suggestions"][slot]
            en_texts = en_bg["persona_suggestions"][slot]
            assert len(zh_texts) >= 3 and len(en_texts) >= 3
            assert all(_has_cjk(text) for text in zh_texts)
            assert all(not _has_cjk(text) for text in en_texts)

    for path in sorted((BUNDLE_ROOT / "content" / "feats").glob("*.json")):
        feat_id = json.loads(path.read_text(encoding="utf-8"))["id"]
        zh_feat = _read_json(
            BUNDLE_ROOT / "locales" / "zh-CN" / "feats" / f"{feat_id}.json",
        )["fields"]
        en_feat = _read_json(
            BUNDLE_ROOT / "locales" / "en" / "feats" / f"{feat_id}.json",
        )["fields"]
        assert set(zh_feat) == set(en_feat), feat_id
        assert _has_cjk(str(zh_feat["summary"])) and not _has_cjk(str(en_feat["summary"]))

    subclasses = _read_json(
        BUNDLE_ROOT / "content" / "subclass_catalogs" / "srd_subclasses.json",
    )["subclasses"]
    subclass_ids = {row["id"] for row in subclasses.values()}
    zh_subs = _read_json(
        BUNDLE_ROOT / "locales" / "zh-CN" / "subclass_catalogs" / "srd_subclasses.json",
    )["fields"]["summaries"]
    en_subs = _read_json(
        BUNDLE_ROOT / "locales" / "en" / "subclass_catalogs" / "srd_subclasses.json",
    )["fields"]["summaries"]
    assert set(zh_subs) == set(en_subs) == subclass_ids
    assert all(_has_cjk(text) for text in zh_subs.values())
    assert all(not _has_cjk(text) for text in en_subs.values())

    for path in sorted((BUNDLE_ROOT / "content" / "species").glob("*.json")):
        species = json.loads(path.read_text(encoding="utf-8"))
        trait_ids = {row["id"] for row in species["traits"]}
        option_ids = {
            row["id"] for row in species.get("trait_rules") or []
        } - trait_ids
        allowed_ids = trait_ids | option_ids
        zh_species = _read_json(
            BUNDLE_ROOT / "locales" / "zh-CN" / "species" / f"{species['id']}.json",
        )["fields"]
        en_species = _read_json(
            BUNDLE_ROOT / "locales" / "en" / "species" / f"{species['id']}.json",
        )["fields"]
        assert set(zh_species["labels"]) == set(en_species["labels"])
        assert trait_ids <= set(zh_species["labels"]) <= allowed_ids
        assert set(zh_species["descriptions"]) == set(en_species["descriptions"])
        assert trait_ids <= set(zh_species["descriptions"]) <= allowed_ids
        assert all(_has_cjk(text) for text in zh_species["descriptions"].values())
        assert all(not _has_cjk(text) for text in en_species["descriptions"].values())

    item_files = sorted(
        path.stem for path in (BUNDLE_ROOT / "content" / "items").glob("*.json")
    )
    assert len(item_files) == 370
    for item_id in item_files:
        zh_item = _read_json(
            BUNDLE_ROOT / "locales" / "zh-CN" / "items" / f"{item_id}.json",
        )["fields"]
        en_item = _read_json(
            BUNDLE_ROOT / "locales" / "en" / "items" / f"{item_id}.json",
        )["fields"]
        assert set(zh_item) == set(en_item), item_id
        assert _has_cjk(str(zh_item["description"]))
        assert not _has_cjk(str(en_item["description"]))


def test_content_coverage_counts() -> None:
    loader = RulesetBundleLoader(RULESETS_DIR)
    bundle = loader.load("dnd2024_srd", "zh-CN")
    assert len(spell_descriptions(bundle)) == 339
    assert len(feature_summaries(bundle)) == 238

    labels = bundle.get("class_feature_catalog", "srd_class_features")["labels"]
    assert all(labels.get(feature_id, "").strip() for feature_id in MISSING_FEATURE_LABEL_IDS)

    for background_id in BACKGROUND_IDS:
        rows = persona_suggestions(bundle, f"background:{background_id}")
        for slot in SUGGESTION_SLOTS:
            assert len([row for row in rows if row["slot"] == slot]) >= 3

    for locale in ("zh-CN", "en"):
        bundle = loader.load("dnd2024_srd", locale)
        presets = bundle.list("quick_character_preset")
        assert len(presets) == 6
        for preset in presets:
            for field in ("name", "summary", "recommendation_reason"):
                assert str(preset.get(field) or "").strip()
        assert len([row for row in bundle.list("feat") if str(row.get("summary") or "").strip()]) == 21
        assert len(Dnd2024ProgressionCatalog.from_bundle(bundle).subclass_summaries) == 12
        trait_rows = [
            row
            for species in bundle.list("species")
            for row in species_trait_rows(bundle, f"species:{species['id']}")
        ]
        assert len(trait_rows) == 33
        items = bundle.list("item")
        assert len(items) == 370
        assert all(str(row.get("name") or "").strip() for row in items)
        assert all(item_description(bundle, f"item:{row['id']}") for row in items)

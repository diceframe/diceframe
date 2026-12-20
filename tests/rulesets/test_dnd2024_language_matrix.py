"""CWB3a language matrix: rule templates, bundle locale fallback and zh/en parity."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from src.rules.loader import RuleBundleLoader
from src.rules.rule_system import RuleSystem
from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.character.persona_suggestions import (
    SUGGESTION_SLOTS,
    persona_suggestions,
)
from src.rulesets.dnd2024.features.feature_summaries import feature_summaries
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
    assert set(zh_difficulty) == set(en_difficulty) == {"轻松", "标准", "硬核"}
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
    assert len(en_summaries) == len(zh_summaries) == 237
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
    assert len(zh_feature["summaries"]) == 237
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


def test_content_coverage_counts() -> None:
    loader = RulesetBundleLoader(RULESETS_DIR)
    bundle = loader.load("dnd2024_srd", "zh-CN")
    assert len(spell_descriptions(bundle)) == 339
    assert len(feature_summaries(bundle)) == 237

    labels = bundle.get("class_feature_catalog", "srd_class_features")["labels"]
    assert all(labels.get(feature_id, "").strip() for feature_id in MISSING_FEATURE_LABEL_IDS)

    for background_id in BACKGROUND_IDS:
        rows = persona_suggestions(bundle, f"background:{background_id}")
        for slot in SUGGESTION_SLOTS:
            assert len([row for row in rows if row["slot"] == slot]) >= 3

    for locale in ("zh-CN", "en"):
        presets = loader.load("dnd2024_srd", locale).list("quick_character_preset")
        assert len(presets) == 6
        for preset in presets:
            for field in ("name", "summary", "recommendation_reason"):
                assert str(preset.get(field) or "").strip()

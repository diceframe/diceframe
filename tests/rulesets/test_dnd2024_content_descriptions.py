"""CWB3b content descriptions: feat summaries, subclass intros, species traits and item prose.

Every display text here is authored in the locale overlays; these tests pin the
readers (``FeatDefinition.summary``, progression catalog subclass summaries,
``species_trait_rows``, ``item_description``) and the four projections that must
consume them: advancement/plan options, the sheet identity/equipment sections,
and the builder choices payload.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from src.rulesets.dnd2024.character.authoring.contracts import RequirementKind
from src.rulesets.dnd2024.character.authoring.plan import advancement_requirements
from src.rulesets.dnd2024.character.authoring.sheet import (
    projection_revision,
    project_sheet,
)
from src.rulesets.dnd2024.character.builder import Dnd2024CharacterBuilder
from src.rulesets.dnd2024.character.item_descriptions import item_description
from src.rulesets.dnd2024.character.species_traits import species_trait_rows
from src.rulesets.dnd2024.features.feat_models import (
    FeatDefinitionError,
    load_feat_definitions,
    parse_feat,
)
from src.rulesets.dnd2024.progression.advancement import Dnd2024AdvancementEngine
from src.rulesets.dnd2024.progression.catalog import (
    Dnd2024ProgressionCatalog,
    ProgressionCatalogError,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

ROOT = Path(__file__).resolve().parents[2]
BUNDLE_ROOT = ROOT / "templates" / "rulesets" / "dnd2024_srd"
CJK_RE = re.compile(r"[\u4e00-\u9fff]")

# Feats that had no summary before CWB3b (13 of 21).
PREVIOUSLY_MISSING_FEAT_SUMMARIES = (
    "ability_score_improvement",
    "archery",
    "boon_of_combat_prowess",
    "boon_of_dimensional_travel",
    "boon_of_fate",
    "boon_of_irresistible_offense",
    "boon_of_spell_recall",
    "boon_of_the_night_spirit",
    "boon_of_truesight",
    "defense",
    "grappler",
    "great_weapon_fighting",
    "two_weapon_fighting",
)

# The seven tool items that had no overlay at all; zh names follow the 2024 PHB terms.
MISSING_ITEM_NAMES = {
    "dice": ("骰子", "Dice"),
    "disguise_kit": ("易容工具", "Disguise Kit"),
    "dragonchess": ("龙棋", "Dragonchess"),
    "navigators_tools": ("领航工具", "Navigator's Tools"),
    "playing_cards": ("纸牌", "Playing Cards"),
    "poisoners_kit": ("毒药工具", "Poisoner's Kit"),
    "three_dragon_ante": ("三龙牌", "Three-Dragon Ante"),
}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def en_bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("en")


@pytest.fixture(scope="module")
def zh_bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("zh-CN")


def _has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text))


def _species_option_label_ids(entity: dict[str, Any]) -> set[str]:
    """Trait-rule ids that name a chosen option (e.g. ``giant_ancestry_cloud``).

    Goliath's Giant Ancestry options carry their own localized labels in the
    species overlay; they are not entries in ``traits`` and never get a row
    from ``species_trait_rows``.
    """

    trait_ids = {str(row["id"]) for row in entity.get("traits") or []}
    return {
        str(row["id"])
        for row in entity.get("trait_rules") or []
        if str(row["id"]) not in trait_ids
    }


def _synthetic_bundle(bundle: Any, mutate) -> Any:
    entities = {
        kind: {
            entity_id: copy.deepcopy(entity)
            for entity_id, entity in rows.items()
        }
        for kind, rows in bundle.entities.items()
    }
    mutate(entities)
    return replace(bundle, entities=entities)


def _quick_canonical(runtime: Dnd2024Runtime, locale: str) -> dict[str, Any]:
    choices = runtime.builder_choices(None, {"locale": locale})
    preset = next(
        item for item in choices["quick_presets"]
        if item["id"] == "stalwart_guardian"
    )
    draft = {**preset["draft"], "locale": locale, "name": "Descriptions Tester"}
    return runtime.finalize_character(None, draft)["ruleset_character"]


def _ability_choice(character: dict[str, Any], requirement: dict[str, Any]) -> dict[str, int]:
    total = int(requirement.get("total", 1) or 1)
    maximum = int(requirement.get("maximum_score", 20) or 20)
    abilities = character.get("abilities") or {}
    for ability in ("con", "wis", "str", "dex", "int", "cha"):
        if int(abilities.get(ability, 0) or 0) + total <= maximum:
            return {ability: total}
    raise AssertionError("no ability score has room for this increase")


def _advance_to(
    engine: Dnd2024AdvancementEngine, character: dict[str, Any], target: int,
) -> dict[str, Any]:
    """Answer each level's requirements so a fighter reaches ``target`` cleanly."""

    while int(character["build"]["level"]) < target:
        requirements = engine.preview_next_level(character)["requirements"]
        choices: dict[str, Any] = {}
        for requirement in requirements:
            requirement_id = requirement["id"]
            if requirement_id == "subclass_ref":
                choices["subclass_ref"] = "subclass:champion"
            elif requirement.get("kind") == "feature_choice":
                choices.setdefault("feature_choices", []).append({
                    "owner": requirement["owner"],
                    "feature_id": requirement["feature_id"],
                    "choice_id": requirement["choice_id"],
                    "selected_refs": [
                        option["value"] for option in requirement["options"]
                        if option["available"]
                    ][: int(requirement.get("count", 1) or 1)],
                })
            elif requirement_id in ("feat_ref", "epic_boon_ref"):
                choices[requirement_id] = requirement["options"][0]["value"]
            elif requirement_id == "ability_score_increases":
                choices[requirement_id] = _ability_choice(character, requirement)
        character = engine.apply_next_level(character, choices)
    return character


# ---- 1. feats -----------------------------------------------------------------


def test_feat_summaries_cover_all_feats_and_feed_options(
    runtime: Dnd2024Runtime,
    en_bundle,
    zh_bundle,
) -> None:
    for locale, bundle, want_cjk in (
        ("en", en_bundle, False),
        ("zh-CN", zh_bundle, True),
    ):
        feats = {row["id"]: row for row in bundle.list("feat")}
        assert len(feats) == 21
        for feat_id, entity in feats.items():
            summary = str(entity.get("summary") or "")
            assert summary.strip(), (locale, feat_id)
            assert _has_cjk(summary) is want_cjk, (locale, feat_id)
        for feat_id in PREVIOUSLY_MISSING_FEAT_SUMMARIES:
            assert str(feats[feat_id]["summary"]).strip(), (locale, feat_id)
        definitions = load_feat_definitions(bundle)
        for feat_id, definition in definitions.items():
            assert definition.summary == str(feats[feat_id]["summary"]).strip()

    raw = copy.deepcopy(next(iter(en_bundle.list("feat"))))
    raw["summary"] = 123
    with pytest.raises(FeatDefinitionError):
        parse_feat(raw)
    raw.pop("summary")
    assert parse_feat(raw).summary == ""
    raw["summary"] = "  A trimmed summary.  "
    assert parse_feat(raw).summary == "A trimmed summary."

    for locale, bundle, want_cjk in (
        ("en", en_bundle, False),
        ("zh-CN", zh_bundle, True),
    ):
        feats = {row["id"]: row for row in bundle.list("feat")}
        engine = Dnd2024AdvancementEngine(bundle)

        level_three = _advance_to(engine, _quick_canonical(runtime, locale), 3)
        mapped = advancement_requirements(
            engine.preview_next_level(level_three)["requirements"], bundle,
        )
        feat_requirement = next(req for req in mapped if req.id == "feat_ref")
        assert feat_requirement.options
        for option in feat_requirement.options:
            feat_id = option.ref.removeprefix("feat:")
            assert option.description == str(feats[feat_id]["summary"]).strip()
        ability_option = next(
            option for option in feat_requirement.options
            if option.ref == "feat:ability_score_improvement"
        )
        assert _has_cjk(ability_option.description or "") is want_cjk

        level_six = _advance_to(engine, level_three, 6)
        fighting_requirement = next(
            req
            for req in advancement_requirements(
                engine.preview_next_level(level_six)["requirements"], bundle,
            )
            if req.kind is RequirementKind.FEATURE_OPTION
        )
        assert {
            option.ref for option in fighting_requirement.options
        } == {
            "feat:archery",
            "feat:defense",
            "feat:great_weapon_fighting",
            "feat:two_weapon_fighting",
        }
        for option in fighting_requirement.options:
            feat_id = option.ref.removeprefix("feat:")
            assert option.description == str(feats[feat_id]["summary"]).strip()
            assert _has_cjk(option.description or "") is want_cjk

        level_eighteen = _advance_to(engine, level_six, 18)
        epic_requirement = next(
            req
            for req in advancement_requirements(
                engine.preview_next_level(level_eighteen)["requirements"], bundle,
            )
            if req.id == "epic_boon_ref"
        )
        assert len(epic_requirement.options) == 7
        for option in epic_requirement.options:
            feat_id = option.ref.removeprefix("feat:")
            assert option.description == str(feats[feat_id]["summary"]).strip()
            assert _has_cjk(option.description or "") is want_cjk

    zh_choices = Dnd2024CharacterBuilder(zh_bundle).choices({
        "species_ref": "species:human",
        "background_ref": "background:sage",
        "locale": "zh-CN",
    })
    assert zh_choices["feat_choices"]
    for feat_choice in zh_choices["feat_choices"]:
        feat_id = feat_choice["feat_ref"].removeprefix("feat:")
        entity = zh_bundle.get("feat", feat_id)
        assert feat_choice["summary"] == str(entity["summary"]).strip()
        assert _has_cjk(feat_choice["summary"])


# ---- 2. subclasses --------------------------------------------------------------


def test_subclass_summaries_cover_catalog_and_feed_advancement_and_sheet(
    runtime: Dnd2024Runtime,
    en_bundle,
    zh_bundle,
) -> None:
    payload = json.loads(
        (BUNDLE_ROOT / "content" / "subclass_catalogs" / "srd_subclasses.json")
        .read_text(encoding="utf-8"),
    )
    subclass_ids = sorted(row["id"] for row in payload["subclasses"].values())
    assert len(subclass_ids) == 12

    for locale, bundle, want_cjk in (
        ("en", en_bundle, False),
        ("zh-CN", zh_bundle, True),
    ):
        catalog = Dnd2024ProgressionCatalog.from_bundle(bundle)
        assert sorted(catalog.subclass_summaries) == subclass_ids
        overlay = bundle.get("subclass_catalog", "srd_subclasses")["summaries"]
        assert set(overlay) == set(subclass_ids)
        for subclass_id in subclass_ids:
            summary = catalog.subclass_summary(subclass_id)
            assert summary.strip(), (locale, subclass_id)
            assert _has_cjk(summary) is want_cjk, (locale, subclass_id)
            assert summary == str(overlay[subclass_id]).strip()
        assert catalog.subclass_summary("not_a_subclass", "fallback") == "fallback"

    with pytest.raises(ProgressionCatalogError, match="must be an object"):
        Dnd2024ProgressionCatalog.from_bundle(_synthetic_bundle(
            zh_bundle,
            lambda entities: entities["subclass_catalog"]["srd_subclasses"]
            .__setitem__("summaries", ["evoker"]),
        ))
    with pytest.raises(ProgressionCatalogError, match="unknown subclass"):
        Dnd2024ProgressionCatalog.from_bundle(_synthetic_bundle(
            zh_bundle,
            lambda entities: entities["subclass_catalog"]["srd_subclasses"]
            .__setitem__("summaries", {"not_a_subclass": "x"}),
        ))
    with pytest.raises(ProgressionCatalogError, match="non-empty string"):
        Dnd2024ProgressionCatalog.from_bundle(_synthetic_bundle(
            zh_bundle,
            lambda entities: entities["subclass_catalog"]["srd_subclasses"]
            .__setitem__("summaries", {"evoker": "  "}),
        ))
    without_summaries = _synthetic_bundle(
        zh_bundle,
        lambda entities: entities["subclass_catalog"]["srd_subclasses"]
        .pop("summaries"),
    )
    assert Dnd2024ProgressionCatalog.from_bundle(without_summaries).subclass_summaries == {}

    for locale, bundle, want_cjk in (
        ("en", en_bundle, False),
        ("zh-CN", zh_bundle, True),
    ):
        overlay = bundle.get("subclass_catalog", "srd_subclasses")["summaries"]
        labels = bundle.get("subclass_catalog", "srd_subclasses")["labels"]
        engine = Dnd2024AdvancementEngine(bundle)

        level_two = _advance_to(engine, _quick_canonical(runtime, locale), 2)
        subclass_requirement = next(
            req
            for req in advancement_requirements(
                engine.preview_next_level(level_two)["requirements"], bundle,
            )
            if req.id == "subclass_ref"
        )
        assert [option.ref for option in subclass_requirement.options] == [
            "subclass:champion",
        ]
        assert subclass_requirement.options[0].description == overlay["champion"]

        level_three = _advance_to(engine, level_two, 3)
        imported = copy.deepcopy(level_three)
        imported.setdefault("features", {}).pop("subclass_ref", None)
        missing = engine.missing_choices(imported)
        missing_subclass = next(row for row in missing if row["id"] == "subclass_ref")
        assert missing_subclass["options"][0]["description"] == overlay["champion"]

        sheet = project_sheet(level_three, bundle)
        identity = next(section for section in sheet.sections if section.id == "identity")
        entry = next(
            row for row in identity.entries if row.id == "identity:subclass"
        )
        assert entry.value == labels["champion"]
        assert entry.detail == overlay["champion"]
        assert _has_cjk(entry.detail or "") is want_cjk


# ---- 3. species traits ----------------------------------------------------------


def test_species_trait_texts_cover_every_trait_and_feed_builder(
    en_bundle,
    zh_bundle,
) -> None:
    species_payloads: dict[str, dict[str, Any]] = {}
    for path in sorted((BUNDLE_ROOT / "content" / "species").glob("*.json")):
        entity = json.loads(path.read_text(encoding="utf-8"))
        species_payloads[entity["id"]] = entity
    assert len(species_payloads) == 9

    for locale, bundle, want_cjk in (
        ("en", en_bundle, False),
        ("zh-CN", zh_bundle, True),
    ):
        total = 0
        shared: dict[str, set[tuple[str, str]]] = {}
        for species_id, entity in species_payloads.items():
            trait_ids = [row["id"] for row in entity["traits"]]
            allowed_ids = set(trait_ids) | _species_option_label_ids(entity)
            merged = bundle.get("species", species_id)
            assert set(trait_ids) <= set(merged["labels"]) <= allowed_ids
            assert set(merged["descriptions"]) == set(trait_ids)
            rows = species_trait_rows(bundle, f"species:{species_id}")
            assert [row["id"] for row in rows] == trait_ids
            assert species_trait_rows(bundle, species_id) == rows
            total += len(rows)
            for row in rows:
                assert set(row) == {
                    "id", "name", "description", "source_ref", "automation_level",
                }
                assert row["name"].strip() and row["description"].strip()
                assert _has_cjk(row["name"]) is want_cjk, (locale, species_id, row["id"])
                assert _has_cjk(row["description"]) is want_cjk, (
                    locale, species_id, row["id"],
                )
                assert row["name"] == merged["labels"][row["id"]]
                assert row["description"] == merged["descriptions"][row["id"]]
                if row["id"] in ("darkvision_60", "darkvision_120"):
                    shared.setdefault(row["id"], set()).add(
                        (row["name"], row["description"]),
                    )
        assert total == 33
        assert len(shared["darkvision_60"]) == 1
        assert len(shared["darkvision_120"]) == 1

    assert species_trait_rows(zh_bundle, "species:not_a_species") == []
    assert species_trait_rows(zh_bundle, "") == []
    broken_traits = _synthetic_bundle(
        zh_bundle,
        lambda entities: entities["species"]["human"].update({"traits": "bad"}),
    )
    assert species_trait_rows(broken_traits, "species:human") == []
    broken_overlays = _synthetic_bundle(
        zh_bundle,
        lambda entities: entities["species"]["human"].update({
            "labels": [], "descriptions": 5,
        }),
    )
    fallback_rows = species_trait_rows(broken_overlays, "species:human")
    assert [row["id"] for row in fallback_rows] == [
        "resourceful", "skillful", "versatile",
    ]
    assert [row["name"] for row in fallback_rows] == [
        "Resourceful", "Skillful", "Versatile",
    ]
    assert all(row["description"] == "" for row in fallback_rows)

    for locale, bundle, want_cjk in (
        ("en", en_bundle, False),
        ("zh-CN", zh_bundle, True),
    ):
        choices = Dnd2024CharacterBuilder(bundle).choices({
            "species_ref": "species:dragonborn",
            "locale": locale,
        })
        rows = {row["id"]: row for row in choices["species"]}
        assert len(rows) == 9
        for species_id, row in rows.items():
            assert row["traits"] == species_trait_rows(bundle, f"species:{species_id}")
        dragonborn = rows["dragonborn"]["traits"]
        assert dragonborn[0]["name"] == ("龙族血统" if want_cjk else "Draconic Ancestry")
        assert _has_cjk(dragonborn[0]["description"]) is want_cjk


# ---- 4. item names and descriptions ----------------------------------------------


def test_item_names_and_descriptions_cover_all_items_and_reach_sheet_and_builder(
    runtime: Dnd2024Runtime,
    en_bundle,
    zh_bundle,
) -> None:
    item_ids = sorted(
        path.stem for path in (BUNDLE_ROOT / "content" / "items").glob("*.json")
    )
    assert len(item_ids) == 358
    for locale in ("zh-CN", "en"):
        overlay_dir = BUNDLE_ROOT / "locales" / locale / "items"
        assert sorted(path.stem for path in overlay_dir.glob("*.json")) == item_ids

    for locale, bundle, want_cjk in (
        ("en", en_bundle, False),
        ("zh-CN", zh_bundle, True),
    ):
        for item_id in item_ids:
            entity = bundle.get("item", item_id)
            name = str(entity.get("name") or "")
            description = str(entity.get("description") or "")
            assert name.strip(), (locale, item_id)
            assert description.strip(), (locale, item_id)
            # Enchantment layers keep the shared "{base} +N" display name.
            if want_cjk:
                assert _has_cjk(name) or "{base}" in name, (locale, item_id, name)
            else:
                assert not _has_cjk(name), (locale, item_id, name)
            assert _has_cjk(description) is want_cjk, (locale, item_id)
        for item_id, names in MISSING_ITEM_NAMES.items():
            assert bundle.get("item", item_id)["name"] == names[0 if want_cjk else 1]

    item = zh_bundle.get("item", "chain_mail")
    assert item_description(zh_bundle, "item:chain_mail") == item["description"]
    assert item_description(zh_bundle, "chain_mail") == item["description"]
    assert item_description(zh_bundle, "item:chain_mail@inst-1") == item["description"]
    assert item_description(zh_bundle, "item:not_an_item") is None
    assert item_description(zh_bundle, "weapon:chain_mail") is None
    assert item_description(zh_bundle, "") is None
    assert item_description(zh_bundle, None) is None
    blank_description = _synthetic_bundle(
        zh_bundle,
        lambda entities: entities["item"]["chain_mail"].update({"description": "   "}),
    )
    assert item_description(blank_description, "item:chain_mail") is None

    for item_id in ("armor_plus_1", "weapon_plus_1", "armor_of_fire_resistance"):
        for bundle in (zh_bundle, en_bundle):
            description = item_description(bundle, f"item:{item_id}")
            assert description and "{base}" not in description

    for locale, bundle, want_cjk in (
        ("en", en_bundle, False),
        ("zh-CN", zh_bundle, True),
    ):
        sheet = project_sheet(_quick_canonical(runtime, locale), bundle)
        equipment = next(
            section for section in sheet.sections if section.id == "equipment"
        )
        assert equipment.entries
        item_entries = [
            entry for entry in equipment.entries
            if entry.id != "equipment:carrying"
        ]
        assert item_entries
        for entry in item_entries:
            item_id = entry.id.removeprefix("equipment:")
            expected = item_description(bundle, f"item:{item_id}")
            assert expected is not None, (locale, item_id)
            assert entry.detail == expected
            assert _has_cjk(entry.detail or "") is want_cjk, (locale, item_id)

        choices = Dnd2024CharacterBuilder(bundle).choices({
            "class_ref": "class:fighter",
            "species_ref": "species:human",
            "background_ref": "background:soldier",
            "locale": locale,
        })
        packages = list(choices["equipment_packages"]) + list(
            choices["background_equipment_packages"],
        )
        assert packages
        for package in packages:
            for row in package["items"]:
                expected = item_description(bundle, row["ref"])
                assert expected is not None, (locale, package["id"], row["ref"])
                assert row["description"] == expected
                assert _has_cjk(row["description"]) is want_cjk

    assert en_bundle.manifest.content_version == "srd-5.2.1+r5"
    assert zh_bundle.manifest.content_version == "srd-5.2.1+r5"
    assert projection_revision(en_bundle) != projection_revision(zh_bundle)


# ---- 5. coverage guard ------------------------------------------------------------


def test_content_coverage_guard_is_data_driven() -> None:
    for path in (BUNDLE_ROOT / "content" / "feats").glob("*.json"):
        feat_id = json.loads(path.read_text(encoding="utf-8"))["id"]
        for locale in ("zh-CN", "en"):
            overlay = json.loads(
                (BUNDLE_ROOT / "locales" / locale / "feats" / f"{feat_id}.json")
                .read_text(encoding="utf-8"),
            )
            assert str(overlay["fields"].get("summary") or "").strip(), (locale, feat_id)

    subclasses = json.loads(
        (BUNDLE_ROOT / "content" / "subclass_catalogs" / "srd_subclasses.json")
        .read_text(encoding="utf-8"),
    )["subclasses"]
    subclass_ids = {row["id"] for row in subclasses.values()}
    for locale in ("zh-CN", "en"):
        fields = json.loads(
            (BUNDLE_ROOT / "locales" / locale / "subclass_catalogs" / "srd_subclasses.json")
            .read_text(encoding="utf-8"),
        )["fields"]
        assert set(fields["summaries"]) == subclass_ids
        assert all(str(value).strip() for value in fields["summaries"].values())

    trait_count = 0
    for path in (BUNDLE_ROOT / "content" / "species").glob("*.json"):
        entity = json.loads(path.read_text(encoding="utf-8"))
        trait_ids = {row["id"] for row in entity["traits"]}
        allowed_ids = trait_ids | _species_option_label_ids(entity)
        trait_count += len(entity["traits"])
        for locale in ("zh-CN", "en"):
            fields = json.loads(
                (BUNDLE_ROOT / "locales" / locale / "species" / f"{entity['id']}.json")
                .read_text(encoding="utf-8"),
            )["fields"]
            assert trait_ids <= set(fields["labels"]) <= allowed_ids
            assert trait_ids <= set(fields["descriptions"]) <= allowed_ids
            assert all(str(value).strip() for value in fields["labels"].values())
            assert all(str(value).strip() for value in fields["descriptions"].values())
    assert trait_count == 33

    for path in (BUNDLE_ROOT / "content" / "items").glob("*.json"):
        item_id = json.loads(path.read_text(encoding="utf-8"))["id"]
        for locale in ("zh-CN", "en"):
            overlay_path = (
                BUNDLE_ROOT / "locales" / locale / "items" / f"{item_id}.json"
            )
            assert overlay_path.is_file(), overlay_path
            overlay = json.loads(overlay_path.read_text(encoding="utf-8"))
            assert overlay["locale_schema_version"] == 1
            assert overlay["locale"] == locale
            assert overlay["target"] == {"kind": "item", "id": item_id}
            assert str(overlay["fields"].get("name") or "").strip()
            assert str(overlay["fields"].get("description") or "").strip()

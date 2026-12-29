"""Species trait inventory and honesty contract (SPECIES-TRAITS S0).

Baseline calibration only: no new mechanics live here.  The test pins the
SRD 5.2.1 species inventory (9 species / 33 trait rows / 29 unique ids), the
bilingual trait label and description coverage, and the exact set of trait
rows allowed to claim ``deterministic``.

Each ``deterministic`` row must have a live mechanism today.  Human
``resourceful`` is deterministic since S2-HI, which landed Heroic Inspiration's
complete consume/reroll/transfer path; S5 adds Dragonborn Draconic Ancestry /
Breath Weapon and Halfling Luck.  Later slices extend
``IMPLEMENTED_DETERMINISTIC_TRAITS`` as they land; the inventory and text
coverage change only with the SRD bundle.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
BUNDLE_ROOT = ROOT / "templates" / "rulesets" / "dnd2024_srd"
SPECIES_DIR = BUNDLE_ROOT / "content" / "species"
LOCALES_DIR = BUNDLE_ROOT / "locales"
COVERAGE_DOC = ROOT / "docs" / "rulesets" / "dnd2024" / "AUTOMATION_COVERAGE.md"

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
AUTOMATION_LEVELS = ("reference", "guided", "deterministic")
LEVEL_RANK = {level: index for index, level in enumerate(AUTOMATION_LEVELS)}

#: Full species -> ordered trait inventory from SRD 5.2.1 p84-86.
SPECIES_TRAITS: dict[str, tuple[str, ...]] = {
    "dragonborn": (
        "draconic_ancestry",
        "breath_weapon",
        "damage_resistance",
        "darkvision_60",
        "draconic_flight",
    ),
    "dwarf": (
        "darkvision_120",
        "dwarven_resilience",
        "dwarven_toughness",
        "stonecunning",
    ),
    "elf": (
        "darkvision_60",
        "elven_lineage",
        "fey_ancestry",
        "keen_senses",
        "trance",
    ),
    "gnome": (
        "darkvision_60",
        "gnomish_cunning",
        "gnomish_lineage",
    ),
    "goliath": (
        "giant_ancestry",
        "large_form",
        "powerful_build",
    ),
    "halfling": (
        "brave",
        "halfling_nimbleness",
        "luck",
        "naturally_stealthy",
    ),
    "human": (
        "resourceful",
        "skillful",
        "versatile",
    ),
    "orc": (
        "adrenaline_rush",
        "darkvision_120",
        "relentless_endurance",
    ),
    "tiefling": (
        "darkvision_60",
        "fiendish_legacy",
        "otherworldly_presence",
    ),
}

EXPECTED_ROW_COUNT = 33
EXPECTED_UNIQUE_TRAIT_COUNT = 29

#: Trait rows that have a live, tested mechanism today.  Every content row
#: marked ``deterministic`` must be in this set, and every set member must
#: still be backed by the declaration field checked below.
IMPLEMENTED_DETERMINISTIC_TRAITS: frozenset[tuple[str, str]] = frozenset({
    ("dragonborn", "draconic_ancestry"),
    ("dragonborn", "breath_weapon"),
    ("dragonborn", "damage_resistance"),
    ("dragonborn", "darkvision_60"),
    ("dragonborn", "draconic_flight"),
    ("dwarf", "darkvision_120"),
    ("dwarf", "dwarven_resilience"),
    ("dwarf", "dwarven_toughness"),
    ("dwarf", "stonecunning"),
    ("elf", "darkvision_60"),
    ("elf", "elven_lineage"),
    ("elf", "fey_ancestry"),
    ("elf", "keen_senses"),
    ("elf", "trance"),
    ("gnome", "darkvision_60"),
    ("gnome", "gnomish_cunning"),
    ("gnome", "gnomish_lineage"),
    ("goliath", "giant_ancestry"),
    ("goliath", "large_form"),
    ("goliath", "powerful_build"),
    ("halfling", "brave"),
    ("halfling", "halfling_nimbleness"),
    ("halfling", "luck"),
    ("halfling", "naturally_stealthy"),
    ("human", "resourceful"),
    ("human", "skillful"),
    ("human", "versatile"),
    ("orc", "adrenaline_rush"),
    ("orc", "darkvision_120"),
    ("orc", "relentless_endurance"),
    ("tiefling", "darkvision_60"),
    ("tiefling", "fiendish_legacy"),
    ("tiefling", "otherworldly_presence"),
})


#: Traits whose live mechanism is a ``trait_rules`` declaration of this kind.
#: A tuple lists every declared kind the trait needs to be fully backed.
TRAIT_RULE_MECHANISMS: dict[str, str | tuple[str, ...]] = {
    "damage_resistance": "damage_resistance",
    "dwarven_resilience": "damage_resistance",
    "elven_lineage": "spell_grant",
    "fey_ancestry": "save_advantage",
    "fiendish_legacy": ("damage_resistance", "spell_grant"),
    "gnomish_cunning": "save_advantage",
    "brave": "save_advantage",
    "adrenaline_rush": "dash",
    "relentless_endurance": "drop_to_one_hp",
    "draconic_flight": "grant_flight",
    "large_form": "large_form",
    "giant_ancestry": "teleport",
    "powerful_build": "carrying_capacity",
    "resourceful": "grant_heroic_inspiration",
    "otherworldly_presence": "spell_grant",
    "breath_weapon": "breath_weapon",
    "luck": "reroll_natural_one",
    "trance": ("rest_duration", "rest_awareness", "magic_sleep_immunity"),
    "stonecunning": "tremorsense",
    "halfling_nimbleness": "creature_space_passage",
    "naturally_stealthy": "creature_obscurement",
    "gnomish_lineage": ("spell_grant", "clockwork_device"),
}


def _load_species() -> dict[str, dict[str, Any]]:
    payloads: dict[str, dict[str, Any]] = {}
    for path in sorted(SPECIES_DIR.glob("*.json")):
        entity = json.loads(path.read_text(encoding="utf-8"))
        payloads[entity["id"]] = entity
    return payloads


def _has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text))


def _has_existing_mechanism(species: dict[str, Any], trait_id: str) -> bool:
    """Whether an already-shipped species field executes this trait today."""

    if trait_id == "darkvision_60":
        senses = species.get("senses")
        return isinstance(senses, dict) and senses.get("darkvision") == 60
    if trait_id == "darkvision_120":
        senses = species.get("senses")
        return isinstance(senses, dict) and senses.get("darkvision") == 120
    if trait_id == "dwarven_toughness":
        return species.get("hp_per_level_bonus") == 1
    if trait_id in ("keen_senses", "skillful"):
        choice = species.get("skill_choice")
        return (
            isinstance(choice, dict)
            and choice.get("count") == 1
            and bool(choice.get("allowed_refs"))
        )
    if trait_id == "versatile":
        choice = species.get("feat_choice")
        return (
            isinstance(choice, dict)
            and choice.get("count") == 1
            and choice.get("category") == "origin"
        )
    if trait_id == "draconic_ancestry":
        rules = species.get("trait_rules")
        if not isinstance(rules, list):
            return False
        covered: dict[str, set[str]] = {}
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            when = rule.get("when_choice")
            if (
                not isinstance(when, dict)
                or when.get("choice_id") != "draconic_ancestry"
                or not when.get("option_id")
            ):
                continue
            covered.setdefault(str(when["option_id"]), set()).update(
                str(effect.get("kind") or "")
                for effect in rule.get("effects") or []
                if isinstance(effect, dict)
            )
        options = next(
            (
                [str(option) for option in spec.get("option_ids") or []]
                for spec in species.get("choice_specs") or []
                if isinstance(spec, dict) and spec.get("id") == "draconic_ancestry"
            ),
            [],
        )
        return bool(options) and all(
            {"damage_resistance", "breath_weapon"} <= covered.get(option, set())
            for option in options
        )
    rule_kinds = TRAIT_RULE_MECHANISMS.get(trait_id)
    if rule_kinds is not None:
        wanted = (rule_kinds,) if isinstance(rule_kinds, str) else rule_kinds
        rules = species.get("trait_rules")
        if not isinstance(rules, list):
            return False
        declared = {
            str(effect.get("kind"))
            for rule in rules
            if isinstance(rule, dict) and rule.get("trait_id") == trait_id
            for effect in rule.get("effects") or []
            if isinstance(effect, dict)
        }
        return set(wanted).issubset(declared)
    return False


def _coverage_row(name: str) -> tuple[int, int, int, int]:
    rows = [
        line for line in COVERAGE_DOC.read_text(encoding="utf-8").splitlines()
        if line.startswith(f"| {name} |")
    ]
    assert len(rows) == 1, name
    cells = [cell.strip() for cell in rows[0].strip("|").split("|")]
    assert len(cells) == 5 and cells[0] == name, (name, cells)
    return tuple(int(cell) for cell in cells[1:])


def test_species_inventory_is_nine_species_with_33_rows_and_29_unique_ids() -> None:
    species_payloads = _load_species()
    assert sorted(species_payloads) == sorted(SPECIES_TRAITS)
    assert len(species_payloads) == 9

    total_rows = 0
    occurrences: Counter[str] = Counter()
    for species_id, expected_traits in SPECIES_TRAITS.items():
        entity = species_payloads[species_id]
        traits = entity["traits"]
        assert [row["id"] for row in traits] == list(expected_traits), species_id
        for row in traits:
            assert set(row) == {"id", "source_ref", "automation_level"}, (
                species_id, row["id"],
            )
            assert str(row.get("source_ref") or "").strip()
            assert row["automation_level"] in AUTOMATION_LEVELS
        total_rows += len(traits)
        occurrences.update(row["id"] for row in traits)

    assert total_rows == EXPECTED_ROW_COUNT
    assert len(occurrences) == EXPECTED_UNIQUE_TRAIT_COUNT
    assert {
        trait_id: count for trait_id, count in occurrences.items() if count > 1
    } == {"darkvision_60": 4, "darkvision_120": 2}


def test_species_trait_texts_cover_every_trait_in_both_locales() -> None:
    species_payloads = _load_species()
    locales = sorted(path.name for path in LOCALES_DIR.iterdir() if path.is_dir())
    assert locales == ["en", "zh-CN"]

    for locale in locales:
        want_cjk = locale == "zh-CN"
        total = 0
        for species_id, entity in species_payloads.items():
            trait_ids = set(SPECIES_TRAITS[species_id])
            path = LOCALES_DIR / locale / "species" / f"{species_id}.json"
            fields = json.loads(path.read_text(encoding="utf-8"))["fields"]
            labels = fields["labels"]
            descriptions = fields["descriptions"]
            rule_ids = {
                str(rule.get("id") or "")
                for rule in entity.get("trait_rules") or []
                if isinstance(rule, dict)
            }
            assert set(descriptions) == trait_ids, (locale, species_id)
            # Trait labels stay one-per-trait; option rules may add their own
            # localized label keyed by the rule id.
            assert trait_ids <= set(labels), (locale, species_id)
            assert set(labels) - trait_ids <= rule_ids, (locale, species_id)
            for trait_id in sorted(trait_ids):
                assert str(descriptions[trait_id]).strip(), (
                    locale, species_id, trait_id,
                )
                assert _has_cjk(descriptions[trait_id]) is want_cjk, (
                    locale, species_id, trait_id,
                )
                total += 1
            for key in sorted(labels):
                assert str(labels[key]).strip(), (locale, species_id, key)
                assert _has_cjk(labels[key]) is want_cjk, (
                    locale, species_id, key,
                )
            if species_id == "goliath":
                option_rules = {
                    rule_id for rule_id in rule_ids
                    if rule_id.startswith("giant_ancestry_")
                }
                assert option_rules <= set(labels), (locale, species_id)
        assert total == EXPECTED_ROW_COUNT


def test_every_deterministic_trait_is_in_the_implemented_registry() -> None:
    species_payloads = _load_species()
    deterministic = {
        (species_id, row["id"])
        for species_id, entity in species_payloads.items()
        for row in entity["traits"]
        if row["automation_level"] == "deterministic"
    }
    assert deterministic == IMPLEMENTED_DETERMINISTIC_TRAITS


def test_resourceful_is_deterministic_with_heroic_inspiration_complete() -> None:
    species = _load_species()["human"]
    row = next(row for row in species["traits"] if row["id"] == "resourceful")
    assert row["automation_level"] == "deterministic"
    assert species["automation_level"] == "deterministic"
    rules = species["trait_rules"]
    assert any(
        rule.get("trait_id") == "resourceful"
        and rule.get("trigger") == "on_long_rest"
        and any(
            effect.get("kind") == "grant_heroic_inspiration"
            for effect in rule.get("effects") or []
        )
        for rule in rules
    )


@pytest.mark.parametrize("species_id, trait_id", sorted(IMPLEMENTED_DETERMINISTIC_TRAITS))
def test_implemented_deterministic_registry_has_live_mechanism(
    species_id: str,
    trait_id: str,
) -> None:
    species = _load_species()[species_id]
    assert _has_existing_mechanism(species, trait_id), (species_id, trait_id)


def test_species_entity_level_is_the_lowest_trait_level() -> None:
    for species_id, entity in _load_species().items():
        lowest_rank = min(
            LEVEL_RANK[row["automation_level"]] for row in entity["traits"]
        )
        assert entity["automation_level"] == AUTOMATION_LEVELS[lowest_rank], (
            species_id,
        )


def test_species_coverage_rows_match_content() -> None:
    species_payloads = _load_species()
    species_counts = Counter(
        entity["automation_level"] for entity in species_payloads.values()
    )
    trait_counts = Counter(
        row["automation_level"]
        for entity in species_payloads.values()
        for row in entity["traits"]
    )
    assert _coverage_row("species") == (
        len(species_payloads),
        species_counts["deterministic"],
        species_counts["guided"],
        species_counts["reference"],
    )
    assert _coverage_row("species traits") == (
        EXPECTED_ROW_COUNT,
        trait_counts["deterministic"],
        trait_counts["guided"],
        trait_counts["reference"],
    )

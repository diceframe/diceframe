"""AST guards for the pure-leaf monster ability package (MONSTER-ABILITIES S0).

* ``src/rulesets/dnd2024/abilities/*`` may import only the standard library and
  its own sibling modules (one-way ``combat -> abilities``, never the reverse).
* The per-slice enabled effect table lives only in ``abilities/effects.py`` and
  must stay a subset of the ``effect_items`` vocabulary.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

from src.rulesets.dnd2024.abilities import defaults, effects, schema
from src.rulesets.dnd2024.combat import effect_items, primitives

ROOT = Path(__file__).resolve().parents[2]
ABILITIES = ROOT / "src" / "rulesets" / "dnd2024" / "abilities"
DND2024 = ROOT / "src" / "rulesets" / "dnd2024"
_ENABLED_TABLE_NAMES = frozenset({
    "ENABLED_TRIGGERS", "ENABLED_EFFECT_FIELDS", "ENABLED_WHEN_FIELDS",
})


def test_abilities_package_imports_only_stdlib_and_siblings() -> None:
    allowed_siblings = {path.stem for path in ABILITIES.glob("*.py")} - {"__init__"}
    for path in sorted(ABILITIES.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top in sys.stdlib_module_names, (
                        f"{path.name} imports non-stdlib module {alias.name}"
                    )
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    assert node.level == 1 and node.module in allowed_siblings, (
                        f"{path.name} has an out-of-package relative import"
                    )
                else:
                    top = str(node.module or "").split(".")[0]
                    assert top in sys.stdlib_module_names, (
                        f"{path.name} imports non-stdlib module {node.module}"
                    )


def test_enabled_tables_exist_only_in_effects_module() -> None:
    owners: dict[str, list[str]] = {name: [] for name in _ENABLED_TABLE_NAMES}
    for path in sorted(DND2024.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            targets: list[ast.expr] = []
            if isinstance(node, ast.Assign):
                targets = list(node.targets)
            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
            for target in targets:
                if isinstance(target, ast.Name) and target.id in owners:
                    owners[target.id].append(path.relative_to(ROOT).as_posix())
    for name, files in owners.items():
        assert files == ["src/rulesets/dnd2024/abilities/effects.py"], (
            f"{name} must live only in abilities/effects.py, found in {files}"
        )


def test_enabled_table_is_a_subset_of_the_effect_vocabulary() -> None:
    assert effects.ENABLED_TRIGGERS <= schema.TRIGGER_KEYS
    for trigger in effects.ENABLED_TRIGGERS:
        assert trigger in schema.TRIGGER_KEYS
    for (trigger, key), fields in effects.ENABLED_EFFECT_FIELDS.items():
        assert trigger in effects.ENABLED_TRIGGERS
        assert key in effect_items.EFFECT_FIELDS_V2
        if key in effect_items.PAYLOAD_FIELDS:
            allowed = effect_items.PAYLOAD_FIELDS[key]
            assert allowed is None or fields <= allowed, (
                f"enabled fields for ({trigger}, {key}) are not a subset of the vocabulary"
            )
    for trigger, keys in effects.ENABLED_WHEN_FIELDS.items():
        assert keys <= schema.WHEN_FIELDS.get(trigger, frozenset())


_FROZEN_TRAIT_IDS = frozenset({
    "magic_resistance", "amphibious", "legendary_resistance", "pack_tactics",
    "spider_climb", "water_breathing", "flyby", "amorphous", "swarm",
    "hold_breath", "illumination", "sunlight_sensitivity", "web_walker",
    # S0-MM13：37 个只声明不结算的特质。
    "tunneler", "standing_leap", "running_leap", "jumper", "beast_of_burden",
    "earth_glide", "air_form", "fire_form", "compression", "ice_walk",
    "limited_amphibiousness", "siege_monster", "water_susceptibility",
    "speak_with_beasts_and_plants", "sense_magic", "training",
    "shielded_mind", "telepathic_bond", "treasure_sense", "iron_scent",
    "draconic_origin", "confer_fire_resistance", "ethereal_sight",
    "shark_telepathy", "vampiric_connection", "mimicry", "soul_bag",
    "vampire_weakness", "troll_spawn",
    "immutable_form", "diabolical_restoration", "demonic_restoration",
    "eldritch_restoration", "exalted_restoration", "elemental_restoration",
    "fiendish_restoration", "hellish_restoration",
})

_LEGACY_BRANCH_FILES = (
    "src/rulesets/dnd2024/combat/ability_rules.py",
    "src/rulesets/dnd2024/combat/attack_resolution.py",
    "src/rulesets/dnd2024/combat/saving_throws.py",
    "src/rulesets/dnd2024/combat/resolution.py",
)


def test_trait_ids_are_frozen_and_migrated_traits_are_declared() -> None:
    assert primitives.TRAIT_IDS == _FROZEN_TRAIT_IDS
    assert defaults.MIGRATED_TRAIT_IDS == (
        "pack_tactics", "magic_resistance", "flyby",
    )
    assert set(defaults.MIGRATED_TRAIT_IDS) <= primitives.TRAIT_IDS
    assert set(defaults.MIGRATED_TRAIT_IDS) == set(
        defaults.DEFAULT_DECLARATIONS
    )
    for trait_id in defaults.MIGRATED_TRAIT_IDS:
        rule = defaults.default_rule(trait_id)
        assert rule is not None
        assert rule["trait_id"] == trait_id
        assert rule["id"] == trait_id
        assert rule["trigger"] == "passive"
        assert "name" not in rule and "text" not in rule


def test_migrated_trait_defaults_have_no_hardcoded_combat_branches() -> None:
    migrated = set(defaults.MIGRATED_TRAIT_IDS)
    for relative in _LEGACY_BRANCH_FILES:
        source = (ROOT / relative).read_text(encoding="utf-8-sig")
        tree = ast.parse(source)
        strings = {
            node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        }
        assert not (strings & migrated), (
            f"{relative} still names migrated traits in code strings"
        )


def test_migrated_trait_names_only_live_in_defaults_and_closed_enum() -> None:
    allowed = {
        "src/rulesets/dnd2024/abilities/defaults.py",
        "src/rulesets/dnd2024/combat/primitives.py",
    }
    found: list[str] = []
    for path in sorted(DND2024.rglob("*.py")):
        text = path.read_text(encoding="utf-8-sig")
        if any(trait in text for trait in defaults.MIGRATED_TRAIT_IDS):
            found.append(path.relative_to(ROOT).as_posix())
    assert set(found) <= allowed, found
    assert "src/rulesets/dnd2024/abilities/defaults.py" in found

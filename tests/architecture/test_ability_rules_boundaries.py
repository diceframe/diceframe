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

from src.rulesets.dnd2024.abilities import effects, schema
from src.rulesets.dnd2024.combat import effect_items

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

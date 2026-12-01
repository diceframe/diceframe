"""``ORDER_*`` is the only legal home for an event's key order.

``condition.applied`` field order is a save-file contract, and ``_ordered`` only
validates the key set when it is handed a table.  So these are not style rules:

1. a table is defined once -- a second definition silently replaces the first;
2. a call site may pass a *named* table, never a tuple written inline (an inline
   order is invisible to everyone who later edits the renderer);
3. every table is used -- an unused one is residue that misleads the next change.

A new emission site that forgets to declare its order is not caught here: it is
caught at emit time by ``_condition_applied``, which refuses an empty table.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EFFECT_ITEMS = ROOT / "src/rulesets/dnd2024/combat/effect_items.py"
DND_SOURCE = ROOT / "src/rulesets/dnd2024"

#: ``order=order`` forwards a caller's table.  Only the two seams that take a
#: table as a parameter may do this; everything else must name a table so the
#: order is greppable from the emission site.
PASS_THROUGH = frozenset({
    "src/rulesets/dnd2024/combat/effect_items.py",
    "src/rulesets/dnd2024/combat/hit_resolution.py",
})


def _order_tables() -> list[tuple[str, int, ast.expr]]:
    tree = ast.parse(EFFECT_ITEMS.read_text(encoding="utf-8"))
    tables: list[tuple[str, int, ast.expr]] = []
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if isinstance(target, ast.Name) and target.id.startswith("ORDER_"):
            tables.append((target.id, node.lineno, node.value))
    return tables


def _relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _order_keywords() -> list[tuple[str, int, ast.expr]]:
    found: list[tuple[str, int, ast.expr]] = []
    for path in sorted(DND_SOURCE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for keyword in node.keywords:
                if keyword.arg == "order":
                    found.append((_relative(path), keyword.value.lineno, keyword.value))
    return found


def test_no_order_table_is_defined_twice() -> None:
    names = [name for name, _line, _value in _order_tables()]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    # A second definition wins silently: the first one becomes unreachable and
    # the two drift apart with nobody noticing which one is live.
    assert not duplicates, f"ORDER_* defined more than once: {duplicates}"


def test_every_order_table_is_a_tuple_of_key_names() -> None:
    for name, line, value in _order_tables():
        assert isinstance(value, ast.Tuple), f"{name} (line {line}) is not a tuple"
        keys = []
        for element in value.elts:
            assert isinstance(element, ast.Constant) and isinstance(element.value, str), (
                f"{name} (line {line}) has a non-literal key"
            )
            keys.append(element.value)
        assert len(keys) == len(set(keys)), f"{name} (line {line}) repeats a key"


def test_order_is_never_written_inline_at_a_call_site() -> None:
    offenders = []
    for path, line, value in _order_keywords():
        if isinstance(value, ast.Name):
            if value.id == "order":
                assert path in PASS_THROUGH, f"{path}:{line} forwards an order it does not own"
                continue
            assert value.id.startswith("ORDER_"), f"{path}:{line} passes {value.id} as an order"
            continue
        offenders.append(f"{path}:{line}")
    assert not offenders, f"inline order tuples at {offenders}"


def test_every_order_table_is_used() -> None:
    used = set()
    for _path, _line, value in _order_keywords():
        if isinstance(value, ast.Name) and value.id.startswith("ORDER_"):
            used.add(value.id)
    unused = sorted({name for name, _line, _value in _order_tables()} - used)
    # An unused table is not dead code in the harmless sense: it looks like the
    # answer to "what order does X use?" while nothing reads it.
    assert not unused, f"ORDER_* declared but never used: {unused}"

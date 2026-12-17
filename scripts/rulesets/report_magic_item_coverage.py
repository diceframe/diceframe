"""How much of the D&D2024 item list is declared, and how much is mechanized.

The item work plan tracks progress in hand-written tables, and those rot.
This script measures the shipped ``items/`` directory instead:

- every item's ``rarity`` / ``automation_level`` / declared mechanism ``modes``;
- whether a test mentions the item id as a complete token (AST string
  literals only, docstrings excluded);
- the share of ``reference`` items, and the structured-to-mechanized ratio.

It reports; it does not gate.  Adding a ``--check`` threshold was rejected on
purpose: the plan says not to invite relabelling items just to pass a gate.

Run it plain for the text report, ``--json`` for machines, ``--csv PATH`` to
write the per-item table (``-`` writes the CSV to stdout).

``--items-dir`` accepts any directory of item JSON files, so the same script
measures a larger content drop later without edits.
"""

from __future__ import annotations

import argparse
import ast
import csv
import io
import json
import re
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ITEMS_DIR = ROOT / "templates" / "rulesets" / "dnd2024_srd" / "content" / "items"
DEFAULT_TESTS_DIR = ROOT / "tests"

#: 停止条件阈值（主书：``reference`` 占比 > 60% 回头补 deterministic）。
REFERENCE_STOP_RATIO = 0.6

CSV_HEADER = (
    "id", "item_type", "rarity", "automation_level", "modes", "tested",
)

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


def _add_mode(modes: list[str], mode: Any) -> None:
    if isinstance(mode, str) and mode and mode not in modes:
        modes.append(mode)


def extract_modes(item: Mapping[str, Any]) -> list[str]:
    """Declared mechanism labels for one item, deduplicated and ordered."""

    modes: list[str] = []
    worn = item.get("worn")
    if isinstance(worn, list):
        for row in worn:
            if isinstance(row, Mapping):
                _add_mode(modes, row.get("mode"))
    if "ac_bonus" in item:
        _add_mode(modes, "ac_bonus")
    activation = item.get("activation")
    if isinstance(activation, Mapping):
        effect = activation.get("effect")
        if isinstance(effect, Mapping):
            _add_mode(modes, effect.get("mode"))
        spells = activation.get("spells")
        if isinstance(spells, list) and spells:
            _add_mode(modes, "spell")
    return modes


def load_items(items_dir: Path) -> list[dict[str, Any]]:
    """Read every ``*.json`` item file, sorted by id for stable output."""

    rows: list[dict[str, Any]] = []
    for path in sorted(Path(items_dir).glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            rows.extend(row for row in data if isinstance(row, dict))
        elif isinstance(data, dict):
            rows.append(data)
    rows.sort(key=lambda row: str(row.get("id") or ""))
    return rows


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    holders = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    skip: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, holders):
            continue
        body = getattr(node, "body", None)
        if not body:
            continue
        first = body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            skip.add(id(first.value))
    return skip


def _extract_literal_tokens(tree: ast.AST) -> set[str]:
    """Tokens that appear in non-docstring string literals of one module."""

    skip = _docstring_node_ids(tree)
    tokens: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in skip
        ):
            tokens.update(_TOKEN_RE.findall(node.value))
    return tokens


def collect_tested_tokens(tests_dir: Path) -> set[str]:
    """Every token from non-docstring string literals under ``tests_dir``."""

    tokens: set[str] = set()
    for path in sorted(Path(tests_dir).rglob("*.py")):
        # ``utf-8-sig`` drops a leading BOM; ``ast.parse`` rejects it otherwise.
        source = path.read_text(encoding="utf-8-sig")
        tree = ast.parse(source, filename=str(path))
        tokens.update(_extract_literal_tokens(tree))
    return tokens


def build_rows(
    items: Iterable[Mapping[str, Any]], tested_tokens: set[str],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in items:
        item_id = str(item.get("id") or "")
        modes = extract_modes(item)
        rows.append({
            "id": item_id,
            "item_type": str(item.get("item_type") or ""),
            "rarity": str(item.get("rarity") or ""),
            "automation_level": str(item.get("automation_level") or ""),
            "modes": "+".join(modes),
            "tested": item_id in tested_tokens,
        })
    return rows


def _ratio(part: int, total: int) -> float:
    return round(part / total, 4) if total else 0.0


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate the per-item rows; every count comes from the rows."""

    total = len(rows)
    by_level: dict[str, int] = {}
    by_rarity: dict[str, int] = {}
    with_modes = 0
    magic_total = 0
    magic_with_modes = 0
    tested_total = 0
    magic_tested = 0
    deterministic_total = 0
    deterministic_tested = 0
    for row in rows:
        level = str(row["automation_level"])
        rarity = str(row["rarity"])
        by_level[level] = by_level.get(level, 0) + 1
        by_rarity[rarity] = by_rarity.get(rarity, 0) + 1
        has_modes = bool(row["modes"])
        if has_modes:
            with_modes += 1
        if row["tested"]:
            tested_total += 1
        if rarity != "none":
            magic_total += 1
            if has_modes:
                magic_with_modes += 1
            if row["tested"]:
                magic_tested += 1
        if level == "deterministic":
            deterministic_total += 1
            if row["tested"]:
                deterministic_tested += 1
    reference_count = by_level.get("reference", 0)
    reference_ratio = _ratio(reference_count, total)
    return {
        "total": total,
        "by_automation_level": {
            level: {"count": count, "ratio": _ratio(count, total)}
            for level, count in sorted(by_level.items())
        },
        "by_rarity": dict(sorted(by_rarity.items())),
        "reference": {
            "count": reference_count,
            "ratio": reference_ratio,
            "stop_condition_ratio": REFERENCE_STOP_RATIO,
            "stop_condition_triggered": reference_ratio > REFERENCE_STOP_RATIO,
        },
        "mechanism": {
            "with_modes": with_modes,
            "with_modes_ratio": _ratio(with_modes, total),
            "magic_total": magic_total,
            "magic_with_modes": magic_with_modes,
            "magic_with_modes_ratio": _ratio(magic_with_modes, magic_total),
        },
        "tested": {
            "total": tested_total,
            "total_ratio": _ratio(tested_total, total),
            "deterministic_total": deterministic_total,
            "deterministic_tested": deterministic_tested,
            "deterministic_ratio": _ratio(deterministic_tested, deterministic_total),
            "magic_total": magic_total,
            "magic_tested": magic_tested,
            "magic_ratio": _ratio(magic_tested, magic_total),
        },
    }


def build_report(
    items_dir: Path = DEFAULT_ITEMS_DIR, tests_dir: Path = DEFAULT_TESTS_DIR,
) -> dict[str, Any]:
    items = load_items(Path(items_dir))
    tokens = collect_tested_tokens(Path(tests_dir))
    rows = build_rows(items, tokens)
    return {"items": rows, "summary": summarise(rows)}


def _csv_text(rows: Iterable[Mapping[str, Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer, fieldnames=list(CSV_HEADER), lineterminator="\n",
    )
    writer.writeheader()
    for row in rows:
        writer.writerow({
            "id": row["id"],
            "item_type": row["item_type"],
            "rarity": row["rarity"],
            "automation_level": row["automation_level"],
            "modes": row["modes"],
            "tested": "yes" if row["tested"] else "no",
        })
    return buffer.getvalue()


def _format_summary(summary: Mapping[str, Any]) -> str:
    total = int(summary["total"])
    lines = [f"items: {total}"]
    level_parts = [
        f"{level}={entry['count']} ({entry['ratio'] * 100:.1f}%)"
        for level, entry in summary["by_automation_level"].items()
    ]
    lines.append("automation_level: " + ", ".join(level_parts))
    rarity_parts = [
        f"{rarity}={count}" for rarity, count in summary["by_rarity"].items()
    ]
    lines.append("rarity: " + ", ".join(rarity_parts))
    reference = summary["reference"]
    stop = "triggered" if reference["stop_condition_triggered"] else "not triggered"
    lines.append(
        f"reference: {reference['count']}/{total} "
        f"({reference['ratio'] * 100:.1f}%); stop condition "
        f"> {reference['stop_condition_ratio'] * 100:.0f}%: {stop}"
    )
    mechanism = summary["mechanism"]
    lines.append(
        f"mechanism: {mechanism['with_modes']}/{total} "
        f"({mechanism['with_modes_ratio'] * 100:.1f}%) declare modes; "
        f"magic: {mechanism['magic_with_modes']}/{mechanism['magic_total']} "
        f"({mechanism['magic_with_modes_ratio'] * 100:.1f}%)"
    )
    tested = summary["tested"]
    lines.append(
        f"tested: deterministic {tested['deterministic_tested']}/"
        f"{tested['deterministic_total']} "
        f"({tested['deterministic_ratio'] * 100:.1f}%); "
        f"magic {tested['magic_tested']}/{tested['magic_total']} "
        f"({tested['magic_ratio'] * 100:.1f}%)"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Report D&D2024 item rarity/automation/mechanism coverage.",
    )
    parser.add_argument("--items-dir", type=Path, default=DEFAULT_ITEMS_DIR)
    parser.add_argument("--tests-dir", type=Path, default=DEFAULT_TESTS_DIR)
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument(
        "--csv", metavar="PATH",
        help="write the per-item CSV to PATH ('-' writes it to stdout)",
    )
    args = parser.parse_args(argv)

    report = build_report(args.items_dir, args.tests_dir)
    csv_target = args.csv
    if csv_target == "-":
        sys.stdout.write(_csv_text(report["items"]))
        return 0
    if csv_target:
        Path(csv_target).write_text(_csv_text(report["items"]), encoding="utf-8")
    if args.json:
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(_format_summary(report["summary"]) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Which class features have a mechanism behind them, and which do not.

`DND2024_FULL_EXPERIENCE_PLAN.md` counts "ghost ids" by hand and the number rots:
the plan still says the weapon profile catalog is 15/38 when it has been 38/38
for weeks.  The same document's own spell track learned this lesson and moved
progress into `scripts/spell_coverage.py`.  This is the class-feature twin.

A feature is *wired* when the engine can do something with it, and there are
only five ways that happens:

- ``capabilities`` -- the declarative action channel (``class_capability``);
- ``choice`` -- the progression planner owns the slot (``feature_choice`` /
  ``advancement_feat`` / a counted pool), so the mechanism is the planner's;
- ``check_modifiers`` -- the check pipeline reads the declaration;
- ``resource_id`` -- a resource the rest/spend path already knows;
- ``parameters`` -- at least one declared key has a reader in ``src/`` (a
  literal lookup, or a single-hole ``f"{x}_suffix"`` lookup template).

Anything else is a gap: it is displayed in the level-up panel and does nothing.
Counting them is not the same as "the id appears in the source" -- a capability
declares the id in data and never writes it in code, which is exactly why a
grep for ``arcane_recovery`` finds nothing while ``fleet_step`` works.

Run it plain for the report, ``--json`` for machines, ``--check`` to fail a
build that lost coverage (a ratchet: see ``BASELINE_WIRED``).
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parent.parent
FEATURE_CATALOG = (
    ROOT / "templates/rulesets/dnd2024_srd/content/class_feature_catalogs"
    "/srd_class_features.json"
)
SUBCLASS_CATALOG = (
    ROOT / "templates/rulesets/dnd2024_srd/content/subclass_catalogs/srd_subclasses.json"
)
CLASS_CATALOG = (
    ROOT / "templates/rulesets/dnd2024_srd/content/progression_catalogs/srd_classes.json"
)
SOURCE = ROOT / "src/rulesets/dnd2024"

#: 带机制的条目数。只许涨：删特性或改 id 都要显式下调这一行。
#: F-3 收紧判据后仍是 137：``feral_senses.blindsight_range_ft`` 只由
#: ``check_modes.sense_declarations`` 的 ``f"{code}_range_ft"`` 模板读取，
#: 形状校验不算机制，但那条动态键是真读者。
BASELINE_WIRED = 137

#: 声明了但引擎不认的机制（``invocation_effect_status`` != complete）。两种状态
#: 在运行时是同一句话：`option_pool._option_reasons` 对 guided 与 not_automated
#: 都返回 ``effect_not_implemented``。账本若只认 guided，就会把"面板拒绝"的选项
#: 记成"可选"，供需表于是好看而失真。
BLOCKING_STATUS = {
    "guided": "effect_not_implemented",
    "not_automated": "effect_not_implemented",
}


@dataclass(frozen=True)
class Feature:
    id: str
    owner: str
    level: int
    wired_by: str
    detail: str = ""


@dataclass
class ClassReport:
    name: str
    features: list[Feature] = field(default_factory=list)

    @property
    def wired(self) -> list[Feature]:
        return [item for item in self.features if item.wired_by]

    @property
    def gaps(self) -> list[Feature]:
        return [item for item in self.features if not item.wired_by]


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


_GENERIC_PARAMETER_VALUES = frozenset({
    "action", "bonus_action", "reaction", "free", "none", "self",
    "short_rest", "long_rest", "turn", "round", "combat",
    "str", "dex", "con", "int", "wis", "cha",
})


def _extract_code_strings(source_text: str) -> set[str]:
    """Extract non-docstring string constants via AST so comments/docstrings never fake coverage."""
    try:
        tree = ast.parse(source_text)
    except SyntaxError:
        return set()
    docstring_nodes: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (
                node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                docstring_nodes.add(id(node.body[0].value))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstring_nodes:
            val = node.value.strip()
            if val and len(val) <= 120 and " " not in val:
                found.add(val)
    return found


#: Modules whose identifiers are only *shape-checked*.  A validation function
#: proves a declaration is well formed, never that the engine acts on it --
#: counting them is how ``feral_senses.blindsight_range_ft`` stayed "wired"
#: while all of its readers only assert that the value equals 30.
VALIDATION_ONLY = frozenset({"features/validation.py"})

_KEY_METHODS = frozenset({"get", "pop", "setdefault"})


@lru_cache(maxsize=1)
def _code_identifiers() -> frozenset[str]:
    """Every non-docstring string literal in the ruleset source, once.

    Shape-validation modules are skipped: they spell a key or an id in order
    to reject a bad value, which is not a mechanism.
    """

    found: set[str] = set()
    for path in sorted(SOURCE.rglob("*.py")):
        if path.relative_to(SOURCE).as_posix() in VALIDATION_ONLY:
            continue
        found.update(_extract_code_strings(path.read_text(encoding="utf-8", errors="ignore")))
    return frozenset(found)


def _extract_key_reads(source_text: str) -> set[str]:
    """String constants the code *looks up as keys*, not merely spells.

    Only two AST shapes qualify, because spelling a name is what faked
    coverage before: ``params["key"]`` and ``params.get("key")`` (also
    ``pop`` / ``setdefault``).  A subscript chain reusing either result is
    covered by the walk; the right-hand side of a plain assignment is not.
    """

    try:
        tree = ast.parse(source_text)
    except SyntaxError:
        return set()
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript):
            if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                found.add(node.slice.value.strip())
        elif isinstance(node, ast.Call):
            func = node.func
            if (
                isinstance(func, ast.Attribute)
                and func.attr in _KEY_METHODS
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                found.add(node.args[0].value.strip())
    return found


@lru_cache(maxsize=1)
def _key_reads() -> frozenset[str]:
    """Every key looked up by code the engine actually runs."""

    found: set[str] = set()
    for path in sorted(SOURCE.rglob("*.py")):
        if path.relative_to(SOURCE).as_posix() in VALIDATION_ONLY:
            continue
        found.update(_extract_key_reads(path.read_text(encoding="utf-8", errors="ignore")))
    return frozenset(found)


def _fstring_affix(node: ast.JoinedStr) -> tuple[str, str] | None:
    """Literal prefix/suffix of a one-hole f-string, when either is >= 3 chars.

    ``f"{code}_range_ft"`` -> ``("", "_range_ft")``; ``f"ability_bonus_{ability}"``
    -> ``("ability_bonus_", "")``.  Templates with zero or several holes, or
    with only a one-character literal run, name no key a reader can match on.
    """

    parts: list[tuple[str, str]] = []
    holes = 0
    for value in node.values:
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            parts.append(("c", value.value))
        else:
            parts.append(("v", ""))
            holes += 1
    if holes != 1:
        return None
    prefix = parts[0][1] if parts[0][0] == "c" else ""
    suffix = parts[-1][1] if parts[-1][0] == "c" else ""
    if len(prefix) < 3:
        prefix = ""
    if len(suffix) < 3:
        suffix = ""
    if not prefix and not suffix:
        return None
    return prefix, suffix


def _extract_dynamic_key_patterns(source_text: str) -> tuple[set[str], set[str]]:
    """Prefixes/suffixes of keys composed at a lookup site.

    ``check_modes.sense_declarations`` reads ``parameters.get(f"{code}_range_ft")``
    once per sense kind, so no literal ``blindsight_range_ft`` exists outside
    shape validation even though the engine does act on it.  Only a one-hole
    f-string used as a lookup key (``.get`` / ``pop`` / ``setdefault`` /
    subscript) counts; a formatted message is not a reader.
    """

    try:
        tree = ast.parse(source_text)
    except SyntaxError:
        return set(), set()
    prefixes: set[str] = set()
    suffixes: set[str] = set()
    for node in ast.walk(tree):
        template: ast.JoinedStr | None = None
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.JoinedStr):
            template = node.slice
        elif isinstance(node, ast.Call):
            func = node.func
            if (
                isinstance(func, ast.Attribute)
                and func.attr in _KEY_METHODS
                and node.args
                and isinstance(node.args[0], ast.JoinedStr)
            ):
                template = node.args[0]
        if template is None:
            continue
        affix = _fstring_affix(template)
        if affix is None:
            continue
        prefix, suffix = affix
        if prefix:
            prefixes.add(prefix)
        if suffix:
            suffixes.add(suffix)
    return prefixes, suffixes


@lru_cache(maxsize=1)
def _dynamic_key_affixes() -> tuple[frozenset[str], frozenset[str]]:
    """Every lookup template the engine actually runs, outside shape checks."""

    prefixes: set[str] = set()
    suffixes: set[str] = set()
    for path in sorted(SOURCE.rglob("*.py")):
        if path.relative_to(SOURCE).as_posix() in VALIDATION_ONLY:
            continue
        found_prefixes, found_suffixes = _extract_dynamic_key_patterns(
            path.read_text(encoding="utf-8", errors="ignore")
        )
        prefixes |= found_prefixes
        suffixes |= found_suffixes
    return frozenset(prefixes), frozenset(suffixes)


def _is_read_key(key: str) -> bool:
    """A literal lookup or a template-composed lookup -- shape checks excluded."""

    if key in _key_reads():
        return True
    prefixes, suffixes = _dynamic_key_affixes()
    return any(key.startswith(prefix) for prefix in prefixes) or any(
        key.endswith(suffix) for suffix in suffixes
    )


def _mentions(key: str) -> bool:
    """Whether any non-validating module quotes this identifier."""

    return key in _code_identifiers()


def _choice_wired(choice: dict[str, Any]) -> bool:
    """The planner owns a slot; the mechanism is the planner's, not the feature's.

    ``handled_by`` names its consumer (``feature_choice`` for a feature slot,
    ``advancement`` for the ASI / epic-boon ledger); ``count_track`` marks a
    counted pool (invocations), which ``plan_pools`` owns.
    """

    return bool(choice.get("handled_by") or choice.get("count_track") or choice.get("kind"))


def _upgrade_carrier(raw: dict[str, Any], peers: Sequence[dict[str, Any]]) -> str:
    """The feature whose parameter upgrade grants this entry, if any.

    A few catalog entries only mark the level at which an earlier declaration
    gets stronger: ``improved_cunning_strike`` declares no parameter of its
    own, while ``cunning_strike`` carries ``upgrade_level: 11`` and its readers
    consume that.  Without this attribution the entry reads as a gap although
    the engine does act on it; the carrier must itself have a read parameter,
    otherwise the claim "upgraded by something that does nothing" is empty.
    """

    level = int(raw.get("minimum_level") or 0)
    if not level:
        return ""
    for other in peers:
        if other.get("id") == raw.get("id"):
            continue
        parameters = other.get("parameters") or {}
        if int(parameters.get("upgrade_level") or 0) != level:
            continue
        if any(_is_read_key(key) for key in parameters):
            return f"{other['id']} upgrades at level {level}"
    return ""


def _classify(
    raw: dict[str, Any], peers: Sequence[dict[str, Any]] = (),
) -> tuple[str, str]:
    """(mechanism, detail). An empty mechanism means the feature does nothing."""

    if raw.get("capabilities"):
        return "capability", f"{len(raw['capabilities'])} declared"
    choice = raw.get("choice")
    if isinstance(choice, dict) and _choice_wired(choice):
        return "choice", str(choice.get("kind") or "")
    if raw.get("check_modifiers"):
        if _mentions("check_modifiers"):
            return "modifier", f"{len(raw['check_modifiers'])} declared"
        return "", "check_modifiers has no reader"
    parameters = raw.get("parameters") or {}
    # 键名是读者，值也可能是读者：`damage_dice_track: "sneak_attack_dice"` 里
    # 真正被代码引用的是后者；但排除高频通用词（如 "action"/"self"）防止误判。
    # 键必须是被**查表读取**（`params["k"]` / `params.get("k")`，或
    # `params.get(f"{x}_suffix")` 这类单占位模板），光是拼写出来的键名
    # （白名单集合、错误消息）不算。
    readers = [
        key for key, value in parameters.items()
        if _is_read_key(key)
        or (
            isinstance(value, str)
            and value.lower() not in _GENERIC_PARAMETER_VALUES
            and _mentions(value)
        )
    ]
    resource_id = str(raw.get("resource_id") or "")
    if resource_id and _mentions(resource_id):
        return "resource", resource_id
    if readers:
        return "parameter", ", ".join(sorted(readers)[:2])
    if resource_id:
        return "", f"resource {resource_id} has no reader"
    if _mentions(str(raw["id"])):
        # 代码直接按特性 id 分派（`weapon_mastery` 的掌握数量来自 class 声明，
        # 特性条目本身是空的）。
        return "reference", str(raw["id"])
    upgraded = _upgrade_carrier(raw, peers)
    if upgraded:
        return "upgrade", upgraded
    if parameters:
        return "", f"no reader for {sorted(parameters)[:2]}"
    return "", "no declaration at all"


def _features_by_owner(catalog: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for class_id, body in (catalog.get("classes") or {}).items():
        for raw in body.get("features") or []:
            owner = str(raw.get("owner") or f"class:{class_id}")
            out.setdefault(owner, []).append(raw)
    return out


def _pool_demand(classes: dict[str, Any]) -> dict[str, list[int]]:
    tracks: dict[str, list[int]] = {}
    for body in (classes.get("classes") or {}).values():
        for track_id, curve in (body.get("tracks") or {}).items():
            tracks[track_id] = [int(value) for value in curve]
    return tracks


def _blocked_option(raw: dict[str, Any]) -> str:
    """Why a declared option cannot be picked, in the panel's vocabulary."""

    parameters = raw.get("parameters") or {}
    status = str(parameters.get("invocation_effect_status") or "")
    if status in BLOCKING_STATUS:
        detail = str(parameters.get("invocation_unautomated_reason") or "")
        return f"{BLOCKING_STATUS[status]}:{detail}" if detail else BLOCKING_STATUS[status]
    return ""


def survey() -> dict[str, Any]:
    catalog = _load(FEATURE_CATALOG)
    by_owner = _features_by_owner(catalog)

    classes: dict[str, ClassReport] = {}
    for owner, raws in sorted(by_owner.items()):
        if owner.startswith("subclass:"):
            continue
        report = classes.setdefault(owner.removeprefix("class:"), ClassReport(owner))
        for raw in raws:
            if raw.get("option_of"):
                # 池子的选项单独按供需统计，否则 "祈唤有 8 个选项" 会被读成
                # "邪术师多了 8 个特性"。
                continue
            mechanism, detail = _classify(raw, raws)
            report.features.append(Feature(
                id=str(raw["id"]), owner=owner,
                level=int(raw.get("minimum_level") or 0),
                wired_by=mechanism, detail=detail,
            ))

    pools: dict[str, dict[str, Any]] = {}
    demand = _pool_demand(_load(CLASS_CATALOG))
    for raw in (item for raws in by_owner.values() for item in raws):
        pool = raw.get("option_of")
        if not pool:
            continue
        entry = pools.setdefault(str(pool), {"options": [], "blocked": []})
        entry["options"].append(str(raw["id"]))
        blocked = _blocked_option(raw)
        if blocked:
            entry["blocked"].append({"id": str(raw["id"]), "reason": blocked})
    for pool, entry in pools.items():
        curve = demand.get(pool)
        entry["demand_curve"] = curve
        entry["demand_max"] = max(curve) if curve else 0
        entry["selectable"] = len(entry["options"]) - len(entry["blocked"])

    subclasses: list[dict[str, Any]] = []
    impl_by_owner = {
        (owner, str(raw["id"])): raw
        for owner, raws in by_owner.items()
        for raw in raws
    }
    for class_id, sub in sorted((_load(SUBCLASS_CATALOG).get("subclasses") or {}).items()):
        sub_id = str(sub.get("id") or "")
        for level, ids in sorted(
            (sub.get("feature_ids_by_level") or {}).items(),
            key=lambda item: int(item[0]),
        ):
            for feature_id in ids:
                fid = str(feature_id)
                # Same owner scope as grant_integrity: a declaration under any
                # other owner would still be rejected by the resolver, so the
                # survey must not paper over it by matching on id alone.
                raw = (
                    impl_by_owner.get((f"subclass:{sub_id}", fid))
                    or impl_by_owner.get((f"class:{class_id}", fid))
                )
                if raw is None:
                    # 引用悬空：授予表点名了这个 id，目录里却没有声明。这不是
                    # "有声明但没机制"，加载期会直接拒绝——分开标记，因为两者
                    # 的处置完全不同（补声明 vs 补机制）。
                    subclasses.append({
                        "subclass": sub.get("id"), "class": class_id,
                        "level": int(level), "feature": feature_id,
                        "mechanism": "", "detail": "not in the catalog",
                        "missing": True,
                    })
                    continue
                mechanism, detail = _classify(raw)
                if not mechanism:
                    subclasses.append({
                        "subclass": sub.get("id"), "class": class_id,
                        "level": int(level), "feature": fid,
                        "mechanism": "", "detail": detail,
                    })

    return {
        "classes": {
            name: {
                "total": len(report.features),
                "wired": len(report.wired),
                "gaps": [
                    {"id": gap.id, "level": gap.level, "detail": gap.detail}
                    for gap in sorted(report.gaps, key=lambda item: (item.level, item.id))
                ],
            }
            for name, report in sorted(classes.items())
        },
        "pools": pools,
        "subclasses": subclasses,
    }


def _print_report(data: dict[str, Any]) -> None:
    classes = data["classes"]
    total = sum(entry["total"] for entry in classes.values())
    wired = sum(entry["wired"] for entry in classes.values())
    print(
        f"职业特性 {total} 条，其中 {wired} 条有机制"
        f"（{wired * 100 // max(total, 1)}%）"
        "\n（只算基础职业；子职特性与选项池选项在下面两节单列）\n"
    )

    print("== 按职业 ==")
    for name, entry in classes.items():
        print(f"  {name:10} {entry['wired']:3}/{entry['total']:3}")
    print("\n== 无机制的特性 ==")
    for name, entry in classes.items():
        for gap in entry["gaps"]:
            print(f"  {name:10} L{gap['level']:<2} {gap['id']:26} {gap['detail']}")

    print("\n== 选项池供需 ==")
    for pool, entry in data["pools"].items():
        demand = entry["demand_max"]
        mark = "  <-- 填不满" if entry["selectable"] < demand else ""
        print(f"  {pool:24} 可选 {entry['selectable']:2} / 需求上限 {demand:2}{mark}")
        for blocked in entry["blocked"]:
            print(f"      {blocked['id']:28} {blocked['reason']}")

    print("\n== 子职缺口 ==")
    for row in data["subclasses"]:
        mark = "  <-- MISSING" if row.get("missing") else ""
        print(
            f"  {row['subclass']:26} L{row['level']:<2} {row['feature']:24}"
            f" {row['detail']}{mark}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--check", action="store_true", help="fail if coverage dropped")
    args = parser.parse_args(argv)

    data = survey()
    if args.json:
        json.dump(data, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    else:
        _print_report(data)

    if args.check:
        missing = [row for row in data["subclasses"] if row.get("missing")]
        if missing:
            print(
                f"subclass grants with no declaration: {len(missing)}"
                " (run without --check for the list)",
                file=sys.stderr,
            )
            return 1
        wired = sum(entry["wired"] for entry in data["classes"].values())
        if wired < BASELINE_WIRED:
            print(
                f"class feature coverage dropped: {wired} < {BASELINE_WIRED}",
                file=sys.stderr,
            )
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

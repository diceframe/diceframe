"""How much of the SRD spell list can the engine actually resolve.

Two catalogs say what exists and what resolves; a shipped ledger
(``content/spell_catalogs/spell_gap.json``) says which bucket every *unresolved*
spell belongs to and which effect primitives it is still waiting on.

That classification used to live in a maintainer-internal markdown file, so the
numbers only existed on the maintainer's machine: CI skipped the tests that read
it and the "single source of truth" was really "single machine".  The ledger now
ships next to the spell catalog, which also means a typo in it fails every bundle
load instead of only the coverage run.

This is a *classification*, not a progress report -- and a hand-written progress
report rots: the slice table still showed MM3 as "implemented, unmerged" months
after ``#835`` landed, and F25 as "blocked" after ``#830``/``#836`` merged.  So
coverage is computed, not written down.  Three inputs, one output:

- the spell catalog (id, level) -- what exists;
- ``spell_effects`` in the combat catalog -- what the engine can resolve;
- the gap ledger -- which bucket a missing spell belongs to, hence its phase.

A class feature may also grant a "spell" that is not one of the 339 (Eldritch
Smite is an invocation): its `spell_effects` row is legitimate and its id is
read from the feature's ``always_prepared`` declaration, so the reverse-drift
check keeps meaning "someone renamed an id in one place".

Run it plain for the report, ``--json`` for machines, ``--check`` to fail a build
that lost coverage.  The check is a ratchet, like the file-size one: adding
spells never breaks it, removing one does, and raising ``BASELINE_EFFECTS`` is a
deliberate edit rather than a silent drift.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SPELL_CATALOG = (
    ROOT / "templates/rulesets/dnd2024_srd/content/spell_catalogs/srd_spells.json"
)
COMBAT_CATALOG = (
    ROOT / "templates/rulesets/dnd2024_srd/content/combat_catalogs/srd_combat_core.json"
)
FEATURE_CATALOG = (
    ROOT / "templates/rulesets/dnd2024_srd/content/class_feature_catalogs"
    "/srd_class_features.json"
)
GAP_LEDGER = (
    ROOT / "templates/rulesets/dnd2024_srd/content/spell_catalogs/spell_gap.json"
)

#: 已落地的法术条数。只许涨。丢了实现或改了 id 都会让 ``--check`` 变红。
#:
#: 每加一条法术，验收时**必须**跟着抬一次（`S0SP_PLAN.md` §3）。建脚本时写的是
#: 62，之后 SP5/SP7/SP8/SP9 四片都没抬，于是这个棘轮在 72 条实现上仍然只要求
#: 62 ——丢 10 条也不会红。S0-SP10 一次补齐到 75，之后随各片落地逐次上调。
BASELINE_EFFECTS = 78

#: 缺口账本能写的原语，**闭集**。名字取自缺口矩阵的 P1–P13 与
#: ``S0SP_ACCELERATION_TASK_SPEC`` §1.3 的「它真正缺什么」一列；账本里出现别的
#: 名字是账本写错了，不是这份词汇表该长。
GAP_PRIMITIVES = (
    "ability_check",
    "action_grant",
    "attack_sources",
    "condition_gate",
    "damage_type_resist",
    "dispel",
    "escape_check",
    "extra_turn",
    "form_override",
    "hp_pool",
    "movable_summons",
    "multi_area",
    "multi_target_loop",
    "narrative",
    "object_premise",
    "per_item_upcast",
    "position_speed",
    "reaction_cast",
    "recall_area",
    "revive",
    "summon",
    "trigger_model",
    "turn_takeover",
    "two_stage",
    "zone_cells",
)

#: 环阶分档，与玩家实际体验对应：1–3 环是 1–5 级团的主战场。
TIERS = ("0", "1-3", "4-5", "6-9")


@dataclass(frozen=True)
class Spell:
    id: str
    name: str
    level: int


@dataclass(frozen=True)
class GapLedger:
    """Which bucket each unresolved spell sits in, and what that bucket lacks.

    ``overrides`` 是矩阵在散文里点名的例外：同一个桶里的法术缺的不是同一件东西
    （`ice_storm` 在区域桶里还缺逐 item 升环），所以它们单独带一份原语表。
    """

    bucket_of: dict[str, str]
    labels: dict[str, str]
    defaults: dict[str, tuple[str, ...]]
    overrides: dict[str, tuple[str, ...]]

    def primitives(self, spell_id: str) -> tuple[str, ...]:
        return self.overrides.get(spell_id) or self.defaults[self.bucket_of[spell_id]]


def _load_spells() -> list[Spell]:
    data = json.loads(SPELL_CATALOG.read_text(encoding="utf-8"))
    return [
        Spell(
            id=str(entry["id"]),
            name=str(entry.get("name") or entry["id"]),
            level=int(entry.get("level") or 0),
        )
        for entry in data["spells"]
    ]


def _load_effects() -> set[str]:
    data = json.loads(COMBAT_CATALOG.read_text(encoding="utf-8"))
    return set(data.get("spell_effects") or {})


def _load_feature_spell_ids() -> set[str]:
    """Spell ids class features grant that the spell catalog does not carry.

    Same declaration the engine reads (`always_prepared`, ``"<level>:spell:<id>"``).
    Only the ids *outside* the catalog matter here; the rest are ordinary grants.
    """

    data = json.loads(FEATURE_CATALOG.read_text(encoding="utf-8"))
    ids: set[str] = set()
    for klass in (data.get("classes") or {}).values():
        for feature in klass.get("features") or ():
            parameters = feature.get("parameters") or {}
            for declared in parameters.get("always_prepared") or ():
                parts = str(declared).split(":")
                if len(parts) == 3 and parts[1] == "spell" and parts[2]:
                    ids.add(parts[2])
    return ids


def _primitives(values: Any, where: str) -> tuple[str, ...]:
    if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
        raise SystemExit(f"spell gap ledger {where}: missing_primitives must be a string array")
    unknown = [value for value in values if value not in GAP_PRIMITIVES]
    if unknown:
        raise SystemExit(
            f"spell gap ledger {where}: unknown primitive {unknown[0]!r}; "
            "the vocabulary is closed, see GAP_PRIMITIVES",
        )
    return tuple(values)


def _load_gap() -> GapLedger:
    """Read the shipped ledger, refusing anything it cannot vouch for.

    Every failure mode here used to be a silent one across a phase boundary: a
    missing bucket reported "nothing missing" for a whole tier, and a typo'd
    bucket name emptied a slice's roster without a word.
    """

    if not GAP_LEDGER.is_file():
        raise SystemExit(f"spell gap ledger is missing: {GAP_LEDGER}")
    try:
        data = json.loads(GAP_LEDGER.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"spell gap ledger is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise SystemExit("spell gap ledger must be an object")

    raw_buckets = data.get("buckets")
    raw_spells = data.get("spells")
    # 缺省可以是「没有例外」，但写成一个空数组就不是缺省了——那是形状错。
    raw_overrides = data.get("overrides", {})
    if not isinstance(raw_buckets, dict) or not raw_buckets:
        raise SystemExit("spell gap ledger declares no buckets")
    if not isinstance(raw_spells, dict):
        raise SystemExit("spell gap ledger has no spells map")
    if not isinstance(raw_overrides, dict):
        raise SystemExit("spell gap ledger overrides must be an object")

    labels: dict[str, str] = {}
    defaults: dict[str, tuple[str, ...]] = {}
    for slug, entry in raw_buckets.items():
        if not isinstance(entry, dict):
            raise SystemExit(f"spell gap ledger bucket {slug!r} must be an object")
        labels[slug] = str(entry.get("label") or slug)
        defaults[slug] = _primitives(
            entry.get("missing_primitives"), f"bucket {slug!r}",
        )
    if not any(defaults.values()):
        raise SystemExit(
            "spell gap ledger declares no primitive for any bucket; every gap "
            "would read as 'only needs numbers'",
        )

    bucket_of: dict[str, str] = {}
    for spell_id, slug in raw_spells.items():
        if not isinstance(slug, str) or slug not in defaults:
            raise SystemExit(
                f"spell gap ledger puts {spell_id!r} in an undeclared bucket: {slug!r}",
            )
        bucket_of[str(spell_id)] = slug

    overrides: dict[str, tuple[str, ...]] = {}
    for spell_id, values in raw_overrides.items():
        if spell_id not in bucket_of:
            raise SystemExit(
                "spell gap ledger overrides a spell it does not classify: "
                f"{spell_id}",
            )
        overrides[str(spell_id)] = _primitives(values, f"override {spell_id!r}")
    return GapLedger(bucket_of, labels, defaults, overrides)


def _tier(level: int) -> str:
    if level == 0:
        return "0"
    if level <= 3:
        return "1-3"
    if level <= 5:
        return "4-5"
    return "6-9"


def build_report() -> dict[str, Any]:
    spells = _load_spells()
    done = _load_effects()
    catalog_ids = {spell.id for spell in spells}
    ledger = _load_gap()

    # 账本里的 id 必须都在目录里；否则账本与目录已经漂移，覆盖率会算错。
    stray = sorted(set(ledger.bucket_of) - catalog_ids)

    # 特性授予的"法术"（Eldritch Smite）不是目录法术，但它的效果是真实的实现；
    # 不并进来，反向漂移检查会把它误报成"有人改了 id 却只改了一处"。
    known = catalog_ids | _load_feature_spell_ids()
    if stray:
        raise SystemExit(
            "spell gap ledger names spells the catalog does not have: "
            + ", ".join(stray[:5]),
        )

    by_tier: dict[str, dict[str, int]] = {
        tier: {"total": 0, "done": 0} for tier in TIERS
    }
    missing: dict[str, dict[str, list[str]]] = {
        tier: {} for tier in TIERS
    }
    bucket_counts = dict.fromkeys(ledger.defaults, 0)
    primitives: dict[str, int] = {}
    unclassified: list[str] = []
    for spell in spells:
        tier = _tier(spell.level)
        by_tier[tier]["total"] += 1
        if spell.id in done:
            by_tier[tier]["done"] += 1
            continue
        slug = ledger.bucket_of.get(spell.id)
        if slug is None:
            unclassified.append(f"{spell.id} (L{spell.level})")
            continue
        bucket_counts[slug] += 1
        missing[tier].setdefault(ledger.labels[slug], []).append(
            f"{spell.id} (L{spell.level})",
        )
        for primitive in ledger.primitives(spell.id):
            primitives[primitive] = primitives.get(primitive, 0) + 1

    for tier in TIERS:
        for spell_ids in missing[tier].values():
            spell_ids.sort()

    return {
        "totals": {
            "spells": len(spells),
            "with_effects": len(done & known),
            "effects_not_in_catalog": sorted(done - known),
        },
        "by_tier": by_tier,
        "missing": missing,
        "unclassified": sorted(unclassified),
        "buckets": bucket_counts,
        "primitives": dict(sorted(primitives.items(), key=lambda kv: (-kv[1], kv[0]))),
        # 已在账本里、却已经有机械效果的法术：说明这一条落地后没有销账。
        # 它不是覆盖率错误（已落地的不会进缺口清单），但会让「它缺什么」说谎。
        "unsettled": sorted(set(ledger.bucket_of) & done),
    }


def _percent(done: int, total: int) -> str:
    return f"{done / total * 100:>3.0f}%" if total else "  -"


def print_report(report: dict[str, Any]) -> None:
    totals = report["totals"]
    print(
        f"法术 {totals['spells']} 条，其中 {totals['with_effects']} 条有机械效果"
        f"（{_percent(totals['with_effects'], totals['spells'])}）",
    )
    if totals["effects_not_in_catalog"]:
        print("  警告：spell_effects 里有目录没有的 id：" + ", ".join(
            totals["effects_not_in_catalog"],
        ))

    print("\n环阶   法术   已实现   覆盖")
    for tier in TIERS:
        row = report["by_tier"][tier]
        print(
            f"{tier:>4}  {row['total']:>5}  {row['done']:>7}   "
            f"{_percent(row['done'], row['total'])}",
        )

    for tier in TIERS:
        buckets = report["missing"][tier]
        if not buckets:
            continue
        print(f"\n== {tier} 环缺口（按桶）==")
        for name in sorted(buckets, key=lambda key: -len(buckets[key])):
            ids = buckets[name]
            print(f"  {name}（{len(ids)}）")
            print("    " + ", ".join(ids))

    if report["unclassified"]:
        print("\n== 未分类（账本里没有，也不是已实现）==")
        print("  " + ", ".join(report["unclassified"]))

    if report["primitives"]:
        print("\n== 缺口按原语 ==")
        for primitive, count in report["primitives"].items():
            print(f"  {primitive:<18} {count}")

    if report["unsettled"]:
        print(
            "\n未销账（已有机械效果但账本还记着）："
            + ", ".join(report["unsettled"]),
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="机器可读输出")
    parser.add_argument(
        "--check", action="store_true",
        help=f"实现条数低于 {BASELINE_EFFECTS} 时失败（棘轮）",
    )
    args = parser.parse_args(argv)

    report = build_report()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_report(report)

    if args.check:
        actual = report["totals"]["with_effects"]
        if actual < BASELINE_EFFECTS:
            print(
                f"\nspell coverage regressed: {actual} < {BASELINE_EFFECTS}",
                file=sys.stderr,
            )
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

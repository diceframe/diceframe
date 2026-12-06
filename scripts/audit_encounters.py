#!/usr/bin/env python3
"""Price every shipped encounter against a stated party, and compare labels.

The SRD difficulty tiers are numbers; the encounters declare words. This script
prints both, so a mismatch is visible instead of assumed.

Usage:
    python scripts/audit_encounters.py --level 3
    python scripts/audit_encounters.py --level 3 --strict   # non-zero on mismatch
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.rulesets.bundle import RulesetBundleLoader  # noqa: E402
from src.rulesets.dnd2024.encounters import (  # noqa: E402
    DIFFICULTIES,
    load_budget,
    verdict_of,
)
from src.rulesets.dnd2024.monsters.catalog import MonsterCatalog  # noqa: E402

#: References that point at nothing. A preset that cannot be resolved can never
#: start, so this is reported and (under ``--strict``) fails the run.
UNRESOLVED: list[str] = []

#: The content vocabulary is four labels; the budget vocabulary is four tiers.
#: ``beyond`` is not a tier a designer writes, it is what the numbers say when
#: the high budget is exceeded -- so it never matches a label, by design.
LABEL_TO_TIER = {
    "story": "low",
    "standard": "moderate",
    "challenging": "high",
    "lethal": "beyond",
}


def expected_tier(label: str) -> str:
    """Labels may already be budget tiers; accept both vocabularies."""

    if label in DIFFICULTIES:
        return label
    return LABEL_TO_TIER.get(label, "")


def _bundle():
    return RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")


def _catalog(bundle) -> dict[str, dict]:
    entries: dict[str, dict] = {}
    for payload in bundle.list("monster_catalog"):
        for entry in payload.get("entries") or []:
            if isinstance(entry, dict) and entry.get("id"):
                entries[str(entry["id"])] = entry
    return entries


def _roster_for(name: str, enemies: list[dict], catalog: dict) -> list[dict]:
    """Presets reference the monster catalog or inline a block; modules use profiles."""

    roster: list[dict] = []
    for enemy in enemies:
        if not isinstance(enemy, dict):
            continue
        if enemy.get("creature"):
            # {creature: <catalog id>} -> the catalog is the only source of truth.
            target = str(enemy["creature"])
            if target in catalog:
                roster.append({"creature_id": target, "count": 1})
            else:
                print(f"  ! {name}: unresolved creature {target!r}")
                UNRESOLVED.append(f"{name}:{target}")
            continue
        ref = enemy.get("ref")
        if isinstance(ref, dict):
            # {ref: {kind, id}} -> monster:<id> in the same content pack.
            target = str(ref.get("id") or "")
            count = int(enemy.get("count", 1) or 1)
            if target in catalog:
                roster.append({"creature_id": target, "count": count})
            else:
                print(f"  ! {name}: unresolved creature ref {target!r}")
                UNRESOLVED.append(f"{name}:{target}")
            continue
        if "creature_id" in enemy:
            roster.append(enemy)
            continue
        if "profile_id" in enemy or "cr" in enemy or "xp" in enemy:
            # 内联档案：保留 cr/xp，交给计价器；id 是实例 id，不是目录键。
            roster.append({k: v for k, v in enemy.items() if k != "id"})
    return roster


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--level", type=int, required=True, help="assumed party level")
    parser.add_argument("--size", type=int, default=4, help="assumed party size (default 4)")
    parser.add_argument(
        "--strict", action="store_true",
        help="exit non-zero when a declared label disagrees with the numbers",
    )
    args = parser.parse_args()
    levels = tuple([args.level] * max(1, args.size))

    bundle = _bundle()
    budget = load_budget(bundle)
    catalog = _catalog(bundle)

    rows: list[tuple[str, str, str, int, bool]] = []
    for payload in bundle.list("encounter_catalog"):
        for preset in payload.get("presets") or []:
            if not isinstance(preset, dict):
                continue
            roster = _roster_for(str(preset.get("id")), preset.get("enemies") or [], catalog)
            verdict = verdict_of(roster, levels, budget, catalog)
            rows.append((
                str(preset.get("id")), str(preset.get("difficulty") or ""),
                verdict.difficulty, verdict.xp, verdict.blocked,
            ))
    for payload in bundle.list("encounter_profile"):
        roster = _roster_for(
            str(payload.get("encounter_id")), payload.get("enemies") or [], catalog,
        )
        verdict = verdict_of(roster, levels, budget, catalog)
        rows.append((
            str(payload.get("encounter_id")), str(payload.get("difficulty") or ""),
            verdict.difficulty, verdict.xp, verdict.blocked,
        ))

    party = f"{args.size} x level {args.level}"
    print(f"Encounter audit for {party}")
    print(f"  thresholds: {budget.thresholds(levels)}")
    print(f"  {'encounter':<28} {'declared':<12} {'computed':<10} {'xp':>7}  verdict")
    mismatches = 0
    for name, declared, computed, xp, blocked in rows:
        expected = expected_tier(declared)
        same = expected == computed
        if not same:
            mismatches += 1
        verdict = "REFUSE" if blocked else ("ok" if same else "mismatch")
        print(f"  {name:<28} {declared or '-':<12} {computed:<10} {xp:>7}  {verdict}")
    if not rows:
        print("  (no encounters in this bundle)")
    if mismatches:
        print(f"\n{mismatches} encounter(s) disagree with their declared difficulty.")
    if UNRESOLVED:
        print(f"\n{len(UNRESOLVED)} unresolved creature reference(s):")
        for item in UNRESOLVED:
            print(f"  - {item}")
    if args.strict and (mismatches or UNRESOLVED):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

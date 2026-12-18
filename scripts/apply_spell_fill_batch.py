"""Apply a reviewed batch of spell_effects rows and settle every ledger in one go.

Landing a spell by hand touches six places: the effect row, the gap ledger, the
coverage ratchet, the shipped-count assertion, the proposals snapshot -- and,
since ``--check`` mirrors prose, the regeneration step.  Missing one leaves a
red CI or, worse, a ledger that still claims the spell is missing.  This script
turns that bookkeeping into one reviewed manifest:

    python scripts/plan_spell_fills.py --spell <id>   # read the worksheet
    # write a manifest: {"spell_effects": {"<id>": {...}}}
    python scripts/apply_spell_fill_batch.py batch.json --check
    python scripts/apply_spell_fill_batch.py batch.json --apply

``--check`` validates the manifest against the catalogs and shape table without
touching a file.  ``--apply`` also rewrites the four files, regenerates the
proposal snapshot, reloads the bundle, and runs both ``--check`` ratchets --
rolling every file back if any of those fail.  It never invents keys: an effect
outside its mode's shape is rejected here exactly as the loader would reject it.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.rulesets.dnd2024.combat.spell_shapes import SPELL_MODE_SHAPES  # noqa: E402

CONTENT = "templates/rulesets/dnd2024_srd/content"
SPELL_CATALOG = f"{CONTENT}/spell_catalogs/srd_spells.json"
GAP_LEDGER = f"{CONTENT}/spell_catalogs/spell_gap.json"
COMBAT_CATALOG = f"{CONTENT}/combat_catalogs/srd_combat_core.json"
PROPOSALS = f"{CONTENT}/spell_catalogs/spell_effect_proposals.json"
COVERAGE_SCRIPT = "scripts/spell_coverage.py"
STATE_CARRIERS = "tests/rulesets/test_dnd2024_state_carriers.py"
PROPOSE_SCRIPT = "scripts/propose_spell_effects.py"

_BASELINE_RE = re.compile(r"(^BASELINE_EFFECTS = )\d+", re.MULTILINE)
_COUNT_ASSERT_RE = re.compile(r"(assert len\(catalog\.spell_effects\) == )\d+")


def _read_raw(path: Path) -> str:
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()


def _write_raw(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def _eol(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def insert_effects(catalog_text: str, entries: dict[str, dict[str, Any]]) -> str:
    """Append the entries at the end of the ``spell_effects`` object, verbatim.

    The catalog mixes one-line and multi-line rows; rewriting it through
    ``json.dumps`` would reformat every existing line.  Instead the new rows are
    spliced in before the closing brace, keeping the current rows byte-for-byte
    and matching the file's own newline style.
    """

    eol = _eol(catalog_text)
    lines = catalog_text.splitlines(keepends=True)
    start = next(
        (i for i, line in enumerate(lines) if re.match(r'^  "spell_effects": \{\s*$', line)),
        None,
    )
    if start is None:
        raise ValueError("combat catalog has no spell_effects object")
    end = next(
        (j for j in range(start + 1, len(lines)) if re.match(r"^  \},?\s*$", lines[j])),
        None,
    )
    if end is None:
        raise ValueError("combat catalog spell_effects object is not closed")
    last = end - 1
    while last > start and not lines[last].strip():
        last -= 1
    if last <= start:
        raise ValueError("combat catalog spell_effects object is empty")
    if not lines[last].rstrip("\r\n").endswith(","):
        stripped = lines[last].rstrip("\r\n")
        lines[last] = stripped + "," + lines[last][len(lines[last].rstrip("\r\n")):]
    rows = [
        f'    "{spell_id}": {json.dumps(effect, ensure_ascii=False)}'
        for spell_id, effect in entries.items()
    ]
    inserted = [row + "," + eol for row in rows[:-1]] + [rows[-1] + eol]
    lines[end:end] = inserted
    return "".join(lines)


def ledger_without(ledger: dict[str, Any], ids: set[str]) -> dict[str, Any]:
    """The ledger with ``ids`` removed from both ``spells`` and ``overrides``."""

    updated = json.loads(json.dumps(ledger))
    spells = updated.get("spells") or {}
    for spell_id in ids:
        spells.pop(spell_id, None)
    overrides = updated.get("overrides")
    if isinstance(overrides, dict):
        for spell_id in ids:
            overrides.pop(spell_id, None)
        if not overrides:
            updated.pop("overrides", None)
    return updated


def bump_baseline(coverage_text: str, count: int) -> str:
    updated, replaced = _BASELINE_RE.subn(rf"\g<1>{count}", coverage_text)
    if replaced != 1:
        raise ValueError(f"expected one BASELINE_EFFECTS line, found {replaced}")
    return updated


def bump_count_assert(test_text: str, count: int) -> str:
    updated, replaced = _COUNT_ASSERT_RE.subn(rf"\g<1>{count}", test_text)
    if replaced != 1:
        raise ValueError(f"expected one spell_effects count assertion, found {replaced}")
    return updated


def validate_manifest(
    manifest: Any, *, spells: dict[str, Any], effects: dict[str, Any], ledger: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Return the manifest's entries or raise ``ValueError`` with the first problem."""

    if not isinstance(manifest, dict):
        raise ValueError("manifest must be a JSON object")
    entries = manifest.get("spell_effects")
    if not isinstance(entries, dict) or not entries:
        raise ValueError('manifest needs a non-empty "spell_effects" object')
    known_spells = set(spells)
    settled = set(effects)
    missing_ledger = set(ledger.get("spells") or {})
    for spell_id, effect in entries.items():
        if not isinstance(spell_id, str) or spell_id not in known_spells:
            raise ValueError(f"unknown spell id: {spell_id!r}")
        if spell_id in settled:
            raise ValueError(f"spell already has a spell_effect: {spell_id}")
        if spell_id not in missing_ledger:
            raise ValueError(
                f"spell is not in the gap ledger (already settled?): {spell_id}",
            )
        if not isinstance(effect, dict) or not isinstance(effect.get("mode"), str):
            raise ValueError(f"{spell_id}: effect must be an object with a mode")
        mode = effect["mode"]
        shape = SPELL_MODE_SHAPES.get(mode)
        if shape is None:
            raise ValueError(f"{spell_id}: unknown mode {mode!r}")
        unsupported = sorted(set(effect) - shape.keys)
        if unsupported:
            raise ValueError(
                f"{spell_id}: field(s) {', '.join(unsupported)} not in {mode} shape",
            )
        absent = sorted(shape.required - set(effect))
        if absent:
            raise ValueError(
                f"{spell_id}: {mode} requires {', '.join(absent)}",
            )
    return entries


def _json_files(root: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    def read(relative: str) -> Any:
        return json.loads(_read_raw(root / relative))

    return (
        read(SPELL_CATALOG),
        read(COMBAT_CATALOG),
        read(GAP_LEDGER),
        read(PROPOSALS),
    )


def _verify_bundle(root: Path) -> None:
    from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
    from src.rulesets.dnd2024.runtime import Dnd2024Runtime

    bundle = Dnd2024Runtime().load_bundle("en")
    Dnd2024CombatCatalog.from_bundle(bundle)


def _run_script(root: Path, relative: str, *args: str) -> None:
    result = subprocess.run(
        [sys.executable, str(root / relative), *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        output = (result.stdout + result.stderr).strip()
        raise RuntimeError(f"{relative} {' '.join(args)} failed: {output}")


def apply_manifest(
    manifest: Any, *, root: Path = ROOT, write: bool = False, verify: bool = True,
) -> dict[str, Any]:
    spells_raw, catalog, ledger, proposals_raw = _json_files(root)
    spells = {str(entry["id"]): entry for entry in spells_raw.get("spells") or []}
    effects = catalog.get("spell_effects") or {}
    entries = validate_manifest(manifest, spells=spells, effects=effects, ledger=ledger)
    new_count = len(effects) + len(entries)

    catalog_path = root / COMBAT_CATALOG
    ledger_path = root / GAP_LEDGER
    coverage_path = root / COVERAGE_SCRIPT
    carriers_path = root / STATE_CARRIERS
    originals = {
        catalog_path: _read_raw(catalog_path),
        ledger_path: _read_raw(ledger_path),
        coverage_path: _read_raw(coverage_path),
        carriers_path: _read_raw(carriers_path),
    }
    new_catalog = insert_effects(originals[catalog_path], entries)
    new_ledger = ledger_without(ledger, set(entries))
    new_coverage = bump_baseline(originals[coverage_path], new_count)
    new_carriers = bump_count_assert(originals[carriers_path], new_count)

    summary = {
        "spells": list(entries),
        "added": len(entries),
        "before": len(effects),
        "after": new_count,
        "proposals": len(proposals_raw.get("proposals") or {}),
        "write": bool(write),
    }
    if not write:
        return summary

    proposals_path = root / PROPOSALS
    proposed_original = _read_raw(proposals_path) if proposals_path.is_file() else None
    try:
        _write_raw(catalog_path, new_catalog)
        _write_raw(ledger_path, new_ledger_text(new_ledger, originals[ledger_path]))
        _write_raw(coverage_path, new_coverage)
        _write_raw(carriers_path, new_carriers)
        _run_script(root, PROPOSE_SCRIPT, "--write")
        if verify:
            _verify_bundle(root)
        _run_script(root, "scripts/spell_coverage.py", "--check")
        _run_script(root, PROPOSE_SCRIPT, "--check")
    except Exception:
        for path, text in originals.items():
            _write_raw(path, text)
        if proposed_original is not None:
            _write_raw(proposals_path, proposed_original)
        raise
    return summary


def new_ledger_text(ledger: dict[str, Any], original_text: str) -> str:
    eol = _eol(original_text)
    rendered = json.dumps(ledger, ensure_ascii=False, indent=2) + "\n"
    return rendered.replace("\n", eol)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", help="JSON file with a spell_effects batch")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="validate only")
    mode.add_argument("--apply", action="store_true", help="write files, verify, settle ledger")
    parser.add_argument(
        "--no-verify", action="store_true", help="skip the bundle reload (debugging only)",
    )
    args = parser.parse_args(argv)
    if not args.check and not args.apply:
        parser.error("choose --check or --apply")

    manifest_path = Path(args.manifest)
    if not manifest_path.is_file():
        raise SystemExit(f"manifest not found: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"manifest is not valid JSON: {exc}") from exc

    try:
        summary = apply_manifest(
            manifest, write=bool(args.apply), verify=not args.no_verify,
        )
    except (ValueError, RuntimeError, SystemExit) as exc:
        raise SystemExit(f"batch rejected: {exc}") from exc

    verb = "applied" if args.apply else "checked"
    print(
        f"{verb} {summary['added']} spell(s): {', '.join(summary['spells'])} "
        f"(spell_effects {summary['before']} -> {summary['after']})",
    )
    if args.apply:
        print("proposal snapshot regenerated; bundle reloaded; both ratchets clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

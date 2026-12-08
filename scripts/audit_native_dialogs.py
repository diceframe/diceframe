"""Ratchet audit for native browser dialogs in frontend-v2/src.

Blocks regressions to non-themed, thread-blocking ``window.confirm`` /
``window.alert`` / ``window.prompt`` calls:

- Themed confirmations must use ``useConfirm`` (Promise-based, localized,
  focus-trapped via the Naive Dialog bridge).
- Existing debt is tracked per-file in ``scripts/native_dialogs_baseline.json``
  and may only shrink; both new files and count increases fail the check.

Usage::

    python scripts/audit_native_dialogs.py
    python scripts/audit_native_dialogs.py --write-baseline
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = ROOT / "scripts" / "native_dialogs_baseline.json"

#: Native browser dialogs: ``window.confirm(``, ``window.alert(``, ``window.prompt(``.
NATIVE_DIALOG_RE = re.compile(r"\bwindow\.(?:confirm|alert|prompt)\s*\(")


def scan_native_dialogs(root: Path = ROOT) -> dict[str, int]:
    """Return ``{repo_relative_posix_path: count}`` for files with native dialogs."""
    src_root = root / "frontend-v2" / "src"
    if not src_root.exists():
        return {}
    counts: dict[str, int] = {}
    for path in sorted(src_root.rglob("*")):
        if not path.is_file() or path.suffix not in {".vue", ".ts"}:
            continue
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        matches = len(NATIVE_DIALOG_RE.findall(text))
        if matches > 0:
            counts[rel] = matches
    return counts


def load_baseline(baseline_path: Path = BASELINE_PATH) -> dict[str, int]:
    if not baseline_path.exists():
        return {}
    data = json.loads(baseline_path.read_text(encoding="utf-8"))
    raw = data.get("files", {})
    return {str(k): int(v) for k, v in raw.items()}


def check_regressions(
    current: dict[str, int],
    baseline: dict[str, int],
) -> list[str]:
    """Return human-readable regression descriptions for any new or increased debt."""
    regressions: list[str] = []
    for rel, count in sorted(current.items()):
        allowed = baseline.get(rel, 0)
        if count > allowed:
            regressions.append(
                f"{rel}: native window dialogs increased ({count} > baseline {allowed})"
            )
    return regressions


def main(argv: list[str]) -> int:
    current = scan_native_dialogs(ROOT)
    total = sum(current.values())
    if "--write-baseline" in argv:
        BASELINE_PATH.write_text(
            json.dumps(
                {
                    "note": (
                        "Ratchet: native window.confirm/alert/prompt occurrences per file "
                        "in frontend-v2/src. Only decrease; use useConfirm instead."
                    ),
                    "metric": "native-window-dialog-occurrences",
                    "files": dict(sorted(current.items())),
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        print(
            f"Wrote native dialogs baseline: {total} occurrences across {len(current)} files."
        )
        return 0

    baseline = load_baseline(BASELINE_PATH)
    regressions = check_regressions(current, baseline)
    baseline_total = sum(baseline.values())
    print("Native window dialogs audit:")
    print(f"  native dialogs: now={total} baseline={baseline_total} ({len(current)} files)")
    if regressions:
        for item in regressions:
            print(f"  FAIL: {item}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
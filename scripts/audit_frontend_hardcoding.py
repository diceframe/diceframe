"""Ratchet audit for inline bilingual hardcoding in frontend-v2/src.

Enforces ENGINEERING_RULES.md §10.5:
- Components and feature modules under ``frontend-v2/src`` must not add new
  inline ``zh ? ... : ...`` / ``isZh ? ... : ...`` bilingual ternaries.
- Existing debt is tracked per-file in ``scripts/frontend_hardcoding_baseline.json``
  and may only shrink; both new files and count increases fail the check.

Usage::

    python scripts/audit_frontend_hardcoding.py
    python scripts/audit_frontend_hardcoding.py --write-baseline
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND_SRC = ROOT / "frontend-v2" / "src"
BASELINE_PATH = ROOT / "scripts" / "frontend_hardcoding_baseline.json"

#: Inline bilingual ternary pattern (e.g. ``zh ? '...' : '...'``, ``zh.value ? ...``, ``isZh ? ...``).
INLINE_ZH_TERNARY_RE = re.compile(r"\b(?:zh|isZh|isChinese)(?:\.value)?\s*\?")


def _is_exempt(rel_posix: str, filename: str) -> bool:
    if "/i18n/" in rel_posix:
        return True
    lower = filename.lower()
    if lower == "copy.ts" or lower.endswith("copy.ts"):
        return True
    return False


def scan_frontend_hardcoding(root: Path = ROOT) -> dict[str, int]:
    """Return ``{repo_relative_posix_path: count}`` for files with inline bilingual ternaries."""
    src_root = root / "frontend-v2" / "src"
    if not src_root.exists():
        return {}
    counts: dict[str, int] = {}
    for path in sorted(src_root.rglob("*")):
        if not path.is_file() or path.suffix not in {".vue", ".ts"}:
            continue
        rel = path.relative_to(root).as_posix()
        if _is_exempt(rel, path.name):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        matches = len(INLINE_ZH_TERNARY_RE.findall(text))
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
                f"{rel}: inline bilingual ternaries increased ({count} > baseline {allowed})"
            )
    return regressions


def main(argv: list[str]) -> int:
    current = scan_frontend_hardcoding(ROOT)
    total = sum(current.values())
    if "--write-baseline" in argv:
        BASELINE_PATH.write_text(
            json.dumps(
                {
                    "note": (
                        "ENGINEERING_RULES.md §10.5 ratchet: inline zh/isZh bilingual "
                        "ternary occurrences per file in frontend-v2/src. Only decrease."
                    ),
                    "metric": "inline-zh-ternary-occurrences",
                    "files": dict(sorted(current.items())),
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        print(
            f"Wrote frontend hardcoding baseline: {total} occurrences across {len(current)} files."
        )
        return 0

    baseline = load_baseline(BASELINE_PATH)
    regressions = check_regressions(current, baseline)
    baseline_total = sum(baseline.values())
    print("Frontend inline-hardcoding audit:")
    print(f"  inline zh ternaries: now={total} baseline={baseline_total} ({len(current)} files)")
    if regressions:
        for item in regressions:
            print(f"  FAIL: {item}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""Automated Design-System & Anti-Spaghetti Guardrail for frontend-v3.

Enforces docs/FRONTEND_V3_COLLABORATION_SPEC.md and frontend-v3/DESIGN_SYSTEM.md:
1. Zero forbidden legacy UI/icon/style imports (naive-ui, @vicons, frontend-v2 styles).
2. Zero unscoped <style> blocks in Vue SFCs (prevents global bare-tag CSS leakage).
3. Zero inline bilingual ternaries (e.g. `zh ? '...' : '...'`) in frontend-v3.
4. All standard top-level pages must use `DfPageShell` (only immersive full-viewport
   routes LoginPage, JoinPage, and PlayPage are exempt).
5. Shrink-only single-file line limit: new files <= 500 lines (including new
   features/town/** files); legacy oversized files are locked by FILE_LINE_RATCHET
   (outside town) or the `town_file_lines` table in
   scripts/v3_design_system_baseline.json (may only shrink, never grow).
6. Zero raw Unicode emoji literals in frontend-v3 UI (use lucide-vue-next icons).
7. Generic play/tactical/component code must not import ruleset-specific dnd2024
   modules directly; resolve ruleset UI through features/rulesets/uiRegistry.ts.

Usage::

    python scripts/audit_v3_design_system.py
    python scripts/audit_v3_design_system.py --update-baseline
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
V3_SRC = ROOT / "frontend-v3" / "src"
DEFAULT_BASELINE_PATH = Path(__file__).resolve().parent.parent / "scripts" / "v3_design_system_baseline.json"
BASELINE_PATH = ROOT / "scripts" / "v3_design_system_baseline.json"


def _baseline_path() -> Path:
    """Resolve the baseline file from ROOT unless BASELINE_PATH was explicitly overridden."""
    if BASELINE_PATH != DEFAULT_BASELINE_PATH:
        return BASELINE_PATH
    return Path(ROOT) / "scripts" / "v3_design_system_baseline.json"

FORBIDDEN_IMPORTS = (
    "naive-ui",
    "@vicons/ionicons5",
    "frontend-v2/src/styles",
)

IMMERSIVE_EXEMPT_PAGES = {
    "LoginPage.vue",
    "JoinPage.vue",
    "PlayPage.vue",
}

MAX_NEW_FILE_LINES = 500

# Shrink-only baseline for existing non-town files > 500 lines (i18n dictionary stays exempt).
# When refactoring a file below its limit, lower or remove its entry here.
FILE_LINE_RATCHET: dict[str, int] = {
    "api/types.ts": 602,
    "features/assistant/DfAgentShell.vue": 895,
    "features/play-panels/PlayDeepPanelsModal.vue": 588,
    "features/rulesets/RulesetPlayDrawer.vue": 764,
    "pages/characters/CharactersPage.vue": 854,
    "pages/create/CreatePage.vue": 785,
    "pages/overview/OverviewPage.vue": 665,
    "pages/play/PlayChronicle.vue": 624,
    "pages/play/PlayPage.vue": 805,
    "pages/play/PlaySidebar.vue": 727,
    "pages/play/PlayToolsModals.vue": 574,
    "pages/play/TacticalBoardPanel.vue": 917,
    "pages/plugins/PluginsPage.vue": 658,
    "pages/settings/ExperiencePanes.vue": 611,
    "pages/settings/InfraPanes.vue": 730,
    "pages/settings/ModelsPane.vue": 533,
    "pages/workspace/ContentPages.vue": 694,
    "peer/game/bridge.ts": 638,
    "styles/app.css": 730,
}


def load_town_line_baseline(path: Path | None = None) -> dict[str, int]:
    """Load shrink-only line ceilings for legacy oversized files under features/town/."""
    baseline_path = _baseline_path() if path is None else path
    if not baseline_path.exists():
        return {}
    try:
        raw = json.loads(baseline_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    files = raw.get("town_file_lines") if isinstance(raw, dict) else None
    if not isinstance(files, dict):
        return {}
    loaded: dict[str, int] = {}
    for key, value in files.items():
        try:
            loaded[str(key)] = int(value)
        except (TypeError, ValueError):
            continue
    return loaded


# Shrink-only baseline for existing features/town/** files > 500 lines, loaded from JSON.
# New town files are always capped by MAX_NEW_FILE_LINES.
TOWN_FILE_LINE_RATCHET: dict[str, int] = load_town_line_baseline()

ZH_TERNARY_RE = re.compile(r"\b(?:zh|isZh|isChinese)\s*\?\s*['\"`][^'\"`]*[\u4e00-\u9fff]")
UNSCOPED_STYLE_RE = re.compile(r"<style(?![^>]*\bscoped\b)[^>]*>", re.IGNORECASE)
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF]")
RULESET_BOUNDARY_IMPORT_RE = re.compile(r"""['"]([^'"]*rulesets/dnd2024[^'"]*)['"]""")
RULESET_BOUNDARY_PREFIXES = ("pages/play/", "features/tactical-scene/", "components/")
RULESET_BOUNDARY_ALLOWLIST: set[str] = set()


def is_ruleset_boundary_guarded(rel_src: str) -> bool:
    """Generic play/tactical/UI files must consume ruleset UI via the uiRegistry."""
    if "__tests__" in rel_src or ".spec." in rel_src or rel_src in RULESET_BOUNDARY_ALLOWLIST:
        return False
    return any(rel_src.startswith(prefix) for prefix in RULESET_BOUNDARY_PREFIXES)


def find_ruleset_boundary_imports(text: str) -> list[str]:
    return sorted(set(RULESET_BOUNDARY_IMPORT_RE.findall(text)))


def scan_town_oversized_files() -> dict[str, int]:
    """Return ``{src-relative path: line count}`` for features/town files > MAX_NEW_FILE_LINES."""
    town_root = V3_SRC / "features" / "town"
    if not town_root.exists():
        return {}
    sizes: dict[str, int] = {}
    for path in sorted(town_root.rglob("*")):
        if path.suffix not in {".vue", ".ts", ".css"}:
            continue
        line_count = len(path.read_text(encoding="utf-8").splitlines())
        if line_count > MAX_NEW_FILE_LINES:
            sizes[path.relative_to(V3_SRC).as_posix()] = line_count
    return dict(sorted(sizes.items()))


def build_updated_town_baseline(
    existing: dict[str, int], current: dict[str, int]
) -> dict[str, int]:
    """Apply a shrink-only update to the town line baseline.

    - Lower the ceiling when a listed file shrank (or was not yet at its measured size).
    - Never raise a ceiling for a file that grew.
    - Drop entries for removed files or files back at/below MAX_NEW_FILE_LINES.
    - Never enroll a brand-new oversized file; new town files stay capped at 500 lines.
    """
    updated: dict[str, int] = {}
    for rel, limit in sorted(existing.items()):
        actual = current.get(rel)
        if actual is None:
            continue
        updated[rel] = min(int(limit), actual)
    return updated


def update_town_line_baseline() -> dict[str, int]:
    """Rewrite the town line baseline JSON.

    When the JSON file and baseline table are both absent, this bootstraps the
    baseline by recording every currently oversized town file once. Afterwards it
    applies a shrink-only update: lower shrinking ceilings, drop removed/small
    entries, and never enroll a brand-new oversized town file.
    """
    global TOWN_FILE_LINE_RATCHET
    target = _baseline_path()
    existing = dict(TOWN_FILE_LINE_RATCHET)
    current = scan_town_oversized_files()
    if not existing and not target.exists():
        updated = dict(current)
    else:
        updated = build_updated_town_baseline(existing, current)

    payload: dict[str, object] = {}
    if target.exists():
        try:
            loaded = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                payload = loaded
        except (OSError, ValueError):
            payload = {}
    payload.setdefault(
        "note",
        (
            "Shrink-only baseline for frontend-v3 file line limits. town_file_lines holds "
            "legacy files under features/town/ that exceeded 500 lines when the ratchet was "
            "introduced; new town files stay capped at 500. Lower or drop entries (never "
            "raise); --update-baseline creates the file when absent, then applies shrink-only updates."
        ),
    )
    payload["metric"] = "single-file-line-limit"
    payload["town_file_lines"] = updated
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    TOWN_FILE_LINE_RATCHET = updated
    return updated


def audit() -> list[str]:
    errors: list[str] = []
    if not V3_SRC.exists():
        return [f"Missing directory: {V3_SRC}"]

    for path in sorted(V3_SRC.rglob("*")):
        if path.suffix not in {".vue", ".ts", ".css"}:
            continue
        rel_repo = path.relative_to(ROOT).as_posix()
        rel_src = path.relative_to(V3_SRC).as_posix()
        text = path.read_text(encoding="utf-8")
        line_count = len(text.splitlines())

        for bad in FORBIDDEN_IMPORTS:
            if bad in text:
                errors.append(f"[forbidden-import] {rel_repo} references `{bad}`")

        if path.suffix == ".vue":
            if UNSCOPED_STYLE_RE.search(text):
                errors.append(f"[unscoped-style] {rel_repo} contains an unscoped <style> block")

        if ZH_TERNARY_RE.search(text):
            errors.append(f"[inline-i18n-ternary] {rel_repo} contains an inline bilingual ternary")

        if is_ruleset_boundary_guarded(rel_src):
            for spec in find_ruleset_boundary_imports(text):
                errors.append(
                    f"[ruleset-boundary] {rel_repo} imports `{spec}`; generic play/UI code must "
                    "resolve ruleset UI via `features/rulesets/uiRegistry.ts`"
                )

        # Standard top-level page check (*Page.vue / *Pages.vue)
        if (
            "pages" in path.parts
            and path.suffix == ".vue"
            and (path.name.endswith("Page.vue") or path.name.endswith("Pages.vue"))
            and path.name not in IMMERSIVE_EXEMPT_PAGES
        ):
            if "DfPageShell" not in text:
                errors.append(
                    f"[missing-page-shell] {rel_repo} must wrap its layout in `DfPageShell`"
                )

        # Message dictionaries stay exempt from size and emoji checks.
        if rel_src.startswith("i18n/"):
            continue

        if rel_src.startswith("features/town/"):
            # Town legacy hotspots use the shrink-only town baseline; new town files get the
            # generic 500-line cap. Town still stays exempt from the emoji check.
            limit = TOWN_FILE_LINE_RATCHET.get(rel_src, MAX_NEW_FILE_LINES)
            if line_count > limit:
                errors.append(
                    f"[file-too-large] {rel_repo} has {line_count} lines (limit {limit}); "
                    "split into focused modules"
                )
            continue

        limit = FILE_LINE_RATCHET.get(rel_src, MAX_NEW_FILE_LINES)
        if line_count > limit:
            errors.append(
                f"[file-too-large] {rel_repo} has {line_count} lines (limit {limit}); split into focused components"
            )
        if EMOJI_RE.search(text):
            errors.append(
                f"[forbidden-emoji] {rel_repo} contains raw Unicode emoji; use lucide-vue-next icons"
            )

    return errors


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    unknown = [arg for arg in args if arg != "--update-baseline"]
    if unknown:
        print(
            f"Unknown argument(s): {' '.join(unknown)}\n"
            "Usage: python scripts/audit_v3_design_system.py [--update-baseline]",
            file=sys.stderr,
        )
        return 2
    if "--update-baseline" in args:
        updated = update_town_line_baseline()
        total = sum(updated.values())
        print(
            f"Updated V3 town line baseline: {len(updated)} file(s), "
            f"{total} total line ceiling(s) recorded in {_baseline_path().name}."
        )
        return 0
    errors = audit()
    if errors:
        print(f"frontend-v3 Design System Audit FAILED ({len(errors)} violation(s)):")
        for err in errors:
            print(f"  - {err}")
        return 1
    file_count = sum(1 for p in V3_SRC.rglob("*") if p.suffix in {".vue", ".ts", ".css"})
    print(f"frontend-v3 Design System Audit OK ({file_count} files verified, 0 violations)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

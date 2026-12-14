#!/usr/bin/env python3
"""Automated Design-System & Anti-Spaghetti Guardrail for frontend-v3.

Enforces docs/FRONTEND_V3_COLLABORATION_SPEC.md:
1. Zero forbidden legacy UI/icon/style imports (naive-ui, @vicons, frontend-v2 styles).
2. Zero unscoped <style> blocks in Vue SFCs (prevents global bare-tag CSS leakage).
3. Zero inline bilingual ternaries (e.g. `zh ? '...' : '...'`) in frontend-v3.
4. All standard top-level pages must use `DfPageShell` (only immersive full-viewport
   routes LoginPage, JoinPage, and PlayPage are exempt).
5. Shrink-only single-file line limit: new files <= 500 lines; legacy oversized files
   locked by FILE_LINE_RATCHET (may only shrink, never grow).
6. Zero raw Unicode emoji literals in frontend-v3 UI (use lucide-vue-next icons).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
V3_SRC = ROOT / "frontend-v3" / "src"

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

# Shrink-only baseline for existing files > 500 lines (outside features/town/ & i18n dictionary).
# When refactoring a file below its limit, lower or remove its entry here.
FILE_LINE_RATCHET: dict[str, int] = {
    "api/endpoints.ts": 989,
    "api/types.ts": 602,
    "features/assistant/DfAgentShell.vue": 907,
    "features/play-panels/PlayDeepPanelsModal.vue": 588,
    "features/rulesets/RulesetPlayDrawer.vue": 764,
    "pages/characters/CharactersPage.vue": 854,
    "pages/create/CreatePage.vue": 785,
    "pages/lorebook/LorebookPage.vue": 913,
    "pages/overview/OverviewPage.vue": 928,
    "pages/play/PlayChronicle.vue": 624,
    "pages/play/PlayPage.vue": 1111,
    "pages/play/PlaySidebar.vue": 727,
    "pages/play/PlayTableHubModal.vue": 530,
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

ZH_TERNARY_RE = re.compile(r"\b(?:zh|isZh|isChinese)\s*\?\s*['\"`][^'\"`]*[\u4e00-\u9fff]")
UNSCOPED_STYLE_RE = re.compile(r"<style(?![^>]*\bscoped\b)[^>]*>", re.IGNORECASE)
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF]")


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

        # File-size anti-spaghetti ratchet & emoji ban (excluding ported town engine & i18n dictionary)
        if not rel_src.startswith("features/town/") and rel_src != "lib/v3Messages.ts":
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


def main() -> int:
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

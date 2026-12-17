"""CI wrapper for ``scripts/audit_v3_design_system.py`` (docs/FRONTEND_V3_COLLABORATION_SPEC.md).

Until now the v3 design-system audit was the only audit in the repo with no pytest
wrapper: ``audit_architecture``, ``audit_frontend_hardcoding`` and ``audit_localization``
all run on every PR through the backend shards, while ``audit:ui`` only ever ran when a
human remembered to type it. This module closes that gap the same way
``tests/architecture/test_audit_guards.py`` does, and additionally pins the audit's known
blind spots so that widening *or* narrowing an exemption has to show up in a diff.

Enforces:
1. The real tree passes ``audit()`` with zero violations.
2. ``FILE_LINE_RATCHET`` has no stale entry (a dead allowance silently keeps a
   removed file's budget alive) and behaves shrink-only.
3. The four machine-checked rules actually fire (imports, unscoped style, emoji,
   page shell, size).
4. The documented gaps stay documented: exempt trees, the emoji code-point range,
   the ternary regex shape, and the directory-based page-shell scan. If one is
   closed, its guard fails and §四 of the spec must be updated in the same change.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import scripts.audit_v3_design_system as audit_v3


# ---------------------------------------------------------------- real repository


def test_repo_passes_v3_design_audit() -> None:
    violations = audit_v3.audit()
    assert violations == [], "frontend-v3 audit failed:\n" + "\n".join(violations)


def test_line_ratchet_entries_are_not_stale() -> None:
    """Every grandfathered file must still exist; stale entries mask future growth."""
    stale = [rel for rel in audit_v3.FILE_LINE_RATCHET if not (audit_v3.V3_SRC / rel).exists()]
    assert not stale, f"FILE_LINE_RATCHET references missing files: {stale}"


def test_immersive_exemptions_match_real_files() -> None:
    """Exemptions are keyed by file name, so a renamed page silently frees a rule."""
    found = {p.name for p in audit_v3.V3_SRC.rglob("*.vue")}
    ghost = sorted(audit_v3.IMMERSIVE_EXEMPT_PAGES - found)
    assert not ghost, f"IMMERSIVE_EXEMPT_PAGES lists non-existent files: {ghost}"


# ------------------------------------------------------------------------- sandbox


@pytest.fixture()
def v3_src(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    src = tmp_path / "frontend-v3" / "src"
    src.mkdir(parents=True)
    monkeypatch.setattr(audit_v3, "ROOT", tmp_path)
    monkeypatch.setattr(audit_v3, "V3_SRC", src)
    monkeypatch.setattr(audit_v3, "FILE_LINE_RATCHET", {})
    return src


def _write(src: Path, rel: str, *, lines: int = 5, body: str = "") -> Path:
    pad = ["<script setup lang=\"ts\">"] if rel.endswith(".vue") else ["// pad"]
    return _put(src, rel, "\n".join(pad * lines) + body)


def _put(src: Path, rel: str, text: str) -> Path:
    path = src / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _kinds(errors: list[str]) -> list[str]:
    return sorted(e.split("]")[0].lstrip("[") for e in errors)


# ------------------------------------------------------------------ rules that fire


def test_new_business_file_over_limit_fails(v3_src: Path) -> None:
    _write(v3_src, "pages/settings/NewCard.vue", lines=audit_v3.MAX_NEW_FILE_LINES + 1)
    assert "file-too-large" in _kinds(audit_v3.audit())


def test_listed_file_passes_at_its_baseline_and_fails_once_lowered(
    v3_src: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _write(v3_src, "pages/settings/Legacy.vue", lines=600)
    size = len(path.read_text(encoding="utf-8").splitlines())
    monkeypatch.setattr(audit_v3, "FILE_LINE_RATCHET", {"pages/settings/Legacy.vue": size})
    assert audit_v3.audit() == []
    monkeypatch.setattr(audit_v3, "FILE_LINE_RATCHET", {"pages/settings/Legacy.vue": size - 1})
    assert "file-too-large" in _kinds(audit_v3.audit())


@pytest.mark.parametrize(
    ("needle", "label"),
    [
        ("import { NButton } from 'naive-ui'", "naive-ui"),
        ("import { Home } from '@vicons/ionicons5'", "@vicons/ionicons5"),
        ("import '../../frontend-v2/src/styles/base.css'", "frontend-v2/src/styles"),
    ],
)
def test_forbidden_imports_are_caught(v3_src: Path, needle: str, label: str) -> None:
    _write(v3_src, "pages/settings/Import.vue", lines=2, body="\n" + needle + "\n</script>")
    assert "forbidden-import" in _kinds(audit_v3.audit()), label


def test_unscoped_style_fails_scoped_passes(v3_src: Path) -> None:
    _put(v3_src, "pages/settings/Bad.vue", "<style>.a { color: red }</style>")
    assert "unscoped-style" in _kinds(audit_v3.audit())
    _put(v3_src, "pages/settings/Bad.vue", "<style scoped>.a { color: red }</style>")
    assert audit_v3.audit() == []


def test_inline_bilingual_ternary_is_caught(v3_src: Path) -> None:
    _write(v3_src, "pages/settings/I18n.vue", lines=2, body="\nconst x = zh ? '中文名' : 'Name'\n")
    assert "inline-i18n-ternary" in _kinds(audit_v3.audit())


def test_page_shell_rule_fires_for_plain_page(v3_src: Path) -> None:
    _write(v3_src, "pages/settings/OrphanPage.vue", lines=3)
    assert "missing-page-shell" in _kinds(audit_v3.audit())
    _put(v3_src, "pages/settings/OrphanPage.vue", "<template><DfPageShell /></template>")
    assert audit_v3.audit() == []


def test_emoji_in_policed_file_fails(v3_src: Path) -> None:
    _write(v3_src, "pages/settings/Smile.vue", lines=2, body="\nconst s = '\U0001F600'\n")
    assert "forbidden-emoji" in _kinds(audit_v3.audit())


# --------------------------------------------------------- gaps, pinned on purpose
# Each of these asserts today's *weak* behaviour. Making the audit stronger turns the
# matching test red on purpose: update §四 / §一.3 of the spec in the same change.


def test_gap_town_tree_is_exempt_from_size_and_emoji(v3_src: Path) -> None:
    """``features/town/**`` carries ~48% of v3 source and is unchecked for both
    file size and emoji (§一.3, T-2)."""
    _put(
        v3_src,
        "features/town/Huge.vue",
        "<script setup>const s = '\U0001F600'</script>\n" + "// pad\n" * 4000,
    )
    assert audit_v3.audit() == []


def test_gap_message_dictionary_is_exempt(v3_src: Path) -> None:
    """``i18n/**`` hosts standalone 5-locale catalogs and is exempt from size/emoji checks (§一.3, §四)."""
    _write(v3_src, "i18n/index.ts", lines=audit_v3.MAX_NEW_FILE_LINES + 100)
    assert audit_v3.audit() == []


def test_repo_passes_v3_locales_audit() -> None:
    """Standalone 5-locale JSON catalogs pass parity and static t('...') key checks."""
    import scripts.audit_v3_locales as audit_v3_locales

    violations, checked = audit_v3_locales.audit()
    assert violations == [], "frontend-v3 locales audit failed:\n" + "\n".join(violations)
    assert checked > 0


def test_gap_emoji_outside_checked_range_passes(v3_src: Path) -> None:
    """The regex spans U+1F300-U+1FAFF, so ✅ (U+2705) and ⚠ (U+26A0) slip through."""
    _write(v3_src, "pages/settings/Check.vue", lines=2, body="\nconst s = '\u2705 \u26a0'\n")
    assert audit_v3.audit() == []


def test_gap_reversed_ternary_passes(v3_src: Path) -> None:
    """The regex needs zh-ish names *and* Chinese in the first branch."""
    _write(
        v3_src,
        "pages/settings/Sneaky.vue",
        lines=2,
        body="\nconst s = lang === 'zh' ? 'Name' : '中文名'\n",
    )
    assert audit_v3.audit() == []


def test_gap_page_under_features_bypasses_shell_rule(v3_src: Path) -> None:
    """The scan is keyed on the directory name, not the route table (§一.1, T-2)."""
    _write(v3_src, "features/rulesets/EntryPage.vue", lines=3)
    assert audit_v3.audit() == []


def test_gap_audit_scans_only_frontend_v3(v3_src: Path) -> None:
    """`audit_frontend_hardcoding.py` walks frontend-v2/src, so nothing covers v3 i18n
    beyond the single narrow ternary regex asserted above."""
    assert audit_v3.V3_SRC.name == "src"
    assert audit_v3.V3_SRC.parent.name == "frontend-v3"

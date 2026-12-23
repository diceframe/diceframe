"""CI wrapper for ``scripts/audit_v3_design_system.py`` (docs/FRONTEND_V3_COLLABORATION_SPEC.md).

Until now the v3 design-system audit was the only audit in the repo with no pytest
wrapper: ``audit_architecture``, ``audit_frontend_hardcoding`` and ``audit_localization``
all run on every PR through the backend shards, while ``audit:ui`` only ever ran when a
human remembered to type it. This module closes that gap the same way
``tests/architecture/test_audit_guards.py`` does, and additionally pins the audit's known
blind spots so that widening *or* narrowing an exemption has to show up in a diff.

Enforces:
1. The real tree passes ``audit()`` with zero violations.
2. ``FILE_LINE_RATCHET`` (non-town), the town line baseline and the counted-debt
   baseline have no stale entry (a dead allowance silently keeps a removed/shrunk
   file's budget alive) and behave shrink-only; ``--update-baseline`` never raises
   an existing ceiling or enrolls a new town file.
3. Baseline files fail closed: existing-but-malformed JSON or invalid types make
   both the audit and ``--update-baseline`` exit non-zero without rewriting files.
4. The machine-checked rules actually fire (imports, unscoped style, emoji,
   page shell, size, town size, counted design debt).
5. The documented gaps stay documented: exempt trees, the emoji code-point range,
   the ternary regex shape, and the directory-based page-shell scan. If one is
   closed, its guard fails and §四 of the spec must be updated in the same change.
"""

from __future__ import annotations

import json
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


def test_town_line_ratchet_entries_are_not_stale() -> None:
    """Town entries must point at existing oversized files with ceilings above the generic cap."""
    assert audit_v3.TOWN_FILE_LINE_RATCHET, "town line baseline must not be empty"
    stale: list[str] = []
    for rel, limit in audit_v3.TOWN_FILE_LINE_RATCHET.items():
        path = audit_v3.V3_SRC / rel
        if not path.exists():
            stale.append(rel)
            continue
        size = len(path.read_text(encoding="utf-8").splitlines())
        if size <= audit_v3.MAX_NEW_FILE_LINES:
            stale.append(f"{rel} (now {size} lines, no longer oversized)")
        if limit <= audit_v3.MAX_NEW_FILE_LINES:
            stale.append(f"{rel} (limit {limit} <= {audit_v3.MAX_NEW_FILE_LINES})")
    assert not stale, f"town line baseline has stale entries: {stale}"


def test_debt_baseline_covers_every_counted_metric() -> None:
    """Every implemented counted-debt metric must have a committed shrink-only ceiling."""
    missing = sorted(set(audit_v3.COUNTED_DEBT_METRICS) - set(audit_v3.DEBT_RATCHET))
    assert not missing, f"counted debt metrics missing from baseline: {missing}"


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
    monkeypatch.setattr(audit_v3, "TOWN_FILE_LINE_RATCHET", {})
    monkeypatch.setattr(audit_v3, "DEBT_RATCHET", {})
    monkeypatch.setattr(
        audit_v3,
        "BASELINE_PATH",
        tmp_path / "scripts" / "v3_design_system_baseline.json",
    )
    monkeypatch.setattr(
        audit_v3,
        "DEBT_BASELINE_PATH",
        tmp_path / "scripts" / "v3_design_system_debt_baseline.json",
    )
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


def test_new_town_file_over_limit_fails(v3_src: Path) -> None:
    _write(v3_src, "features/town/NewFeature.ts", lines=audit_v3.MAX_NEW_FILE_LINES + 1)
    assert "file-too-large" in _kinds(audit_v3.audit())


def test_new_town_file_at_generic_limit_passes(v3_src: Path) -> None:
    _write(v3_src, "features/town/NewFeature.ts", lines=audit_v3.MAX_NEW_FILE_LINES)
    assert audit_v3.audit() == []


def test_listed_town_file_passes_at_baseline_and_fails_on_growth_or_lowered_ceiling(
    v3_src: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rel = "features/town/LegacyTown.vue"
    path = _write(v3_src, rel, lines=700)
    size = len(path.read_text(encoding="utf-8").splitlines())
    monkeypatch.setattr(audit_v3, "TOWN_FILE_LINE_RATCHET", {rel: size})
    assert audit_v3.audit() == []

    _write(v3_src, rel, lines=size + 1)
    assert "file-too-large" in _kinds(audit_v3.audit())

    _write(v3_src, rel, lines=size)
    monkeypatch.setattr(audit_v3, "TOWN_FILE_LINE_RATCHET", {rel: size - 1})
    assert "file-too-large" in _kinds(audit_v3.audit())


def test_update_baseline_is_shrink_only_and_never_enrolls_new_files(
    v3_src: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shrunk = "features/town/Shrunk.ts"
    grown = "features/town/Grown.ts"
    small = "features/town/Small.ts"
    removed = "features/town/Removed.ts"
    brand_new = "features/town/BrandNew.ts"

    _write(v3_src, shrunk, lines=600)
    _write(v3_src, grown, lines=700)
    _write(v3_src, small, lines=audit_v3.MAX_NEW_FILE_LINES)
    _write(v3_src, brand_new, lines=900)
    monkeypatch.setattr(
        audit_v3,
        "TOWN_FILE_LINE_RATCHET",
        {shrunk: 650, grown: 680, small: 600, removed: 800},
    )

    assert audit_v3.main(["--update-baseline"]) == 0

    data = json.loads(audit_v3.BASELINE_PATH.read_text(encoding="utf-8"))
    assert data["metric"] == "single-file-line-limit"
    assert isinstance(data["note"], str) and data["note"]
    # Shrunk ceiling lowered; grown ceiling kept (not raised); small/removed dropped; new not enrolled.
    assert data["town_file_lines"] == {grown: 680, shrunk: 600}
    assert audit_v3.TOWN_FILE_LINE_RATCHET == {grown: 680, shrunk: 600}

    # Grown entry still fails at its old ceiling, and the brand-new town file fails at 500.
    kinds = _kinds(audit_v3.audit())
    assert kinds.count("file-too-large") == 2

    # Idempotent on the updated baseline.
    assert audit_v3.main(["--update-baseline"]) == 0
    data2 = json.loads(audit_v3.BASELINE_PATH.read_text(encoding="utf-8"))
    assert data2["town_file_lines"] == {grown: 680, shrunk: 600}


def test_unknown_cli_argument_is_rejected(v3_src: Path) -> None:
    assert audit_v3.main(["--bogus"]) == 2


def test_update_baseline_bootstraps_missing_file_once(v3_src: Path) -> None:
    _write(v3_src, "features/town/First.ts", lines=700)
    _write(v3_src, "features/town/Small.ts", lines=audit_v3.MAX_NEW_FILE_LINES)
    assert audit_v3.main(["--update-baseline"]) == 0
    data = json.loads(audit_v3.BASELINE_PATH.read_text(encoding="utf-8"))
    assert data["town_file_lines"] == {"features/town/First.ts": 700}

    # Once the file exists, a brand-new oversized file is not enrolled.
    _write(v3_src, "features/town/Second.ts", lines=900)
    assert audit_v3.main(["--update-baseline"]) == 0
    data2 = json.loads(audit_v3.BASELINE_PATH.read_text(encoding="utf-8"))
    assert data2["town_file_lines"] == {"features/town/First.ts": 700}


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        "[]",
        '{"metric": "single-file-line-limit"}',
        '{"town_file_lines": []}',
        '{"town_file_lines": {"features/town/A.ts": 0}}',
        '{"town_file_lines": {"features/town/A.ts": -5}}',
        '{"town_file_lines": {"features/town/A.ts": "600"}}',
        '{"town_file_lines": {"features/town/A.ts": true}}',
    ],
)
def test_malformed_town_baseline_fails_closed_without_rewriting(
    v3_src: Path, content: str
) -> None:
    audit_v3.BASELINE_PATH.parent.mkdir(parents=True, exist_ok=True)
    audit_v3.BASELINE_PATH.write_text(content, encoding="utf-8")
    _write(v3_src, "features/town/First.ts", lines=700)

    with pytest.raises(audit_v3.BaselineError):
        audit_v3.load_town_line_baseline()

    assert audit_v3.main(["--update-baseline"]) != 0
    assert audit_v3.BASELINE_PATH.read_text(encoding="utf-8") == content
    assert audit_v3.main([]) != 0
    assert audit_v3.BASELINE_PATH.read_text(encoding="utf-8") == content


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        "[]",
        '{"metric": "counted-design-debt"}',
        '{"debt_counts": []}',
        '{"debt_counts": {"raw-button": -1}}',
        '{"debt_counts": {"raw-button": "5"}}',
        '{"debt_counts": {"raw-button": true}}',
    ],
)
def test_malformed_debt_baseline_fails_closed_without_rewriting(
    v3_src: Path, content: str
) -> None:
    audit_v3.DEBT_BASELINE_PATH.parent.mkdir(parents=True, exist_ok=True)
    audit_v3.DEBT_BASELINE_PATH.write_text(content, encoding="utf-8")
    _put(v3_src, "components/Widget.vue", '<template><button type="button">Go</button></template>\n')

    with pytest.raises(audit_v3.BaselineError):
        audit_v3.load_debt_baseline()

    assert audit_v3.main(["--update-baseline"]) != 0
    assert audit_v3.DEBT_BASELINE_PATH.read_text(encoding="utf-8") == content
    assert audit_v3.main([]) != 0
    assert audit_v3.DEBT_BASELINE_PATH.read_text(encoding="utf-8") == content


def test_update_baseline_does_not_rewrite_when_other_baseline_is_malformed(
    v3_src: Path,
) -> None:
    _write(v3_src, "features/town/First.ts", lines=700)
    town_content = '{"metric": "single-file-line-limit", "town_file_lines": {}}'
    audit_v3.BASELINE_PATH.parent.mkdir(parents=True, exist_ok=True)
    audit_v3.BASELINE_PATH.write_text(town_content, encoding="utf-8")
    audit_v3.DEBT_BASELINE_PATH.parent.mkdir(parents=True, exist_ok=True)
    audit_v3.DEBT_BASELINE_PATH.write_text("{broken", encoding="utf-8")

    assert audit_v3.main(["--update-baseline"]) != 0
    assert audit_v3.BASELINE_PATH.read_text(encoding="utf-8") == town_content
    assert audit_v3.DEBT_BASELINE_PATH.read_text(encoding="utf-8") == "{broken"


def test_counted_debt_raw_control_ceiling_passes_then_fails_when_exceeded(
    v3_src: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _put(
        v3_src,
        "components/Widget.vue",
        "<template>\n"
        "  <!-- <button type=\"button\">commented</button> -->\n"
        "  <DfButton><button type=\"button\">Go</button></DfButton>\n"
        "</template>\n"
        "<script setup lang=\"ts\">\nconst html = \"<input>\"\n</script>\n",
    )
    measured = audit_v3.scan_counted_debt()
    assert measured["raw-button"] == 1
    assert measured["raw-input"] == 0

    monkeypatch.setattr(audit_v3, "DEBT_RATCHET", dict(measured))
    assert audit_v3.audit() == []

    _put(
        v3_src,
        "components/Widget.vue",
        '<template><button type="button">Go</button><button type="button">Stop</button></template>\n',
    )
    errors = audit_v3.audit()
    assert any(e.startswith("[design-debt] raw-button") for e in errors)


def test_counted_debt_overlay_zindex_color_and_icon_rules(v3_src: Path) -> None:
    _put(
        v3_src,
        "components/Overlay.vue",
        '<template><Teleport to="body"><div class="fixed inset-0 z-[12]">'
        '<button type="button"><X class="h-4 w-4" /></button></div></Teleport></template>\n',
    )
    _put(
        v3_src,
        "components/Tokens.vue",
        '<template><div class="z-[var(--z-modal)] bg-[#090b10] text-[rgb(1,2,3)]">'
        '<button type="button" aria-label="Close"><X /></button>'
        '<button type="button">Save</button></div></template>\n',
    )
    _put(
        v3_src,
        "features/map/MapGraph.vue",
        '<template><svg><rect fill="#123456" />'
        '<button type="button"><X /></button></svg></template>\n',
    )
    _put(
        v3_src,
        "components/ScriptColor.vue",
        "<template><div>ok</div></template>\n"
        "<script setup lang=\"ts\">\nconst c = '#abcdef'\n</script>\n",
    )
    _put(
        v3_src,
        "components/CommentOnly.vue",
        '<template><!-- <button type="button"><X /></button> -->'
        '<DfButton><button type="button"><X /></button></DfButton></template>\n',
    )

    measured = audit_v3.scan_counted_debt()
    assert measured["hand-rolled-overlays"] == 1
    assert measured["arbitrary-z-index"] == 1
    assert measured["hardcoded-colors"] == 2
    assert measured["icon-buttons-missing-label"] == 3
    assert measured["raw-button"] == 5


def test_debt_baseline_update_is_shrink_only_and_never_raises(v3_src: Path) -> None:
    widget = "components/Widget.vue"
    _put(
        v3_src,
        widget,
        '<template>' + '<button type="button">x</button>' * 5 + "</template>\n",
    )
    audit_v3.DEBT_BASELINE_PATH.parent.mkdir(parents=True, exist_ok=True)
    audit_v3.DEBT_BASELINE_PATH.write_text(
        json.dumps({"metric": "counted-design-debt", "debt_counts": {"raw-button": 3}}),
        encoding="utf-8",
    )

    assert audit_v3.main(["--update-baseline"]) == 0
    data = json.loads(audit_v3.DEBT_BASELINE_PATH.read_text(encoding="utf-8"))
    assert data["metric"] == "counted-design-debt"
    assert isinstance(data["note"], str) and data["note"]
    # Existing key never raised even though measured (5) exceeds it.
    assert data["debt_counts"]["raw-button"] == 3
    # Newly introduced metric keys bootstrap from their measured count.
    assert data["debt_counts"]["raw-select"] == 0
    assert any(e.startswith("[design-debt] raw-button") for e in audit_v3.audit())

    _put(
        v3_src,
        widget,
        '<template><button type="button">x</button><button type="button">y</button></template>\n',
    )
    assert audit_v3.main(["--update-baseline"]) == 0
    data2 = json.loads(audit_v3.DEBT_BASELINE_PATH.read_text(encoding="utf-8"))
    assert data2["debt_counts"]["raw-button"] == 2
    assert audit_v3.audit() == []

    _put(
        v3_src,
        widget,
        '<template>' + '<button type="button">x</button>' * 3 + "</template>\n",
    )
    assert audit_v3.main(["--update-baseline"]) == 0
    data3 = json.loads(audit_v3.DEBT_BASELINE_PATH.read_text(encoding="utf-8"))
    assert data3["debt_counts"]["raw-button"] == 2
    assert any(e.startswith("[design-debt] raw-button") for e in audit_v3.audit())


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


def test_gap_town_tree_is_emoji_exempt_but_size_ratcheted(v3_src: Path) -> None:
    """``features/town/**`` still skips the emoji check, but oversized town files now use
    the shrink-only town baseline / 500-line cap (§一.3, T-2)."""
    _put(
        v3_src,
        "features/town/Huge.vue",
        "<script setup>const s = '\U0001F600'</script>\n" + "// pad\n" * 4000,
    )
    assert _kinds(audit_v3.audit()) == ["file-too-large"]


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


# ------------------------------------------------------------ ruleset boundary


def test_dnd2024_import_in_generic_scope_fails(v3_src: Path) -> None:
    _put(
        v3_src,
        "pages/play/Leak.ts",
        "import Stage from '@/features/rulesets/dnd2024/combat/Dnd2024CombatStage.vue'\n",
    )
    errors = audit_v3.audit()
    assert _kinds(errors) == ["ruleset-boundary"]
    assert "pages/play/Leak.ts" in errors[0]
    assert "features/rulesets/dnd2024/combat/Dnd2024CombatStage.vue" in errors[0]


@pytest.mark.parametrize(
    "rel",
    [
        "features/tactical-scene/Leak.ts",
        "components/Leak.vue",
        "features/rulesets/Leak.ts",
        "features/rulesets/Leak.vue",
    ],
)
def test_dnd2024_import_blocked_in_other_generic_areas(v3_src: Path, rel: str) -> None:
    body = "import Stage from '@/features/rulesets/dnd2024/combat/Dnd2024CombatStage.vue'"
    if rel.endswith(".vue"):
        _put(v3_src, rel, f"<script setup lang=\"ts\">\n{body}\n</script>\n")
    else:
        _put(v3_src, rel, body + "\n")
    assert "ruleset-boundary" in _kinds(audit_v3.audit())


def test_dnd2024_relative_import_blocked_in_ruleset_shell(v3_src: Path) -> None:
    """A relative `./dnd2024/...` import from the generic ruleset shell is resolved and caught."""
    _put(
        v3_src,
        "features/rulesets/Leak.vue",
        "<script setup lang=\"ts\">\n"
        "import Stage from './dnd2024/combat/Dnd2024CombatStage.vue'\n"
        "</script>\n",
    )
    errors = audit_v3.audit()
    assert _kinds(errors) == ["ruleset-boundary"]
    assert "features/rulesets/Leak.vue" in errors[0]
    assert "./dnd2024/combat/Dnd2024CombatStage.vue" in errors[0]


def test_dnd2024_traversal_relative_import_blocked(v3_src: Path) -> None:
    _put(
        v3_src,
        "pages/play/nested/Leak.ts",
        "import Stage from '../../../features/rulesets/dnd2024/combat/Dnd2024CombatStage.vue'\n",
    )
    errors = audit_v3.audit()
    assert _kinds(errors) == ["ruleset-boundary"]
    assert "pages/play/nested/Leak.ts" in errors[0]


def test_dnd2024_import_allowed_inside_ruleset_module(v3_src: Path) -> None:
    """Imports inside the ruleset module itself (e.g. registerUi composing its UI) are exempt."""
    _put(
        v3_src,
        "features/rulesets/dnd2024/builder/Own.vue",
        "<script setup lang=\"ts\">\n"
        "import Stage from '@/features/rulesets/dnd2024/combat/Dnd2024CombatStage.vue'\n"
        "</script>\n",
    )
    _put(
        v3_src,
        "features/rulesets/dnd2024/registerUi.ts",
        "import Stage from './combat/Dnd2024CombatStage.vue'\n",
    )
    assert audit_v3.audit() == []


def test_dnd2024_import_exempt_in_tests(v3_src: Path) -> None:
    body = "import Stage from '@/features/rulesets/dnd2024/combat/Dnd2024CombatStage.vue'\n"
    _put(v3_src, "pages/play/__tests__/Leak.spec.ts", body)
    _put(v3_src, "pages/play/Leak.spec.ts", body)
    assert audit_v3.audit() == []


def test_ruleset_boundary_allowlist_is_explicit(
    v3_src: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _put(
        v3_src,
        "pages/play/Legacy.ts",
        "import Stage from '@/features/rulesets/dnd2024/combat/Dnd2024CombatStage.vue'\n",
    )
    assert "ruleset-boundary" in _kinds(audit_v3.audit())
    monkeypatch.setattr(audit_v3, "RULESET_BOUNDARY_ALLOWLIST", {"pages/play/Legacy.ts"})
    assert audit_v3.audit() == []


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

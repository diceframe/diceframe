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
8. Shrink-only counted design-debt ceilings for non-town UI (see
   scripts/v3_design_system_debt_baseline.json): raw template controls, hand-rolled
   Teleport overlays, arbitrary numeric z-index, hardcoded colors, and icon-only
   buttons missing an accessible name.

Baseline files are fail-closed: when a baseline file exists it must be readable,
valid JSON, and contain a well-typed table; otherwise the audit and
`--update-baseline` exit non-zero without rewriting anything.

Usage::

    python scripts/audit_v3_design_system.py
    python scripts/audit_v3_design_system.py --update-baseline
"""

from __future__ import annotations

import json
import posixpath
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
V3_SRC = ROOT / "frontend-v3" / "src"
DEFAULT_BASELINE_PATH = Path(__file__).resolve().parent.parent / "scripts" / "v3_design_system_baseline.json"
BASELINE_PATH = ROOT / "scripts" / "v3_design_system_baseline.json"
DEFAULT_DEBT_BASELINE_PATH = (
    Path(__file__).resolve().parent.parent / "scripts" / "v3_design_system_debt_baseline.json"
)
DEBT_BASELINE_PATH = ROOT / "scripts" / "v3_design_system_debt_baseline.json"


class BaselineError(ValueError):
    """A checked-in baseline file exists but cannot be parsed or trusted."""


def _baseline_path() -> Path:
    """Resolve the town baseline file from ROOT unless BASELINE_PATH was explicitly overridden."""
    if BASELINE_PATH != DEFAULT_BASELINE_PATH:
        return BASELINE_PATH
    return Path(ROOT) / "scripts" / "v3_design_system_baseline.json"


def _debt_baseline_path() -> Path:
    """Resolve the counted-debt baseline from ROOT unless DEBT_BASELINE_PATH was overridden."""
    if DEBT_BASELINE_PATH != DEFAULT_DEBT_BASELINE_PATH:
        return DEBT_BASELINE_PATH
    return Path(ROOT) / "scripts" / "v3_design_system_debt_baseline.json"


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
}


def _read_json_object(path: Path, label: str) -> dict[str, object]:
    """Read a JSON object, failing loudly on unreadable or malformed content."""
    try:
        raw_text = path.read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        raise BaselineError(f"{label} {path} is unreadable: {exc}") from exc
    try:
        loaded = json.loads(raw_text)
    except ValueError as exc:
        raise BaselineError(f"{label} {path} is not valid JSON: {exc}") from exc
    if not isinstance(loaded, dict):
        raise BaselineError(f"{label} {path} must contain a JSON object")
    return loaded


def _parse_int_table(
    raw: object, *, path: Path, field: str, minimum: int
) -> dict[str, int]:
    """Validate a baseline table as ``{non-empty str: int >= minimum}`` (booleans rejected)."""
    if not isinstance(raw, dict):
        raise BaselineError(
            f"Baseline file {path} field `{field}` must be an object mapping names to "
            f"integers >= {minimum}"
        )
    parsed: dict[str, int] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not key:
            raise BaselineError(f"Baseline file {path} field `{field}` has an invalid key: {key!r}")
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            raise BaselineError(
                f"Baseline file {path} field `{field}` has an invalid value for `{key}`: "
                f"{value!r} (expected integer >= {minimum})"
            )
        parsed[key] = value
    return parsed


def load_town_line_baseline(path: Path | None = None) -> dict[str, int]:
    """Load shrink-only line ceilings for legacy oversized files under features/town/.

    A missing file behaves as before (empty table, bootstrapped only by
    ``--update-baseline``). An existing file must be valid JSON with a
    ``town_file_lines`` object mapping paths to positive integers.
    """
    baseline_path = _baseline_path() if path is None else path
    if not baseline_path.exists():
        return {}
    raw = _read_json_object(baseline_path, "Town line baseline")
    if "town_file_lines" not in raw:
        raise BaselineError(f"Town line baseline {baseline_path} is missing `town_file_lines`")
    return _parse_int_table(
        raw["town_file_lines"], path=baseline_path, field="town_file_lines", minimum=1
    )


def load_debt_baseline(path: Path | None = None) -> dict[str, int]:
    """Load shrink-only counted design-debt ceilings.

    A missing file behaves like an empty baseline (every metric ceiling is 0);
    an existing file must be valid JSON with a ``debt_counts`` object mapping
    metric names to non-negative integers.
    """
    baseline_path = _debt_baseline_path() if path is None else path
    if not baseline_path.exists():
        return {}
    raw = _read_json_object(baseline_path, "Design debt baseline")
    if "debt_counts" not in raw:
        raise BaselineError(f"Design debt baseline {baseline_path} is missing `debt_counts`")
    return _parse_int_table(
        raw["debt_counts"], path=baseline_path, field="debt_counts", minimum=0
    )


# Shrink-only baselines loaded from JSON at import time for callers/tests that read them
# directly. Malformed files do not crash import: audit()/main() re-read the effective path
# and fail closed with a clear error instead.
TOWN_FILE_LINE_RATCHET: dict[str, int] = {}
DEBT_RATCHET: dict[str, int] = {}


def _init_baseline_ratchets() -> None:
    try:
        TOWN_FILE_LINE_RATCHET.update(load_town_line_baseline())
    except BaselineError:
        TOWN_FILE_LINE_RATCHET.clear()
    try:
        DEBT_RATCHET.update(load_debt_baseline())
    except BaselineError:
        DEBT_RATCHET.clear()


def _effective_town_ratchet() -> dict[str, int]:
    """Prefer the on-disk baseline (strictly validated); fall back to the module table."""
    path = _baseline_path()
    if path.exists():
        return load_town_line_baseline(path)
    return dict(TOWN_FILE_LINE_RATCHET)


def _effective_debt_ratchet() -> dict[str, int]:
    path = _debt_baseline_path()
    if path.exists():
        return load_debt_baseline(path)
    return dict(DEBT_RATCHET)


# Shrink-only baseline for existing features/town/** files > 500 lines, loaded from JSON.
# New town files are always capped by MAX_NEW_FILE_LINES.
_init_baseline_ratchets()

ZH_TERNARY_RE = re.compile(r"\b(?:zh|isZh|isChinese)\s*\?\s*['\"`][^'\"`]*[\u4e00-\u9fff]")
UNSCOPED_STYLE_RE = re.compile(r"<style(?![^>]*\bscoped\b)[^>]*>", re.IGNORECASE)
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF]")
# Any quoted module specifier; relative ones are resolved against the file's directory.
MODULE_SPECIFIER_RE = re.compile(r"""['"`]([^'"`\s]+)['"`]""")
RULESET_BOUNDARY_PREFIXES = (
    "pages/play/",
    "pages/create/",
    "pages/player/",
    "pages/characters/",
    "features/tactical-scene/",
    "components/",
    "features/rulesets/",
)
# Ruleset modules own their internal imports; only the generic shell around them is guarded.
RULESET_MODULE_PREFIXES = ("features/rulesets/dnd2024",)
RULESET_BOUNDARY_ALLOWLIST: set[str] = set()

# ---------------------------------------------------------------------------
# Counted design-debt metrics (non-town UI)
# ---------------------------------------------------------------------------
#
# Scope: ``frontend-v3/src`` files minus ``features/town/**``, ``i18n/**``,
# ``__tests__/**``, ``*.spec.*`` and ``components/ui/**`` (Df* primitives
# legitimately wrap raw controls and are the replacement target).
#
# - raw-select / raw-input / raw-textarea / raw-button: opening raw HTML tags in
#   ``.vue`` template markup (after removing <script>, <style> and HTML comments;
#   only lower-case intrinsic tags, so ``<DfButton>`` etc. never match).
# - hand-rolled-overlays: non-primitive ``.vue`` files containing a
#   ``<Teleport to="body">`` and a ``class`` / ``:class`` attribute whose tokens
#   include both ``fixed`` and ``inset-0`` / ``inset-y-0``.
# - arbitrary-z-index: occurrences of ``z-[<integer>]`` in any in-scope
#   ``.vue`` / ``.ts`` / ``.css`` file (``z-[var(--...)]`` does not match).
# - hardcoded-colors: hex literals (``#rgb`` / ``#rrggbb`` / ``#rrggbbaa``) and
#   ``rgb(`` / ``rgba(`` occurrences in in-scope ``.vue`` ``<template>`` and
#   ``<style>`` blocks only (``<script>`` excluded). Canvas/SVG art and engine
#   files are excluded via COLOR_EXCLUDED_* so legitimate drawing colors are not
#   counted as UI debt.
# - icon-buttons-missing-label: in-scope ``.vue`` templates, ``<button>`` whose
#   inner content has no visible text or ``{{ }}`` interpolation but contains an
#   icon component or ``<svg>``, and whose tag lacks ``aria-label`` /
#   ``:aria-label`` / ``aria-labelledby`` / ``title`` / ``:title``.
#
# Inline UI bilingual ternaries stay a hard rule (ZH_TERNARY_RE above). Locale
# checks like ``locale.startsWith('zh')`` in content-field resolvers are
# content-language resolution, not UI copy, so they are deliberately not counted.
DEBT_EXCLUDED_PREFIXES = ("features/town/", "i18n/", "components/ui/")

COLOR_EXCLUDED_PREFIXES = (
    "features/rulesets/dnd2024/combat/",  # canvas/SVG combat board layers
    "features/map/",  # SVG map graph
)
COLOR_EXCLUDED_FILES = {
    "pages/play/TacticalBoardPanel.vue",  # canvas tactical board
    "features/tactical-scene/TacticalBoardCanvas.vue",  # extracted canvas tactical board layers
    "features/assistant/AssistantOrbAvatar.vue",  # decorative animated orb art
    "components/common/DfQrCode.vue",  # SVG QR glyph
    "features/honors/BadgeInspectModal.vue",  # SVG badge art lightbox
}

COUNTED_DEBT_METRICS = (
    "raw-select",
    "raw-input",
    "raw-textarea",
    "raw-button",
    "hand-rolled-overlays",
    "arbitrary-z-index",
    "hardcoded-colors",
    "icon-buttons-missing-label",
)

VUE_SCRIPT_RE = re.compile(r"<script\b[^>]*>.*?</script>", re.IGNORECASE | re.DOTALL)
VUE_STYLE_RE = re.compile(r"<style\b[^>]*>.*?</style>", re.IGNORECASE | re.DOTALL)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
VUE_TEMPLATE_RE = re.compile(r"<template\b[^>]*>(.*)</template>", re.IGNORECASE | re.DOTALL)
RAW_CONTROL_RE = re.compile(r"<(select|input|textarea|button)(?=[\s/>])")
TELEPORT_BODY_RE = re.compile(r"""<Teleport\b[^>]*\bto=["']body["']""", re.IGNORECASE)
CLASS_ATTR_RE = re.compile(r"""\b(?:class|:class)=["']([^"']*)["']""")
ARBITRARY_Z_RE = re.compile(r"\bz-\[-?\d+\]")
HEX_COLOR_RE = re.compile(
    r"#[0-9a-fA-F]{3}(?![0-9a-fA-F])"
    r"|#[0-9a-fA-F]{6}(?![0-9a-fA-F])"
    r"|#[0-9a-fA-F]{8}(?![0-9a-fA-F])"
)
RGB_COLOR_RE = re.compile(r"\brgba?\(")
BUTTON_OPEN_RE = re.compile(r"<button\b([^>]*)>", re.DOTALL)
ACCESSIBLE_NAME_ATTR_RE = re.compile(
    r"""(?<![\w:-])(?:(?:v-bind)?:)?(?:aria-label|aria-labelledby|title)\s*="""
)
ICON_CHILD_RE = re.compile(r"<(?:svg|[A-Z][A-Za-z0-9]*)")


def is_counted_debt_file(rel_src: str) -> bool:
    """Whether a frontend-v3/src path participates in counted design-debt metrics."""
    if "__tests__" in rel_src or ".spec." in rel_src:
        return False
    return not rel_src.startswith(DEBT_EXCLUDED_PREFIXES)


def is_color_excluded(rel_src: str) -> bool:
    return rel_src.startswith(COLOR_EXCLUDED_PREFIXES) or rel_src in COLOR_EXCLUDED_FILES


def _strip_html_comments(text: str) -> str:
    return HTML_COMMENT_RE.sub("", text)


def sfc_markup_without_script_style(text: str) -> str:
    """Return SFC template markup with comments, <script> and <style> blocks removed."""
    cleaned = _strip_html_comments(text)
    cleaned = VUE_SCRIPT_RE.sub("", cleaned)
    cleaned = VUE_STYLE_RE.sub("", cleaned)
    return cleaned


def sfc_template_and_style(text: str) -> str:
    """Return only <template> and <style> content (scripts excluded) for color checks."""
    templates = VUE_TEMPLATE_RE.findall(text)
    styles = VUE_STYLE_RE.findall(text)
    return _strip_html_comments("\n".join(templates + styles))


def _has_hand_rolled_overlay(text: str) -> bool:
    markup = sfc_markup_without_script_style(text)
    if not TELEPORT_BODY_RE.search(markup):
        return False
    for class_value in CLASS_ATTR_RE.findall(markup):
        tokens = set(class_value.split())
        if "fixed" in tokens and ("inset-0" in tokens or "inset-y-0" in tokens):
            return True
    return False


def count_icon_buttons_missing_labels(markup: str) -> int:
    missing = 0
    for match in BUTTON_OPEN_RE.finditer(markup):
        close = markup.find("</button>", match.end())
        if close == -1:
            continue
        attrs = match.group(1)
        inner = _strip_html_comments(markup[match.end() : close])
        if ACCESSIBLE_NAME_ATTR_RE.search(attrs):
            continue
        if "{{" in inner:
            continue
        if re.sub(r"<[^>]+>", "", inner).strip():
            continue
        if not ICON_CHILD_RE.search(inner):
            continue
        missing += 1
    return missing


def scan_counted_debt() -> dict[str, int]:
    """Measure the shrink-only counted design-debt metrics for non-town UI."""
    metrics = {key: 0 for key in COUNTED_DEBT_METRICS}
    if not V3_SRC.exists():
        return metrics
    for path in sorted(V3_SRC.rglob("*")):
        if path.suffix not in {".vue", ".ts", ".css"}:
            continue
        rel_src = path.relative_to(V3_SRC).as_posix()
        if not is_counted_debt_file(rel_src):
            continue
        text = path.read_text(encoding="utf-8")
        metrics["arbitrary-z-index"] += len(ARBITRARY_Z_RE.findall(text))
        if path.suffix != ".vue":
            continue
        markup = sfc_markup_without_script_style(text)
        for tag in RAW_CONTROL_RE.findall(markup):
            metrics[f"raw-{tag}"] += 1
        if _has_hand_rolled_overlay(text):
            metrics["hand-rolled-overlays"] += 1
        metrics["icon-buttons-missing-label"] += count_icon_buttons_missing_labels(markup)
        if not is_color_excluded(rel_src):
            color_text = sfc_template_and_style(text)
            metrics["hardcoded-colors"] += len(HEX_COLOR_RE.findall(color_text))
            metrics["hardcoded-colors"] += len(RGB_COLOR_RE.findall(color_text))
    return metrics


def build_updated_debt_ratchet(
    existing: dict[str, int], current: dict[str, int]
) -> dict[str, int]:
    """Apply a shrink-only update to counted design-debt ceilings.

    - Lower a ceiling when the measured count shrank.
    - Never raise a ceiling for a metric already present in the baseline.
    - Seed a metric absent from the baseline (newly introduced metric / bootstrap)
      at its measured count.
    - Drop keys for metrics the audit no longer measures.
    """
    updated: dict[str, int] = {}
    for key in sorted(current):
        measured = int(current[key])
        if key in existing:
            updated[key] = min(int(existing[key]), measured)
        else:
            updated[key] = measured
    return updated


def _is_ruleset_module_path(rel_path: str) -> bool:
    return any(
        rel_path == prefix or rel_path.startswith(prefix + "/")
        for prefix in RULESET_MODULE_PREFIXES
    )


def is_ruleset_boundary_guarded(rel_src: str) -> bool:
    """Generic play/tactical/UI files must consume ruleset UI via the uiRegistry."""
    if "__tests__" in rel_src or ".spec." in rel_src or rel_src in RULESET_BOUNDARY_ALLOWLIST:
        return False
    if _is_ruleset_module_path(rel_src):
        return False
    return any(rel_src.startswith(prefix) for prefix in RULESET_BOUNDARY_PREFIXES)


def _resolves_to_ruleset_module(spec: str, base_dir: str) -> bool:
    if spec.startswith("."):
        if not base_dir:
            return False
        target = posixpath.normpath(posixpath.join(base_dir, spec))
    elif spec.startswith("@/"):
        target = spec[2:]
    else:
        target = spec
    if _is_ruleset_module_path(target):
        return True
    # Keep matching textual references for non-relative aliases/protocol specifiers.
    return any(prefix in spec for prefix in RULESET_MODULE_PREFIXES)


def find_ruleset_boundary_imports(text: str, rel_src: str = "") -> list[str]:
    """Return module specifiers in ``text`` that resolve into a ruleset module."""
    base_dir = posixpath.dirname(rel_src)
    return sorted({
        spec
        for spec in MODULE_SPECIFIER_RE.findall(text)
        if _resolves_to_ruleset_module(spec, base_dir)
    })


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


def _write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _prepare_town_line_baseline_update() -> tuple[Path, dict[str, object], dict[str, int]]:
    target = _baseline_path()
    target_exists = target.exists()
    if target_exists:
        payload = _read_json_object(target, "Town line baseline")
        if "town_file_lines" not in payload:
            raise BaselineError(f"Town line baseline {target} is missing `town_file_lines`")
        existing = _parse_int_table(
            payload["town_file_lines"], path=target, field="town_file_lines", minimum=1
        )
    else:
        payload = {}
        existing = dict(TOWN_FILE_LINE_RATCHET)
    current = scan_town_oversized_files()
    if not target_exists and not existing:
        updated = dict(current)
    else:
        updated = build_updated_town_baseline(existing, current)

    payload = dict(payload)
    payload.setdefault(
        "note",
        (
            "Shrink-only baseline for frontend-v3 file line limits. town_file_lines holds "
            "legacy files under features/town/ that exceeded 500 lines when the ratchet was "
            "introduced; new town files stay capped at 500. Lower or drop entries (never "
            "raise); --update-baseline creates the file when absent, then applies shrink-only updates. "
            "A missing file is bootstrapped on --update-baseline; an existing malformed file fails closed."
        ),
    )
    payload["metric"] = "single-file-line-limit"
    payload["town_file_lines"] = updated
    return target, payload, updated


def _prepare_debt_baseline_update() -> tuple[Path, dict[str, object], dict[str, int]]:
    target = _debt_baseline_path()
    target_exists = target.exists()
    if target_exists:
        payload = _read_json_object(target, "Design debt baseline")
        if "debt_counts" not in payload:
            raise BaselineError(f"Design debt baseline {target} is missing `debt_counts`")
        existing = _parse_int_table(
            payload["debt_counts"], path=target, field="debt_counts", minimum=0
        )
    else:
        payload = {}
        existing = dict(DEBT_RATCHET)
    current = scan_counted_debt()
    updated = build_updated_debt_ratchet(existing, current)

    payload = dict(payload)
    payload.setdefault(
        "note",
        (
            "Shrink-only ceilings for counted design debt in non-town frontend-v3 UI "
            "(features/town/**, i18n/**, tests and components/ui/** are excluded). "
            "Audit fails when a measured count exceeds its ceiling. Existing keys only lower "
            "on --update-baseline; a metric key absent from the file is seeded at its measured "
            "count; keys for retired metrics are dropped. Malformed files fail closed."
        ),
    )
    payload["metric"] = "counted-design-debt"
    payload["debt_counts"] = updated
    return target, payload, updated


def update_town_line_baseline() -> dict[str, int]:
    """Rewrite only the town line baseline JSON using fail-closed validation."""
    global TOWN_FILE_LINE_RATCHET
    target, payload, updated = _prepare_town_line_baseline_update()
    _write_json(target, payload)
    TOWN_FILE_LINE_RATCHET = dict(updated)
    return updated


def update_baselines() -> tuple[dict[str, int], dict[str, int]]:
    """Validate both baseline files first, then rewrite them with shrink-only updates."""
    global TOWN_FILE_LINE_RATCHET, DEBT_RATCHET
    town_target, town_payload, town_updated = _prepare_town_line_baseline_update()
    debt_target, debt_payload, debt_updated = _prepare_debt_baseline_update()
    _write_json(town_target, town_payload)
    _write_json(debt_target, debt_payload)
    TOWN_FILE_LINE_RATCHET = dict(town_updated)
    DEBT_RATCHET = dict(debt_updated)
    return town_updated, debt_updated


def audit() -> list[str]:
    errors: list[str] = []
    if not V3_SRC.exists():
        return [f"Missing directory: {V3_SRC}"]

    town_ratchet = _effective_town_ratchet()
    debt_ratchet = _effective_debt_ratchet()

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
            for spec in find_ruleset_boundary_imports(text, rel_src):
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

        # Message dictionaries stay exempt from size, emoji and counted-debt checks.
        if rel_src.startswith("i18n/"):
            continue

        if rel_src.startswith("features/town/"):
            # Town legacy hotspots use the shrink-only town baseline; new town files get the
            # generic 500-line cap. Town still stays exempt from the emoji check.
            limit = town_ratchet.get(rel_src, MAX_NEW_FILE_LINES)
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

    current_debt = scan_counted_debt()
    for key in COUNTED_DEBT_METRICS:
        measured = current_debt.get(key, 0)
        ceiling = debt_ratchet.get(key, 0)
        if measured > ceiling:
            errors.append(
                f"[design-debt] {key} count {measured} exceeds baseline ceiling {ceiling}; "
                "reduce the debt or run `python scripts/audit_v3_design_system.py --update-baseline` "
                "(ceilings only lower)"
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
        try:
            town_updated, debt_updated = update_baselines()
        except BaselineError as exc:
            print(f"Baseline error (no files rewritten): {exc}", file=sys.stderr)
            return 2
        total = sum(town_updated.values())
        print(
            f"Updated V3 town line baseline: {len(town_updated)} file(s), "
            f"{total} total line ceiling(s) recorded in {_baseline_path().name}."
        )
        debt_total = sum(debt_updated.values())
        print(
            f"Updated V3 counted design-debt baseline: {len(debt_updated)} metric(s), "
            f"{debt_total} total count(s) recorded in {_debt_baseline_path().name}."
        )
        return 0
    try:
        errors = audit()
    except BaselineError as exc:
        print(f"Baseline error: {exc}", file=sys.stderr)
        return 2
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

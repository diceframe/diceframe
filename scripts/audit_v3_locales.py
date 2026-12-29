#!/usr/bin/env python3
"""Locale Integrity & Missing-Key Audit for frontend-v3.

Two enforcement tiers separate feature contribution from release translation:

Default (PR / development mode):
1. All 5 standalone locale catalogs (`zh-CN`, `en`, `ja`, `de`, `ru`) exist and parse as JSON objects.
2. Every defined leaf entry must be a non-empty string (except explicit allowlist `ALLOW_EMPTY_KEYS`),
   no empty nested objects `{}` (root `{}` is allowed for community catalogs), no scalar-vs-object
   structural conflicts across locales, and matching `{placeholder}` sets across locales that define
   the same key (except explicit allowlist `ALLOW_PLACEHOLDER_DIFF_KEYS`).
3. Zero `@v2-i18n` references remain in `frontend-v3/src`.
4. Every static `t('key')` call in `frontend-v3/src` (outside `features/town/` & tests) resolves in
   at least one core locale (`zh-CN` or `en`), so contributors may author in whichever core language
   they know and rely on bidirectional runtime fallback (`en <-> zh-CN`, community -> `en -> zh-CN`).
5. Pending translations between `zh-CN` and `en` are reported without blocking the PR.

Strict (release gate: `--strict` or `DICEFRAME_STRICT_LOCALES=1`):
- Requires 100% key parity between `zh-CN` and `en` (`[locale-parity]`).
- Requires every static `t('key')` call to exist in BOTH `zh-CN` and `en`.
- Community catalogs (`ja`, `de`, `ru`) may still omit entries, which fall back `en -> zh-CN`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
V3_SRC = ROOT / "frontend-v3" / "src"
LOCALES_DIR = V3_SRC / "i18n" / "locales"
CORE_LOCALES = ("zh-CN", "en")
REQUIRED_LOCALES = ("zh-CN", "en", "ja", "de", "ru")

# Keys whose empty string value is intentional (e.g. "Round 1" needs no suffix in English/German/Russian).
ALLOW_EMPTY_KEYS = frozenset({"roundSuffix"})
# Pre-existing legacy key whose en/zh-CN placeholder usage intentionally differs without breaking community fingerprints.
ALLOW_PLACEHOLDER_DIFF_KEYS = frozenset({"providerCatalogTitle"})

# Matches `t('someKey')` or `$t('some.key')` with single/double quotes (avoids `emit('...')`, `get('...')`, etc.)
STATIC_T_RE = re.compile(r"(?<![A-Za-z0-9_$])\$?t\(\s*(['\"])([A-Za-z0-9_.-]+)\1")
PLACEHOLDER_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")


def flatten_entries(
    obj: Any, *, locale: str, allow_empty_root: bool = False, prefix: str = "",
) -> tuple[dict[str, str], set[str], list[str]]:
    """Flatten a locale JSON dict into `(leaf_strings, branch_paths, errors)`."""

    leaves: dict[str, str] = {}
    branches: set[str] = set()
    errors: list[str] = []
    if not isinstance(obj, dict):
        errors.append(f"[invalid-value] {locale}:{prefix or '<root>'} must be a JSON object")
        return leaves, branches, errors
    if not obj:
        if prefix or not allow_empty_root:
            errors.append(f"[empty-object] {locale}:{prefix or '<root>'} must not be an empty object")
        return leaves, branches, errors
    for k, v in obj.items():
        full = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, dict):
            branches.add(full)
            sub_leaves, sub_branches, sub_errors = flatten_entries(
                v, locale=locale, allow_empty_root=False, prefix=full,
            )
            leaves.update(sub_leaves)
            branches.update(sub_branches)
            errors.extend(sub_errors)
        elif isinstance(v, str):
            if not v.strip() and full not in ALLOW_EMPTY_KEYS:
                errors.append(f"[empty-value] {locale}:{full} must not be empty or whitespace")
            leaves[full] = v
        else:
            errors.append(
                f"[invalid-value] {locale}:{full} must be a string (got {type(v).__name__})"
            )
    return leaves, branches, errors


def flatten_keys(obj: Any, prefix: str = "") -> set[str]:
    keys: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            full = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, dict):
                keys.update(flatten_keys(v, full))
            else:
                keys.add(full)
    return keys


def _load_catalogs() -> tuple[dict[str, dict[str, str]], dict[str, set[str]], list[str]]:
    errors: list[str] = []
    catalogs: dict[str, dict[str, str]] = {}
    branches_by_locale: dict[str, set[str]] = {}
    for loc in REQUIRED_LOCALES:
        path = LOCALES_DIR / f"{loc}.json"
        if not path.exists():
            errors.append(f"[missing-locale] Missing {path.relative_to(ROOT).as_posix()}")
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"[invalid-json] {path.relative_to(ROOT).as_posix()}: {exc}")
            continue
        if not isinstance(data, dict):
            errors.append(f"[invalid-root] {path.relative_to(ROOT).as_posix()} must be a JSON object")
            continue
        leaves, branches, flat_errors = flatten_entries(
            data, locale=loc, allow_empty_root=loc not in CORE_LOCALES,
        )
        errors.extend(flat_errors)
        catalogs[loc] = leaves
        branches_by_locale[loc] = branches
    return catalogs, branches_by_locale, errors


def core_gaps(catalogs: dict[str, dict[str, str]] | dict[str, set[str]]) -> dict[str, list[str]]:
    """Keys present in one core locale (`zh-CN` / `en`) and pending in the other."""

    if "zh-CN" not in catalogs or "en" not in catalogs:
        return {"en": [], "zh-CN": []}
    zh_keys = set(catalogs["zh-CN"])
    en_keys = set(catalogs["en"])
    return {
        "en": sorted(zh_keys - en_keys),
        "zh-CN": sorted(en_keys - zh_keys),
    }


def _audit_loaded(
    catalogs: dict[str, dict[str, str]],
    branches_by_locale: dict[str, set[str]],
    load_errors: list[str],
    *,
    strict: bool = False,
) -> tuple[list[str], int, dict[str, list[str]]]:
    errors = list(load_errors)
    gaps = core_gaps(catalogs)

    # Structural conflicts: a path cannot be a branch object in one locale and a leaf string in another.
    all_branches = set().union(*branches_by_locale.values()) if branches_by_locale else set()
    for loc, leaves in catalogs.items():
        conflicts = sorted(set(leaves) & all_branches)
        for key in conflicts[:20]:
            errors.append(f"[structure-conflict] {loc}:{key} is a string leaf in {loc} but an object in another locale")

    # Placeholder parity across every locale that defines the same key.
    all_keys = sorted({k for leaves in catalogs.values() for k in leaves})
    for key in all_keys:
        if key in ALLOW_PLACEHOLDER_DIFF_KEYS:
            continue
        ref_loc = next((loc for loc in ("en", "zh-CN", *REQUIRED_LOCALES) if key in catalogs.get(loc, {})), None)
        if ref_loc is None:
            continue
        expected_ph = set(PLACEHOLDER_RE.findall(catalogs[ref_loc][key]))
        for loc, leaves in catalogs.items():
            if loc == ref_loc or key not in leaves:
                continue
            actual_ph = set(PLACEHOLDER_RE.findall(leaves[key]))
            if actual_ph != expected_ph:
                errors.append(
                    f"[placeholder-mismatch] {key}: {ref_loc} has {sorted(expected_ph)} "
                    f"but {loc} has {sorted(actual_ph)}"
                )

    if strict and "zh-CN" in catalogs and "en" in catalogs:
        if gaps["en"]:
            sample = ", ".join(gaps["en"][:10])
            errors.append(f"[locale-parity] {len(gaps['en'])} key(s) in zh-CN missing from en: {sample}")
        if gaps["zh-CN"]:
            sample = ", ".join(gaps["zh-CN"][:10])
            errors.append(f"[locale-parity] {len(gaps['zh-CN'])} key(s) in en missing from zh-CN: {sample}")

    checked_refs = 0
    core_ready = all(loc in catalogs for loc in CORE_LOCALES)
    for path in sorted(V3_SRC.rglob("*")):
        if path.suffix not in {".vue", ".ts"}:
            continue
        rel_src = path.relative_to(V3_SRC).as_posix()
        if rel_src.startswith("features/town/") or ".spec." in path.name or ".test." in path.name:
            continue
        text = path.read_text(encoding="utf-8")
        if "@v2-i18n" in text:
            errors.append(f"[v2-i18n-coupling] frontend-v3/src/{rel_src} still references @v2-i18n")
        if core_ready:
            for match in STATIC_T_RE.finditer(text):
                key = match.group(2)
                checked_refs += 1
                in_zh = key in catalogs["zh-CN"]
                in_en = key in catalogs["en"]
                if strict:
                    if not (in_zh and in_en):
                        errors.append(
                            f"[missing-key] frontend-v3/src/{rel_src} references i18n key `{key}` missing from core parity"
                        )
                elif not (in_zh or in_en):
                    errors.append(
                        f"[missing-key] frontend-v3/src/{rel_src} references unknown i18n key `{key}`"
                    )

    return errors, checked_refs, gaps


def audit(*, strict: bool = False) -> tuple[list[str], int]:
    catalogs, branches_by_locale, load_errors = _load_catalogs()
    errors, checked_refs, _gaps = _audit_loaded(
        catalogs, branches_by_locale, load_errors, strict=strict,
    )
    return errors, checked_refs


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Audit frontend-v3 i18n catalogs.")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--strict", action="store_true",
        help="Enforce 100%% key parity between zh-CN and en (release gate).",
    )
    mode_group.add_argument(
        "--missing", action="store_true",
        help="List keys present in one core locale and pending in the other.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    catalogs, branches_by_locale, load_errors = _load_catalogs()
    if args.missing:
        if load_errors:
            for err in load_errors:
                print(f"  - {err}")
            return 1
        gaps = core_gaps(catalogs)
        for target in ("en", "zh-CN"):
            missing = gaps[target]
            print(f"Missing in {target} ({len(missing)}):")
            for key in missing:
                print(f"  {key}")
        return 0

    strict = args.strict or os.environ.get("DICEFRAME_STRICT_LOCALES") == "1"
    errors, checked_refs, gaps = _audit_loaded(
        catalogs, branches_by_locale, load_errors, strict=strict,
    )
    if errors:
        mode = "STRICT" if strict else "PR"
        print(f"frontend-v3 Locales Audit ({mode}) FAILED ({len(errors)} violation(s)):")
        for err in errors[:50]:
            print(f"  - {err}")
        if len(errors) > 50:
            print(f"  ... and {len(errors) - 50} more")
        return 1

    mode = "strict" if strict else "pr"
    print(
        f"frontend-v3 Locales Audit OK "
        f"(mode={mode}, 5 locales verified, {checked_refs} static key refs checked, 0 violations)"
    )
    if not strict and (gaps["en"] or gaps["zh-CN"]):
        print(
            f"  Pending core translations (non-blocking in PR mode; run --missing for full list): "
            f"{len(gaps['en'])} missing in en, {len(gaps['zh-CN'])} missing in zh-CN"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())

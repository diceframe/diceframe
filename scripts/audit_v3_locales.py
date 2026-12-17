#!/usr/bin/env python3
"""Locale Integrity & Missing-Key Audit for frontend-v3.

Verifies:
1. All 5 standalone locale catalogs (`zh-CN`, `en`, `ja`, `de`, `ru`) exist and parse as JSON objects.
2. `zh-CN` and `en` have 100% key parity (no missing keys on either side).
3. `ja`, `de`, `ru` contain all keys from `en` (ensuring zero raw-key leakage).
4. Zero `@v2-i18n` references remain in `frontend-v3/src`.
5. Every static `t('key')` call in `frontend-v3/src` (outside `features/town/` & tests) resolves in `zh-CN` and `en`.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
V3_SRC = ROOT / "frontend-v3" / "src"
LOCALES_DIR = V3_SRC / "i18n" / "locales"
REQUIRED_LOCALES = ("zh-CN", "en", "ja", "de", "ru")

# Matches `t('someKey')` or `$t('some.key')` with single/double quotes (avoids `emit('...')`, `get('...')`, etc.)
STATIC_T_RE = re.compile(r"(?<![A-Za-z0-9_$])\$?t\(\s*(['\"])([A-Za-z0-9_.-]+)\1")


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


def audit() -> tuple[list[str], int]:
    errors: list[str] = []
    catalogs: dict[str, set[str]] = {}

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
        catalogs[loc] = flatten_keys(data)

    if "zh-CN" in catalogs and "en" in catalogs:
        zh_keys = catalogs["zh-CN"]
        en_keys = catalogs["en"]
        missing_in_en = sorted(zh_keys - en_keys)
        missing_in_zh = sorted(en_keys - zh_keys)
        if missing_in_en:
            sample = ", ".join(missing_in_en[:10])
            errors.append(f"[locale-parity] {len(missing_in_en)} key(s) in zh-CN missing from en: {sample}")
        if missing_in_zh:
            sample = ", ".join(missing_in_zh[:10])
            errors.append(f"[locale-parity] {len(missing_in_zh)} key(s) in en missing from zh-CN: {sample}")

        for loc in ("ja", "de", "ru"):
            if loc in catalogs:
                missing = sorted(en_keys - catalogs[loc])
                if missing:
                    sample = ", ".join(missing[:10])
                    errors.append(f"[locale-coverage] {len(missing)} key(s) missing from {loc}: {sample}")

    checked_refs = 0
    for path in sorted(V3_SRC.rglob("*")):
        if path.suffix not in {".vue", ".ts"}:
            continue
        rel_src = path.relative_to(V3_SRC).as_posix()
        if rel_src.startswith("features/town/") or ".spec." in path.name or ".test." in path.name:
            continue
        text = path.read_text(encoding="utf-8")
        if "@v2-i18n" in text:
            errors.append(f"[v2-i18n-coupling] frontend-v3/src/{rel_src} still references @v2-i18n")
        if "zh-CN" in catalogs and "en" in catalogs:
            for match in STATIC_T_RE.finditer(text):
                key = match.group(2)
                checked_refs += 1
                if key not in catalogs["zh-CN"] or key not in catalogs["en"]:
                    errors.append(
                        f"[missing-key] frontend-v3/src/{rel_src} references unknown i18n key `{key}`"
                    )

    return errors, checked_refs


def main() -> int:
    errors, checked_refs = audit()
    if errors:
        print(f"frontend-v3 Locales Audit FAILED ({len(errors)} violation(s)):")
        for err in errors[:50]:
            print(f"  - {err}")
        if len(errors) > 50:
            print(f"  ... and {len(errors) - 50} more")
        return 1
    print(f"frontend-v3 Locales Audit OK (5 locales verified, {checked_refs} static key refs checked, 0 violations)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

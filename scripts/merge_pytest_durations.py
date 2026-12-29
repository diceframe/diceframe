#!/usr/bin/env python3
"""Validate and merge pytest-split `.test_durations` JSON files for CI shards."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import shutil
import sys


def _parse_durations_file(path: Path) -> dict[str, float] | None:
    """Parse a pytest-split durations JSON file, returning None if malformed."""
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None

    if isinstance(raw, list):
        try:
            raw = dict(raw)
        except (TypeError, ValueError):
            return None

    if not isinstance(raw, dict):
        return None

    cleaned: dict[str, float] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not key:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        fval = float(value)
        if not math.isfinite(fval) or fval < 0.0:
            return None
        cleaned[key] = fval
    return cleaned


def validate_or_remove(path: Path) -> bool:
    """Validate an existing durations cache file; remove if corrupted so pytest degrades safely."""
    if not path.exists() and not path.is_symlink():
        print(f"[durations] Cache file not present ({path}); pytest-split will split evenly.")
        return True
    parsed = _parse_durations_file(path)
    if parsed is None:
        print(
            f"[durations] Removing malformed durations cache ({path}); pytest-split will split evenly.",
            file=sys.stderr,
        )
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
        except OSError as exc:
            print(f"[durations] Failed to remove {path}: {exc}", file=sys.stderr)
        return False
    print(f"[durations] Loaded valid cache ({path}): {len(parsed)} test entries.")
    return True


def merge_durations(
    inputs: list[Path],
    output: Path,
    *,
    expected_shards: int | None = None,
) -> dict[str, float]:
    """Merge shard duration files into a single JSON mapping (fail-closed on bad/missing shards)."""
    files: list[Path] = []
    for item in inputs:
        if item.is_file():
            files.append(item)
        elif item.is_dir():
            for candidate in sorted(item.rglob("*")):
                if candidate.is_file() and candidate.name.startswith(".test_durations"):
                    files.append(candidate)

    merged: dict[str, float] = {}
    for file_path in files:
        parsed = _parse_durations_file(file_path)
        if parsed is None:
            raise ValueError(f"Malformed shard durations file: {file_path}")
        if not parsed:
            raise ValueError(f"Empty shard durations file: {file_path}")
        merged.update(parsed)

    if expected_shards is not None and len(files) != expected_shards:
        raise ValueError(
            f"Expected {expected_shards} shard duration file(s), found {len(files)}."
        )

    if not merged:
        raise ValueError("No valid test durations found across input shards.")

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(merged, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    total = sum(merged.values())
    print(
        f"[durations] Merged {len(files)} shard file(s) -> {output} "
        f"({len(merged)} tests, {total:.1f}s total)."
    )
    return merged


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--validate",
        type=Path,
        help="Validate a cached durations file; removes it if corrupted and always exits 0.",
    )
    mode.add_argument(
        "--merge",
        nargs="+",
        type=Path,
        help="Merge shard duration files or directories containing .test_durations* files.",
    )
    parser.add_argument("--output", type=Path, help="Output file path for --merge.")
    parser.add_argument(
        "--expected-shards",
        type=int,
        default=None,
        help="Fail unless exactly this many valid shard duration files are merged.",
    )
    args = parser.parse_args(argv)

    if args.validate is not None:
        validate_or_remove(args.validate)
        return 0

    if args.output is None:
        parser.error("--output is required with --merge")

    try:
        merge_durations(args.merge, args.output, expected_shards=args.expected_shards)
    except ValueError as exc:
        print(f"[durations] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

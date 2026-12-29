"""Seeded mechanics RNG supplier tests (L3c).

The supplier must be deterministic across calls and processes, bounded into
``[1, sides]`` and sensitive to both the game seed and the per-action scope.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.plugin_host.mechanics.rng import RngLedger, seeded_rng_supplier

ROOT = Path(__file__).resolve().parents[1]


def test_supplier_is_deterministic_and_bounded() -> None:
    first = seeded_rng_supplier("seed-material", "example:core:resolve:act-1")
    second = seeded_rng_supplier("seed-material", "example:core:resolve:act-1")
    values = [first(2, 20, counter) for counter in range(10)]
    assert values == [second(2, 20, counter) for counter in range(10)]
    assert all(1 <= value <= 20 for value in values)
    assert len(set(values)) > 1


def test_supplier_changes_with_seed_and_scope() -> None:
    scope = "example:core:resolve:act-1"
    base = [seeded_rng_supplier("seed-a", scope)(3, 100, index) for index in range(20)]
    other_seed = [seeded_rng_supplier("seed-b", scope)(3, 100, index) for index in range(20)]
    other_scope = [
        seeded_rng_supplier("seed-a", "example:core:resolve:act-2")(3, 100, index)
        for index in range(20)
    ]
    assert base != other_seed
    assert base != other_scope


def test_supplier_covers_small_die_faces() -> None:
    supplier = seeded_rng_supplier("seed-material", "scope")
    drawn = {supplier(1, 2, counter) for counter in range(64)}
    assert drawn == {1, 2}


def test_empty_seed_is_rejected() -> None:
    with pytest.raises(ValueError):
        seeded_rng_supplier("", "scope")


def test_error_bounds_are_checked_before_use() -> None:
    supplier = seeded_rng_supplier("seed-material", "scope")
    with pytest.raises(ValueError):
        supplier(1, 1, 0)
    with pytest.raises(ValueError):
        supplier(1, 1001, 0)


def test_ledger_records_seeded_receipts_and_replays_them() -> None:
    supplier = seeded_rng_supplier("seed-material", "scope")
    live = RngLedger(supplier=supplier)
    values = [live.roll(2, 6), live.roll(2, 6), live.roll(4, 20)]
    assert live.error is None
    receipts = live.receipts
    assert [item["counter"] for item in receipts] == [0, 1, 2]

    replay = RngLedger(recorded=receipts, supplier=seeded_rng_supplier("other", "scope"))
    assert [replay.roll(2, 6), replay.roll(2, 6), replay.roll(4, 20)] == values
    replay.verify_complete()

    tampered = [dict(item) for item in receipts]
    tampered[1]["stream"] = 9
    broken = RngLedger(recorded=tampered)
    broken.roll(2, 6)
    broken.roll(2, 6)
    assert broken.error is not None
    assert broken.error.code == "mechanics_rng_mismatch"


def test_supplier_is_byte_identical_across_processes() -> None:
    script = (
        "from src.plugin_host.mechanics.rng import seeded_rng_supplier\n"
        "supplier = seeded_rng_supplier('seed-material', 'example:core:resolve:act-1')\n"
        "print(','.join(str(supplier(1, 20, index)) for index in range(6)))\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = f"{ROOT / 'src'}{os.pathsep}{ROOT}"
    env["PYTHONHASHSEED"] = "12345"
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8",
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    supplier = seeded_rng_supplier("seed-material", "example:core:resolve:act-1")
    expected = ",".join(str(supplier(1, 20, index)) for index in range(6))
    assert completed.stdout.strip() == expected

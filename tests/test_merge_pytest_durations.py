"""Unit tests for scripts/merge_pytest_durations.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import merge_pytest_durations as mpd


def test_validate_or_remove_accepts_valid_file(tmp_path: Path) -> None:
    cache = tmp_path / ".test_durations_dnd2024"
    cache.write_text(json.dumps({"tests/a.py::test_1": 1.25}), encoding="utf-8")
    assert mpd.validate_or_remove(cache) is True
    assert cache.exists()


def test_validate_or_remove_deletes_corrupted_file(tmp_path: Path) -> None:
    cache = tmp_path / ".test_durations_dnd2024"
    cache.write_text("{broken json", encoding="utf-8")
    assert mpd.validate_or_remove(cache) is False
    assert not cache.exists()


def test_validate_or_remove_deletes_unexpected_directory(tmp_path: Path) -> None:
    cache_dir = tmp_path / ".test_durations_dnd2024"
    cache_dir.mkdir()
    (cache_dir / "junk.txt").write_text("x", encoding="utf-8")
    assert mpd.validate_or_remove(cache_dir) is False
    assert not cache_dir.exists()


def test_validate_or_remove_rejects_negative_or_bool_values(tmp_path: Path) -> None:
    for payload in ({"tests/a.py::t": -0.5}, {"tests/a.py::t": True}, {"": 1.0}):
        cache = tmp_path / ".test_durations_dnd2024"
        cache.write_text(json.dumps(payload), encoding="utf-8")
        assert mpd.validate_or_remove(cache) is False
        assert not cache.exists()


def test_merge_durations_combines_expected_shard_directories(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    for idx, data in enumerate(
        (
            {"tests/a.py::test_1": 1.5, "tests/a.py::test_2": 0.2},
            {"tests/b.py::test_3": 2.0},
            {"tests/c.py::test_4": 3.25},
        ),
        start=1,
    ):
        shard_dir = raw / f"dnd-test-durations-{idx}"
        shard_dir.mkdir(parents=True)
        (shard_dir / ".test_durations_dnd2024").write_text(json.dumps(data), encoding="utf-8")

    output = tmp_path / "merged" / ".test_durations_dnd2024"
    merged = mpd.merge_durations([raw], output, expected_shards=3)
    assert len(merged) == 4
    loaded = json.loads(output.read_text(encoding="utf-8"))
    assert loaded == {
        "tests/a.py::test_1": 1.5,
        "tests/a.py::test_2": 0.2,
        "tests/b.py::test_3": 2.0,
        "tests/c.py::test_4": 3.25,
    }


def test_merge_durations_fails_closed_on_malformed_or_missing_shards(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    shard1 = raw / "dnd-test-durations-1"
    shard1.mkdir(parents=True)
    (shard1 / ".test_durations_dnd2024").write_text(json.dumps({"tests/a.py::t": 1.0}), encoding="utf-8")

    with pytest.raises(ValueError, match="Expected 3 shard"):
        mpd.merge_durations([raw], tmp_path / "out.json", expected_shards=3)

    bad = raw / "dnd-test-durations-2"
    bad.mkdir(parents=True)
    (bad / ".test_durations_dnd2024").write_text("not-json", encoding="utf-8")
    with pytest.raises(ValueError, match="Malformed shard"):
        mpd.merge_durations([raw], tmp_path / "out.json")


def test_merge_durations_fails_when_empty(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    with pytest.raises(ValueError, match="No valid test durations"):
        mpd.merge_durations([empty_dir], tmp_path / "out.json")

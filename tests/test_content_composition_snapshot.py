"""Canonical encoding, snapshot digest/diff and cross-process determinism tests."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest

from src.content_modules.composition_types import SpecError
from src.content_modules.snapshot import (
    MAX_SAFE_INTEGER,
    canonical_record_bytes,
    compute_snapshot_digest,
    finalize_snapshot,
    parse_snapshot,
    record_digest,
    snapshot_diff,
    snapshot_json,
)


def _minimal_snapshot(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "snapshot_schema_version": 1,
        "canonicalization_version": "record-json-python-v1",
        "strategy": {"strategy_version": 1},
        "runtime": {"id": "test:runtime", "version": 1},
        "target": {"scope": "host"},
        "packages": [],
        "sources": [],
        "tombstones": [],
        "patches": [],
        "provenance": [],
        "order": {"applied_patch_order": []},
        "excluded_optional_patches": [],
        "warnings": [],
    }
    payload.update(overrides)
    return finalize_snapshot(payload)


def test_canonical_numbers_and_minus_zero() -> None:
    assert b"0.125" in canonical_record_bytes({"cr": 0.125})
    assert canonical_record_bytes({"v": -0.0}) == canonical_record_bytes({"v": 0.0})
    assert canonical_record_bytes({"v": 1}) != canonical_record_bytes({"v": 1.0})
    assert canonical_record_bytes({"v": True}) != canonical_record_bytes({"v": 1})
    assert canonical_record_bytes({"n": MAX_SAFE_INTEGER})
    with pytest.raises(SpecError) as exc:
        canonical_record_bytes({"n": MAX_SAFE_INTEGER + 1})
    assert exc.value.code == "snapshot_number_out_of_range"
    with pytest.raises(SpecError):
        canonical_record_bytes({"n": -(MAX_SAFE_INTEGER + 1)})


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_numbers_rejected(bad: float) -> None:
    with pytest.raises(SpecError) as exc:
        canonical_record_bytes({"x": bad})
    assert exc.value.code == "snapshot_nonfinite_number"


def test_unicode_emoji_surrogate_and_key_sorting() -> None:
    value = {"中文": "龙", "emoji": "🐉", "b": (1, 2), "a": 1}
    raw = canonical_record_bytes(value)
    text = raw.decode("utf-8")
    assert "龙" in text and "🐉" in text
    assert text.index('"a"') < text.index('"b"') < text.index('"中文"')
    assert canonical_record_bytes({"b": (1, 2)}) == canonical_record_bytes({"b": [1, 2]})

    with pytest.raises(SpecError):
        canonical_record_bytes({"s": "bad\ud800surrogate"})
    with pytest.raises(SpecError):
        canonical_record_bytes({1: "non_str_key"})  # type: ignore[dict-item]
    with pytest.raises(SpecError):
        canonical_record_bytes({"bytes": b"raw"})
    with pytest.raises(SpecError):
        canonical_record_bytes({"set": {1, 2}})


def test_depth_limit() -> None:
    deep: Any = {"leaf": 1}
    for _ in range(31):
        deep = {"d": deep}
    canonical_record_bytes(deep)
    too_deep = {"leaf": 1}
    for _ in range(33):
        too_deep = {"d": too_deep}
    with pytest.raises(SpecError) as exc:
        canonical_record_bytes(too_deep)
    assert exc.value.code == "snapshot_depth_exceeded"


def test_record_digest_pure_record_only() -> None:
    assert record_digest({"b": 2, "a": 1}) == record_digest({"a": 1, "b": 2})
    assert record_digest({"a": 1}) != record_digest({"a": True})


def test_snapshot_digest_excludes_self_and_detects_tampering() -> None:
    snap = _minimal_snapshot()
    assert snap["snapshot_digest"] == compute_snapshot_digest(snap)
    assert parse_snapshot(snapshot_json(snap))["snapshot_digest"] == snap["snapshot_digest"]
    assert parse_snapshot(json.dumps(snap, ensure_ascii=False))["snapshot_digest"] == snap["snapshot_digest"]

    tampered = dict(snap)
    tampered["provenance"] = [{"origin_package_id": "p"}]
    with pytest.raises(SpecError) as exc:
        parse_snapshot(tampered)
    assert exc.value.code == "snapshot_digest_mismatch"

    bad_schema = dict(snap)
    bad_schema["snapshot_schema_version"] = 2
    with pytest.raises(SpecError) as exc:
        parse_snapshot(bad_schema)
    assert exc.value.code == "snapshot_schema_unsupported"


@pytest.mark.parametrize("field, changed_value", [
    ("provenance", [{"ref": {"id": "x"}}]),
    ("order", {"applied_patch_order": ["p1"]}),
    ("excluded_optional_patches", [{"patch_ref": "x", "code": "definition_patch_target_missing"}]),
    ("packages", [{"package_id": "pack-a", "package_version": "1"}]),
])
def test_changing_provenance_order_packages_changes_digest(field: str, changed_value: Any) -> None:
    a = _minimal_snapshot()
    b = _minimal_snapshot(**{field: changed_value})
    assert a["snapshot_digest"] != b["snapshot_digest"]


def _with_records(records: list[tuple[str, dict[str, Any]]], order: list[str] | None = None) -> dict[str, Any]:
    sources = [{
        "source": "module:pack-alpha",
        "kind_owners": {"relic_seed": "pack:pack-alpha"},
        "records": [
            {"kind": "relic_seed", "id": rid, "schema_version": 1, "digest": record_digest(val), "value": val}
            for rid, val in sorted(records)
        ],
    }]
    return _minimal_snapshot(sources=sources, order={"applied_patch_order": order or []})


def test_snapshot_diff_added_removed_changed_and_order() -> None:
    old = _with_records([("keep", {"relic_id": "keep", "tier": 1}), ("gone", {"relic_id": "gone", "tier": 1}), ("edit", {"relic_id": "edit", "tier": 1, "note": None})], order=["p1"])
    new = _with_records([("keep", {"relic_id": "keep", "tier": 1}), ("add", {"relic_id": "add", "tier": 1}), ("edit", {"relic_id": "edit", "tier": 2})], order=["p2"])

    diff = snapshot_diff(snapshot_json(old), snapshot_json(new))
    assert [item["ref"]["id"] for item in diff["added"]] == ["add"]
    assert [item["ref"]["id"] for item in diff["removed"]] == ["gone"]
    assert [item["ref"]["id"] for item in diff["changed"]] == ["edit"]
    changed = diff["changed"][0]
    assert set(changed["changed_fields"]) == {"tier", "note"}
    assert "after" not in changed and "before" not in changed  # default does not leak values
    assert diff["patch_order_changed"] is True
    assert diff["target_changed"] is False

    with_values = snapshot_diff(old, new, include_values=True)
    assert with_values["changed"][0]["after"]["tier"] == 2

    reordered = _with_records([("keep", {"relic_id": "keep", "tier": 1}), ("gone", {"relic_id": "gone", "tier": 1}), ("edit", {"relic_id": "edit", "tier": 1, "note": None})], order=["p9"])
    assert snapshot_diff(old, reordered)["patch_order_changed"] is True

    target_moved = _minimal_snapshot(target={"scope": "ruleset", "runtime_id": "test:runtime"})
    assert snapshot_diff(old, target_moved)["target_changed"] is True


def test_subprocess_snapshot_bytes_identical_across_hash_seeds(tmp_path: Path) -> None:
    script = tmp_path / "gen_snapshot.py"
    script.write_text(
        "\n".join([
            "import sys",
            "from src.content_modules.snapshot import canonical_record_bytes, finalize_snapshot",
            "payload = {'b': [0.125, -0.0, 2**53 - 1], 'a': {'中文': '龙🐉', 'z': True}}",
            "payload['sources'] = sorted([{'source': 'module:b', 'v': 2}, {'source': 'module:a', 'v': 1}], key=lambda x: x['source'])",
            "sys.stdout.write(canonical_record_bytes(finalize_snapshot(payload)).decode('utf-8'))",
        ]),
        encoding="utf-8",
    )
    outputs = []
    for seed in ("1", "987654"):
        env = os.environ.copy()
        env["PYTHONHASHSEED"] = seed
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
        proc = subprocess.run(
            [sys.executable, str(script)], env=env, capture_output=True, timeout=60, check=False,
        )
        assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
        assert proc.stdout
        outputs.append(proc.stdout)
    assert outputs[0] == outputs[1]

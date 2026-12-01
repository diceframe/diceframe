"""Regression tests for PERF-01 (EventBatch ledger) and CREATOR-01 (per-project storage)."""

from __future__ import annotations

import concurrent.futures
import json
import os
import zipfile
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest

from src.creator import projects as projects_module
from src.creator.projects import CreatorProjectStore
from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.events import (
    EventBatchError, _IndexedLedger, apply_event_batch, stable_batch_id,
)


def _make_batch(version: int, *, intent_suffix: str = "", amount: int = 1) -> dict[str, Any]:
    intent_id = f"intent-{version}{intent_suffix}"
    intent = {"intent_id": intent_id, "type": "counter.add", "amount": amount, "v": version}
    return {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent_id,
        "expected_version": version,
        "result_version": version + 1,
        "events": [
            {"type": "counter.added", "amount": amount, "tags": ["test"]},
        ],
    }


def _counter_reducer(state: dict[str, Any], event: dict[str, Any]) -> None:
    if event.get("type") == "counter.added":
        state["counter"] = int(state.get("counter", 0)) + int(event["amount"])


# ---------------------------------------------------------------------------
# PERF-01: EventBatch ledger immutability, indexing, replay & rollback
# ---------------------------------------------------------------------------


def test_ledger_apply_does_not_mutate_input_and_isolates_new_batch() -> None:
    snapshot = {"version": 0, "counter": 0}
    plain_ledger: list[dict[str, Any]] = []
    batch0 = _make_batch(0, amount=5)

    snap1, ledger1, dup1 = apply_event_batch(snapshot, plain_ledger, batch0, _counter_reducer)
    assert dup1 is False
    assert plain_ledger == []
    assert snapshot == {"version": 0, "counter": 0}
    assert snap1 == {"version": 1, "counter": 5}
    assert len(ledger1) == 1

    # Mutating caller's batch dict must not corrupt committed ledger entry.
    batch0["events"][0]["amount"] = 999
    assert ledger1[0]["events"][0]["amount"] == 5

    # Applying a second batch leaves ledger1 intact and returns an independent list.
    batch1 = _make_batch(1, amount=3)
    snap2, ledger2, dup2 = apply_event_batch(snap1, ledger1, batch1, _counter_reducer)
    assert dup2 is False
    assert len(ledger1) == 1
    assert len(ledger2) == 2
    assert snap2 == {"version": 2, "counter": 8}

    # Replaying an earlier batch is O(1) idempotent and does not invoke reducer.
    replayed_snap, replayed_ledger, is_dup = apply_event_batch(
        snap2,
        ledger2,
        _make_batch(0, amount=5),
        lambda s, _e: s.clear(),
    )
    assert is_dup is True
    assert replayed_snap == snap2
    assert replayed_ledger == ledger2
    assert replayed_ledger is not ledger2

    # Same batch_id with a different intent_id still raises EventBatchError.
    conflicting = deepcopy(ledger2[0])
    conflicting["intent_id"] = "different-intent"
    with pytest.raises(EventBatchError, match="conflicts with an existing intent"):
        apply_event_batch(snap2, ledger2, conflicting, _counter_reducer)

    # JSON serialization and deepcopy remain 100% compatible with plain list.
    assert json.loads(json.dumps(ledger2)) == list(ledger2)
    deep_copied = deepcopy(ledger2)
    assert deep_copied == ledger2
    assert deep_copied is not ledger2
    assert deep_copied[0] is not ledger2[0]


def test_indexed_ledger_deepcopy_registers_memo_before_recursing() -> None:
    snapshot = {"version": 0, "counter": 0}
    _, ledger, _ = apply_event_batch(snapshot, [], _make_batch(0), _counter_reducer)
    # A direct self-reference forces deepcopy to consult the memo for the ledger
    # itself; without registering it before recursing this hits RecursionError.
    ledger.append(ledger)

    copied = deepcopy(ledger)

    assert copied is not ledger
    assert copied[0] is not ledger[0]
    assert copied[1] is copied


def test_ledger_index_stays_consistent_after_round_rollback_and_clear() -> None:
    instance = GameInstance(game_key=("web", "perf-rollback", "bot"))
    ruleset_runtime.bind(instance, {"id": "test-rt", "state_schema_version": 1})

    snap = {"version": 0, "counter": 0}
    ledger: list[dict[str, Any]] = []
    for v in range(3):
        snap, ledger, dup = apply_event_batch(snap, ledger, _make_batch(v, amount=1), _counter_reducer)
        assert dup is False
    ruleset_runtime.replace_state(instance, snap)
    ruleset_runtime.replace_event_ledger(instance, ledger)

    entry = ruleset_runtime.round_entry_snapshot(instance)
    assert entry["ledger_length"] == 3
    assert entry["ledger_last_batch_id"] == ledger[-1]["batch_id"]

    # Apply two more batches during the round.
    b3 = _make_batch(3, amount=10)
    b4 = _make_batch(4, amount=20)
    snap, ledger, _ = apply_event_batch(snap, ledger, b3, _counter_reducer)
    snap, ledger, _ = apply_event_batch(snap, ledger, b4, _counter_reducer)
    ruleset_runtime.replace_state(instance, snap)
    ruleset_runtime.replace_event_ledger(instance, ledger)
    assert len(ruleset_runtime.event_ledger(instance)) == 5

    # Roll back to round entry via del ledger[length:].
    assert ruleset_runtime.restore_round_entry(instance, entry) is True
    rewound = ruleset_runtime.event_ledger(instance)
    assert len(rewound) == 3

    # Pre-entry batch is still detected as duplicate.
    _, _, is_dup = apply_event_batch(
        ruleset_runtime.state(instance), rewound, _make_batch(1, amount=1), _counter_reducer
    )
    assert is_dup is True

    # Rolled-back batch b3 is no longer in the ledger and can be applied fresh.
    snap_after, ledger_after, dup_after = apply_event_batch(
        ruleset_runtime.state(instance), rewound, b3, _counter_reducer
    )
    assert dup_after is False
    assert snap_after == {"version": 4, "counter": 13}
    assert len(ledger_after) == 4

    # Clearing the ledger invalidates/clears the index as well.
    ledger_after.clear()
    snap_zero, ledger_zero, dup_zero = apply_event_batch(
        {"version": 0, "counter": 0}, ledger_after, _make_batch(0, amount=2), _counter_reducer
    )
    assert dup_zero is False
    assert snap_zero == {"version": 1, "counter": 2}
    assert len(ledger_zero) == 1


def test_intent_conflict_lookup_is_o1_on_large_ledger(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#966's intent conflict check must hit the index, never rescan the ledger."""
    size = 4000
    entries = [
        {
            "batch_id": f"batch_{idx:032x}",
            "intent_id": f"intent-{idx}",
            "expected_version": idx,
            "result_version": idx + 1,
            "events": [],
        }
        for idx in range(size)
    ]
    ledger = _IndexedLedger(entries)
    # Warm both indexes, then forbid any rebuild: a rebuild is the O(N) scan
    # that PERF-01 exists to remove.
    assert ledger.find_batch(entries[0]["batch_id"]) is entries[0]
    assert ledger._intent_index is not None
    assert ledger.find_by_intent_id(f"intent-{size - 1}") is entries[-1]
    assert ledger.has_intent_id(f"intent-{size - 1}") is True
    assert ledger.has_intent_id("intent-missing") is False

    def _no_rebuild(*_args: Any, **_kwargs: Any) -> dict[str, int]:
        raise AssertionError("intent_id conflict check rebuilt the O(N) index")

    monkeypatch.setattr(_IndexedLedger, "_build_index", _no_rebuild)

    snapshot = {"version": size, "counter": 0}
    conflicting = {
        "batch_id": "batch_" + "f" * 32,
        "intent_id": f"intent-{size - 1}",
        "expected_version": size,
        "result_version": size + 1,
        "events": [{"type": "counter.added", "amount": 1}],
    }
    with pytest.raises(EventBatchError, match="intent_id was already used"):
        apply_event_batch(snapshot, ledger, conflicting, _counter_reducer)

    # Exact reference-scan equivalence for a plain list ledger (#966 semantics).
    with pytest.raises(EventBatchError, match="intent_id was already used"):
        apply_event_batch(snapshot, list(entries), conflicting, _counter_reducer)

    # A genuinely new intent still applies, and the clone carries the indexes.
    fresh = {
        "batch_id": "batch_" + "e" * 32,
        "intent_id": "intent-fresh",
        "expected_version": size,
        "result_version": size + 1,
        "events": [{"type": "counter.added", "amount": 7}],
    }
    updated, next_ledger, duplicate = apply_event_batch(
        snapshot, ledger, fresh, _counter_reducer,
    )
    assert duplicate is False
    assert updated == {"version": size + 1, "counter": 7}
    assert next_ledger.has_intent_id("intent-fresh")
    assert len(ledger) == size  # input untouched


def test_newest_entry_in_place_mutation_keeps_previous_snapshot_isolated() -> None:
    """combat/engine.py appends derived events to the just-committed entry."""
    snapshot0 = {"version": 0, "counter": 0}
    snapshot1, ledger0, _ = apply_event_batch(
        snapshot0, [], _make_batch(0, amount=1), _counter_reducer,
    )
    previous = deepcopy(list(ledger0))

    _snapshot2, ledger1, _ = apply_event_batch(
        snapshot1, ledger0, _make_batch(1, amount=2), _counter_reducer,
    )
    # The newest entry is a private deepcopy, so extending it in place cannot
    # leak into the previous ledger snapshot.
    ledger1[-1]["events"].append({"type": "derived", "amount": 0})

    assert list(ledger0) == previous
    assert all(event["type"] != "derived" for event in ledger0[-1]["events"])
    assert ledger1[-1]["events"][-1] == {"type": "derived", "amount": 0}
    # Committed historical entries are shared by contract and must stay
    # immutable; isolation for them comes from never mutating them.
    assert ledger1[0] is ledger0[0]
    assert ledger1[-1] is not ledger0[-1]


def test_intent_index_tracks_structural_mutations() -> None:
    ledger = _IndexedLedger([
        {"batch_id": "batch_a", "intent_id": "i0", "events": []},
        {"batch_id": "batch_b", "intent_id": "i1", "events": []},
    ])
    assert ledger.find_by_intent_id("i1") is ledger[1]

    ledger.append({"batch_id": "batch_c", "intent_id": "i2", "events": []})
    assert ledger.has_intent_id("i2") is True

    ledger[0] = {"batch_id": "batch_a", "intent_id": "i0-renamed", "events": []}
    assert ledger.has_intent_id("i0") is False
    assert ledger.has_intent_id("i0-renamed") is True

    ledger.pop()
    assert ledger.has_intent_id("i2") is False

    ledger.extend([{"batch_id": "batch_d", "intent_id": "i3", "events": []}])
    assert ledger.has_intent_id("i3") is True

    del ledger[0]
    assert ledger.has_intent_id("i0-renamed") is False

    clone = ledger.copy()
    assert clone.has_intent_id("i3") is True
    copied = deepcopy(ledger)
    assert copied.has_intent_id("i3") is True

    ledger.clear()
    assert ledger.has_intent_id("i3") is False
    assert ledger._intent_index == {}


# ---------------------------------------------------------------------------
# CREATOR-01: Per-project storage, migration, concurrency, CAS & atomicity
# ---------------------------------------------------------------------------


_PLUGIN_JSON = json.dumps(
    {
        "schema_version": 1,
        "id": "harbor-pack",
        "name": "Harbor Pack",
        "version": "1.0.0",
        "plugin_type": "content-pack",
    }
)


def test_creator_legacy_monolithic_json_migrates_idempotently_and_preserves_state(tmp_path: Path) -> None:
    legacy_path = tmp_path / "creator-projects.json"
    legacy_payload = {
        "schema_version": 1,
        "projects": {
            "project-legacy001": {
                "owner_id": "alice",
                "name": "Legacy Harbor",
                "revision": 2,
                "files": {
                    "plugin.json": _PLUGIN_JSON,
                    "manuscript/01-intro.md": "## Intro\nv2\n",
                },
                "source": {"kind": "world", "id": "harbor"},
                "checkpoints": [
                    {"revision": 1, "updated_at": "2026-01-01T00:00:00Z", "label": "task"},
                    {"revision": 2, "updated_at": "2026-01-01T00:01:00Z"},
                ],
                "history": [
                    {"revision": 2, "path": "manuscript/01-intro.md", "before": "## Intro\nv1\n"},
                ],
                "history_floor": 1,
                "build_receipts": [],
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-01T00:01:00Z",
            },
            "project-legacy002": {
                "owner_id": "bob",
                "name": "Bob Project",
                "revision": 0,
                "files": {},
                "source": {},
                "checkpoints": [],
                "build_receipts": [],
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-01T00:00:00Z",
            },
        },
    }
    legacy_path.write_text(json.dumps(legacy_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    store = CreatorProjectStore(legacy_path)
    alice_list = store.list("alice")["projects"]
    assert [row["id"] for row in alice_list] == ["project-legacy001"]
    assert [row["id"] for row in store.list("bob")["projects"]] == ["project-legacy002"]

    # Legacy file is safely backed up, and per-project files exist.
    assert not legacy_path.exists()
    assert (tmp_path / "creator-projects.json.legacy.bak").exists()
    projects_dir = tmp_path / "creator-projects.projects"
    assert (projects_dir / "project-legacy001.json").exists()
    assert (projects_dir / "project-legacy002.json").exists()

    # Undo and build/export parity work on the migrated project.
    read_before = store.read("alice", "project-legacy001")["project"]
    assert read_before["undo"] == {"to_revision": 1}
    undone = store.undo("alice", "project-legacy001", expected_revision=2)
    assert undone["undone_to"] == 1
    assert undone["project"]["revision"] == 3
    assert undone["project"]["files"]["manuscript/01-intro.md"] == "## Intro\nv1\n"

    built = store.build("alice", "project-legacy001", expected_revision=3)
    assert built["ok"] is True
    with zipfile.ZipFile(BytesIO(built["payload"])) as zf:
        assert "harbor-pack/plugin.json" in zf.namelist()

    # Re-opening store is idempotent and preserves the updated revision (3).
    reopened = CreatorProjectStore(legacy_path)
    assert reopened.read("alice", "project-legacy001")["project"]["revision"] == 3


def test_creator_legacy_migration_fails_closed_on_corrupt_or_invalid_json(tmp_path: Path) -> None:
    corrupt_path = tmp_path / "corrupt-projects.json"
    corrupt_path.write_text("{not-json", encoding="utf-8")
    store = CreatorProjectStore(corrupt_path)
    with pytest.raises(ValueError, match="损坏"):
        store.list("alice")
    # Corrupt legacy file is never deleted or silently discarded.
    assert corrupt_path.exists()

    bad_ver_path = tmp_path / "badver-projects.json"
    bad_ver_path.write_text(json.dumps({"schema_version": 99, "projects": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="不支持"):
        CreatorProjectStore(bad_ver_path).list("alice")
    assert bad_ver_path.exists()

    bool_ver_path = tmp_path / "boolver-projects.json"
    bool_ver_path.write_text(json.dumps({"schema_version": True, "projects": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="不支持"):
        CreatorProjectStore(bool_ver_path).list("alice")
    assert bool_ver_path.exists()

    # Per-project file with boolean schema_version also fails closed.
    store = CreatorProjectStore(tmp_path / "per-proj-bool.json")
    pid = store.create("alice", "Valid")["project"]["id"]
    proj_file = tmp_path / "per-proj-bool.projects" / f"{pid}.json"
    raw = json.loads(proj_file.read_text(encoding="utf-8"))
    raw["schema_version"] = True
    proj_file.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="不支持"):
        store.read("alice", pid)


def test_creator_list_summary_cache_detects_same_size_same_mtime_update_across_instances(
    tmp_path: Path,
) -> None:
    store_path = tmp_path / "creator-projects.json"
    store_a = CreatorProjectStore(store_path)
    store_b = CreatorProjectStore(store_path)

    pid = store_a.create("alice", "Alpha")["project"]["id"]
    # Populate store_a's summary cache.
    first_list = store_a.list("alice")["projects"]
    assert first_list[0]["name"] == "Alpha"
    assert first_list[0]["revision"] == 0

    proj_file = tmp_path / "creator-projects.projects" / f"{pid}.json"
    before_stat = proj_file.stat()

    # Second instance performs a same-length rename ("Alpha" -> "Bravo") that is
    # written atomically: the payload length is unchanged but the file is replaced.
    project = store_b._read_project_file(pid)
    assert project is not None
    project["name"] = "Bravo"
    store_b._write_project_atomic(pid, project)
    # Force identical mtime_ns (simulating coarse Windows NTFS timer ticks).
    os.utime(proj_file, ns=(before_stat.st_atime_ns, before_stat.st_mtime_ns))

    after_stat = proj_file.stat()
    # The regression is only meaningful if size and mtime are truly identical;
    # the replacement inode is what distinguishes the new content.
    assert after_stat.st_size == before_stat.st_size
    assert after_stat.st_mtime_ns == before_stat.st_mtime_ns
    assert after_stat.st_ino != before_stat.st_ino

    refreshed = store_a.list("alice")["projects"]
    assert refreshed[0]["name"] == "Bravo"
    assert refreshed[0]["revision"] == 0


def test_creator_concurrent_different_project_updates_never_clobber(tmp_path: Path) -> None:
    store = CreatorProjectStore(tmp_path / "creator-projects.json")
    project_ids = [store.create("alice", f"Project {i}")["project"]["id"] for i in range(8)]
    iterations = 10

    def worker(pid: str) -> int:
        # Use a separate store instance per thread to verify cross-instance locking too.
        local_store = CreatorProjectStore(tmp_path / "creator-projects.json")
        rev = 0
        for step in range(iterations):
            res = local_store.update(
                "alice",
                pid,
                expected_revision=rev,
                files={f"notes/{step}.md": f"{pid}:{step}"},
            )
            rev = res["project"]["revision"]
        return rev

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        revisions = list(pool.map(worker, project_ids))

    assert revisions == [iterations] * len(project_ids)
    for pid in project_ids:
        proj = store.read("alice", pid)["project"]
        assert proj["revision"] == iterations
        assert len(proj["files"]) == iterations
        assert proj["files"][f"notes/{iterations - 1}.md"] == f"{pid}:{iterations - 1}"


def test_creator_concurrent_same_project_revision_cas_rejects_stale_writers(tmp_path: Path) -> None:
    store = CreatorProjectStore(tmp_path / "creator-projects.json")
    pid = store.create("alice", "Shared")["project"]["id"]
    store.update("alice", pid, expected_revision=0, files={"README.md": "v1"})

    def contend(idx: int) -> str:
        try:
            store.update("alice", pid, expected_revision=1, files={"README.md": f"winner-{idx}"})
            return "ok"
        except ValueError as exc:
            if "版本已变化" in str(exc):
                return "conflict"
            raise

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(contend, range(8)))

    assert outcomes.count("ok") == 1
    assert outcomes.count("conflict") == 7
    final = store.read("alice", pid)["project"]
    assert final["revision"] == 2
    assert final["files"]["README.md"].startswith("winner-")


def test_creator_failed_write_is_atomic_and_leaves_no_temp_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = CreatorProjectStore(tmp_path / "creator-projects.json")
    pid = store.create("alice", "Atomic")["project"]["id"]
    store.update("alice", pid, expected_revision=0, files={"README.md": "original"})
    before = store.read("alice", pid)["project"]

    def failing_replace(_src: Any, _dst: Any) -> None:
        raise OSError("simulated disk failure")

    monkeypatch.setattr(os, "replace", failing_replace)
    with pytest.raises(OSError, match="simulated disk failure"):
        store.update("alice", pid, expected_revision=1, files={"README.md": "corrupted"})

    monkeypatch.undo()
    after = store.read("alice", pid)["project"]
    assert after["revision"] == 1
    assert after["files"] == before["files"]

    projects_dir = tmp_path / "creator-projects.projects"
    leftover_tmps = [p.name for p in projects_dir.iterdir() if p.name.endswith(".tmp")]
    assert leftover_tmps == []


def test_creator_atomic_replace_retries_transient_permission_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows AV/indexers can briefly lock the temp file during os.replace."""
    store = CreatorProjectStore(tmp_path / "creator-projects.json")
    pid = store.create("alice", "Retry")["project"]["id"]
    real_replace = os.replace
    attempts: list[str] = []

    def flaky_replace(src: Any, dst: Any) -> None:
        attempts.append(str(dst))
        if len(attempts) < projects_module._REPLACE_ATTEMPTS:
            raise PermissionError("simulated antivirus/indexer share lock")
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", flaky_replace)
    updated = store.update("alice", pid, expected_revision=0, files={"README.md": "ok"})

    assert len(attempts) == projects_module._REPLACE_ATTEMPTS
    assert updated["project"]["files"]["README.md"] == "ok"
    assert store.read("alice", pid)["project"]["files"]["README.md"] == "ok"


def test_creator_atomic_replace_gives_up_after_retry_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = CreatorProjectStore(tmp_path / "creator-projects.json")
    pid = store.create("alice", "Locked")["project"]["id"]
    attempts: list[str] = []

    def always_locked(_src: Any, dst: Any) -> None:
        attempts.append(str(dst))
        raise PermissionError("simulated persistent lock")

    monkeypatch.setattr(os, "replace", always_locked)
    with pytest.raises(PermissionError, match="persistent lock"):
        store.update("alice", pid, expected_revision=0, files={"README.md": "nope"})

    assert len(attempts) == projects_module._REPLACE_ATTEMPTS
    projects_dir = tmp_path / "creator-projects.projects"
    leftover_tmps = [p.name for p in projects_dir.iterdir() if p.name.endswith(".tmp")]
    assert leftover_tmps == []


def test_creator_list_corrupt_project_reports_read_only_failure(tmp_path: Path) -> None:
    """A read-only listing must not claim it refused to keep writing."""
    store = CreatorProjectStore(tmp_path / "creator-projects.json")
    pid = store.create("alice", "Corrupt")["project"]["id"]
    proj_file = tmp_path / "creator-projects.projects" / f"{pid}.json"
    proj_file.write_text("{not-json", encoding="utf-8")

    with pytest.raises(ValueError) as excinfo:
        store.list("alice")

    message = str(excinfo.value)
    assert "无法读取" in message
    assert "已拒绝继续写入" not in message
    assert proj_file.exists()


def test_creator_single_project_update_touches_only_target_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = CreatorProjectStore(tmp_path / "creator-projects.json")
    pids = []
    for i in range(20):
        pid = store.create("alice", f"P{i}")["project"]["id"]
        store.update("alice", pid, expected_revision=0, files={"README.md": f"init-{i}"})
        pids.append(pid)

    target_pid = pids[0]
    read_files: list[str] = []
    written_files: list[str] = []
    orig_read_text = Path.read_text
    orig_write_text = Path.write_text

    def spy_read(self: Path, *args: Any, **kwargs: Any) -> str:
        read_files.append(self.name)
        return orig_read_text(self, *args, **kwargs)

    def spy_write(self: Path, *args: Any, **kwargs: Any) -> int:
        written_files.append(self.name)
        return orig_write_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", spy_read)
    monkeypatch.setattr(Path, "write_text", spy_write)

    updated = store.update("alice", target_pid, expected_revision=1, files={"README.md": "v2"})
    assert updated["project"]["revision"] == 2
    assert read_files == [f"{target_pid}.json"]
    assert len(written_files) == 1
    assert written_files[0].startswith(f".{target_pid}.")
    assert written_files[0].endswith(".tmp")


def test_creator_history_floor_and_export_parity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(projects_module, "_MAX_HISTORY_ENTRIES", 2)
    store = CreatorProjectStore(tmp_path / "creator-projects.json")
    pid = store.create("alice", "Parity")["project"]["id"]
    store.update("alice", pid, expected_revision=0, files={"plugin.json": _PLUGIN_JSON, "a.md": "v1"})
    store.mark_checkpoint("alice", pid, revision=1)
    for rev in range(1, 5):
        store.update("alice", pid, expected_revision=rev, files={"a.md": f"v{rev + 1}"})

    with pytest.raises(ValueError, match="保留范围"):
        store.undo("alice", pid, expected_revision=5, to_revision=1)

    undone = store.undo("alice", pid, expected_revision=5, to_revision=4)
    assert undone["project"]["files"]["a.md"] == "v4"

    sub = store.submission("alice", pid, expected_revision=6)
    assert sub["ok"] is True
    assert sub["submission"]["release_tag"] == "v1.0.0"
    assert "payload" not in sub

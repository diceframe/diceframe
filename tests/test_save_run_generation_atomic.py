"""Run switch must commit state.json and chatlog.jsonl as one generation (SAVE-01)."""
import io
import json
import zipfile
from pathlib import Path

import pytest

from src.engine import persistence
from src.engine.game_instance import GameInstance, GameRegistry
from src.webui.services.game_packages import GamePackageDependencies, GamePackageService

KEY = ("web", "gen", "bot")


class Crash(Exception):
    pass


def entries(prefix: str, n: int) -> list[dict]:
    return [{"round": i + 1, "content": f"{prefix}-{i + 1}"} for i in range(n)]


def game_dir(tmp_path: Path) -> Path:
    return tmp_path / "saves" / "web#gen#bot"


def chat_lines(tmp_path: Path) -> list[str]:
    text = (game_dir(tmp_path) / "chatlog.jsonl").read_text(encoding="utf-8")
    return [json.loads(x)["content"] for x in text.splitlines() if x.strip()]


async def seeded(tmp_path: Path, old_n: int = 5) -> tuple[GameRegistry, GameInstance]:
    reg = GameRegistry(tmp_path / "saves")
    inst = GameInstance(game_key=KEY)
    inst.log = entries("old", old_n)
    await reg.save(inst)
    return reg, inst


def switch_run(inst: GameInstance, n: int) -> str:
    old = inst.run_id
    inst.run_id = "run_new"
    inst.log = entries("new", n)
    return old


async def reload(tmp_path: Path) -> GameInstance:
    loaded = await GameRegistry(tmp_path / "saves").load(KEY)
    assert loaded is not None
    return loaded


def crash_on(monkeypatch, *, write_pattern: str | None = None, replace_to: str | None = None, error=Crash):
    real_write, real_replace = Path.write_text, Path.replace

    def write_text(self, *a, **k):
        if write_pattern and write_pattern in self.name:
            raise error("write")
        return real_write(self, *a, **k)

    def replace(self, target):
        if replace_to and Path(target).name == replace_to:
            raise error("replace")
        return real_replace(self, target)

    monkeypatch.setattr(Path, "write_text", write_text)
    monkeypatch.setattr(Path, "replace", replace)


SIZES = [0, 3, 150]  # empty, short, longer than the 100-entry core window


@pytest.mark.asyncio
@pytest.mark.parametrize("n", SIZES)
@pytest.mark.parametrize("boundary", [
    {"write_pattern": "pending.jsonl"},
    {"write_pattern": "state.tmp.json"},
    {"replace_to": "state.backup.json"},
    {"replace_to": "state.json"},
])
async def test_crash_before_state_commit_keeps_old_generation(tmp_path, monkeypatch, n, boundary):
    reg, inst = await seeded(tmp_path)
    switch_run(inst, n)
    old_cursor = inst.last_saved_log_count
    with monkeypatch.context() as m:
        crash_on(m, **boundary)
        with pytest.raises(Crash):
            await reg.save(inst)
    assert inst.last_saved_log_count == old_cursor
    restored = await reload(tmp_path)
    assert restored.run_id != "run_new"
    assert [e["content"] for e in restored.log] == [f"old-{i + 1}" for i in range(5)]


@pytest.mark.asyncio
@pytest.mark.parametrize("n", SIZES)
async def test_crash_after_state_commit_before_promotion_rolls_forward(tmp_path, monkeypatch, n):
    reg, inst = await seeded(tmp_path)
    switch_run(inst, n)
    with monkeypatch.context() as m:
        crash_on(m, replace_to="chatlog.jsonl")
        with pytest.raises(Crash):
            await reg.save(inst)
    # state.json is committed, old chatlog.jsonl still on disk.
    assert json.loads((game_dir(tmp_path) / "state.json").read_text("utf-8"))["run_id"] == "run_new"
    assert "old-1" in chat_lines(tmp_path)
    restored = await reload(tmp_path)
    assert restored.run_id == "run_new"
    assert [e["content"] for e in restored.log] == [f"new-{i + 1}" for i in range(n)]
    assert "old-1" not in chat_lines(tmp_path)
    assert not list(game_dir(tmp_path).glob("*.pending.jsonl"))


@pytest.mark.asyncio
async def test_save_after_interrupted_promotion_never_appends_to_old_run(tmp_path, monkeypatch):
    reg, inst = await seeded(tmp_path)
    switch_run(inst, 3)
    with monkeypatch.context() as m:
        crash_on(m, replace_to="chatlog.jsonl")
        with pytest.raises(Crash):
            await reg.save(inst)
    inst.log.append({"round": 4, "content": "new-4"})
    await reg.save(inst)
    assert chat_lines(tmp_path) == ["new-1", "new-2", "new-3", "new-4"]


@pytest.mark.asyncio
@pytest.mark.parametrize("boundary", [{"write_pattern": "state.tmp.json"}, {"write_pattern": "pending.jsonl"}])
async def test_disk_full_leaves_cursor_and_disk_consistent_and_retry_works(tmp_path, monkeypatch, boundary):
    reg, inst = await seeded(tmp_path)
    switch_run(inst, 4)
    cursor = inst.last_saved_log_count
    with monkeypatch.context() as m:
        crash_on(m, error=OSError, **boundary)
        with pytest.raises(OSError):
            await reg.save(inst)
    assert inst.last_saved_log_count == cursor
    assert chat_lines(tmp_path) == [f"old-{i + 1}" for i in range(5)]
    await reg.save(inst)  # retry succeeds
    assert inst.last_saved_log_count == 4
    restored = await reload(tmp_path)
    assert restored.run_id == "run_new"
    assert [e["content"] for e in restored.log] == [f"new-{i + 1}" for i in range(4)]


@pytest.mark.asyncio
async def test_stale_pending_from_abandoned_run_is_never_adopted(tmp_path, monkeypatch):
    reg, inst = await seeded(tmp_path)
    switch_run(inst, 2)
    with monkeypatch.context() as m:
        crash_on(m, write_pattern="state.tmp.json")
        with pytest.raises(Crash):
            await reg.save(inst)
    assert list(game_dir(tmp_path).glob("*.pending.jsonl"))
    # A different run commits later; the orphan must be discarded, not promoted.
    inst.run_id = "run_other"
    inst.log = entries("other", 2)
    await reg.save(inst)
    assert chat_lines(tmp_path) == ["other-1", "other-2"]
    assert not list(game_dir(tmp_path).glob("*.pending.jsonl"))


@pytest.mark.asyncio
async def test_legacy_save_without_pending_loads_appends_and_switches_run(tmp_path):
    d = game_dir(tmp_path)
    reg, inst = await seeded(tmp_path, old_n=3)
    assert not list(d.glob("*.pending.jsonl"))  # legacy layout: state.json + chatlog.jsonl only
    restored = await reload(tmp_path)
    restored.log.append({"round": 4, "content": "old-4"})
    reg2 = GameRegistry(tmp_path / "saves")
    reg2.register(restored)
    await reg2.save(restored)
    assert chat_lines(tmp_path) == ["old-1", "old-2", "old-3", "old-4"]
    reg3 = GameRegistry(tmp_path / "saves")
    again = await reg3.load(KEY)
    assert len(again.log) == 4
    await again.reset()
    await reg3.save(again)
    final = await reload(tmp_path)
    assert final.run_id == again.run_id and final.log == []


@pytest.mark.asyncio
async def test_rollback_truncation_and_backup_fallback_still_work(tmp_path):
    reg, inst = await seeded(tmp_path, old_n=5)
    inst.log.pop()
    await reg.save(inst)
    assert chat_lines(tmp_path) == [f"old-{i + 1}" for i in range(4)]
    inst.log.append({"round": 5, "content": "old-5b"})
    await reg.save(inst)
    (game_dir(tmp_path) / "state.json").write_text("{broken", encoding="utf-8")
    restored = await reload(tmp_path)
    assert restored.run_id == inst.run_id
    assert restored.log[-1]["content"] in {"old-5b", "old-4"}


# --- New Regression Tests Covering Verifier Feedback (1)-(4) ---


@pytest.mark.asyncio
async def test_promotion_oserror_on_save_fails_closed_without_appending_old_log(tmp_path, monkeypatch):
    """Bug 1: OSError during promotion on save() must propagate and not append to stale chatlog."""
    reg, inst = await seeded(tmp_path, old_n=5)
    reg.register(inst)
    switch_run(inst, 3)

    # First save succeeds in committing state.json, but promotion fails
    with monkeypatch.context() as m:
        crash_on(m, replace_to="chatlog.jsonl", error=OSError)
        with pytest.raises(OSError):
            await reg.save(inst)

    # Next save() for the same run also hits promotion OSError: must fail closed,
    # never append to old chatlog.jsonl
    with monkeypatch.context() as m:
        crash_on(m, replace_to="chatlog.jsonl", error=OSError)
        with pytest.raises(OSError):
            await reg.save(inst)

    # chatlog.jsonl is still the uncorrupted old run's chatlog
    assert chat_lines(tmp_path) == [f"old-{i + 1}" for i in range(5)]


@pytest.mark.asyncio
async def test_promotion_oserror_on_load_reads_pending_and_never_leaks_old_chatlog(tmp_path, monkeypatch):
    """Bug 3: If promotion in load() raises OSError, load must read pending, never old chatlog."""
    reg, inst = await seeded(tmp_path, old_n=5)
    reg.register(inst)
    switch_run(inst, 3)

    with monkeypatch.context() as m:
        crash_on(m, replace_to="chatlog.jsonl", error=OSError)
        with pytest.raises(OSError):
            await reg.save(inst)

    # Now load() hits OSError during promotion attempt
    with monkeypatch.context() as m:
        crash_on(m, replace_to="chatlog.jsonl", error=OSError)
        restored = await reload(tmp_path)

    assert restored.run_id == "run_new"
    # Content must come from pending ("new-1..3"), not old chatlog ("old-1..5")
    assert [e["content"] for e in restored.log] == ["new-1", "new-2", "new-3"]


@pytest.mark.asyncio
async def test_retry_save_after_replace_state_failure_retains_replace_history(tmp_path, monkeypatch):
    """Bug 2: If tmp.replace(sp) fails, state.json/backup still preserve persisted_run_id for retry."""
    reg, inst = await seeded(tmp_path, old_n=5)
    reg.register(inst)
    switch_run(inst, 3)

    # Simulate failure on replacing state.json
    with monkeypatch.context() as m:
        crash_on(m, replace_to="state.json", error=OSError)
        with pytest.raises(OSError):
            await reg.save(inst)

    # sp still exists with old run_id because we copied to backup instead of moving sp away!
    state_file = game_dir(tmp_path) / "state.json"
    assert state_file.exists()
    old_state = json.loads(state_file.read_text("utf-8"))
    assert old_state["run_id"] != "run_new"

    # Retry save() now succeeds and replaces history cleanly
    await reg.save(inst)
    assert chat_lines(tmp_path) == ["new-1", "new-2", "new-3"]
    restored = await reload(tmp_path)
    assert restored.run_id == "run_new"
    assert [e["content"] for e in restored.log] == ["new-1", "new-2", "new-3"]


@pytest.mark.asyncio
@pytest.mark.parametrize("old_count", [0, 5])
async def test_backup_fallback_across_run_switch_does_not_splice_new_run_log(tmp_path, old_count):
    """Bug 4: If state.json is corrupted and backup (old run) is loaded, new run logs are never spliced in."""
    reg = GameRegistry(tmp_path / "saves")
    inst = GameInstance(game_key=KEY)
    inst.log = entries("old", old_count)
    await reg.save(inst)
    old_run = inst.run_id

    # Switch to run_B with 150 entries (exceeds 100 core window)
    inst.run_id = "run_large"
    inst.log = entries("new", 150)
    await reg.save(inst)

    # Verify run_B saved cleanly
    assert json.loads((game_dir(tmp_path) / "state.json").read_text("utf-8"))["run_id"] == "run_large"
    assert json.loads((game_dir(tmp_path) / "state.backup.json").read_text("utf-8"))["run_id"] == old_run

    # Corrupt state.json so load() falls back to state.backup.json (old_run)
    (game_dir(tmp_path) / "state.json").write_text("{corrupt", encoding="utf-8")
    restored = await reload(tmp_path)

    assert restored.run_id == old_run
    assert [e["content"] for e in restored.log] == [f"old-{i + 1}" for i in range(old_count)]


@pytest.mark.asyncio
async def test_export_package_reads_pending_run_when_unpromoted(tmp_path, monkeypatch):
    """Bug 4 (export): Exporting an unpromoted run exports new run's pending log, not old chatlog."""
    reg, inst = await seeded(tmp_path, old_n=5)
    reg.register(inst)
    switch_run(inst, 3)

    with monkeypatch.context() as m:
        crash_on(m, replace_to="chatlog.jsonl")
        with pytest.raises(Crash):
            await reg.save(inst)

    # state.json is run_new, but chatlog.jsonl is still old run.
    # Export package must export run_new's chatlog from pending!
    service = GamePackageService(GamePackageDependencies(
        parse_game_key=lambda key: tuple(key.split("|")),
        get_instance=reg.get,
        state_path_for=lambda key: reg.save_dir / f"{key[0]}#{key[1]}#{key[2]}" / "state.json",
        resolve_scene_image_file=lambda ref: None,
        resolve_map_background_file=lambda ref: None,
        save_scene_image_upload=lambda data: {"ok": True},
        save_map_background_upload=lambda data: {"ok": True},
        import_save_zip=reg.import_save_zip,
    ))
    exported = service.export_game_package("web|gen|bot")
    assert exported["ok"] is True, exported

    with zipfile.ZipFile(io.BytesIO(exported["payload"])) as zf:
        exported_chat = zf.read("chatlog.jsonl").decode("utf-8")
        lines = [json.loads(l)["content"] for l in exported_chat.splitlines() if l.strip()]
        assert lines == ["new-1", "new-2", "new-3"]


@pytest.mark.asyncio
async def test_unpromoted_run_switch_preserves_unpromoted_history_in_backup(tmp_path, monkeypatch):
    """If run_B committed state.json with 150 entries but crashed before promotion,
    and then run_C starts, state.backup.json (run_B) must restore all 150 run_B entries,
    never run_A's stale chatlog."""
    reg, inst = await seeded(tmp_path, old_n=5)

    # Switch to run_B with 150 entries
    inst.run_id = "run_B"
    inst.log = entries("run_B", 150)
    with monkeypatch.context() as m:
        crash_on(m, replace_to="chatlog.jsonl")
        with pytest.raises(Crash):
            await reg.save(inst)

    # run_B committed state.json, but pending file is not yet promoted
    state_data = json.loads((game_dir(tmp_path) / "state.json").read_text("utf-8"))
    assert state_data["run_id"] == "run_B"
    assert "old-1" in chat_lines(tmp_path)  # chatlog.jsonl still holds run_A

    # Now switch to run_C with 2 entries and save cleanly
    inst.run_id = "run_C"
    inst.log = entries("run_C", 2)
    await reg.save(inst)

    # state.json is run_C, state.backup.json is run_B
    assert json.loads((game_dir(tmp_path) / "state.json").read_text("utf-8"))["run_id"] == "run_C"
    assert json.loads((game_dir(tmp_path) / "state.backup.json").read_text("utf-8"))["run_id"] == "run_B"

    # Now corrupt state.json: load() must fall back to state.backup.json (run_B)
    (game_dir(tmp_path) / "state.json").write_text("{corrupt", encoding="utf-8")
    restored = await reload(tmp_path)

    assert restored.run_id == "run_B"
    assert len(restored.log) == 150
    assert [e["content"] for e in restored.log] == [f"run_B-{i + 1}" for i in range(150)]
    assert "old-1" not in [e["content"] for e in restored.log]


# --- Verifier follow-up: unlink, cleanup ordering, legacy restore, backup ---


@pytest.mark.asyncio
async def test_pending_unlink_failure_fails_closed(tmp_path, monkeypatch):
    """A locked pending file must fail save(), never be silently left behind."""
    reg, inst = await seeded(tmp_path, old_n=5)
    reg.register(inst)
    switch_run(inst, 3)

    real_unlink = Path.unlink

    def unlink(self, *a, **k):
        if self.name.endswith(".pending.jsonl"):
            raise PermissionError("file is locked")
        return real_unlink(self, *a, **k)

    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", unlink)
        with pytest.raises(PermissionError):
            await reg.save(inst)

    # History is committed but the caller is told the save failed; the stale
    # pending file is still there for the next (successful) attempt to consume.
    assert list(game_dir(tmp_path).glob("*.pending.jsonl"))
    assert chat_lines(tmp_path) == ["new-1", "new-2", "new-3"]


@pytest.mark.asyncio
async def test_stale_pending_never_rolls_back_advanced_history(tmp_path):
    """A leftover pending generation must not truncate history that advanced."""
    reg, inst = await seeded(tmp_path, old_n=5)
    switch_run(inst, 3)
    await reg.save(inst)  # clean run_new: canonical and per-run hold 3 entries

    sp = game_dir(tmp_path) / "state.json"
    run_id = inst.run_id
    pending = persistence._pending_chatlog_path(sp, run_id)
    per_run = persistence._run_chatlog_path(sp, run_id)
    assert pending is not None and per_run is not None

    # Reproduce what a silently swallowed unlink left behind: the initial
    # 3-entry pending snapshot beside a run that later grew to 50 entries.
    initial = "\n".join(
        json.dumps(entry, ensure_ascii=False) for entry in entries("new", 3)
    ) + "\n"
    advanced = "\n".join(
        json.dumps(entry, ensure_ascii=False) for entry in entries("new", 50)
    ) + "\n"
    pending.write_text(initial, encoding="utf-8")
    (game_dir(tmp_path) / "chatlog.jsonl").write_text(advanced, encoding="utf-8")
    per_run.write_text(advanced, encoding="utf-8")
    inst.log = entries("new", 50)
    inst.last_saved_log_count = 50

    await reg.save(inst)

    assert chat_lines(tmp_path) == [f"new-{i + 1}" for i in range(50)]
    assert not pending.exists()


@pytest.mark.asyncio
async def test_run_switch_crash_before_state_commit_keeps_previous_pending(tmp_path, monkeypatch):
    """Switching run_B -> run_C and failing before state.json replaces must not
    delete run_B's only pending history copy."""
    reg, inst = await seeded(tmp_path, old_n=5)

    inst.run_id = "run_B"
    inst.log = entries("run_B", 150)
    with monkeypatch.context() as m:
        crash_on(m, replace_to="chatlog.jsonl")
        with pytest.raises(Crash):
            await reg.save(inst)

    sp = game_dir(tmp_path) / "state.json"
    pending_b = persistence._pending_chatlog_path(sp, "run_B")
    assert pending_b is not None and pending_b.exists()
    assert json.loads(sp.read_text("utf-8"))["run_id"] == "run_B"

    # Switch to run_C; the atomic state.json replace fails (disk full).
    inst.run_id = "run_C"
    inst.log = entries("run_C", 2)
    with monkeypatch.context() as m:
        crash_on(m, replace_to="state.json", error=OSError)
        with pytest.raises(OSError):
            await reg.save(inst)

    assert pending_b.exists()  # cleanup must wait for the commit
    assert json.loads(sp.read_text("utf-8"))["run_id"] == "run_B"
    restored = await reload(tmp_path)
    assert restored.run_id == "run_B"
    assert [e["content"] for e in restored.log] == [f"run_B-{i + 1}" for i in range(150)]


@pytest.mark.asyncio
async def test_legacy_empty_core_log_restores_full_chatlog(tmp_path):
    """A legacy/imported save may keep ``log == []`` in state.json while the
    complete history lives in chatlog.jsonl; that history must not be erased."""
    d = game_dir(tmp_path)
    d.mkdir(parents=True)
    state = {
        "game_key": list(KEY),
        "world_id": "w1", "world_name": "W", "state": "paused",
        "players": {}, "npcs": {}, "round_number": 3,
        "log": [], "summary": {}, "key_facts": [],
    }
    (d / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    (d / "chatlog.jsonl").write_text(
        "\n".join(
            json.dumps({"round": i + 1, "content": f"legacy-{i + 1}"}, ensure_ascii=False)
            for i in range(3)
        ) + "\n",
        encoding="utf-8",
    )

    restored = await reload(tmp_path)

    assert [e["content"] for e in restored.log] == ["legacy-1", "legacy-2", "legacy-3"]


@pytest.mark.asyncio
async def test_backup_recovery_with_corrupt_state_never_reads_newer_run_chatlog(tmp_path):
    """recovered_from_backup + unparsable state.json must fail closed instead of
    reading chatlog.jsonl, which may belong to a newer run."""
    d = game_dir(tmp_path)
    d.mkdir(parents=True)
    backup_state = {
        "game_key": list(KEY),
        "run_id": "run_old",
        "world_id": "w1", "world_name": "W", "state": "paused",
        "players": {}, "npcs": {}, "round_number": 3,
        "log": entries("old", 3), "summary": {}, "key_facts": [],
    }
    (d / "state.backup.json").write_text(
        json.dumps(backup_state, ensure_ascii=False), encoding="utf-8"
    )
    (d / "state.json").write_text("{corrupt", encoding="utf-8")
    (d / "chatlog.jsonl").write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in entries("new", 5)) + "\n",
        encoding="utf-8",
    )
    # No chatlog.backup.jsonl and no per-run file for run_old.

    restored = await reload(tmp_path)

    assert restored.run_id == "run_old"
    assert [e["content"] for e in restored.log] == ["old-1", "old-2", "old-3"]
    # The newer run's chatlog was never read as (or written into) this history.
    assert chat_lines(tmp_path) == [f"new-{i + 1}" for i in range(5)]


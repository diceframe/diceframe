"""Tests for full-instance backup & restore (`FullBackupService` and `/api/sync/handoff/backup/*`)."""

from __future__ import annotations

import asyncio
import io
import json
import os
from pathlib import Path
import sqlite3
import threading
import zipfile

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.engine.game_instance import GameInstance, GameRegistry, GameState
from src.lorebook.store import LorebookStore
from src.memory.delta import MemoryStore
from src.webui.api import WebAPI
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.webui.routes.handoff import register_handoff
import src.webui.services.full_backup as full_backup_mod
from src.webui.services.full_backup import FullBackupService
from src.webui.services.handoff_sync import HandoffError


def _seed_data_dir(data_dir: Path) -> sqlite3.Connection:
    """Create a realistic DiceFrame `data/` layout including an open WAL SQLite DB."""
    (data_dir / "saves" / "g1").mkdir(parents=True)
    (data_dir / "saves" / "g1" / "state.json").write_text('{"world_name":"Arkham","round_number":5}', encoding="utf-8")
    (data_dir / "scene-images").mkdir(parents=True)
    (data_dir / "scene-images" / "bg.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    (data_dir / "character_cards.json").write_text('[{"name":"Sherlock"}]', encoding="utf-8")
    (data_dir / "config.json").write_text('{"port":9876}', encoding="utf-8")
    (data_dir / "secrets.json").write_text('{"ai_provider_key_openai":"sk-secret-value"}', encoding="utf-8")
    (data_dir / "server_identity.json").write_text('{"instance_id":"host-A"}', encoding="utf-8")
    (data_dir / "sessions.json").write_text('{"tok":"abc"}', encoding="utf-8")
    (data_dir / "_updater").mkdir(parents=True)
    (data_dir / "_updater" / "temp.bin").write_bytes(b"scratch")
    (data_dir / "models").mkdir(parents=True)
    (data_dir / "models" / "large.onnx").write_bytes(b"huge-model")
    (data_dir / "server_console.log").write_text("log line\n", encoding="utf-8")

    # Open WAL SQLite database to verify hot backup & live restore without file-lock errors on Windows.
    conn = sqlite3.connect(str(data_dir / "memory.db"))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE memories (id INTEGER PRIMARY KEY, content TEXT)")
    conn.execute("INSERT INTO memories (content) VALUES ('Met Professor Armitage')")
    conn.commit()
    return conn


def test_export_excludes_caches_logs_identity_and_secrets_by_default(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    conn = _seed_data_dir(data_dir)
    try:
        svc = FullBackupService(data_dir)
        payload, manifest, filename = svc.export_full_backup(include_secrets=False)
        assert filename.endswith(".dfbackup.zip")
        assert manifest["include_secrets"] is False
        assert manifest["encrypted"] is False

        with zipfile.ZipFile(io.BytesIO(payload), "r") as zf:
            names = set(zf.namelist())

        assert "backup_manifest.json" in names
        assert "data/saves/g1/state.json" in names
        assert "data/memory.db" in names
        assert "data/character_cards.json" in names
        assert "data/scene-images/bg.png" in names

        # Sensitive files, host identity, sessions, caches, logs, and WAL sidecars must NOT be exported.
        assert "data/config.json" not in names
        assert "data/secrets.json" not in names
        assert "data/server_identity.json" not in names
        assert "data/sessions.json" not in names
        assert "data/_updater/temp.bin" not in names
        assert "data/models/large.onnx" not in names
        assert "data/server_console.log" not in names
        assert "data/memory.db-wal" not in names
    finally:
        conn.close()


def test_include_secrets_requires_passphrase_and_roundtrips_encrypted(tmp_path: Path) -> None:
    src_dir = tmp_path / "src_data"
    dst_dir = tmp_path / "dst_data"
    src_conn = _seed_data_dir(src_dir)
    dst_conn = _seed_data_dir(dst_dir)
    try:
        # Mutate destination DB and secrets so we can verify restore behavior clearly.
        dst_conn.execute("DELETE FROM memories")
        dst_conn.execute("INSERT INTO memories (content) VALUES ('Old destination memory')")
        dst_conn.commit()
        (dst_dir / "secrets.json").write_text('{"ai_provider_key_openai":"sk-dest-local"}', encoding="utf-8")
        (dst_dir / "server_identity.json").write_text('{"instance_id":"host-B"}', encoding="utf-8")

        src_svc = FullBackupService(src_dir)
        with pytest.raises(HandoffError) as exc_info:
            src_svc.export_full_backup(include_secrets=True, passphrase="")
        assert exc_info.value.code == "BACKUP_PASSPHRASE_REQUIRED"

        enc_bytes, manifest, filename = src_svc.export_full_backup(
            include_secrets=True,
            passphrase="dice-secret-passphrase",
        )
        assert filename.endswith(".dfbackup.enc")
        assert enc_bytes.startswith(b"DFHE1")
        assert manifest["include_secrets"] is True
        assert manifest["encrypted"] is True

        dst_svc = FullBackupService(dst_dir)
        # Inspect without passphrase politely asks for passphrase.
        probe = dst_svc.inspect_full_backup(enc_bytes)
        assert probe["ok"] is True
        assert probe["needs_passphrase"] is True

        # Wrong passphrase fails closed.
        with pytest.raises(HandoffError):
            dst_svc.inspect_full_backup(enc_bytes, passphrase="wrong-passphrase")

        # Correct passphrase returns full manifest preview.
        preview = dst_svc.inspect_full_backup(enc_bytes, passphrase="dice-secret-passphrase")
        assert preview["needs_passphrase"] is False
        assert preview["backup"]["include_secrets"] is True

        # Restore with restore_secrets=False preserves destination secrets & host identity, while restoring live SQLite DB.
        res = dst_svc.restore_full_backup(
            enc_bytes,
            passphrase="dice-secret-passphrase",
            restore_secrets=False,
        )
        assert res["ok"] is True
        assert res["restored_secrets"] is False
        assert res["restart_required"] is True
        assert res["pre_restore_backup"].startswith("pre_restore_")
        assert (dst_dir / "full_backups" / res["pre_restore_backup"]).is_file()

        assert json.loads((dst_dir / "secrets.json").read_text(encoding="utf-8"))["ai_provider_key_openai"] == "sk-dest-local"
        assert json.loads((dst_dir / "server_identity.json").read_text(encoding="utf-8"))["instance_id"] == "host-B"
        rows = dst_conn.execute("SELECT content FROM memories").fetchall()
        assert rows == [("Met Professor Armitage",)]

        # Restore again with restore_secrets=True updates secrets while still preserving host identity.
        res2 = dst_svc.restore_full_backup(
            enc_bytes,
            passphrase="dice-secret-passphrase",
            restore_secrets=True,
        )
        assert res2["restored_secrets"] is True
        assert json.loads((dst_dir / "secrets.json").read_text(encoding="utf-8"))["ai_provider_key_openai"] == "sk-secret-value"
        assert json.loads((dst_dir / "server_identity.json").read_text(encoding="utf-8"))["instance_id"] == "host-B"
    finally:
        src_conn.close()
        dst_conn.close()


def test_restore_rejects_tampered_checksum_and_path_traversal(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    conn = _seed_data_dir(data_dir)
    try:
        svc = FullBackupService(data_dir)
        payload, _, _ = svc.export_full_backup(include_secrets=False)

        # Tamper one file inside zip without updating manifest sha256.
        tampered = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(payload), "r") as zin, zipfile.ZipFile(tampered, "w") as zout:
            for item in zin.infolist():
                raw = zin.read(item.filename)
                if item.filename == "data/character_cards.json":
                    raw = b'[{"name":"Tampered"}]'
                zout.writestr(item, raw)

        with pytest.raises(HandoffError) as exc1:
            svc.restore_full_backup(tampered.getvalue())
        assert exc1.value.code == "BACKUP_CHECKSUM_MISMATCH"

        # Craft path traversal manifest.
        evil = io.BytesIO()
        with zipfile.ZipFile(evil, "w") as zf:
            zf.writestr(
                "backup_manifest.json",
                json.dumps({
                    "schema_version": 1,
                    "files": [{"path": "../escape.txt", "size": 3, "sha256": "abc"}],
                }),
            )
            zf.writestr("data/../escape.txt", b"bad")

        with pytest.raises(HandoffError) as exc2:
            svc.inspect_full_backup(evil.getvalue())
        assert exc2.value.code == "BACKUP_INVALID_PATH"
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_http_backup_routes_owner_guard_and_roundtrip(tmp_path: Path) -> None:
    data_dir = tmp_path / "http_data"
    conn = _seed_data_dir(data_dir)

    @web.middleware
    async def auth_mw(request: web.Request, handler):
        request[ACCESS_PASSWORD_CONFIGURED_KEY] = True
        request["owner_authenticated"] = request.headers.get("Authorization") == "Bearer owner-tok"
        return await handler(request)

    app = web.Application(middlewares=[auth_mw])
    register_handoff(app, data_dir=data_dir)

    try:
        async with TestClient(TestServer(app)) as client:
            # Unauthorized export rejected with 403.
            denied = await client.post(
                "/api/sync/handoff/backup/export",
                json={"include_secrets": False},
                headers={"X-TRPG-Confirm": "true"},
            )
            assert denied.status == 403

            owner_headers = {"Authorization": "Bearer owner-tok", "X-TRPG-Confirm": "true"}
            exp = await client.post(
                "/api/sync/handoff/backup/export",
                json={"include_secrets": False, "passphrase": "pass-1234"},
                headers=owner_headers,
            )
            assert exp.status == 200
            assert exp.headers["X-Backup-Encrypted"] == "true"
            backup_bytes = await exp.read()

            form = aiohttp.FormData()
            form.add_field("file", backup_bytes, filename="test.dfbackup.enc", content_type="application/octet-stream")
            form.add_field("passphrase", "pass-1234")
            insp = await client.post("/api/sync/handoff/backup/inspect", data=form, headers=owner_headers)
            assert insp.status == 200
            insp_json = await insp.json()
            assert insp_json["ok"] is True
            assert insp_json["needs_passphrase"] is False
            assert insp_json["backup"]["file_count"] >= 4

            form2 = aiohttp.FormData()
            form2.add_field("file", backup_bytes, filename="test.dfbackup.enc", content_type="application/octet-stream")
            form2.add_field("passphrase", "pass-1234")
            form2.add_field("restore_secrets", "false")
            rest = await client.post("/api/sync/handoff/backup/restore", data=form2, headers=owner_headers)
            assert rest.status == 200
            rest_json = await rest.json()
            assert rest_json["ok"] is True
            assert rest_json["restart_required"] is True
    finally:
        conn.close()


def _seed_transactional_fixture(
    data_dir: Path,
    *,
    tag: str,
    include_extra_save: bool = False,
    include_legacy_save: bool = False,
) -> tuple[sqlite3.Connection, sqlite3.Connection]:
    """Seed two saves, config/secrets, and WAL SQLite DBs (`memory.db`, `lorebook.db`)."""
    for slot, round_no in (("web#g1#web_bot", 1 if tag == "old" else 11), ("web#g2#web_bot", 2 if tag == "old" else 22)):
        save_dir = data_dir / "saves" / slot
        save_dir.mkdir(parents=True, exist_ok=True)
        (save_dir / "state.json").write_text(
            json.dumps(
                {
                    "game_key": slot.replace("#", "|"),
                    "world_name": f"World-{slot}-{tag}",
                    "rule_name": "Freeform",
                    "round_number": round_no,
                    "state": "paused",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    if include_extra_save:
        extra_dir = data_dir / "saves" / "web#g3_new#web_bot"
        extra_dir.mkdir(parents=True, exist_ok=True)
        (extra_dir / "state.json").write_text(
            json.dumps(
                {
                    "game_key": "web|g3_new|web_bot",
                    "world_name": f"World-new-{tag}",
                    "rule_name": "Freeform",
                    "round_number": 33,
                    "state": "paused",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    if include_legacy_save:
        legacy_dir = data_dir / "saves" / "web#g_old_only#web_bot"
        legacy_dir.mkdir(parents=True, exist_ok=True)
        (legacy_dir / "state.json").write_text(
            json.dumps(
                {
                    "game_key": "web|g_old_only|web_bot",
                    "world_name": "Legacy-Only-World",
                    "rule_name": "Freeform",
                    "round_number": 7,
                    "state": "paused",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    (data_dir / "config.json").write_text(
        json.dumps({"model": f"model-{tag}", "web_port": 18000 if tag == "old" else 19000}),
        encoding="utf-8",
    )
    (data_dir / "secrets.json").write_text(
        json.dumps({"ai_provider_key_openai": f"sk-{tag}-key"}),
        encoding="utf-8",
    )
    (data_dir / "server_identity.json").write_text(
        json.dumps({"instance_id": f"host-{tag}"}),
        encoding="utf-8",
    )

    mem_conn = sqlite3.connect(str(data_dir / "memory.db"))
    mem_conn.execute("PRAGMA journal_mode=WAL")
    mem_conn.execute("CREATE TABLE IF NOT EXISTS memories (id INTEGER PRIMARY KEY, content TEXT)")
    mem_conn.execute("DELETE FROM memories")
    mem_conn.execute("INSERT INTO memories (content) VALUES (?)", (f"mem-{tag}",))
    mem_conn.commit()

    lore_conn = sqlite3.connect(str(data_dir / "lorebook.db"))
    lore_conn.execute("PRAGMA journal_mode=WAL")
    lore_conn.execute("CREATE TABLE IF NOT EXISTS worlds (id TEXT PRIMARY KEY, name TEXT)")
    lore_conn.execute("DELETE FROM worlds")
    lore_conn.execute("INSERT INTO worlds (id, name) VALUES ('w1', ?)", (f"lore-{tag}",))
    lore_conn.commit()

    return mem_conn, lore_conn


def _assert_no_restore_artifacts(data_dir: Path) -> None:
    for entry in data_dir.rglob("*"):
        name = entry.name
        assert not name.startswith(".tmp-restore-"), f"leftover staging/rollback dir: {entry}"
        assert not name.endswith(".restore.tmp"), f"leftover temp file: {entry}"


@pytest.mark.parametrize("fail_target", ["first_save", "second_save", "sqlite_db"])
def test_restore_failure_rolls_back_all_saves_config_and_sqlite(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fail_target: str,
) -> None:
    """Injecting an error on save 1, save 2, or SQLite must roll back every file and leave no staging."""
    src_dir = tmp_path / "src_tx"
    dst_dir = tmp_path / "dst_tx"
    src_mem, src_lore = _seed_transactional_fixture(src_dir, tag="new", include_extra_save=True)
    dst_mem, dst_lore = _seed_transactional_fixture(dst_dir, tag="old", include_legacy_save=True)
    try:
        src_svc = FullBackupService(src_dir)
        enc_bytes, _, _ = src_svc.export_full_backup(include_secrets=True, passphrase="tx-secret-pass")

        real_replace = os.replace
        real_sqlite_restore = full_backup_mod._sqlite_restore_live
        save_writes_seen: list[str] = []
        sqlite_failed_once = False

        def flaky_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
            dst_path = Path(dst)
            if "saves" in dst_path.parts and dst_path.name == "state.json":
                save_key = dst_path.parent.name
                # Only fail on forward restore writes, not rollback writes.
                if save_key not in save_writes_seen:
                    save_writes_seen.append(save_key)
                    if fail_target == "first_save" and len(save_writes_seen) == 1:
                        raise OSError("injected failure on first save write")
                    if fail_target == "second_save" and len(save_writes_seen) == 2:
                        raise OSError("injected failure on second save write")
            real_replace(src, dst)

        def flaky_sqlite_restore(src_staged: Path, dst_live: Path) -> None:
            nonlocal sqlite_failed_once
            if fail_target == "sqlite_db" and dst_live.name == "memory.db" and not sqlite_failed_once:
                sqlite_failed_once = True
                raise sqlite3.OperationalError("injected failure on SQLite restore")
            real_sqlite_restore(src_staged, dst_live)

        monkeypatch.setattr(full_backup_mod.os, "replace", flaky_replace)
        monkeypatch.setattr(full_backup_mod, "_sqlite_restore_live", flaky_sqlite_restore)

        dst_svc = FullBackupService(dst_dir)
        with pytest.raises((HandoffError, OSError, sqlite3.OperationalError)):
            dst_svc.restore_full_backup(
                enc_bytes,
                passphrase="tx-secret-pass",
                restore_secrets=True,
            )

        # Every pre-existing file (both saves, legacy save, config, secrets, SQLite DBs) must be intact.
        g1 = json.loads((dst_dir / "saves" / "web#g1#web_bot" / "state.json").read_text(encoding="utf-8"))
        g2 = json.loads((dst_dir / "saves" / "web#g2#web_bot" / "state.json").read_text(encoding="utf-8"))
        g_old = json.loads((dst_dir / "saves" / "web#g_old_only#web_bot" / "state.json").read_text(encoding="utf-8"))
        assert g1["world_name"] == "World-web#g1#web_bot-old"
        assert g1["round_number"] == 1
        assert g2["world_name"] == "World-web#g2#web_bot-old"
        assert g2["round_number"] == 2
        assert g_old["world_name"] == "Legacy-Only-World"

        # Newly introduced save from the aborted backup must be cleaned up.
        assert not (dst_dir / "saves" / "web#g3_new#web_bot").exists()

        # Config, secrets, and host identity must remain untouched.
        assert json.loads((dst_dir / "config.json").read_text(encoding="utf-8"))["model"] == "model-old"
        assert json.loads((dst_dir / "secrets.json").read_text(encoding="utf-8"))["ai_provider_key_openai"] == "sk-old-key"
        assert json.loads((dst_dir / "server_identity.json").read_text(encoding="utf-8"))["instance_id"] == "host-old"

        # Both SQLite databases must still hold pre-restore contents.
        assert dst_mem.execute("SELECT content FROM memories").fetchall() == [("mem-old",)]
        assert dst_lore.execute("SELECT name FROM worlds WHERE id='w1'").fetchall() == [("lore-old",)]

        # No staging or temp files left behind.
        _assert_no_restore_artifacts(dst_dir)
    finally:
        src_mem.close()
        src_lore.close()
        dst_mem.close()
        dst_lore.close()


def test_restore_rejects_corrupt_json_in_staging_without_touching_production(tmp_path: Path) -> None:
    data_dir = tmp_path / "corrupt_json_data"
    mem_conn, lore_conn = _seed_transactional_fixture(data_dir, tag="old")
    try:
        svc = FullBackupService(data_dir)
        payload, _, _ = svc.export_full_backup(include_secrets=False)

        # Build a valid-checksum archive whose state.json contains broken JSON.
        bad_bytes = b"{not valid json"
        bad_zip = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(payload), "r") as zin, zipfile.ZipFile(bad_zip, "w") as zout:
            manifest = json.loads(zin.read("backup_manifest.json").decode("utf-8"))
            for item in zin.infolist():
                if item.filename == "backup_manifest.json":
                    continue
                raw = zin.read(item.filename)
                if item.filename == "data/saves/web#g1#web_bot/state.json":
                    raw = bad_bytes
                    for entry in manifest["files"]:
                        if entry["path"] == "saves/web#g1#web_bot/state.json":
                            entry["size"] = len(raw)
                            entry["sha256"] = full_backup_mod.hashlib.sha256(raw).hexdigest()
                zout.writestr(item, raw)
            zout.writestr("backup_manifest.json", json.dumps(manifest))

        with pytest.raises(HandoffError) as exc_info:
            svc.restore_full_backup(bad_zip.getvalue())
        assert exc_info.value.code == "backup_corrupt_json"

        # Production files remain untouched and no pre-restore backup or staging dir was left behind.
        g1 = json.loads((data_dir / "saves" / "web#g1#web_bot" / "state.json").read_text(encoding="utf-8"))
        assert g1["world_name"] == "World-web#g1#web_bot-old"
        assert not (data_dir / "full_backups").exists()
        _assert_no_restore_artifacts(data_dir)
    finally:
        mem_conn.close()
        lore_conn.close()


@pytest.mark.asyncio
async def test_http_restore_refreshes_running_runtime_memory_and_keeps_snapshot(tmp_path: Path) -> None:
    """Successful HTTP restore must refresh in-memory GameRegistry, MemoryStore, LorebookStore, and config."""
    from src.webui.restore_admission import restore_admission_middleware

    src_dir = tmp_path / "runtime_src"
    dst_dir = tmp_path / "runtime_dst"
    (src_dir / "saves").mkdir(parents=True)
    (dst_dir / "saves").mkdir(parents=True)
    rules_dir = tmp_path / "rules"
    rules_dir.mkdir(parents=True)

    # Seed source runtime with real stores and two saved games.
    src_reg = GameRegistry(src_dir / "saves")
    src_g1 = GameInstance(game_key=("web", "g1", "web_bot"), world_name="Restored Arkham", rule_id="freeform_fantasy")
    src_g1.round_number = 9
    src_g1.state = GameState.PAUSED
    src_reg.register(src_g1)
    await src_reg.save(src_g1)

    src_g2 = GameInstance(game_key=("web", "g2", "web_bot"), world_name="Restored Dunwich", rule_id="freeform_fantasy")
    src_g2.round_number = 12
    src_g2.state = GameState.PAUSED
    src_reg.register(src_g2)
    await src_reg.save(src_g2)

    src_mem = MemoryStore(src_dir / "memory.db")
    src_mem.open()
    await src_mem.apply_delta(
        "web|g1|web_bot",
        {"add": [{"entity": "Necronomicon", "relation": "location", "value": "Miskatonic vault"}]},
        round_number=9,
    )
    src_lore = LorebookStore(src_dir / "lorebook.db")
    src_lore.open()
    src_lore.create_world("w_restored", "Restored World")

    (src_dir / "config.json").write_text(json.dumps({"model": "restored-model", "web_port": 18080}), encoding="utf-8")
    (src_dir / "secrets.json").write_text(json.dumps({"ai_provider_key_p1": "sk-restored-123"}), encoding="utf-8")

    # Seed destination running runtime with OLD in-memory state.
    dst_reg = GameRegistry(dst_dir / "saves")
    dst_g1 = GameInstance(game_key=("web", "g1", "web_bot"), world_name="Stale Arkham", rule_id="freeform_fantasy")
    dst_g1.round_number = 1
    dst_g1.state = GameState.PAUSED
    dst_reg.register(dst_g1)
    await dst_reg.save(dst_g1)

    dst_old_only = GameInstance(game_key=("web", "g_stale", "web_bot"), world_name="Stale Ghost", rule_id="freeform_fantasy")
    dst_old_only.round_number = 3
    dst_old_only.state = GameState.PAUSED
    dst_reg.register(dst_old_only)
    await dst_reg.save(dst_old_only)

    dst_mem = MemoryStore(dst_dir / "memory.db")
    dst_mem.open()
    await dst_mem.apply_delta(
        "web|g1|web_bot",
        {"add": [{"entity": "OldClue", "relation": "status", "value": "stale"}]},
        round_number=1,
    )
    dst_lore = LorebookStore(dst_dir / "lorebook.db")
    dst_lore.open()
    dst_lore.create_world("w_stale", "Stale World")

    (dst_dir / "config.json").write_text(json.dumps({"model": "stale-model", "web_port": 18000}), encoding="utf-8")
    (dst_dir / "secrets.json").write_text(json.dumps({"ai_provider_key_p1": "sk-stale-000"}), encoding="utf-8")
    config_state: dict[str, object] = {"model": "stale-model", "ai_provider_key_p1": "sk-stale-000"}

    api = WebAPI(
        registry=dst_reg,
        lorebook=dst_lore,
        memory=dst_mem,
        rules_dir=rules_dir,
        config_state=config_state,
    )

    try:
        enc_bytes, _, _ = FullBackupService(src_dir).export_full_backup(
            include_secrets=True,
            passphrase="runtime-refresh-pass",
        )

        @web.middleware
        async def auth_mw(request: web.Request, handler):
            request[ACCESS_PASSWORD_CONFIGURED_KEY] = True
            request["owner_authenticated"] = True
            return await handler(request)

        app = web.Application(middlewares=[auth_mw, restore_admission_middleware])
        app["api"] = api
        app["config_state"] = config_state
        register_handoff(app, data_dir=dst_dir)

        async with TestClient(TestServer(app)) as client:
            form = aiohttp.FormData()
            form.add_field("file", enc_bytes, filename="full.dfbackup.enc", content_type="application/octet-stream")
            form.add_field("passphrase", "runtime-refresh-pass")
            form.add_field("restore_secrets", "true")
            resp = await client.post(
                "/api/sync/handoff/backup/restore",
                data=form,
                headers={"X-TRPG-Confirm": "true"},
            )
            assert resp.status == 200
            body = await resp.json()
            assert body["ok"] is True
            assert body["pre_restore_backup"].startswith("pre_restore_")
            assert (dst_dir / "full_backups" / body["pre_restore_backup"]).is_file()

        # In-memory GameRegistry must now hold the restored games and drop the stale one.
        g1_live = dst_reg.get(("web", "g1", "web_bot"))
        g2_live = dst_reg.get(("web", "g2", "web_bot"))
        assert g1_live is not None and g1_live.world_name == "Restored Arkham" and g1_live.round_number == 9
        assert g2_live is not None and g2_live.world_name == "Restored Dunwich" and g2_live.round_number == 12
        assert dst_reg.get(("web", "g_stale", "web_bot")) is None

        # MemoryStore and LorebookStore must reflect restored data without restart.
        restored_mems = dst_mem.export_game_entries("web|g1|web_bot")
        assert [m["entity"] for m in restored_mems] == ["Necronomicon"]
        assert dst_lore.get_world("w_restored") is not None
        assert dst_lore.get_world("w_stale") is None

        # Runtime config_state must be reloaded from restored config/secrets.
        assert config_state.get("model") == "restored-model"
        assert config_state.get("ai_provider_key_p1") == "sk-restored-123"
        _assert_no_restore_artifacts(dst_dir)
    finally:
        src_mem.close()
        src_lore.close()
        dst_mem.close()
        dst_lore.close()


@pytest.mark.asyncio
async def test_concurrent_restore_and_business_writes_blocked_with_409(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """While a full restore is active, concurrent restore and write requests get HTTP 409 restore_in_progress."""
    from src.webui.restore_admission import restore_admission_middleware

    data_dir = tmp_path / "lock_data"
    mem_conn, lore_conn = _seed_transactional_fixture(data_dir, tag="old")
    try:
        backup_bytes, _, _ = FullBackupService(data_dir).export_full_backup(include_secrets=False)

        entered_restore = threading.Event()
        allow_finish = threading.Event()
        real_replace = full_backup_mod.os.replace
        blocked_once = False

        def slow_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
            nonlocal blocked_once
            if not blocked_once and Path(dst).name == "state.json":
                blocked_once = True
                entered_restore.set()
                assert allow_finish.wait(timeout=10.0), "timed out waiting for concurrent test assertions"
            real_replace(src, dst)

        monkeypatch.setattr(full_backup_mod.os, "replace", slow_replace)

        @web.middleware
        async def auth_mw(request: web.Request, handler):
            request[ACCESS_PASSWORD_CONFIGURED_KEY] = True
            request["owner_authenticated"] = True
            return await handler(request)

        write_called = 0

        async def business_write(request: web.Request) -> web.Response:
            nonlocal write_called
            write_called += 1
            return web.json_response({"ok": True})

        async def health_read(request: web.Request) -> web.Response:
            return web.json_response({"ok": True})

        app = web.Application(middlewares=[auth_mw, restore_admission_middleware])
        app.router.add_post("/api/test-write", business_write)
        app.router.add_get("/api/test-read", health_read)
        register_handoff(app, data_dir=data_dir)

        async with TestClient(TestServer(app)) as client:
            headers = {"X-TRPG-Confirm": "true"}

            def _make_form() -> aiohttp.FormData:
                form = aiohttp.FormData()
                form.add_field("file", backup_bytes, filename="b.dfbackup.zip", content_type="application/zip")
                form.add_field("restore_secrets", "false")
                return form

            first_task = asyncio.create_task(
                client.post("/api/sync/handoff/backup/restore", data=_make_form(), headers=headers)
            )
            await asyncio.to_thread(entered_restore.wait, 5.0)
            assert entered_restore.is_set()

            # 1. Second concurrent restore request must be rejected with 409 restore_in_progress.
            second_resp = await client.post(
                "/api/sync/handoff/backup/restore",
                data=_make_form(),
                headers=headers,
            )
            assert second_resp.status == 409
            second_body = await second_resp.json()
            assert second_body["ok"] is False
            assert second_body["error_code"] == "restore_in_progress"

            # 2. Direct service-level re-entry from another instance must also fail with 409 restore_in_progress.
            with pytest.raises(HandoffError) as svc_err:
                FullBackupService(data_dir).restore_full_backup(backup_bytes)
            assert svc_err.value.code == "restore_in_progress"
            assert svc_err.value.status == 409

            # 3. Business writes must be rejected while restore holds the lock.
            write_resp = await client.post("/api/test-write", json={"x": 1}, headers=headers)
            assert write_resp.status == 409
            write_body = await write_resp.json()
            assert write_body["ok"] is False
            assert write_body["error_code"] == "restore_in_progress"
            assert write_called == 0

            # 4. Read-only GET requests remain allowed.
            read_resp = await client.get("/api/test-read")
            assert read_resp.status == 200

            # Release first restore and verify completion + lock release.
            allow_finish.set()
            first_resp = await first_task
            assert first_resp.status == 200

            # Subsequent business write must succeed once restore finishes.
            after_resp = await client.post("/api/test-write", json={"x": 2}, headers=headers)
            assert after_resp.status == 200
            assert write_called == 1
    finally:
        allow_finish.set()
        mem_conn.close()
        lore_conn.close()


@pytest.mark.asyncio
async def test_cancelled_restore_request_keeps_guard_until_runtime_refresh(tmp_path, monkeypatch):
    import asyncio
    from threading import Event
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.webui.restore_admission import is_restore_in_progress
    from src.webui.routes import handoff

    started, proceed, finished = Event(), Event(), Event()

    def restore(*args, **kwargs):
        started.set()
        try:
            assert proceed.wait(5)
            return {"ok": True}
        finally:
            finished.set()

    refresh = AsyncMock()
    request = SimpleNamespace(app={handoff.HANDOFF_DATA_DIR_KEY: tmp_path,
                                   "api": SimpleNamespace(refresh_after_restore=refresh)})
    monkeypatch.setattr(handoff, "_owner_denied", lambda _: None)
    monkeypatch.setattr(handoff, "_require_confirmed_request", lambda _: None)
    monkeypatch.setattr(handoff, "_read_backup_multipart", AsyncMock(return_value=(b"", "", False)))
    monkeypatch.setattr(handoff.FullBackupService, "restore_full_backup", restore)
    task = asyncio.create_task(handoff.api_handoff_backup_restore(request))
    try:
        assert await asyncio.to_thread(started.wait, 5)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        assert is_restore_in_progress(tmp_path)
        refresh.assert_not_awaited()
    finally:
        proceed.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await asyncio.to_thread(finished.wait, 5)
    assert not is_restore_in_progress(tmp_path)
    refresh.assert_awaited_once()


def test_export_and_restore_exclude_launcher_host_tokens_and_os_metadata(tmp_path: Path) -> None:
    """Windows desktop `_launcher` WebView2 files, host tokens, and Thumbs.db must never break backup or be wiped."""
    src_dir = tmp_path / "src_launcher"
    dst_dir = tmp_path / "dst_launcher"
    src_conn = _seed_data_dir(src_dir)
    dst_conn = _seed_data_dir(dst_dir)
    try:
        for base, marker in ((src_dir, "src"), (dst_dir, "dst")):
            wv = base / "_launcher" / "webview2-profile" / "EBWebView" / "Default"
            wv.mkdir(parents=True, exist_ok=True)
            (wv / "LOCK").write_bytes(b"locked-by-webview2")
            (wv / "cache.db").write_bytes(b"not-a-sqlite-header")
            (base / "_launcher" / "instance.json").write_text(f'{{"key":"{marker}-key"}}', encoding="utf-8")
            (base / "access_token.txt").write_text(f"{marker}-token", encoding="utf-8")
            (base / ".android_local_owner_token").write_text(f"{marker}-android-token", encoding="utf-8")
            (base / "scene-images" / "Thumbs.db").write_bytes(b"\xd0\xcf\x11\xe0non-sqlite-ole2")
            (base / "scene-images" / ".DS_Store").write_bytes(b"mac-meta")

        payload, _, _ = FullBackupService(src_dir).export_full_backup(include_secrets=False)
        with zipfile.ZipFile(io.BytesIO(payload), "r") as zf:
            names = set(zf.namelist())

        assert not any(n.startswith("data/_launcher/") for n in names)
        assert "data/access_token.txt" not in names
        assert "data/.android_local_owner_token" not in names
        assert "data/scene-images/Thumbs.db" not in names
        assert "data/scene-images/.DS_Store" not in names

        # Restoring onto destination must preserve destination's own _launcher directory and local host tokens.
        res = FullBackupService(dst_dir).restore_full_backup(payload, restore_secrets=False)
        assert res["ok"] is True
        assert (dst_dir / "_launcher" / "instance.json").read_text(encoding="utf-8") == '{"key":"dst-key"}'
        assert (dst_dir / "_launcher" / "webview2-profile" / "EBWebView" / "Default" / "LOCK").is_file()
        assert (dst_dir / "access_token.txt").read_text(encoding="utf-8") == "dst-token"
        assert (dst_dir / ".android_local_owner_token").read_text(encoding="utf-8") == "dst-android-token"
    finally:
        src_conn.close()
        dst_conn.close()


def test_export_handles_non_sqlite_db_and_hash_in_sqlite_path(tmp_path: Path) -> None:
    """Non-SQLite `.db` files and SQLite paths containing `#` must export and restore cleanly."""
    src_dir = tmp_path / "src_db_edge"
    dst_dir = tmp_path / "dst_db_edge"
    src_conn = _seed_data_dir(src_dir)
    dst_conn = _seed_data_dir(dst_dir)
    special_conn = None
    try:
        (src_dir / "plugins" / "custom").mkdir(parents=True, exist_ok=True)
        (src_dir / "plugins" / "custom" / "index.db").write_bytes(b"custom-binary-index-v1")

        special_dir = src_dir / "saves" / "web#slot#1"
        special_dir.mkdir(parents=True, exist_ok=True)
        special_conn = sqlite3.connect(str(special_dir / "extra.db"))
        special_conn.execute("CREATE TABLE notes (k TEXT PRIMARY KEY)")
        special_conn.execute("INSERT INTO notes (k) VALUES ('ok')")
        special_conn.commit()

        payload, _, _ = FullBackupService(src_dir).export_full_backup(include_secrets=False)
        res = FullBackupService(dst_dir).restore_full_backup(payload, restore_secrets=False)
        assert res["ok"] is True
        assert (dst_dir / "plugins" / "custom" / "index.db").read_bytes() == b"custom-binary-index-v1"
        check_conn = sqlite3.connect(str(dst_dir / "saves" / "web#slot#1" / "extra.db"))
        try:
            assert check_conn.execute("SELECT k FROM notes").fetchall() == [("ok",)]
        finally:
            check_conn.close()
    finally:
        if special_conn is not None:
            special_conn.close()
        src_conn.close()
        dst_conn.close()


@pytest.mark.asyncio
async def test_qr_share_backup_succeeds_with_launcher_dir_and_wraps_io_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """QR backup offer ignores `_launcher` (even unreadable files) and surfaces read failures as HandoffError JSON."""
    from src.webui import handoff_qr

    data_dir = tmp_path / "qr_backup_data"
    conn = _seed_data_dir(data_dir)
    (data_dir / "_launcher" / "webview2-profile").mkdir(parents=True, exist_ok=True)
    locked = data_dir / "_launcher" / "webview2-profile" / "LOCK"
    locked.write_bytes(b"x")

    @web.middleware
    async def auth_mw(request: web.Request, handler):
        request[ACCESS_PASSWORD_CONFIGURED_KEY] = True
        request["owner_authenticated"] = True
        return await handler(request)

    app = web.Application(middlewares=[auth_mw])
    register_handoff(app, data_dir=data_dir)

    monkeypatch.delenv("TRPG_HANDOFF_LAN_URL", raising=False)
    monkeypatch.setattr(handoff_qr, "lan_addresses", lambda: ["192.168.1.2"])

    async def fake_share(
        self, kind: str, payload: bytes, selected: str = "", *, http_endpoint=None, addresses=None,
    ) -> dict:
        assert addresses == ["192.168.1.2"]
        assert selected == addresses[0]
        return {
            "id": "offer-1",
            "code": f"DFQR1:{kind}:192.168.1.2:40000:{'a' * 32}:{'b' * 43}",
            "host": "192.168.1.2",
            "addresses": ["192.168.1.2"],
            "ttl": 300,
            "size": len(payload),
        }

    monkeypatch.setattr(handoff_qr.QrTransfer, "share", fake_share)

    try:
        async with TestClient(TestServer(app)) as client:
            headers = {"X-TRPG-Confirm": "true"}
            ok_resp = await client.post(
                "/api/sync/handoff/qr/share",
                json={"kind": "backup", "include_secrets": False},
                headers=headers,
            )
            assert ok_resp.status == 200
            ok_body = await ok_resp.json()
            assert ok_body["code"].startswith("DFQR1:backup:")

            def deny_sha256(_path: Path) -> str:
                raise PermissionError("file locked by another process")

            monkeypatch.setattr(full_backup_mod, "_sha256_file", deny_sha256)
            err_resp = await client.post(
                "/api/sync/handoff/qr/share",
                json={"kind": "backup", "include_secrets": False},
                headers=headers,
            )
            assert err_resp.status == 500
            err_body = await err_resp.json()
            assert err_body["ok"] is False
            assert err_body["error_code"] == "BACKUP_EXPORT_FAILED"
    finally:
        conn.close()

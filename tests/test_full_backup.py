"""Tests for full-instance backup & restore (`FullBackupService` and `/api/sync/handoff/backup/*`)."""

from __future__ import annotations

import io
import json
from pathlib import Path
import sqlite3
import zipfile

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.webui.routes.handoff import register_handoff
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

"""Full-instance backup & restore service for DiceFrame (`data/`).

Provides a single portable backup format across Windows, Docker/Linux, and Android:
- Hot-backups SQLite databases (`memory.db`, `lorebook.db`, etc.) via `sqlite3.Connection.backup()`
  so WAL-mode databases are captured cleanly without shutting down the server.
- Excludes ephemeral caches, updater scratch, logs, login sessions, and per-host identity files.
- Keeps sensitive credentials (`config.json`, `secrets.json`, `handoff_secrets.json`) opt-in and
  enforces end-to-end encryption (`DFHE1` PBKDF2-HMAC-SHA256 + AES-256-GCM) whenever secrets are included.
- Verifies archive paths, total uncompressed bounds, and per-file SHA-256 before writing anything,
  automatically writes a local pre-restore rollback snapshot, and restores SQLite databases safely
  via `sqlite3.Connection.backup()` to avoid Windows file-lock errors.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import Any
import zipfile

from src.version import __version__
from src.webui.services.handoff_sync import (
    HandoffError,
    decrypt_handoff_payload,
    encrypt_handoff_payload,
)


BACKUP_SCHEMA_VERSION = 1
MAX_FULL_BACKUP_BYTES = 256 * 1024 * 1024  # 256 MiB
MAX_FULL_BACKUP_FILES = 20_000
MAX_PRE_RESTORE_BACKUPS = 3
_DFHE1_MAGIC = b"DFHE1"
_MANIFEST_NAME = "backup_manifest.json"
_PAYLOAD_PREFIX = "data/"

#: Top-level files that contain API keys, passwords, or host credentials.
SENSITIVE_TOP_LEVEL_FILES = frozenset({
    "config.json",
    "secrets.json",
    "handoff_secrets.json",
})

#: Top-level directories that are always ephemeral, host-specific, or re-downloadable caches.
EXCLUDED_TOP_LEVEL_DIRS = frozenset({
    "_updater",
    "_marketplace",
    "_package_plugin_validation",
    "content-cache",
    "tts-cache",
    "models",
    "ui_bundles",
    "certs",
    "logs",
    "handoff_backups",
    "full_backups",
    "__pycache__",
})

#: Top-level directories matched by prefix (temporary install scratch directories).
EXCLUDED_TOP_LEVEL_DIR_PREFIXES = (
    "plugin-install-",
    ".tmp-",
)

#: Top-level files that must never cross hosts or be backed up.
EXCLUDED_TOP_LEVEL_FILES = frozenset({
    "server_identity.json",
    "sessions.json",
    "server_console.log",
})

#: File suffixes that are transient SQLite sidecars, logs, or temporary files.
EXCLUDED_FILE_SUFFIXES = (
    ".db-wal",
    ".db-shm",
    ".db-journal",
    ".log",
    ".tmp",
    ".lock",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _sqlite_hot_copy(src: Path, dst: Path) -> None:
    """Copy a live SQLite database atomically using SQLite's online backup API."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=30.0)
    try:
        dst_conn = sqlite3.connect(str(dst), timeout=30.0)
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
    finally:
        src_conn.close()


def _sqlite_verify_integrity(db_path: Path) -> None:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=15.0)
    try:
        row = conn.execute("PRAGMA quick_check").fetchone()
        if not row or str(row[0]).lower() != "ok":
            raise HandoffError("BACKUP_CORRUPT_DB", f"SQLite integrity check failed for {db_path.name}", status=400)
    except sqlite3.DatabaseError as exc:
        raise HandoffError("BACKUP_CORRUPT_DB", f"Invalid SQLite database {db_path.name}: {exc}", status=400) from exc
    finally:
        conn.close()


def _sqlite_restore_live(src_staged: Path, dst_live: Path) -> None:
    """Restore a staged SQLite DB into a possibly open destination DB without file-lock failures."""
    dst_live.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(f"file:{src_staged}?mode=ro", uri=True, timeout=30.0)
    try:
        dst_conn = sqlite3.connect(str(dst_live), timeout=30.0)
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
    finally:
        src_conn.close()


def _normalize_rel_path(rel_posix: str) -> str:
    clean = rel_posix.replace("\\", "/").strip("/")
    parts = [p for p in clean.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        raise HandoffError("BACKUP_INVALID_PATH", f"Unsafe path in backup archive: {rel_posix}", status=400)
    if ":" in parts[0]:
        raise HandoffError("BACKUP_INVALID_PATH", f"Absolute/drive path not allowed: {rel_posix}", status=400)
    return "/".join(parts)


def _is_excluded_rel_path(rel_posix: str) -> bool:
    parts = rel_posix.split("/")
    top = parts[0]
    if top in EXCLUDED_TOP_LEVEL_DIRS or any(top.startswith(pfx) for pfx in EXCLUDED_TOP_LEVEL_DIR_PREFIXES):
        return True
    if len(parts) == 1 and top in EXCLUDED_TOP_LEVEL_FILES:
        return True
    lower = rel_posix.lower()
    if any(lower.endswith(sfx) for sfx in EXCLUDED_FILE_SUFFIXES):
        return True
    if any(p.startswith(".server_identity") for p in parts):
        return True
    return False


def _is_sensitive_rel_path(rel_posix: str) -> bool:
    return "/" not in rel_posix and rel_posix in SENSITIVE_TOP_LEVEL_FILES


def _classify_category(rel_posix: str) -> str:
    if _is_sensitive_rel_path(rel_posix):
        return "config_and_secrets"
    top = rel_posix.split("/", 1)[0]
    if top == "saves":
        return "saves"
    if rel_posix.lower().endswith(".db"):
        return "databases"
    if top in ("plugins", "plugin-packages"):
        return "plugins"
    if top in ("scene-images", "avatars", "generated-images", "custom-assets"):
        return "media"
    return "other"


class FullBackupService:
    """Create, inspect, and atomically restore portable full-instance DiceFrame snapshots."""

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = Path(data_dir)
        self._backups_dir = self._data_dir / "full_backups"

    def _collect_source_files(self, *, include_secrets: bool) -> list[tuple[str, Path]]:
        if not self._data_dir.is_dir():
            return []
        collected: list[tuple[str, Path]] = []
        for root, dirs, files in os.walk(self._data_dir):
            root_path = Path(root)
            rel_root = root_path.relative_to(self._data_dir)
            # Prune excluded top-level directories early to avoid walking huge model/cache trees.
            if rel_root == Path("."):
                dirs[:] = sorted(
                    d
                    for d in dirs
                    if d not in EXCLUDED_TOP_LEVEL_DIRS
                    and not any(d.startswith(pfx) for pfx in EXCLUDED_TOP_LEVEL_DIR_PREFIXES)
                )
            else:
                dirs.sort()
            for fname in sorted(files):
                fpath = root_path / fname
                if fpath.is_symlink() or not fpath.is_file():
                    continue
                rel_posix = fpath.relative_to(self._data_dir).as_posix()
                if _is_excluded_rel_path(rel_posix):
                    continue
                if _is_sensitive_rel_path(rel_posix) and not include_secrets:
                    continue
                collected.append((rel_posix, fpath))
        return collected

    def _build_backup_zip(self, *, include_secrets: bool, encrypted_flag: bool) -> tuple[bytes, dict[str, Any]]:
        sources = self._collect_source_files(include_secrets=include_secrets)
        if len(sources) > MAX_FULL_BACKUP_FILES:
            raise HandoffError("BACKUP_TOO_MANY_FILES", "Data directory exceeds backup file count limit", status=413)

        categories: dict[str, int] = {
            "saves": 0,
            "databases": 0,
            "plugins": 0,
            "media": 0,
            "config_and_secrets": 0,
            "other": 0,
        }
        manifest_files: list[dict[str, Any]] = []
        total_bytes = 0

        buf = io.BytesIO()
        with tempfile.TemporaryDirectory(prefix="df_backup_stage_") as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for rel_posix, src_path in sources:
                    if rel_posix.lower().endswith(".db"):
                        staged_db = tmp_dir / rel_posix
                        _sqlite_hot_copy(src_path, staged_db)
                        read_path = staged_db
                    else:
                        read_path = src_path

                    size = read_path.stat().st_size
                    total_bytes += size
                    if total_bytes > MAX_FULL_BACKUP_BYTES:
                        raise HandoffError("BACKUP_TOO_LARGE", "Full backup exceeds 256 MB size limit", status=413)

                    digest = _sha256_file(read_path)
                    zf.write(read_path, arcname=f"{_PAYLOAD_PREFIX}{rel_posix}")
                    manifest_files.append({"path": rel_posix, "size": size, "sha256": digest})
                    categories[_classify_category(rel_posix)] += 1

                manifest: dict[str, Any] = {
                    "schema_version": BACKUP_SCHEMA_VERSION,
                    "app_version": __version__,
                    "created_at": _utc_now_iso(),
                    "include_secrets": include_secrets,
                    "encrypted": encrypted_flag,
                    "file_count": len(manifest_files),
                    "total_bytes": total_bytes,
                    "categories": categories,
                    "files": manifest_files,
                }
                zf.writestr(_MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2))

        return buf.getvalue(), manifest

    def export_full_backup(
        self,
        *,
        include_secrets: bool = False,
        passphrase: str = "",
    ) -> tuple[bytes, dict[str, Any], str]:
        """Build a portable full-instance backup (.dfbackup.zip or encrypted .dfbackup.enc)."""
        clean_passphrase = str(passphrase or "")
        if include_secrets and len(clean_passphrase) < 4:
            raise HandoffError(
                "BACKUP_PASSPHRASE_REQUIRED",
                "Including AI config and secrets requires an encryption passphrase (at least 4 characters)",
                status=400,
            )

        encrypted = bool(clean_passphrase)
        raw_zip, manifest = self._build_backup_zip(include_secrets=include_secrets, encrypted_flag=encrypted)
        payload = encrypt_handoff_payload(raw_zip, clean_passphrase) if encrypted else raw_zip
        ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        ext = "dfbackup.enc" if encrypted else "dfbackup.zip"
        filename = f"DiceFrame-backup-{ts}.{ext}"
        return payload, manifest, filename

    def _unpack_and_validate(
        self,
        raw_bytes: bytes,
        *,
        passphrase: str = "",
    ) -> tuple[dict[str, Any], bytes] | tuple[None, None]:
        """Decrypt (if needed) and strictly validate manifest + SHA-256 of every member."""
        if not raw_bytes:
            raise HandoffError("BACKUP_EMPTY", "Backup file is empty", status=400)
        if len(raw_bytes) > MAX_FULL_BACKUP_BYTES:
            raise HandoffError("BACKUP_TOO_LARGE", "Uploaded backup exceeds 256 MB limit", status=413)

        is_encrypted = raw_bytes.startswith(_DFHE1_MAGIC)
        if is_encrypted and not passphrase:
            return None, None

        try:
            zip_bytes = decrypt_handoff_payload(raw_bytes, passphrase) if is_encrypted else raw_bytes
        except HandoffError:
            raise
        except Exception as exc:
            raise HandoffError("BACKUP_DECRYPT_FAILED", "Incorrect passphrase or corrupted encrypted backup", status=400) from exc

        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes), "r")
        except zipfile.BadZipFile as exc:
            raise HandoffError("BACKUP_INVALID_ARCHIVE", "File is not a valid DiceFrame backup archive", status=400) from exc

        with zf:
            if _MANIFEST_NAME not in zf.namelist():
                raise HandoffError("BACKUP_MANIFEST_MISSING", "Archive is missing backup_manifest.json", status=400)
            try:
                manifest = json.loads(zf.read(_MANIFEST_NAME).decode("utf-8"))
            except Exception as exc:
                raise HandoffError("BACKUP_MANIFEST_INVALID", "Invalid backup_manifest.json", status=400) from exc
            if not isinstance(manifest, dict) or int(manifest.get("schema_version") or 0) != BACKUP_SCHEMA_VERSION:
                raise HandoffError("BACKUP_SCHEMA_UNSUPPORTED", "Unsupported backup schema version", status=400)

            declared_files = manifest.get("files")
            if not isinstance(declared_files, list) or len(declared_files) > MAX_FULL_BACKUP_FILES:
                raise HandoffError("BACKUP_MANIFEST_INVALID", "Invalid file list in backup manifest", status=400)

            expected_map: dict[str, str] = {}
            for entry in declared_files:
                if not isinstance(entry, dict) or not entry.get("path") or not entry.get("sha256"):
                    raise HandoffError("BACKUP_MANIFEST_INVALID", "Malformed file entry in backup manifest", status=400)
                rel = _normalize_rel_path(str(entry["path"]))
                if _is_excluded_rel_path(rel):
                    raise HandoffError("BACKUP_FORBIDDEN_PATH", f"Backup contains disallowed path: {rel}", status=400)
                expected_map[rel] = str(entry["sha256"])

            total_uncompressed = 0
            seen: set[str] = set()
            for info in zf.infolist():
                if info.is_dir():
                    continue
                if info.filename == _MANIFEST_NAME:
                    continue
                # Reject symlinks stored inside zip external_attr (Unix mode 0120000).
                if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                    raise HandoffError("BACKUP_SYMLINK_FORBIDDEN", "Symlinks are not allowed in backup archives", status=400)
                if not info.filename.startswith(_PAYLOAD_PREFIX):
                    raise HandoffError("BACKUP_INVALID_PATH", f"Unexpected archive entry: {info.filename}", status=400)
                rel = _normalize_rel_path(info.filename[len(_PAYLOAD_PREFIX) :])
                if rel not in expected_map:
                    raise HandoffError("BACKUP_UNDECLARED_FILE", f"Undeclared file in archive: {rel}", status=400)
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_FULL_BACKUP_BYTES:
                    raise HandoffError("BACKUP_TOO_LARGE", "Uncompressed backup exceeds 256 MB limit", status=413)
                data = zf.read(info.filename)
                if hashlib.sha256(data).hexdigest() != expected_map[rel]:
                    raise HandoffError("BACKUP_CHECKSUM_MISMATCH", f"Checksum mismatch for {rel}", status=400)
                seen.add(rel)

            if seen != set(expected_map.keys()):
                raise HandoffError("BACKUP_INCOMPLETE", "Backup archive is missing files declared in manifest", status=400)

        manifest_summary = {
            "schema_version": manifest["schema_version"],
            "app_version": str(manifest.get("app_version") or ""),
            "created_at": str(manifest.get("created_at") or ""),
            "include_secrets": bool(manifest.get("include_secrets", False)),
            "encrypted": is_encrypted,
            "file_count": len(expected_map),
            "total_bytes": total_uncompressed,
            "categories": manifest.get("categories") or {},
        }
        return manifest_summary, zip_bytes

    def inspect_full_backup(self, raw_bytes: bytes, *, passphrase: str = "") -> dict[str, Any]:
        """Validate a backup archive without modifying local disk and return its summary."""
        summary, _ = self._unpack_and_validate(raw_bytes, passphrase=passphrase)
        if summary is None:
            return {
                "ok": True,
                "encrypted": True,
                "needs_passphrase": True,
            }
        return {
            "ok": True,
            "needs_passphrase": False,
            "backup": summary,
        }

    def _write_pre_restore_snapshot(self) -> str:
        if not self._data_dir.is_dir():
            return ""
        raw_zip, _ = self._build_backup_zip(include_secrets=True, encrypted_flag=False)
        self._backups_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_path = self._backups_dir / f"pre_restore_{ts}.dfbackup.zip"
        out_path.write_bytes(raw_zip)
        try:
            os.chmod(out_path, 0o600)
        except OSError:
            pass
        existing = sorted(self._backups_dir.glob("pre_restore_*.dfbackup.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
        for stale in existing[MAX_PRE_RESTORE_BACKUPS:]:
            stale.unlink(missing_ok=True)
        return out_path.name

    def restore_full_backup(
        self,
        raw_bytes: bytes,
        *,
        passphrase: str = "",
        restore_secrets: bool = False,
    ) -> dict[str, Any]:
        """Restore a validated backup archive into `data_dir` with automatic pre-restore rollback snapshot."""
        summary, zip_bytes = self._unpack_and_validate(raw_bytes, passphrase=passphrase)
        if summary is None or zip_bytes is None:
            raise HandoffError("BACKUP_PASSPHRASE_REQUIRED", "Encrypted backup requires passphrase", status=400)

        with tempfile.TemporaryDirectory(prefix="df_restore_stage_") as stage_dir_str:
            stage_dir = Path(stage_dir_str)
            staged_files: list[tuple[str, Path]] = []
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                for info in zf.infolist():
                    if info.is_dir() or info.filename == _MANIFEST_NAME:
                        continue
                    rel = _normalize_rel_path(info.filename[len(_PAYLOAD_PREFIX) :])
                    if _is_sensitive_rel_path(rel) and not restore_secrets:
                        continue
                    target = stage_dir / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(zf.read(info.filename))
                    if rel.lower().endswith(".db"):
                        _sqlite_verify_integrity(target)
                    staged_files.append((rel, target))

            pre_backup_name = self._write_pre_restore_snapshot()

            restored_count = 0
            restored_secrets = False
            for rel, staged_path in staged_files:
                dst = self._data_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if rel.lower().endswith(".db"):
                    _sqlite_restore_live(staged_path, dst)
                else:
                    tmp_dst = dst.with_name(f".{dst.name}.restore.tmp")
                    tmp_dst.write_bytes(staged_path.read_bytes())
                    os.replace(tmp_dst, dst)
                if _is_sensitive_rel_path(rel):
                    restored_secrets = True
                restored_count += 1

        return {
            "ok": True,
            "restored_files": restored_count,
            "restored_secrets": restored_secrets,
            "pre_restore_backup": pre_backup_name,
            "restart_required": True,
            "backup": summary,
        }

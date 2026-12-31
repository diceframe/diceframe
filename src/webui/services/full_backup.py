"""Full-instance backup & restore service for DiceFrame (`data/`).

Provides a single portable backup format across Windows, Docker/Linux, and Android:
- Hot-backups SQLite databases (`memory.db`, `lorebook.db`, etc.) via `sqlite3.Connection.backup()`
  so WAL-mode databases are captured cleanly without shutting down the server.
- Excludes ephemeral caches, updater scratch, logs, login sessions, and per-host identity files.
- Keeps sensitive credentials (`config.json`, `secrets.json`, `handoff_secrets.json`) opt-in and
  enforces end-to-end encryption (`DFHE1` PBKDF2-HMAC-SHA256 + AES-256-GCM) whenever secrets are included.
- Restores inside a single transactional boundary under a per-data-dir restore lock:
  1. Decrypts, validates paths/SHA-256/JSON/SQLite integrity into an isolated staging directory
     before touching any production files.
  2. Writes a local pre-restore rollback snapshot (`full_backups/pre_restore_*.dfbackup.zip`).
  3. Snapshots every existing file that will be overwritten or removed (including SQLite + WAL state).
  4. Applies replacements and removes obsolete non-excluded files; on any exception during write or
     replacement, rolls back every touched file, removes newly created files, and cleans up staging.
"""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
from typing import Any, Literal
import zipfile

from src.version import __version__
from src.webui.handoff_common import (
    DFHE1_MAGIC as _DFHE1_MAGIC,
    HandoffError,
    decrypt_handoff_payload,
    encrypt_handoff_payload,
    utc_now_iso as _utc_now_iso,
)
from src.webui.restore_admission import acquire_restore_guard


logger = logging.getLogger("trpg.full_backup")

BACKUP_SCHEMA_VERSION = 1
MAX_FULL_BACKUP_BYTES = 256 * 1024 * 1024  # 256 MiB
MAX_FULL_BACKUP_FILES = 20_000
MAX_PRE_RESTORE_BACKUPS = 3
_MANIFEST_NAME = "backup_manifest.json"
_PAYLOAD_PREFIX = "data/"
_SQLITE_SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")
_SQLITE_HEADER_MAGIC = b"SQLite format 3\x00"

#: Top-level files that contain API keys, passwords, or host credentials.
SENSITIVE_TOP_LEVEL_FILES = frozenset({
    "config.json",
    "secrets.json",
    "handoff_secrets.json",
})

#: Top-level directories that are always ephemeral, host-specific, or re-downloadable caches.
EXCLUDED_TOP_LEVEL_DIRS = frozenset({
    "_launcher",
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
    "access_token.txt",
    ".android_local_owner_token",
})

#: OS-generated metadata basenames excluded at any depth.
EXCLUDED_BASENAMES = frozenset({
    "thumbs.db",
    ".ds_store",
    "desktop.ini",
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


@dataclass
class _RollbackEntry:
    rel: str
    dst: Path
    existed: bool
    is_db: bool
    rollback_path: Path | None = None
    rollback_mode: Literal["none", "file", "sqlite", "raw_db"] = "none"
    sidecar_backups: tuple[tuple[Path, Path], ...] = ()
    created_dirs: list[Path] = field(default_factory=list)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _sqlite_sidecar_paths(db_path: Path) -> tuple[Path, ...]:
    return tuple(db_path.with_name(f"{db_path.name}{sfx}") for sfx in _SQLITE_SIDECAR_SUFFIXES)


def _is_sqlite_file(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return fh.read(len(_SQLITE_HEADER_MAGIC)) == _SQLITE_HEADER_MAGIC
    except OSError:
        return False


def _sqlite_ro_uri(path: Path) -> str:
    return f"{path.resolve().as_uri()}?mode=ro"


def _sqlite_hot_copy(src: Path, dst: Path) -> None:
    """Copy a live SQLite database atomically using SQLite's online backup API."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(_sqlite_ro_uri(src), uri=True, timeout=30.0)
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
    conn = sqlite3.connect(_sqlite_ro_uri(db_path), uri=True, timeout=15.0)
    try:
        row = conn.execute("PRAGMA quick_check").fetchone()
        if not row or str(row[0]).lower() != "ok":
            raise HandoffError("BACKUP_CORRUPT_DB", f"SQLite integrity check failed for {db_path.name}", status=400)
    except sqlite3.DatabaseError as exc:
        raise HandoffError("BACKUP_CORRUPT_DB", f"Invalid SQLite database {db_path.name}: {exc}", status=400) from exc
    finally:
        conn.close()


def _json_verify_integrity(json_path: Path, rel_posix: str) -> None:
    try:
        json.loads(json_path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        raise HandoffError(
            "backup_corrupt_json",
            f"Invalid JSON file in backup archive ({rel_posix}): {exc}",
            status=400,
        ) from exc


def _sqlite_restore_live(src_staged: Path, dst_live: Path) -> None:
    """Restore a staged SQLite DB into a possibly open destination DB without file-lock failures."""
    dst_live.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(_sqlite_ro_uri(src_staged), uri=True, timeout=30.0)
    try:
        dst_conn = sqlite3.connect(str(dst_live), timeout=30.0)
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
            try:
                dst_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.DatabaseError:
                pass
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


def _assert_path_within(base_dir: Path, target: Path, rel_posix: str) -> None:
    base_resolved = base_dir.resolve()
    target_resolved = target.resolve()
    if not target_resolved.is_relative_to(base_resolved) or target_resolved == base_resolved:
        raise HandoffError("BACKUP_INVALID_PATH", f"Path escapes target root: {rel_posix}", status=400)
    cur = target
    while cur != base_dir and cur != cur.parent:
        if cur.is_symlink():
            raise HandoffError("BACKUP_SYMLINK_FORBIDDEN", f"Symlink path not allowed: {rel_posix}", status=400)
        cur = cur.parent


def _is_excluded_rel_path(rel_posix: str) -> bool:
    parts = rel_posix.split("/")
    top = parts[0]
    if top in EXCLUDED_TOP_LEVEL_DIRS or any(top.startswith(pfx) for pfx in EXCLUDED_TOP_LEVEL_DIR_PREFIXES):
        return True
    if len(parts) == 1 and top in EXCLUDED_TOP_LEVEL_FILES:
        return True
    if parts[-1].lower() in EXCLUDED_BASENAMES:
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


def _missing_parent_dirs(base_dir: Path, dst: Path) -> list[Path]:
    """Return parent directories between ``base_dir`` and ``dst`` that do not yet exist (top-down)."""
    missing: list[Path] = []
    cur = dst.parent
    base_resolved = base_dir.resolve()
    while cur.resolve() != base_resolved and cur != cur.parent:
        if not cur.exists():
            missing.append(cur)
        cur = cur.parent
    missing.reverse()
    return missing


def _prune_empty_dirs(start_dir: Path, stop_dir: Path) -> None:
    stop_resolved = stop_dir.resolve()
    cur = start_dir
    while cur != cur.parent:
        try:
            if cur.resolve() == stop_resolved:
                break
        except OSError:
            break
        try:
            cur.rmdir()
        except OSError:
            break
        cur = cur.parent


def _cleanup_db_sidecars(db_path: Path) -> None:
    for sidecar in _sqlite_sidecar_paths(db_path):
        try:
            sidecar.unlink(missing_ok=True)
        except OSError:
            pass


class FullBackupService:
    """Create, inspect, and transactionally restore portable full-instance DiceFrame snapshots."""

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
                    try:
                        if rel_posix.lower().endswith(".db") and _is_sqlite_file(src_path):
                            staged_db = tmp_dir / rel_posix
                            _sqlite_hot_copy(src_path, staged_db)
                            read_path = staged_db
                        else:
                            read_path = src_path

                        size = read_path.stat().st_size
                        if total_bytes + size > MAX_FULL_BACKUP_BYTES:
                            raise HandoffError("BACKUP_TOO_LARGE", "Full backup exceeds 256 MB size limit", status=413)

                        digest = _sha256_file(read_path)
                        zf.write(read_path, arcname=f"{_PAYLOAD_PREFIX}{rel_posix}")
                    except HandoffError:
                        raise
                    except FileNotFoundError:
                        logger.debug("Skipping transient file removed during backup scan: %s", rel_posix)
                        continue
                    except (OSError, sqlite3.Error) as exc:
                        logger.warning("Full backup failed while packaging %s: %s", rel_posix, exc)
                        raise HandoffError(
                            "BACKUP_EXPORT_FAILED",
                            f"Failed to read {rel_posix} for full backup: {exc}",
                            status=500,
                        ) from exc

                    total_bytes += size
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
                if rel in seen:
                    raise HandoffError("backup_duplicate_entry", f"Duplicate archive entry: {rel}", status=400)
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
        existing = sorted(
            self._backups_dir.glob("pre_restore_*.dfbackup.zip"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for stale in existing[MAX_PRE_RESTORE_BACKUPS:]:
            stale.unlink(missing_ok=True)
        return out_path.name

    def _snapshot_for_rollback(self, rel: str, dst: Path, rollback_dir: Path) -> _RollbackEntry:
        is_db = rel.lower().endswith(".db")
        if not dst.exists():
            return _RollbackEntry(rel=rel, dst=dst, existed=False, is_db=is_db)

        backup_path = rollback_dir / rel
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        if is_db:
            try:
                _sqlite_hot_copy(dst, backup_path)
                return _RollbackEntry(
                    rel=rel,
                    dst=dst,
                    existed=True,
                    is_db=True,
                    rollback_path=backup_path,
                    rollback_mode="sqlite",
                )
            except sqlite3.DatabaseError:
                shutil.copy2(dst, backup_path)
                sidecars: list[tuple[Path, Path]] = []
                for sidecar_src in _sqlite_sidecar_paths(dst):
                    if sidecar_src.is_file():
                        sidecar_dst = rollback_dir / sidecar_src.relative_to(self._data_dir)
                        sidecar_dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(sidecar_src, sidecar_dst)
                        sidecars.append((sidecar_src, sidecar_dst))
                return _RollbackEntry(
                    rel=rel,
                    dst=dst,
                    existed=True,
                    is_db=True,
                    rollback_path=backup_path,
                    rollback_mode="raw_db",
                    sidecar_backups=tuple(sidecars),
                )

        shutil.copy2(dst, backup_path)
        return _RollbackEntry(
            rel=rel,
            dst=dst,
            existed=True,
            is_db=False,
            rollback_path=backup_path,
            rollback_mode="file",
        )

    @staticmethod
    def _write_file_atomic(src: Path, dst: Path) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp_dst = dst.with_name(f".{dst.name}.restore.tmp")
        try:
            tmp_dst.write_bytes(src.read_bytes())
            os.replace(tmp_dst, dst)
        finally:
            tmp_dst.unlink(missing_ok=True)

    def _rollback_touched(self, touched: list[_RollbackEntry]) -> list[str]:
        errors: list[str] = []
        for entry in reversed(touched):
            tmp_dst = entry.dst.with_name(f".{entry.dst.name}.restore.tmp")
            try:
                tmp_dst.unlink(missing_ok=True)
            except OSError:
                pass
            try:
                if entry.existed:
                    entry.dst.parent.mkdir(parents=True, exist_ok=True)
                    if entry.rollback_mode == "sqlite" and entry.rollback_path is not None:
                        _sqlite_restore_live(entry.rollback_path, entry.dst)
                    elif entry.rollback_mode == "raw_db" and entry.rollback_path is not None:
                        self._write_file_atomic(entry.rollback_path, entry.dst)
                        for sidecar_live, sidecar_bak in entry.sidecar_backups:
                            self._write_file_atomic(sidecar_bak, sidecar_live)
                    elif entry.rollback_mode == "file" and entry.rollback_path is not None:
                        self._write_file_atomic(entry.rollback_path, entry.dst)
                else:
                    entry.dst.unlink(missing_ok=True)
                    if entry.is_db:
                        _cleanup_db_sidecars(entry.dst)
                    for created in reversed(entry.created_dirs):
                        try:
                            created.rmdir()
                        except OSError:
                            pass
            except Exception as rb_exc:
                logger.exception("Rollback failed for %s", entry.rel)
                errors.append(f"{entry.rel}: {rb_exc}")
        return errors

    def restore_full_backup(
        self,
        raw_bytes: bytes,
        *,
        passphrase: str = "",
        restore_secrets: bool = False,
        _lock_held: bool = False,
    ) -> dict[str, Any]:
        """Transactionally restore a validated backup archive into ``data_dir``."""
        guard = nullcontext() if _lock_held else acquire_restore_guard(self._data_dir)
        with guard:
            return self._restore_full_backup_locked(
                raw_bytes,
                passphrase=passphrase,
                restore_secrets=restore_secrets,
            )

    def _restore_full_backup_locked(
        self,
        raw_bytes: bytes,
        *,
        passphrase: str,
        restore_secrets: bool,
    ) -> dict[str, Any]:
        summary, zip_bytes = self._unpack_and_validate(raw_bytes, passphrase=passphrase)
        if summary is None or zip_bytes is None:
            raise HandoffError("BACKUP_PASSPHRASE_REQUIRED", "Encrypted backup requires passphrase", status=400)

        self._data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".tmp-restore-stage-", dir=self._data_dir) as stage_dir_str:
            stage_dir = Path(stage_dir_str)
            staged_files: list[tuple[str, Path]] = []

            # Phase 1: extract & verify every target file in staging without touching production.
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                for info in zf.infolist():
                    if info.is_dir() or info.filename == _MANIFEST_NAME:
                        continue
                    rel = _normalize_rel_path(info.filename[len(_PAYLOAD_PREFIX) :])
                    if _is_sensitive_rel_path(rel) and not restore_secrets:
                        continue
                    staged_target = stage_dir / rel
                    _assert_path_within(stage_dir, staged_target, rel)
                    live_target = self._data_dir / rel
                    _assert_path_within(self._data_dir, live_target, rel)
                    staged_target.parent.mkdir(parents=True, exist_ok=True)
                    staged_target.write_bytes(zf.read(info.filename))
                    lower_rel = rel.lower()
                    if lower_rel.endswith(".db") and _is_sqlite_file(staged_target):
                        _sqlite_verify_integrity(staged_target)
                    elif lower_rel.endswith(".json"):
                        _json_verify_integrity(staged_target, rel)
                    staged_files.append((rel, staged_target))

            staged_files.sort(key=lambda item: item[0])
            staged_rel_set = {rel for rel, _ in staged_files}

            # Phase 2: write pre-restore safety snapshot before mutating anything.
            pre_backup_name = self._write_pre_restore_snapshot()

            # Phase 3: snapshot all existing files that will be overwritten or removed.
            obsolete_rels = [
                rel
                for rel, _ in self._collect_source_files(include_secrets=False)
                if rel not in staged_rel_set
            ]

            with tempfile.TemporaryDirectory(prefix=".tmp-restore-rollback-", dir=self._data_dir) as rollback_dir_str:
                rollback_dir = Path(rollback_dir_str)
                rollback_by_rel: dict[str, _RollbackEntry] = {}
                for rel, _ in staged_files:
                    dst = self._data_dir / rel
                    rollback_by_rel[rel] = self._snapshot_for_rollback(rel, dst, rollback_dir)
                for rel in obsolete_rels:
                    dst = self._data_dir / rel
                    rollback_by_rel[rel] = self._snapshot_for_rollback(rel, dst, rollback_dir)

                # Phase 4: apply replacements and removals inside a single rollback boundary.
                touched: list[_RollbackEntry] = []
                restored_count = 0
                restored_secrets = False
                try:
                    for rel, staged_path in staged_files:
                        entry = rollback_by_rel[rel]
                        if not entry.existed:
                            entry.created_dirs = _missing_parent_dirs(self._data_dir, entry.dst)
                        touched.append(entry)
                        if entry.is_db and _is_sqlite_file(staged_path):
                            _sqlite_restore_live(staged_path, entry.dst)
                        else:
                            self._write_file_atomic(staged_path, entry.dst)
                        if _is_sensitive_rel_path(rel):
                            restored_secrets = True
                        restored_count += 1

                    for rel in obsolete_rels:
                        entry = rollback_by_rel[rel]
                        touched.append(entry)
                        entry.dst.unlink(missing_ok=True)
                        if entry.is_db:
                            _cleanup_db_sidecars(entry.dst)
                        _prune_empty_dirs(entry.dst.parent, self._data_dir)
                except Exception as apply_exc:
                    rollback_errors = self._rollback_touched(touched)
                    if rollback_errors:
                        raise HandoffError(
                            "backup_rollback_failed",
                            f"Restore failed ({apply_exc}) and rollback encountered errors: {'; '.join(rollback_errors)}",
                            status=500,
                        ) from apply_exc
                    if isinstance(apply_exc, HandoffError):
                        raise
                    raise HandoffError(
                        "backup_restore_failed",
                        f"Full backup restore failed and was rolled back: {apply_exc}",
                        status=500,
                    ) from apply_exc

        return {
            "ok": True,
            "restored_files": restored_count,
            "restored_secrets": restored_secrets,
            "pre_restore_backup": pre_backup_name,
            "restart_required": True,
            "backup": summary,
        }

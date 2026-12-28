"""Decoupled Frontend UI Bundle hot-update and local-modification guard.

See ADR-0018 for design details.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
import io
import json
import logging
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import time
from typing import Any, Awaitable, Callable
import zipfile

import aiohttp

from src.net.downloads import small_fetch_timeout, ui_bundle_direct_timeout
from src.version import DEFAULT_UPDATE_REPOSITORY, semver_below
from src.webui.ui_bundle_cache import (
    UiBundleRemoteCache,
    asset_fingerprint as _asset_fingerprint,
    parse_manifest_api_contract_version as _manifest_api_contract_version,
    parse_manifest_min_app_version as _manifest_min_app_version,
)

logger = logging.getLogger("trpg")

UI_API_CONTRACT_VERSION = 2
MAX_UI_BUNDLE_BYTES = 64 * 1024 * 1024
MAX_UI_BUNDLE_FILES = 2500
UI_RELEASE_TAG_PREFIX = "ui-v"
# Legacy built-ins built before ui-manifest.json stamping had no version; keep
# the last version they actually shipped so old installs can still self-check.
_FALLBACK_BUILTIN_UI_VERSION = "3.0.0"
AUTO_SYNC_INITIAL_DELAY_SEC = 8.0
AUTO_SYNC_INTERVAL_SEC = 6 * 3600.0
AUTO_SYNC_RETRY_BACKOFFS: tuple[float, ...] = (120.0, 600.0, 1800.0)
_SHA256_RE = re.compile(r"\b([0-9a-fA-F]{64})\b")
_BUNDLE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$")
_UI_NUMBER = r"(?:0|[1-9][0-9]*)"
_UI_PRE = rf"(?:{_UI_NUMBER}|[0-9]*[a-zA-Z-][a-zA-Z0-9-]*)"
_UI_VERSION_RE = re.compile(
    rf"[vV]?{_UI_NUMBER}\.{_UI_NUMBER}\.{_UI_NUMBER}(?:-{_UI_PRE}(?:\.{_UI_PRE})*)?"
    r"(?:\+[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*)?"
)
_CHECKSUM_FILE = "sha256sums.json"
_MANIFEST_FILE = "ui-manifest.json"
_ACTIVE_FILE = "active.json"


class UiBundleError(ValueError):
    """Structured domain rejection for UI bundle operations."""

    def __init__(self, code: str, message: str, *, status: int = 400, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = details or {}


@dataclass(frozen=True)
class ModificationReport:
    dirty: bool
    tracked: bool
    modified_files: list[str]
    added_files: list[str]
    removed_files: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dirty": self.dirty,
            "tracked": self.tracked,
            "modified_files": list(self.modified_files),
            "added_files": list(self.added_files),
            "removed_files": list(self.removed_files),
        }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def compute_directory_checksums(root: Path) -> dict[str, str]:
    """Compute sorted POSIX-relative SHA-256 map for all bundle files."""
    sums: dict[str, str] = {}
    if not root.is_dir():
        return sums
    for item in sorted(root.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(root).as_posix()
        if rel == _CHECKSUM_FILE:
            continue
        sums[rel] = _sha256_file(item)
    return sums


class UiBundleManager:
    """Manages hot-swappable frontend bundles with local-edit protection."""

    def __init__(
        self,
        data_dir: Path,
        builtin_dir: Path,
        *,
        api_contract_version: int = UI_API_CONTRACT_VERSION,
        app_version: str = "",
    ) -> None:
        self._bundles_root = Path(data_dir) / "ui_bundles"
        self._builtin_dir = Path(builtin_dir)
        self._api_contract_version = int(api_contract_version)
        self._app_version = str(app_version or "").strip()

    @property
    def bundles_root(self) -> Path:
        return self._bundles_root

    @property
    def builtin_dir(self) -> Path:
        return self._builtin_dir

    @property
    def api_contract_version(self) -> int:
        return self._api_contract_version

    @property
    def app_version(self) -> str:
        return self._app_version

    def supports_min_app_version(self, min_app_version: str) -> bool:
        if not min_app_version:
            return True
        if not self._app_version:
            return False
        return not semver_below(min_app_version, self._app_version)

    def bundle_supports_host(self, bundle_id: str) -> bool:
        """Whether a local bundle is compatible with the running host app.

        Every switch entry point (activate / rollback / app-version reconcile /
        serving) shares this one check so a bundle installed on a newer host is
        never kept or re-activated after a downgrade.
        """

        target_id = str(bundle_id or "").strip()
        if not target_id or target_id == "builtin":
            return True
        try:
            directory = self._bundle_dir(target_id)
        except UiBundleError:
            return False
        if not (directory / "index.html").is_file():
            return False
        manifest = self._read_manifest(directory, target_id)
        try:
            min_app_version = _manifest_min_app_version(manifest)
            contract_version = _manifest_api_contract_version(manifest)
        except ValueError:
            return False
        if contract_version is not None and contract_version > self._api_contract_version:
            return False
        return self.supports_min_app_version(min_app_version)

    def bundle_min_app_version(self, bundle_id: str) -> str:
        """Return a local bundle's validated ``min_app_version``, or ``""``."""
        target_id = str(bundle_id or "").strip()
        if not target_id or target_id == "builtin":
            return ""
        try:
            directory = self._bundle_dir(target_id)
        except UiBundleError:
            return ""
        if not (directory / "index.html").is_file():
            return ""
        manifest = self._read_manifest(directory, target_id)
        try:
            return _manifest_min_app_version(manifest)
        except ValueError:
            return ""

    def _builtin_version(self) -> str:
        version = str(
            self._read_manifest(self._builtin_dir, "builtin").get("version") or "",
        ).strip()
        if not version or version.lower() == "builtin":
            return _FALLBACK_BUILTIN_UI_VERSION
        return version

    def _active_pointer_path(self) -> Path:
        return self._bundles_root / _ACTIVE_FILE

    def _read_pointer(self) -> dict[str, Any]:
        pointer = self._active_pointer_path()
        if not pointer.is_file():
            return {"active_id": "builtin", "previous_id": "builtin"}
        try:
            data = json.loads(pointer.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("active_id"), str) and data["active_id"]:
                return {
                    "active_id": str(data.get("active_id") or "builtin"),
                    "previous_id": str(data.get("previous_id") or "builtin"),
                    "updated_at": data.get("updated_at"),
                    "app_version": str(data.get("app_version") or ""),
                    "builtin_version": str(data.get("builtin_version") or ""),
                }
        except (OSError, ValueError):
            pass
        return {"active_id": "builtin", "previous_id": "builtin"}

    def _write_pointer(self, active_id: str, previous_id: str) -> None:
        self._bundles_root.mkdir(parents=True, exist_ok=True)
        builtin_version = self._builtin_version()
        payload = {
            "active_id": active_id,
            "previous_id": previous_id,
            "updated_at": int(time.time()),
            **({"app_version": self._app_version} if self._app_version else {}),
            **({"builtin_version": builtin_version} if builtin_version else {}),
        }
        tmp = self._bundles_root / f".{_ACTIVE_FILE}.{time.time_ns()}.tmp"
        try:
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self._active_pointer_path())
        except OSError:
            tmp.unlink(missing_ok=True)
            raise

    def _prune_old_bundles(self) -> list[str]:
        """Keep active/previous/backups/modified bundles; remove stale clean copies."""
        pointer = self._read_pointer()
        if "app_version" not in pointer:  # Never prune from the serving fallback.
            return []
        keep = {"builtin", pointer["active_id"], pointer["previous_id"]}
        if not self._bundles_root.is_dir():
            return []
        root = self._bundles_root.resolve()
        removed: list[str] = []
        for child in sorted(self._bundles_root.iterdir()):
            if not child.is_dir() or child.name.startswith(".") or child.name in keep:
                continue
            if child.resolve().parent != root:
                continue
            if child.name.startswith("custom-backup-"):
                continue
            manifest = self._read_manifest(child, child.name)
            if str(manifest.get("source") or "") != "official":
                continue
            if not _UI_VERSION_RE.fullmatch(str(manifest.get("version") or "")):
                continue
            try:
                report = self.inspect_modifications(child)
                if not report.tracked or report.dirty:
                    continue
                shutil.rmtree(child)
            except OSError:
                continue
            removed.append(child.name)
        return removed

    def _usable_builtin_version(self) -> str:
        """Only a stamped, readable, host-compatible build can replace a working UI."""
        manifest = self._read_manifest(self._builtin_dir, "builtin")
        version = str(manifest.get("version") or "").strip()
        contract = manifest.get("api_contract_version")
        if (
            not _UI_VERSION_RE.fullmatch(version)
            or type(contract) is not int
            or not 0 < contract <= self._api_contract_version
            or not self.supports_min_app_version(_manifest_min_app_version(manifest))
        ):
            return ""
        with (self._builtin_dir / "index.html").open("rb") as entry:
            return version if entry.read(1) else ""

    def reconcile_app_version(self) -> str:
        """Startup maintenance must not prevent serving an existing installation."""
        if not self._app_version or not self._active_pointer_path().is_file():
            return "unchanged"
        try:
            pointer = self._read_pointer()
            if "app_version" not in pointer:
                return "unchanged"
            builtin = self._usable_builtin_version()
            if not builtin:
                return "unchanged"
            result = self._reconcile_pointer(pointer, builtin)
        except (OSError, ValueError) as exc:
            logger.warning("Deferring UI bundle reconciliation: %s", exc)
            return "unchanged"

        # Only prune after the pointer commit. Re-read both slots before removal.
        try:
            self._prune_old_bundles()
        except OSError as exc:
            logger.warning("Deferring UI bundle cleanup: %s", exc)
        return result

    def _reconcile_pointer(self, pointer: dict[str, Any], builtin: str) -> str:
        active = pointer["active_id"]
        previous = pointer["previous_id"]
        recorded = pointer["builtin_version"].strip()
        app_changed = pointer["app_version"] != self._app_version
        if recorded and not _UI_VERSION_RE.fullmatch(recorded):
            return "unchanged"
        if active != "builtin" and not self.bundle_supports_host(active):
            self._write_pointer("builtin", active)
            return "reset_to_builtin"
        if not app_changed and recorded and not semver_below(builtin, recorded):
            return "unchanged"

        migrating = not recorded
        if active == "builtin":
            self._write_pointer(active, previous)
            return "unchanged" if migrating else "recorded"

        if not self.bundle_supports_host(active):
            self._write_pointer("builtin", active)
            return "reset_to_builtin"

        directory = self._bundle_dir(active)
        manifest = self._read_manifest(directory, active)
        version = str(manifest.get("version") or "").strip()
        if not _UI_VERSION_RE.fullmatch(version):
            return "unchanged"
        if not semver_below(builtin, version):
            self._write_pointer(active, previous)
            return "unchanged" if migrating else "kept_external"

        report = self.inspect_modifications(directory)
        clean_official = (
            manifest.get("source") == "official"
            and not active.startswith("custom-backup-")
            and report.tracked and not report.dirty
        )
        # A newer previous slot suggests a rollback. Without a recorded
        # baseline we cannot infer that the user wants to undo it.
        if migrating and (not clean_official or self._possible_rollback(previous, version)):
            self._write_pointer(active, previous)
            return "unchanged"
        self._write_pointer("builtin", active if migrating or not clean_official else previous)
        return "reset_to_builtin"

    def _possible_rollback(self, previous: str, active_version: str) -> bool:
        if previous == "builtin":
            return False
        manifest = self._read_manifest(self._bundle_dir(previous), previous)
        version = str(manifest.get("version") or "").strip()
        return not _UI_VERSION_RE.fullmatch(version) or semver_below(version, active_version)

    def _bundle_dir(self, bundle_id: str) -> Path:
        if bundle_id == "builtin":
            return self._builtin_dir
        if not _BUNDLE_ID_RE.fullmatch(bundle_id):
            raise UiBundleError("INVALID_BUNDLE_ID", "Invalid UI bundle identifier", status=400)
        resolved = (self._bundles_root / bundle_id).resolve()
        if self._bundles_root.resolve() not in resolved.parents:
            raise UiBundleError("INVALID_BUNDLE_ID", "UI bundle path escapes storage root", status=400)
        return resolved

    def resolve_active_dir(self) -> Path:
        """Return the active frontend directory, failing safe to built-in."""
        pointer = self._read_pointer()
        active_id = pointer["active_id"]
        if active_id != "builtin":
            try:
                candidate = self._bundle_dir(active_id)
                if (candidate / "index.html").is_file() and self.bundle_supports_host(active_id):
                    return candidate
            except UiBundleError:
                pass
        return self._builtin_dir

    def inspect_modifications(self, target_dir: Path) -> ModificationReport:
        """Detect user or AI modifications compared against recorded sha256sums.json."""
        checksum_path = target_dir / _CHECKSUM_FILE
        if not checksum_path.is_file():
            return ModificationReport(False, False, [], [], [])
        try:
            expected_raw = json.loads(checksum_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ModificationReport(True, True, [_CHECKSUM_FILE], [], [])
        if not isinstance(expected_raw, dict):
            return ModificationReport(True, True, [_CHECKSUM_FILE], [], [])
        expected = {str(k): str(v) for k, v in expected_raw.items()}
        actual = compute_directory_checksums(target_dir)
        modified = sorted(k for k, digest in actual.items() if k in expected and expected[k] != digest)
        added = sorted(k for k in actual if k not in expected)
        removed = sorted(k for k in expected if k not in actual)
        dirty = bool(modified or added or removed)
        return ModificationReport(dirty, True, modified, added, removed)

    def _read_manifest(self, directory: Path, fallback_id: str) -> dict[str, Any]:
        manifest_path = directory / _MANIFEST_FILE
        if manifest_path.is_file():
            try:
                raw = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return raw
            except (OSError, ValueError):
                pass
        return {
            "id": fallback_id,
            "version": "builtin" if fallback_id == "builtin" else fallback_id,
            "api_contract_version": self._api_contract_version,
        }

    def list_bundles(self) -> list[dict[str, Any]]:
        pointer = self._read_pointer()
        active_id = pointer["active_id"]
        items: list[dict[str, Any]] = [
            {
                "id": "builtin",
                "version": self._read_manifest(self._builtin_dir, "builtin").get("version", "builtin"),
                "source": "builtin",
                "active": active_id == "builtin",
                "available": (self._builtin_dir / "index.html").is_file(),
                "modification_check": self.inspect_modifications(self._builtin_dir).to_dict(),
            }
        ]
        if self._bundles_root.is_dir():
            for child in sorted(self._bundles_root.iterdir()):
                if not child.is_dir() or child.name.startswith("."):
                    continue
                if not (child / "index.html").is_file():
                    continue
                manifest = self._read_manifest(child, child.name)
                items.append({
                    "id": child.name,
                    "version": str(manifest.get("version") or child.name),
                    "source": str(manifest.get("source") or ("backup" if child.name.startswith("custom-backup-") else "bundle")),
                    "api_contract_version": manifest.get("api_contract_version"),
                    "active": active_id == child.name,
                    "available": True,
                    "modification_check": self.inspect_modifications(child).to_dict(),
                })
        return items

    def status(self) -> dict[str, Any]:
        pointer = self._read_pointer()
        active_dir = self.resolve_active_dir()
        active_id = pointer["active_id"] if active_dir != self._builtin_dir else "builtin"
        manifest = self._read_manifest(active_dir, active_id)
        mod_check = self.inspect_modifications(active_dir)
        return {
            "ok": True,
            "api_contract_version": self._api_contract_version,
            "active_id": active_id,
            "previous_id": pointer["previous_id"],
            "active_version": str(manifest.get("version") or active_id),
            "active_source": "builtin" if active_id == "builtin" else str(manifest.get("source") or "bundle"),
            "active_dir_valid": (active_dir / "index.html").is_file(),
            "modification_check": mod_check.to_dict(),
            "bundles": self.list_bundles(),
        }

    def _backup_active_if_needed(self, active_id: str, active_dir: Path, on_conflict: str) -> str | None:
        report = self.inspect_modifications(active_dir)
        if not report.dirty:
            return None
        if on_conflict == "force":
            return None
        if on_conflict != "backup_and_replace":
            raise UiBundleError(
                "LOCAL_MODIFICATIONS_DETECTED",
                "Local modifications detected in active UI bundle; confirm backup_and_replace or force",
                status=409,
                details={
                    "active_id": active_id,
                    "modification_check": report.to_dict(),
                },
            )
        backup_id = f"custom-backup-{int(time.time())}"
        backup_dir = self._bundles_root / backup_id
        suffix = 1
        while backup_dir.exists():
            backup_id = f"custom-backup-{int(time.time())}-{suffix}"
            backup_dir = self._bundles_root / backup_id
            suffix += 1
        self._bundles_root.mkdir(parents=True, exist_ok=True)
        shutil.copytree(active_dir, backup_dir)
        manifest = self._read_manifest(backup_dir, backup_id)
        manifest.update({"id": backup_id, "source": "backup", "backed_up_from": active_id})
        (backup_dir / _MANIFEST_FILE).write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        fresh_sums = compute_directory_checksums(backup_dir)
        (backup_dir / _CHECKSUM_FILE).write_text(
            json.dumps(fresh_sums, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
        )
        return backup_id

    def install_zip(self, payload: bytes, *, on_conflict: str = "prompt") -> dict[str, Any]:
        """Validate, extract, checksum-verify, and hot-activate a frontend bundle ZIP."""
        if not payload or len(payload) > MAX_UI_BUNDLE_BYTES:
            raise UiBundleError("BUNDLE_SIZE_INVALID", "UI bundle archive is empty or exceeds 32 MiB limit", status=400)
        if on_conflict not in {"prompt", "backup_and_replace", "force"}:
            raise UiBundleError("INVALID_CONFLICT_POLICY", "Invalid on_conflict policy", status=400)

        try:
            archive = zipfile.ZipFile(io.BytesIO(payload))
        except zipfile.BadZipFile as exc:
            raise UiBundleError("INVALID_ZIP", "Archive is not a valid ZIP file", status=400) from exc

        with archive:
            members = [info for info in archive.infolist() if not info.is_dir()]
            if not members or len(members) > MAX_UI_BUNDLE_FILES:
                raise UiBundleError("BUNDLE_FILE_COUNT_INVALID", "UI bundle file count is invalid", status=400)

            normalized_files: dict[str, bytes] = {}
            total_uncompressed = 0
            for info in members:
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise UiBundleError("UNSAFE_ARCHIVE_ENTRY", "Symlinks are forbidden in UI bundles", status=400)
                posix = PurePosixPath(info.filename.replace("\\", "/"))
                if posix.is_absolute() or ".." in posix.parts:
                    raise UiBundleError("UNSAFE_ARCHIVE_ENTRY", "Archive contains unsafe relative path", status=400)
                rel = posix.as_posix().lstrip("./")
                if not rel:
                    continue
                data = archive.read(info)
                total_uncompressed += len(data)
                if total_uncompressed > MAX_UI_BUNDLE_BYTES * 2:
                    raise UiBundleError("BUNDLE_SIZE_INVALID", "Uncompressed UI bundle exceeds safety limit", status=400)
                normalized_files[rel] = data

        if "index.html" not in normalized_files:
            raise UiBundleError("MISSING_INDEX_HTML", "UI bundle must contain index.html at root", status=400)
        if _MANIFEST_FILE not in normalized_files:
            raise UiBundleError("MISSING_MANIFEST", "UI bundle must contain ui-manifest.json", status=400)

        try:
            manifest = json.loads(normalized_files[_MANIFEST_FILE].decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise UiBundleError("INVALID_MANIFEST", "ui-manifest.json must be valid JSON", status=400) from exc
        if not isinstance(manifest, dict):
            raise UiBundleError("INVALID_MANIFEST", "ui-manifest.json must be an object", status=400)
        try:
            min_app_version = _manifest_min_app_version(manifest)
        except ValueError as exc:
            raise UiBundleError("INVALID_MANIFEST", "ui-manifest.json min_app_version is invalid", status=400) from exc
        if not self.supports_min_app_version(min_app_version):
            raise UiBundleError(
                "HOST_VERSION_TOO_OLD",
                f"Bundle requires DiceFrame {min_app_version}, host is {self._app_version or 'unknown'}",
                status=409,
                details={
                    "min_app_version": min_app_version,
                    "host_app_version": self._app_version,
                },
            )

        bundle_id = str(manifest.get("id") or manifest.get("version") or "").strip()
        version = str(manifest.get("version") or bundle_id).strip()
        if not bundle_id or bundle_id == "builtin" or not _BUNDLE_ID_RE.fullmatch(bundle_id):
            raise UiBundleError("INVALID_BUNDLE_ID", "Manifest id/version is missing or invalid", status=400)

        try:
            req_contract = int(manifest.get("api_contract_version", 0))
        except (TypeError, ValueError) as exc:
            raise UiBundleError("INVALID_CONTRACT_VERSION", "Manifest api_contract_version must be an integer", status=400) from exc
        if req_contract <= 0 or req_contract > self._api_contract_version:
            raise UiBundleError(
                "INCOMPATIBLE_API_CONTRACT",
                f"Bundle requires api_contract_version={req_contract}, host supports {self._api_contract_version}",
                status=409,
                details={
                    "required_api_contract_version": req_contract,
                    "host_api_contract_version": self._api_contract_version,
                },
            )

        # Verify declared sha256sums.json if included in the archive.
        if _CHECKSUM_FILE in normalized_files:
            try:
                declared_sums = json.loads(normalized_files[_CHECKSUM_FILE].decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as exc:
                raise UiBundleError("INVALID_CHECKSUMS", "sha256sums.json must be valid JSON", status=400) from exc
            if not isinstance(declared_sums, dict):
                raise UiBundleError("INVALID_CHECKSUMS", "sha256sums.json must be an object", status=400)
            for rel, expected_digest in declared_sums.items():
                if rel not in normalized_files:
                    raise UiBundleError("CHECKSUM_MISMATCH", f"Declared file missing in archive: {rel}", status=400)
                actual_digest = hashlib.sha256(normalized_files[rel]).hexdigest()
                if actual_digest != str(expected_digest):
                    raise UiBundleError("CHECKSUM_MISMATCH", f"SHA-256 mismatch for {rel}", status=400)

        # Guard against silently overwriting locally edited active UI.
        pointer = self._read_pointer()
        current_active_id = pointer["active_id"]
        current_active_dir = self.resolve_active_dir()
        backup_id = self._backup_active_if_needed(current_active_id, current_active_dir, on_conflict)

        # Extract into staging dir then atomically move into place.
        self._bundles_root.mkdir(parents=True, exist_ok=True)
        target_dir = self._bundle_dir(bundle_id)
        staging_dir = self._bundles_root / f".staging-{bundle_id}-{time.time_ns()}"
        try:
            staging_dir.mkdir(parents=True, exist_ok=True)
            for rel, content in normalized_files.items():
                dest = (staging_dir / rel).resolve()
                if staging_dir.resolve() not in dest.parents:
                    raise UiBundleError("UNSAFE_ARCHIVE_ENTRY", "Archive entry escaped staging root", status=400)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(content)

            # Always write canonical manifest + sha256sums for future tamper/edit detection.
            source_label = str(manifest.get("source") or "bundle").strip() or "bundle"
            manifest_out = {**manifest, "id": bundle_id, "version": version, "source": source_label}
            (staging_dir / _MANIFEST_FILE).write_text(
                json.dumps(manifest_out, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            checksums = compute_directory_checksums(staging_dir)
            (staging_dir / _CHECKSUM_FILE).write_text(
                json.dumps(checksums, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
            )

            if target_dir.exists():
                shutil.rmtree(target_dir)
            staging_dir.replace(target_dir)
        except Exception:
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)
            raise

        self._write_pointer(bundle_id, backup_id or current_active_id)
        self._prune_old_bundles()
        return {
            **self.status(),
            "installed_id": bundle_id,
            "installed_version": version,
            "backup_id": backup_id,
        }

    def activate(self, bundle_id: str, *, on_conflict: str = "prompt") -> dict[str, Any]:
        target_id = str(bundle_id or "").strip()
        if not target_id:
            raise UiBundleError("INVALID_BUNDLE_ID", "bundle_id is required", status=400)
        target_dir = self._bundle_dir(target_id)
        if not (target_dir / "index.html").is_file():
            raise UiBundleError("BUNDLE_NOT_FOUND", f"UI bundle not found: {target_id}", status=404)
        if not self.bundle_supports_host(target_id):
            raise UiBundleError(
                "HOST_VERSION_TOO_OLD",
                f"UI bundle {target_id} requires a newer DiceFrame version",
                status=409,
                details={"bundle_id": target_id, "host_app_version": self._app_version},
            )
        pointer = self._read_pointer()
        current_active_id = pointer["active_id"]
        backup_id = None
        if target_id != current_active_id:
            backup_id = self._backup_active_if_needed(current_active_id, self.resolve_active_dir(), on_conflict)
            self._write_pointer(target_id, backup_id or current_active_id)
        self._prune_old_bundles()
        return {**self.status(), "backup_id": backup_id}

    def rollback(self) -> dict[str, Any]:
        pointer = self._read_pointer()
        current_active_id = pointer["active_id"]
        previous_id = pointer["previous_id"]
        target = previous_id if previous_id != current_active_id else "builtin"
        if target != "builtin":
            try:
                if (
                    not (self._bundle_dir(target) / "index.html").is_file()
                    or not self.bundle_supports_host(target)
                ):
                    target = "builtin"
            except UiBundleError:
                target = "builtin"
        self._write_pointer(target, current_active_id)
        self._prune_old_bundles()
        return self.status()


def _strip_ui_tag_prefix(tag: str) -> str:
    raw = str(tag or "").strip()
    if raw.lower().startswith(UI_RELEASE_TAG_PREFIX):
        return raw[len(UI_RELEASE_TAG_PREFIX):].lstrip("vV")
    return raw.lstrip("vV")


def _normalize_ui_version(raw: Any) -> str:
    """Normalize a UI version string for equality comparison (SemVer ignores +build)."""
    version = _strip_ui_tag_prefix(str(raw or ""))
    return version.split("+", 1)[0].strip()


def _select_ui_zip_asset(
    release: dict[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]:
    assets = release.get("assets")
    if not isinstance(assets, list):
        return None, None, None
    zips = [a for a in assets if isinstance(a, dict) and str(a.get("name") or "").lower().endswith(".zip")]
    if not zips:
        return None, None, None
    preferred = next((a for a in zips if "ui" in str(a.get("name") or "").lower()), zips[0])
    zip_name = str(preferred.get("name") or "")
    sha_asset = next(
        (
            a for a in assets
            if isinstance(a, dict)
            and str(a.get("name") or "").lower() in {f"{zip_name.lower()}.sha256", "sha256sums.txt"}
        ),
        None,
    )
    manifest_name = f"{zip_name.rsplit('.', 1)[0].lower()}.manifest.json"
    manifest_asset = next(
        (
            a for a in assets
            if isinstance(a, dict) and str(a.get("name") or "").lower() == manifest_name
        ),
        None,
    )
    return preferred, sha_asset, manifest_asset


def _parse_sha256_text(text: str, filename: str) -> str:
    lower_name = filename.lower()
    for line in text.splitlines():
        if lower_name and lower_name in line.lower():
            m = _SHA256_RE.search(line)
            if m:
                return m.group(1).lower()
    m = _SHA256_RE.search(text)
    return m.group(1).lower() if m else ""


class UiBundleRemoteUpdater:
    """Checks `ui-v*` releases and downloads/installs them with conflict safety.

    Uses injected release-fetcher and version comparator callables so services
    remain decoupled (zero service -> service imports).
    """

    def __init__(
        self,
        manager: UiBundleManager,
        *,
        config_state: Callable[[], dict[str, Any]],
        fetch_release: Callable[..., Awaitable[tuple[dict[str, Any], dict[str, Any]]]],
        is_newer: Callable[[str, str], bool],
        no_release_error_type: type[Exception] = RuntimeError,
        proxy_url: Callable[[], str] = lambda: "",
        mirrors: Callable[[], Any | None] = lambda: None,
    ) -> None:
        self._manager = manager
        self._config_state = config_state
        self._fetch_release = fetch_release
        self._is_newer = is_newer
        self._no_release_error_type = no_release_error_type
        self._proxy_url = proxy_url
        self._mirrors = mirrors
        self._task: asyncio.Task[None] | None = None
        self._last_check: dict[str, Any] | None = None
        self._last_check_fp: str = ""
        self._last_check_incompat_code: str = ""
        self._cache = UiBundleRemoteCache(manager.bundles_root)
        self._inflight_checks: dict[bool, asyncio.Task[tuple[dict[str, Any], str, str]]] = {}
        self._state: dict[str, Any] = {
            "state": "idle",
            "version": "",
            "tag_name": "",
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "mirror_used": "",
            "installed_id": "",
            "backup_id": None,
            "auto_applied": False,
            "needs_conflict_confirm": False,
            "modification_report": None,
            "staged_path": "",
            "error_code": None,
            "error": "",
            "last_auto_error": "",
            "updated_at": 0,
        }

    def attach_mirrors(self, getter: Callable[[], Any | None]) -> None:
        self._mirrors = getter

    def _resolve_repo(self) -> tuple[str, bool]:
        app_repo = str(os.getenv("TRPG_UPDATE_REPOSITORY") or DEFAULT_UPDATE_REPOSITORY).strip()
        ui_repo = str(os.getenv("TRPG_UI_UPDATE_REPOSITORY") or "").strip()
        if ui_repo and "/" in ui_repo:
            return ui_repo, ui_repo.lower() == app_repo.lower()
        return app_repo, True

    def _current_ui_version(self, status: dict[str, Any]) -> str:
        raw = str(status.get("active_version") or "").strip()
        if not raw or raw.lower() == "builtin":
            return _FALLBACK_BUILTIN_UI_VERSION
        return _strip_ui_tag_prefix(raw)

    def download_status(self) -> dict[str, Any]:
        payload = dict(self._state)
        payload.pop("staged_path", None)
        return payload

    async def check_update(self, include_prerelease: bool | None = None) -> dict[str, Any]:
        res, _fp, _incompat = await self._check_update_with_meta(include_prerelease=include_prerelease)
        return dict(res)

    async def _check_update_with_meta(
        self,
        include_prerelease: bool | None = None,
    ) -> tuple[dict[str, Any], str, str]:
        if include_prerelease is None:
            cfg = self._config_state() or {}
            resolved_pre = str(cfg.get("update_channel") or "stable") == "preview"
        else:
            resolved_pre = bool(include_prerelease)

        inflight = self._inflight_checks.get(resolved_pre)
        if inflight is not None and not inflight.done():
            res, fp, incompat = await asyncio.shield(inflight)
            return dict(res), fp, incompat

        task = asyncio.create_task(
            self._perform_check_update(resolved_pre),
            name=f"ui-bundle-check-{resolved_pre}",
        )
        self._inflight_checks[resolved_pre] = task
        try:
            res, fp, incompat = await task
            return dict(res), fp, incompat
        finally:
            if self._inflight_checks.get(resolved_pre) is task:
                self._inflight_checks.pop(resolved_pre, None)

    async def _perform_check_update(self, include_prerelease: bool) -> tuple[dict[str, Any], str, str]:
        status = self._manager.status()
        current_version = self._current_ui_version(status)
        repo, require_ui_prefix = self._resolve_repo()
        if not repo or "/" not in repo:
            return (
                {
                    "ok": False,
                    "error_code": "ui_update_repo_invalid",
                    "error": "UI update repository is invalid",
                    "current_version": current_version,
                    "update_available": False,
                    "repository": repo,
                    "tag_prefix": UI_RELEASE_TAG_PREFIX if require_ui_prefix else "v",
                },
                "",
                "",
            )

        channel = "preview" if include_prerelease else "stable"

        try:
            release, check_source = await self._fetch_release(
                self._mirrors(),
                repo,
                include_prerelease,
                proxy_url=self._proxy_url(),
                require_ui_prefix=require_ui_prefix,
            )
        except Exception as exc:
            if isinstance(exc, self._no_release_error_type):
                res = {
                    "ok": True,
                    "current_version": current_version,
                    "active_id": status.get("active_id"),
                    "repository": repo,
                    "channel": channel,
                    "tag_prefix": UI_RELEASE_TAG_PREFIX if require_ui_prefix else "v",
                    "update_available": False,
                    "no_release": True,
                    "has_local_modifications": bool(status.get("modification_check", {}).get("dirty")),
                    "download": self.download_status(),
                }
                self._last_check = res
                self._last_check_fp = ""
                self._last_check_incompat_code = ""
                return res, "", ""
            logger.warning("Remote UI bundle update check failed: %s", exc)
            return (
                {
                    "ok": False,
                    "error_code": "ui_update_check_failed",
                    "error": str(exc),
                    "current_version": current_version,
                    "repository": repo,
                    "update_available": False,
                },
                "",
                "",
            )

        tag_name = str(release.get("tag_name") or "")
        latest_version = _strip_ui_tag_prefix(tag_name)
        normalized_latest = _normalize_ui_version(latest_version)
        zip_asset, sha_asset, manifest_asset = _select_ui_zip_asset(release)
        zip_fp = _asset_fingerprint(zip_asset)
        # A build already installed locally (e.g. after switching back to builtin) must not be
        # reported as a new update, otherwise auto-sync would download and re-activate it.
        installed_bundle_id = next(
            (
                str(bundle.get("id") or "")
                for bundle in status.get("bundles", [])
                if str(bundle.get("id") or "") != "builtin"
                and not str(bundle.get("id") or "").startswith("custom-backup-")
                and str(bundle.get("source") or "") != "backup"
                and _normalize_ui_version(bundle.get("version")) == normalized_latest
            ),
            "",
        )
        remote_is_newer = bool(zip_asset) and self._is_newer(latest_version, current_version)
        candidate_update = remote_is_newer and not installed_bundle_id

        min_app_version = ""
        manifest_contract_version: int | None = None
        incompat_code = ""
        if candidate_update and manifest_asset is not None:
            manifest_url = str(manifest_asset.get("browser_download_url") or "")
            manifest_fp = _asset_fingerprint(manifest_asset)
            if manifest_url:
                cached = self._cache.get_manifest(repo, tag_name, manifest_fp)
                if cached is not None:
                    min_app_version, manifest_contract_version = cached
                else:
                    try:
                        manifest_payload = json.loads(await self._fetch_text_with_fallback(manifest_url))
                        if not isinstance(manifest_payload, dict):
                            raise ValueError("remote UI manifest payload must be a JSON object")
                        parsed_min_app = _manifest_min_app_version(manifest_payload)
                        parsed_contract = _manifest_api_contract_version(manifest_payload)
                        min_app_version = parsed_min_app
                        manifest_contract_version = parsed_contract
                        self._cache.put_manifest(
                            repo,
                            tag_name,
                            manifest_fp,
                            min_app_version,
                            manifest_contract_version,
                        )
                    except Exception as exc:
                        logger.warning(
                            "Remote UI bundle manifest check failed; relying on install-time gate: %s",
                            exc,
                        )
        elif installed_bundle_id:
            min_app_version = self._manager.bundle_min_app_version(installed_bundle_id)

        if installed_bundle_id:
            if remote_is_newer:
                host_supports_bundle = self._manager.bundle_supports_host(installed_bundle_id)
                if not host_supports_bundle:
                    incompat_code = (
                        "HOST_VERSION_TOO_OLD"
                        if not self._manager.supports_min_app_version(min_app_version)
                        else "INCOMPATIBLE_API_CONTRACT"
                    )
            else:
                host_supports_bundle = True
        else:
            min_app_supported = self._manager.supports_min_app_version(min_app_version)
            contract_supported = (
                manifest_contract_version is None
                or manifest_contract_version <= self._manager.api_contract_version
            )
            if not min_app_supported:
                host_supports_bundle = False
                incompat_code = "HOST_VERSION_TOO_OLD"
            elif not contract_supported:
                host_supports_bundle = False
                incompat_code = "INCOMPATIBLE_API_CONTRACT"
            elif candidate_update:
                persisted_error = self._cache.get_incompatible_error(
                    repo,
                    tag_name,
                    zip_fp,
                    app_version=self._manager.app_version,
                    api_contract_version=self._manager.api_contract_version,
                )
                if persisted_error:
                    host_supports_bundle = False
                    incompat_code = persisted_error
                else:
                    host_supports_bundle = True
            else:
                host_supports_bundle = True

        update_available = candidate_update and host_supports_bundle
        res = {
            "ok": True,
            "current_version": current_version,
            "active_id": status.get("active_id"),
            "repository": repo,
            "channel": channel,
            "tag_prefix": UI_RELEASE_TAG_PREFIX if require_ui_prefix else "v",
            "update_available": update_available,
            "no_release": False,
            "latest_version": latest_version,
            "tag_name": tag_name,
            "release_name": str(release.get("name") or tag_name),
            "release_notes": str(release.get("body") or ""),
            "release_url": str(release.get("html_url") or f"https://github.com/{repo}/releases"),
            "published_at": str(release.get("published_at") or ""),
            "prerelease": bool(release.get("prerelease")),
            "asset_name": str(zip_asset.get("name") or "") if zip_asset else "",
            "asset_url": str(zip_asset.get("browser_download_url") or "") if zip_asset else "",
            "asset_size": int(zip_asset.get("size") or 0) if zip_asset else 0,
            "sha256_url": str(sha_asset.get("browser_download_url") or "") if sha_asset else "",
            "min_app_version": min_app_version,
            "host_supports_bundle": host_supports_bundle,
            "has_local_modifications": bool(status.get("modification_check", {}).get("dirty")),
            "check_source": check_source,
            "download": self.download_status(),
        }
        self._last_check = res
        self._last_check_fp = zip_fp
        self._last_check_incompat_code = incompat_code
        return res, zip_fp, incompat_code

    async def start_download(self, *, on_conflict: str = "prompt", silent: bool = False) -> dict[str, Any]:
        if self._task is not None and not self._task.done():
            return {"ok": True, "already_running": True, "download": self.download_status()}

        check = self._last_check
        asset_fp = self._last_check_fp
        incompat_code = self._last_check_incompat_code
        if not check or not check.get("ok") or not check.get("asset_url"):
            check, asset_fp, incompat_code = await self._check_update_with_meta()
        if not check.get("ok") or not check.get("asset_url"):
            raise UiBundleError(
                "NO_REMOTE_UI_RELEASE",
                str(check.get("error") or "No downloadable remote UI bundle release available"),
                status=404,
            )

        repo_name = str(check.get("repository") or "")
        tag_name = str(check.get("tag_name") or "")
        persisted_error = self._cache.get_incompatible_error(
            repo_name,
            tag_name,
            asset_fp,
            app_version=self._manager.app_version,
            api_contract_version=self._manager.api_contract_version,
        )
        if check.get("host_supports_bundle") is False or persisted_error:
            code = persisted_error or incompat_code or "HOST_VERSION_TOO_OLD"
            raise UiBundleError(
                code,
                f"UI bundle {tag_name or check.get('latest_version') or ''} is incompatible with this host",
                status=409,
                details={
                    "min_app_version": str(check.get("min_app_version") or ""),
                    "host_app_version": self._manager.app_version,
                    "host_api_contract_version": self._manager.api_contract_version,
                },
            )

        if on_conflict == "prompt" and self._restore_staged_conflict(check, asset_fp):
            return {"ok": True, "download": self.download_status()}

        self._state.update(
            state="downloading",
            version=str(check.get("latest_version") or ""),
            tag_name=tag_name,
            downloaded_bytes=0,
            total_bytes=int(check.get("asset_size") or 0),
            mirror_used="",
            installed_id="",
            backup_id=None,
            auto_applied=False,
            needs_conflict_confirm=False,
            modification_report=None,
            staged_path="",
            error_code=None,
            error="",
            updated_at=int(time.time()),
        )
        self._task = asyncio.create_task(
            self._run_download(
                dict(check),
                on_conflict=on_conflict,
                silent=silent,
                asset_fingerprint=asset_fp,
            ),
            name="ui-bundle-remote-download",
        )
        return {"ok": True, "download": self.download_status()}

    async def _fetch_text_with_fallback(self, url: str) -> str:
        mirrors = self._mirrors()
        if mirrors is not None:
            res = await mirrors.fetch_github_url(url, binary=False, max_bytes=8192, resolve=False)
            if res.ok and isinstance(res.data, str) and res.data.strip():
                return res.data
        timeout = small_fetch_timeout()
        proxy = self._proxy_url()
        kwargs = {"proxy": proxy} if proxy else {}
        async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": "DiceFrame UI updater"}) as session:
            async with session.get(url, **kwargs) as resp:
                if resp.status >= 400:
                    raise RuntimeError(f"HTTP {resp.status} fetching UI bundle checksum")
                return await resp.text()

    def _record_download_progress(self, done: int, total: int) -> None:
        self._state["downloaded_bytes"] = max(
            int(self._state.get("downloaded_bytes") or 0),
            int(done or 0),
        )
        if total and not self._state.get("total_bytes"):
            self._state["total_bytes"] = int(total)

    async def _download_direct(self, url: str, target: Path) -> None:
        timeout = ui_bundle_direct_timeout()
        proxy = self._proxy_url()
        kwargs = {"proxy": proxy} if proxy else {}
        downloaded = 0
        async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": "DiceFrame UI updater"}) as session:
            async with session.get(url, **kwargs) as resp:
                if resp.status >= 400:
                    raise RuntimeError(f"HTTP {resp.status} downloading UI bundle")
                if resp.content_length and not self._state.get("total_bytes"):
                    self._state["total_bytes"] = int(resp.content_length)
                with target.open("wb") as fh:
                    async for chunk in resp.content.iter_chunked(65536):
                        downloaded += len(chunk)
                        if downloaded > MAX_UI_BUNDLE_BYTES:
                            raise UiBundleError("BUNDLE_SIZE_INVALID", "UI bundle exceeds size limit", status=413)
                        fh.write(chunk)
                        self._record_download_progress(downloaded, 0)

    async def _run_download(
        self,
        check: dict[str, Any],
        *,
        on_conflict: str,
        silent: bool = False,
        asset_fingerprint: str = "",
    ) -> None:
        dl_dir = self._manager.bundles_root / ".downloads"
        dl_dir.mkdir(parents=True, exist_ok=True)
        asset_name = Path(str(check.get("asset_name") or "ui-bundle.zip")).name
        tag_name = str(check.get("tag_name") or "")
        repo_name = str(check.get("repository") or "")
        partial = dl_dir / f"{asset_name}.part"
        staged = dl_dir / f"staged-{int(time.time())}-{asset_name}"
        asset_url = str(check.get("asset_url") or "")
        sha_url = str(check.get("sha256_url") or "")
        mirrors = self._mirrors()
        try:
            expected_sha = ""
            if sha_url:
                sha_text = await self._fetch_text_with_fallback(sha_url)
                expected_sha = _parse_sha256_text(sha_text, asset_name)
                if not expected_sha:
                    raise UiBundleError("CHECKSUM_INVALID", "Published UI bundle SHA-256 file is empty or invalid", status=400)

            def on_progress(done: int, total: int) -> None:
                self._record_download_progress(done, total)

            if mirrors is not None:
                res = await mirrors.download_to_file(
                    asset_url,
                    partial,
                    max_bytes=MAX_UI_BUNDLE_BYTES,
                    on_progress=on_progress,
                    resolve=False,
                )
                if not res.ok:
                    raise RuntimeError(res.error or "Mirror download failed")
                self._state["mirror_used"] = str(res.mirror_name or "")
            else:
                await self._download_direct(asset_url, partial)
                self._state["mirror_used"] = "GitHub"

            expected_size = int(check.get("asset_size") or 0)
            actual_size = partial.stat().st_size if partial.exists() else 0
            if expected_size > 0 and actual_size != expected_size:
                raise UiBundleError(
                    "BUNDLE_SIZE_MISMATCH",
                    f"Downloaded UI bundle size mismatch: expected {expected_size}, got {actual_size}",
                    status=400,
                )
            self._record_download_progress(actual_size, 0)
            self._state["state"] = "verifying"
            raw = partial.read_bytes()
            if expected_sha:
                actual_sha = hashlib.sha256(raw).hexdigest().lower()
                if actual_sha != expected_sha:
                    raise UiBundleError("CHECKSUM_MISMATCH", "Downloaded UI bundle SHA-256 mismatch", status=400)

            partial.replace(staged)
            try:
                result = self._manager.install_zip(raw, on_conflict=on_conflict)
            except UiBundleError as exc:
                if exc.code == "LOCAL_MODIFICATIONS_DETECTED":
                    if repo_name and tag_name and asset_fingerprint:
                        self._cache.put_staged_conflict(repo_name, tag_name, asset_fingerprint, staged)
                    self._state.update(
                        state="conflict",
                        auto_applied=False,
                        needs_conflict_confirm=True,
                        modification_report=exc.details.get("modification_check") or exc.details.get("modification_report"),
                        staged_path=str(staged),
                        error_code=exc.code,
                        error="",
                        updated_at=int(time.time()),
                    )
                    return
                if exc.code in {"INCOMPATIBLE_API_CONTRACT", "HOST_VERSION_TOO_OLD"} and tag_name:
                    self._cache.put_incompatible(
                        repo_name,
                        tag_name,
                        asset_fingerprint,
                        app_version=self._manager.app_version,
                        api_contract_version=self._manager.api_contract_version,
                        error_code=exc.code,
                    )
                staged.unlink(missing_ok=True)
                raise

            staged.unlink(missing_ok=True)
            self._cache.clear_staged_conflict(remove_file=True)
            self._state.update(
                state="done",
                installed_id=str(result.get("installed_id") or ""),
                backup_id=result.get("backup_id"),
                auto_applied=bool(silent),
                needs_conflict_confirm=False,
                modification_report=None,
                staged_path="",
                error_code=None,
                error="",
                last_auto_error="",
                updated_at=int(time.time()),
            )
            if silent:
                logger.info(
                    "UI bundle hot-updated silently: version=%s id=%s mirror=%s",
                    self._state.get("version"),
                    self._state.get("installed_id"),
                    self._state.get("mirror_used") or "direct",
                )
        except Exception as exc:
            logger.warning("Remote UI bundle download/install failed (silent=%s): %s", silent, exc)
            partial.unlink(missing_ok=True)
            code = exc.code if isinstance(exc, UiBundleError) else "DOWNLOAD_FAILED"
            if silent:
                self._state.update(
                    state="idle",
                    auto_applied=False,
                    error_code=code,
                    error="",
                    last_auto_error=str(exc),
                    needs_conflict_confirm=False,
                    updated_at=int(time.time()),
                )
            else:
                self._state.update(
                    state="failed",
                    auto_applied=False,
                    error_code=code,
                    error=str(exc),
                    needs_conflict_confirm=False,
                    updated_at=int(time.time()),
                )

    def _restore_staged_conflict(self, check: dict[str, Any], asset_fp: str) -> bool:
        repo_name = str(check.get("repository") or "")
        tag_name = str(check.get("tag_name") or "")
        staged_existing = self._cache.get_staged_conflict(repo_name, tag_name, asset_fp)
        if staged_existing is None:
            return False
        status = self._manager.status()
        if not bool(status.get("modification_check", {}).get("dirty")):
            self._cache.clear_staged_conflict(remove_file=True)
            return False
        self._state.update(
            state="conflict",
            version=str(check.get("latest_version") or ""),
            tag_name=tag_name,
            auto_applied=False,
            needs_conflict_confirm=True,
            modification_report=status.get("modification_check"),
            staged_path=str(staged_existing),
            error_code="LOCAL_MODIFICATIONS_DETECTED",
            error="",
            updated_at=int(time.time()),
        )
        return True

    async def auto_sync_once(self) -> str:
        """Check for newer UI bundle and silently force-apply unless local checksums are dirty."""
        if self._task is not None and not self._task.done():
            return "busy"
        check, asset_fp, _incompat_code = await self._check_update_with_meta()
        if not check.get("ok"):
            self._state["last_auto_error"] = str(check.get("error") or "update check failed")
            return "retryable_error"
        if not check.get("update_available") or not check.get("asset_url"):
            if check.get("host_supports_bundle") is False:
                return "incompatible"
            return "up_to_date"

        tag_name = str(check.get("tag_name") or "")
        if (
            self._state.get("state") == "conflict"
            and self._state.get("tag_name") == tag_name
            and str(self._state.get("staged_path") or "")
            and Path(str(self._state["staged_path"])).is_file()
        ):
            return "conflict"

        if self._restore_staged_conflict(check, asset_fp):
            return "conflict"

        try:
            await self.start_download(on_conflict="prompt", silent=True)
            if self._task is not None:
                await self._task
        except Exception as exc:
            logger.warning("Silent UI bundle auto-sync failed: %s", exc)
            self._state["last_auto_error"] = str(exc)
            return "retryable_error"

        state = str(self._state.get("state") or "idle")
        if state == "done":
            return "applied"
        if state == "conflict":
            return "conflict"
        if self._state.get("error_code") in {"INCOMPATIBLE_API_CONTRACT", "HOST_VERSION_TOO_OLD"}:
            return "incompatible"
        return "retryable_error"

    async def background_sync_loop(
        self,
        *,
        initial_delay: float = AUTO_SYNC_INITIAL_DELAY_SEC,
        interval: float = AUTO_SYNC_INTERVAL_SEC,
        retry_delays: tuple[float, ...] = AUTO_SYNC_RETRY_BACKOFFS,
    ) -> None:
        """Background silent UI bundle auto-sync loop with exponential retry backoff."""
        await asyncio.sleep(max(0.0, initial_delay))
        retry_attempt = 0
        while True:
            try:
                outcome = await self.auto_sync_once()
                if outcome == "retryable_error" and retry_attempt < len(retry_delays):
                    delay = retry_delays[retry_attempt]
                    retry_attempt += 1
                    logger.info("Silent UI bundle auto-sync will retry in %.0fs (attempt %d/%d)", delay, retry_attempt, len(retry_delays))
                    await asyncio.sleep(delay)
                    continue
                retry_attempt = 0
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Unexpected error in UI bundle auto-sync loop")
                retry_attempt = 0
            await asyncio.sleep(max(1.0, interval))

    def apply_staged(self, *, on_conflict: str = "backup_and_replace") -> dict[str, Any]:
        staged_raw = str(self._state.get("staged_path") or "")
        staged = Path(staged_raw) if staged_raw else None
        if not staged or not staged.is_file():
            raise UiBundleError("NO_STAGED_BUNDLE", "No staged UI bundle waiting for activation", status=404)
        payload = staged.read_bytes()
        result = self._manager.install_zip(payload, on_conflict=on_conflict)
        staged.unlink(missing_ok=True)
        self._cache.clear_staged_conflict(remove_file=False)
        self._state.update(
            state="done",
            installed_id=str(result.get("installed_id") or ""),
            backup_id=result.get("backup_id"),
            needs_conflict_confirm=False,
            modification_report=None,
            staged_path="",
            error="",
            updated_at=int(time.time()),
        )
        return {**result, "download": self.download_status()}

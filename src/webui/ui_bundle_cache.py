"""Persistent remote-check cache for UI bundle hot-updates (ADR-0018).

Stores bounded, non-authoritative metadata under
``<host_data_dir>/ui_bundles/.remote_cache.json`` so up-to-date, incompatible,
or locally-modified hosts do not repeatedly download the same GitHub Release
manifests or archives across 6-hour polls and restarts.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import re
import secrets
import time
from typing import Any

logger = logging.getLogger("trpg")

REMOTE_CACHE_FILE = ".remote_cache.json"
REMOTE_CACHE_SCHEMA_VERSION = 1
MAX_REMOTE_CACHE_ENTRIES = 32
_MIN_APP_VERSION_RE = re.compile(r"^\d+(?:\.\d+){1,3}(?:-[0-9A-Za-z.]+)?$")


def parse_manifest_min_app_version(manifest: dict[str, Any]) -> str:
    """Validate optional ``min_app_version`` from a local or remote UI manifest."""
    raw = manifest.get("min_app_version")
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise ValueError("min_app_version must be a string")
    normalized = raw.strip().lstrip("vV")
    if not normalized:
        return ""
    if _MIN_APP_VERSION_RE.fullmatch(normalized) is None:
        raise ValueError(f"invalid min_app_version: {raw!r}")
    return normalized


def parse_manifest_api_contract_version(manifest: dict[str, Any]) -> int | None:
    """Validate optional ``api_contract_version`` from a local or remote UI manifest."""
    raw = manifest.get("api_contract_version")
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        raise ValueError(f"invalid api_contract_version: {raw!r}")
    return raw


def asset_fingerprint(asset: dict[str, Any] | None) -> str:
    """Stable fingerprint of one GitHub Release asset for cache invalidation."""
    if not isinstance(asset, dict):
        return ""
    url = str(asset.get("browser_download_url") or "").strip()
    if not url:
        return ""
    asset_id = str(asset.get("id") or "").strip()
    updated_at = str(asset.get("updated_at") or "").strip()
    raw_size = asset.get("size", 0)
    size = raw_size if isinstance(raw_size, int) and not isinstance(raw_size, bool) else 0
    return f"{url}|{asset_id}|{updated_at}|{size}"


def remote_cache_key(repo: str, tag_name: str) -> str:
    return f"{repo.strip().lower()}|{tag_name.strip()}"


def _prune_bucket(
    bucket: dict[str, dict[str, Any]],
    *,
    timestamp_field: str,
) -> dict[str, dict[str, Any]]:
    if len(bucket) <= MAX_REMOTE_CACHE_ENTRIES:
        return bucket
    ordered = sorted(
        bucket.items(),
        key=lambda item: (
            item[1].get(timestamp_field)
            if isinstance(item[1].get(timestamp_field), int)
            and not isinstance(item[1].get(timestamp_field), bool)
            else 0
        ),
        reverse=True,
    )
    return dict(ordered[:MAX_REMOTE_CACHE_ENTRIES])


class UiBundleRemoteCache:
    """Fail-safe disk + memory cache for remote UI manifest & compatibility facts."""

    def __init__(self, bundles_root: Path) -> None:
        self._bundles_root = Path(bundles_root)
        self._manifests: dict[str, dict[str, Any]] = {}
        self._incompatible: dict[str, dict[str, Any]] = {}
        self._staged_conflict: dict[str, Any] | None = None
        self._loaded = False

    @property
    def path(self) -> Path:
        return self._bundles_root / REMOTE_CACHE_FILE

    def _read_disk(self) -> dict[str, Any]:
        empty: dict[str, Any] = {
            "manifests": {},
            "incompatible": {},
            "staged_conflict": None,
        }
        if not self.path.is_file():
            return empty
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return empty
        if not isinstance(raw, dict) or raw.get("schema_version") != REMOTE_CACHE_SCHEMA_VERSION:
            return empty
        manifests_raw = raw.get("manifests")
        incompat_raw = raw.get("incompatible")
        staged_raw = raw.get("staged_conflict")
        return {
            "manifests": (
                {str(k): dict(v) for k, v in manifests_raw.items() if isinstance(k, str) and isinstance(v, dict)}
                if isinstance(manifests_raw, dict)
                else {}
            ),
            "incompatible": (
                {str(k): dict(v) for k, v in incompat_raw.items() if isinstance(k, str) and isinstance(v, dict)}
                if isinstance(incompat_raw, dict)
                else {}
            ),
            "staged_conflict": dict(staged_raw) if isinstance(staged_raw, dict) else None,
        }

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        disk = self._read_disk()
        self._manifests = disk["manifests"]
        self._incompatible = disk["incompatible"]
        self._staged_conflict = disk["staged_conflict"]
        self._loaded = True

    def _write_disk(self, payload_data: dict[str, Any]) -> None:
        payload: dict[str, Any] = {
            "schema_version": REMOTE_CACHE_SCHEMA_VERSION,
            "manifests": _prune_bucket(payload_data["manifests"], timestamp_field="cached_at"),
            "incompatible": _prune_bucket(payload_data["incompatible"], timestamp_field="recorded_at"),
        }
        if isinstance(payload_data.get("staged_conflict"), dict):
            payload["staged_conflict"] = payload_data["staged_conflict"]
        tmp = self.path.with_name(
            f".{REMOTE_CACHE_FILE}.{os.getpid()}.{time.time_ns()}.{secrets.token_hex(4)}.tmp"
        )
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            logger.debug("Ignoring UI remote cache write failure: %s", exc)

    def get_manifest(
        self,
        repo: str,
        tag_name: str,
        fingerprint: str,
    ) -> tuple[str, int | None] | None:
        if not tag_name or not fingerprint:
            return None
        self._ensure_loaded()
        key = remote_cache_key(repo, tag_name)
        entry = self._manifests.get(key)
        if not isinstance(entry, dict) or entry.get("fingerprint") != fingerprint:
            return None
        try:
            min_app_version = parse_manifest_min_app_version(entry)
            contract_version = parse_manifest_api_contract_version(entry)
        except ValueError:
            return None
        return min_app_version, contract_version

    def put_manifest(
        self,
        repo: str,
        tag_name: str,
        fingerprint: str,
        min_app_version: str,
        api_contract_version: int | None,
    ) -> None:
        if not tag_name or not fingerprint:
            return
        self._ensure_loaded()
        key = remote_cache_key(repo, tag_name)
        entry: dict[str, Any] = {
            "fingerprint": fingerprint,
            "min_app_version": min_app_version,
            "cached_at": int(time.time()),
        }
        if api_contract_version is not None:
            entry["api_contract_version"] = api_contract_version
        self._manifests[key] = entry
        disk = self._read_disk()
        disk["manifests"][key] = entry
        self._write_disk(disk)

    def get_incompatible_error(
        self,
        repo: str,
        tag_name: str,
        fingerprint: str,
        *,
        app_version: str,
        api_contract_version: int,
    ) -> str:
        """Return persisted incompatible error_code for this exact host & asset, or ``""``."""
        if not tag_name or not fingerprint:
            return ""
        self._ensure_loaded()
        key = remote_cache_key(repo, tag_name)
        entry = self._incompatible.get(key)
        if not isinstance(entry, dict):
            return ""
        same_host = (
            entry.get("app_version") == app_version
            and entry.get("api_contract_version") == api_contract_version
        )
        same_asset = entry.get("fingerprint") == fingerprint
        if not (same_host and same_asset):
            return ""
        code = str(entry.get("error_code") or "").strip()
        return code if code in {"HOST_VERSION_TOO_OLD", "INCOMPATIBLE_API_CONTRACT"} else "INCOMPATIBLE_API_CONTRACT"

    def put_incompatible(
        self,
        repo: str,
        tag_name: str,
        fingerprint: str,
        *,
        app_version: str,
        api_contract_version: int,
        error_code: str,
    ) -> None:
        if not tag_name or not fingerprint:
            return
        self._ensure_loaded()
        key = remote_cache_key(repo, tag_name)
        entry: dict[str, Any] = {
            "fingerprint": fingerprint,
            "app_version": app_version,
            "api_contract_version": api_contract_version,
            "error_code": error_code,
            "recorded_at": int(time.time()),
        }
        self._incompatible[key] = entry
        disk = self._read_disk()
        disk["incompatible"][key] = entry
        self._write_disk(disk)

    def get_staged_conflict(
        self,
        repo: str,
        tag_name: str,
        fingerprint: str,
    ) -> Path | None:
        """Return existing staged conflict archive path if it matches the exact release asset."""
        if not tag_name or not fingerprint:
            return None
        self._ensure_loaded()
        entry = self._staged_conflict
        if not isinstance(entry, dict):
            return None
        if (
            entry.get("key") != remote_cache_key(repo, tag_name)
            or entry.get("fingerprint") != fingerprint
        ):
            return None
        filename = str(entry.get("staged_file") or "").strip()
        if not filename or "/" in filename or "\\" in filename or filename in {".", ".."}:
            return None
        dl_dir = (self._bundles_root / ".downloads").resolve()
        candidate = (dl_dir / filename).resolve()
        if dl_dir not in candidate.parents or not candidate.is_file():
            return None
        return candidate

    def put_staged_conflict(
        self,
        repo: str,
        tag_name: str,
        fingerprint: str,
        staged_path: Path,
    ) -> None:
        if not tag_name or not fingerprint:
            return
        self._ensure_loaded()
        previous = self._staged_conflict
        new_name = staged_path.name
        if isinstance(previous, dict):
            old_name = str(previous.get("staged_file") or "").strip()
            if old_name and old_name != new_name and "/" not in old_name and "\\" not in old_name:
                old_file = self._bundles_root / ".downloads" / old_name
                try:
                    old_file.unlink(missing_ok=True)
                except OSError:
                    pass
        entry = {
            "key": remote_cache_key(repo, tag_name),
            "fingerprint": fingerprint,
            "staged_file": new_name,
            "recorded_at": int(time.time()),
        }
        self._staged_conflict = entry
        disk = self._read_disk()
        disk["staged_conflict"] = entry
        self._write_disk(disk)

    def clear_staged_conflict(self, *, remove_file: bool = False) -> None:
        self._ensure_loaded()
        previous = self._staged_conflict
        if remove_file and isinstance(previous, dict):
            old_name = str(previous.get("staged_file") or "").strip()
            if old_name and "/" not in old_name and "\\" not in old_name:
                try:
                    (self._bundles_root / ".downloads" / old_name).unlink(missing_ok=True)
                except OSError:
                    pass
        if self._staged_conflict is None and not self.path.is_file():
            return
        self._staged_conflict = None
        disk = self._read_disk()
        if disk.get("staged_conflict") is None:
            return
        disk["staged_conflict"] = None
        self._write_disk(disk)

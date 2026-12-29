"""Bounded, revisioned Creator Studio project storage.

The store is an authoring workspace, not a second content authority.  It keeps
small source files and provenance so the existing world/adventure/card owners
can later validate and export a selected revision.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import secrets
import threading
import time
import weakref
import zipfile
from collections import OrderedDict
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from src.creator.manuscript import (
    CompileResult, adventure_structure, compile_project, is_manuscript_path, manuscript_paths,
)
from src.localization.messages import t


_PROJECT_ID_RE = re.compile(r"^project-[a-zA-Z0-9_-]{8,48}$")
_MAX_PROJECTS = 256
_MAX_FILES = 2048
_MAX_FILE_BYTES = 256 * 1024
_MAX_TOTAL_BYTES = 4 * 1024 * 1024
# Undo history keeps the previous content of changed files, bounded per project.
_MAX_HISTORY_ENTRIES = 128
_MAX_HISTORY_BYTES = 256 * 1024
PROJECT_INDEX_LIMIT = 8
PROJECT_RANGE_CHARS = 2800
_PROJECT_PAGE_JSON_CHARS = 3500
_SECRET_NAME_RE = re.compile(r"(^|/)(?:\.env(?:\.|$)|id_rsa|id_ed25519|secrets?\.json|credentials?\.json)$", re.I)
_MANUSCRIPT_ONLY = "稿件工具只能写入 manuscript/ 下的 .md 文件"
# One corrupt-store message per context: a write path may say it refuses to
# keep writing, while a read-only listing must not imply it attempted a write.
_CORRUPT_STORE = "Creator 工程存储损坏，已拒绝继续写入"
_CORRUPT_STORE_READ_ONLY = "Creator 工程存储损坏，无法读取"
_PROJECT_NAME_INVALID = "Creator 工程名称不能为空且不能超过 160 个字符"
_REVISION_INVALID = "expected_revision 必须是非负整数"
# Windows antivirus/indexers can hold a freshly written temp file briefly; a
# few short retries absorb that transient PermissionError without hiding a
# genuinely persistent failure.
_REPLACE_ATTEMPTS = 4
_REPLACE_RETRY_DELAY_SECONDS = 0.015


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _project_locale(files: dict[str, str]) -> str:
    """Locale for manuscript compilation, taken from the package metadata."""
    raw = files.get("plugin.json")
    if isinstance(raw, str):
        try:
            manifest = json.loads(raw)
        except json.JSONDecodeError:
            manifest = None
        if isinstance(manifest, dict):
            declared = str(manifest.get("default_locale") or "").strip()
            if declared:
                return declared
    return "zh-CN"


def _compiled_files(files: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """Return the files the package build should use.

    Manuscript projects compile to ``adventures/**`` here, so stored project
    files stay prose-only. Projects without ``manuscript/`` sources pass
    through unchanged, keeping legacy pack projects on their existing path.
    """
    result = _compile_cached(files, _project_locale(files))
    if not result.ok:
        return {}, result.errors
    return result.files, []


# Compile is pure and deterministic, so one publish (validate -> build ->
# submission) and repeated compile reports can reuse a result keyed by source
# content. Bounded LRU; cached results are shared and must be treated read-only.
_COMPILE_CACHE: "OrderedDict[tuple[str, str], CompileResult]" = OrderedDict()
_COMPILE_CACHE_LOCK = threading.Lock()
_COMPILE_CACHE_MAX = 32


def _compile_cached(files: dict[str, str], locale: str) -> CompileResult:
    # Legacy packs without manuscript sources compile trivially; keep them off
    # the cache so their path stays unchanged and pays no digest cost.
    if not manuscript_paths(files):
        return compile_project(files, locale=locale)
    key = (_digest(files), locale)
    with _COMPILE_CACHE_LOCK:
        hit = _COMPILE_CACHE.get(key)
        if hit is not None:
            _COMPILE_CACHE.move_to_end(key)
            return hit
    result = compile_project(files, locale=locale)
    with _COMPILE_CACHE_LOCK:
        _COMPILE_CACHE[key] = result
        _COMPILE_CACHE.move_to_end(key)
        while len(_COMPILE_CACHE) > _COMPILE_CACHE_MAX:
            _COMPILE_CACHE.popitem(last=False)
    return result


def _file_hash(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _replace_with_retry(source: Path, target: Path) -> None:
    """``os.replace`` with a tiny backoff for transient Windows share locks."""
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt + 1 >= _REPLACE_ATTEMPTS:
                raise
            time.sleep(_REPLACE_RETRY_DELAY_SECONDS)


def _apply_edits(text: str, edits: Any) -> str:
    """Apply non-overlapping code-point range edits to one file."""
    if not isinstance(edits, list) or not 1 <= len(edits) <= 32:
        raise ValueError("edits 必须是 1–32 个区间修改")
    parsed: list[tuple[int, int, str]] = []
    for edit in edits:
        if not isinstance(edit, dict):
            raise ValueError("每个区间修改必须是对象")
        start, end, replacement = edit.get("start"), edit.get("end"), edit.get("replacement")
        if type(start) is not int or type(end) is not int or not isinstance(replacement, str):
            raise ValueError("区间修改需要整数 start/end 和字符串 replacement")
        if not 0 <= start <= end <= len(text):
            raise ValueError("区间修改超出文件范围")
        parsed.append((start, end, replacement))
    parsed.sort(key=lambda item: (item[0], item[1]))
    for previous, current in zip(parsed, parsed[1:]):
        if current[0] < previous[1]:
            raise ValueError("区间修改不得重叠")
    for start, end, replacement in reversed(parsed):
        text = text[:start] + replacement + text[end:]
    return text


def _reference_counts(references: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for reference in references:
        kind = str(reference.get("kind") or "")
        if kind:
            counts[kind] = counts.get(kind, 0) + 1
    return dict(sorted(counts.items()))


def _undo_target(project: dict[str, Any], floor: int) -> int | None:
    """Revision the latest task run started from, or the previous revision.

    Only labelled run checkpoints count: the per-save revision markers that
    ``update`` appends would otherwise shorten undo to a single edit.
    """
    current = int(project.get("revision") or 0)
    for checkpoint in reversed(project.get("checkpoints") or []):
        if not isinstance(checkpoint, dict) or checkpoint.get("label") != "task":
            continue
        revision = checkpoint.get("revision")
        if type(revision) is int and floor <= revision < current:
            return revision
    return current - 1 if current > floor else None


def _trim_history(project: dict[str, Any]) -> None:
    """Keep undo history inside its caps; raise the floor when entries go.

    ``history_floor`` is the oldest revision an undo may target: once any
    entry at revision R is dropped, changes made in R can no longer be
    reverted, so only targets at or above R remain safe (fail closed).
    """
    history = project.get("history") or []
    floor = int(project.get("history_floor") or 0)
    total = sum(len(entry.get("before") or "") for entry in history)
    while history and (len(history) > _MAX_HISTORY_ENTRIES or total > _MAX_HISTORY_BYTES):
        dropped = history.pop(0)
        total -= len(dropped.get("before") or "")
        floor = max(floor, int(dropped.get("revision") or 0))
    project["history"] = history
    project["history_floor"] = floor


class _LockBox:
    """Weak-referenceable wrapper around an RLock for per-project locking."""

    __slots__ = ("lock", "__weakref__")

    def __init__(self) -> None:
        self.lock = threading.RLock()


_STORE_LOCKS_GUARD = threading.Lock()
_STORE_LOCKS: "weakref.WeakValueDictionary[tuple[str, str], _LockBox]" = weakref.WeakValueDictionary()


@contextmanager
def _acquire_scoped_lock(store_key: str, scope: str) -> Iterator[None]:
    key = (store_key, scope)
    with _STORE_LOCKS_GUARD:
        box = _STORE_LOCKS.get(key)
        if box is None:
            box = _LockBox()
            _STORE_LOCKS[key] = box
    with box.lock:
        yield


class CreatorProjectStore:
    def __init__(self, path: Path, *, package_checker: Any = None) -> None:
        self.path = Path(path)
        self._projects_dir = self.path.parent / f"{self.path.stem}.projects"
        self._store_key = str(self._projects_dir.resolve())
        self._summary_cache: dict[str, tuple[tuple[int, int, int], dict[str, Any]]] = {}
        self._summary_cache_lock = threading.Lock()
        # P1-03：可选的"安装前深度校验"回调——输入构建好的 .dfplugin 字节，
        # 返回阻断安装的错误列表（空列表 = 可安装）。由组合根注入与
        # PluginHost 安装完全同源的校验器，Creator 不复制简化校验。
        self._package_checker = package_checker

    @contextmanager
    def _store_lock(self) -> Iterator[None]:
        with _acquire_scoped_lock(self._store_key, "__store__"):
            yield

    @contextmanager
    def _project_lock(self, project_id: str) -> Iterator[None]:
        with _acquire_scoped_lock(self._store_key, project_id):
            yield

    def _project_file(self, project_id: str) -> Path:
        return self._projects_dir / f"{project_id}.json"

    def _write_project_atomic(self, project_id: str, project: dict[str, Any]) -> None:
        self._projects_dir.mkdir(parents=True, exist_ok=True)
        target = self._project_file(project_id)
        payload = {
            "schema_version": 1,
            "project_id": project_id,
            "project": project,
        }
        encoded = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        temp = self._projects_dir / (
            f".{project_id}.{os.getpid()}.{threading.get_ident()}.{secrets.token_hex(4)}.tmp"
        )
        try:
            temp.write_text(encoded, encoding="utf-8")
            _replace_with_retry(temp, target)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
        self._cache_summary_from_project(project_id, project, target)

    def _cache_summary_from_project(
        self, project_id: str, project: dict[str, Any], target: Path
    ) -> None:
        try:
            st = target.stat()
        except OSError:
            return
        summary = self._build_summary(project_id, project)
        with self._summary_cache_lock:
            self._summary_cache[project_id] = ((st.st_ino, st.st_mtime_ns, st.st_size), summary)

    @staticmethod
    def _build_summary(project_id: str, project: dict[str, Any]) -> dict[str, Any]:
        return {
            "owner_id": str(project.get("owner_id") or ""),
            "id": project_id,
            "name": project.get("name", ""),
            "revision": int(project.get("revision", 0)),
            "source": deepcopy(project.get("source") or {}),
            "updated_at": project.get("updated_at", ""),
            "file_count": len(project.get("files") or {}),
        }

    def _ensure_migrated(self) -> None:
        """Idempotently migrate a legacy monolithic projects JSON into per-project files.

        Fail-closed on corrupt or unsupported legacy files. Existing per-project
        files are never overwritten, and the legacy file is preserved as a
        ``.legacy.bak`` backup only after all projects are atomically written.
        """
        if not self.path.exists():
            return
        with self._store_lock():
            if not self.path.exists():
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ValueError(_CORRUPT_STORE) from exc
            if (
                not isinstance(raw, dict)
                or type(raw.get("schema_version")) is not int
                or raw.get("schema_version") != 1
                or not isinstance(raw.get("projects"), dict)
            ):
                raise ValueError("不支持的 Creator 工程存储版本")
            validated: list[tuple[str, dict[str, Any]]] = []
            for raw_id, project in raw["projects"].items():
                pid = self._project_id(raw_id)
                if not isinstance(project, dict):
                    raise ValueError(_CORRUPT_STORE)
                validated.append((pid, project))
            self._projects_dir.mkdir(parents=True, exist_ok=True)
            for pid, project in validated:
                target = self._project_file(pid)
                if not target.exists():
                    self._write_project_atomic(pid, project)
            backup = self.path.with_name(self.path.name + ".legacy.bak")
            if backup.exists():
                backup = self.path.with_name(
                    f"{self.path.name}.legacy.{secrets.token_hex(4)}.bak"
                )
            _replace_with_retry(self.path, backup)

    def _read_project_file(
        self, project_id: str, *, read_only: bool = False
    ) -> dict[str, Any] | None:
        target = self._project_file(project_id)
        if not target.exists():
            return None
        corrupt_message = _CORRUPT_STORE_READ_ONLY if read_only else _CORRUPT_STORE
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(corrupt_message) from exc
        if (
            not isinstance(raw, dict)
            or type(raw.get("schema_version")) is not int
            or raw.get("schema_version") != 1
            or not isinstance(raw.get("project"), dict)
        ):
            raise ValueError("不支持的 Creator 工程存储版本")
        if raw.get("project_id") not in (None, project_id):
            raise ValueError(corrupt_message)
        return raw["project"]

    def _load_owned_project(self, owner_id: str, project_id: str) -> tuple[str, dict[str, Any]]:
        owner = self._owner(owner_id)
        normalized_id = self._project_id(project_id)
        project = self._read_project_file(normalized_id)
        if not isinstance(project, dict) or project.get("owner_id") != owner:
            raise KeyError("Creator 工程不存在")
        return normalized_id, project

    def _iter_project_ids(self) -> list[str]:
        if not self._projects_dir.exists():
            return []
        ids: list[str] = []
        with os.scandir(self._projects_dir) as entries:
            for entry in entries:
                name = entry.name
                if not name.startswith("project-") or not name.endswith(".json"):
                    continue
                if not entry.is_file():
                    continue
                pid = name[:-5]
                if _PROJECT_ID_RE.fullmatch(pid):
                    ids.append(pid)
        return ids

    @staticmethod
    def _owner(owner_id: str) -> str:
        value = str(owner_id or "").strip()
        if not value or len(value) > 200:
            raise PermissionError("Creator 工程需要明确作者身份")
        return value

    @staticmethod
    def _project_id(project_id: str) -> str:
        value = str(project_id or "").strip()
        if not _PROJECT_ID_RE.fullmatch(value):
            raise ValueError("Creator 工程 ID 无效")
        return value

    @staticmethod
    def _file_path(value: str) -> str:
        path = str(value or "").replace("\\", "/").strip("/")
        parts = path.split("/")
        if not path or any(part in {"", ".", ".."} for part in parts) or path.startswith("/") or _SECRET_NAME_RE.search(path):
            raise ValueError("工程文件路径非法或疑似包含凭据")
        if len(path) > 240:
            raise ValueError("工程文件路径过长")
        return path

    @staticmethod
    def _normalize_files(files: Any) -> dict[str, str]:
        if not isinstance(files, dict):
            raise ValueError("工程 files 必须是对象")
        normalized: dict[str, str] = {}
        total = 0
        for raw_path, raw_content in files.items():
            path = CreatorProjectStore._file_path(raw_path)
            if not isinstance(raw_content, str):
                raise ValueError("工程文件内容必须是 UTF-8 文本")
            content = raw_content.replace("\x00", "")
            size = len(content.encode("utf-8"))
            if size > _MAX_FILE_BYTES:
                raise ValueError("单个工程文件超过 256 KiB")
            total += size
            if total > _MAX_TOTAL_BYTES:
                raise ValueError("工程文件总大小超过 4 MiB")
            normalized[path] = content
        if len(normalized) > _MAX_FILES:
            raise ValueError("工程文件数量超过 2048")
        return normalized

    @classmethod
    def _project_view(cls, project: dict[str, Any], project_id: str) -> dict[str, Any]:
        result = deepcopy(project)
        result.pop("owner_id", None)
        floor = int(project.get("history_floor") or 0)
        result.pop("history", None)
        result.pop("history_floor", None)
        result["id"] = project_id
        result["digest"] = cls._source_digest(project, project_id)
        result["undo"] = {"to_revision": _undo_target(project, floor)}
        return result

    def list(self, owner_id: str) -> dict[str, Any]:
        owner = self._owner(owner_id)
        self._ensure_migrated()
        if not self._projects_dir.exists():
            return {"ok": True, "projects": []}
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        with os.scandir(self._projects_dir) as entries:
            for entry in entries:
                name = entry.name
                if not name.startswith("project-") or not name.endswith(".json"):
                    continue
                if not entry.is_file():
                    continue
                pid = name[:-5]
                if not _PROJECT_ID_RE.fullmatch(pid):
                    continue
                seen.add(pid)
                try:
                    st = entry.stat()
                except OSError:
                    continue
                sig = (st.st_ino, st.st_mtime_ns, st.st_size)
                with self._summary_cache_lock:
                    cached = self._summary_cache.get(pid)
                if cached is not None and cached[0] == sig:
                    summary = cached[1]
                else:
                    with self._project_lock(pid):
                        target = self._project_file(pid)
                        try:
                            locked_st = target.stat()
                        except OSError:
                            continue
                        locked_sig = (locked_st.st_ino, locked_st.st_mtime_ns, locked_st.st_size)
                        # list() is read-only: a corrupt file must report a read
                        # failure, not imply that a write was attempted.
                        project = self._read_project_file(pid, read_only=True)
                        if project is None:
                            continue
                        summary = self._build_summary(pid, project)
                        with self._summary_cache_lock:
                            self._summary_cache[pid] = (locked_sig, summary)
                if summary["owner_id"] == owner:
                    rows.append({
                        "id": summary["id"],
                        "name": summary["name"],
                        "revision": summary["revision"],
                        "source": deepcopy(summary["source"]),
                        "updated_at": summary["updated_at"],
                        "file_count": summary["file_count"],
                    })
        with self._summary_cache_lock:
            stale_ids = [pid for pid in self._summary_cache if pid not in seen]
            for pid in stale_ids:
                self._summary_cache.pop(pid, None)
        return {"ok": True, "projects": sorted(rows, key=lambda item: item["id"])}

    def create(self, owner_id: str, name: str, *, source: dict[str, str] | None = None) -> dict[str, Any]:
        owner = self._owner(owner_id)
        title = str(name or "").strip()
        if not title or len(title) > 160:
            raise ValueError(_PROJECT_NAME_INVALID)
        normalized_source = {}
        if source is not None:
            if not isinstance(source, dict):
                raise ValueError("工程 source 必须是对象")
            normalized_source = {
                "kind": str(source.get("kind") or "").strip()[:64],
                "id": str(source.get("id") or "").strip()[:200],
            }
        self._ensure_migrated()
        with self._store_lock():
            existing_ids = self._iter_project_ids()
            if len(existing_ids) >= _MAX_PROJECTS:
                raise ValueError("Creator 工程数量已达上限")
            project_id = "project-" + secrets.token_urlsafe(12).replace("-", "_").replace("=", "")[:16]
            while self._project_file(project_id).exists():
                project_id = "project-" + secrets.token_urlsafe(12).replace("-", "_").replace("=", "")[:16]
            now = _now()
            project = {
                "owner_id": owner,
                "name": title,
                "revision": 0,
                "files": {},
                "source": normalized_source,
                "checkpoints": [],
                "build_receipts": [],
                "created_at": now,
                "updated_at": now,
            }
            self._write_project_atomic(project_id, project)
        return {"ok": True, "project": self._project_view(project, project_id)}

    def read(self, owner_id: str, project_id: str) -> dict[str, Any]:
        self._ensure_migrated()
        normalized_id = self._project_id(project_id)
        with self._project_lock(normalized_id):
            _, project = self._load_owned_project(owner_id, normalized_id)
        return {"ok": True, "project": self._project_view(project, normalized_id)}

    def snapshot(
        self,
        owner_id: str,
        project_id: str,
        *,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """Atomically capture one owner-verified revision snapshot under the project lock."""

        self._ensure_migrated()
        normalized_id = self._project_id(project_id)
        with self._project_lock(normalized_id):
            _, project = self._load_owned_project(owner_id, normalized_id)
            if expected_revision is not None:
                self._require_revision(project, expected_revision)
            return {
                "project_id": normalized_id,
                "name": str(project.get("name") or ""),
                "revision": int(project.get("revision", 0)),
                "digest": self._source_digest(project, normalized_id),
                "files": dict(project.get("files") or {}),
            }

    @staticmethod
    def _source_digest(project: dict, project_id: str) -> str:
        # Derived receipts don't change the source revision. The projection is
        # shallow: digesting does not copy all file text and metadata again.
        return _digest({**{key: value for key, value in project.items()
                          if key not in {"owner_id", "build_receipts", "history", "history_floor"}},
                        "id": project_id})

    @staticmethod
    def _require_revision(project: dict, expected_revision: int) -> int:
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError(_REVISION_INVALID)
        revision = int(project.get("revision", 0))
        if revision != expected_revision:
            raise ValueError("工程版本已变化，请重新读取后再修改")
        return revision

    def inspect(self, owner_id: str, project_id: str, *, offset: int = 0,
                expected_revision: int | None = None,
                allow_path: Callable[[str], bool] | None = None) -> dict[str, Any]:
        """Return a paginated, source-free index of the current owned revision."""
        self._ensure_migrated()
        normalized_id = self._project_id(project_id)
        with self._project_lock(normalized_id):
            _, project = self._load_owned_project(owner_id, normalized_id)
        if type(offset) is not int or offset < 0 or (offset and expected_revision is None):
            raise ValueError("工程文件目录翻页需要有效的 offset 和 expected_revision")
        revision = (self._require_revision(project, expected_revision) if expected_revision is not None
                    else int(project.get("revision", 0)))
        files = project.get("files") or {}
        paths = sorted(path for path in files if allow_path is None or allow_path(path))
        if offset > len(paths):
            raise ValueError("工程文件目录 offset 超出范围")
        entries = []
        size = 0
        for path in paths[offset:offset + PROJECT_INDEX_LIMIT]:
            encoded = files[path].encode("utf-8")
            entry = {"path": path, "bytes": len(encoded), "chars": len(files[path]),
                     "file_hash": "sha256:" + hashlib.sha256(encoded).hexdigest()}
            size += len(json.dumps(entry, ensure_ascii=False)) + 2
            if entries and size > _PROJECT_PAGE_JSON_CHARS:
                break
            entries.append(entry)
        end = offset + len(entries)
        return {"ok": True, "project": {"id": normalized_id, "name": project.get("name", ""),
                "revision": revision, "digest": self._source_digest(project, normalized_id),
                "file_count": len(paths), "redacted_file_count": len(files) - len(paths), "files": entries,
                "offset": offset, "has_more": end < len(paths), "next_offset": end if end < len(paths) else None}}

    def read_file(self, owner_id: str, project_id: str, *, expected_revision: int,
                  path: str, offset: int = 0, max_chars: int = PROJECT_RANGE_CHARS,
                  allow_path: Callable[[str], bool] | None = None,
                  allow_text: Callable[[str], bool] | None = None) -> dict[str, Any]:
        """Read exact Unicode code-point offsets from an owned, live revision."""
        self._ensure_migrated()
        normalized_id = self._project_id(project_id)
        with self._project_lock(normalized_id):
            _, project = self._load_owned_project(owner_id, normalized_id)
        revision = self._require_revision(project, expected_revision)
        path = self._file_path(path)
        if type(max_chars) is not int or not 1 <= max_chars <= PROJECT_RANGE_CHARS:
            raise ValueError("max_chars 超出工程文件读取范围")
        if allow_path is not None and not allow_path(path):
            raise PermissionError("无法向 Agent 提供该工程文件")
        files = project.get("files") or {}
        if path not in files:
            raise KeyError("Creator 工程文件不存在")
        text = files[path]
        if type(offset) is not int or not 0 <= offset <= len(text):
            raise ValueError("工程文件 offset 超出范围")
        # Check the entire source first so a credential split across two pages
        # can't bypass the observation redactor. Never pass a modified chunk
        # off as exact source to a model that might write it back.
        if allow_text is not None and not allow_text(text):
            raise PermissionError("工程文件可能含敏感内容，不能通过 Agent 读取；请使用工程编辑器")
        content = text[offset:offset + max_chars]
        while len(json.dumps(content, ensure_ascii=False)) > _PROJECT_PAGE_JSON_CHARS - 800:
            content = content[:len(content) * 3 // 4]
        if allow_text is not None and not allow_text(content):
            raise PermissionError("工程片段可能含敏感内容，不能通过 Agent 读取；请使用工程编辑器")
        end = offset + len(content)
        return {"ok": True, "project_id": normalized_id, "revision": revision, "path": path,
                "file_hash": "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "offset": offset, "end_offset": end, "total_chars": len(text), "has_more": end < len(text),
                "next_offset": end if end < len(text) else None, "content": content}

    def create_file(self, owner_id: str, project_id: str, *, expected_revision: int,
                    path: str, content: str,
                    allow_path: Callable[[str], bool] | None = None,
                    allow_text: Callable[[str], bool] | None = None,
                    manuscript_only: bool = True) -> dict[str, Any]:
        """Create a new project file at the current revision.

        Existing files are refused: rewriting them must go through
        :meth:`patch_file` so the author's current text is never replaced blind.
        """
        self._ensure_migrated()
        normalized_id = self._project_id(project_id)
        with self._project_lock(normalized_id):
            _, project = self._load_owned_project(owner_id, normalized_id)
            self._require_revision(project, expected_revision)
            path = self._file_path(path)
            if manuscript_only and not is_manuscript_path(path):
                raise PermissionError(_MANUSCRIPT_ONLY)
            if path in (project.get("files") or {}):
                raise ValueError("Creator 工程文件已存在，请用区间补丁修改")
            if allow_path is not None and not allow_path(path):
                raise PermissionError("无法通过 Agent 写入该工程路径")
            if not isinstance(content, str):
                raise ValueError("文件内容必须是字符串")
            if allow_text is not None and not allow_text(content):
                raise PermissionError("文件内容可能含敏感信息，不能通过 Agent 写入")
            updated = self.update(owner_id, normalized_id, expected_revision=expected_revision,
                                  files={path: content})
        return {**updated, "path": path, "file_hash": _file_hash(content),
                "total_chars": len(content)}

    def patch_file(self, owner_id: str, project_id: str, *, expected_revision: int,
                   path: str, file_hash: str, edits: Any,
                   allow_path: Callable[[str], bool] | None = None,
                   allow_text: Callable[[str], bool] | None = None,
                   manuscript_only: bool = True) -> dict[str, Any]:
        """Apply code-point range edits to one file the caller has just read.

        ``file_hash`` must match the current content, so a stale or partially
        read source never lands. The whole project write stays one revision.
        """
        self._ensure_migrated()
        normalized_id = self._project_id(project_id)
        with self._project_lock(normalized_id):
            _, project = self._load_owned_project(owner_id, normalized_id)
            self._require_revision(project, expected_revision)
            path = self._file_path(path)
            if manuscript_only and not is_manuscript_path(path):
                raise PermissionError(_MANUSCRIPT_ONLY)
            if allow_path is not None and not allow_path(path):
                raise PermissionError("无法通过 Agent 写入该工程路径")
            files = project.get("files") or {}
            if path not in files:
                raise KeyError("Creator 工程文件不存在")
            text = files[path]
            if allow_text is not None and not allow_text(text):
                raise PermissionError("工程文件可能含敏感内容，不能通过 Agent 修改；请使用工程编辑器")
            if file_hash != _file_hash(text):
                raise ValueError("工程文件内容已变化，请重新读取目标区间后再修改")
            updated_text = _apply_edits(text, edits)
            if allow_text is not None and not allow_text(updated_text):
                raise PermissionError("修改结果可能含敏感信息，已拒绝写入")
            updated = self.update(owner_id, normalized_id, expected_revision=expected_revision,
                                  files={path: updated_text})
        return {**updated, "path": path, "file_hash": _file_hash(updated_text),
                "total_chars": len(updated_text)}

    def patch_file_by_search(
        self,
        owner_id: str,
        project_id: str,
        *,
        expected_revision: int,
        path: str,
        file_hash: str,
        replacements: Any,
        check_only: bool = False,
        allow_path: Callable[[str], bool] | None = None,
        allow_text: Callable[[str], bool] | None = None,
    ) -> dict[str, Any]:
        """Apply exact search-and-replace hunks to any owned project file.

        Requires matching ``expected_revision`` and ``file_hash``. Each hunk's
        ``old_text`` must match uniquely in the current file so partial/ambiguous
        edits never silently corrupt structured JSON/YAML/Markdown assets.
        """
        self._ensure_migrated()
        normalized_id = self._project_id(project_id)
        if not isinstance(replacements, list) or not 1 <= len(replacements) <= 32:
            raise ValueError("replacements must contain 1-32 search/replace objects")
        with self._project_lock(normalized_id):
            _, project = self._load_owned_project(owner_id, normalized_id)
            self._require_revision(project, expected_revision)
            path = self._file_path(path)
            if allow_path is not None and not allow_path(path):
                raise PermissionError("Agent cannot write to this project path")
            files = project.get("files") or {}
            if path not in files:
                raise KeyError("Creator project file does not exist")
            text = files[path]
            if allow_text is not None and not allow_text(text):
                raise PermissionError("Project file may contain sensitive content; edit it in Creator Studio")
            if file_hash != _file_hash(text):
                raise ValueError("Project file content changed; re-read target range before editing")
            updated_text = text
            for idx, item in enumerate(replacements):
                if not isinstance(item, dict):
                    raise ValueError(f"replacement #{idx + 1} must be an object")
                old_text = item.get("old_text")
                new_text = item.get("new_text")
                if not isinstance(old_text, str) or not old_text:
                    raise ValueError(f"replacement #{idx + 1} old_text must be a nonempty string")
                if not isinstance(new_text, str):
                    raise ValueError(f"replacement #{idx + 1} new_text must be a string")
                occurrences = updated_text.count(old_text)
                if occurrences == 0:
                    raise ValueError(f"replacement #{idx + 1} old_text not found in {path}")
                if occurrences > 1:
                    raise ValueError(
                        f"replacement #{idx + 1} old_text matched {occurrences} times in {path}; include more surrounding context"
                    )
                updated_text = updated_text.replace(old_text, new_text, 1)
            if allow_text is not None and not allow_text(updated_text):
                raise PermissionError("Patched output may contain sensitive content; write rejected")
            if check_only:
                # The actual write always repeats all checks under the same project lock.
                return {"ok": True, "path": path, "revision": expected_revision}
            updated = self.update(
                owner_id, normalized_id, expected_revision=expected_revision,
                files={path: updated_text},
            )
        return {
            **updated,
            "path": path,
            "file_hash": _file_hash(updated_text),
            "total_chars": len(updated_text),
        }

    def mark_checkpoint(self, owner_id: str, project_id: str, *, revision: int,
                        label: str = "task") -> dict[str, Any]:
        """Record where a run started so a whole writing task can be undone."""
        self._ensure_migrated()
        normalized_id = self._project_id(project_id)
        with self._project_lock(normalized_id):
            _, project = self._load_owned_project(owner_id, normalized_id)
            current = int(project.get("revision") or 0)
            if type(revision) is not int or not 0 <= revision <= current:
                return {"ok": True, "checkpointed": False, "revision": current}
            checkpoints = project.setdefault("checkpoints", [])
            last = checkpoints[-1] if checkpoints else None
            if not (isinstance(last, dict) and last.get("revision") == revision
                    and last.get("label") == label):
                checkpoints.append({"revision": revision, "updated_at": _now(), "label": label})
                project["checkpoints"] = checkpoints[-32:]
                self._write_project_atomic(normalized_id, project)
        return {"ok": True, "checkpointed": True, "revision": revision}

    def undo(self, owner_id: str, project_id: str, *, expected_revision: int,
             to_revision: int | None = None) -> dict[str, Any]:
        """Revert every change made after ``to_revision`` (default: last run)."""
        self._ensure_migrated()
        normalized_id = self._project_id(project_id)
        with self._project_lock(normalized_id):
            _, project = self._load_owned_project(owner_id, normalized_id)
            current = self._require_revision(project, expected_revision)
            floor = int(project.get("history_floor") or 0)
            target = _undo_target(project, floor) if to_revision is None else to_revision
            if type(target) is not int or not 0 <= target < current:
                raise ValueError("没有可撤销的改动")
            if target < floor:
                raise ValueError("撤销历史已超出保留范围")
            restore: dict[str, str | None] = {}
            for entry in project.get("history") or []:
                if int(entry.get("revision") or 0) > target:
                    path = str(entry.get("path") or "")
                    if path and path not in restore:
                        restore[path] = entry.get("before")
            if not restore:
                raise ValueError("没有可撤销的改动")
            files = {path: value for path, value in restore.items() if isinstance(value, str)}
            remove = [path for path, value in restore.items() if value is None]
            updated = self.update(owner_id, normalized_id, expected_revision=current,
                                  files=files or None, remove=remove or None)
        return {**updated, "undone_to": target}

    def update(
        self,
        owner_id: str,
        project_id: str,
        *,
        expected_revision: int,
        files: dict[str, str] | None = None,
        remove: list[str] | None = None,
        name: str | None = None,
        check_only: bool = False,
    ) -> dict[str, Any]:
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError(_REVISION_INVALID)
        self._ensure_migrated()
        normalized_id = self._project_id(project_id)
        with self._project_lock(normalized_id):
            _, project = self._load_owned_project(owner_id, normalized_id)
            current_revision = self._require_revision(project, expected_revision)
            current = self._normalize_files(project.get("files") or {})
            previous = dict(current)
            if files is not None:
                current.update(self._normalize_files(files))
            if remove is not None:
                if not isinstance(remove, list):
                    raise ValueError("remove 必须是数组")
                for item in remove:
                    current.pop(self._file_path(item), None)
            if name is not None:
                title = str(name).strip()
                if not title or len(title) > 160:
                    raise ValueError(_PROJECT_NAME_INVALID)
                project["name"] = title
            # 合并后的最终集合必须整体重新校验：多次合法的小批次写入
            # 不能绕过总文件数 / 总大小上限（P2-01）。校验失败时在写入前抛出，
            # 项目内容与 revision 完全不变。
            current = self._normalize_files(current)
            if check_only:
                return {"ok": True, "project_id": normalized_id, "revision": current_revision}
            project["files"] = current
            changed_paths = {self._file_path(path) for path in (files or {})}
            if remove is not None:
                changed_paths.update(self._file_path(item) for item in remove)
            history = project.setdefault("history", [])
            for path in sorted(changed_paths):
                history.append({"revision": current_revision + 1, "path": path,
                                "before": previous.get(path)})
            _trim_history(project)
            project["revision"] = current_revision + 1
            project["updated_at"] = _now()
            checkpoints = project.setdefault("checkpoints", [])
            checkpoints.append({
                "revision": project["revision"],
                "updated_at": project["updated_at"],
            })
            project["checkpoints"] = checkpoints[-32:]
            self._write_project_atomic(normalized_id, project)
            # 显式改动清单：agent 的工具观察与前端 files-changed 事件都靠它，
            # 不必从整包 project.files 反推（观察体积大且会被压缩，前端曾因
            # 读不到文件清单而永不刷新总览）。
            changed = sorted({*(files or {}), *(remove or [])})
            return {"ok": True, "project": self._project_view(project, normalized_id), "changed": changed}

    def delete(self, owner_id: str, project_id: str) -> dict[str, Any]:
        self._ensure_migrated()
        normalized_id = self._project_id(project_id)
        with self._project_lock(normalized_id):
            self._load_owned_project(owner_id, normalized_id)
            self._project_file(normalized_id).unlink(missing_ok=True)
            with self._summary_cache_lock:
                self._summary_cache.pop(normalized_id, None)
        return {"ok": True, "project_id": normalized_id, "deleted": True}

    @staticmethod
    def _package_payload(plugin_id: str, files: dict[str, str]) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for relative_path in sorted(files):
                info = zipfile.ZipInfo(f"{plugin_id}/{relative_path}")
                info.date_time = (1980, 1, 1, 0, 0, 0)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                archive.writestr(info, str(files[relative_path]).encode("utf-8"))
        return buffer.getvalue()

    def compile(self, owner_id: str, project_id: str) -> dict[str, Any]:
        """Report how the manuscript sources compile, without packaging.

        Returns artifact paths and sizes rather than their content: the model
        needs to know whether the build is clean, not to re-read generated JSON.
        """
        project = self.read(owner_id, project_id)["project"]
        files = project.get("files") or {}
        result = _compile_cached(files, _project_locale(files))
        return {
            "ok": result.ok,
            "project_id": project["id"],
            "revision": project["revision"],
            "digest": project["digest"],
            "errors": result.errors,
            "warnings": result.warnings,
            "directories": result.directories,
            "structure": adventure_structure(result) if result.ok else [],
            "artifacts": [{"path": path, "chars": len(payload)}
                           for path, payload in sorted(result.compiled.items())],
            "references": result.references,
            "reference_counts": _reference_counts(result.references),
        }

    def validate_snapshot(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        """Validate one already-captured project snapshot without re-reading storage."""

        project_id = str(snapshot.get("project_id") or "")
        revision = int(snapshot.get("revision", 0))
        digest = str(snapshot.get("digest") or "")
        raw_files = snapshot.get("files") if isinstance(snapshot.get("files"), dict) else {}
        files, compile_errors = _compiled_files(raw_files)
        if compile_errors:
            return {
                "ok": False,
                "project_id": project_id,
                "revision": revision,
                "digest": digest,
                "manifest": {},
                "compiled_files": {},
                "errors": compile_errors,
                "package_check": None,
                "diagnostics": [{"code": "compile_error", "message": item} for item in compile_errors],
                "installable": False,
            }
        errors: list[str] = []
        manifest: dict[str, Any] = {}
        raw_manifest = files.get("plugin.json")
        if raw_manifest is None:
            errors.append("工程缺少 plugin.json")
        else:
            try:
                parsed = json.loads(raw_manifest)
            except json.JSONDecodeError:
                parsed = None
            if not isinstance(parsed, dict):
                errors.append("plugin.json 必须是 JSON 对象")
            else:
                manifest = parsed
                for field in ("schema_version", "id", "name", "version", "plugin_type"):
                    if field not in manifest or manifest[field] in ("", None):
                        errors.append("plugin.json 缺少 " + field)
        # P1-03：结构检查通过后，再用与安装同源的深度校验器检查整个包；
        # 两层结果分开上报（工程文件结构检查 / 生成可安装内容包检查）。
        diagnostics: list[dict[str, Any]] = [
            {"code": "project_validation_error", "message": item}
            for item in errors
        ]
        package_check: dict[str, Any] | None = None
        if self._package_checker is not None and not errors:
            plugin_id = str(manifest.get("id") or "").strip()
            raw_schema = str(manifest.get("config_schema") or "").replace("\\", "/").strip() or "config.schema.json"
            safe_schema_path: str | None = None
            candidate_schema = raw_schema
            while candidate_schema.startswith("./"):
                candidate_schema = candidate_schema[2:]
            if not raw_schema.startswith("/") and ":" not in candidate_schema:
                try:
                    safe_schema_path = self._file_path(candidate_schema)
                except ValueError:
                    safe_schema_path = None
            try:
                package_errors = list(self._package_checker(
                    self._package_payload(plugin_id, files)) or [])
            except ValueError as exc:
                package_errors = [str(exc)]
            except FileNotFoundError as exc:
                missing_name = Path(str(getattr(exc, "filename", "") or "")).name or raw_schema
                package_errors = [t("plugin_host.host.package_file_missing", path=missing_name)]
            except Exception as exc:  # noqa: BLE001 - 校验器故障也视为不可安装
                package_errors = [t("plugin_host.host.pre_install_check_failed", error=type(exc).__name__)]
            package_check = {"ok": not package_errors, "errors": package_errors}
            for item in package_errors:
                if (
                    safe_schema_path
                    and safe_schema_path not in files
                    and (safe_schema_path in item or raw_schema in item)
                ):
                    diagnostics.append({
                        "code": "plugin_config_schema_missing",
                        "message": item,
                        "fix_action": "create_empty_config_schema",
                        "target_path": safe_schema_path,
                    })
                else:
                    diagnostics.append({
                        "code": "package_validation_error",
                        "message": item,
                    })
        return {
            "ok": not errors,
            "project_id": project_id,
            "revision": revision,
            "digest": digest,
            "manifest": manifest,
            "compiled_files": files,
            "errors": errors,
            "package_check": package_check,
            "diagnostics": diagnostics,
            "installable": not errors and (package_check is None or package_check["ok"]),
        }

    @staticmethod
    def build_preview_summary(manifest: dict[str, Any], files: dict[str, str]) -> dict[str, Any]:
        """Build the non-authoritative store/project summary from compiled snapshot files."""

        resource_counts: dict[str, int] = {}
        for path in files:
            head = str(path).replace("\\", "/").split("/", 1)[0]
            resource_counts[head] = resource_counts.get(head, 0) + 1
        readme = str(files.get("README.md") or files.get("README.txt") or "")
        declared_rulebooks: list[dict[str, Any]] = []
        raw_rulebooks = manifest.get("rulebooks")
        if isinstance(raw_rulebooks, list):
            for entry in raw_rulebooks[:32]:
                if not isinstance(entry, dict):
                    continue
                path = str(entry.get("path") or "").replace("\\", "/").strip("/")
                declared_rulebooks.append({
                    "id": str(entry.get("id") or ""),
                    "title": str(entry.get("title") or ""),
                    "audience": str(entry.get("audience") or ""),
                    "path": path,
                    "present": bool(path and path in files),
                })
        return {
            "id": str(manifest.get("id") or ""),
            "name": str(manifest.get("name") or ""),
            "version": str(manifest.get("version") or ""),
            "description": str(manifest.get("description") or ""),
            "plugin_type": str(manifest.get("plugin_type") or ""),
            "content_profile": str(manifest.get("content_profile") or ""),
            "content_delivery_mode": str(manifest.get("content_delivery_mode") or ""),
            "supported_locales": [str(item) for item in (manifest.get("supported_locales") or []) if isinstance(item, str)],
            "resource_counts": dict(sorted(resource_counts.items())),
            "readme": readme[:8192],
            "rulebooks": declared_rulebooks,
        }

    def validate(self, owner_id: str, project_id: str) -> dict[str, Any]:
        snap = self.snapshot(owner_id, project_id)
        checked = self.validate_snapshot(snap)
        return {k: v for k, v in checked.items() if k != "compiled_files"}

    def preview(self, owner_id: str, project_id: str) -> dict[str, Any]:
        """Return a non-authoritative, user-facing project/store preview."""

        snap = self.snapshot(owner_id, project_id)
        checked = self.validate_snapshot(snap)
        if not checked["ok"]:
            public_checked = {k: v for k, v in checked.items() if k != "compiled_files"}
            return {"ok": False, **public_checked, "preview": None}
        return {
            "ok": True,
            "project_id": checked["project_id"],
            "revision": checked["revision"],
            "digest": checked["digest"],
            "preview": self.build_preview_summary(checked["manifest"], checked["compiled_files"]),
        }

    def build(self, owner_id: str, project_id: str, *, expected_revision: int) -> dict[str, Any]:
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError(_REVISION_INVALID)
        checked = self.validate(owner_id, project_id)
        # validate() already read the current revision: reuse the single CAS
        # helper (strict int check included) instead of duplicating both errors.
        self._require_revision({"revision": checked["revision"]}, expected_revision)
        if not checked["ok"]:
            return {**checked, "ok": False}
        package_check = checked.get("package_check")
        if package_check is not None and not package_check["ok"]:
            # P1-03：Build 必须报告完整安装约束——"验证通过"不等于可安装。
            # 注意：checked 展开放在前面，显式 ok=False 放最后，避免被覆盖。
            return {**checked, "ok": False}
        project = self.read(owner_id, project_id)["project"]
        plugin_id = str(checked["manifest"].get("id") or "").strip()
        version = str(checked["manifest"].get("version") or "0.0.0").strip()
        receipt_id = f"build:{project['revision']}:{project['digest']}"
        files, compile_errors = _compiled_files(project.get("files") or {})
        if compile_errors:
            return {"ok": False, "project_id": project["id"], "revision": project["revision"],
                    "digest": project["digest"], "manifest": checked["manifest"],
                    "errors": compile_errors, "package_check": None, "installable": False}
        payload = self._package_payload(plugin_id, files)
        artifact_sha256 = hashlib.sha256(payload).hexdigest()
        normalized_id = self._project_id(project_id)
        with self._project_lock(normalized_id):
            _, stored = self._load_owned_project(owner_id, normalized_id)
            self._require_revision(stored, expected_revision)
            receipts = stored.setdefault("build_receipts", [])
            previous = next((item for item in receipts if isinstance(item, dict) and item.get("receipt_id") == receipt_id), None)
            replayed = previous is not None
            if previous is None:
                receipts.append({
                    "receipt_id": receipt_id,
                    "revision": project["revision"],
                    "digest": project["digest"],
                    "artifact_sha256": artifact_sha256,
                    "filename": f"{plugin_id}-{version}.dfplugin",
                })
                stored["build_receipts"] = receipts[-32:]
                self._write_project_atomic(normalized_id, stored)
            elif previous.get("artifact_sha256") != artifact_sha256:
                raise ValueError("构建回执与确定性产物不一致")
        return {
            "ok": True,
            "project_id": project["id"],
            "revision": project["revision"],
            "digest": project["digest"],
            "manifest": checked["manifest"],
            "filename": f"{plugin_id}-{version}.dfplugin",
            "artifact_sha256": artifact_sha256,
            "receipt_id": receipt_id,
            "replayed": replayed,
            "payload": payload,
        }

    def submission(self, owner_id: str, project_id: str, *, expected_revision: int) -> dict[str, Any]:
        """Prepare reviewable release metadata without uploading or publishing."""

        built = self.build(owner_id, project_id, expected_revision=expected_revision)
        if not built.get("ok"):
            return built
        manifest = built["manifest"]
        version = str(manifest.get("version") or "0.0.0")
        return {
            key: value for key, value in built.items() if key != "payload"
        } | {
            "submission": {
                "filename": built["filename"],
                "release_tag": f"v{version}",
                "artifact_sha256": built["artifact_sha256"],
                "revision": built["revision"],
                "requires_manual_upload": True,
                "requires_user_review": True,
            },
        }

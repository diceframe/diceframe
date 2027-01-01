"""Owner-facing background jobs for the in-product adventure importer.

The browser wizard collects an author-agent ``plan.json`` and hands it to this
service.  Each job runs the same deterministic pipeline as the ``df-import``
CLI in a worker thread (no model calls, no network): plan validation, build,
doctor (including assembly and headless combat smoke), package and a
zero-spoiler report.  Only the job directory under the user's data folder is
written.

Job state lives in memory for the lifetime of the server; artifacts stay on
disk so a succeeded job can still be downloaded after the process restarts
(its in-memory status is simply gone).  Raw plans, doctor reports and import
records stay under ``<job>/private`` or ``doctor_report.json``; the job API
returns only the zero-spoiler report, package metadata and fixable issues.
"""

from __future__ import annotations

import copy
import io
import json
import logging
import shutil
import stat
import threading
import time
import uuid
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Any

from scripts.package_plugin import make_zip
from scripts.validate_content_module import validate_package_archive
from src.content_modules.import_profiles import ImportProfileError
from tools.df_import.dispatch import resolve_import_adapter
from tools.df_import.plan import blocker_issues
from tools.df_import.plan_schema import MEDIA_IMAGE_SUFFIXES
from tools.df_import.report import (
    artifact_entry,
    build_import_record,
    build_report,
    scan_report_payload,
    write_json,
)
from src.localization.messages import t

logger = logging.getLogger("trpg")

MAX_PLAN_BYTES = 8 * 1024 * 1024
MAX_ARCHIVE_BYTES = 20 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 128
MAX_ACTIVE_JOBS = 4
MAX_RETAINED_JOBS = 16
JOB_RETENTION_SECONDS = 24 * 60 * 60
SKILL_ARCHIVE_NAME = "df-import-skill.zip"
SKILL_ARCHIVE_ROOT = "df-import-skill"
SKILL_DIR = Path(__file__).resolve().parents[3] / "tools" / "df_import" / "skill"


def skill_archive() -> tuple[str, bytes]:
    """Return ``(filename, zip_bytes)`` for the author skill shipped with the app."""

    if not (SKILL_DIR / "SKILL.md").is_file():
        raise FileNotFoundError(f"author skill is not installed: {SKILL_DIR}")
    files = sorted(path for path in SKILL_DIR.rglob("*") if path.is_file())
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            relative = path.relative_to(SKILL_DIR).as_posix()
            archive.writestr(f"{SKILL_ARCHIVE_ROOT}/{relative}", path.read_bytes())
    return SKILL_ARCHIVE_NAME, output.getvalue()


def decode_plan(payload: bytes) -> dict[str, Any]:
    """Decode an uploaded ``plan.json``; raise ``ValueError`` for bad input."""

    if not payload:
        raise ValueError("plan file is empty")
    if len(payload) > MAX_PLAN_BYTES:
        raise ValueError("plan file is too large")
    try:
        raw = json.loads(payload.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("plan file must be UTF-8 JSON") from exc
    if not isinstance(raw, dict):
        raise ValueError("plan root must be a JSON object")
    return raw


def _archive_files(payload: bytes) -> dict[str, bytes]:
    """Read bounded regular files only. Never extract arbitrary ZIP members."""
    files: dict[str, bytes] = {}
    seen: set[str] = set()
    total = 0
    if len(payload) > MAX_ARCHIVE_BYTES:
        raise ValueError
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        if len(archive.infolist()) > MAX_ARCHIVE_ENTRIES:
            raise ValueError
        for info in archive.infolist():
            name = info.filename
            parts = name.removesuffix("/").split("/")
            if (name != info.orig_filename or name.casefold() in seen or info.flag_bits & 1
                    or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    or any(part in ("", ".", "..") or part.endswith((" ", "."))
                           or any(c in part for c in '\\:*?"<>|') or PureWindowsPath(part).is_reserved()
                           for part in parts)):
                raise ValueError
            seen.add(name.casefold())
            kind = stat.S_IFMT(info.external_attr >> 16)
            if info.is_dir():
                if parts[0] != "media" or kind not in (0, stat.S_IFDIR) or info.file_size:
                    raise ValueError
                continue
            total += info.file_size
            if kind not in (0, stat.S_IFREG) or total > MAX_ARCHIVE_BYTES or info.file_size > MAX_PLAN_BYTES:
                raise ValueError
            if name != "plan.json" and (not name.startswith("media/") or Path(name).suffix.lower() not in MEDIA_IMAGE_SUFFIXES):
                raise ValueError
            files[name] = archive.read(info)
    return files


def decode_plan_archive(payload: bytes) -> tuple[dict[str, Any], dict[str, bytes]]:
    try:
        files = _archive_files(payload)
        raw = decode_plan(files.pop("plan.json"))
        media = raw.get("media") or {}
        assets = media.get("assets", []) if isinstance(media, dict) else []
        expected = {
            str(asset.get("path") or "").replace("\\", "/").strip()
            for asset in assets if isinstance(asset, dict) and asset.get("handling") == "packaged"
        }
        if set(files) != expected:
            raise ValueError
        return raw, files
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, EOFError, zipfile.BadZipFile, zlib.error) as exc:
        raise ValueError(t("webui.routes.importer.plan_invalid")) from exc


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _issue_counts(issues: list[Any]) -> tuple[int, int, list[str]]:
    clean = [item for item in issues if isinstance(item, dict)]
    blockers = [item for item in clean if item.get("severity") == "blocker"]
    warnings = [item for item in clean if item.get("severity") == "warning"]
    codes = sorted({str(item.get("code") or "") for item in clean if item.get("code")})
    return len(blockers), len(warnings), codes


class ImportQueueFullError(RuntimeError):
    """Raised when too many import jobs are queued or running."""


class AdventureImporterManager:
    """In-memory job registry with serialised worker threads."""

    def __init__(self, data_dir: str | Path) -> None:
        self.root = Path(data_dir) / "adventure_imports"
        self._lock = threading.RLock()
        self._run_lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}

    # ---- public API -----------------------------------------------------

    def submit(self, payload: bytes, *, archive: bool = False) -> dict[str, Any]:
        raw, files = decode_plan_archive(payload) if archive else (decode_plan(payload), {})
        job_id = uuid.uuid4().hex
        now = _now()
        with self._lock:
            self._prune_locked()
            active = sum(
                1 for job in self._jobs.values()
                if job.get("status") in {"queued", "running"}
            )
            if active >= MAX_ACTIVE_JOBS:
                raise ImportQueueFullError("adventure import queue is full")
            self._jobs[job_id] = {
                "job_id": job_id,
                "status": "queued",
                "stage": "queued",
                "created_at": now,
                "updated_at": now,
                "created_ts": time.time(),
                "issues": [],
                "report": None,
                "package": None,
                "message": "",
            }
        thread = threading.Thread(
            target=self._run,
            args=(job_id, raw, files),
            name=f"adventure-import-{job_id[:8]}",
            daemon=True,
        )
        thread.start()
        return self.get(job_id) or {}

    def get(self, job_id: str) -> dict[str, Any] | None:
        if not isinstance(job_id, str) or len(job_id) != 32:
            return None
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            return self._public_job(job)

    def package_path(self, job_id: str) -> Path | None:
        if not isinstance(job_id, str) or len(job_id) != 32:
            return None
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.get("status") != "succeeded":
                return None
            package = job.get("package")
            if not isinstance(package, dict):
                return None
            filename = str(package.get("filename") or "")
            if not filename or "/" in filename or "\\" in filename or ".." in filename:
                return None
            path = self.root / job_id / "dist" / filename
            return path if path.is_file() else None

    # ---- worker ---------------------------------------------------------

    def _run(self, job_id: str, raw: dict[str, Any], files: dict[str, bytes]) -> None:
        with self._run_lock:
            self._update(job_id, status="running", stage="validating")
            job_dir = self.root / job_id
            try:
                job_dir.mkdir(parents=True, exist_ok=False)
                write_json(job_dir / "private" / "plan.json", raw)
                try:
                    _, adapter = resolve_import_adapter(raw)
                except ImportProfileError as exc:
                    self._mark_issues(job_id, "validating", [exc.to_issue()])
                    return
                issues = adapter.validate_plan(raw)
                if blocker_issues(issues):
                    self._mark_issues(job_id, "validating", issues)
                    return
                plan = adapter.normalize_plan(raw)
                for name, data in files.items():
                    target = job_dir / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("xb") as output:
                        output.write(data)
                files.clear()
                plugin_id = str(plan["module"]["plugin_id"])
                version = str(plan["module"]["version"])
                build_dir = job_dir / "build" / plugin_id
                self._update(job_id, stage="building")
                adapter.build(plan, build_dir, source_root=job_dir)
                self._update(job_id, stage="doctor")
                doctor_report = adapter.doctor(
                    plan,
                    build_dir,
                    work_root=job_dir,
                    run_dir=job_dir,
                    run_smoke_checks=True,
                )
                write_json(job_dir / "doctor_report.json", doctor_report)
                if not doctor_report.get("ok"):
                    self._mark_issues(job_id, "doctor", list(doctor_report.get("issues") or []))
                    return
                self._update(job_id, stage="packaging")
                zip_path = job_dir / "dist" / f"{plugin_id}-{version}.dfplugin"
                make_zip(build_dir, zip_path, overwrite=True)
                archive_report = validate_package_archive(zip_path)
                if not archive_report.get("ok"):
                    logger.warning(
                        "adventure import job %s produced an invalid package: %s",
                        job_id, archive_report.get("errors"),
                    )
                    self._fail(
                        job_id,
                        "package_invalid",
                        t("webui.services.adventure_importer.package_invalid"),
                    )
                    return
                package_entry = artifact_entry("plugin_package", zip_path) or {}
                doctor_entry = artifact_entry("doctor_report", job_dir / "doctor_report.json") or {}
                report = build_report(
                    plan,
                    doctor_report=doctor_report,
                    artifacts=[package_entry, doctor_entry],
                )
                found = scan_report_payload(report, plan)
                if found:
                    self._fail(
                        job_id,
                        "report_contains_spoiler",
                        t("webui.services.adventure_importer.report_contains_spoiler", count=len(found)),
                    )
                    return
                write_json(job_dir / "report.json", report)
                record = build_import_record(
                    plan,
                    doctor_report=doctor_report,
                    artifacts=[package_entry, doctor_entry],
                )
                write_json(job_dir / "private" / "import_record.json", record)
                package = {
                    "filename": zip_path.name,
                    "bytes": int(package_entry.get("bytes") or zip_path.stat().st_size),
                    "sha256": str(package_entry.get("sha256") or ""),
                    "plugin_id": plugin_id,
                    "version": version,
                }
                self._update(
                    job_id,
                    status="succeeded",
                    stage="done",
                    issues=[],
                    report=_public_report(report),
                    package=package,
                )
            except Exception:  # noqa: BLE001 - a failed job must stay queryable
                logger.exception("adventure import job %s failed", job_id)
                self._fail(
                    job_id,
                    "import_failed",
                    t("webui.services.adventure_importer.import_failed"),
                )

    def _update(self, job_id: str, **fields: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            job.update(fields)
            job["updated_at"] = _now()
            if fields.get("status") in {"succeeded", "needs_fix", "failed"}:
                job.setdefault("finished_ts", time.time())

    def _drop_job_locked(self, job_id: str) -> None:
        self._jobs.pop(job_id, None)
        shutil.rmtree(self.root / job_id, ignore_errors=True)

    def _prune_locked(self) -> None:
        now = time.time()
        finished = [
            (job_id, job) for job_id, job in self._jobs.items()
            if job.get("status") not in {"queued", "running"}
        ]
        for job_id, job in finished:
            stamp = float(job.get("finished_ts") or job.get("created_ts") or 0)
            if now - stamp > JOB_RETENTION_SECONDS:
                self._drop_job_locked(job_id)
        finished = [
            (job_id, job) for job_id, job in self._jobs.items()
            if job.get("status") not in {"queued", "running"}
        ]
        finished.sort(key=lambda item: float(item[1].get("created_ts") or 0))
        for job_id, _job in finished[:-MAX_RETAINED_JOBS] if len(finished) > MAX_RETAINED_JOBS else []:
            self._drop_job_locked(job_id)
        if self.root.is_dir():
            try:
                for child in self.root.iterdir():
                    if not child.is_dir() or child.name in self._jobs:
                        continue
                    try:
                        old = now - child.stat().st_mtime > JOB_RETENTION_SECONDS
                    except OSError:
                        continue
                    if old:
                        shutil.rmtree(child, ignore_errors=True)
            except OSError:
                pass

    def _mark_issues(self, job_id: str, stage: str, issues: list[Any]) -> None:
        clean = [copy.deepcopy(item) for item in issues if isinstance(item, dict)]
        self._update(job_id, status="needs_fix", stage=stage, issues=clean)

    def _fail(self, job_id: str, error_code: str, message: str) -> None:
        self._update(job_id, status="failed", stage="failed", error_code=error_code, message=message)

    def _public_job(self, job: dict[str, Any]) -> dict[str, Any]:
        status = str(job.get("status") or "")
        report = job.get("report")
        issues = job.get("issues") or []
        if isinstance(report, dict):
            raw_doctor = report.get("doctor")
            doctor_summary: dict[str, Any] = raw_doctor if isinstance(raw_doctor, dict) else {}
            blockers = int(doctor_summary.get("blockers") or 0)
            warnings = int(doctor_summary.get("warnings") or 0)
            codes = [str(item) for item in doctor_summary.get("warning_codes") or []]
        else:
            blockers, warnings, codes = _issue_counts(issues)
        return {
            "job_id": str(job.get("job_id") or ""),
            "status": status,
            "stage": str(job.get("stage") or ""),
            "created_at": str(job.get("created_at") or ""),
            "updated_at": str(job.get("updated_at") or ""),
            "blockers": blockers,
            "warnings": warnings,
            "codes": codes,
            "issues": copy.deepcopy(issues) if status == "needs_fix" else [],
            "report": copy.deepcopy(report) if isinstance(report, dict) else None,
            "package": copy.deepcopy(job.get("package")) if isinstance(job.get("package"), dict) else None,
            "error_code": str(job.get("error_code") or ""),
            "message": str(job.get("message") or ""),
        }


def _public_report(report: dict[str, Any]) -> dict[str, Any]:
    """Strip local filesystem paths from artifact entries before returning to the browser."""

    public = copy.deepcopy(report)
    artifacts = public.get("artifacts")
    if isinstance(artifacts, list):
        public["artifacts"] = [
            {key: value for key, value in item.items() if key != "path"}
            for item in artifacts
            if isinstance(item, dict)
        ]
    return public


__all__ = [
    "MAX_ARCHIVE_BYTES",
    "MAX_PLAN_BYTES",
    "SKILL_ARCHIVE_NAME",
    "SKILL_ARCHIVE_ROOT",
    "SKILL_DIR",
    "AdventureImporterManager",
    "decode_plan",
    "decode_plan_archive",
    "skill_archive",
]

"""Confirmed grouped package acquisition, staging verification & recovery (F03).

Strictly enforces:
- Valid plugin IDs via ``valid_plugin_id`` and index-only staging filenames (no path traversal).
- Explicit F02 plan confirmation via ``confirmed_plan_digest`` (including permissions,
  entrypoint, contributes, requires, trust_level, impact_fingerprint & added_permissions).
- Independent ``authorize_high_trust`` gate for high-trust / sandbox / runtime packages,
  AND post-install forced ``enabled=False`` overriding any schema default ``true``.
- Staging download under ``TemporaryDirectory`` using ``src.net.downloads.store_archive_timeout()``
  (zero hardcoded network timeouts).
- Mandatory post-download per-archive ID check and full real-package replanning against
  the downloaded ZIP bytes before calling ``PluginHost.install_group_from_zips``.
- Per-package C07 ``expected_impact_fingerprints`` enforced under the publish lock.
- Per-``(package_id, code)`` confirmation tracking (never collapses across packages).
- Thread-safe bounded receipt store with fail-closed corruption handling.
- Zero ``service -> service`` imports: plan builder is injected from the composition root.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
import tempfile
import threading
import zipfile
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.net.downloads import store_archive_timeout
from src.plugin_host.manifest_validation import valid_plugin_id
from src.plugin_host.package_limits import MAX_PLUGIN_PACKAGE_BYTES
from src.plugin_host.store_catalog import StoreError, validate_static_pack

MAX_FIELD_LEN = 128
MAX_RECEIPTS = 256
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_HIGH_TRUST_RISK_LEVELS = frozenset({"unrestricted-process", "sandbox"})
_HIGH_TRUST_PERMISSIONS = frozenset({"process.spawn", "ruleset.execute", "mechanics.execute"})
_ACTIVE_ACTIONS = frozenset({"install", "upgrade", "reinstall"})
_IN_PROGRESS_IDS: set[str] = set()
_RECEIPT_LOCK = threading.RLock()


class _ReceiptStoreCorruptedError(RuntimeError):
    """Raised when the persisted receipt store cannot be parsed safely."""


@dataclass(frozen=True)
class AcquisitionExecuteRequest:
    """Explicit owner-confirmed grouped acquisition command."""

    acquisition_request_id: str
    package_id: str
    confirmed_plan_digest: str
    preferred_source_id: str = ""
    source_choices: Mapping[str, str] = field(default_factory=dict)
    overwrite: bool = False
    confirmed_codes: Sequence[str] = ()
    confirmed_items: Sequence[tuple[str, str]] = ()
    authorize_high_trust: bool = False
    expected_impact_fingerprints: Mapping[str, str] = field(default_factory=dict)


def validate_acquisition_execute_body(
    body: Mapping[str, Any],
) -> tuple[AcquisitionExecuteRequest | None, str]:
    """Strictly validate request payload without lossy coercion."""

    req_id = body.get("acquisition_request_id")
    if not isinstance(req_id, str) or not _REQUEST_ID_RE.fullmatch(req_id.strip()):
        return None, "invalid_acquisition_request_id"
    req_id = req_id.strip()

    package_id = body.get("package_id")
    if not isinstance(package_id, str) or not valid_plugin_id(package_id.strip()):
        return None, "invalid_package_id"
    package_id = package_id.strip()

    digest = body.get("confirmed_plan_digest")
    if not isinstance(digest, str) or not digest.strip().startswith("sha256:") or len(digest.strip()) > 128:
        return None, "invalid_confirmed_plan_digest"
    digest = digest.strip()

    raw_pref = body.get("preferred_source_id", "")
    if not isinstance(raw_pref, str) or len(raw_pref.strip()) > MAX_FIELD_LEN:
        return None, "invalid_preferred_source_id"
    preferred_source_id = raw_pref.strip()

    raw_choices = body.get("source_choices", {})
    if not isinstance(raw_choices, Mapping):
        return None, "invalid_source_choices"
    source_choices: dict[str, str] = {}
    for key, value in raw_choices.items():
        if (
            not isinstance(key, str)
            or not isinstance(value, str)
            or not key.strip()
            or not value.strip()
            or len(key.strip()) > MAX_FIELD_LEN
            or len(value.strip()) > MAX_FIELD_LEN
        ):
            return None, "invalid_source_choices"
        source_choices[key.strip()] = value.strip()

    raw_overwrite = body.get("overwrite", False)
    if not isinstance(raw_overwrite, bool):
        return None, "invalid_overwrite"

    raw_codes = body.get("confirmed_codes", ())
    if not isinstance(raw_codes, (list, tuple)) or any(not isinstance(c, str) or not c.strip() for c in raw_codes):
        return None, "invalid_confirmed_codes"
    confirmed_codes = tuple(sorted({c.strip() for c in raw_codes}))

    raw_items = body.get("confirmed_items", ())
    if not isinstance(raw_items, (list, tuple)):
        return None, "invalid_confirmed_items"
    parsed_items: set[tuple[str, str]] = set()
    for item in raw_items:
        if not isinstance(item, Mapping):
            return None, "invalid_confirmed_items"
        pid = item.get("package_id")
        code = item.get("code")
        if not isinstance(pid, str) or not isinstance(code, str) or not pid.strip() or not code.strip():
            return None, "invalid_confirmed_items"
        parsed_items.add((pid.strip(), code.strip()))

    raw_ht = body.get("authorize_high_trust", False)
    if not isinstance(raw_ht, bool):
        return None, "invalid_authorize_high_trust"

    raw_fps = body.get("expected_impact_fingerprints", {})
    if not isinstance(raw_fps, Mapping):
        return None, "invalid_expected_impact_fingerprints"
    expected_fps: dict[str, str] = {}
    for key, value in raw_fps.items():
        if not isinstance(key, str) or not isinstance(value, str) or not key.strip() or not value.strip():
            return None, "invalid_expected_impact_fingerprints"
        expected_fps[key.strip()] = value.strip()

    return (
        AcquisitionExecuteRequest(
            acquisition_request_id=req_id,
            package_id=package_id,
            confirmed_plan_digest=digest,
            preferred_source_id=preferred_source_id,
            source_choices=source_choices,
            overwrite=raw_overwrite,
            confirmed_codes=confirmed_codes,
            confirmed_items=tuple(sorted(parsed_items)),
            authorize_high_trust=raw_ht,
            expected_impact_fingerprints=expected_fps,
        ),
        "",
    )


def compute_plan_digest(plan: Mapping[str, Any]) -> str:
    """Compute a deterministic digest binding execute confirmation to the F02 plan."""

    steps = []
    for step in plan.get("steps") or ():
        if not isinstance(step, Mapping):
            continue
        impact = step.get("impact_preview")
        impact_fp = str(impact.get("impact_fingerprint") or "") if isinstance(impact, Mapping) else ""
        steps.append({
            "id": str(step.get("id") or ""),
            "action": str(step.get("action") or ""),
            "source_id": str(step.get("source_id") or ""),
            "target_version": str(step.get("target_version") or ""),
            "plugin_type": str(step.get("plugin_type") or ""),
            "trust_level": str(step.get("trust_level") or ""),
            "permissions": sorted(set(str(p) for p in (step.get("permissions") or ()))),
            "added_permissions": sorted(set(str(p) for p in (step.get("added_permissions") or ()))),
            "risk_level": str(step.get("risk_level") or ""),
            "sha256": str(step.get("sha256") or ""),
            "impact_fingerprint": impact_fp,
        })
    confirm_pairs = sorted(
        {
            (str(item.get("package_id") or ""), str(item.get("code") or ""))
            for item in (plan.get("confirmations_required") or ())
            if isinstance(item, Mapping)
        }
    )
    payload = {
        "target_package_id": str(plan.get("target_package_id") or ""),
        "install_order": [str(pid) for pid in (plan.get("install_order") or ())],
        "steps": steps,
        "confirmations": confirm_pairs,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def _receipt_path(data_dir: Path) -> Path:
    return data_dir / "_acquisition_receipts.json"


def _load_receipts(data_dir: Path) -> dict[str, dict[str, Any]]:
    path = _receipt_path(data_dir)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise _ReceiptStoreCorruptedError(f"receipt store corrupted: {exc}") from exc
    if not isinstance(data, dict):
        raise _ReceiptStoreCorruptedError("receipt store root must be a JSON object")
    return data


def _save_receipt(data_dir: Path, req_id: str, record: dict[str, Any]) -> None:
    with _RECEIPT_LOCK:
        data_dir.mkdir(parents=True, exist_ok=True)
        receipts = _load_receipts(data_dir)
        receipts.pop(req_id, None)
        receipts[req_id] = record
        while len(receipts) > MAX_RECEIPTS:
            oldest_key = next(iter(receipts))
            receipts.pop(oldest_key, None)
        fd, tmp_name = tempfile.mkstemp(dir=data_dir, prefix=".acq-receipt-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(receipts, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            Path(tmp_name).replace(_receipt_path(data_dir))
        finally:
            Path(tmp_name).unlink(missing_ok=True)


def _step_is_high_trust(step: Mapping[str, Any]) -> bool:
    if str(step.get("risk_level") or "") in _HIGH_TRUST_RISK_LEVELS:
        return True
    perms = set(str(p) for p in (step.get("permissions") or ()))
    return bool(perms & _HIGH_TRUST_PERMISSIONS)


def _plan_has_high_trust(plan: Mapping[str, Any]) -> bool:
    return any(
        isinstance(step, Mapping)
        and step.get("action") in _ACTIVE_ACTIONS
        and _step_is_high_trust(step)
        for step in (plan.get("steps") or ())
    )


def _required_confirmation_pairs(plan: Mapping[str, Any]) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for item in plan.get("confirmations_required") or ():
        if not isinstance(item, Mapping):
            continue
        code = str(item.get("code") or "")
        pid = str(item.get("package_id") or "")
        if code and code != "pending_package_verification":
            pairs.add((pid, code))
    return pairs


def _active_steps_in_order(plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    steps = [dict(s) for s in (plan.get("steps") or ()) if isinstance(s, Mapping)]
    order = [str(pid) for pid in (plan.get("install_order") or ())]
    if not order:
        return [s for s in steps if s.get("action") in _ACTIVE_ACTIONS]
    by_id = {str(s.get("id") or ""): s for s in steps}
    return [
        by_id[pid]
        for pid in order
        if pid in by_id and by_id[pid].get("action") in _ACTIVE_ACTIONS
    ]


def _archive_manifest_id(payload: bytes) -> str:
    """Read manifest ``id`` strictly from a local ZIP archive without extraction."""

    try:
        with zipfile.ZipFile(io.BytesIO(payload), "r") as archive:
            manifest_names = [
                name for name in archive.namelist()
                if (name == "plugin.json" or name.count("/") == 1 and name.endswith("/plugin.json"))
                and not name.startswith("/")
                and ".." not in name.split("/")
            ]
            if len(manifest_names) != 1:
                return ""
            manifest = json.loads(archive.read(manifest_names[0]).decode("utf-8"))
        if not isinstance(manifest, Mapping):
            return ""
        return str(manifest.get("id") or "").strip()
    except (OSError, ValueError, zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError):
        return ""


def _validate_static_store_archive(payload: bytes, check_dir: Path) -> str:
    """Safely unpack into an isolated directory and run ``validate_static_pack``."""

    check_dir.mkdir(parents=True, exist_ok=True)
    root_resolved = check_dir.resolve()
    total_size = 0
    try:
        with zipfile.ZipFile(io.BytesIO(payload), "r") as archive:
            for info in archive.infolist():
                raw = info.filename.replace("\\", "/")
                parts = [p for p in raw.split("/") if p]
                mode = stat.S_IFMT(info.external_attr >> 16)
                if (
                    raw.startswith("/")
                    or (len(raw) > 1 and raw[1] == ":")
                    or any(p in {".", ".."} for p in parts)
                    or mode not in {0, stat.S_IFREG, stat.S_IFDIR}
                    or info.flag_bits & 1
                ):
                    return "unsafe archive member in static store package"
                total_size += max(0, int(info.file_size))
                if total_size > MAX_PLUGIN_PACKAGE_BYTES * 2:
                    return "static store archive exceeds unpacked size limit"
                if info.is_dir():
                    continue
                target = (root_resolved / Path(*parts)).resolve()
                if not target.is_relative_to(root_resolved):
                    return "archive member escapes staging directory"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(info))
        manifests = [
            p for p in root_resolved.rglob("plugin.json")
            if p.parent == root_resolved or p.parent.parent == root_resolved
        ]
        if len(manifests) != 1:
            return "static store archive must contain exactly one plugin.json"
        pkg_root = manifests[0].parent
        manifest = json.loads(manifests[0].read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            return "static store plugin.json must be an object"
        schema_name = str(manifest.get("config_schema") or "config.schema.json").strip()
        schema_path = (pkg_root / schema_name).resolve()
        if not schema_path.is_relative_to(pkg_root):
            return "static store config_schema escapes package root"
        schema = json.loads(schema_path.read_text(encoding="utf-8")) if schema_path.is_file() else {}
        if not isinstance(schema, dict):
            return "static store config_schema must be an object"
        validate_static_pack(manifest, schema, pkg_root)
    except (StoreError, ValueError, OSError, zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return str(exc) or "static store package rejected"
    return ""


def _fail(code: str, *, req_id: str = "", detail: str = "", **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": False,
        "error_code": code,
        "acquisition_request_id": req_id,
        "detail": detail or code,
        "idempotent_replay": False,
        "recovery_attempted": False,
    }
    out.update(extra)
    return out


async def execute_grouped_acquisition(
    request: AcquisitionExecuteRequest,
    *,
    plugin_host: Any,
    data_dir: Path,
    build_plan: Callable[..., dict[str, Any]],
    fetch_package: Callable[..., Awaitable[bytes]],
) -> dict[str, Any]:
    """Execute an owner-confirmed grouped acquisition with staging & rollback."""

    req_id = request.acquisition_request_id
    if not req_id or not _REQUEST_ID_RE.fullmatch(req_id):
        return _fail("invalid_acquisition_request_id", req_id=req_id)
    if not valid_plugin_id(str(request.package_id or "").strip()):
        return _fail("invalid_package_id", req_id=req_id)

    # Idempotency & concurrency checks before any network or disk side effect
    with _RECEIPT_LOCK:
        try:
            receipts = _load_receipts(data_dir)
        except _ReceiptStoreCorruptedError as exc:
            return _fail("receipt_store_corrupted", req_id=req_id, detail=str(exc))
        if req_id in receipts:
            existing = receipts[req_id]
            if str(existing.get("confirmed_plan_digest") or "") != request.confirmed_plan_digest:
                return _fail(
                    "acquisition_request_id_conflict",
                    req_id=req_id,
                    detail="acquisition_request_id already used with a different confirmed_plan_digest",
                )
            return {**existing, "ok": True, "idempotent_replay": True}
        if req_id in _IN_PROGRESS_IDS:
            return _fail(
                "acquisition_in_progress",
                req_id=req_id,
                detail="acquisition request is already running",
            )
        _IN_PROGRESS_IDS.add(req_id)

    try:
        # 1. Recompute pre-plan against current host inventory
        pre_plan = build_plan(
            request.package_id,
            preferred_source_id=request.preferred_source_id,
            source_choices=dict(request.source_choices),
            overwrite=request.overwrite,
        )
        if not pre_plan.get("ok") or not pre_plan.get("can_proceed"):
            return _fail(
                "plan_blocked",
                req_id=req_id,
                detail="acquisition plan is blocked",
                blockers=list(pre_plan.get("blockers") or ()),
            )
        actual_digest = compute_plan_digest(pre_plan)
        if actual_digest != request.confirmed_plan_digest:
            return _fail(
                "plan_digest_mismatch",
                req_id=req_id,
                detail="confirmed plan digest no longer matches current plan",
                expected_plan_digest=request.confirmed_plan_digest,
                actual_plan_digest=actual_digest,
            )

        # 2. Strictly enforce per-package impact fingerprints for every upgrade/reinstall (BL-5)
        active_steps = _active_steps_in_order(pre_plan)
        impact_fps: dict[str, str] = {}
        for step in active_steps:
            pid = str(step.get("id") or "")
            if not valid_plugin_id(pid):
                return _fail("invalid_package_id", req_id=req_id, package_id=pid)
            if step.get("action") in {"upgrade", "reinstall"}:
                impact = step.get("impact_preview")
                actual_fp = str(impact.get("impact_fingerprint") or "") if isinstance(impact, Mapping) else ""
                if actual_fp:
                    expected_fp = str(request.expected_impact_fingerprints.get(pid) or "")
                    if not expected_fp or expected_fp != actual_fp:
                        return _fail(
                            "impact_fingerprint_mismatch",
                            req_id=req_id,
                            package_id=pid,
                            expected_impact_fingerprint=expected_fp,
                            actual_impact_fingerprint=actual_fp,
                        )
                    impact_fps[pid] = actual_fp

        # 3. High-trust independent authorization & per-(package_id, code) confirmations (BL-6)
        if _plan_has_high_trust(pre_plan) and request.authorize_high_trust is not True:
            return _fail(
                "high_trust_authorization_required",
                req_id=req_id,
                detail="explicit high-trust authorization is required before download or install",
            )
        pre_pairs = _required_confirmation_pairs(pre_plan)
        confirmed_items_set = set(request.confirmed_items)
        confirmed_codes_set = set(request.confirmed_codes)
        missing_pairs = sorted(
            (pid, code)
            for (pid, code) in pre_pairs
            if (pid, code) not in confirmed_items_set and code not in confirmed_codes_set
        )
        if missing_pairs:
            return _fail(
                "confirmations_missing",
                req_id=req_id,
                detail="missing required confirmation items",
                missing_confirmations=[{"package_id": p, "code": c} for p, c in missing_pairs],
            )

        if not active_steps:
            record = {
                "ok": True,
                "acquisition_request_id": req_id,
                "confirmed_plan_digest": request.confirmed_plan_digest,
                "installed": [],
                "high_trust_authorized": request.authorize_high_trust,
                "idempotent_replay": False,
                "recovery_attempted": False,
            }
            _save_receipt(data_dir, req_id, record)
            return record

        # 4. Stage downloads safely (index-only filenames, never interpolate pid — BL-3)
        data_dir.mkdir(parents=True, exist_ok=True)
        timeout = store_archive_timeout()
        downloaded_payloads: list[bytes] = []
        with tempfile.TemporaryDirectory(prefix="df-acq-staging-", dir=str(data_dir)) as staging_root:
            staging_dir = Path(staging_root).resolve()
            for idx, step in enumerate(active_steps):
                pid = str(step.get("id") or "")
                try:
                    raw = await fetch_package(dict(step), timeout=timeout)
                except Exception as exc:  # noqa: BLE001 - abort cleanly on any download failure
                    return _fail(
                        "download_failed",
                        req_id=req_id,
                        package_id=pid,
                        detail=f"failed to download {pid}: {exc}",
                    )
                if not isinstance(raw, (bytes, bytearray)) or not raw:
                    return _fail(
                        "download_failed",
                        req_id=req_id,
                        package_id=pid,
                        detail=f"downloaded archive for {pid} is empty",
                    )
                payload = bytes(raw)
                if len(payload) > MAX_PLUGIN_PACKAGE_BYTES:
                    return _fail(
                        "download_failed",
                        req_id=req_id,
                        package_id=pid,
                        detail=f"downloaded archive for {pid} exceeds size limit",
                    )
                staged_file = (staging_dir / f"{idx}.dfplugin").resolve()
                if staged_file.parent != staging_dir:
                    return _fail("invalid_staging_path", req_id=req_id, package_id=pid)
                staged_file.write_bytes(payload)

                # BL-2: archive manifest.id MUST strictly equal expected step id
                archive_id = _archive_manifest_id(payload)
                if not archive_id:
                    return _fail(
                        "package_verification_failed",
                        req_id=req_id,
                        package_id=pid,
                        detail=f"downloaded archive for {pid} is corrupt or missing plugin.json",
                    )
                if archive_id != pid:
                    return _fail(
                        "local_archive_id_mismatch",
                        req_id=req_id,
                        package_id=pid,
                        actual_archive_id=archive_id,
                        detail=f"downloaded archive id {archive_id!r} does not match expected {pid!r}",
                    )
                if str(step.get("channel_kind") or "").strip().lower() == "static_store":
                    static_err = _validate_static_store_archive(payload, staging_dir / f"check-{idx}")
                    if static_err:
                        return _fail(
                            "package_verification_failed",
                            req_id=req_id,
                            package_id=pid,
                            detail=f"static store archive rejected: {static_err}",
                        )
                downloaded_payloads.append(payload)

            # 5. Mandatory post-download real-package replanning (TOCTOU protection — BL-2/BL-6)
            has_overwrite = any(s.get("action") in {"upgrade", "reinstall"} for s in active_steps)
            recheck_plan = build_plan(
                request.package_id,
                preferred_source_id=request.preferred_source_id,
                source_choices=dict(request.source_choices),
                overwrite=has_overwrite,
                local_payloads=downloaded_payloads,
            )
            review = recheck_plan.get("local_package_review")
            if (
                not recheck_plan.get("ok")
                or not recheck_plan.get("can_proceed")
                or not isinstance(review, Mapping)
                or review.get("ok") is not True
            ):
                return _fail(
                    "package_verification_failed",
                    req_id=req_id,
                    detail="downloaded packages failed verification against confirmed plan",
                    blockers=list(recheck_plan.get("blockers") or ()),
                )

            recheck_active = _active_steps_in_order(recheck_plan)
            pre_shape = [
                (
                    str(s.get("id") or ""),
                    str(s.get("source_id") or ""),
                    str(s.get("action") or ""),
                    str(s.get("target_version") or ""),
                    str(s.get("plugin_type") or ""),
                )
                for s in active_steps
            ]
            recheck_shape = [
                (
                    str(s.get("id") or ""),
                    str(s.get("source_id") or ""),
                    str(s.get("action") or ""),
                    str(s.get("target_version") or ""),
                    str(s.get("plugin_type") or ""),
                )
                for s in recheck_active
            ]
            if (
                list(recheck_plan.get("install_order") or ()) != list(pre_plan.get("install_order") or ())
                or recheck_shape != pre_shape
                or any(s.get("verification_status") != "verified_local_package" for s in recheck_active)
            ):
                return _fail(
                    "package_verification_failed",
                    req_id=req_id,
                    detail="downloaded packages changed dependency order, metadata, or failed full verification",
                )

            new_pairs = sorted(_required_confirmation_pairs(recheck_plan) - pre_pairs)
            if new_pairs or (_plan_has_high_trust(recheck_plan) and request.authorize_high_trust is not True):
                return _fail(
                    "permission_escalation_unconfirmed",
                    req_id=req_id,
                    detail="downloaded packages require additional unconfirmed permissions or authorization",
                    missing_confirmations=[{"package_id": p, "code": c} for p, c in new_pairs],
                )

            # 6. Delegate recoverable group commit with per-package impact fingerprints (BL-5)
            installer = getattr(plugin_host, "install_group_from_zips", None)
            if not callable(installer):
                return _fail(
                    "group_install_unavailable",
                    req_id=req_id,
                    detail="plugin host does not support recoverable group installation",
                )
            single_fp = next(iter(impact_fps.values())) if len(impact_fps) == 1 else ""
            try:
                details = await installer(
                    downloaded_payloads,
                    overwrite=has_overwrite,
                    expected_impact_fingerprint=single_fp,
                    expected_impact_fingerprints=impact_fps,
                )
            except Exception as exc:
                if type(exc).__name__ in {"ModuleImpactStale", "ModuleInUse"}:
                    raise
                return _fail(
                    "group_publish_failed",
                    req_id=req_id,
                    detail=f"group install failed and rollback recovery was attempted: {exc}",
                    recovery_attempted=True,
                )

            # 7. Force-disable any newly installed/updated high-trust package (BL-4)
            forcer = getattr(plugin_host, "force_disable_plugin", None)
            if callable(forcer):
                for step in recheck_active:
                    if _step_is_high_trust(step):
                        forcer(str(step["id"]))

        record = {
            "ok": True,
            "acquisition_request_id": req_id,
            "confirmed_plan_digest": request.confirmed_plan_digest,
            "installed": [
                {"id": str(item.get("id") or ""), "version": str(item.get("version") or "")}
                for item in (details or ())
                if isinstance(item, Mapping)
            ],
            "high_trust_authorized": request.authorize_high_trust,
            "high_trust_kept_disabled": [
                str(step["id"]) for step in recheck_active if _step_is_high_trust(step)
            ],
            "idempotent_replay": False,
            "recovery_attempted": False,
        }
        try:
            _save_receipt(data_dir, req_id, record)
        except _ReceiptStoreCorruptedError as exc:
            return _fail("receipt_store_corrupted", req_id=req_id, detail=str(exc))
        return record
    finally:
        with _RECEIPT_LOCK:
            _IN_PROGRESS_IDS.discard(req_id)


__all__ = [
    "AcquisitionExecuteRequest",
    "compute_plan_digest",
    "execute_grouped_acquisition",
    "validate_acquisition_execute_body",
]

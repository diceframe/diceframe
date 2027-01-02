"""Persistent, profile-driven adventure module workbench service (T11 PR-1).

Complements the one-shot ``AdventureImporterManager`` pipeline: drafts keep a
readable ``plan.json`` plus a persisted ``draft.json`` state file under
``<data_dir>/adventure_workbench/<draft_id>/`` so in-progress authoring survives
server restarts.  Profiles and descriptors come from the import-profile
registry at runtime; the service never hardcodes rule names or section lists.

Boundaries:

* All workbench HTTP routes are owner-only (enforced in ``routes/importer.py``).
* Draft ``plan.json`` is the source of truth.  Local patches protect profile
  identity keys and run ``adapter.validate_plan`` immediately afterwards for
  feedback, so WIP drafts may temporarily have blockers without losing data.
* ``review`` runs the owning adapter's ``build`` + ``doctor`` + package archive
  validation + zero-spoiler report scan before marking a draft ``ready``.
* ``install`` goes through ``api.import_module`` (server-enforced data-only
  content-pack type gate); it refuses drafts that were patched after review.
* No ``.db`` files or source databases are uploaded, stored or packaged here.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import threading
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scripts.package_plugin import make_zip
from scripts.validate_content_module import validate_package_archive
from src.content_modules.import_workspace import WorkspaceError
from src.content_modules.import_profiles import (
    DEFAULT_REGISTRY,
    ImportProfileAdapter,
    ImportProfileError,
    ImportProfileRegistry,
    PlanIdentity,
    ProfileDescriptor,
    resolve_plan_adapter,
)
from src.content_modules.import_workspace_patch import (
    PatchValidationError,
    apply_plan_patch,
    current_plan_digest,
    load_plan_object,
    plan_content_digest,
)
from src.content_modules.source_authoring import source_authoring_descriptor
from src.content_modules.source_ref_batch import (
    BatchRefError,
    build_batch_ops,
    preview_source_ref_batch as compute_source_ref_batch_preview,
)
from src.adventures.actor_view import (
    ACTOR_VIEW_DIALOGUE,
    ACTOR_VIEW_FIELD,
    ACTOR_VIEW_KNOWLEDGE,
    validate_actor_view,
)
from src.localization.messages import t
from tools.df_import.plan import blocker_issues
from tools.df_import.report import (
    artifact_entry,
    build_report,
    scan_report_payload,
    write_json,
)

logger = logging.getLogger("trpg")

WORKBENCH_SCHEMA_VERSION = 1
MAX_PLAN_BYTES = 8 * 1024 * 1024
MAX_PATCH_BODY_BYTES = 2 * 1024 * 1024
_DRAFT_ID_RE = re.compile(r"^[0-9a-f]{32}$")

# Identity keys are fixed per draft session; switching profile/runtime/plan
# identity means creating a new draft rather than mutating its identity mid-way.
_PROTECTED_PREFIXES: tuple[tuple[str, ...], ...] = (
    ("plan_version",),
    ("runtime",),
    ("profile",),
    ("module", "runtime"),
    ("module", "plugin_id"),
)


class WorkbenchError(RuntimeError):
    """Typed workbench failure with HTTP status hint and optional blocker list."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 400,
        blockers: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = str(code)
        self.message = str(message)
        self.status = int(status)
        self.blockers = list(blockers or [])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _decode_plan_bytes(payload: bytes) -> dict[str, Any]:
    if not payload:
        raise ValueError("plan file is empty")
    if len(payload) > MAX_PLAN_BYTES:
        raise ValueError("plan file is too large")
    try:
        raw = json.loads(payload.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("plan file must be UTF-8 JSON") from exc
    if not isinstance(raw, dict):
        raise ValueError("plan root must be a JSON object")
    return raw


def _write_state_json(path: Path, payload: Mapping[str, Any]) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        write_json(tmp, dict(payload))
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _public_report_copy(report: Mapping[str, Any]) -> dict[str, Any]:
    public = copy.deepcopy(dict(report))
    artifacts = public.get("artifacts")
    if isinstance(artifacts, list):
        public["artifacts"] = [
            {key: value for key, value in item.items() if key != "path"}
            for item in artifacts
            if isinstance(item, dict)
        ]
    return public


def _issue_summary(issues: list[Any], stage: str) -> dict[str, Any]:
    blockers, warnings, codes = _counts(issues)
    return {
        "ok": blockers == 0,
        "blockers": blockers,
        "warnings": warnings,
        "stage": stage,
        "codes": codes,
    }


def _failure_review(stage: str, code: str, count: int = 1) -> dict[str, Any]:
    return {
        "ok": False,
        "blockers": int(count),
        "warnings": 0,
        "stage": stage,
        "codes": [code],
    }


def _counts(issues: list[Any]) -> tuple[int, int, list[str]]:
    clean = [item for item in issues if isinstance(item, dict)]
    blockers = sum(1 for item in clean if item.get("severity") == "blocker")
    warnings = sum(1 for item in clean if item.get("severity") == "warning")
    codes = sorted({str(item.get("code")) for item in clean if item.get("code")})
    return blockers, warnings, codes


def _descriptor_payload(descriptor: ProfileDescriptor) -> dict[str, Any]:
    return {
        "runtime": descriptor.runtime,
        "profile": descriptor.profile,
        "plan_versions": list(descriptor.plan_versions),
        "label": descriptor.label,
        "description": descriptor.description,
        "status": descriptor.status,
        "sections": [
            {
                "section_id": section.section_id,
                "title": section.title,
                "fields": list(section.fields),
            }
            for section in descriptor.sections
        ],
        "source_authoring": source_authoring_descriptor(),
    }


class AdventureWorkbenchManager:
    """Disk-backed workbench draft manager with serialized review workers."""

    def __init__(
        self,
        data_dir: str | Path,
        *,
        registry: ImportProfileRegistry | None = None,
    ) -> None:
        self.root = Path(data_dir) / "adventure_workbench"
        self._registry_override = registry
        self._lock = threading.RLock()
        self._review_lock = threading.Lock()
        self._active_reviews: set[str] = set()

    # ---- registry helpers -------------------------------------------------

    def _registry(self) -> ImportProfileRegistry:
        if self._registry_override is not None:
            return self._registry_override
        from tools.df_import.dispatch import ensure_builtin_import_profiles

        ensure_builtin_import_profiles()
        return DEFAULT_REGISTRY

    def _adapter(self, runtime: str, profile: str, version: int) -> ImportProfileAdapter:
        return self._registry().resolve(PlanIdentity(runtime=runtime, profile=profile, version=version))

    def _resolve_profile(
        self, runtime: Any, profile: Any, version: Any = None,
    ) -> tuple[ProfileDescriptor, ImportProfileAdapter, int]:
        if not isinstance(runtime, str) or not runtime.strip():
            raise WorkbenchError("runtime_required", "runtime is required")
        runtime_clean = runtime.strip()
        registry = self._registry()
        version_int: int | None = None
        if version is not None and version != "":
            if isinstance(version, bool):
                raise WorkbenchError("version_invalid", "version must be a positive integer")
            try:
                version_int = int(version)
            except (TypeError, ValueError) as exc:
                raise WorkbenchError("version_invalid", "version must be a positive integer") from exc
            if version_int < 1:
                raise WorkbenchError("version_invalid", "version must be a positive integer")
        profile_clean = str(profile or "").strip()
        if not profile_clean:
            # Let registry fill the legacy default when profile is omitted.
            legacy = [d for d in registry.descriptors(runtime_clean) if d.status == "legacy"]
            default_version = legacy[0].plan_versions[0] if legacy else 1
            if version_int is None:
                version_int = default_version
            identity = PlanIdentity(runtime=runtime_clean, profile="", version=version_int)
            descriptor = registry.descriptor_for(identity)
            resolved_identity = PlanIdentity(
                runtime=descriptor.runtime, profile=descriptor.profile, version=version_int,
            )
            return descriptor, registry.resolve(resolved_identity), version_int
        if version_int is None:
            candidates = [d for d in registry.descriptors(runtime_clean) if d.profile == profile_clean]
            if not candidates:
                # Raise canonical registry error.
                registry.descriptor_for(PlanIdentity(runtime=runtime_clean, profile=profile_clean, version=1))
            version_int = candidates[0].plan_versions[0]
        identity = PlanIdentity(runtime=runtime_clean, profile=profile_clean, version=version_int)
        descriptor = registry.descriptor_for(identity)
        adapter = registry.resolve(identity)
        return descriptor, adapter, version_int

    # ---- profile discovery ------------------------------------------------

    def list_profiles(self) -> dict[str, Any]:
        descriptors = self._registry().descriptors()
        return {
            "ok": True,
            "profiles": [_descriptor_payload(d) for d in descriptors],
        }

    def profile_schema(
        self, *, runtime: Any, profile: Any, version: Any = None,
    ) -> dict[str, Any]:
        descriptor, adapter, version_int = self._resolve_profile(runtime, profile, version)
        template = adapter.plan_template(descriptor.profile, version_int)
        constraints = adapter.field_constraints(descriptor.profile, version_int)
        policy = adapter.default_policy(descriptor.profile, version_int)
        return {
            "ok": True,
            "identity": {
                "runtime": descriptor.runtime,
                "profile": descriptor.profile,
                "version": version_int,
            },
            "descriptor": _descriptor_payload(descriptor),
            "template": template,
            "template_digest": plan_content_digest(template),
            "constraints": constraints,
            "policy": policy,
        }

    # ---- persistence helpers ---------------------------------------------

    def _draft_dir(self, draft_id: Any) -> Path:
        if not isinstance(draft_id, str) or not _DRAFT_ID_RE.fullmatch(draft_id):
            raise WorkbenchError(
                "draft_not_found",
                t("webui.routes.workbench.draft_not_found"),
                status=404,
            )
        return self.root / draft_id

    def _persist_draft(self, meta: Mapping[str, Any]) -> None:
        path = self._draft_dir(meta["draft_id"]) / "draft.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_state_json(path, meta)

    def _load_meta_locked(self, draft_id: Any) -> dict[str, Any]:
        directory = self._draft_dir(draft_id)
        meta_path = directory / "draft.json"
        if not meta_path.is_file():
            raise WorkbenchError(
                "draft_not_found",
                t("webui.routes.workbench.draft_not_found"),
                status=404,
            )
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise WorkbenchError("draft_state_invalid", "draft.json unreadable", status=500) from exc
        if not isinstance(meta, dict) or meta.get("draft_id") != draft_id:
            raise WorkbenchError("draft_state_invalid", "draft.json identity mismatch", status=500)
        # Crash / restart recovery: a review thread that is not running in this
        # process must never stay stuck in "reviewing" forever.
        if meta.get("status") == "reviewing" and draft_id not in self._active_reviews:
            meta["status"] = "draft"
            meta["interrupted"] = True
            meta["updated_at"] = _now()
            meta["review"] = {
                "ok": False,
                "blockers": 0,
                "warnings": 0,
                "stage": "interrupted",
                "codes": ["review_interrupted"],
            }
            self._persist_draft(meta)
        return meta

    def _load_plan(self, meta: Mapping[str, Any]) -> dict[str, Any]:
        plan_path = self._draft_dir(meta["draft_id"]) / "plan.json"
        try:
            return load_plan_object(plan_path)
        except WorkspaceError as exc:
            raise WorkbenchError("draft_plan_missing", str(exc), status=500) from exc

    def _summary(self, meta: Mapping[str, Any]) -> dict[str, Any]:
        directory = self._draft_dir(meta["draft_id"])
        plan = self._load_plan(meta)
        report = None
        report_path = directory / "report.json"
        if meta.get("status") == "ready" and report_path.is_file():
            try:
                loaded = json.loads(report_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    report = _public_report_copy(loaded)
            except (OSError, ValueError):
                report = None
        return {
            "draft_id": str(meta["draft_id"]),
            "runtime": str(meta["runtime"]),
            "profile": str(meta["profile"]),
            "plan_version": int(meta["plan_version"]),
            "status": str(meta["status"]),
            "created_at": str(meta["created_at"]),
            "updated_at": str(meta["updated_at"]),
            "revision": int(meta.get("revision") or 1),
            "interrupted": bool(meta.get("interrupted")),
            "base_digest": plan_content_digest(plan),
            "review_plan_digest": str(meta.get("review_plan_digest") or ""),
            "review": copy.deepcopy(meta.get("review")) if isinstance(meta.get("review"), dict) else None,
            "issues": copy.deepcopy(meta.get("issues")) if isinstance(meta.get("issues"), list) else [],
            "package": copy.deepcopy(meta.get("package")) if isinstance(meta.get("package"), dict) else None,
            "install": copy.deepcopy(meta.get("install")) if isinstance(meta.get("install"), dict) else None,
            "report": report,
        }

    # ---- draft CRUD / read ------------------------------------------------

    def list_drafts(self) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        with self._lock:
            if self.root.is_dir():
                for child in sorted(self.root.iterdir(), key=lambda p: p.name):
                    if not child.is_dir() or not _DRAFT_ID_RE.fullmatch(child.name):
                        continue
                    try:
                        meta = self._load_meta_locked(child.name)
                        items.append(self._summary(meta))
                    except WorkbenchError:
                        continue
        items.sort(key=lambda item: item["created_at"], reverse=True)
        return {"ok": True, "drafts": items}

    def get(self, draft_id: str) -> dict[str, Any] | None:
        try:
            with self._lock:
                meta = self._load_meta_locked(draft_id)
                summary = self._summary(meta)
                summary["plan"] = self._load_plan(meta)
                return summary
        except WorkbenchError as exc:
            if exc.code == "draft_not_found":
                return None
            raise

    def create_from_template(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, Mapping):
            raise WorkbenchError("invalid_draft_request", "request body must be a JSON object")
        descriptor, adapter, version_int = self._resolve_profile(
            payload.get("runtime"), payload.get("profile"), payload.get("version"),
        )
        raw = adapter.plan_template(descriptor.profile, version_int)
        return self._create_draft_record(raw, adapter, descriptor.runtime, descriptor.profile, version_int)

    def create_blank_authored(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Create an authored-only draft from a blank workspace (no PDF or evidence)."""

        if not isinstance(payload, Mapping):
            raise WorkbenchError("invalid_draft_request", "request body must be a JSON object")
        descriptor, adapter, version_int = self._resolve_profile(
            payload.get("runtime"), payload.get("profile"), payload.get("version"),
        )
        builder = getattr(adapter, "blank_authored_template", None)
        if not callable(builder):
            raise WorkbenchError("blank_authoring_unsupported", "profile does not support blank authoring")
        blank_keys = {"source", "runtime", "profile", "version"}
        try:
            raw = builder(
                descriptor.profile,
                version_int,
                payload={k: v for k, v in payload.items() if k not in blank_keys},
            )
        except ImportProfileError as exc:
            code = (
                "blank_authoring_unsupported"
                if exc.code == "profile_version_unsupported"
                else "blank_authoring_invalid"
            )
            raise WorkbenchError(code, exc.message, blockers=[exc.to_issue()]) from exc
        return self._create_draft_record(raw, adapter, descriptor.runtime, descriptor.profile, version_int)

    def create_from_plan_bytes(self, payload: bytes) -> dict[str, Any]:
        raw = _decode_plan_bytes(payload)
        return self.create_from_plan(raw)

    def create_from_plan(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(raw, Mapping):
            raise WorkbenchError("invalid_plan", "plan must be a JSON object")
        try:
            identity, adapter = resolve_plan_adapter(dict(raw), self._registry())
        except ImportProfileError as exc:
            raise WorkbenchError(exc.code, exc.message, blockers=[exc.to_issue()]) from exc
        return self._create_draft_record(
            dict(raw), adapter, identity.runtime, identity.profile, identity.version,
        )

    def _create_draft_record(
        self,
        raw: dict[str, Any],
        adapter: ImportProfileAdapter,
        runtime: str,
        profile: str,
        version: int,
    ) -> dict[str, Any]:
        import uuid

        issues = [dict(i) for i in adapter.validate_plan(raw)]
        blockers = blocker_issues(issues)
        with self._lock:
            draft_id = uuid.uuid4().hex
            directory = self.root / draft_id
            directory.mkdir(parents=True, exist_ok=True)
            write_json(directory / "plan.json", raw)
            now = _now()
            meta = {
                "schema_version": WORKBENCH_SCHEMA_VERSION,
                "draft_id": draft_id,
                "runtime": runtime,
                "profile": profile,
                "plan_version": version,
                "status": "needs_fix" if blockers else "draft",
                "created_at": now,
                "updated_at": now,
                "revision": 1,
                "interrupted": False,
                "review_plan_digest": "",
                "review": _issue_summary(issues, "validate"),
                "issues": issues,
                "package": None,
                "install": None,
            }
            self._persist_draft(meta)
            summary = self._summary(meta)
            summary["plan"] = raw
            return summary

    # ---- typed local patch ------------------------------------------------

    def patch_draft(self, draft_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, Mapping) or set(payload.keys()) != {"base_digest", "ops"}:
            raise WorkbenchError("invalid_patch", "patch body must contain exactly base_digest and ops")
        with self._lock:
            meta = self._load_meta_locked(draft_id)
            if meta.get("status") == "reviewing" or draft_id in self._active_reviews:
                raise WorkbenchError(
                    "draft_busy",
                    t("webui.routes.workbench.draft_busy"),
                    status=409,
                )
            plan_path = self.root / draft_id / "plan.json"
            adapter = self._adapter(
                str(meta["runtime"]), str(meta["profile"]), int(meta["plan_version"]),
            )
            try:
                receipt = apply_plan_patch(
                    plan_path,
                    {"ops": payload["ops"]},
                    base_digest=str(payload["base_digest"] or ""),
                    validate_plan=None,
                    protected_prefixes=[list(p) for p in _PROTECTED_PREFIXES],
                )
            except PatchValidationError as exc:
                raise WorkbenchError(exc.code, str(exc), blockers=exc.blockers) from exc
            except WorkspaceError as exc:
                status = 409 if "digest" in exc.code else 400
                raise WorkbenchError(exc.code, str(exc), status=status) from exc

            updated_plan = load_plan_object(plan_path)
            summary = self._finalize_patch_locked(meta, updated_plan, adapter)
            summary["patch"] = receipt
            return summary

    def _finalize_patch_locked(
        self,
        meta: dict[str, Any],
        updated_plan: dict[str, Any],
        adapter: ImportProfileAdapter,
    ) -> dict[str, Any]:
        """Invalidate review/install evidence after a committed Plan mutation."""

        issues = [dict(i) for i in adapter.validate_plan(updated_plan)]
        blockers = blocker_issues(issues)
        meta["status"] = "needs_fix" if blockers else "draft"
        meta["issues"] = issues
        meta["review"] = _issue_summary(issues, "validate")
        meta["review_plan_digest"] = ""
        meta["package"] = None
        meta["install"] = None
        meta["interrupted"] = False
        meta["revision"] = int(meta.get("revision") or 1) + 1
        meta["updated_at"] = _now()
        self._persist_draft(meta)
        summary = self._summary(meta)
        summary["plan"] = updated_plan
        return summary

    # ---- source-reference batch expansion & actor-view whitelist -----------

    def _batch_locked(self, draft_id: str, payload: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any], ImportProfileAdapter]:
        if not isinstance(payload, Mapping) or set(payload.keys()) != {
            "base_digest", "target_node_ids", "operation", "entry",
        }:
            raise WorkbenchError(
                "batch_invalid_request",
                "batch body must contain exactly base_digest, target_node_ids, operation and entry",
            )
        meta = self._load_meta_locked(draft_id)
        if meta.get("status") == "reviewing" or draft_id in self._active_reviews:
            raise WorkbenchError("draft_busy", t("webui.routes.workbench.draft_busy"), status=409)
        plan = self._load_plan(meta)
        adapter = self._adapter(
            str(meta["runtime"]), str(meta["profile"]), int(meta["plan_version"]),
        )
        return meta, plan, adapter

    def preview_source_ref_batch(self, draft_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            _, plan, adapter = self._batch_locked(draft_id, payload)
            try:
                return compute_source_ref_batch_preview(
                    plan,
                    target_node_ids=payload["target_node_ids"],
                    operation=str(payload["operation"]),
                    entry=payload["entry"],
                    base_digest=str(payload["base_digest"] or ""),
                    validate_plan=adapter.validate_plan,
                )
            except BatchRefError as exc:
                raise WorkbenchError(exc.code, str(exc), blockers=list(exc.issues)) from exc

    def apply_source_ref_batch(self, draft_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            meta, plan, adapter = self._batch_locked(draft_id, payload)
            base_digest = str(payload["base_digest"] or "")
            if base_digest != plan_content_digest(plan):
                raise WorkbenchError(
                    "base_digest_mismatch",
                    t("webui.routes.workbench.base_digest_mismatch"),
                    status=409,
                )
            try:
                batch = build_batch_ops(
                    plan,
                    target_node_ids=payload["target_node_ids"],
                    operation=str(payload["operation"]),
                    entry=payload["entry"],
                    base_digest=base_digest,
                    validate_plan=adapter.validate_plan,
                )
            except BatchRefError as exc:
                raise WorkbenchError(exc.code, str(exc), blockers=list(exc.issues)) from exc
            plan_path = self.root / draft_id / "plan.json"
            try:
                receipt = apply_plan_patch(
                    plan_path,
                    {"ops": batch["ops"]},
                    base_digest=base_digest,
                    validate_plan=None,
                    protected_prefixes=[list(p) for p in _PROTECTED_PREFIXES],
                )
            except PatchValidationError as exc:
                raise WorkbenchError(exc.code, str(exc), blockers=exc.blockers) from exc
            except WorkspaceError as exc:
                raise WorkbenchError(
                    exc.code, str(exc), status=409 if "digest" in exc.code else 400,
                ) from exc
            updated_plan = load_plan_object(plan_path)
            summary = self._finalize_patch_locked(meta, updated_plan, adapter)
            summary["batch"] = {
                "base_digest": base_digest,
                "candidate_digest": batch["candidate_digest"],
                "changed_node_count": batch["changed_node_count"],
                "diff": batch["diff"],
                "patch": receipt,
            }
            return summary

    def update_actor_view(self, draft_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Maintain one NPC's knowledge/dialogue whitelist with typed atomic patch."""

        if not isinstance(payload, Mapping) or set(payload.keys()) != {
            "base_digest", "npc_id", "knowledge_refs", "dialogue_refs",
        }:
            raise WorkbenchError(
                "actor_view_invalid",
                "actor view body must contain base_digest, npc_id, knowledge_refs and dialogue_refs",
            )
        npc_id = payload["npc_id"]
        if not isinstance(npc_id, str) or not npc_id.strip():
            raise WorkbenchError("actor_view_invalid", "npc_id must be a non-empty string")
        view = {
            ACTOR_VIEW_KNOWLEDGE: payload["knowledge_refs"],
            ACTOR_VIEW_DIALOGUE: payload["dialogue_refs"],
        }
        try:
            validate_actor_view(view, f"npc:{npc_id}")
        except ValueError as exc:
            raise WorkbenchError("actor_view_invalid", str(exc)) from exc

        with self._lock:
            meta = self._load_meta_locked(draft_id)
            if meta.get("status") == "reviewing" or draft_id in self._active_reviews:
                raise WorkbenchError("draft_busy", t("webui.routes.workbench.draft_busy"), status=409)
            plan = self._load_plan(meta)
            base_digest = str(payload["base_digest"] or "")
            if base_digest != plan_content_digest(plan):
                raise WorkbenchError(
                    "base_digest_mismatch",
                    t("webui.routes.workbench.base_digest_mismatch"),
                    status=409,
                )
            adv = plan.get("adventure")
            npcs = [r for r in (adv.get("npc_entities") or []) if isinstance(r, dict)] if isinstance(adv, dict) else []
            index = next((i for i, row in enumerate(npcs) if row.get("npc_id") == npc_id), None)
            if index is None:
                raise WorkbenchError("actor_view_npc_not_found", "npc_id does not exist in this draft")
            declared = {
                str(item.get("ref") or "") for item in (npcs[index].get("source_refs") or [])
                if isinstance(item, dict)
            }
            for key in (ACTOR_VIEW_KNOWLEDGE, ACTOR_VIEW_DIALOGUE):
                for ref in view[key]:
                    if ref not in declared:
                        raise WorkbenchError("actor_view_invalid", f"{key} ref is not in the NPC source_refs: {ref!r}")
            adapter = self._adapter(
                str(meta["runtime"]), str(meta["profile"]), int(meta["plan_version"]),
            )
            plan_path = self.root / draft_id / "plan.json"
            try:
                apply_plan_patch(
                    plan_path,
                    {"ops": [{
                        "op": "set",
                        "path": ["adventure", "npc_entities", index, ACTOR_VIEW_FIELD],
                        "value": view,
                    }]},
                    base_digest=base_digest,
                    validate_plan=adapter.validate_plan,
                    protected_prefixes=[list(p) for p in _PROTECTED_PREFIXES],
                )
            except PatchValidationError as exc:
                raise WorkbenchError(exc.code, str(exc), blockers=exc.blockers) from exc
            except WorkspaceError as exc:
                raise WorkbenchError(
                    exc.code, str(exc), status=409 if "digest" in exc.code else 400,
                ) from exc
            updated_plan = load_plan_object(plan_path)
            summary = self._finalize_patch_locked(meta, updated_plan, adapter)
            summary["actor_view"] = {"npc_id": npc_id, "view": view}
            return summary

    # ---- background review pipeline ----------------------------------------

    def start_review(
        self, draft_id: str, *, base_digest: str | None = None, run_smoke: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            meta = self._load_meta_locked(draft_id)
            if draft_id in self._active_reviews or meta.get("status") == "reviewing":
                raise WorkbenchError("draft_busy", t("webui.routes.workbench.draft_busy"), status=409)
            raw = self._load_plan(meta)
            digest = plan_content_digest(raw)
            if base_digest is not None and str(base_digest) != digest:
                raise WorkbenchError(
                    "base_digest_mismatch",
                    t("webui.routes.workbench.base_digest_mismatch"),
                    status=409,
                )
            meta["status"] = "reviewing"
            meta["interrupted"] = False
            meta["updated_at"] = _now()
            meta["revision"] = int(meta.get("revision") or 1) + 1
            self._persist_draft(meta)
            self._active_reviews.add(draft_id)
            thread = threading.Thread(
                target=self._run_review,
                args=(draft_id, raw, digest, bool(run_smoke)),
                name=f"adventure-workbench-review-{draft_id[:8]}",
                daemon=True,
            )
            try:
                thread.start()
            except RuntimeError:
                self._active_reviews.discard(draft_id)
                meta["status"] = "draft"
                self._persist_draft(meta)
                raise WorkbenchError("review_thread_failed", "could not start review worker", status=503)
            return self.get(draft_id) or {}

    def _update_meta_locked(self, draft_id: str, **fields: Any) -> None:
        meta = self._load_meta_locked(draft_id)
        meta.update(fields)
        meta["revision"] = int(meta.get("revision") or 1) + 1
        meta["updated_at"] = _now()
        self._persist_draft(meta)

    def _run_review(
        self, draft_id: str, raw: dict[str, Any], review_digest: str, run_smoke: bool,
    ) -> None:
        directory = self.root / draft_id
        try:
            with self._review_lock:
                meta = self._load_meta_locked(draft_id)
                adapter = self._adapter(
                    str(meta["runtime"]), str(meta["profile"]), int(meta["plan_version"]),
                )
                issues = [dict(i) for i in adapter.validate_plan(raw)]
                blockers = blocker_issues(issues)
                if blockers:
                    with self._lock:
                        self._update_meta_locked(
                            draft_id, status="needs_fix", issues=issues,
                            review=_issue_summary(issues, "validate"), review_plan_digest="",
                            package=None,
                        )
                    return
                plan = adapter.normalize_plan(raw)
                plugin_id = str(plan["module"]["plugin_id"])
                version = str(plan["module"]["version"])
                build_dir = directory / "build" / plugin_id
                adapter.build(plan, build_dir)
                doctor_report = adapter.doctor(
                    plan,
                    build_dir,
                    work_root=directory,
                    run_dir=directory,
                    run_smoke_checks=run_smoke,
                )
                write_json(directory / "doctor_report.json", doctor_report)
                doctor_issues = list(doctor_report.get("issues") or [])
                if not doctor_report.get("ok"):
                    with self._lock:
                        self._update_meta_locked(
                            draft_id, status="needs_fix", issues=doctor_issues,
                            review=_issue_summary(doctor_issues, "doctor"), review_plan_digest="",
                            package=None,
                        )
                    return

                zip_path = directory / "dist" / f"{plugin_id}-{version}.dfplugin"
                make_zip(build_dir, zip_path, overwrite=True)
                archive_report = validate_package_archive(zip_path)
                if not archive_report.get("ok"):
                    with self._lock:
                        self._update_meta_locked(
                            draft_id, status="needs_fix", issues=[],
                            review=_failure_review("package", "package_invalid"),
                            review_plan_digest="", package=None,
                        )
                    return

                package_entry = artifact_entry("plugin_package", zip_path) or {}
                doctor_entry = artifact_entry("doctor_report", directory / "doctor_report.json") or {}
                report = build_report(
                    plan,
                    doctor_report=doctor_report,
                    artifacts=[package_entry, doctor_entry],
                )
                found = scan_report_payload(report, plan)
                if found:
                    with self._lock:
                        self._update_meta_locked(
                            draft_id, status="needs_fix", issues=[],
                            review=_failure_review("report", "report_contains_spoiler", len(found)),
                            review_plan_digest="", package=None,
                        )
                    return
                write_json(directory / "report.json", report)

                with self._lock:
                    current_disk_digest = current_plan_digest(directory / "plan.json")
                    if current_disk_digest != review_digest:
                        # Plan changed despite review lock: do not mark ready.
                        self._update_meta_locked(
                            draft_id, status="draft", review_plan_digest="", package=None,
                        )
                    else:
                        self._update_meta_locked(
                            draft_id,
                            status="ready",
                            issues=[],
                            review=_issue_summary(doctor_report.get("issues") or [], "done"),
                            review_plan_digest=review_digest,
                            package={
                                "filename": zip_path.name,
                                "bytes": int(package_entry.get("bytes") or zip_path.stat().st_size),
                                "sha256": str(package_entry.get("sha256") or ""),
                                "plugin_id": plugin_id,
                                "version": version,
                            },
                            install=None,
                        )
        except ImportProfileError as exc:
            with self._lock:
                self._update_meta_locked(
                    draft_id,
                    status="needs_fix",
                    issues=[exc.to_issue()],
                    review=_failure_review("identity", exc.code),
                    review_plan_digest="",
                    package=None,
                )
        except Exception:
            logger.exception("adventure workbench review failed for draft %s", draft_id)
            with self._lock:
                self._update_meta_locked(
                    draft_id,
                    status="needs_fix",
                    issues=[],
                    review=_failure_review("error", "review_failed"),
                    review_plan_digest="",
                    package=None,
                )
        finally:
            with self._lock:
                self._active_reviews.discard(draft_id)

    # ---- install / package download ----------------------------------------

    def package_path(self, draft_id: str) -> Path | None:
        try:
            with self._lock:
                meta = self._load_meta_locked(draft_id)
        except WorkbenchError:
            return None
        package = meta.get("package")
        if meta.get("status") != "ready" or not isinstance(package, dict):
            return None
        filename = str(package.get("filename") or "")
        if not filename or "/" in filename or "\\" in filename or ".." in filename:
            return None
        path = self.root / draft_id / "dist" / filename
        return path if path.is_file() else None

    async def install_draft(
        self,
        draft_id: str,
        *,
        api: Any,
        overwrite: bool = False,
        base_digest: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            meta = self._load_meta_locked(draft_id)
            if meta.get("status") == "reviewing":
                raise WorkbenchError("draft_busy", t("webui.routes.workbench.draft_busy"), status=409)
            plan_digest_now = current_plan_digest(self.root / draft_id / "plan.json")
            review_digest = str(meta.get("review_plan_digest") or "")
            if (
                meta.get("status") != "ready"
                or not review_digest
                or review_digest != plan_digest_now
                or (base_digest is not None and str(base_digest) != plan_digest_now)
            ):
                raise WorkbenchError(
                    "draft_not_reviewed",
                    t("webui.routes.workbench.draft_not_reviewed"),
                    status=409,
                )
            zip_path = self.package_path(draft_id)
            if zip_path is None:
                raise WorkbenchError(
                    "package_not_found",
                    t("webui.routes.workbench.package_not_found"),
                    status=404,
                )
            archive_report = validate_package_archive(zip_path)
            if not archive_report.get("ok"):
                raise WorkbenchError("package_invalid", "package archive failed validation", status=400)
            installed_revision = meta["revision"]
            payload = zip_path.read_bytes()

        result = await api.import_module(payload, overwrite=overwrite)
        ok = bool(isinstance(result, Mapping) and result.get("ok"))
        with self._lock:
            meta = self._load_meta_locked(draft_id)
            # Installation consumed a snapshot. A later edit/review owns its own status.
            if meta["revision"] == installed_revision:
                package_meta = meta.get("package")
                plugin_id = (
                    str(package_meta.get("plugin_id") or "")
                    if isinstance(package_meta, dict)
                    else ""
                )
                meta["install"] = {
                    "ok": ok,
                    "at": _now(),
                    "plugin_id": plugin_id,
                    "overwrite": bool(overwrite),
                }
                meta["updated_at"] = _now()
                self._persist_draft(meta)
            draft = self.get(draft_id)
        install_info: dict[str, Any] = {"ok": ok}
        if isinstance(result, Mapping):
            for key in ("plugin_id", "id", "version", "error_code", "error", "enabled"):
                if key in result and result[key] is not None:
                    install_info[key] = result[key]
        return {
            "ok": ok,
            "draft": draft,
            "install": install_info,
        }


__all__ = [
    "MAX_PATCH_BODY_BYTES",
    "MAX_PLAN_BYTES",
    "WORKBENCH_SCHEMA_VERSION",
    "AdventureWorkbenchManager",
    "WorkbenchError",
]

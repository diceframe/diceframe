"""Read-only declarative view preview for unsaved/uninstalled Creator Studio drafts.

Evaluates one owner-verified project revision snapshot inside an isolated
temporary directory using the same manifest, content-kind, and view-projection
validators as installed modules.  Never reads ``PluginHost.plugins``, never
installs or enables plugins, never executes pack code, and never writes game
state.
"""

from __future__ import annotations

import logging
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import Any

from src.content_modules.custom_kinds import ContentKindsValidation, parse_content_contributions
from src.localization import messages
from src.plugin_host.content import PluginContentCatalog
from src.plugin_host.contributions import validate_manifest_contributions
from src.plugin_host.package_limits import (
    MAX_PLUGIN_ARCHIVE_FILES,
    MAX_PLUGIN_FILE_BYTES,
    MAX_PLUGIN_PATH_CHARS,
    MAX_PLUGIN_UNPACKED_BYTES,
)
from src.plugin_host.policy import contribution_permission_blockers
from src.plugin_host.registry import ContributionRegistry
from src.plugin_host.views import (
    VIEW_ACTION_RE,
    VIEW_VISIBILITIES,
    manifest_declared_mechanics_ids,
    parse_views_contributions,
    view_diagnostic,
)
from src.plugin_host.views.vocabulary import (
    INTENT_NAME_RE,
    INTENT_RESERVED_ARGUMENT_KEYS,
)

logger = logging.getLogger("trpg")

_TEMP_PREFIX = "df_creator_draft_preview_"
_WINDOWS_INVALID_CHARS = frozenset('<>:"|?*')
_WINDOWS_RESERVED_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
})


class _DraftPathConflict(ValueError):
    def __init__(self, path: str, *, message_key: str = "path_conflict", other_path: str = "") -> None:
        super().__init__("draft_path_conflict")
        self.path = path
        self.message_key = message_key
        self.other_path = other_path


def _safe_relative_path(raw_path: str) -> PurePosixPath:
    raw = str(raw_path or "")
    if "\x00" in raw or any(ord(ch) < 32 for ch in raw):
        raise ValueError("draft_path_invalid")
    cleaned = raw.replace("\\", "/").strip()
    if not cleaned or len(cleaned) > MAX_PLUGIN_PATH_CHARS:
        raise ValueError("draft_path_invalid")
    if cleaned.startswith("/") or "//" in cleaned or ":" in cleaned.split("/", 1)[0]:
        raise ValueError("draft_path_invalid")
    rel = PurePosixPath(cleaned)
    if rel.is_absolute() or any(
        part in ("", ".", "..")
        or part.endswith((" ", "."))
        or any(ch in _WINDOWS_INVALID_CHARS for ch in part)
        or part.split(".", 1)[0].rstrip(" ").upper() in _WINDOWS_RESERVED_NAMES
        for part in rel.parts
    ):
        raise ValueError("draft_path_invalid")
    return rel


def _materialize_snapshot_files(root: Path, files: Mapping[str, str]) -> None:
    if len(files) > MAX_PLUGIN_ARCHIVE_FILES:
        raise ValueError("draft_file_count_exceeded")
    safe_files = [(_safe_relative_path(raw_path), content) for raw_path, content in sorted(files.items())]
    # Package paths can land on a case-insensitive filesystem.
    file_paths: dict[str, str] = {}
    for path, _ in safe_files:
        posix = path.as_posix()
        folded = posix.casefold()
        existing = file_paths.get(folded)
        if existing is not None:
            raise _DraftPathConflict(posix, message_key="case_conflict", other_path=existing)
        file_paths[folded] = posix
    for path, _ in safe_files:
        for parent in path.parents:
            conflicting_file = file_paths.get(parent.as_posix().casefold())
            if conflicting_file is not None:
                raise _DraftPathConflict(conflicting_file)

    resolved_root = root.resolve()
    total_bytes = 0
    for rel, content in safe_files:
        encoded = str(content).encode("utf-8")
        if len(encoded) > MAX_PLUGIN_FILE_BYTES:
            raise ValueError("draft_file_too_large")
        total_bytes += len(encoded)
        if total_bytes > MAX_PLUGIN_UNPACKED_BYTES:
            raise ValueError("draft_total_bytes_exceeded")
        target = (root / Path(*rel.parts)).resolve()
        if not target.is_relative_to(resolved_root):
            raise ValueError("draft_path_invalid")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(encoded)


def _sanitize_text(text: str, temp_root: Path) -> str:
    value = str(text or "")
    raw_needles = (
        str(temp_root),
        str(temp_root.resolve()),
        temp_root.as_posix(),
        temp_root.resolve().as_posix(),
        temp_root.name,
    )
    needles = sorted(
        {
            variant
            for item in raw_needles
            if item
            for variant in (item, item.replace("\\", "\\\\"))
        },
        key=len,
        reverse=True,
    )
    for needle in needles:
        if needle in value:
            value = value.replace(needle, "<draft>")
    return value


def _sanitize_diagnostics(diagnostics: list[dict[str, Any]], temp_root: Path) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for item in diagnostics:
        row: dict[str, Any] = {}
        for key, value in item.items():
            row[key] = _sanitize_text(value, temp_root) if isinstance(value, str) else value
        cleaned.append(row)
    return cleaned


class _DraftModuleResources:
    """Snapshot-bound read-only adapter for ``project_module_views``.

    Isolated to the materialized draft directory; never queries installed
    plugins or mutates any global registry.
    """

    def __init__(
        self,
        plugin_id: str,
        manifest: dict[str, Any],
        directory: Path,
        custom_validation: ContentKindsValidation,
    ) -> None:
        self._plugin_id = plugin_id
        self._runtime = SimpleNamespace(manifest=dict(manifest), directory=directory)
        self._custom = custom_validation
        self._catalog: PluginContentCatalog | None = None

    def runtime(self, module_id: str) -> SimpleNamespace:
        if str(module_id) != self._plugin_id:
            raise ValueError("draft module id mismatch")
        return self._runtime

    def content_kinds(self, module_id: str) -> ContentKindsValidation:
        if str(module_id) != self._plugin_id:
            raise ValueError("draft module id mismatch")
        return self._custom

    def catalog(self, module_id: str) -> PluginContentCatalog:
        if str(module_id) != self._plugin_id:
            raise ValueError("draft module id mismatch")
        if self._catalog is None:
            registry = ContributionRegistry()
            registry.register_static_plugin(self._runtime.manifest, self._runtime.directory)
            self._catalog = PluginContentCatalog(registry, logger)
        return self._catalog


def _record_title(record: Mapping[str, Any], record_id: str) -> str:
    for field in ("name", "title"):
        value = record.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return record_id


def _collect_preview_records(
    plugin_id: str,
    custom_validation: ContentKindsValidation,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for declaration in custom_validation.declarations:
        kind_records = custom_validation.records.get(declaration.content_kind, {})
        kind_sources = custom_validation.record_sources.get(declaration.content_kind, {})
        target_kind = f"pack:{plugin_id}:{declaration.content_kind}"
        for record_id in sorted(kind_records):
            record = kind_records[record_id]
            rows.append({
                "target_kind": target_kind,
                "kind": declaration.content_kind,
                "record_id": record_id,
                "title": _record_title(record, record_id) if isinstance(record, Mapping) else record_id,
                "contribution_id": declaration.contribution_id,
                "source_path": kind_sources.get(record_id, ""),
            })
    return rows


def _preview_authorize_action(
    plugin_id: str,
    mechanics_ids: frozenset[str],
) -> Callable[[Mapping[str, Any]], bool]:
    """Preview-mode action validator: check action shape and declared target.

    Node-level ``visibility`` (``owner`` / ``gm`` / ``player``) is already
    enforced by ``render_view_root`` before this callback runs. Here we keep
    syntactically valid actions visible in ``gm`` / ``player`` preview instead
    of stripping them all out, while still rejecting malformed, reserved-key,
    cross-plugin, or undeclared mechanics actions.
    """

    def _authorize(action: Mapping[str, Any]) -> bool:
        if not isinstance(action, Mapping):
            return False
        kind = action.get("type")
        if kind == "mechanics.action":
            raw = action.get("action")
            if not isinstance(raw, str):
                return False
            match = VIEW_ACTION_RE.fullmatch(raw)
            if match is None:
                return False
            return match.group(1) == plugin_id and match.group(2) in mechanics_ids
        if kind == "intent":
            name = action.get("name")
            if not isinstance(name, str) or INTENT_NAME_RE.fullmatch(name) is None:
                return False
            arguments = action.get("arguments")
            if arguments is not None:
                if not isinstance(arguments, Mapping):
                    return False
                if set(arguments) & INTENT_RESERVED_ARGUMENT_KEYS:
                    return False
            return True
        return False

    return _authorize


def _package_check_status(package_check: Any) -> str:
    if package_check is None:
        return "unchecked"
    return "passed" if bool(package_check.get("ok")) else "failed"


def _has_declared_views(manifest: Mapping[str, Any]) -> bool:
    declared = manifest.get("declared_contributions")
    if not isinstance(declared, list):
        return False
    return any(isinstance(entry, Mapping) and entry.get("kind") == "views" for entry in declared)


def _select_default_target(
    records: list[dict[str, Any]],
    *,
    requested_kind: str,
    requested_id: str,
    declared_target_kinds: tuple[str, ...],
) -> tuple[str, str]:
    if requested_kind or requested_id:
        return requested_kind, requested_id
    preferred_kinds = set(declared_target_kinds)
    if preferred_kinds:
        for row in records:
            if row["target_kind"] in preferred_kinds:
                return str(row["target_kind"]), str(row["record_id"])
        return "", ""
    if records:
        return str(records[0]["target_kind"]), str(records[0]["record_id"])
    return "", ""


def preview_creator_draft_views(
    creator_projects: Any,
    owner_id: str,
    project_id: str,
    *,
    project_views: Callable[..., dict[str, Any]],
    expected_revision: int | None = None,
    surface: str = "",
    target_kind: str = "",
    target_id: str = "",
    language: str = "",
    viewer_role: str = "owner",
) -> dict[str, Any]:
    """Project one Creator Studio project's saved revision without installing it."""

    role = viewer_role if viewer_role in VIEW_VISIBILITIES else "player"
    snap = creator_projects.snapshot(
        owner_id, project_id, expected_revision=expected_revision,
    )
    checked = creator_projects.validate_snapshot(snap)
    revision = int(checked["revision"])
    digest = str(checked["digest"])
    package_check = checked.get("package_check")
    pkg_status = _package_check_status(package_check)
    project_check = {
        "ok": bool(checked.get("ok")),
        "errors": list(checked.get("errors") or ()),
    }

    if not checked.get("ok"):
        return {
            "ok": False,
            "project_id": checked["project_id"],
            "revision": revision,
            "digest": digest,
            "module_id": "",
            "viewer_role": role,
            "language": language,
            "has_views": False,
            "selected_target": None,
            "records": [],
            "surfaces": [],
            "diagnostics": list(checked.get("diagnostics") or ()),
            "errors": list(checked.get("errors") or ()),
            "project_check": project_check,
            "package_check": package_check,
            "package_check_status": pkg_status,
            "preview": None,
        }

    manifest = dict(checked.get("manifest") or {})
    compiled_files = dict(checked.get("compiled_files") or {})
    plugin_id = str(manifest.get("id") or "").strip()
    summary = creator_projects.build_preview_summary(manifest, compiled_files)
    has_views = _has_declared_views(manifest)

    with tempfile.TemporaryDirectory(prefix=_TEMP_PREFIX) as tmp_dir:
        temp_root = Path(tmp_dir)

        def _draft_failure(diagnostic: dict[str, Any], detail: str) -> dict[str, Any]:
            clean_detail = _sanitize_text(detail, temp_root)
            return {
                "ok": False,
                "project_id": checked["project_id"],
                "revision": revision,
                "digest": digest,
                "module_id": plugin_id,
                "viewer_role": role,
                "language": language,
                "has_views": has_views,
                "selected_target": None,
                "records": [],
                "surfaces": [],
                "diagnostics": _sanitize_diagnostics([diagnostic], temp_root),
                "errors": [clean_detail],
                "project_check": project_check,
                "package_check": package_check,
                "package_check_status": pkg_status,
                "preview": summary,
            }

        try:
            _materialize_snapshot_files(temp_root, compiled_files)
        except ValueError as exc:
            code = str(exc)
            diagnostic: dict[str, Any] = {"code": code, "severity": "error"}
            detail = code
            if isinstance(exc, _DraftPathConflict):
                params = {"path": exc.path}
                if exc.other_path:
                    params["other_path"] = exc.other_path
                detail = messages.t(f"webui.services.creator_draft_preview.{exc.message_key}", language, **params)
                diagnostic.update(path=exc.path, detail=detail)
            return _draft_failure(diagnostic, detail)
        except OSError as exc:
            detail = _sanitize_text(str(exc) or exc.__class__.__name__, temp_root)
            return _draft_failure({"code": "draft_io_error", "severity": "error", "detail": detail}, detail)

        try:
            package_check_failed = isinstance(package_check, dict) and not package_check.get("ok")
            package_errors = [
                _sanitize_text(str(item), temp_root)
                for item in ((package_check or {}).get("errors") or ())
                if str(item).strip()
            ] if package_check_failed else []
            permission_blockers = list(contribution_permission_blockers(manifest))
            custom_validation = parse_content_contributions(manifest, directory=temp_root)
            records = _collect_preview_records(plugin_id, custom_validation)

            if not has_views:
                base_diags = _sanitize_diagnostics(list(checked.get("diagnostics") or ()), temp_root)
                base_errors = list(package_errors)
                for blocker in permission_blockers:
                    clean_blocker = _sanitize_text(blocker, temp_root)
                    base_diags.append({"code": "permission_blocked", "detail": clean_blocker, "severity": "error"})
                    if clean_blocker not in base_errors:
                        base_errors.append(clean_blocker)
                is_blocked = package_check_failed or bool(permission_blockers)
                return {
                    "ok": not is_blocked,
                    "project_id": checked["project_id"],
                    "revision": revision,
                    "digest": digest,
                    "module_id": plugin_id,
                    "viewer_role": role,
                    "language": language,
                    "has_views": False,
                    "selected_target": None,
                    "records": records,
                    "surfaces": [],
                    "diagnostics": base_diags,
                    "errors": base_errors,
                    "project_check": project_check,
                    "package_check": package_check,
                    "package_check_status": pkg_status,
                    "preview": summary,
                }

            contrib_validation = validate_manifest_contributions(manifest, directory=temp_root)
            views_validation = parse_views_contributions(manifest, directory=temp_root)

            diagnostics: list[dict[str, Any]] = []
            errors: list[str] = []
            for blocker in views_validation.blockers:
                clean_blocker = _sanitize_text(blocker, temp_root)
                diagnostics.append(view_diagnostic("view_template_invalid", clean_blocker))
                errors.append(clean_blocker)
            for blocker in custom_validation.blockers:
                clean_blocker = _sanitize_text(blocker, temp_root)
                diagnostics.append({"code": "content_kind_invalid", "detail": clean_blocker, "severity": "error"})
                errors.append(clean_blocker)
            for blocker in contrib_validation.blockers:
                clean_blocker = _sanitize_text(blocker, temp_root)
                if clean_blocker not in errors:
                    diagnostics.append({"code": "contribution_invalid", "detail": clean_blocker, "severity": "error"})
                    errors.append(clean_blocker)
            for blocker in permission_blockers:
                clean_blocker = _sanitize_text(blocker, temp_root)
                diagnostics.append({"code": "permission_blocked", "detail": clean_blocker, "severity": "error"})
                if clean_blocker not in errors:
                    errors.append(clean_blocker)
            if package_check_failed:
                for diag in _sanitize_diagnostics(list(checked.get("diagnostics") or ()), temp_root):
                    if diag not in diagnostics:
                        diagnostics.append(diag)
                for err in package_errors:
                    if err not in errors:
                        errors.append(err)

            if errors:
                return {
                    "ok": False,
                    "project_id": checked["project_id"],
                    "revision": revision,
                    "digest": digest,
                    "module_id": plugin_id,
                    "viewer_role": role,
                    "language": language,
                    "has_views": True,
                    "selected_target": None,
                    "records": records,
                    "surfaces": [],
                    "diagnostics": _sanitize_diagnostics(diagnostics, temp_root),
                    "errors": errors,
                    "project_check": project_check,
                    "package_check": package_check,
                    "package_check_status": pkg_status,
                    "preview": summary,
                }

            requested_kind = str(target_kind or "").strip()
            requested_id = str(target_id or "").strip()
            if requested_id and not requested_kind:
                missing_diag = view_diagnostic("view_target_missing", requested_id)
                return {
                    "ok": False,
                    "project_id": checked["project_id"],
                    "revision": revision,
                    "digest": digest,
                    "module_id": plugin_id,
                    "viewer_role": role,
                    "language": str(language or "").strip(),
                    "has_views": True,
                    "selected_target": {"target_kind": "", "target_id": requested_id},
                    "records": records,
                    "surfaces": [],
                    "diagnostics": [missing_diag],
                    "errors": [requested_id],
                    "project_check": project_check,
                    "package_check": package_check,
                    "package_check_status": pkg_status,
                    "preview": summary,
                }

            declared_target_kinds = tuple(
                binding.target_kind
                for contribution in views_validation.contributions
                for binding in contribution.bindings
                if binding.target_kind
            )
            effective_kind, effective_id = _select_default_target(
                records,
                requested_kind=requested_kind,
                requested_id=requested_id,
                declared_target_kinds=declared_target_kinds,
            )

            draft_resources = _DraftModuleResources(plugin_id, manifest, temp_root, custom_validation)
            authorize_action = _preview_authorize_action(
                plugin_id,
                frozenset(manifest_declared_mechanics_ids(manifest)),
            )
            projected = project_views(
                draft_resources,
                plugin_id,
                surface=str(surface or "").strip(),
                target_kind=effective_kind,
                target_id=effective_id,
                language=str(language or "").strip(),
                viewer_role=role,
                authorize_action=authorize_action,
            )
        except OSError as exc:
            detail = _sanitize_text(str(exc) or exc.__class__.__name__, temp_root)
            return _draft_failure({"code": "draft_io_error", "severity": "error", "detail": detail}, detail)

        proj_diags = _sanitize_diagnostics(list(projected.get("diagnostics") or ()), temp_root)
        proj_surfaces = list(projected.get("surfaces") or ())
        fatal_codes = {"view_template_invalid", "view_target_missing"}
        has_fatal = any(str(item.get("code") or "") in fatal_codes for item in proj_diags)
        ok = bool(projected.get("ok")) and not has_fatal

        selected_target = (
            {"target_kind": effective_kind, "target_id": effective_id}
            if effective_kind or effective_id
            else None
        )
        return {
            "ok": ok,
            "project_id": checked["project_id"],
            "revision": revision,
            "digest": digest,
            "module_id": plugin_id,
            "viewer_role": role,
            "language": str(language or "").strip(),
            "has_views": True,
            "selected_target": selected_target,
            "records": records,
            "surfaces": proj_surfaces if ok else [],
            "diagnostics": proj_diags,
            "errors": [str(item.get("detail") or item.get("code") or "") for item in proj_diags if str(item.get("code") or "") in fatal_codes],
            "project_check": project_check,
            "package_check": package_check,
            "package_check_status": pkg_status,
            "preview": summary,
        }


__all__ = ["preview_creator_draft_views"]

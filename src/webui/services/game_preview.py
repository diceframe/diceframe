"""Read-only pre-game creation preview (B04).

Answers the four player questions (what rule / which world & story / what
extra content / will existing saves be affected) BEFORE anything is created:
no game, no download, no content materialization, no save writes.  The
service owns explicit dependencies only — no WebAPI service-locator access —
and reuses the verified seams instead of guessing:

- selection semantics: ``content_modules.module_selection.resolve_selection``
  (closure, blockers, reverse reasons) over normalized descriptors built from
  the plugin inventory through ``plugin_host.runtime_attribution``;
- adventure identity: the existing ``resolve_adventure_binding`` owner (same
  resolver the create transaction uses), so a forged source fails exactly
  like creation would;
- rule/runtime: the same ``load_rule`` + registry the builder uses; a revoked
  or missing runtime is ``runtime_missing``, never a silent default.

The response DTO is negotiation-gated at the route layer: it is only produced
for requests that carry ``module_selection`` as a versioned object.  Legacy
requests keep the legacy behavior untouched.  ``selection_revision`` is a
server-computed confirmation identity over every decision input; replaying a
stale revision is detected by recomputing (the create transaction re-checks
at commit time in later cards).
"""
from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from src.content_modules.module_selection import (
    SelectionPackage,
    SelectionRequest,
    SelectionRevisionStore,
    resolve_selection,
)
from src.content_modules.snapshot import canonical_record_bytes
from src.content_modules.version_requirements import (
    normalize_plugin_requirements,
    normalize_ruleset_requirements,
)
from src.localization.messages import t
from src.plugin_host.runtime_attribution import derive_runtime_attribution

_NS = "webui.services.game_preview"

MODULE_SELECTION_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class GamePreviewDependencies:
    load_rule: Callable[[str, str], Any]
    ruleset_registry: Any
    resolve_adventure_binding: Callable[..., Any]
    get_runtimes: Callable[[], Iterable[Any]]
    revision_provider: Callable[[], Any]
    mechanics_available: Callable[[], bool]
    package_digest: Callable[[Any], str] | None = None
    revision_store: SelectionRevisionStore | None = None
    # Canonical (unlocalized, language="") world template lookup so template
    # edits change selection_revision without breaking language invariance.
    load_world_template: Callable[[str, str], dict[str, Any] | None] | None = None


def world_template_digest(
    dependencies: GamePreviewDependencies, world_id: str, language: str = "",
) -> str:
    wid = str(world_id or "").strip()
    if not wid or dependencies.load_world_template is None:
        return ""
    try:
        template = dependencies.load_world_template(wid, language)
    except Exception:
        template = None
    payload: Any = template if isinstance(template, dict) else {"missing": wid}
    return "sha256:" + hashlib.sha256(canonical_record_bytes(payload)).hexdigest()


def adventure_revision_entry(
    adventure_id: str, adventure_binding: Mapping[str, Any] | None,
) -> dict[str, Any]:
    binding = adventure_binding if isinstance(adventure_binding, Mapping) else {}
    entry: dict[str, Any] = {
        "id": str(adventure_id or binding.get("adventure_id") or ""),
        "source_kind": str(binding.get("source_kind") or ""),
        "source_id": str(binding.get("source_id") or ""),
    }
    for key in ("version", "format", "content_digest"):
        if binding.get(key):
            entry[key] = str(binding.get(key))
    return entry


def _runtime_is_enabled(runtime: Any) -> bool:
    if str(getattr(runtime, "status", "") or "") in {"disabled", "failed"}:
        return False
    config = getattr(runtime, "config", None)
    return not (isinstance(config, Mapping) and config.get("enabled") is False)


def _descriptor(runtime: Any) -> SelectionPackage | None:
    manifest = getattr(runtime, "manifest", None)
    if not isinstance(manifest, dict):
        return None
    pid = str(manifest.get("id") or "")
    if not pid:
        return None
    plugin_type = str(manifest.get("plugin_type") or "")
    if plugin_type == "ruleset-runtime":
        # Runtime providers are never content members (B02 semantics).
        return SelectionPackage(
            package_id=pid, version=str(manifest.get("version") or "1.0.0"),
            is_provider=True, source_id=pid,
        )
    if plugin_type != "content-pack":
        return None
    attribution = derive_runtime_attribution(manifest, default_runtime_id="")
    requires_grant = any(
        isinstance(entry, dict) and entry.get("kind") == "mechanics"
        for entry in manifest.get("declared_contributions") or ()
    )
    return SelectionPackage(
        package_id=pid,
        version=str(manifest.get("version") or "1.0.0"),
        requires_plugins=tuple(normalize_plugin_requirements(manifest)),
        runtime_requirements=tuple(normalize_ruleset_requirements(manifest)),
        enabled=_runtime_is_enabled(runtime),
        granted=_runtime_is_enabled(runtime),
        requires_grant=requires_grant,
        source_id=pid,
        contributes_kinds=tuple(
            str(entry.get("content_kind") or "")
            for entry in manifest.get("declared_contributions") or ()
            if isinstance(entry, dict) and entry.get("kind") == "content"
        ),
        has_catalog_content=bool(manifest.get("ruleset_catalogs")),
        attribution_ambiguous=attribution.catalog_attribution_mode == "ambiguous",
    )


def _validate_module_selection(raw: Any) -> tuple[str, ...] | dict[str, str]:
    """Negotiated DTO: {"schema_version": 1, "requested": [...]}."""
    if raw is None:
        return {"code": "preview_requires_negotiation"}
    if not isinstance(raw, dict):
        return {"code": "module_selection_invalid"}
    if raw.get("schema_version") != MODULE_SELECTION_SCHEMA_VERSION:
        return {"code": "module_selection_schema_unsupported"}
    requested = raw.get("requested")
    if requested is None:
        return ()
    if isinstance(requested, str) or not isinstance(requested, list):
        return {"code": "module_selection_invalid"}
    for item in requested:
        if not isinstance(item, str) or not item.strip():
            return {"code": "module_selection_invalid"}
    return tuple(requested)


def preview_game_creation(
    dependencies: GamePreviewDependencies,
    *,
    rule_id: str,
    language: str = "",
    world_id: str = "",
    adventure_id: str = "",
    adventure_source_kind: str = "",
    adventure_source_id: str = "",
    module_selection: Any = None,
    viewer_is_gm: bool = False,
) -> dict[str, Any]:
    rule_id = str(rule_id or "").strip()
    if not rule_id:
        return {
            "ok": False, "error_code": "rule_required",
            "error": t(f"{_NS}.rule_required"),
        }
    requested = _validate_module_selection(module_selection)
    if isinstance(requested, dict):
        code = requested["code"]
        if code == "preview_requires_negotiation":
            return {
                "ok": False, "error_code": code,
                "error": t(f"{_NS}.preview_requires_negotiation"),
            }
        if code == "module_selection_schema_unsupported":
            return {
                "ok": False, "error_code": code,
                "error": t(
                    f"{_NS}.module_selection_schema_unsupported",
                    supported=MODULE_SELECTION_SCHEMA_VERSION,
                ),
            }
        return {
            "ok": False, "error_code": code,
            "error": t(f"{_NS}.module_selection_invalid"),
        }

    rule = dependencies.load_rule(rule_id, language)
    if rule is None:
        return {
            "ok": False, "error_code": "rule_not_found",
            "error": t(f"{_NS}.rule_not_found", rule_id=rule_id),
        }
    try:
        runtime = dependencies.ruleset_registry.resolve(rule.template)
        runtime_version = int(getattr(runtime, "runtime_version", 1) or 1)
        runtime_id = str(getattr(runtime, "runtime_id", "") or "")
    except Exception:
        return {
            "ok": False, "error_code": "runtime_missing",
            "error": t(f"{_NS}.runtime_missing", runtime_id=str(rule.template)),
        }

    adventure_binding: dict[str, Any] = {}
    if str(adventure_id or "").strip():
        try:
            binding = dependencies.resolve_adventure_binding(
                adventure_id, runtime, world_id, language,
                str(adventure_source_kind or ""), str(adventure_source_id or ""),
                rule_id,
            )
        except ValueError as exc:
            # Never leak other adventures' names through source errors.
            return {
                "ok": False, "error_code": "adventure_source_invalid",
                "error": t(f"{_NS}.adventure_source_invalid"),
                "detail_code": str(exc) if viewer_is_gm else "",
            }
        if not isinstance(binding, dict) or not binding:
            return {
                "ok": False, "error_code": "adventure_source_invalid",
                "error": t(f"{_NS}.adventure_source_invalid"),
            }
        adventure_binding = binding

    inventory: dict[str, list[SelectionPackage]] = {}
    runtime_by_id: dict[str, Any] = {}
    for rt in dependencies.get_runtimes() or ():
        descriptor = _descriptor(rt)
        if descriptor is None:
            continue
        inventory.setdefault(descriptor.package_id, []).append(descriptor)
        runtime_by_id.setdefault(descriptor.package_id, rt)

    owner_id = ""
    if str(adventure_binding.get("source_kind") or "") == "plugin":
        owner_id = str(adventure_binding.get("source_id") or "")

    supported_custom_kinds: frozenset[str] | None = None
    kinds_fn = getattr(runtime, "supported_extension_kinds", None)
    if callable(kinds_fn):
        raw_kinds = kinds_fn()
        if isinstance(raw_kinds, frozenset):
            supported_custom_kinds = raw_kinds

    result = resolve_selection(inventory, SelectionRequest(
        requested=requested,
        owner_package_id=owner_id,
        runtime_id=runtime_id,
        runtime_version=runtime_version,
        runtime_available=True,
        provider_trusted=True,
        mechanics_available=bool(dependencies.mechanics_available()),
        supported_custom_kinds=supported_custom_kinds,
    ))

    revisions = {
        pid: {
            "version": inventory[pid][0].version,
            "digest": (
                str(dependencies.package_digest(runtime_by_id[pid]))
                if dependencies.package_digest is not None and pid in runtime_by_id
                else _descriptor_digest(inventory[pid][0])
            ),
        }
        for pid in result.selected_ids
        if pid in inventory
    }
    revision_payload = {
        "rule_id": rule_id,
        "runtime": {"id": runtime_id, "version": runtime_version},
        "world_id": str(world_id or ""),
        "world_digest": world_template_digest(dependencies, world_id),
        "adventure": adventure_revision_entry(adventure_id, adventure_binding),
        "selected": [
            {"id": pid, "reason": row["reason"], "required_by": row.get("required_by", []),
             "version": revisions[pid]["version"], "digest": revisions[pid]["digest"]}
            for pid, row in zip(result.selected_ids, result.ordered)
        ],
        "blockers": [
            {"code": b.code, "package_id": b.package_id, "detail": b.detail}
            for b in result.blockers
        ],
        "permissions_revision": str(dependencies.revision_provider() or ""),
    }
    selection_revision = "sha256:" + hashlib.sha256(
        canonical_record_bytes(revision_payload),
    ).hexdigest()

    response: dict[str, Any] = {
        "ok": True,
        "resolved_runtime": {"id": runtime_id, "version": runtime_version},
        "ordered_modules": [
            {
                "id": pid,
                "reason": row["reason"],
                **({"required_by": row["required_by"]} if row.get("required_by") else {}),
                "version": revisions[pid]["version"],
            }
            for pid, row in zip(result.selected_ids, result.ordered)
        ],
        "blockers": [
            {"code": b.code, "package_id": b.package_id, "detail": b.detail}
            for b in result.blockers
        ],
        "warnings": list(result.warnings),
        "adventure": {
            "id": str(adventure_id or ""),
            "source_kind": str(adventure_binding.get("source_kind") or ""),
            "source_id": str(adventure_binding.get("source_id") or ""),
        } if adventure_binding else None,
        "selection_revision": selection_revision,
        "viewer_scope": "gm" if viewer_is_gm else "player",
        "can_continue": result.ok,
    }
    if dependencies.revision_store is not None:
        try:
            dependencies.revision_store.record(selection_revision, revision_payload)
        except Exception:
            pass
    return response


def _descriptor_digest(descriptor: SelectionPackage) -> str:
    return "sha256:" + hashlib.sha256(canonical_record_bytes({
        "version": descriptor.version,
        "requires_plugins": [dict(r) for r in descriptor.requires_plugins],
        "requires_runtime": [dict(r) for r in descriptor.runtime_requirements],
    })).hexdigest()


__all__ = [
    "GamePreviewDependencies",
    "MODULE_SELECTION_SCHEMA_VERSION",
    "adventure_revision_entry",
    "preview_game_creation",
    "world_template_digest",
]

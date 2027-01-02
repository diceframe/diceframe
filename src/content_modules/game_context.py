"""Immutable per-game content context (server-side read-only composition).

One game gets ONE frozen, digest-stamped context built from its RESTRICTED
inventory (only the packages the selection resolver selected) and validated
roots.  The context is produced by the existing deterministic composition
kernel — no second patch engine, no global-directory swap, no silent
fallback:

- **Immutable**: records are deep-copied in and wrapped read-only; callers
  cannot mutate one game's context into another game's view (two games
  interleaved stay isolated).
- **Fail closed**: composition blockers (explicit-ref violations, patch
  conflicts, same-name ambiguity, invalid declarations, kernel errors) abort
  the build — a corrupted required directory produces an error, never a
  partial context that quietly drops the package.
- **Staleness detection**: the context carries a digest over every input
  (selection, package versions/digests, record content, patches, permissions
  revision); the cheap ``context_matches`` check is what a replayed
  confirmation compares against — any changed input forces re-confirmation,
  never reuse of the old context.
- **Legacy path untouched**: no selection means no per-game context; the
  global discovery path (``webui.content_sources``) stays the owner of the
  old behavior.  This module adds nothing to global caches.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from src.content_modules.composition import compose_definitions
from src.content_modules.composition_types import (
    CompositionPackage,
    CompositionRequest,
    CompositionStrategy,
    CompositionTarget,
    DefinitionSource,
    RuntimeTargetMetadata,
    SourceRecord,
)
from src.content_modules.module_selection import SelectionResult


class GameContextError(ValueError):
    """A per-game content context cannot be built (fail closed)."""


@dataclass(frozen=True)
class ContextPackage:
    """One selected package's contribution, already loaded and validated."""

    package_id: str
    version: str
    package_digest: str = ""
    # {(kind, record_id): record} exactly as the loader validated them.
    records: Mapping[tuple[str, str], Mapping[str, Any]] = field(default_factory=dict)
    kind_owners: Mapping[str, str] = field(default_factory=dict)
    patches: tuple[Mapping[str, Any], ...] = ()
    requires_plugins: tuple[Mapping[str, str], ...] = ()
    requires_rulesets: tuple[Mapping[str, Any], ...] = ()


def _patch_payload(patch: Any) -> dict[str, Any]:
    """Deterministic digestable form of one patch (DefinitionPatch or Mapping)."""

    if isinstance(patch, Mapping):
        return deepcopy(dict(patch))
    return {
        "patch_id": str(getattr(patch, "patch_id", "")),
        "contribution_id": str(getattr(patch, "contribution_id", "")),
        "target_ref": deepcopy(dict(getattr(patch, "target_ref", {}) or {})),
        "expected_schema_version": getattr(patch, "expected_schema_version", None),
        "expected_digest": str(getattr(patch, "expected_digest", "") or ""),
        "priority": int(getattr(patch, "priority", 0) or 0),
        "after": [str(item) for item in (getattr(patch, "after", ()) or ())],
        "optional": bool(getattr(patch, "optional", False)),
        "operations": [deepcopy(dict(op)) for op in (getattr(patch, "operations", ()) or ())],
    }


@dataclass(frozen=True)
class GameContextInput:
    """Everything that determines one game's content view."""

    runtime_id: str
    runtime_version: int = 1
    runtime_capabilities: Mapping[str, Any] = field(default_factory=dict)
    selection: SelectionResult | None = None
    packages: tuple[ContextPackage, ...] = ()
    # Core base records for the target runtime ((kind, record_id) -> record).
    core_records: Mapping[tuple[str, str], Mapping[str, Any]] = field(default_factory=dict)
    core_kind_owners: Mapping[str, str] = field(default_factory=dict)
    # Kind contracts for the target runtime, injected by the service layer
    # (e.g. ``registered_kind_contracts(owner_runtime=...)``); the neutral
    # builder never guesses a runtime's kind vocabulary.
    base_kind_contracts: tuple[Any, ...] = ()
    permissions_revision: str = ""
    post_validate: Callable[[Any], None] | None = None

    def input_digest_payload(self) -> dict[str, Any]:
        from src.content_modules.snapshot import canonical_record_bytes

        return {
            "runtime_id": self.runtime_id,
            "runtime_version": self.runtime_version,
            "runtime_capabilities": self.runtime_capabilities,
            "selected": list(self.selection.selected_ids) if self.selection is not None else [],
            "permissions_revision": self.permissions_revision,
            "packages": [
                {
                    "id": p.package_id,
                    "version": p.version,
                    "digest": p.package_digest,
                    "records_bytes": canonical_record_bytes(
                        {kind: {record_id: record for (k2, record_id), record in p.records.items() if k2 == kind}
                         for kind in sorted({k2 for k2, _ in p.records.keys()})}
                    ).hex(),
                    "patches": [_patch_payload(patch) for patch in p.patches],
                }
                for p in self.packages
            ],
            "core_records_bytes": canonical_record_bytes(
                {kind: {record_id: record for (k2, record_id), record in self.core_records.items() if k2 == kind}
                 for kind in sorted({k2 for k2, _ in self.core_records.keys()})}
            ).hex(),
        }


@dataclass(frozen=True)
class GameContentContext:
    runtime_id: str
    runtime_version: int
    selected_package_ids: tuple[str, ...]
    # {(kind, record_id): (source_label, record)} — the composed read-only view.
    records: Mapping[tuple[str, str], tuple[str, Mapping[str, Any]]]
    blockers: tuple[str, ...]
    input_digest: str
    composition_order: Mapping[str, Any] = field(default_factory=dict)

    def resolve_ref(
        self,
        *,
        source: str,
        kind: str,
        record_id: str,
    ) -> Mapping[str, Any]:
        """Fail-closed explicit reference: only the named source resolves it.

        ``source`` is a package id (``module:<id>`` label form or bare id) or
        ``core``.  Missing refs never fall back to another source or to core.
        """

        expected_label = "core" if source in {"core", ""} else f"module:{source.removeprefix('module:')}"
        entry = self.records.get((kind, record_id))
        if entry is None or entry[0] != expected_label:
            raise GameContextError(f"reference_outside_scope:{kind}:{record_id}:{source}")
        return entry[1]

    def bare_ref(self, kind: str, record_id: str) -> tuple[str, Mapping[str, Any]]:
        """v1 bare ``kind:id`` resolution is intentionally NOT provided here:
        per-game views resolve explicit refs; chain-order resolution stays in
        the runtime's existing catalog chain for legacy paths."""

        raise GameContextError(f"bare_ref_unsupported:{kind}:{record_id}")


def _digest(payload: Mapping[str, Any]) -> str:
    import hashlib

    from src.content_modules.snapshot import canonical_record_bytes

    return "sha256:" + hashlib.sha256(canonical_record_bytes(deepcopy(dict(payload)))).hexdigest()


def build_game_content_context(game_input: GameContextInput) -> GameContentContext:
    """Build one immutable per-game context; any blocker fails the build."""

    selection = game_input.selection
    if selection is None or not selection.ok:
        raise GameContextError("selection_not_valid")
    selected_ids = tuple(selection.selected_ids)
    by_id = {p.package_id: p for p in game_input.packages}
    missing = [pid for pid in selected_ids if pid not in by_id]
    if missing:
        raise GameContextError("context_package_missing:" + ",".join(missing))
    # The restricted inventory must not smuggle unselected packages in.
    unselected = sorted(set(by_id) - set(selected_ids))
    if unselected:
        raise GameContextError("context_input_outside_selection:" + ",".join(unselected))

    target = CompositionTarget("ruleset", game_input.runtime_id, max(1, game_input.runtime_version))
    runtime_meta = RuntimeTargetMetadata(
        game_input.runtime_id, max(1, game_input.runtime_version),
        deepcopy(dict(game_input.runtime_capabilities)),
    )
    core_records = deepcopy(dict(game_input.core_records))
    core_source = DefinitionSource(
        label="core",
        package_id="",
        records=tuple(
            SourceRecord(kind=kind, record_id=record_id, value=record, target=None, schema_version=1)
            for (kind, record_id), record in sorted(core_records.items())
        ),
        kind_owners=deepcopy(dict(game_input.core_kind_owners)),
    )
    packages: list[CompositionPackage] = []
    for pid in selected_ids:
        contribution = by_id[pid]
        records = deepcopy(dict(contribution.records))
        packages.append(CompositionPackage(
            package_id=pid,
            package_version=contribution.version,
            package_digest=contribution.package_digest,
            requires_plugins=contribution.requires_plugins,
            requires_rulesets=contribution.requires_rulesets,
            sources=(DefinitionSource(
                label=f"module:{pid}",
                package_id=pid,
                package_version=contribution.version,
                package_digest=contribution.package_digest,
                records=tuple(
                    SourceRecord(kind=kind, record_id=record_id, value=record, target=None, schema_version=1)
                    for (kind, record_id), record in sorted(records.items())
                ),
                kind_owners=deepcopy(dict(contribution.kind_owners)),
            ),) if records else (),
            patches=deepcopy(list(contribution.patches)),
            enabled=True,
        ))

    try:
        result = compose_definitions(CompositionRequest(
            target=target,
            runtime=runtime_meta,
            base_sources=(core_source,) if core_source.records else (),
            packages=tuple(packages),
            base_kind_contracts=tuple(game_input.base_kind_contracts),
            strategy=CompositionStrategy(require_expected=True),
            post_validate=game_input.post_validate,
        ))
    except Exception as exc:  # noqa: BLE001 - the kernel's failures are build failures (fail closed contract)
        raise GameContextError(f"composition_failed:{type(exc).__name__}:{exc}") from exc
    if not result.ok or result.blockers:
        blockers = ",".join(str(b) for b in result.blockers[:8]) or "composition_not_ok"
        raise GameContextError(f"composition_failed:{blockers}")

    composed: dict[tuple[str, str], tuple[str, Mapping[str, Any]]] = {}
    for source in result.resolved_sources:
        for item in source.records:
            composed[(item.kind, str(item.record_id))] = (
                source.label, deepcopy(dict(item.value)),
            )
    digest = _digest(game_input.input_digest_payload())
    from types import MappingProxyType

    return GameContentContext(
        runtime_id=game_input.runtime_id,
        runtime_version=game_input.runtime_version,
        selected_package_ids=selected_ids,
        # Read-only at every level: callers cannot mutate one game's view.
        records=MappingProxyType({
            key: (label, MappingProxyType(deepcopy(dict(value))))
            for key, (label, value) in composed.items()
        }),
        blockers=(),
        input_digest=digest,
        composition_order=MappingProxyType(dict(result.order)),
    )


def context_matches(context: GameContentContext, game_input: GameContextInput) -> bool:
    """Cheap staleness check for replayed confirmations (V05): recompute the
    input digest and compare; any permission/source/contribution change makes
    the old context invalid.  Does NOT rebuild records."""

    if context.runtime_id != game_input.runtime_id:
        return False
    if context.runtime_version != game_input.runtime_version:
        return False
    if context.selected_package_ids != (game_input.selection.selected_ids if game_input.selection else ()):
        return False
    return context.input_digest == _digest(game_input.input_digest_payload())


def selected_packages_view(
    context: GameContentContext,
) -> Iterable[tuple[str, str, str]]:
    """Read-only (source_label, kind, record_id) listing for previews."""

    for (kind, record_id), (label, _record) in sorted(context.records.items()):
        yield label, kind, record_id


__all__ = [
    "ContextPackage",
    "GameContentContext",
    "GameContextError",
    "GameContextInput",
    "build_game_content_context",
    "context_matches",
    "selected_packages_view",
]

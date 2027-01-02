"""Enabled mechanics contributions catalog (L3c).

Builds the deterministic list of executable ``mechanics`` contributions from a
public host source view: only an enabled ``content-pack`` whose risk level is
``sandbox`` and whose explicit ``mechanics`` declaration passes L1 structural
validation is included.  Entry bytes are re-read through the same safe path
rules as validation and verified against the manifest digest.

This module never imports ``wasmtime``: it only loads validated bytes.  Any
load failure is recorded as a structured diagnostic and skips that one
contribution; it never raises into the settlement path.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..contributions import validate_manifest_contributions
from ..manifest_validation import plugin_type as manifest_plugin_type
from ..mechanics_manifest import (
    MECHANICS_HOOKS,
    mechanics_entry_path,
    validate_mechanics_contribution,
)
from ..policy import plugin_risk_level
from .limits import DEFAULT_FUEL_PER_CALL, DEFAULT_TIMEOUT_MS, MechanicsCallLimits
from .transaction import MechanicsContribution

_SHA256_PREFIX = "sha256:"


@dataclass(frozen=True, slots=True)
class MechanicsSource:
    """Neutral per-plugin input to the catalog (returned by ``PluginHost``)."""

    plugin_id: str
    directory: Path
    manifest: Mapping[str, Any]
    enabled: bool
    availability_scope: str = "global"


@dataclass(frozen=True, slots=True)
class MechanicsCatalogDiagnostic:
    code: str
    plugin_id: str
    contribution_id: str
    detail: str = ""


@dataclass(frozen=True, slots=True)
class MechanicsCatalogEntry:
    """One validated, loadable ``mechanics`` contribution."""

    plugin_id: str
    contribution_id: str
    version: str
    digest: str
    hooks: tuple[str, ...]
    capabilities: tuple[str, ...]
    state_schema_version: int
    limits: Mapping[str, Any]
    directory: Path
    entry_path: Path
    guest: bytes

    @property
    def order_key(self) -> tuple[str, str]:
        return (self.plugin_id, self.contribution_id)

    @property
    def pack_ns(self) -> str:
        return f"module:{self.plugin_id}:{self.contribution_id}"

    def to_contribution(self) -> MechanicsContribution:
        raw_limits = self.limits
        call_limits: MechanicsCallLimits | None = None
        if isinstance(raw_limits, Mapping) and raw_limits:
            call_limits = MechanicsCallLimits(
                fuel_per_call=int(raw_limits.get("fuel_per_call", DEFAULT_FUEL_PER_CALL)),
                timeout_ms=int(raw_limits.get("timeout_ms", DEFAULT_TIMEOUT_MS)),
            )
        return MechanicsContribution(
            plugin_id=self.plugin_id,
            contribution_id=self.contribution_id,
            version=self.version,
            digest=self.digest,
            capabilities=self.capabilities,
            state_schema_version=self.state_schema_version,
            limits=call_limits,
        )


@dataclass(frozen=True, slots=True)
class MechanicsCatalog:
    """Deterministically ordered executable entries plus load diagnostics."""

    entries: tuple[MechanicsCatalogEntry, ...] = ()
    diagnostics: tuple[MechanicsCatalogDiagnostic, ...] = ()

    @classmethod
    def from_host(cls, host: Any) -> "MechanicsCatalog":
        return cls.from_sources(host.mechanics_sources())

    @classmethod
    def from_host_for_plugins(
        cls, host: Any, plugin_ids: frozenset[str] | set[str],
    ) -> "MechanicsCatalog":
        """Build a scoped catalog containing strictly ``plugin_ids`` (including explicit-only)."""

        if not plugin_ids:
            return cls()
        try:
            sources = host.mechanics_sources(include_explicit_only=True)
        except TypeError:
            sources = host.mechanics_sources()
        return cls.from_sources(s for s in sources if s.plugin_id in plugin_ids)

    def subset(self, plugin_ids: frozenset[str] | set[str] | None) -> "MechanicsCatalog":
        """Return an immutable slice restricted to ``plugin_ids`` (``None`` = unchanged)."""

        if plugin_ids is None:
            return self
        if not plugin_ids:
            return MechanicsCatalog()
        return MechanicsCatalog(
            entries=tuple(entry for entry in self.entries if entry.plugin_id in plugin_ids),
            diagnostics=tuple(diag for diag in self.diagnostics if diag.plugin_id in plugin_ids),
        )

    @classmethod
    def from_sources(cls, sources: Iterable[MechanicsSource]) -> "MechanicsCatalog":
        entries: list[MechanicsCatalogEntry] = []
        diagnostics: list[MechanicsCatalogDiagnostic] = []
        for source in sorted(sources, key=lambda item: item.plugin_id):
            _collect_from_source(source, entries, diagnostics)
        entries.sort(key=lambda item: item.order_key)
        return cls(entries=tuple(entries), diagnostics=tuple(diagnostics))

    def entries_for_hook(self, hook: str) -> tuple[MechanicsCatalogEntry, ...]:
        return tuple(
            sorted(
                (entry for entry in self.entries if hook in entry.hooks),
                key=lambda item: item.order_key,
            )
        )

    def find(self, plugin_id: str, contribution_id: str) -> MechanicsCatalogEntry | None:
        for entry in self.entries:
            if entry.plugin_id == plugin_id and entry.contribution_id == contribution_id:
                return entry
        return None


def _load_guest(
    directory: Path,
    raw_entry: Mapping[str, Any],
    digest: str,
) -> tuple[bytes | None, str]:
    """Read validated entry bytes or return ``(None, diagnostic_code)``."""

    target = mechanics_entry_path(directory, raw_entry.get("entry"))
    if target is None:
        return None, "mechanics_entry_invalid"
    if target.is_symlink() or not target.is_file():
        return None, "mechanics_entry_missing"
    try:
        payload = target.read_bytes()
    except OSError:
        return None, "mechanics_entry_unreadable"
    actual = _SHA256_PREFIX + hashlib.sha256(payload).hexdigest()
    if not hmac.compare_digest(actual, digest):
        return None, "mechanics_digest_mismatch"
    return payload, ""


def _collect_from_source(
    source: MechanicsSource,
    entries: list[MechanicsCatalogEntry],
    diagnostics: list[MechanicsCatalogDiagnostic],
) -> None:
    manifest = dict(source.manifest)
    if not source.enabled:
        return
    if manifest_plugin_type(manifest) != "content-pack":
        return
    if plugin_risk_level(manifest) != "sandbox":
        return
    validation = validate_manifest_contributions(manifest, directory=source.directory)
    accepted_ids = {
        item.id
        for item in validation.contributions
        if item.source == "explicit" and item.kind == "mechanics"
    }
    raw_entries = manifest.get("declared_contributions")
    if not isinstance(raw_entries, list):
        return
    version = str(manifest.get("version") or "")
    for raw in raw_entries:
        if not isinstance(raw, Mapping) or raw.get("kind") != "mechanics":
            continue
        raw_id = raw.get("contribution_id")
        contribution_id = raw_id.strip() if isinstance(raw_id, str) else ""
        label = contribution_id or "<missing>"
        if not contribution_id or contribution_id not in accepted_ids:
            blockers = validate_mechanics_contribution(raw, directory=source.directory)
            code = blockers[0] if blockers else "mechanics_contribution_rejected"
            diagnostics.append(
                MechanicsCatalogDiagnostic(
                    code=code,
                    plugin_id=source.plugin_id,
                    contribution_id=label,
                    detail="mechanics contribution did not pass manifest validation",
                )
            )
            continue
        digest = str(raw.get("sha256") or "").strip()
        guest, failure = _load_guest(source.directory, raw, digest)
        if guest is None:
            diagnostics.append(
                MechanicsCatalogDiagnostic(
                    code=failure,
                    plugin_id=source.plugin_id,
                    contribution_id=contribution_id,
                    detail="mechanics entry could not be loaded",
                )
            )
            continue
        raw_hooks = raw.get("hooks")
        hooks = tuple(
            hook for hook in raw_hooks if isinstance(hook, str) and hook in MECHANICS_HOOKS
        ) if isinstance(raw_hooks, list) else ()
        raw_capabilities = raw.get("capabilities")
        capabilities = tuple(
            str(item) for item in raw_capabilities
        ) if isinstance(raw_capabilities, list) else ()
        raw_limits = raw.get("limits")
        explicit_path = mechanics_entry_path(source.directory, raw.get("entry"))
        assert explicit_path is not None
        entries.append(
            MechanicsCatalogEntry(
                plugin_id=source.plugin_id,
                contribution_id=contribution_id,
                version=version,
                digest=digest,
                hooks=hooks,
                capabilities=capabilities,
                state_schema_version=int(raw.get("state_schema_version", 1)),
                limits=dict(raw_limits) if isinstance(raw_limits, Mapping) else {},
                directory=source.directory,
                entry_path=explicit_path,
                guest=guest,
            )
        )


__all__ = [
    "MechanicsCatalog",
    "MechanicsCatalogDiagnostic",
    "MechanicsCatalogEntry",
    "MechanicsSource",
]

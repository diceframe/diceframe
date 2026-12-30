"""Unified mod contribution registry and manifest normalisation (ADR-0014/0019).

Neutral layer: stdlib + plugin_host only. Legacy ``plugin_type`` manifests and
top-level fields are normalised into implicit contributions; explicit
``declared_contributions`` entries are validated against a closed per-kind
schema.

L1 scope: only ``content-pack`` may declare explicit ``declared_contributions``
and only ``mechanics`` (structural validation, no execution), ``views``
(declarative view-model contract, L4) and ``content`` (custom kinds, L2) are
known explicit kinds. No runtime behaviour of legacy packages changes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from src.content_modules.composition_manifest import parse_definition_patch_contribution
from src.content_modules.composition_types import SpecError
from src.content_modules.custom_kinds import (
    normalize_relative_content_directory,
    validate_content_contribution,
)
from .mechanics_manifest import validate_mechanics_contribution
from .requirements import parse_ruleset_requirements
from .support import plugin_type_descriptor
from .views.manifest import (
    VIEWS_CONTRIBUTION_KIND,
    validate_views_contribution,
)

TRUST_TIERS = ("static", "sandbox", "trusted-process")
_TRUST_ORDER = {tier: index for index, tier in enumerate(TRUST_TIERS)}

SUPPORT_SUPPORTED = "supported"
SUPPORT_DECLARED_ONLY = "declared_only"

CONTRIBUTION_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
RESERVED_CONTRIBUTION_ID_PREFIX = "legacy-"
MANIFEST_CONTRIBUTIONS_KEY = "declared_contributions"
#: Top-level keys close to the real key; manifest keys are not schema-closed,
#: so a typo would silently turn a capability pack into a plain static pack.
NEAR_MISS_MANIFEST_KEYS = frozenset({
    "contributions",
    "contribution",
    "declared_contribution",
    "mechanics",
    "views",
})

EXPLICIT_CONTENT_PACK_KINDS = frozenset({"mechanics", "views", "content", "definition_patch"})
LEGACY_PLUGIN_TYPE_KINDS: Mapping[str, tuple[str, ...]] = {
    "content-pack": ("content",),
    "theme": ("theme",),
    "voice-pack": ("voice",),
    "tool": ("tool",),
    "provider": ("provider",),
    "bot-extension": ("bot-extension",),
    "channel-adapter": ("channel-adapter",),
    "ruleset-runtime": ("ruleset-runtime",),
}


class ContributionDeclarationError(ValueError):
    """Manifest contribution validation rejected the package at load time.

    ``blockers`` keeps every machine-readable diagnostic code intact (never
    truncated, never parsed back out of the localised message) so validation
    tools can report each one verbatim regardless of locale.
    """

    def __init__(self, message: str, blockers: Any) -> None:
        self.blockers: tuple[str, ...] = tuple(str(item) for item in blockers)
        super().__init__(message)


def _legacy_permissions(plugin_type: str) -> tuple[str, ...]:
    descriptor = plugin_type_descriptor(plugin_type)
    return tuple(descriptor.get("inferred_permissions") or ())


@dataclass(frozen=True)
class ContributionTypeDescriptor:
    kind: str
    trust_tier: str
    owner: str
    inferred_permissions: tuple[str, ...] = ()
    validator: str | None = None
    support: str = SUPPORT_SUPPORTED


CONTRIBUTION_TYPES: dict[str, ContributionTypeDescriptor] = {
    "content": ContributionTypeDescriptor(
        kind="content",
        trust_tier="static",
        owner="content_module",
        inferred_permissions=_legacy_permissions("content-pack"),
        validator="content_kinds",
    ),
    "definition_patch": ContributionTypeDescriptor(
        kind="definition_patch",
        trust_tier="static",
        owner="content_module",
        inferred_permissions=(),
        validator="definition_patches",
    ),
    "adventures": ContributionTypeDescriptor(
        kind="adventures",
        trust_tier="static",
        owner="adventure",
        inferred_permissions=_legacy_permissions("content-pack"),
    ),
    "theme": ContributionTypeDescriptor(
        kind="theme",
        trust_tier="static",
        owner="theme",
        inferred_permissions=_legacy_permissions("theme"),
    ),
    "voice": ContributionTypeDescriptor(
        kind="voice",
        trust_tier="static",
        owner="voice",
        inferred_permissions=_legacy_permissions("voice-pack"),
    ),
    "tool": ContributionTypeDescriptor(
        kind="tool",
        trust_tier="trusted-process",
        owner="tool",
        inferred_permissions=_legacy_permissions("tool"),
    ),
    "provider": ContributionTypeDescriptor(
        kind="provider",
        trust_tier="trusted-process",
        owner="provider",
        inferred_permissions=_legacy_permissions("provider"),
    ),
    "bot-extension": ContributionTypeDescriptor(
        kind="bot-extension",
        trust_tier="trusted-process",
        owner="bot",
        inferred_permissions=_legacy_permissions("bot-extension"),
    ),
    "channel-adapter": ContributionTypeDescriptor(
        kind="channel-adapter",
        trust_tier="trusted-process",
        owner="channel",
        inferred_permissions=_legacy_permissions("channel-adapter"),
    ),
    "ruleset-runtime": ContributionTypeDescriptor(
        kind="ruleset-runtime",
        trust_tier="trusted-process",
        owner="ruleset_runtime",
        inferred_permissions=_legacy_permissions("ruleset-runtime"),
    ),
    "mechanics": ContributionTypeDescriptor(
        kind="mechanics",
        trust_tier="sandbox",
        owner="mechanics",
        inferred_permissions=("mechanics.execute",),
        validator="mechanics_manifest",
    ),
    "views": ContributionTypeDescriptor(
        kind="views",
        trust_tier="static",
        owner="view",
        validator="views_manifest",
    ),
}


@dataclass(frozen=True)
class Contribution:
    id: str
    kind: str
    source: str
    trust_tier: str
    owner: str

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "kind": self.kind,
            "source": self.source,
            "trust_tier": self.trust_tier,
            "owner": self.owner,
        }


@dataclass(frozen=True)
class ContributionValidation:
    contributions: tuple[Contribution, ...] = ()
    blockers: tuple[str, ...] = ()
    trust_tier: str = "static"
    warnings: tuple[str, ...] = ()


def legacy_contributions(manifest: Mapping[str, Any]) -> tuple[Contribution, ...]:
    """Implicit contributions derived from legacy plugin_type / manifest fields."""

    plugin_type = str(manifest.get("plugin_type") or "").strip()
    kinds = list(LEGACY_PLUGIN_TYPE_KINDS.get(plugin_type, ()))
    if plugin_type == "content-pack" and manifest.get("adventure_packages"):
        kinds.append("adventures")
    contributions: list[Contribution] = []
    for kind in kinds:
        descriptor = CONTRIBUTION_TYPES.get(kind)
        if descriptor is None:
            continue
        contributions.append(
            Contribution(
                id=f"legacy-{kind}",
                kind=kind,
                source="implicit",
                trust_tier=descriptor.trust_tier,
                owner=descriptor.owner,
            )
        )
    return tuple(contributions)


def explicit_contribution_permissions(manifest: Mapping[str, Any]) -> tuple[str, ...]:
    """Permissions inferred from validated explicit contributions (used by policy).

    Only validated explicit contributions count, and only on ``content-pack``
    (``validate_manifest_contributions`` rejects explicit entries elsewhere), so
    permission inference and declaration validation share one source of truth.
    """

    validation = validate_manifest_contributions(manifest)
    permissions: list[str] = []
    for item in validation.contributions:
        if item.source != "explicit":
            continue
        descriptor = CONTRIBUTION_TYPES.get(item.kind)
        if descriptor is None or descriptor.support != SUPPORT_SUPPORTED:
            continue
        for permission in descriptor.inferred_permissions:
            if permission not in permissions:
                permissions.append(permission)
    return tuple(permissions)


def has_explicit_mechanics(manifest: Mapping[str, Any]) -> bool:
    if str(manifest.get("plugin_type") or "").strip() != "content-pack":
        return False
    raw = manifest.get(MANIFEST_CONTRIBUTIONS_KEY)
    if not isinstance(raw, list):
        return False
    return any(
        isinstance(entry, Mapping)
        and isinstance(raw_kind := entry.get("kind"), str)
        and raw_kind.strip() == "mechanics"
        for entry in raw
    )


def manifest_trust_tier(contributions: tuple[Contribution, ...]) -> str:
    if not contributions:
        return "static"
    return max((item.trust_tier for item in contributions), key=lambda tier: _TRUST_ORDER.get(tier, 0))


def declared_trust_tier(manifest: Mapping[str, Any]) -> str:
    """Trust tier implied by declarations alone (fail-safe for policy callers).

    Unlike ``validate_manifest_contributions(...).trust_tier`` this does not
    drop invalid explicit entries: a malformed or whitespace-padded
    ``mechanics`` declaration still raises the tier so risk/update policy
    never treats it as plain static data.
    """

    contributions = list(legacy_contributions(manifest))
    raw = manifest.get(MANIFEST_CONTRIBUTIONS_KEY)
    if isinstance(raw, list):
        for entry in raw:
            if not isinstance(entry, Mapping):
                continue
            raw_kind = entry.get("kind")
            kind = raw_kind.strip() if isinstance(raw_kind, str) else ""
            descriptor = CONTRIBUTION_TYPES.get(kind) if kind else None
            if descriptor is None:
                continue
            contributions.append(
                Contribution(
                    id="declared",
                    kind=descriptor.kind,
                    source="explicit",
                    trust_tier=descriptor.trust_tier,
                    owner=descriptor.owner,
                )
            )
    return manifest_trust_tier(tuple(contributions))


def _manifest_warnings(manifest: Mapping[str, Any]) -> tuple[str, ...]:
    warnings: list[str] = []
    for key in sorted(NEAR_MISS_MANIFEST_KEYS):
        if key in manifest:
            warnings.append(f"manifest_key_typo_suspected:{key}")
    return tuple(warnings)


def _declared_custom_kinds(raw: list[Any]) -> tuple[str, ...]:
    kinds: list[str] = []
    for entry in raw:
        if not isinstance(entry, Mapping) or entry.get("kind") != "content":
            continue
        raw_kind = entry.get("content_kind")
        if isinstance(raw_kind, str) and raw_kind.strip() and raw_kind.strip() not in kinds:
            kinds.append(raw_kind.strip())
    return tuple(kinds)


def _declared_mechanics_ids(raw: list[Any]) -> tuple[str, ...]:
    ids: list[str] = []
    for entry in raw:
        if not isinstance(entry, Mapping) or entry.get("kind") != "mechanics":
            continue
        raw_id = entry.get("contribution_id")
        if isinstance(raw_id, str) and raw_id.strip() and raw_id.strip() not in ids:
            ids.append(raw_id.strip())
    return tuple(ids)


def _validate_explicit(
    manifest: Mapping[str, Any],
    *,
    directory: Path | None,
) -> tuple[list[Contribution], list[str]]:
    blockers: list[str] = []
    contributions: list[Contribution] = []
    raw = manifest.get(MANIFEST_CONTRIBUTIONS_KEY)
    if raw is None:
        return contributions, blockers
    plugin_type = str(manifest.get("plugin_type") or "").strip()
    if plugin_type != "content-pack":
        blockers.append(f"contributions_plugin_type_unsupported:{plugin_type or 'missing'}")
        return contributions, blockers
    if not isinstance(raw, list) or not all(isinstance(entry, Mapping) for entry in raw):
        blockers.append("contributions_invalid")
        return contributions, blockers
    if not raw:
        blockers.append("contributions_empty")
        return contributions, blockers

    seen_ids: set[str] = set()
    seen_content_kinds: set[str] = set()
    seen_content_directories: set[str] = set()
    plugin_id = str(manifest.get("id") or "")
    declared_custom_kinds = _declared_custom_kinds(raw)
    declared_mechanics_ids = _declared_mechanics_ids(raw)
    for entry in raw:
        raw_kind = entry.get("kind")
        if not isinstance(raw_kind, str) or not raw_kind.strip():
            blockers.append("contribution_kind_unknown:missing")
            continue
        if raw_kind != raw_kind.strip():
            blockers.append(f"contribution_kind_unknown:{raw_kind}")
            continue
        kind = raw_kind
        if kind not in CONTRIBUTION_TYPES:
            blockers.append(f"contribution_kind_unknown:{kind}")
            continue
        descriptor = CONTRIBUTION_TYPES[kind]
        if descriptor.support == SUPPORT_DECLARED_ONLY:
            blockers.append(f"contribution_kind_unsupported:{kind}")
            continue
        if kind not in EXPLICIT_CONTENT_PACK_KINDS:
            blockers.append(f"contribution_kind_incompatible:{kind}")
            continue
        raw_id = entry.get("contribution_id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            blockers.append("contribution_id_invalid:missing")
            continue
        if raw_id != raw_id.strip() or CONTRIBUTION_ID_RE.fullmatch(raw_id) is None:
            blockers.append(f"contribution_id_invalid:{raw_id}")
            continue
        contribution_id = raw_id
        if contribution_id.startswith(RESERVED_CONTRIBUTION_ID_PREFIX):
            blockers.append(f"contribution_id_reserved:{contribution_id}")
            continue
        if contribution_id in seen_ids:
            blockers.append(f"contribution_id_duplicate:{contribution_id}")
            continue
        seen_ids.add(contribution_id)
        entry_blockers: tuple[str, ...] = ()
        if descriptor.validator == "mechanics_manifest":
            entry_blockers = validate_mechanics_contribution(entry, directory=directory)
        elif descriptor.validator == "definition_patches":
            try:
                parsed_patches = parse_definition_patch_contribution(
                    entry, package_id=str(manifest.get("id") or ""),
                )
                req_by_id = {
                    str(item["id"]): item for item in parse_ruleset_requirements(manifest)
                }
                for patch in parsed_patches:
                    matching = req_by_id.get(patch.target.runtime_id)
                    if matching is None or patch.target.minimum_runtime_version < int(matching.get("minimum_version", 1)):
                        entry_blockers = (f"definition_target_not_required:{patch.target.runtime_id}",)
                        break
            except (SpecError, ValueError) as exc:
                entry_blockers = (str(getattr(exc, "token", "") or exc),)
        elif descriptor.validator == "views_manifest" and kind == VIEWS_CONTRIBUTION_KIND:
            entry_blockers = validate_views_contribution(
                entry,
                plugin_id=plugin_id,
                directory=directory,
                declared_custom_kinds=declared_custom_kinds,
                mechanics_contribution_ids=declared_mechanics_ids,
            )
        elif descriptor.validator == "content_kinds":
            _declaration, content_blockers = validate_content_contribution(
                entry,
                plugin_id=str(manifest.get("id") or ""),
                directory=directory,
                seen_content_kinds=frozenset(seen_content_kinds),
                seen_directories=frozenset(seen_content_directories),
                manifest=manifest,
            )
            entry_blockers = tuple(content_blockers)
            raw_content_kind = entry.get("content_kind")
            if isinstance(raw_content_kind, str):
                seen_content_kinds.add(raw_content_kind.strip())
            normalized_directory = normalize_relative_content_directory(entry.get("directory"))
            if normalized_directory is not None:
                seen_content_directories.add(normalized_directory)
        if entry_blockers:
            blockers.extend(entry_blockers)
            continue
        contributions.append(
            Contribution(
                id=contribution_id,
                kind=kind,
                source="explicit",
                trust_tier=descriptor.trust_tier,
                owner=descriptor.owner,
            )
        )
    return contributions, blockers


def validate_manifest_contributions(
    manifest: Mapping[str, Any],
    *,
    directory: Path | None = None,
) -> ContributionValidation:
    """Normalise implicit + explicit contributions and collect stable blockers."""

    legacy = legacy_contributions(manifest)
    explicit, blockers = _validate_explicit(manifest, directory=directory)
    combined = (*legacy, *explicit)
    return ContributionValidation(
        contributions=combined,
        blockers=tuple(blockers),
        trust_tier=manifest_trust_tier(combined),
        warnings=_manifest_warnings(manifest),
    )


__all__ = [
    "CONTRIBUTION_ID_RE",
    "CONTRIBUTION_TYPES",
    "Contribution",
    "ContributionTypeDescriptor",
    "ContributionValidation",
    "EXPLICIT_CONTENT_PACK_KINDS",
    "LEGACY_PLUGIN_TYPE_KINDS",
    "MANIFEST_CONTRIBUTIONS_KEY",
    "NEAR_MISS_MANIFEST_KEYS",
    "RESERVED_CONTRIBUTION_ID_PREFIX",
    "SUPPORT_DECLARED_ONLY",
    "SUPPORT_SUPPORTED",
    "TRUST_TIERS",
    "declared_trust_tier",
    "explicit_contribution_permissions",
    "has_explicit_mechanics",
    "legacy_contributions",
    "manifest_trust_tier",
    "validate_manifest_contributions",
]

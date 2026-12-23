"""Unified mod contribution registry and manifest normalisation (ADR-0014/0019).

Neutral layer: stdlib + plugin_host only. Legacy ``plugin_type`` manifests and
top-level fields are normalised into implicit contributions; explicit
``contributions`` entries are validated against a closed per-kind schema.

L1 scope: only ``content-pack`` may declare explicit ``contributions`` and only
``mechanics`` (structural validation, no execution) and ``views`` (declared
only, rejected until L4) are known explicit kinds. No runtime behaviour of
legacy packages changes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .mechanics_manifest import validate_mechanics_contribution
from .support import plugin_type_descriptor

TRUST_TIERS = ("static", "sandbox", "trusted-process")
_TRUST_ORDER = {tier: index for index, tier in enumerate(TRUST_TIERS)}

SUPPORT_SUPPORTED = "supported"
SUPPORT_DECLARED_ONLY = "declared_only"

CONTRIBUTION_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")

EXPLICIT_CONTENT_PACK_KINDS = frozenset({"mechanics", "views"})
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
        owner="views",
        support=SUPPORT_DECLARED_ONLY,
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
                source="legacy",
                trust_tier=descriptor.trust_tier,
                owner=descriptor.owner,
            )
        )
    return tuple(contributions)


def explicit_contribution_permissions(manifest: Mapping[str, Any]) -> tuple[str, ...]:
    """Permissions inferred from explicit contributions (used by policy)."""

    raw = manifest.get("contributions")
    if not isinstance(raw, list):
        return ()
    permissions: list[str] = []
    for entry in raw:
        if not isinstance(entry, Mapping):
            continue
        kind = entry.get("kind")
        descriptor = CONTRIBUTION_TYPES.get(kind) if isinstance(kind, str) else None
        if descriptor is None or descriptor.support != SUPPORT_SUPPORTED:
            continue
        for permission in descriptor.inferred_permissions:
            if permission not in permissions:
                permissions.append(permission)
    return tuple(permissions)


def has_explicit_mechanics(manifest: Mapping[str, Any]) -> bool:
    raw = manifest.get("contributions")
    if not isinstance(raw, list):
        return False
    return any(isinstance(entry, Mapping) and entry.get("kind") == "mechanics" for entry in raw)


def manifest_trust_tier(contributions: tuple[Contribution, ...]) -> str:
    if not contributions:
        return "static"
    return max((item.trust_tier for item in contributions), key=lambda tier: _TRUST_ORDER.get(tier, 0))


def _validate_explicit(
    manifest: Mapping[str, Any],
    *,
    directory: Path | None,
) -> tuple[list[Contribution], list[str]]:
    blockers: list[str] = []
    contributions: list[Contribution] = []
    raw = manifest.get("contributions")
    if raw is None:
        return contributions, blockers
    plugin_type = str(manifest.get("plugin_type") or "").strip()
    if plugin_type != "content-pack":
        blockers.append(f"contributions_plugin_type_unsupported:{plugin_type or 'missing'}")
        return contributions, blockers
    if not isinstance(raw, list) or not raw or not all(isinstance(entry, Mapping) for entry in raw):
        blockers.append("contributions_invalid")
        return contributions, blockers

    seen_ids: set[str] = set()
    for entry in raw:
        raw_kind = entry.get("kind")
        kind = raw_kind.strip() if isinstance(raw_kind, str) else ""
        if not kind or kind not in CONTRIBUTION_TYPES:
            blockers.append(f"contribution_kind_unknown:{kind or 'missing'}")
            continue
        descriptor = CONTRIBUTION_TYPES[kind]
        if descriptor.support == SUPPORT_DECLARED_ONLY:
            blockers.append(f"contribution_kind_unsupported:{kind}")
            continue
        if kind not in EXPLICIT_CONTENT_PACK_KINDS:
            blockers.append(f"contribution_kind_incompatible:{kind}")
            continue
        raw_id = entry.get("contribution_id")
        contribution_id = raw_id.strip() if isinstance(raw_id, str) else ""
        if not isinstance(raw_id, str) or CONTRIBUTION_ID_RE.fullmatch(contribution_id) is None:
            blockers.append(f"contribution_id_invalid:{contribution_id or 'missing'}")
            continue
        if contribution_id in seen_ids:
            blockers.append(f"contribution_id_duplicate:{contribution_id}")
            continue
        seen_ids.add(contribution_id)
        entry_blockers: tuple[str, ...] = ()
        if descriptor.validator == "mechanics_manifest":
            entry_blockers = validate_mechanics_contribution(entry, directory=directory)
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
    """Normalise legacy + explicit contributions and collect stable blockers."""

    legacy = legacy_contributions(manifest)
    explicit, blockers = _validate_explicit(manifest, directory=directory)
    combined = (*legacy, *explicit)
    return ContributionValidation(
        contributions=combined,
        blockers=tuple(blockers),
        trust_tier=manifest_trust_tier(combined),
    )


__all__ = [
    "CONTRIBUTION_ID_RE",
    "CONTRIBUTION_TYPES",
    "Contribution",
    "ContributionTypeDescriptor",
    "ContributionValidation",
    "EXPLICIT_CONTENT_PACK_KINDS",
    "LEGACY_PLUGIN_TYPE_KINDS",
    "SUPPORT_DECLARED_ONLY",
    "SUPPORT_SUPPORTED",
    "TRUST_TIERS",
    "explicit_contribution_permissions",
    "has_explicit_mechanics",
    "legacy_contributions",
    "manifest_trust_tier",
    "validate_manifest_contributions",
]

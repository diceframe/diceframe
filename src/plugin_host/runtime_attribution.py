"""Ruleset attribution for content-pack manifests (B01 boundary).

One pure read side answers three distinct questions without mixing them:

1. **Hard runtime requirement** — ``requires.rulesets`` (normalized by
   ``version_requirements``); the host gates install/enable on it.
2. **Legacy catalog attribution** — ``ruleset_catalogs`` directories have no
   per-directory target field in the current schema, so their runtime owner is
   derived: a single ``requires.rulesets`` entry is a unique proof, zero
   entries fall back to the host default runtime (old-pack read-compat
   boundary), and MULTIPLE entries are ambiguous — the first entry must never
   silently own every catalog (the per-game selection path reports this with
   the diagnostics here instead of guessing).
3. **Filter tags** — ``compatible_rulesets`` is display/search metadata only
   (see ``support.parse_compatible_rulesets``); it never authorizes loading
   and never enters the attribution decision.

This module never decides installation (owner: ``module_validation`` +
``module_catalogs`` loader registry, fail closed) or per-game applicability
(owner: ``content_pack_applies_to_save``).  It only normalizes the facts so
those two decisions stay separate.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from src.content_modules.version_requirements import normalize_ruleset_requirements

# Modes for ``ruleset_catalogs`` attribution.
CATALOG_NONE = "none"
CATALOG_REQUIRES_UNIQUE = "requires_unique"
CATALOG_LEGACY_DEFAULT = "legacy_default"
CATALOG_AMBIGUOUS = "ambiguous"


@dataclass(frozen=True)
class RuntimeAttribution:
    """Normalized attribution facts for one validated manifest."""

    requires_runtime_ids: tuple[str, ...]
    explicit_target_runtime_ids: tuple[str, ...]
    filter_tags: tuple[str, ...]
    catalog_directories: tuple[str, ...]
    catalog_attribution_mode: str
    catalog_runtime_id: str
    diagnostics: tuple[str, ...]
    # Caller-injected host default, kept so ``attribution_runtime_id`` can
    # reproduce the historical loader expression for EVERY manifest shape
    # (including catalogs-less packs, whose ruleset_runtime_id still feeds
    # save-impact checks downstream).
    default_runtime_id: str = ""


def _explicit_target_runtime_ids(manifest: Mapping[str, Any]) -> tuple[str, ...]:
    ids: list[str] = []
    for entry in manifest.get("declared_contributions") or ():
        if not isinstance(entry, Mapping):
            continue
        target = entry.get("target")
        if (
            isinstance(target, Mapping)
            and target.get("scope") == "ruleset"
            and str(target.get("runtime_id") or "").strip()
        ):
            runtime_id = str(target["runtime_id"]).strip()
            if runtime_id not in ids:
                ids.append(runtime_id)
    return tuple(ids)


def derive_runtime_attribution(
    manifest: Mapping[str, Any],
    *,
    default_runtime_id: str = "",
) -> RuntimeAttribution:
    """Classify one manifest's runtime attribution without guessing.

    ``default_runtime_id`` is injected by the caller (the host knows its
    default runtime; this neutral module does not hardcode one).
    """

    manifest = manifest or {}
    requires = tuple(
        str(req["id"]) for req in normalize_ruleset_requirements(manifest)
    )
    catalogs = manifest.get("ruleset_catalogs")
    catalog_dirs: tuple[str, ...] = ()
    if isinstance(catalogs, list):
        catalog_dirs = tuple(
            str(item).strip().replace("\\", "/")
            for item in catalogs
            if isinstance(item, str) and str(item).strip()
        )

    diagnostics: list[str] = []
    if not catalog_dirs:
        mode, catalog_runtime_id = CATALOG_NONE, ""
    elif len(requires) == 1:
        # Unique proof: exactly one required runtime owns the legacy catalogs
        # (unchanged legacy behavior of the composition loader).
        mode, catalog_runtime_id = CATALOG_REQUIRES_UNIQUE, requires[0]
    elif not requires:
        # Old-pack read-compat boundary: ruleset-neutral catalogs attribute to
        # the host default runtime.  Empty default stays fail closed downstream.
        mode, catalog_runtime_id = CATALOG_LEGACY_DEFAULT, str(default_runtime_id or "")
    else:
        # Multiple required runtimes: the first entry must not silently own
        # every catalog.  New consumers report this instead of guessing; the
        # legacy loader keeps its old first-entry behavior on the old path.
        mode, catalog_runtime_id = CATALOG_AMBIGUOUS, ""
        diagnostics.append(
            "ruleset_catalog_attribution_ambiguous:"
            + str(manifest.get("id") or "")
            + ":" + ",".join(requires)
        )
        diagnostics.append("author_action:split_package_or_declare_explicit_targets")

    return RuntimeAttribution(
        requires_runtime_ids=requires,
        explicit_target_runtime_ids=_explicit_target_runtime_ids(manifest),
        filter_tags=tuple(),  # filled by caller via parse_compatible_rulesets (strict)
        catalog_directories=catalog_dirs,
        catalog_attribution_mode=mode,
        catalog_runtime_id=catalog_runtime_id,
        diagnostics=tuple(diagnostics),
        default_runtime_id=str(default_runtime_id or ""),
    )


def attribution_runtime_id(attribution: RuntimeAttribution) -> str:
    """The runtime id the legacy loader records, byte-for-byte old behavior.

    Reproduces the historical expression ``requires[0]["id"] if requires else
    default_runtime_id`` for every manifest shape: ``requires_unique`` and
    ``ambiguous`` resolve to the first required entry on the old path (new
    consumers must treat ambiguity diagnostics as blocking instead of calling
    this), ``legacy_default`` and ``none`` fall back to the caller default.
    """

    if attribution.requires_runtime_ids:
        return attribution.requires_runtime_ids[0]
    return attribution.default_runtime_id


__all__ = [
    "CATALOG_AMBIGUOUS",
    "CATALOG_LEGACY_DEFAULT",
    "CATALOG_NONE",
    "CATALOG_REQUIRES_UNIQUE",
    "RuntimeAttribution",
    "attribution_runtime_id",
    "derive_runtime_attribution",
]

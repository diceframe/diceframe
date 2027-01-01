"""D&D 2024 legacy import profile adapter (Plan v1).

``core:dnd2024`` owns one legacy profile, ``legacy``, which keeps the existing
deterministic ``tools.df_import`` pipeline (plan v1 schema, normalization,
build, doctor, smoke) reachable through the neutral dispatch host
(``src.content_modules.import_profiles``).  It packages no scene records, no
generic NPC records and no item catalog; unsupported references are rejected
by plan-check, so the adapter only wraps the stages that already exist.

Importing this module registers the adapter in the default registry; the
runtime package entry (``src.rulesets.dnd2024.__init__``) imports it so the
profile is discoverable whenever the runtime is available.  Pipeline modules
are imported lazily inside methods: ``tools.df_import.smoke`` imports the
ruleset composition root and must not be pulled in while the runtime package
itself is still initialising.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from src.content_modules.import_profiles import (
    DEFAULT_REGISTRY,
    ImportProfileError,
    ImportProfileRegistry,
    ProfileDescriptor,
    ProfileSection,
    register_import_profile,
)

# Own runtime id, spelled here instead of importing ``runtime`` so the package
# entry can import this module without extending the runtime import cycle.
RUNTIME_ID = "core:dnd2024"
PROFILE_ID = "legacy"
PLAN_VERSIONS = (1,)

_SECTIONS = (
    ProfileSection("module", "Module", ("module", "source")),
    ProfileSection("world", "World", ("world",)),
    ProfileSection("adventure", "Adventure", ("adventure",)),
    ProfileSection("catalogs", "Catalogs", ("catalogs",)),
    ProfileSection(
        "release",
        "Release & verification",
        ("media", "degradations", "decisions", "open_questions", "verification"),
    ),
)


def _descriptor() -> ProfileDescriptor:
    return ProfileDescriptor(
        runtime=RUNTIME_ID,
        profile=PROFILE_ID,
        plan_versions=PLAN_VERSIONS,
        label="D&D 2024 legacy plan (Plan v1)",
        description=(
            "Imports Plan v1 modules through the existing deterministic pipeline: "
            "monsters, encounters and NPC stat-block catalogs only."
        ),
        status="legacy",
        sections=_SECTIONS,
    )


class Dnd2024LegacyImportAdapter:
    """Wraps the existing Plan v1 pipeline behind the neutral adapter protocol."""

    runtime = RUNTIME_ID

    def descriptors(self) -> tuple[ProfileDescriptor, ...]:
        return (_descriptor(),)

    def _require_legacy(self, profile: str, version: int) -> None:
        if profile != PROFILE_ID:
            raise ImportProfileError(
                "profile_not_registered",
                f"profile is not registered for runtime {RUNTIME_ID}: {profile}",
                runtime=RUNTIME_ID,
                profile=str(profile),
                version=version,
                path="profile",
                details={
                    "expected": PROFILE_ID,
                    "actual": str(profile),
                    "fix": "use the legacy profile",
                },
            )
        if version not in PLAN_VERSIONS:
            raise ImportProfileError(
                "profile_version_unsupported",
                f"profile {RUNTIME_ID}:{PROFILE_ID} does not support plan_version {version}",
                runtime=RUNTIME_ID,
                profile=PROFILE_ID,
                version=version,
                path="plan_version",
                details={
                    "expected": "one of " + ", ".join(str(item) for item in PLAN_VERSIONS),
                    "actual": str(version),
                    "fix": "set plan_version to a version this profile supports",
                },
            )

    def plan_template(self, profile: str, version: int) -> dict[str, Any]:
        self._require_legacy(profile, version)
        return {
            "plan_version": PLAN_VERSIONS[0],
            "module": {"runtime": RUNTIME_ID},
            "source": {"files": [], "sections": []},
            "world": {},
            "adventure": {},
            "catalogs": {"monsters": [], "encounters": [], "npcs": []},
        }

    def field_constraints(self, profile: str, version: int) -> dict[str, Any]:
        self._require_legacy(profile, version)
        return {
            "runtime": RUNTIME_ID,
            "profile": PROFILE_ID,
            "plan_version": PLAN_VERSIONS[0],
            "strict_keys": True,
            "reference": "tools/df_import/skill/references/plan-fields.md",
        }

    def default_policy(self, profile: str, version: int) -> dict[str, Any]:
        self._require_legacy(profile, version)
        return {
            "profile": PROFILE_ID,
            "plan_version": PLAN_VERSIONS[0],
            "implicit_runtime": RUNTIME_ID,
            "catalog_kinds": ("monsters", "encounters", "npcs"),
            "unsupported_references": ("scene_ref", "npc_refs", "item_reward"),
        }

    def validate_plan(self, raw: Mapping[str, Any]) -> list[dict[str, Any]]:
        from tools.df_import.plan_check import check_plan

        return [dict(item) for item in check_plan(dict(raw))]

    def normalize_plan(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        from tools.df_import.plan import normalize_plan as legacy_normalize

        return legacy_normalize(dict(raw))

    def build(
        self,
        plan: Mapping[str, Any],
        out_dir: Path,
        *,
        source_root: str | Path | None = None,
    ) -> dict[str, Any]:
        from tools.df_import.build import build as legacy_build

        return legacy_build(dict(plan), out_dir, source_root=source_root)

    def doctor(
        self,
        plan: Mapping[str, Any],
        build_dir: Path,
        *,
        work_root: Path,
        run_dir: Path,
        run_smoke_checks: bool = True,
    ) -> dict[str, Any]:
        from tools.df_import.doctor import doctor as legacy_doctor

        return legacy_doctor(
            dict(plan),
            build_dir,
            work_root=work_root,
            run_dir=run_dir,
            run_smoke_checks=run_smoke_checks,
        )

    def smoke(
        self,
        plan: Mapping[str, Any],
        build_dir: Path,
        run_dir: Path,
    ) -> dict[str, Any]:
        from tools.df_import.smoke import run_smoke

        return run_smoke(dict(plan), build_dir, run_dir)


ADAPTER = Dnd2024LegacyImportAdapter()


def register(registry: ImportProfileRegistry = DEFAULT_REGISTRY) -> None:
    """Register the legacy adapter in ``registry`` (default: process registry)."""

    registry.register(ADAPTER)


register()


__all__ = [
    "ADAPTER",
    "PLAN_VERSIONS",
    "PROFILE_ID",
    "RUNTIME_ID",
    "Dnd2024LegacyImportAdapter",
    "register",
]

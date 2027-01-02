"""D&D 2024 import profile adapter (legacy Plan v1 + tactical Plan v2).

``core:dnd2024`` registers one adapter instance owning two descriptors:

- ``legacy`` (Plan v1, ``status="legacy"``): the unchanged deterministic
  ``tools.df_import`` pipeline; ``plan_version`` is never auto-upgraded.
- ``tactical`` (Plan v2, ``status="current"``): the tactical profile whose
  static contract, normalization and compilation cover all five outcome
  kinds, milestone advancement, tactical scenes, NPC entities, items and the
  GM lorebook.

``ImportProfileRegistry`` keys adapters by ``runtime``, so a single
``Dnd2024ImportAdapter`` routes each method by ``(profile, version)`` to
``Dnd2024LegacyImportAdapter`` or the v2 modules.  Importing this module
registers the unified adapter in ``DEFAULT_REGISTRY``.

Pipeline modules are imported lazily inside methods so importing the runtime
package never pulls in the heavy build/smoke graph.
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
    read_plan_identity,
)

# Own runtime id, spelled here instead of importing ``runtime`` so the package
# entry can import this module without extending the runtime import cycle.
RUNTIME_ID = "core:dnd2024"
PROFILE_ID = "legacy"
PLAN_VERSIONS = (1,)
TACTICAL_PROFILE_ID = "tactical"
TACTICAL_PLAN_VERSIONS = (2,)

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


def _tactical_descriptor() -> ProfileDescriptor:
    return ProfileDescriptor(
        runtime=RUNTIME_ID,
        profile=TACTICAL_PROFILE_ID,
        plan_versions=TACTICAL_PLAN_VERSIONS,
        label="D&D 2024 tactical plan (Plan v2)",
        description=(
            "Imports Plan v2 modules with all five outcome kinds, milestone "
            "advancement, tactical scenes, NPC entities, items and GM lorebook."
        ),
        status="current",
        sections=(
            ProfileSection(
                "overview", "Module & source",
                ("module", "source", "runtime", "profile", "plan_version"),
            ),
            ProfileSection("world", "World & lorebook", ("world",)),
            ProfileSection("source_library", "Source library", ("source_library",)),
            ProfileSection("adventure", "Adventure & tactical entities", ("adventure",)),
            ProfileSection("catalogs", "Catalogs", ("catalogs",)),
            ProfileSection("assets", "Media & assets", ("media",)),
            ProfileSection(
                "release", "Release & verification",
                ("degradations", "decisions", "open_questions", "verification"),
            ),
        ),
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


class Dnd2024ImportAdapter:
    """Unified ``core:dnd2024`` adapter routing legacy and tactical profiles."""

    runtime = RUNTIME_ID

    def __init__(self) -> None:
        self._legacy = Dnd2024LegacyImportAdapter()

    def descriptors(self) -> tuple[ProfileDescriptor, ...]:
        return (_descriptor(), _tactical_descriptor())

    def _require_profile_version(self, profile: str, version: int) -> str:
        if profile not in (PROFILE_ID, TACTICAL_PROFILE_ID):
            raise ImportProfileError(
                "profile_not_registered",
                f"profile is not registered for runtime {RUNTIME_ID}: {profile}",
                runtime=RUNTIME_ID,
                profile=str(profile),
                version=version,
                path="profile",
                details={
                    "expected": "one of legacy, tactical",
                    "actual": str(profile),
                    "fix": "use a profile discovered for core:dnd2024",
                },
            )
        allowed = PLAN_VERSIONS if profile == PROFILE_ID else TACTICAL_PLAN_VERSIONS
        if not isinstance(version, int) or isinstance(version, bool) or version not in allowed:
            raise ImportProfileError(
                "profile_version_unsupported",
                f"profile {RUNTIME_ID}:{profile} does not support plan_version {version}",
                runtime=RUNTIME_ID,
                profile=profile,
                version=version,
                path="plan_version",
                details={
                    "expected": "one of " + ", ".join(str(item) for item in allowed),
                    "actual": str(version),
                    "fix": "set plan_version to a version this profile supports",
                },
            )
        return profile

    def _route_plan_profile(self, raw: Mapping[str, Any]) -> str:
        identity = read_plan_identity(raw)
        if identity.runtime != RUNTIME_ID:
            raise ImportProfileError(
                "runtime_not_registered",
                f"runtime is not registered by the D&D import adapter: {identity.runtime}",
                runtime=identity.runtime,
                profile=identity.profile,
                version=identity.version,
                path="runtime",
                details={
                    "expected": RUNTIME_ID,
                    "actual": identity.runtime,
                    "fix": f"use runtime {RUNTIME_ID}",
                },
            )
        profile = identity.profile or PROFILE_ID
        return self._require_profile_version(profile, identity.version)

    def plan_template(self, profile: str, version: int) -> dict[str, Any]:
        resolved = self._require_profile_version(profile, version)
        if resolved == PROFILE_ID:
            return self._legacy.plan_template(profile, version)
        return {
            "plan_version": TACTICAL_PLAN_VERSIONS[0],
            "runtime": RUNTIME_ID,
            "profile": TACTICAL_PROFILE_ID,
            "module": {"runtime": RUNTIME_ID},
            "source": {"files": [], "sections": []},
            "world": {"template": {}, "book": {}},
            "adventure": {
                "chapters": [],
                "start_node_ids": [],
                "nodes": [],
                "objectives": [],
                "milestones": [],
                "automation_level": "guided",
                "milestone_advancement": [],
                "scenes": [],
                "npc_entities": [],
                "handouts": [],
            },
            "catalogs": {"monsters": [], "encounters": [], "npcs": [], "items": []},
        }

    def field_constraints(self, profile: str, version: int) -> dict[str, Any]:
        resolved = self._require_profile_version(profile, version)
        if resolved == PROFILE_ID:
            return self._legacy.field_constraints(profile, version)
        return {
            "runtime": RUNTIME_ID,
            "profile": TACTICAL_PROFILE_ID,
            "plan_version": TACTICAL_PLAN_VERSIONS[0],
            "strict_keys": True,
            "compile_only_adventure_keys": [
                "milestone_advancement", "scenes", "npc_entities", "handouts",
            ],
            "outcome_types": [
                "world_op", "item_reward", "currency_reward", "progress_event", "reveal",
            ],
            "reference": "tools/df_import/skill/references/plan-fields.md",
        }

    def default_policy(self, profile: str, version: int) -> dict[str, Any]:
        resolved = self._require_profile_version(profile, version)
        if resolved == PROFILE_ID:
            return self._legacy.default_policy(profile, version)
        return {
            "profile": TACTICAL_PROFILE_ID,
            "plan_version": TACTICAL_PLAN_VERSIONS[0],
            "implicit_runtime": RUNTIME_ID,
            "catalog_kinds": ("monsters", "encounters", "npcs", "items"),
            "outcome_types": (
                "world_op", "item_reward", "currency_reward", "progress_event", "reveal",
            ),
            "reference_policy": "adventure-local",
            "unsupported_references": (),
        }

    def validate_plan(self, raw: Mapping[str, Any]) -> list[dict[str, Any]]:
        profile = self._route_plan_profile(raw)
        if profile == PROFILE_ID:
            return self._legacy.validate_plan(raw)
        from tools.df_import.plan_check_v2 import check_plan_v2

        return [dict(item) for item in check_plan_v2(dict(raw))]

    def normalize_plan(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        profile = self._route_plan_profile(raw)
        if profile == PROFILE_ID:
            return self._legacy.normalize_plan(raw)
        from tools.df_import.plan_v2 import normalize_plan_v2

        return normalize_plan_v2(dict(raw))

    def build(
        self,
        plan: Mapping[str, Any],
        out_dir: Path,
        *,
        source_root: str | Path | None = None,
    ) -> dict[str, Any]:
        profile = self._route_plan_profile(plan)
        if profile == PROFILE_ID:
            return self._legacy.build(plan, out_dir, source_root=source_root)
        from tools.df_import.v2_build import build_v2

        return build_v2(dict(plan), out_dir, source_root=source_root)

    def doctor(
        self,
        plan: Mapping[str, Any],
        build_dir: Path,
        *,
        work_root: Path,
        run_dir: Path,
        run_smoke_checks: bool = True,
    ) -> dict[str, Any]:
        profile = self._route_plan_profile(plan)
        if profile == PROFILE_ID:
            return self._legacy.doctor(
                plan,
                build_dir,
                work_root=work_root,
                run_dir=run_dir,
                run_smoke_checks=run_smoke_checks,
            )
        from tools.df_import.v2_doctor import doctor_v2

        return doctor_v2(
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
        profile = self._route_plan_profile(plan)
        if profile == PROFILE_ID:
            return self._legacy.smoke(plan, build_dir, run_dir)
        from tools.df_import.v2_doctor import smoke_v2

        return smoke_v2(dict(plan), build_dir, run_dir)


ADAPTER = Dnd2024ImportAdapter()


def register(registry: ImportProfileRegistry = DEFAULT_REGISTRY) -> None:
    """Register the unified D&D adapter in ``registry`` (default: process registry)."""

    registry.register(ADAPTER)


register()


__all__ = [
    "ADAPTER",
    "PLAN_VERSIONS",
    "PROFILE_ID",
    "RUNTIME_ID",
    "TACTICAL_PLAN_VERSIONS",
    "TACTICAL_PROFILE_ID",
    "Dnd2024ImportAdapter",
    "Dnd2024LegacyImportAdapter",
    "register",
]

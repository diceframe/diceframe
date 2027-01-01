"""Runtime/profile dispatch host for adventure-module importers.

The importer pipeline (``plan-check`` / ``build`` / ``doctor`` / ``smoke``) is
rule-specific, while the dispatch surface is not.  This module defines that
neutral surface: an identity (``runtime`` + ``profile`` + ``plan_version``), a
profile descriptor, the adapter protocol, a registry and structured fail-closed
errors.  It is deliberately dependency-free (stdlib only, like
``kind_contracts.py``) and imports no ruleset, webui or engine module; concrete
adapters register themselves from their own runtime package or entry point.

Identity rules:

- Plan v2 and later carry ``runtime``, ``profile`` and ``plan_version`` at the
  top level.
- Plan v1 (legacy) carries ``plan_version: 1`` and ``module.runtime``; when the
  top-level ``profile`` is absent, the runtime's single ``status == "legacy"``
  profile is used as the default.  Legacy plans are never upgraded implicitly.

An empty registry resolves nothing: unknown runtimes, unknown profiles and
unsupported versions all fail closed with :class:`ImportProfileError`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

PROFILE_STATUSES = ("legacy", "current")
IDENTITY_KEYS = ("runtime", "profile", "plan_version")
ERROR_CODES = (
    "runtime_not_registered",
    "profile_not_registered",
    "profile_version_unsupported",
    "plan_identity_invalid",
)


def _non_empty_str(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value.strip()


@dataclass(frozen=True, slots=True)
class PlanIdentity:
    """The dispatch identity of one import plan."""

    runtime: str
    profile: str
    version: int


@dataclass(frozen=True, slots=True)
class ProfileSection:
    """One authoring section the UI/agent surface may group plan fields into."""

    section_id: str
    title: str
    fields: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _non_empty_str(self.section_id, "section_id")
        _non_empty_str(self.title, "section title")
        if not isinstance(self.fields, tuple) or not all(
            isinstance(item, str) and item.strip() for item in self.fields
        ):
            raise ValueError("section fields must be a tuple of non-empty strings")


@dataclass(frozen=True, slots=True)
class ProfileDescriptor:
    """What one profile of one runtime offers to authors and discovery callers."""

    runtime: str
    profile: str
    plan_versions: tuple[int, ...]
    label: str
    description: str
    status: str = "current"
    sections: tuple[ProfileSection, ...] = ()

    def __post_init__(self) -> None:
        _non_empty_str(self.runtime, "runtime")
        _non_empty_str(self.profile, "profile")
        _non_empty_str(self.label, "label")
        if not isinstance(self.description, str):
            raise ValueError("description must be a string")
        if self.status not in PROFILE_STATUSES:
            raise ValueError(f"profile status must be one of {PROFILE_STATUSES}")
        versions = self.plan_versions
        if (
            not isinstance(versions, tuple)
            or not versions
            or not all(
                isinstance(item, int) and not isinstance(item, bool) and item >= 1
                for item in versions
            )
            or len(set(versions)) != len(versions)
        ):
            raise ValueError("plan_versions must be a non-empty tuple of unique positive integers")
        if not isinstance(self.sections, tuple) or not all(
            isinstance(item, ProfileSection) for item in self.sections
        ):
            raise ValueError("sections must be a tuple of ProfileSection")


class ImportProfileError(ValueError):
    """Structured fail-closed dispatch error with an issue-shaped projection."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        runtime: str = "",
        profile: str = "",
        version: int | None = None,
        path: str = "",
        details: Mapping[str, Any] | None = None,
    ) -> None:
        if code not in ERROR_CODES:
            raise ValueError(f"unknown import profile error code: {code!r}")
        super().__init__(message)
        self.code = code
        self.message = message
        self.runtime = runtime
        self.profile = profile
        self.version = version
        self.path = path
        self.details = dict(details or {})

    def to_issue(self, *, severity: str = "blocker", path: str = "") -> dict[str, str]:
        """Project the error into the plan-issue dict shape used by df-import."""

        return {
            "code": self.code,
            "severity": severity,
            "path": path or self.path,
            "message": self.message,
            "expected": str(self.details.get("expected", "")),
            "actual": str(self.details.get("actual", "")),
            "fix": str(self.details.get("fix", "")),
        }


class ImportProfileAdapter(Protocol):
    """Per-runtime adapter: descriptors plus the deterministic importer pipeline.

    Implementations live with their runtime; the host never imports them.
    """

    runtime: str

    def descriptors(self) -> tuple[ProfileDescriptor, ...]: ...

    def plan_template(self, profile: str, version: int) -> dict[str, Any]: ...

    def field_constraints(self, profile: str, version: int) -> dict[str, Any]: ...

    def default_policy(self, profile: str, version: int) -> dict[str, Any]: ...

    def validate_plan(self, raw: Mapping[str, Any]) -> list[dict[str, Any]]: ...

    def normalize_plan(self, raw: Mapping[str, Any]) -> dict[str, Any]: ...

    def build(
        self,
        plan: Mapping[str, Any],
        out_dir: Path,
        *,
        source_root: str | Path | None = None,
    ) -> dict[str, Any]: ...

    def doctor(
        self,
        plan: Mapping[str, Any],
        build_dir: Path,
        *,
        work_root: Path,
        run_dir: Path,
        run_smoke_checks: bool = True,
    ) -> dict[str, Any]: ...

    def smoke(
        self,
        plan: Mapping[str, Any],
        build_dir: Path,
        run_dir: Path,
    ) -> dict[str, Any]: ...


class ImportProfileRegistry:
    """Registry of import adapters keyed by runtime; each runtime owns its profiles."""

    def __init__(self) -> None:
        self._adapters: dict[str, ImportProfileAdapter] = {}
        self._profiles: dict[str, dict[str, ProfileDescriptor]] = {}

    def register(self, adapter: ImportProfileAdapter) -> None:
        runtime = _non_empty_str(getattr(adapter, "runtime", None), "adapter runtime")
        if runtime in self._adapters:
            raise ValueError(f"import profile runtime already registered: {runtime}")
        descriptors_method = getattr(adapter, "descriptors", None)
        if not callable(descriptors_method):
            raise ValueError("import profile adapter must provide descriptors()")
        raw_descriptors = descriptors_method()
        if not isinstance(raw_descriptors, tuple) or not raw_descriptors:
            raise ValueError(
                f"import profile adapter {runtime} must return a non-empty tuple of descriptors"
            )
        table: dict[str, ProfileDescriptor] = {}
        legacy_profiles: list[str] = []
        for descriptor in raw_descriptors:
            if not isinstance(descriptor, ProfileDescriptor):
                raise ValueError(
                    f"import profile adapter {runtime} returned a non-descriptor entry"
                )
            if descriptor.runtime != runtime:
                raise ValueError(
                    f"descriptor runtime {descriptor.runtime!r} does not match adapter {runtime!r}"
                )
            if descriptor.profile in table:
                raise ValueError(
                    f"import profile already registered: {runtime}:{descriptor.profile}"
                )
            if descriptor.status == "legacy":
                legacy_profiles.append(descriptor.profile)
            table[descriptor.profile] = descriptor
        if len(legacy_profiles) > 1:
            raise ValueError(
                f"runtime {runtime} registers more than one legacy profile: "
                + ", ".join(sorted(legacy_profiles))
            )
        self._adapters[runtime] = adapter
        self._profiles[runtime] = table

    def runtimes(self) -> tuple[str, ...]:
        """Registered runtime ids; empty when nothing has registered yet."""

        return tuple(sorted(self._adapters))

    def descriptors(self, runtime: str | None = None) -> tuple[ProfileDescriptor, ...]:
        """Discovered profile descriptors, optionally filtered by runtime.

        An unregistered runtime yields an empty tuple here; ``resolve`` is the
        fail-closed entry point.
        """

        if runtime is None:
            selected = [
                descriptor
                for table in self._profiles.values()
                for descriptor in table.values()
            ]
        else:
            selected = list(self._profiles.get(str(runtime).strip(), {}).values())
        return tuple(sorted(selected, key=lambda item: (item.runtime, item.profile)))

    def descriptor_for(self, identity: PlanIdentity) -> ProfileDescriptor:
        """Resolve the matching descriptor, filling the legacy default profile.

        Raises :class:`ImportProfileError` when the runtime is unregistered,
        the profile is unknown, or the version is unsupported.
        """

        runtime = identity.runtime.strip()
        profile = identity.profile.strip()
        adapter = self._adapters.get(runtime)
        if adapter is None:
            raise ImportProfileError(
                "runtime_not_registered",
                f"runtime is not registered: {runtime or '(missing)'}",
                runtime=runtime,
                profile=profile,
                version=identity.version,
                path="runtime",
                details={
                    "available": self.runtimes(),
                    "expected": "one of " + (", ".join(self.runtimes()) or "(none)"),
                    "actual": runtime,
                    "fix": "register the runtime's import adapter before dispatching",
                },
            )
        table = self._profiles[runtime]
        if not profile:
            legacy = [item for item in table.values() if item.status == "legacy"]
            if not legacy:
                raise ImportProfileError(
                    "plan_identity_invalid",
                    f"plan must declare a profile: runtime {runtime} has no legacy default",
                    runtime=runtime,
                    version=identity.version,
                    path="profile",
                    details={
                        "expected": "explicit profile",
                        "actual": "(missing)",
                        "fix": "set the top-level profile field",
                    },
                )
            descriptor = legacy[0]
        else:
            found = table.get(profile)
            if found is None:
                raise ImportProfileError(
                    "profile_not_registered",
                    f"profile is not registered for runtime {runtime}: {profile}",
                    runtime=runtime,
                    profile=profile,
                    version=identity.version,
                    path="profile",
                    details={
                        "expected": "one of " + ", ".join(sorted(table)),
                        "actual": profile,
                        "available": tuple(sorted(table)),
                        "fix": "use a profile discovered for this runtime",
                    },
                )
            descriptor = found
        if identity.version not in descriptor.plan_versions:
            raise ImportProfileError(
                "profile_version_unsupported",
                f"profile {runtime}:{descriptor.profile} does not support plan_version "
                f"{identity.version}",
                runtime=runtime,
                profile=descriptor.profile,
                version=identity.version,
                path="plan_version",
                details={
                    "expected": "one of "
                    + ", ".join(str(item) for item in descriptor.plan_versions),
                    "actual": str(identity.version),
                    "fix": "set plan_version to a version this profile supports",
                },
            )
        return descriptor

    def resolve(self, identity: PlanIdentity) -> ImportProfileAdapter:
        """Return the adapter that owns the identity, or raise ImportProfileError."""

        descriptor = self.descriptor_for(identity)
        return self._adapters[descriptor.runtime]


DEFAULT_REGISTRY = ImportProfileRegistry()


def read_plan_identity(raw: Mapping[str, Any]) -> PlanIdentity:
    """Read the dispatch identity from a plan without consulting any registry.

    ``runtime`` may be top-level (Plan v2) or ``module.runtime`` (Plan v1).
    An absent ``profile`` is kept as ``""``; the registry fills it with the
    runtime's legacy default when one exists, otherwise it fails closed.
    """

    if not isinstance(raw, Mapping):
        raise ImportProfileError(
            "plan_identity_invalid",
            "plan must be a JSON object",
            path="plan",
            details={"expected": "object", "actual": type(raw).__name__},
        )
    version = raw.get("plan_version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ImportProfileError(
            "plan_identity_invalid",
            "plan_version must be a positive integer",
            path="plan_version",
            details={"expected": "integer >= 1", "actual": repr(version)},
        )
    runtime_raw = raw.get("runtime")
    if runtime_raw is None:
        module = raw.get("module")
        runtime_raw = module.get("runtime") if isinstance(module, Mapping) else None
    if not isinstance(runtime_raw, str) or not runtime_raw.strip():
        raise ImportProfileError(
            "plan_identity_invalid",
            "plan must declare a runtime (top-level runtime or module.runtime)",
            version=version,
            path="runtime",
            details={
                "expected": "non-empty runtime id",
                "actual": repr(runtime_raw),
                "fix": "set runtime or module.runtime",
            },
        )
    profile_raw = raw.get("profile")
    if profile_raw is None:
        profile = ""
    elif not isinstance(profile_raw, str):
        raise ImportProfileError(
            "plan_identity_invalid",
            "plan profile must be a string",
            runtime=runtime_raw.strip(),
            version=version,
            path="profile",
            details={"expected": "profile id string", "actual": repr(profile_raw)},
        )
    else:
        profile = profile_raw.strip()
    return PlanIdentity(runtime=runtime_raw.strip(), profile=profile, version=version)


def register_import_profile(adapter: ImportProfileAdapter) -> None:
    """Register one runtime's import adapter in the process-wide registry."""

    DEFAULT_REGISTRY.register(adapter)


def list_import_descriptors(runtime: str | None = None) -> tuple[ProfileDescriptor, ...]:
    """Discover registered profile descriptors (empty before any registration)."""

    return DEFAULT_REGISTRY.descriptors(runtime)


def resolve_import_profile(identity: PlanIdentity) -> ImportProfileAdapter:
    """Resolve an identity in the process-wide registry (fail closed)."""

    return DEFAULT_REGISTRY.resolve(identity)


def resolve_plan_adapter(
    raw: Mapping[str, Any],
    registry: ImportProfileRegistry = DEFAULT_REGISTRY,
) -> tuple[PlanIdentity, ImportProfileAdapter]:
    """Read a plan's identity and resolve its adapter in one fail-closed step.

    The returned identity has the legacy default profile filled in, so callers
    always see the profile that actually handled the plan.
    """

    identity = read_plan_identity(raw)
    descriptor = registry.descriptor_for(identity)
    resolved = PlanIdentity(
        runtime=descriptor.runtime,
        profile=descriptor.profile,
        version=identity.version,
    )
    return resolved, registry.resolve(resolved)


__all__ = [
    "DEFAULT_REGISTRY",
    "ERROR_CODES",
    "IDENTITY_KEYS",
    "PROFILE_STATUSES",
    "ImportProfileAdapter",
    "ImportProfileError",
    "ImportProfileRegistry",
    "PlanIdentity",
    "ProfileDescriptor",
    "ProfileSection",
    "list_import_descriptors",
    "read_plan_identity",
    "register_import_profile",
    "resolve_import_profile",
    "resolve_plan_adapter",
]

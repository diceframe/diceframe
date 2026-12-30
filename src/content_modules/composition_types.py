"""Pure data types and target/ref validation for L5b composition."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
import re
from typing import Any

from src.content_modules.kind_contracts import (
    CompositionPolicy,
    KindContract,
    VariantSchema,
)
from src.content_modules.refs import (
    CONTENT_KIND_REGISTRY,
    ContentRef,
    is_custom_kind_name,
    parse_content_ref,
)

TARGET_FIELDS = frozenset({
    "scope", "runtime_id", "minimum_runtime_version",
    "required_capabilities", "incompatible_capabilities",
})
CAPABILITY_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
PATCH_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
CONTRIBUTION_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
PACKAGE_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class SpecError(ValueError):
    """Structured manifest/composition failure with a stable token."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        self.token = f"{code}:{detail}" if detail else code
        super().__init__(self.token)


class CompositionFailure(Exception):
    """Internal control-flow exception carrying attribution for isolation."""

    def __init__(
        self,
        code: str,
        detail: str = "",
        *,
        package_id: str = "",
        target_ref: Mapping[str, Any] | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.detail = detail
        self.package_id = package_id
        self.target_ref = dict(target_ref or {})
        self.extra = dict(extra or {})
        super().__init__(f"{code}:{detail}" if detail else code)


def _capabilities_tuple(value: Any, label: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)) or any(not isinstance(item, str) for item in value):
        raise ValueError(f"{label} must be an array of strings")
    items = tuple(value)
    if len(set(items)) != len(items):
        raise ValueError(f"{label} contains duplicates")
    for item in items:
        if not CAPABILITY_NAME_RE.fullmatch(item):
            raise ValueError(f"invalid capability name: {item!r}")
    return tuple(sorted(items))


@dataclass(frozen=True, slots=True)
class CompositionTarget:
    scope: str
    runtime_id: str = ""
    minimum_runtime_version: int = 1
    required_capabilities: tuple[str, ...] = ()
    incompatible_capabilities: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.scope not in {"host", "ruleset"}:
            raise ValueError(f"invalid target scope: {self.scope!r}")
        if self.scope == "host":
            if (
                self.runtime_id
                or self.required_capabilities
                or self.incompatible_capabilities
                or self.minimum_runtime_version != 1
            ):
                raise ValueError("host target cannot carry ruleset fields")
            return
        if not isinstance(self.runtime_id, str) or not self.runtime_id or len(self.runtime_id) > 160:
            raise ValueError("ruleset target requires runtime_id")
        if (
            isinstance(self.minimum_runtime_version, bool)
            or not isinstance(self.minimum_runtime_version, int)
            or self.minimum_runtime_version < 1
        ):
            raise ValueError("minimum_runtime_version must be a positive integer")
        required = _capabilities_tuple(self.required_capabilities, "required_capabilities")
        incompatible = _capabilities_tuple(self.incompatible_capabilities, "incompatible_capabilities")
        if set(required) & set(incompatible):
            raise ValueError("capability cannot be both required and incompatible")
        object.__setattr__(self, "required_capabilities", required)
        object.__setattr__(self, "incompatible_capabilities", incompatible)

    def to_dict(self) -> dict[str, Any]:
        if self.scope == "host":
            return {"scope": "host"}
        return {
            "scope": "ruleset",
            "runtime_id": self.runtime_id,
            "minimum_runtime_version": self.minimum_runtime_version,
            "required_capabilities": list(self.required_capabilities),
            "incompatible_capabilities": list(self.incompatible_capabilities),
        }


def parse_target_spec(raw: Any) -> CompositionTarget:
    """Validate the closed JSON shape of a CompositionTarget."""
    if not isinstance(raw, Mapping):
        raise SpecError("definition_target_invalid", "object_required")
    unknown = sorted(set(raw) - TARGET_FIELDS)
    if unknown:
        raise SpecError("definition_target_invalid", str(unknown[0]))
    scope = raw.get("scope")
    if scope == "host":
        if set(raw) - {"scope", "minimum_runtime_version"}:
            raise SpecError("definition_target_invalid", "host_fields")
        minimum_host = raw.get("minimum_runtime_version", 1)
        if minimum_host != 1 or isinstance(minimum_host, bool):
            raise SpecError("definition_target_invalid", "minimum_runtime_version")
        return CompositionTarget("host")
    if scope != "ruleset":
        raise SpecError("definition_target_invalid", "scope")
    runtime_id = raw.get("runtime_id")
    runtime_id_text = runtime_id if isinstance(runtime_id, str) else ""
    try:
        return CompositionTarget(
            scope="ruleset",
            runtime_id=runtime_id_text,
            minimum_runtime_version=raw.get("minimum_runtime_version", 1),
            required_capabilities=raw.get("required_capabilities", ()),
            incompatible_capabilities=raw.get("incompatible_capabilities", ()),
        )
    except (TypeError, ValueError) as exc:
        raise SpecError("definition_target_invalid", str(exc)) from exc


def resolve_target_declaration(
    raw: Any,
    *,
    requires_rulesets: Sequence[Mapping[str, Any]],
    plugin_type: str,
    self_runtime_id: str = "",
    self_runtime_version: int = 1,
    explicit: bool,
) -> CompositionTarget:
    """Resolve an explicit or default content target and verify hard requirements."""
    del plugin_type
    if explicit:
        target = parse_target_spec(raw)
    else:
        if len(requires_rulesets) > 1:
            raise SpecError("definition_target_ambiguous", "multiple_requires_rulesets")
        if len(requires_rulesets) == 1:
            req = requires_rulesets[0]
            target = CompositionTarget(
                "ruleset", str(req["id"]), int(req.get("minimum_version", 1)),
            )
        else:
            target = CompositionTarget("host")
    if target.scope == "host":
        return target
    matching = [item for item in requires_rulesets if item["id"] == target.runtime_id]
    if self_runtime_id and target.runtime_id == self_runtime_id:
        if target.minimum_runtime_version > int(self_runtime_version):
            raise SpecError("definition_target_not_required", target.runtime_id)
    elif not matching or target.minimum_runtime_version < int(matching[0].get("minimum_version", 1)):
        raise SpecError("definition_target_not_required", target.runtime_id)
    return target


def parse_definition_ref(
    raw: Any,
    *,
    default_source: str = "",
    require_explicit: bool = False,
    error_code: str = "definition_patch_target_invalid",
    extra_kinds: Sequence[str] = (),
) -> dict[str, str]:
    """Parse a ContentRef into normalized four-field portable identity."""
    if isinstance(raw, Mapping):
        kind_hint = raw.get("kind")
    elif isinstance(raw, str):
        kind_hint = raw.partition(":")[0]
    else:
        kind_hint = None
    extras = set(extra_kinds)
    if (
        isinstance(kind_hint, str)
        and is_custom_kind_name(kind_hint)
        and not CONTENT_KIND_REGISTRY.supports(kind_hint)
    ):
        extras.add(kind_hint)
    try:
        ref = parse_content_ref(
            raw, default_source=default_source, extra_kinds=tuple(sorted(extras)),
        )
    except Exception as exc:
        raise SpecError(error_code, "ref_syntax") from exc
    if require_explicit and not ref.explicit:
        raise SpecError(error_code, "explicit_source_required")
    if ref.source_kind not in {"module", "core"}:
        raise SpecError(error_code, f"source_kind:{ref.source_kind}")
    return {
        "source_kind": ref.source_kind,
        "source_id": ref.source_id,
        "kind": ref.kind,
        "id": ref.id,
    }


def ref_source(source: Mapping[str, str] | ContentRef) -> str:
    if isinstance(source, ContentRef):
        return source.source
    return f"{source['source_kind']}:{source['source_id']}"


def format_patch_ref(package_id: str, contribution_id: str, patch_id: str) -> str:
    return f"{package_id}:{contribution_id}:{patch_id}"


def parse_patch_ref(
    value: Any, *, error_code: str = "definition_patch_after_invalid",
) -> tuple[str, str, str]:
    if not isinstance(value, str):
        raise SpecError(error_code, "string_required")
    parts = value.split(":")
    if (
        len(parts) != 3
        or not PACKAGE_ID_RE.fullmatch(parts[0])
        or not CONTRIBUTION_ID_RE.fullmatch(parts[1])
        or parts[1].startswith("legacy-")
        or not PATCH_ID_RE.fullmatch(parts[2])
    ):
        raise SpecError(error_code, "format")
    return parts[0], parts[1], parts[2]


@dataclass(frozen=True, slots=True)
class DefinitionPatch:
    patch_id: str
    contribution_id: str
    package_id: str
    target: CompositionTarget
    target_ref: Mapping[str, str]
    expected_schema_version: int | None = None
    expected_digest: str = ""
    priority: int = 0
    after: tuple[str, ...] = ()
    optional: bool = False
    operations: tuple[Mapping[str, Any], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "target_ref", deepcopy(dict(self.target_ref)))
        object.__setattr__(
            self, "operations", tuple(deepcopy(dict(op)) for op in self.operations),
        )

    @property
    def patch_ref(self) -> str:
        return format_patch_ref(self.package_id, self.contribution_id, self.patch_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "patch_ref": self.patch_ref,
            "patch_id": self.patch_id,
            "contribution_id": self.contribution_id,
            "package_id": self.package_id,
            "target": self.target.to_dict(),
            "target_ref": dict(self.target_ref),
            "expected_schema_version": self.expected_schema_version,
            "expected_digest": self.expected_digest,
            "priority": self.priority,
            "after": list(self.after),
            "optional": self.optional,
            "operations": deepcopy(list(self.operations)),
        }


@dataclass(frozen=True, slots=True)
class SourceRecord:
    kind: str
    record_id: str
    value: Mapping[str, Any]
    target: CompositionTarget | None = None
    schema_version: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", deepcopy(dict(self.value)))


@dataclass(frozen=True, slots=True)
class DefinitionSource:
    label: str
    records: tuple[SourceRecord, ...] = ()
    package_id: str = ""
    package_version: str = ""
    package_digest: str = ""
    artifact_digest: str = ""
    kind_owners: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        keys = [(item.kind, item.record_id) for item in self.records]
        if len(set(keys)) != len(keys):
            raise ValueError(f"duplicate records in source {self.label}")
        object.__setattr__(
            self, "records", tuple(sorted(self.records, key=lambda item: (item.kind, item.record_id))),
        )
        object.__setattr__(self, "kind_owners", dict(self.kind_owners))


@dataclass(frozen=True, slots=True)
class RuntimeTargetMetadata:
    id: str
    version: int = 1
    capabilities: Mapping[str, Any] = field(default_factory=dict)
    contract_version: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "capabilities", dict(self.capabilities))


@dataclass(frozen=True, slots=True)
class CompositionStrategy:
    strategy_version: int = 1
    priority_overrides: Mapping[str, int] = field(default_factory=dict)
    max_total_definitions: int = 20000
    max_snapshot_bytes: int = 32 * 1024 * 1024
    require_expected: bool = False
    isolate_invalid: bool = False

    def __post_init__(self) -> None:
        if self.strategy_version != 1:
            raise ValueError("unsupported strategy_version")
        for key, value in self.priority_overrides.items():
            parse_patch_ref(key, error_code="definition_patch_priority_invalid")
            if isinstance(value, bool) or not isinstance(value, int) or not -10000 <= value <= 10000:
                raise ValueError("invalid priority override")
        object.__setattr__(
            self, "priority_overrides", {k: self.priority_overrides[k] for k in sorted(self.priority_overrides)},
        )
        if (
            self.max_total_definitions < 1
            or self.max_snapshot_bytes < 1024
            or not isinstance(self.require_expected, bool)
        ):
            raise ValueError("invalid composition budget or flag")


@dataclass(frozen=True, slots=True)
class CompositionPackage:
    package_id: str
    package_version: str = "1.0.0"
    package_digest: str = ""
    artifact_digest: str = ""
    requires_plugins: tuple[Mapping[str, str], ...] = ()
    requires_rulesets: tuple[Mapping[str, Any], ...] = ()
    sources: tuple[DefinitionSource, ...] = ()
    contracts: tuple[KindContract, ...] = ()
    patches: tuple[DefinitionPatch, ...] = ()
    enabled: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "requires_plugins", tuple(deepcopy(dict(item)) for item in self.requires_plugins),
        )
        object.__setattr__(
            self, "requires_rulesets", tuple(deepcopy(dict(item)) for item in self.requires_rulesets),
        )


@dataclass(frozen=True, slots=True)
class ParsedCustomKind:
    content_kind: str
    contribution_id: str
    record_id_field: str
    keys: tuple[str, ...]
    required_keys: tuple[str, ...]
    enums: tuple[tuple[str, tuple[str, ...]], ...] = ()
    ref_fields: tuple[str, ...] = ()
    schema_version: int = 1
    directory: str = ""
    variant: VariantSchema | None = None
    composition: CompositionPolicy | None = None
    target: CompositionTarget = field(default_factory=lambda: CompositionTarget("host"))
    target_explicit: bool = False


@dataclass(frozen=True)
class CompositionManifestValidation:
    package_id: str = ""
    declarations: tuple[ParsedCustomKind, ...] = ()
    patches: tuple[DefinitionPatch, ...] = ()
    records: Mapping[str, Mapping[str, dict[str, Any]]] = field(default_factory=dict)
    blockers: tuple[str, ...] = ()
    diagnostics: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class CompositionRequest:
    target: CompositionTarget
    runtime: RuntimeTargetMetadata
    base_sources: tuple[DefinitionSource, ...] = ()
    packages: tuple[CompositionPackage, ...] = ()
    base_kind_contracts: tuple[KindContract, ...] = ()
    strategy: CompositionStrategy = field(default_factory=CompositionStrategy)
    post_validate: Any = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class CompositionResult:
    ok: bool
    snapshot: Mapping[str, Any] | None = None
    blockers: tuple[str, ...] = ()
    diagnostics: tuple[Mapping[str, Any], ...] = ()
    conflicts: tuple[Mapping[str, Any], ...] = ()
    order: Mapping[str, Any] = field(default_factory=dict)
    resolved_sources: tuple[DefinitionSource, ...] = ()
    excluded_optional_patches: tuple[Mapping[str, Any], ...] = ()
    isolated_packages: tuple[str, ...] = ()
    fallback_to_base: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "snapshot": deepcopy(dict(self.snapshot)) if self.snapshot is not None else None,
            "blockers": list(self.blockers),
            "diagnostics": deepcopy([dict(item) for item in self.diagnostics]),
            "conflicts": deepcopy([dict(item) for item in self.conflicts]),
            "order": deepcopy(dict(self.order)),
            "excluded_optional_patches": deepcopy([dict(item) for item in self.excluded_optional_patches]),
            "isolated_packages": list(self.isolated_packages),
            "fallback_to_base": self.fallback_to_base,
        }


__all__ = [
    "CAPABILITY_NAME_RE", "CONTRIBUTION_ID_RE", "CompositionFailure", "CompositionManifestValidation",
    "CompositionPackage", "CompositionRequest", "CompositionResult", "CompositionStrategy",
    "CompositionTarget", "DefinitionPatch", "DefinitionSource", "PACKAGE_ID_RE", "PATCH_ID_RE",
    "ParsedCustomKind", "RuntimeTargetMetadata", "SHA256_RE", "SourceRecord",
    "SpecError", "format_patch_ref", "parse_definition_ref", "parse_patch_ref",
    "parse_target_spec", "ref_source", "resolve_target_declaration",
]

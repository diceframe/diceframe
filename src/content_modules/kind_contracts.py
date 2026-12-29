"""Neutral kind-contract registry for portable content records.

A :class:`KindContract` describes one content kind's authoring surface at the
top level: allowed keys, required keys, closed-value fields, the record id
field and the validator that decides acceptance.  Contracts are keyed by
``(owner_runtime, kind)`` so two rulesets may declare the same kind without
colliding; a registry instance only ever holds its own contracts.

This module is deliberately dependency-free: stdlib plus ``src.content_modules``
only.  Ruleset-specific descriptors live in the ruleset's own package and
register through the module-level registry; importing this module alone leaves
that registry empty.  The registry does not change any existing routing or
validation behaviour — ``refs.py`` remains the authority for content-kind
routing.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from src.content_modules.refs import (
    CONTENT_KIND_REGISTRY,
    PACK_KIND_OWNER_PREFIX,
    RESERVED_CUSTOM_KIND_NAMES,
    is_custom_kind_name,
)

SUPPORT_LEVELS = ("supported", "declared_only")
PATCH_OPERATION_NAMES = frozenset({
    "set", "unset", "append_unique", "remove_value", "replace_whole",
})
_FIELD_PATCH_OPERATIONS = frozenset({
    "set", "unset", "append_unique", "remove_value",
})


@dataclass(frozen=True, slots=True)
class CompositionPolicy:
    """Optional per-kind static Patch policy (L5b); None means not patchable."""

    patch_fields: tuple[str, ...] = ()
    patch_operations: tuple[str, ...] = ("set",)
    allow_tombstone: bool = False
    variant_builder: Callable[..., Any] | None = field(
        default=None, repr=False, compare=False,
    )
    variant_author_validator: Callable[..., dict[str, Any]] | None = field(
        default=None, repr=False, compare=False,
    )

    def __post_init__(self) -> None:
        _no_duplicates(self.patch_fields, "composition patch_fields")
        ops = _no_duplicates(self.patch_operations, "composition patch_operations")
        if not set(ops).issubset(PATCH_OPERATION_NAMES):
            raise ValueError("composition patch_operations contains unknown operation")
        if not self.patch_fields and set(ops) & _FIELD_PATCH_OPERATIONS:
            raise ValueError("composition field operations require non-empty patch_fields")
        if not isinstance(self.allow_tombstone, bool):
            raise ValueError("composition allow_tombstone must be a bool")
        if self.variant_builder is not None and not callable(self.variant_builder):
            raise ValueError("composition variant_builder must be callable")
        if self.variant_author_validator is not None and not callable(self.variant_author_validator):
            raise ValueError("composition variant_author_validator must be callable")


def _kind_allowed_for(owner_runtime: str, kind: str) -> bool:
    """Built-in owners stay inside ``CONTENT_KINDS``; ``pack:<id>`` owns custom kinds.

    A pack-scoped owner may only use author-defined kind names (never the
    built-in vocabulary or the reserved variant keys), so the built-in closed
    vocabulary is never relaxed.
    """

    if CONTENT_KIND_REGISTRY.supports(kind):
        return True
    if not isinstance(owner_runtime, str) or not owner_runtime.startswith(PACK_KIND_OWNER_PREFIX):
        return False
    if len(owner_runtime) <= len(PACK_KIND_OWNER_PREFIX):
        return False
    return is_custom_kind_name(kind) and kind not in RESERVED_CUSTOM_KIND_NAMES


def _no_duplicates(values: Iterable[str], label: str) -> tuple[str, ...]:
    items = tuple(values)
    if any(not isinstance(item, str) for item in items):
        raise ValueError(f"{label} must contain strings")
    if len(set(items)) != len(items):
        raise ValueError(f"{label} contains duplicates")
    return items


@dataclass(frozen=True, slots=True)
class VariantSchema:
    """Declarative top-level shape of a ``base``/``overrides`` variant record.

    Plain records follow ``KindContract.required_keys`` / ``enums``; variant
    records may be minimal (usually only the record id and ``base``), so they
    have their own allowed/required key sets and the flat ``override_keys``
    whitelist.  Keeping this explicit stops a schema description from claiming
    that variants must be complete stat blocks.
    """

    base_key: str = "base"
    overrides_key: str = "overrides"
    allowed_keys: tuple[str, ...] = ()
    required_keys: tuple[str, ...] = ()
    override_keys: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.base_key, str) or not self.base_key:
            raise ValueError("variant schema base_key must be a non-empty string")
        if not isinstance(self.overrides_key, str) or not self.overrides_key:
            raise ValueError("variant schema overrides_key must be a non-empty string")
        allowed = _no_duplicates(self.allowed_keys, "variant schema allowed_keys")
        required = _no_duplicates(self.required_keys, "variant schema required_keys")
        overrides = _no_duplicates(self.override_keys, "variant schema override_keys")
        if self.base_key not in allowed:
            raise ValueError("variant schema base_key must be in allowed_keys")
        if self.overrides_key not in allowed:
            raise ValueError("variant schema overrides_key must be in allowed_keys")
        if self.base_key not in required:
            raise ValueError("variant schema required_keys must include base_key")
        missing = tuple(key for key in required if key not in allowed)
        if missing:
            raise ValueError(
                "variant schema required_keys must be a subset of allowed_keys: "
                f"{missing[0]!r}"
            )
        if not overrides:
            raise ValueError("variant schema override_keys must not be empty")


def _validator_accepts_owner_source(validator: Callable[..., Any]) -> bool:
    try:
        parameter = inspect.signature(validator).parameters.get("owner_source")
    except (TypeError, ValueError):
        return False
    if parameter is None:
        return False
    return parameter.kind in (
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
        inspect.Parameter.KEYWORD_ONLY,
    )


def _validate_contract(contract: KindContract) -> None:
    if not isinstance(contract.kind, str) or not contract.kind:
        raise ValueError("kind contract kind must be a non-empty string")
    if not isinstance(contract.owner_runtime, str) or not contract.owner_runtime:
        raise ValueError("kind contract owner_runtime must be a non-empty string")
    if not _kind_allowed_for(contract.owner_runtime, contract.kind):
        raise ValueError(
            "kind contract kind is not allowed for "
            f"{contract.owner_runtime!r}: {contract.kind!r}"
        )
    if (
        isinstance(contract.schema_version, bool)
        or not isinstance(contract.schema_version, int)
        or contract.schema_version < 1
    ):
        raise ValueError("kind contract schema_version must be a positive integer")
    if contract.support_level not in SUPPORT_LEVELS:
        raise ValueError(
            f"kind contract support_level is invalid: {contract.support_level!r}"
        )
    if not isinstance(contract.base_allowed, bool):
        raise ValueError("kind contract base_allowed must be a bool")
    keys = _no_duplicates(contract.keys, "kind contract keys")
    required = _no_duplicates(contract.required_keys, "kind contract required_keys")
    if contract.support_level == "declared_only":
        if contract.validator is not None:
            raise ValueError("declared_only kind contract must not have a validator")
        if keys or required or contract.enums:
            raise ValueError("declared_only kind contract must not declare keys or enums")
        if contract.record_id_field:
            raise ValueError("declared_only kind contract must not declare record_id_field")
        if contract.base_allowed:
            raise ValueError("declared_only kind contract may not allow base variants")
        if contract.composition is not None:
            raise ValueError("declared_only kind contract must not declare composition")
        if contract.variant is not None:
            raise ValueError("declared_only kind contract must not declare a variant schema")
        return
    if not callable(contract.validator):
        raise ValueError("supported kind contract requires a callable validator")
    if not isinstance(contract.record_id_field, str) or not contract.record_id_field:
        raise ValueError("supported kind contract requires a record_id_field")
    if contract.record_id_field not in keys:
        raise ValueError(
            f"kind contract record_id_field {contract.record_id_field!r} is not in keys"
        )
    missing = tuple(key for key in required if key not in keys)
    if missing:
        raise ValueError(
            f"kind contract required_keys must be a subset of keys: {missing[0]!r}"
        )
    enum_fields = _no_duplicates(
        (field for field, _ in contract.enums), "kind contract enum fields"
    )
    if len(enum_fields) != len(contract.enums):
        raise ValueError("kind contract lists one enum field twice")
    for field, values in contract.enums:
        if field not in keys:
            raise ValueError(f"kind contract enum field is not in keys: {field!r}")
        options = _no_duplicates(values, f"kind contract enum values for {field!r}")
        if not options:
            raise ValueError(f"kind contract enum values for {field!r} must not be empty")
    if contract.base_allowed and contract.variant is None:
        raise ValueError("kind contract base_allowed requires a variant schema")
    if contract.variant is not None:
        if not isinstance(contract.variant, VariantSchema):
            raise ValueError("kind contract variant must be a VariantSchema")
        if not contract.base_allowed:
            raise ValueError("kind contract variant schema requires base_allowed")
        outside = tuple(
            key for key in contract.variant.allowed_keys if key not in keys
        )
        if outside:
            raise ValueError(
                "variant schema allowed_keys must be a subset of keys: "
                f"{outside[0]!r}"
            )
        outside_overrides = tuple(
            key for key in contract.variant.override_keys if key not in keys
        )
        if outside_overrides:
            raise ValueError(
                "variant schema override_keys must be a subset of keys: "
                f"{outside_overrides[0]!r}"
            )
    if contract.composition is not None:
        policy = contract.composition
        if not isinstance(policy, CompositionPolicy):
            raise ValueError("kind contract composition must be a CompositionPolicy")
        protected = {contract.record_id_field, "base", "overrides"}
        outside_patch = tuple(
            key for key in policy.patch_fields if key not in keys or key in protected
        )
        if outside_patch:
            raise ValueError(
                "composition patch_fields must be patchable contract keys: "
                f"{outside_patch[0]!r}"
            )
        if not policy.patch_fields and set(policy.patch_operations) & _FIELD_PATCH_OPERATIONS:
            raise ValueError("composition field operations require non-empty patch_fields")
    outside_ref_fields = tuple(key for key in contract.ref_fields if key not in keys)
    if len(set(contract.ref_fields)) != len(contract.ref_fields) or outside_ref_fields:
        raise ValueError("kind contract ref_fields must be unique contract keys")


@dataclass(frozen=True, slots=True)
class KindContract:
    """Declarative top-level shape of one content kind for one runtime.

    ``keys`` is the union of plain-record and variant author keys;
    ``required_keys`` / ``enums`` describe plain records, while ``variant``
    (when ``base_allowed``) describes the alternate minimal variant shape.
    """

    kind: str
    owner_runtime: str
    schema_version: int = 1
    support_level: str = "supported"
    record_id_field: str = ""
    keys: tuple[str, ...] = ()
    required_keys: tuple[str, ...] = ()
    enums: tuple[tuple[str, tuple[str, ...]], ...] = ()
    base_allowed: bool = False
    variant: VariantSchema | None = None
    validator: Callable[..., dict[str, Any]] | None = None
    composition: CompositionPolicy | None = None
    ref_fields: tuple[str, ...] = ()
    accepts_owner_source: bool = field(init=False, repr=False, compare=False, default=False)

    def __post_init__(self) -> None:
        _validate_contract(self)
        object.__setattr__(self, "ref_fields", tuple(sorted(self.ref_fields)))
        object.__setattr__(
            self,
            "accepts_owner_source",
            callable(self.validator)
            and _validator_accepts_owner_source(self.validator),
        )

    def validate(self, record: Any, *, owner_source: str = "") -> dict[str, Any]:
        """Run the contract validator, passing ``owner_source`` when supported.

        Validators keep their existing signatures: source-aware validators
        (stat-block contracts) receive ``owner_source`` so explicit own-source
        variant bases validate correctly; legacy one-argument validators are
        called unchanged.
        """

        if self.support_level == "declared_only" or self.validator is None:
            raise ValueError(
                f"kind contract {self.owner_runtime}:{self.kind} has no validator"
            )
        if self.accepts_owner_source:
            return self.validator(record, owner_source=owner_source)
        return self.validator(record)


class KindContractRegistry:
    """Per-registry collection of kind contracts keyed by ``(owner_runtime, kind)``."""

    def __init__(self) -> None:
        self._contracts: dict[tuple[str, str], KindContract] = {}

    def register(self, contract: KindContract) -> KindContract:
        if not isinstance(contract, KindContract):
            raise ValueError("kind contract must be a KindContract")
        if not _kind_allowed_for(contract.owner_runtime, contract.kind):
            raise ValueError(
                "kind contract kind is not allowed for "
                f"{contract.owner_runtime!r}: {contract.kind!r}"
            )
        key = (contract.owner_runtime, contract.kind)
        if key in self._contracts:
            raise ValueError(
                "kind contract already registered: "
                f"{contract.owner_runtime}:{contract.kind}"
            )
        self._contracts[key] = contract
        return contract

    def lookup(self, kind: str, *, owner_runtime: str) -> KindContract:
        try:
            return self._contracts[(owner_runtime, kind)]
        except KeyError:
            raise KeyError(
                f"kind contract is not registered: {owner_runtime}:{kind}"
            ) from None

    def contracts(self, owner_runtime: str | None = None) -> tuple[KindContract, ...]:
        selected = [
            contract
            for (runtime, _kind), contract in self._contracts.items()
            if owner_runtime is None or runtime == owner_runtime
        ]
        return tuple(sorted(selected, key=lambda contract: (contract.owner_runtime, contract.kind)))


DEFAULT_REGISTRY = KindContractRegistry()


def register_kind_contract(contract: KindContract) -> KindContract:
    return DEFAULT_REGISTRY.register(contract)


def kind_contract(kind: str, owner_runtime: str) -> KindContract:
    return DEFAULT_REGISTRY.lookup(kind, owner_runtime=owner_runtime)


def registered_kind_contracts(owner_runtime: str | None = None) -> tuple[KindContract, ...]:
    return DEFAULT_REGISTRY.contracts(owner_runtime)


__all__ = [
    "CompositionPolicy",
    "DEFAULT_REGISTRY",
    "PATCH_OPERATION_NAMES",
    "SUPPORT_LEVELS",
    "KindContract",
    "KindContractRegistry",
    "VariantSchema",
    "kind_contract",
    "register_kind_contract",
    "registered_kind_contracts",
]

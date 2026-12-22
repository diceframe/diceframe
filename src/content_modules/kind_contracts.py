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

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from src.content_modules.refs import CONTENT_KIND_REGISTRY

SUPPORT_LEVELS = ("supported", "declared_only")


def _no_duplicates(values: Iterable[str], label: str) -> tuple[str, ...]:
    items = tuple(values)
    if any(not isinstance(item, str) for item in items):
        raise ValueError(f"{label} must contain strings")
    if len(set(items)) != len(items):
        raise ValueError(f"{label} contains duplicates")
    return items


def _validate_contract(contract: KindContract) -> None:
    if not isinstance(contract.kind, str) or not contract.kind:
        raise ValueError("kind contract kind must be a non-empty string")
    if not CONTENT_KIND_REGISTRY.supports(contract.kind):
        raise ValueError(
            f"kind contract kind is not in CONTENT_KINDS: {contract.kind!r}"
        )
    if not isinstance(contract.owner_runtime, str) or not contract.owner_runtime:
        raise ValueError("kind contract owner_runtime must be a non-empty string")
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


@dataclass(frozen=True, slots=True)
class KindContract:
    """Declarative top-level shape of one content kind for one runtime."""

    kind: str
    owner_runtime: str
    schema_version: int = 1
    support_level: str = "supported"
    record_id_field: str = ""
    keys: tuple[str, ...] = ()
    required_keys: tuple[str, ...] = ()
    enums: tuple[tuple[str, tuple[str, ...]], ...] = ()
    base_allowed: bool = False
    validator: Callable[[Any], dict[str, Any]] | None = None

    def __post_init__(self) -> None:
        _validate_contract(self)


class KindContractRegistry:
    """Per-registry collection of kind contracts keyed by ``(owner_runtime, kind)``."""

    def __init__(self) -> None:
        self._contracts: dict[tuple[str, str], KindContract] = {}

    def register(self, contract: KindContract) -> KindContract:
        if not isinstance(contract, KindContract):
            raise ValueError("kind contract must be a KindContract")
        if not CONTENT_KIND_REGISTRY.supports(contract.kind):
            raise ValueError(
                f"kind contract kind is not in CONTENT_KINDS: {contract.kind!r}"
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


def kind_contract(kind: str, owner_runtime: str = "core:dnd2024") -> KindContract:
    return DEFAULT_REGISTRY.lookup(kind, owner_runtime=owner_runtime)


def registered_kind_contracts(owner_runtime: str | None = None) -> tuple[KindContract, ...]:
    return DEFAULT_REGISTRY.contracts(owner_runtime)


__all__ = [
    "DEFAULT_REGISTRY",
    "SUPPORT_LEVELS",
    "KindContract",
    "KindContractRegistry",
    "kind_contract",
    "register_kind_contract",
    "registered_kind_contracts",
]

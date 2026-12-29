"""Export registered kind contracts as machine-readable top-level shapes.

The committed artifacts under ``docs/rulesets/dnd2024/content_pack/schema/``
are generated from the neutral kind-contract registry: an ``index.json``
summarising every registered kind plus one ``<kind>.schema.json`` per
``supported`` kind.  They describe the **top-level shape only** (allowed keys,
required keys, closed-value enums and, for variant kinds, the minimal
``base``/``overrides`` branch); nested mechanics stay with the runtime
validators and the conformance fixtures.

This module is deliberately dependency-free: stdlib plus
``src.content_modules`` only.  It never imports a ruleset or the webui.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from src.content_modules.kind_contracts import KindContract, registered_kind_contracts

SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"
CONTRACT_SCOPE = "ruleset_catalog"
SCHEMA_SCOPE = "top-level-keys-only"
GENERATED_BY = "scripts/content_contract.py describe-schema --write"
INDEX_FILENAME = "index.json"

_TOP_LEVEL_NOTE = (
    "Top-level shape only: fields mapped to {} accept any value here; nested "
    "mechanics are validated by the runtime validator, see conformance fixtures."
)
_VARIANT_NOTE = (
    " Records carrying base/overrides follow the variant branch: a minimal "
    "identity record whose overrides are a flat whitelist of stat-block keys."
)


def canonical_json(payload: Any) -> str:
    """Serialize an export payload exactly as committed files are stored."""

    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def schema_filename(kind: str) -> str:
    return f"{kind}.schema.json"


def _runtime_label(contract: KindContract) -> str:
    return contract.owner_runtime.split(":", 1)[-1]


def _validator_name(contract: KindContract) -> str:
    validator = contract.validator
    if validator is None:
        raise ValueError(
            "supported kind contract requires a validator: "
            f"{contract.owner_runtime}:{contract.kind}"
        )
    return f"{validator.__module__}.{validator.__qualname__}"


def _property_shape(contract: KindContract, key: str) -> dict[str, Any]:
    for field, values in contract.enums:
        if field == key:
            return {"enum": sorted(values)}
    return {}


def _plain_branch(contract: KindContract) -> dict[str, Any]:
    branch: dict[str, Any] = {"required": sorted(contract.required_keys)}
    if contract.variant is not None:
        # A record carrying either author key is routed to the variant shape by
        # the validator, so the plain branch must not claim it.
        author_keys = sorted({contract.variant.base_key, contract.variant.overrides_key})
        branch["not"] = {"anyOf": [{"required": [key]} for key in author_keys]}
    return branch


def _variant_branch(contract: KindContract) -> dict[str, Any]:
    variant = contract.variant
    if variant is None:
        raise ValueError(f"kind contract has no variant schema: {contract.kind!r}")
    return {
        "required": sorted(variant.required_keys),
        "properties": {key: {} for key in sorted(variant.allowed_keys)},
        "additionalProperties": False,
    }


def kind_json_schema(contract: KindContract) -> dict[str, Any]:
    """Build the top-level shape JSON Schema document for one supported kind."""

    if contract.support_level != "supported" or contract.validator is None:
        raise ValueError(
            "declared_only kind contract has no schema: "
            f"{contract.owner_runtime}:{contract.kind}"
        )
    runtime_label = _runtime_label(contract)
    note = _TOP_LEVEL_NOTE + (_VARIANT_NOTE if contract.variant is not None else "")
    payload: dict[str, Any] = {
        "$schema": SCHEMA_DIALECT,
        "$id": (
            f"diceframe:content-pack:{runtime_label}:{contract.kind}"
            f":v{contract.schema_version}"
        ),
        "title": (
            f"DiceFrame content-pack {runtime_label} {contract.kind} top-level "
            "shape (not full record validation)"
        ),
        "type": "object",
        "properties": {
            key: _property_shape(contract, key) for key in contract.keys
        },
        "additionalProperties": False,
        "x-diceframe-owner-runtime": contract.owner_runtime,
        "x-diceframe-scope": SCHEMA_SCOPE,
        "x-diceframe-record-id-field": contract.record_id_field,
        "x-diceframe-validator": _validator_name(contract),
        "x-diceframe-note": note,
    }
    if contract.variant is None:
        payload["required"] = sorted(contract.required_keys)
    else:
        payload["anyOf"] = [_plain_branch(contract), _variant_branch(contract)]
    return payload


def _variant_entry(contract: KindContract) -> dict[str, Any] | None:
    variant = contract.variant
    if variant is None:
        return None
    return {
        "base_key": variant.base_key,
        "overrides_key": variant.overrides_key,
        "allowed_keys": sorted(variant.allowed_keys),
        "required_keys": sorted(variant.required_keys),
        "override_keys": sorted(variant.override_keys),
    }


def _kind_entry(contract: KindContract) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "schema_version": contract.schema_version,
        "kind_namespace": f"{contract.owner_runtime}:{contract.kind}",
        "owner_runtime": contract.owner_runtime,
        "support_level": contract.support_level,
        "record_id_field": contract.record_id_field,
        "required_keys": sorted(contract.required_keys),
        "keys": sorted(contract.keys),
        "enums": {field: sorted(values) for field, values in contract.enums},
        "base_allowed": contract.base_allowed,
        "validator": None,
        "schema": None,
        "variant": None,
        "composition": None,
    }
    if contract.composition is not None:
        entry["composition"] = {
            "patch_fields": sorted(contract.composition.patch_fields),
            "patch_operations": sorted(contract.composition.patch_operations),
            "allow_tombstone": contract.composition.allow_tombstone,
        }
    if contract.support_level == "supported":
        entry["validator"] = _validator_name(contract)
        entry["schema"] = schema_filename(contract.kind)
        entry["variant"] = _variant_entry(contract)
    return entry


def contract_index(
    owner_runtime: str,
    *,
    diagnostics: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Build the ``index.json`` payload for one owner runtime's contracts."""

    contracts = registered_kind_contracts(owner_runtime=owner_runtime)
    if not contracts:
        raise ValueError(
            f"no kind contracts registered for owner runtime: {owner_runtime!r}"
        )
    return {
        "schema_version": 1,
        "contract_scope": CONTRACT_SCOPE,
        "runtime_id": owner_runtime,
        "generated_by": GENERATED_BY,
        "kinds": {
            contract.kind: _kind_entry(contract)
            for contract in sorted(contracts, key=lambda item: item.kind)
        },
        "diagnostics": {
            str(code): str((diagnostics or {})[code]) for code in sorted(diagnostics or {})
        },
    }


def export_documents(
    owner_runtime: str,
    *,
    diagnostics: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Return every committed file name mapped to its payload."""

    documents: dict[str, Any] = {
        INDEX_FILENAME: contract_index(owner_runtime, diagnostics=diagnostics),
    }
    for contract in registered_kind_contracts(owner_runtime=owner_runtime):
        if contract.support_level == "supported":
            documents[schema_filename(contract.kind)] = kind_json_schema(contract)
    return documents


__all__ = [
    "CONTRACT_SCOPE",
    "GENERATED_BY",
    "INDEX_FILENAME",
    "SCHEMA_DIALECT",
    "SCHEMA_SCOPE",
    "canonical_json",
    "contract_index",
    "export_documents",
    "kind_json_schema",
    "schema_filename",
]

"""Version marker and strict parsing for the ruleset runtime contract.

This module is deliberately dependency-free (stdlib only): ``src.plugin_host``
validates ``ruleset_runtime`` manifests before the ruleset package is imported,
so importing ``src.rulesets`` here would pull first-party runtimes into the
plugin host import path.

The contract version is independent from:

- ``runtime_version`` — the ruleset package's own release/feature version;
- ``state_schema_version`` — the shape of persisted ruleset state;
- ``content_version`` — the rules content release.

It identifies the host/runtime contract surface (DTOs, operation semantics and
behavioural invariants).  A package may declare it in its manifest; a save
records the version it was bound under.  Declaring or loading a version newer
than ``RULESET_CONTRACT_VERSION`` fails closed.
"""

from __future__ import annotations

from typing import Any

# Highest contract version this host implements.
RULESET_CONTRACT_VERSION = 1
# Version assumed for packages/saves that predate the field.
BASELINE_RULESET_CONTRACT_VERSION = 1


def parse_contract_version(
    value: Any,
    *,
    default: int = BASELINE_RULESET_CONTRACT_VERSION,
) -> int:
    """Return a positive integer contract version.

    ``None`` (missing field) maps to ``default`` so legacy packages and saves
    keep their historical meaning.  Anything else must be a positive ``int``;
    booleans and strings are rejected instead of being coerced.
    """

    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("ruleset contract version must be a positive integer")
    return value


def is_supported_contract_version(value: Any) -> bool:
    """Whether ``value`` (as parsed) is within the range this host supports."""

    try:
        version = parse_contract_version(value)
    except ValueError:
        return False
    return 1 <= version <= RULESET_CONTRACT_VERSION


def reject_unsupported_contract_version(value: Any) -> int:
    """Parse ``value`` and reject versions newer than this host supports."""

    version = parse_contract_version(value)
    if version > RULESET_CONTRACT_VERSION:
        raise ValueError(
            f"ruleset contract version {version} is newer than supported "
            f"{RULESET_CONTRACT_VERSION}"
        )
    return version


def runtime_contract_version(runtime: Any) -> int:
    """Contract version implemented by a runtime object (default baseline)."""

    declared = getattr(runtime, "contract_version", BASELINE_RULESET_CONTRACT_VERSION)
    return reject_unsupported_contract_version(declared)

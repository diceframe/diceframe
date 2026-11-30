"""Executable invariant guards enforcing that architecture and API audits pass cleanly.

Enforces:
1. ``scripts/audit_api_contracts.py`` has zero unclassified routes.
2. ``scripts/audit_architecture.py`` passes cleanly against domain owners and shrink-only baselines.
3. Baselines are shrink-only: new violations fail and stale entries fail.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import scripts.audit_api_contracts as audit_api_contracts
import scripts.audit_architecture as audit_architecture


def test_api_contracts_audit_has_zero_unclassified_routes() -> None:
    """Every WebUI route must be classified (ok, data, stream, binary, delegated)."""
    assert audit_api_contracts.main() == 0


def test_architecture_audit_passes_cleanly() -> None:
    """Dependency boundaries, domain owners, and turn facades must be intact."""
    assert audit_architecture.main() == 0


def test_architecture_audit_state_mutation_allowlist_matches_observed() -> None:
    """The state mutation allowlist must exactly match observed debt (shrink-only)."""
    observed: set[tuple[str, str]] = set()
    paths = sorted(audit_architecture.SRC.rglob("*.py"))
    for path in paths:
        if path in audit_architecture.ENGINE_INSTANCE_OWNERS:
            continue
        rel = path.relative_to(ROOT).as_posix()
        for raw_err in audit_architecture._state_mutation_errors(path):
            parts = raw_err.split(": ", 1)
            desc = parts[1] if len(parts) > 1 else raw_err
            observed.add((rel, desc))

    # All observed mutations outside engine owners must be explicitly allowlisted
    unallowlisted = observed - audit_architecture.STATE_MUTATION_ALLOWLIST
    assert not unallowlisted, f"New unallowlisted direct state mutations: {unallowlisted}"

    # No stale entries allowed (shrink-only ratchet)
    stale = audit_architecture.STATE_MUTATION_ALLOWLIST - observed
    assert not stale, f"Stale state mutation allowlist entries (shrink baseline!): {stale}"


def test_architecture_audit_service_allowlist_matches_observed() -> None:
    """The service dependency allowlist must exactly match observed debt (shrink-only)."""
    paths = sorted(audit_architecture.SRC.rglob("*.py"))
    path_by_module = {audit_architecture._module_name(path): path for path in paths}
    modules = set(path_by_module)
    graph = {
        module: audit_architecture._imports(path, module, modules)
        for module, path in path_by_module.items()
    }

    observed: set[tuple[str, str]] = set()
    for module, dependencies in graph.items():
        if module.startswith("src.webui.services.") and module != "src.webui.services._common":
            for dep in dependencies:
                if (
                    dep.startswith("src.webui.services.")
                    and dep != "src.webui.services._common"
                ):
                    if audit_architecture._is_same_domain_service(module, dep):
                        continue
                    observed.add((module, dep))

    unallowlisted = observed - audit_architecture.SERVICE_DEPENDENCY_ALLOWLIST
    assert not unallowlisted, f"New unallowlisted service dependencies: {unallowlisted}"

    stale = audit_architecture.SERVICE_DEPENDENCY_ALLOWLIST - observed
    assert not stale, f"Stale service dependency allowlist entries (shrink baseline!): {stale}"

"""Shared import-profile dispatch entry for the CLI and the in-product importer.

Both surfaces resolve a plan's ``runtime/profile`` identity through the same
neutral registry (``src.content_modules.import_profiles``) and then run the
owning adapter's pipeline instead of calling the legacy functions directly.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.content_modules.import_profiles import (
    ImportProfileAdapter,
    PlanIdentity,
    resolve_plan_adapter,
)
from tools.df_import.plan_schema import PlanError


def ensure_builtin_import_profiles() -> None:
    """Load the first-party composition root so built-in runtime packages register.

    Runtime packages register their import adapters on import (D&D 2024 does so
    in ``src.rulesets.dnd2024.__init__``); importing ``src.rulesets.builtin``
    keeps this bootstrap from naming any concrete ruleset.
    """

    import src.rulesets.builtin  # noqa: F401  side effect: adapter registration


def resolve_import_adapter(
    raw: Mapping[str, Any],
) -> tuple[PlanIdentity, ImportProfileAdapter]:
    """Resolve the adapter owning ``raw``'s identity; raises ImportProfileError."""

    ensure_builtin_import_profiles()
    return resolve_plan_adapter(raw)


def validated_plan(raw: Mapping[str, Any], adapter: ImportProfileAdapter) -> dict[str, Any]:
    """Validate through ``adapter``, raise PlanError on blockers, return normalized plan."""

    issues = adapter.validate_plan(raw)
    blockers = [item for item in issues if item.get("severity") == "blocker"]
    if blockers:
        first = blockers[0]
        raise PlanError(
            f"{len(blockers)} plan blocker(s); first: {first['path']}: {first['message']}"
        )
    return adapter.normalize_plan(raw)


__all__ = [
    "ensure_builtin_import_profiles",
    "resolve_import_adapter",
    "validated_plan",
]

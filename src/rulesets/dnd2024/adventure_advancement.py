"""D&D milestone-to-advancement binding owned by the core:dnd2024 runtime (T08).

The public adventure graph only lights milestones.  When a bound D&D bundle
declares an ``advancement_table`` entity, this module translates those neutral
milestone events into server-side level entitlements in ``advancement_access``.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

import src.rulesets.dnd2024.advancement_access as advancement_access


def advancement_bindings(bundle: Any) -> dict[str, int]:
    """Return ``milestone_id -> target_level`` from a validated D&D bundle."""

    entities = getattr(bundle, "entities", None)
    if not isinstance(entities, dict):
        return {}
    tables = entities.get("advancement_table")
    if not isinstance(tables, dict) or not tables:
        return {}
    bindings: dict[str, int] = {}
    for table in tables.values():
        if not isinstance(table, dict):
            continue
        for row in table.get("milestones") or []:
            if isinstance(row, dict) and row.get("milestone_id"):
                bindings[str(row["milestone_id"])] = int(row["target_level"])
    return bindings


def milestone_hook(runtime: Any, instance: Any) -> Callable[[dict[str, Any]], None]:
    """Build the transaction-bound listener for adventure milestone events."""

    locale = str(getattr(instance, "language", "") or "")

    def listener(event: dict[str, Any]) -> None:
        if not isinstance(event, dict):
            raise ValueError("adventure milestone hook event must be an object")
        kind = str(event.get("kind") or "")
        if kind not in ("run_initialized", "milestones_reached"):
            raise ValueError("unsupported adventure milestone hook event kind")
        bundle = runtime.load_adventure(instance, locale)
        if bundle is None:
            return
        bindings = advancement_bindings(bundle)
        if not bindings:
            return
        if kind == "run_initialized":
            # The module owns the advancement plan: AI free-grant tags are muted
            # while server entitlements and human GM control stay available.
            advancement_access.configure(instance, "milestone", "gm")
            return
        raw_ids = event.get("milestone_ids")
        if not isinstance(raw_ids, list) or any(not isinstance(mid, str) for mid in raw_ids):
            raise ValueError("adventure milestone_ids must be a list of strings")
        for milestone_id in dict.fromkeys(raw_ids):
            target_level = bindings.get(milestone_id)
            if target_level is None:
                continue
            for user_id in sorted(instance.players):
                advancement_access.grant_to_target(
                    instance, user_id, target_level,
                    source=f"adventure_milestone:{milestone_id}",
                )

    return listener

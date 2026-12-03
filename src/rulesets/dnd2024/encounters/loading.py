"""Where the budget table comes from, and what it refuses to come from.

The table is content so it can be attributed and versioned, but it is also the
safety net for a game with no human GM. A module shipping its own
``encounter_budget`` would be able to widen that net, so only the primary
content pack may declare one -- and exactly one.
"""

from __future__ import annotations

from typing import Any

from .budget import EncounterBudget, EncounterBudgetError


def load_budget(bundle: Any) -> EncounterBudget:
    """The one primary-pack budget entity of a loaded bundle."""

    entities = [
        entity for entity in bundle.list("encounter_budget")
        if isinstance(entity, dict)
    ]
    if not entities:
        raise EncounterBudgetError("bundle declares no encounter budget")
    primary = str(getattr(bundle.manifest, "primary_content_pack", "") or "")
    outsiders = [
        str(entity.get("id") or "?") for entity in entities
        if primary and str(entity.get("content_pack") or "") not in {"", primary}
    ]
    if outsiders:
        # 难度门槛是安全网：模块可以加怪物、加遭遇，不能改这张表。
        raise EncounterBudgetError(
            "encounter budget may only be declared by the primary content pack: "
            + ", ".join(sorted(outsiders))
        )
    if len(entities) != 1:
        raise EncounterBudgetError(
            "bundle must declare exactly one encounter budget, found "
            f"{len(entities)}"
        )
    return EncounterBudget.from_entity(entities[0])

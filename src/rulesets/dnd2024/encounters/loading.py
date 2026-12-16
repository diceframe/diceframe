"""Where the budget table comes from, and what it refuses to come from.

The table is content so it can be attributed and versioned, but it is also the
safety net for a game with no human GM. A module shipping its own
``encounter_budget`` would be able to widen that net, so only the primary
content pack may declare one -- and exactly one.
"""

from __future__ import annotations

from typing import Any

from .budget import EncounterBudget, EncounterBudgetError
from .composition import compose_journey_table
from .events import EVENT_TABLE_KIND, EncounterTable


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


def monster_records(bundle: Any) -> dict[str, dict[str, Any]]:
    """Every catalog creature by id, flattened across packs.

    Pricing needs one mapping, not the loader's per-pack payloads: a roster may
    name creatures from a module pack and from the primary pack in one fight.
    """

    records: dict[str, dict[str, Any]] = {}
    for payload in bundle.list("monster_catalog"):
        if not isinstance(payload, dict):
            continue
        for entry in payload.get("entries") or []:
            if isinstance(entry, dict) and entry.get("id"):
                records[str(entry["id"])] = entry
    return records


def load_event_table(bundle: Any, table_id: str) -> EncounterTable | None:
    """A pack's road-event table, or ``None`` when it ships none.

    Unlike an encounter table, this one is optional: a pack that only has
    monsters still travels, it just has quiet roads.  An absent table is a
    content choice; a table that is present and malformed raises, because that
    is a defect and silently dropping it would hide it for a whole campaign.
    """

    for entity in bundle.list(EVENT_TABLE_KIND):
        if not isinstance(entity, dict) or str(entity.get("id") or "") != table_id:
            continue
        table = EncounterTable.from_entity(entity)
        # 单层可以不满，但规则包要为空中的每一个地形都交出铺满 d100 的组合表。
        for environment in table.environments:
            compose_journey_table(environment=environment, builtin=table)
        return table
    return None

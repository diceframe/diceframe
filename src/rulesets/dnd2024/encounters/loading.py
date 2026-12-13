"""Where the budget table comes from, and what it refuses to come from.

The table is content so it can be attributed and versioned, but it is also the
safety net for a game with no human GM. A module shipping its own
``encounter_budget`` would be able to widen that net, so only the primary
content pack may declare one -- and exactly one.
"""

from __future__ import annotations

from typing import Any

from .budget import EncounterBudget, EncounterBudgetError
from .events import EVENT_TABLE_KIND, EventTable
from .tables import EncounterTable, EncounterTableError, creatures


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


def load_table(bundle: Any, table_id: str) -> EncounterTable:
    """Any content pack's encounter table, by id.

    Unlike the budget, tables are ordinary content: a module may ship its own,
    and two packs may each ship their own. There is no "primary only" rule here
    because a table cannot widen a safety net -- it only decides who shows up,
    and the budget still prices the result.
    """

    for entity in bundle.list("encounter_table"):
        if not isinstance(entity, dict) or str(entity.get("id") or "") != table_id:
            continue
        table = EncounterTable.from_entity(entity)
        # 表能写出的怪，目录里必须真的有。掷到一个不存在的名字是"这张表坏了"，
        # 该在装载口说清楚，而不是在某个叙事回合中间变成一个 KeyError。
        unknown = sorted(set(creatures(table)) - set(monster_records(bundle)))
        if unknown:
            raise EncounterTableError(
                f"encounter table {table_id!r} names creatures the catalog does "
                "not have: " + ", ".join(unknown)
            )
        return table
    raise EncounterTableError(f"bundle declares no encounter table {table_id!r}")


def load_event_table(bundle: Any, table_id: str) -> EventTable | None:
    """A pack's road-event table, or ``None`` when it ships none.

    Unlike an encounter table, this one is optional: a pack that only has
    monsters still travels, it just has quiet roads.  An absent table is a
    content choice; a table that is present and malformed raises, because that
    is a defect and silently dropping it would hide it for a whole campaign.
    """

    for entity in bundle.list(EVENT_TABLE_KIND):
        if not isinstance(entity, dict) or str(entity.get("id") or "") != table_id:
            continue
        return EventTable.from_entity(entity)
    return None

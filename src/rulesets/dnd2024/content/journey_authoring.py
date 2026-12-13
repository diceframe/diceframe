"""Does a map's ``journey`` block point at a table that can actually answer?

The map validator checks shape; the runtime selector checks the same question
at the table.  This module is the one in between: it answers, for an author or
an agent holding a module directory, "will this claim work?" -- and answers it
with a locator rather than a sentence, because the reader is often a model that
has to go and fix the file.

Two claims can be wrong, and they fail differently:

* the reference resolves to nothing (wrong id, wrong source, no pack) --
  ``journey_ref_unresolved``;
* the reference resolves, but the named landscape is not in that table --
  ``journey_environment_not_covered``.  This one is the quiet killer: the table
  loads, validation passes, and every quiet segment silently has no event
  because the table was never asked for a landscape it has.

Nothing here writes, and nothing here decides whether the *content* is good.
"""

from __future__ import annotations

from typing import Any, Mapping

from src.content_modules.refs import ContentRefError, parse_content_ref
from src.rulesets.dnd2024.content.catalog import DndContentCatalog
from src.rulesets.dnd2024.encounters.events import (
    EVENT_TABLE_KIND,
    EncounterTable,
    EventTableError,
)


def declared_journey(definition: Any) -> dict[str, Any]:
    """The ``journey`` block of a map definition, or ``{}`` when it has none."""

    if not isinstance(definition, Mapping):
        return {}
    raw = definition.get("journey")
    return dict(raw) if isinstance(raw, Mapping) else {}


def journey_issues(
    definition: Any,
    *,
    catalog: DndContentCatalog | None,
    default_source: str = "",
    path: str = "",
    builtin: EncounterTable | None = None,
) -> list[dict[str, Any]]:
    """Every way this map's journey claim can be wrong, as located issues."""

    journey = declared_journey(definition)
    if not journey:
        return []
    environment = str(journey.get("environment") or "").strip()
    raw_ref = journey.get("event_table_ref")
    if not raw_ref:
        # 只声明环境 = 明确选择内置表的环境；覆盖与否仍要查，否则这张图
        # 会安静地用上"默认环境"或干脆采样不到。
        if builtin is not None and environment and environment not in builtin.environments:
            return [_environment_issue(path, environment, "the built-in event table", "builtin")]
        return []
    if catalog is None:
        return [_issue(
            "journey_ref_unresolved", f"{path}:journey.event_table_ref",
            expected="a resolvable event_table reference",
            actual=str(raw_ref),
            fix=(
                f"declare ruleset_catalogs in plugin.json, or use a table from "
                f"{default_source}; a catalog that failed to load reads here as an "
                "unresolvable reference too"
            ),
        )]
    try:
        ref = parse_content_ref(raw_ref, default_source=default_source or "module:unknown")
    except ContentRefError as exc:
        return [_issue(
            "journey_ref_invalid", f"{path}:journey.event_table_ref",
            expected=f"{EVENT_TABLE_KIND}:<id> or a structured ref with that kind",
            actual=str(raw_ref), fix=str(exc),
        )]
    if ref.kind != EVENT_TABLE_KIND:
        return [_issue(
            "journey_ref_kind_invalid", f"{path}:journey.event_table_ref",
            expected=EVENT_TABLE_KIND, actual=ref.kind,
            fix="point at an event table; an encounter table answers a different question",
        )]
    record = catalog.resolve(ref)
    if record is None:
        return [_issue(
            "journey_ref_unresolved", f"{path}:journey.event_table_ref",
            expected=f"{EVENT_TABLE_KIND}:{ref.id} in {ref.source}",
            actual=f"{ref.source}|{ref.id}",
            fix="add the table to that source's catalog, or fix the reference",
        )]
    table = _table_of(ref.id, record)
    if table is None:
        return [_issue(
            "journey_table_invalid", f"{path}:journey.event_table_ref",
            expected="a table that passes the event table contract",
            actual=f"{ref.source}|{ref.id}",
            fix="run the module validator to see the row that is wrong",
        )]
    if environment and environment not in table.environments:
        return [_environment_issue(path, environment, f"{EVENT_TABLE_KIND}:{ref.id}", ref.source)]
    return []


def _table_of(record_id: str, record: Mapping[str, Any]) -> EncounterTable | None:
    payload = dict(record)
    payload["kind"] = EVENT_TABLE_KIND
    payload.setdefault("id", record_id)
    try:
        return EncounterTable.from_entity(payload)
    except EventTableError:
        return None


def _environment_issue(path: str, environment: str, table_ref: str, source: str) -> dict[str, Any]:
    return _issue(
        "journey_environment_not_covered", f"{path}:journey.environment",
        expected=f"an environment present in {table_ref} ({source})",
        actual=environment,
        fix="declare a covered environment, or add this landscape to that table",
    )


def _issue(code: str, path: str, *, expected: Any, actual: Any, fix: str) -> dict[str, Any]:
    return {
        "code": code,
        "path": path,
        "expected": str(expected),
        "actual": str(actual),
        "fix": fix,
        "message": f"{path}: {code} (expected {expected}, got {actual})",
    }


__all__ = ["declared_journey", "journey_issues"]

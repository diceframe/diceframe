"""Turn a rolled roster into the enemies a fight can actually start with.

The table says ``{"creature_id": "wolf", "count": 3}``; ``combat.start`` wants
three instances, each with its own id and each carrying the catalog's stat block.
This module is that translation, and it deliberately translates **nothing else**:

* no ``position`` -- the table says nothing about where they stand, and the map
  cannot say either (no cell is marked as cover or water). Leaving it out lets
  ``combat.start`` apply its own default, which is one rule and not two;
* no ``initiative_modifier`` -- S1 derives it from Dexterity in
  ``combat/statblock.py``; writing it here would be a second source;
* no prose -- ``title`` is the roster in words, ``premise`` is the author's
  sentence from the table. A scene description is narration's job, and narration
  is allowed to be wrong in ways a stat block is not.

The creatures themselves come from ``resolve_creature_refs``, the same function
``combat.start`` uses for presets. There is exactly one answer to "what is a
wolf", which is the whole point of S1.

What this module deliberately does **not** do is validate: ``combat.validation``
already imports this package, so importing it back would close the cycle the
architecture audit keeps in its allowlist. The proposal layer (which may import
``combat``) runs ``validate_enemy_profiles`` on the staged enemies before it
returns them -- same boundary, one layer up.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from .refs import EncounterRefError, resolve_creature_refs


class EncounterStagingError(ValueError):
    """The roster cannot be staged as a legal set of enemy instances."""


@dataclass(frozen=True)
class StagedEncounter:
    """A rolled roster as concrete enemies, plus the sentence it came from."""

    title: str
    premise: str
    enemies: tuple[dict[str, Any], ...]
    #: ``{"name", "cr", "count"}`` per roster line; what a card shows a GM.
    roster: tuple[dict[str, Any], ...] = field(default=())

    def as_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "premise": self.premise,
            "enemies": [deepcopy(enemy) for enemy in self.enemies],
            "roster": [dict(line) for line in self.roster],
        }


def stage_encounter(
    roster: Sequence[Mapping[str, Any]],
    catalog: Mapping[str, Mapping[str, Any]],
    *,
    premise: str = "",
) -> StagedEncounter:
    """Expand counts into instances. Validation belongs to the caller (see above)."""

    entries = _reference_entries(roster)
    if not entries:
        raise EncounterStagingError("an encounter needs at least one creature")
    try:
        enemies = resolve_creature_refs(catalog, entries, label="wilderness encounter")
    except EncounterRefError as exc:
        # 调用方只该认识一种失败：暂存失败。引用层的异常类型是实现细节。
        raise EncounterStagingError(str(exc)) from None
    summary = _summarise(enemies)
    return StagedEncounter(
        title=_title(summary),
        premise=str(premise or ""),
        enemies=tuple(enemies),
        roster=tuple(summary),
    )


def _reference_entries(
    roster: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """One reference per instance, with ids that do not collide.

    ``wolf-1`` / ``wolf-2`` rather than three entries named ``wolf``: the engine
    keys every actor by id, and the catalog's own id is not a battlefield id --
    ``profile_id`` is what keeps the two apart (S1).
    """

    entries: list[dict[str, Any]] = []
    used: set[str] = set()
    for index, item in enumerate(roster):
        if not isinstance(item, Mapping):
            raise EncounterStagingError("roster entry must be an object")
        creature_id = str(item.get("creature_id") or "").strip()
        if not creature_id:
            raise EncounterStagingError(
                f"roster entry #{index + 1} names no creature"
            )
        count = item.get("count", 1)
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise EncounterStagingError(
                f"roster entry {creature_id} has an invalid count: {count!r}"
            )
        for _ in range(count):
            entries.append({
                "id": _instance_id(creature_id, used),
                "creature": creature_id,
            })
    return entries


def _instance_id(creature_id: str, used: set[str]) -> str:
    suffix = 1
    while f"{creature_id}-{suffix}" in used:
        suffix += 1
    instance_id = f"{creature_id}-{suffix}"
    used.add(instance_id)
    return instance_id


def _summarise(enemies: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One line per creature, the way the roster read before it was expanded.

    Grouped by ``profile_id`` rather than by display name: two catalog entries may
    share a name one day, and merging them would report a roster nobody staged.
    """

    lines: dict[str, dict[str, Any]] = {}
    for enemy in enemies:
        key = str(enemy.get("profile_id") or enemy.get("id") or "")
        name = str(enemy.get("name") or key or "?")
        line = lines.setdefault(key, {"name": name, "cr": str(enemy.get("cr") or ""), "count": 0})
        line["count"] = int(line["count"]) + 1
    return list(lines.values())


def _title(summary: Sequence[Mapping[str, Any]]) -> str:
    return ", ".join(f"{int(line['count'])} × {line['name']}" for line in summary)


__all__ = [
    "EncounterStagingError",
    "StagedEncounter",
    "stage_encounter",
]

"""Name a creature instead of copying it.

A preset that inlines a stat block keeps a second copy of data the catalog
already owns, and the two drift. The bundled wolf preset carried no traits and
a bite with no rider, so the same wolf knocked a target prone in a wilderness
encounter and did not in the tutorial one -- the copy was not wrong when it was
written, it just stopped following the catalog the day the catalog gained the
rider.

A reference cannot drift. ``{"id": "wolf-1", "creature": "wolf"}`` resolves
against the ruleset's monster catalog at read time, so there is exactly one
answer to "what is a wolf".

The field is ``creature`` and not ``creature_ref`` because the bundle loader
claims every ``*_ref`` key for internal ``kind:id`` references; a bare catalog
id there would be rejected as a malformed reference.

Two shapes stay legal and do not mix: an inline stat block (module and v1
adventure data rely on it) and a reference. Mixing them in one preset is
refused rather than resolved by precedence -- a preset that wants some monsters
from the catalog and some from a module has a modelling problem, not a
resolution problem.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping, Sequence

#: Keys a reference entry may carry. Everything else is the catalog's business.
_ENTRY_KEYS = frozenset({
    "id", "creature", "position", "initiative_modifier", "overrides",
})


class EncounterRefError(ValueError):
    """A creature reference is malformed, unknown, or mixed with inline data."""


def uses_creature_refs(enemies: Sequence[Any]) -> bool:
    """Whether any entry names a creature instead of restating one."""

    return any(
        isinstance(entry, Mapping) and entry.get("creature")
        for entry in enemies
    )


def resolve_creature_refs(
    records: Mapping[str, Mapping[str, Any]],
    enemies: Sequence[Any],
    *,
    label: str = "",
) -> list[dict[str, Any]]:
    """Expand reference entries into combat enemy instances.

    Each entry becomes the catalog record plus the instance facts only an
    encounter can know: its ``id`` on the battlefield and where it stands.
    ``overrides`` may change a fact the creature already has (a preset that
    wants a weaker goblin writes ``{"hp": 6}``); it may not invent one, because
    a field the catalog does not have means the preset is describing a
    different creature, and that deserves a new catalog entry.
    """

    resolved: list[dict[str, Any]] = []
    for index, entry in enumerate(enemies):
        if not isinstance(entry, Mapping):
            raise EncounterRefError("encounter enemy entry must be an object")
        name = _entry_label(entry, index)
        if "ref" in entry:
            raise EncounterRefError(
                f"{_prefix(label)}encounter enemy {name} mixes ref and creature; "
                "one preset uses one kind of reference"
            )
        unknown = sorted(set(entry) - _ENTRY_KEYS)
        if unknown:
            raise EncounterRefError(
                f"{_prefix(label)}encounter enemy {name} has unknown field: "
                f"{unknown[0]!r}"
            )
        creature = str(entry.get("creature") or "")
        if not creature:
            raise EncounterRefError(
                f"{_prefix(label)}encounter enemy {name} names no creature"
            )
        record = records.get(creature)
        if record is None:
            # 引用指向目录里没有的怪：fail closed，绝不换一个顶上。
            raise EncounterRefError(
                f"{_prefix(label)}unknown creature: {creature!r}"
            )
        enemy = deepcopy(dict(record))
        enemy["id"] = str(entry.get("id") or creature)
        # 目录 id 与战场 id 不是一回事：``wolf-1`` 只在这场遭遇里成立，而
        # 本地化文案按目录 id 索引。两个都留下，名字才不会退回英文。
        enemy["profile_id"] = creature
        for key in ("position", "initiative_modifier"):
            if key in entry:
                enemy[key] = entry[key]
        for key, value in _overrides(entry, record, label).items():
            enemy[key] = value
        resolved.append(enemy)
    return resolved


def _overrides(
    entry: Mapping[str, Any], record: Mapping[str, Any], label: str,
) -> dict[str, Any]:
    raw = entry.get("overrides")
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise EncounterRefError(f"{_prefix(label)}overrides must be an object")
    overrides = dict(raw)
    if "id" in overrides:
        # 实例 id 属于遭遇，不属于 stat block：`id` 不是可覆盖的事实。
        raise EncounterRefError(f"{_prefix(label)}overrides may not set id")
    extra = sorted(set(overrides) - set(record))
    if extra:
        raise EncounterRefError(
            f"{_prefix(label)}overrides {extra[0]!r} is not a fact of this creature"
        )
    return overrides


def _entry_label(entry: Mapping[str, Any], index: int) -> str:
    name = str(entry.get("id") or entry.get("creature") or "")
    return name or f"#{index + 1}"


def _prefix(label: str) -> str:
    return f"{label}: " if label else ""


__all__ = ["EncounterRefError", "resolve_creature_refs", "uses_creature_refs"]

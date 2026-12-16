"""Compile the road table from layers: common -> biome -> module.

A random encounter table is not one file.  The ruleset ships a ``default``
environment every landscape can lean on (common), a set of landscape
environments written for one kind of ground (biome), and a module may add a
handful of its own rows for the landscape its maps declare (module).  One d100
has to answer with one row, so the layers are compiled into one table before a
die is rolled.

The rules of one layer and of the stack:

* one layer may leave d100 slots empty: it only owns the rows it wrote;
* two rows without ``when`` in one layer may not share a slot -- that is still
  an authoring error inside that source;
* a later layer replaces the slot a lower layer filled: its row wins for that
  number.  A ``when`` row from a later layer replaces only the condition it
  names and leaves the lower layer's unconditional row as that number's
  fallback;
* the compiled table must cover all of 1..100 for every tier, with an
  unconditional row behind every number.  A hole no layer fills is refused
  here, not rolled as silence.

The composed table is a plain :class:`EncounterTable` with one environment --
the one that was asked for -- and sliced rows, so sampling, ``row_for`` and the
preview all read the same compiled answer.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Mapping, Sequence

from .events import DEFAULT_ENVIRONMENT, EncounterRow, EncounterTable, EncounterTableError
from .tables import ROLL_MAX, ROLL_MIN, tiers_from_ids

#: Moments a ``when`` row can name, in the order they are tried.
_MOMENTS = (("day", False), ("night", True))


@dataclass(frozen=True)
class TableLayer:
    """One source of rows, and which of its environments is being read."""

    name: str
    table: EncounterTable
    environment: str


@dataclass(frozen=True)
class ComposedRow:
    """One final row: its d100 span, its id, and which layer supplied it."""

    tier: str
    low: int
    high: int
    id: str
    layer: str
    when: Mapping[str, str] = field(default_factory=dict)

    def record(self) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "tier": self.tier,
            "roll": [self.low, self.high],
            "id": self.id,
            "layer": self.layer,
        }
        if self.when:
            entry["when"] = dict(self.when)
        return entry


@dataclass(frozen=True)
class ComposedTable:
    """The compiled table plus the provenance a preview prints."""

    table: EncounterTable
    environment: str
    layers: tuple[str, ...]
    rows: tuple[ComposedRow, ...]

    def record(self) -> dict[str, Any]:
        return {
            "environment": self.environment,
            "layers": list(self.layers),
            "rows": [row.record() for row in self.rows],
        }


def compose_table(environment: str, layers: Sequence[TableLayer]) -> ComposedTable:
    """Compile the layers for one environment into a complete d100 table."""

    env = str(environment or "").strip()
    if not env:
        raise EncounterTableError("no environment to compose")
    active = [
        layer for layer in layers
        if layer.environment in layer.table.environments
    ]
    if not active:
        raise EncounterTableError(f"no layer covers environment: {env!r}")
    tiers = _tier_order(active)
    bands = _band_metadata(active)
    slots: dict[str, tuple[EncounterRow, ...]] = {}
    records: list[ComposedRow] = []
    for tier in tiers:
        rows, tier_records = _compose_tier(env, tier, active)
        slots[tier] = rows
        records.extend(tier_records)
    table = EncounterTable(environments={env: slots}, tiers=bands)
    return ComposedTable(
        table=table,
        environment=env,
        layers=tuple(layer.name for layer in active),
        rows=tuple(records),
    )


def compose_journey_table(
    *,
    environment: str,
    builtin: EncounterTable | None = None,
    module: EncounterTable | None = None,
) -> ComposedTable:
    """The whole stack for a map's landscape: common, biome, then module.

    The module layer is only added when its table actually writes for this
    environment; the caller has already refused a module that does not cover
    the map's claim.  A missing builtin simply leaves the module layer alone,
    which is how a standalone table is compiled and checked.
    """

    env = str(environment or "").strip()
    layers: list[TableLayer] = []
    if builtin is not None:
        has_default = DEFAULT_ENVIRONMENT in builtin.environments
        if env == DEFAULT_ENVIRONMENT:
            if has_default:
                layers.append(TableLayer("common", builtin, DEFAULT_ENVIRONMENT))
        else:
            if has_default:
                layers.append(TableLayer("common", builtin, DEFAULT_ENVIRONMENT))
            if env in builtin.environments:
                layers.append(TableLayer("biome", builtin, env))
    if module is not None and env in module.environments:
        layers.append(TableLayer("module", module, env))
    return compose_table(env, layers)


def builtin_environments(table: EncounterTable | None) -> tuple[str, ...]:
    """Environments the builtin stack can answer for.

    With a ``default`` environment the common layer answers any landscape; the
    ``default`` name itself is always an answer.  Without one only the table's
    own environments are claims it can meet.
    """

    if table is None:
        return ()
    if DEFAULT_ENVIRONMENT in table.environments:
        return tuple(dict.fromkeys((DEFAULT_ENVIRONMENT, *table.environments)))
    return tuple(table.environments)


def builtin_covers(table: EncounterTable | None, environment: str) -> bool:
    if table is None:
        return False
    if DEFAULT_ENVIRONMENT in table.environments:
        return True
    return str(environment or "") in table.environments


def _tier_order(active: Sequence[TableLayer]) -> tuple[str, ...]:
    names: list[str] = []
    for layer in active:
        for tier in layer.table.environments[layer.environment]:
            if tier not in names:
                names.append(tier)
    return tuple(names)


def _band_metadata(active: Sequence[TableLayer]) -> tuple[tuple[str, int, int], ...]:
    bands: dict[str, tuple[str, int, int]] = {}
    for layer in active:
        table = layer.table
        declared = list(table.tiers) or list(
            tiers_from_ids({layer.environment: table.environments[layer.environment]})
        )
        for tier_id, low, high in declared:
            known = bands.get(tier_id)
            if known is not None and known[1:] != (low, high):
                raise EncounterTableError(
                    f"tier {tier_id!r} has two level bands: "
                    f"{known[1]}-{known[2]} and {low}-{high}"
                )
            bands[tier_id] = (tier_id, low, high)
    return tuple(sorted(bands.values(), key=lambda band: (band[1], band[2], band[0])))


def _compose_tier(
    environment: str, tier: str, active: Sequence[TableLayer],
) -> tuple[tuple[EncounterRow, ...], list[ComposedRow]]:
    layer_rows: list[tuple[EncounterRow, ...]] = []
    for layer in active:
        slots = layer.table.environments[layer.environment]
        layer_rows.append(layer.table.rows(layer.environment, tier) if tier in slots else ())
    slices: list[_Slice] = []
    for roll in range(ROLL_MIN, ROLL_MAX + 1):
        fallback = _fallback_for(environment, tier, roll, layer_rows)
        overrides = _overrides_for(roll, layer_rows)
        signature = (
            fallback[0], fallback[1].id, fallback[1].sequence,
            tuple((moment, index, row.id, row.sequence) for moment, index, row in overrides),
        )
        if slices and slices[-1].signature == signature:
            slices[-1].high = roll
            continue
        slices.append(_Slice(roll, roll, signature, fallback, overrides))
    rows: list[EncounterRow] = []
    records: list[ComposedRow] = []
    sequence = 0
    for piece in slices:
        index, source = piece.fallback
        rows.append(replace(
            source, low=piece.low, high=piece.high, tiers=(tier,), sequence=sequence,
        ))
        records.append(ComposedRow(
            tier=tier, low=piece.low, high=piece.high, id=source.id,
            layer=active[index].name,
        ))
        sequence += 1
        for _moment, layer_index, override in piece.overrides:
            rows.append(replace(
                override, low=piece.low, high=piece.high, tiers=(tier,),
                when=dict(override.when), sequence=sequence,
            ))
            records.append(ComposedRow(
                tier=tier, low=piece.low, high=piece.high, id=override.id,
                layer=active[layer_index].name, when=dict(override.when),
            ))
            sequence += 1
    return tuple(rows), records


@dataclass
class _Slice:
    low: int
    high: int
    signature: tuple[Any, ...]
    fallback: tuple[int, EncounterRow]
    overrides: list[tuple[str, int, EncounterRow]]


def _fallback_for(
    environment: str, tier: str, roll: int,
    layer_rows: Sequence[Sequence[EncounterRow]],
) -> tuple[int, EncounterRow]:
    any_row = False
    for index in range(len(layer_rows) - 1, -1, -1):
        candidates = [row for row in layer_rows[index] if row.covers(roll)]
        if not candidates:
            continue
        any_row = True
        unconditional = [row for row in candidates if not row.when]
        if unconditional:
            return index, max(unconditional, key=lambda row: row.sequence)
    if not any_row:
        raise EncounterTableError(
            f"{environment}/{tier} leaves rolls uncovered, first: {roll}"
        )
    raise EncounterTableError(
        f"{environment}/{tier} leaves {roll} without a fallback row"
    )


def _overrides_for(
    roll: int, layer_rows: Sequence[Sequence[EncounterRow]],
) -> list[tuple[str, int, EncounterRow]]:
    overrides: list[tuple[str, int, EncounterRow]] = []
    for moment, night in _MOMENTS:
        for index in range(len(layer_rows) - 1, -1, -1):
            candidates = [
                row for row in layer_rows[index]
                if row.covers(roll) and row.matches(night)
            ]
            if not candidates:
                continue
            row = max(candidates, key=lambda item: item.sequence)
            if row.when:
                overrides.append((moment, index, row))
            break
    return overrides


__all__ = [
    "ComposedRow",
    "ComposedTable",
    "TableLayer",
    "builtin_covers",
    "builtin_environments",
    "compose_journey_table",
    "compose_table",
]

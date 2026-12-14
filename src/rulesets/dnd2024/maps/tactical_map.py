"""Wilderness tactical maps: the closed schema a map definition may declare.

A map ships as a pair of files: a background picture and a definition that
lists walls, difficult cells and spawn areas in **whole-cell** coordinates.
The definition deliberately carries no ``*_ref`` keys, so it can live inside a
ruleset bundle (the loader rejects reference-shaped dicts); turning it into a
``TacticalSceneDocument`` happens in the application layer, which is also where
every scene document is validated.  This module therefore owns exactly two
things: the load-time check, and the pure arithmetic that expands cell
coordinates into the pixel geometry the scene layer expects.

Why the cell/pixel split is not cosmetic: a wall written at ``[3, 0] -> [3, 6]``
means "the line between column 3 and 4, from row 0 to row 6".  Writing it in
pixels invites half-cell walls, and a wall in the middle of a cell is a token
standing inside a tree.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final
import zlib

from src.rulesets.bundle import LOCALE_FIELDS

from ..combat.primitives import SIZE_CODES
from ..combat.spatial import footprint_for_size

#: One cell is 80 px on the background picture.  Fixed rather than declared per
#: map: the whole set is produced against one canvas grid, and a per-map value
#: would only be honoured by some of the readers that convert it.
CELL_PIXELS: Final = 80
CELL_FEET: Final = 5
SIZE_CELLS: Final[dict[str, tuple[int, int]]] = {
    "standard": (24, 24),
    "wide": (30, 30),
}

#: Side length in cells for each creature size, derived from the combat
#: package rather than restated: the map places tokens and the board later
#: occupies them, and two tables would let a Large wolf sit in one cell.
SIZE_FOOTPRINT: Final[dict[str, int]] = {
    code: int(footprint_for_size(code)["w"]) for code in SIZE_CODES
}

_DEFINITION_FIELDS = frozenset({
    "schema_version", "kind", "id", "source_ref", "automation_level",
    "content_pack", "terrain", "name", "size", "cells", "background",
    "region", "walls", "difficult", "obscured", "water", "darkness", "spawns",
})
_CELL_FIELDS = frozenset({"width", "height", "pixels", "feet"})
_REGION_FIELDS = frozenset({"x", "y", "width", "height"})
_WALL_FIELDS = frozenset({"id", "from", "to", "move", "sight", "door"})
_SPAWN_FIELDS = frozenset({"party", "enemy"})
_WATER_FIELDS = frozenset({"cells", "depth"})
_DOORS = frozenset({"none", "door", "secret", "open"})
_OBSCURED_LEVELS = frozenset({"lightly", "heavily"})
_WATER_DEPTHS = frozenset({"shallow", "deep"})
_MIME_BY_SUFFIX: Final = {
    "webp": "image/webp",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
}


class TacticalMapDeclarationError(ValueError):
    """A map definition this ruleset cannot honour.

    ``code`` is the stable snake_case identifier; the message is for humans.
    Both are set here rather than at the call site so a test can assert the
    code without parsing prose.
    """

    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        super().__init__(f"{code}: {detail}")


def validate_tactical_maps(bundle: Any) -> None:
    """Reject map definitions this ruleset cannot honour, at load time.

    Runs next to the item, treasure and species checks in ``load_bundle``.  A
    map that fails here is not "a map that renders oddly": its walls would be
    missing, so a player could walk through a tree, or its spawns would not fit
    the party, and the encounter would refuse to start with no explanation at
    the table.
    """

    definitions = [row for row in bundle.list("tactical_map")]
    if not definitions:
        return
    terrains = _event_table_terrains(bundle)
    for raw in definitions:
        _validate_definition(raw, terrains)


def tactical_map_rows(bundle: Any, *, terrain: str = "") -> list[dict[str, Any]]:
    """Return the map definitions, optionally narrowed to one terrain.

    The bundle has already had its locale overlay applied, so ``name`` is the
    requested language.  Rows are copied by ``bundle.list``; callers must not
    assume the ordering carries meaning (variant choice is hashed by the
    caller, not positional).
    """

    rows = [row for row in bundle.list("tactical_map") if isinstance(row, Mapping)]
    if terrain:
        rows = [row for row in rows if str(row.get("terrain") or "") == terrain]
    return [dict(row) for row in rows]


def expand_scene_geometry(definition: Mapping[str, Any]) -> dict[str, Any]:
    """Expand a validated definition into pixel geometry for the scene layer.

    Pure arithmetic: no scene document is built here, because that document
    belongs to the application layer (``rulesets`` never imports the scene
    package).  ``difficult`` stays in cell coordinates on purpose -- the board
    carries cells, not pixels.

    ``obscured`` is grouped by level rather than kept as the definition's
    ``[x, y, level]`` triples, because every reader asks "what is this cell",
    never "which cell is this entry".  A cell named twice keeps the heavier
    level: a bush inside a fog bank is still the fog that decides what an
    observer can make out.

    ``water`` splits by depth, and the split is not cosmetic.  Shallow water is
    difficult ground to everyone, so it joins ``difficult`` here and the board
    never learns it was wet; deep water is cheap for a swimmer and expensive for
    everyone else, so it stays its own list and the *mover's* speed decides the
    price.  Folding deep water into ``difficult`` would charge the shark, and
    turning it into a wall would stop the shark -- both are the same mistake in
    opposite directions.
    """

    cells = definition["cells"]
    width = int(cells["width"])
    height = int(cells["height"])
    pixels = int(cells["pixels"])
    walls: list[dict[str, Any]] = []
    for wall in definition.get("walls") or []:
        start = wall["from"]
        end = wall["to"]
        walls.append({
            "id": str(wall["id"]),
            "x1": int(start[0]) * pixels,
            "y1": int(start[1]) * pixels,
            "x2": int(end[0]) * pixels,
            "y2": int(end[1]) * pixels,
            "move": bool(wall.get("move", True)),
            "sight": bool(wall.get("sight", True)),
            "door": str(wall.get("door", "none")),
        })
    difficult = [list(map(int, cell)) for cell in definition.get("difficult") or []]
    deep_water: list[list[int]] = []
    for water in definition.get("water") or []:
        wet = [list(map(int, cell)) for cell in water.get("cells") or []]
        depth = str(water.get("depth") or "")
        if depth == "shallow":
            difficult.extend(wet)
        elif depth == "deep":
            deep_water.extend(wet)
    spawns = definition.get("spawns") or {}
    return {
        "cells": {"width": width, "height": height, "pixels": pixels, "feet": int(cells["feet"])},
        "dimensions": {"width": width * pixels, "height": height * pixels},
        "walls": walls,
        "difficult": _unique_cells(difficult),
        "obscured": _obscured_by_level(definition.get("obscured")),
        "deep_water": _unique_cells(deep_water),
        "spawns": {
            "party": [list(map(int, cell)) for cell in spawns.get("party") or []],
            "enemy": [list(map(int, cell)) for cell in spawns.get("enemy") or []],
        },
    }


def _obscured_by_level(raw: Any) -> dict[str, list[list[int]]]:
    """Group the definition's ``[x, y, level]`` triples by level, heaviest wins.

    Empty levels are dropped rather than emitted as ``[]``: a level with no
    cells is not a claim that the map has none, it is the same absence as a map
    that never mentioned the level.  Ordering is by cell so two expansions of
    one definition produce byte-identical geometry.
    """

    chosen: dict[tuple[int, int], str] = {}
    for entry in raw or []:
        if not isinstance(entry, (list, tuple)) or len(entry) != 3:
            continue
        x, y, level = entry
        if str(level) not in _OBSCURED_LEVELS:
            continue
        cell = (int(x), int(y))
        if chosen.get(cell) == "heavily":
            continue
        chosen[cell] = str(level)
    grouped: dict[str, list[list[int]]] = {}
    for (x, y), level in sorted(chosen.items()):
        grouped.setdefault(level, []).append([x, y])
    return grouped


def choose_variant(
    definitions: Sequence[Mapping[str, Any]], occurrence_id: str,
) -> Mapping[str, Any] | None:
    """The definition one encounter uses, or ``None`` when the terrain has none.

    Hashed, not random: the same encounter must show the same picture after a
    reconnect, a reload or a replay.  ``zlib.crc32`` is stable across processes
    and ``PYTHONHASHSEED``, and ordering by ``id`` means a reshuffled bundle
    cannot change the choice.
    """

    rows = sorted(
        (row for row in definitions if isinstance(row, Mapping)),
        key=lambda row: str(row.get("id") or ""),
    )
    if not rows:
        return None
    if len(rows) == 1:
        return rows[0]
    digest = zlib.crc32(str(occurrence_id or "").encode("utf-8")) & 0xFFFFFFFF
    return rows[digest % len(rows)]


def wilderness_map_scene(
    definition: Mapping[str, Any], *, occurrence_id: str = "",
) -> dict[str, Any]:
    """Everything the application layer needs to build one encounter scene.

    Plain JSON-compatible data, because this crosses the runtime boundary: the
    ruleset owns what the terrain looks like and how big it is, and never sees
    the scene document that is built from it.  Walls keep their neutral
    vocabulary (``move``/``sight`` booleans, a door *kind*) and the far side
    turns those into Foundry's numeric enum.
    """

    geometry = expand_scene_geometry(definition)
    source_path = str(definition.get("background") or "")
    return {
        **geometry,
        "map_id": str(definition.get("id") or ""),
        "terrain": str(definition.get("terrain") or ""),
        "display_name": str(definition.get("name") or definition.get("id") or ""),
        "occurrence_id": str(occurrence_id or ""),
        # 这张图自带的底噪，纯视觉、且只在地图上停留：编译场景时不再读它
        # （见 ``compile_scene``，那里的 darkness 来自掷出来的夜色）。留着
        # 字段是为了 GM 手动调场景时有个起点，也为了导入的图带过来的值不
        # 至于被判成未知键；但它不是"这张图几点打"的答案——地图不知道几点。
        "darkness": float(definition.get("darkness") or 0.0),
        "background": {
            "source_path": source_path,
            "asset_id": _asset_id(source_path),
            "mime": _MIME_BY_SUFFIX.get(_suffix(source_path), "image/webp"),
        },
        "size_footprint": dict(SIZE_FOOTPRINT),
    }


def wilderness_geometry(
    bundle: Any, *, terrain: str, occurrence_id: str,
) -> dict[str, Any] | None:
    """Pick the variant this encounter rolls and expand it, in one call.

    Two of the three steps were already public (``tactical_map_rows`` and
    ``choose_variant``), but calling them in that order is not obvious and the
    order is the contract: rows first, then the hash, then expansion.  Callers
    outside the ruleset would otherwise each write the sequence, and one of
    them would eventually narrow by terrain *after* choosing.
    """

    definition = choose_variant(
        tactical_map_rows(bundle, terrain=terrain), occurrence_id,
    )
    if definition is None:
        return None
    return wilderness_map_scene(definition, occurrence_id=occurrence_id)


def _suffix(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _asset_id(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[0] if "." in name else name


def _unique_cells(cells: list[list[int]]) -> list[list[int]]:
    seen: set[tuple[int, int]] = set()
    unique: list[list[int]] = []
    for cell in cells:
        key = (cell[0], cell[1])
        if key in seen:
            continue
        seen.add(key)
        unique.append(cell)
    return unique


def _event_table_terrains(bundle: Any) -> set[str]:
    """Every environment name any bundled encounter table offers.

    Terrain is not a free-text label: it is the key the encounter tables are
    indexed by, so a map naming a terrain nobody rolls on could never be
    selected.  That is a content mistake worth failing at load.
    """

    terrains: set[str] = set()
    for table in bundle.list("event_table"):
        environments = table.get("environments") if isinstance(table, Mapping) else None
        if isinstance(environments, Mapping):
            terrains.update(str(key) for key in environments)
    return terrains


def _validate_definition(raw: Any, terrains: set[str]) -> None:
    if not isinstance(raw, Mapping):
        raise TacticalMapDeclarationError(
            "tactical_map_not_object", "map definition must be an object",
        )
    map_id = str(raw.get("id") or "<unknown>")
    if str(raw.get("kind") or "") != "tactical_map":
        raise TacticalMapDeclarationError(
            "tactical_map_kind_mismatch", f"map {map_id} must declare kind 'tactical_map'",
        )
    unknown = sorted(set(raw) - _DEFINITION_FIELDS - LOCALE_FIELDS)
    if unknown:
        raise TacticalMapDeclarationError(
            "tactical_map_unknown_field", f"map {map_id} has unknown field: {unknown[0]!r}",
        )
    terrain = str(raw.get("terrain") or "")
    if not terrain:
        raise TacticalMapDeclarationError(
            "tactical_map_terrain_missing", f"map {map_id} declares no terrain",
        )
    if terrain not in terrains:
        offered = ", ".join(sorted(terrains)) or "none (no event_table declares environments)"
        raise TacticalMapDeclarationError(
            "tactical_map_terrain_unknown",
            f"map {map_id} uses terrain {terrain!r}; available: {offered}",
        )
    cells = raw.get("cells")
    if not isinstance(cells, Mapping):
        raise TacticalMapDeclarationError(
            "tactical_map_cells_invalid", f"map {map_id} cells must be an object",
        )
    unknown_cells = sorted(set(cells) - _CELL_FIELDS)
    if unknown_cells:
        raise TacticalMapDeclarationError(
            "tactical_map_unknown_field",
            f"map {map_id} cells has unknown field: {unknown_cells[0]!r}",
        )
    width = _whole(cells.get("width"), "tactical_map_cells_invalid", f"map {map_id} cells.width")
    height = _whole(cells.get("height"), "tactical_map_cells_invalid", f"map {map_id} cells.height")
    pixels = _whole(cells.get("pixels"), "tactical_map_cells_invalid", f"map {map_id} cells.pixels")
    feet = _whole(cells.get("feet"), "tactical_map_cells_invalid", f"map {map_id} cells.feet")
    if pixels != CELL_PIXELS:
        raise TacticalMapDeclarationError(
            "tactical_map_cells_invalid",
            f"map {map_id} must use {CELL_PIXELS} px per cell, got {pixels}",
        )
    if feet != CELL_FEET:
        raise TacticalMapDeclarationError(
            "tactical_map_cells_invalid",
            f"map {map_id} must use {CELL_FEET} ft per cell, got {feet}",
        )
    size = str(raw.get("size") or "")
    if size not in SIZE_CELLS:
        raise TacticalMapDeclarationError(
            "tactical_map_size_mismatch",
            f"map {map_id} size must be one of {sorted(SIZE_CELLS)}, got {size!r}",
        )
    expected = SIZE_CELLS[size]
    if (width, height) != expected:
        raise TacticalMapDeclarationError(
            "tactical_map_size_mismatch",
            f"map {map_id} size {size} requires {expected[0]}x{expected[1]} cells, "
            f"got {width}x{height}",
        )
    background = str(raw.get("background") or "")
    if not background.startswith("/"):
        raise TacticalMapDeclarationError(
            "tactical_map_asset_missing",
            f"map {map_id} background must be an absolute asset path, got {background!r}",
        )
    _validate_region(raw.get("region"), map_id, width, height)
    _validate_walls(raw.get("walls"), map_id, width, height)
    _cell_list(raw.get("difficult"), width, height, "tactical_map_cell_out_of_bounds", map_id, "difficult")
    for cell in raw.get("obscured") or []:
        point = _cell(cell, width, height, "tactical_map_cell_out_of_bounds", map_id, "obscured")
        level = str(cell[2]) if isinstance(cell, (list, tuple)) and len(cell) == 3 else ""
        if level not in _OBSCURED_LEVELS:
            raise TacticalMapDeclarationError(
                "tactical_map_obscurement_invalid",
                f"map {map_id} obscured cell {point} needs a level from {sorted(_OBSCURED_LEVELS)}",
            )
    for water in raw.get("water") or []:
        if not isinstance(water, Mapping):
            raise TacticalMapDeclarationError(
                "tactical_map_water_invalid", f"map {map_id} water entry must be an object",
            )
        unknown_water = sorted(set(water) - _WATER_FIELDS)
        if unknown_water:
            raise TacticalMapDeclarationError(
                "tactical_map_water_invalid",
                f"map {map_id} water has unknown field: {unknown_water[0]!r}",
            )
        if str(water.get("depth") or "") not in _WATER_DEPTHS:
            raise TacticalMapDeclarationError(
                "tactical_map_water_invalid",
                f"map {map_id} water depth must be one of {sorted(_WATER_DEPTHS)}",
            )
        _cell_list(water.get("cells"), width, height, "tactical_map_cell_out_of_bounds", map_id, "water.cells")
    _validate_spawns(raw.get("spawns"), map_id, width, height)
    darkness = raw.get("darkness", 0.0)
    if isinstance(darkness, bool) or not isinstance(darkness, (int, float)):
        raise TacticalMapDeclarationError(
            "tactical_map_darkness_invalid", f"map {map_id} darkness must be a number",
        )
    if not 0.0 <= float(darkness) <= 1.0:
        raise TacticalMapDeclarationError(
            "tactical_map_darkness_invalid", f"map {map_id} darkness must be within 0..1",
        )


def _validate_region(region: Any, map_id: str, width: int, height: int) -> None:
    """Only the whole picture is addressable until the renderer can crop.

    The field exists now so that a later version can point several maps at one
    big picture without a schema change.  Accepting a partial region today
    would be worse than rejecting it: ``BoardBackground`` draws the image across
    the whole board, so the definition would say "this corner" while the table
    saw the whole thing.
    """

    if region is None:
        return
    if not isinstance(region, Mapping):
        raise TacticalMapDeclarationError(
            "tactical_map_region_unsupported", f"map {map_id} region must be an object",
        )
    unknown = sorted(set(region) - _REGION_FIELDS)
    if unknown:
        raise TacticalMapDeclarationError(
            "tactical_map_region_unsupported",
            f"map {map_id} region has unknown field: {unknown[0]!r}",
        )
    try:
        box = tuple(_whole(region.get(key), "tactical_map_region_unsupported", f"map {map_id} region.{key}") for key in ("x", "y", "width", "height"))
    except TacticalMapDeclarationError:
        raise TacticalMapDeclarationError(
            "tactical_map_region_unsupported",
            f"map {map_id} region needs x, y, width and height",
        ) from None
    if box != (0, 0, width, height):
        raise TacticalMapDeclarationError(
            "tactical_map_region_unsupported",
            f"map {map_id} region must cover the whole picture "
            f"(0, 0, {width}, {height}), got {box}",
        )


def _validate_walls(walls: Any, map_id: str, width: int, height: int) -> None:
    if walls is None:
        return
    if not isinstance(walls, list):
        raise TacticalMapDeclarationError(
            "tactical_map_wall_invalid", f"map {map_id} walls must be a list",
        )
    seen: set[str] = set()
    for wall in walls:
        if not isinstance(wall, Mapping):
            raise TacticalMapDeclarationError(
                "tactical_map_wall_invalid", f"map {map_id} wall entry must be an object",
            )
        unknown = sorted(set(wall) - _WALL_FIELDS)
        if unknown:
            raise TacticalMapDeclarationError(
                "tactical_map_wall_invalid",
                f"map {map_id} wall has unknown field: {unknown[0]!r}",
            )
        wall_id = str(wall.get("id") or "")
        if not wall_id or wall_id in seen:
            raise TacticalMapDeclarationError(
                "tactical_map_wall_invalid",
                f"map {map_id} wall ids must be unique and non-empty: {wall_id!r}",
            )
        seen.add(wall_id)
        for flag in ("move", "sight"):
            if flag in wall and not isinstance(wall[flag], bool):
                raise TacticalMapDeclarationError(
                    "tactical_map_wall_invalid",
                    f"map {map_id} wall {wall_id} {flag} must be a boolean",
                )
        door = str(wall.get("door", "none"))
        if door not in _DOORS:
            raise TacticalMapDeclarationError(
                "tactical_map_wall_invalid",
                f"map {map_id} wall {wall_id} door must be one of {sorted(_DOORS)}",
            )
        start = _point(wall.get("from"), width, height, map_id, wall_id)
        end = _point(wall.get("to"), width, height, map_id, wall_id)
        if start == end:
            raise TacticalMapDeclarationError(
                "tactical_map_wall_invalid",
                f"map {map_id} wall {wall_id} has zero length",
            )


def _point(raw: Any, width: int, height: int, map_id: str, wall_id: str) -> tuple[int, int]:
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        raise TacticalMapDeclarationError(
            "tactical_map_wall_out_of_bounds",
            f"map {map_id} wall {wall_id} endpoint must be [x, y]",
        )
    x = _whole(raw[0], "tactical_map_wall_out_of_bounds", f"map {map_id} wall {wall_id} x")
    y = _whole(raw[1], "tactical_map_wall_out_of_bounds", f"map {map_id} wall {wall_id} y")
    if not (0 <= x <= width and 0 <= y <= height):
        raise TacticalMapDeclarationError(
            "tactical_map_wall_out_of_bounds",
            f"map {map_id} wall {wall_id} endpoint {x},{y} is outside "
            f"[0..{width}] x [0..{height}]",
        )
    return x, y


def _cell(
    raw: Any, width: int, height: int, code: str, map_id: str, where: str,
) -> tuple[int, int]:
    if not isinstance(raw, (list, tuple)) or not 2 <= len(raw) <= 3:
        raise TacticalMapDeclarationError(
            code, f"map {map_id} {where} entry must be [x, y] or [x, y, level]",
        )
    x = _whole(raw[0], code, f"map {map_id} {where} x")
    y = _whole(raw[1], code, f"map {map_id} {where} y")
    if not (0 <= x < width and 0 <= y < height):
        raise TacticalMapDeclarationError(
            code, f"map {map_id} {where} cell {x},{y} is outside 0..{width - 1} x 0..{height - 1}",
        )
    return x, y


def _cell_list(
    raw: Any, width: int, height: int, code: str, map_id: str, where: str,
) -> list[tuple[int, int]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise TacticalMapDeclarationError(code, f"map {map_id} {where} must be a list")
    return [_cell(cell, width, height, code, map_id, where) for cell in raw]


def _validate_spawns(spawns: Any, map_id: str, width: int, height: int) -> None:
    if not isinstance(spawns, Mapping):
        raise TacticalMapDeclarationError(
            "tactical_map_spawn_invalid", f"map {map_id} spawns must be an object",
        )
    unknown = sorted(set(spawns) - _SPAWN_FIELDS)
    if unknown:
        raise TacticalMapDeclarationError(
            "tactical_map_spawn_invalid",
            f"map {map_id} spawns has unknown field: {unknown[0]!r}",
        )
    groups: dict[str, list[tuple[int, int]]] = {}
    for side in sorted(_SPAWN_FIELDS):
        cells = _cell_list(
            spawns.get(side), width, height, "tactical_map_spawn_invalid", map_id, f"spawns.{side}",
        )
        if not cells:
            raise TacticalMapDeclarationError(
                "tactical_map_spawn_invalid", f"map {map_id} spawns.{side} is empty",
            )
        if len(set(cells)) != len(cells):
            raise TacticalMapDeclarationError(
                "tactical_map_spawn_invalid",
                f"map {map_id} spawns.{side} repeats a cell",
            )
        groups[side] = cells
    overlap = set(groups["party"]) & set(groups["enemy"])
    if overlap:
        first = sorted(overlap)[0]
        raise TacticalMapDeclarationError(
            "tactical_map_spawn_invalid",
            f"map {map_id} party and enemy spawns share cell {first}",
        )


def _whole(raw: Any, code: str, label: str) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise TacticalMapDeclarationError(code, f"{label} must be a whole number, got {raw!r}")
    return raw


__all__ = [
    "CELL_FEET",
    "CELL_PIXELS",
    "SIZE_CELLS",
    "SIZE_FOOTPRINT",
    "TacticalMapDeclarationError",
    "choose_variant",
    "expand_scene_geometry",
    "tactical_map_rows",
    "validate_tactical_maps",
    "wilderness_geometry",
    "wilderness_map_scene",
]

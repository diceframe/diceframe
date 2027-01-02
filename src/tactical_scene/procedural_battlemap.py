"""Deterministic procedural battlemap generator producing validated TacticalSceneDocuments.

Pure, IO-free, ruleset-agnostic module: given a seed, terrain theme (or free-form
scene text to infer one from), rosters and tactical flags (``ambush``, ``night``,
``one_room``), it deterministically generates a connected square-grid battlemap
with pixel-aligned walls/doors, lights, non-overlapping multi-tile tokens, and
terrain flags that pass ``decode_tactical_scene_document`` (fail-closed).

No concrete ruleset names or ruleset imports live here.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
import math
from pathlib import Path
import re
from typing import Any, Final

import yaml

from src.tactical_scene.codec import decode_tactical_scene_document
from src.tactical_scene.contract import TacticalSceneDocument

MAP_THEMES: Final[tuple[str, ...]] = (
    "cave",
    "interior",
    "forest",
    "swamp",
    "riverside",
    "field",
)
MAP_GENRES: Final[tuple[str, ...]] = (
    "fantasy",
    "noir",
    "wuxia",
    "cyberpunk",
)

CELL_PIXELS: Final = 100
CELL_DISTANCE: Final = 5.0
CELL_UNITS: Final = "ft"

MIN_WIDTH: Final = 14
MIN_HEIGHT: Final = 10
MAX_WIDTH: Final = 28
MAX_HEIGHT: Final = 20
HARD_MAX_WIDTH: Final = 40
HARD_MAX_HEIGHT: Final = 30

COMPACT_BASE: Final = (18, 13)
OPEN_BASE: Final = (22, 15)
FLOOR_PER_SQUARE: Final = 12
CLOSE_OPENING_TILES: Final = 6

WALL_BLOCKS: Final = 20
WALL_OPEN: Final = 0

TILE_FLOOR: Final = "."
TILE_WALL: Final = "#"
TILE_LOW_WALL: Final = "="
TILE_DOOR: Final = "+"
TILE_DIFFICULT: Final = ","
TILE_DEEP_WATER: Final = "~"

SIZE_FOOTPRINT: Final[dict[str, int]] = {
    "tiny": 1,
    "small": 1,
    "medium": 1,
    "large": 2,
    "huge": 3,
    "gargantuan": 4,
}

_SAFE_ID_RE: Final = re.compile(r"[^A-Za-z0-9_.-]+")

_EXACT_THEME_ALIASES: Final[dict[str, str]] = {
    "cave": "cave",
    "dungeon": "cave",
    "crypt": "cave",
    "sewer": "cave",
    "mine": "cave",
    "underdark": "cave",
    "seaside_cave": "cave",
    "interior": "interior",
    "tavern": "interior",
    "tavern_quiet": "interior",
    "inn": "interior",
    "castle_hall": "interior",
    "temple": "interior",
    "prison": "interior",
    "haunted_house": "interior",
    "keep": "interior",
    "library": "interior",
    "forge": "interior",
    "arcane": "interior",
    "urban": "interior",
    "room": "interior",
    "forest": "forest",
    "deep_forest": "forest",
    "enchanted_forest": "forest",
    "jungle": "forest",
    "woods": "forest",
    "swamp": "swamp",
    "marsh": "swamp",
    "bog": "swamp",
    "fen": "swamp",
    "riverside": "riverside",
    "river": "riverside",
    "waterfall": "riverside",
    "coast": "riverside",
    "coastal": "riverside",
    "beach": "riverside",
    "harbour": "riverside",
    "harbor": "riverside",
    "ship": "riverside",
    "underwater": "riverside",
    "field": "field",
    "meadow": "field",
    "plain": "field",
    "plains": "field",
    "grassland": "field",
    "road": "field",
    "desert": "field",
    "tundra": "field",
    "mountain": "field",
    "hills": "field",
    "ruins": "field",
}

_THEME_KEYWORDS_PATH: Final = Path(__file__).with_name("battlemap_theme_keywords.yml")


@lru_cache(maxsize=1)
def _load_theme_keywords() -> tuple[tuple[str, tuple[str, ...]], ...]:
    raw = yaml.safe_load(_THEME_KEYWORDS_PATH.read_text(encoding="utf-8")) or {}
    rows = raw.get("themes") if isinstance(raw, Mapping) else None
    result: list[tuple[str, tuple[str, ...]]] = []
    for item in rows or ():
        if not isinstance(item, Mapping):
            continue
        theme_id = str(item.get("id") or "").strip().lower()
        keywords = tuple(
            str(kw).strip().lower()
            for kw in (item.get("keywords") or ())
            if str(kw).strip()
        )
        if theme_id in MAP_THEMES and keywords:
            result.append((theme_id, keywords))
    return tuple(result)

_TOKEN_PREFIX: Final[dict[str, str]] = {
    "player": "p",
    "companion": "c",
    "enemy": "e",
}


# ---- deterministic PRNG ----------------------------------------------------


def fnv1a_32(text: str) -> int:
    """Deterministic unsigned 32-bit FNV-1a hash."""

    h = 0x811C9DC5
    for byte in str(text).encode("utf-8"):
        h ^= byte
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def mulberry32(seed: int):
    """Return a deterministic PRNG function yielding floats in ``[0, 1)``."""

    state = [seed & 0xFFFFFFFF]

    def _next() -> float:
        state[0] = (state[0] + 0x6D2B79F5) & 0xFFFFFFFF
        t = state[0]
        t = ((t ^ (t >> 15)) * (t | 1)) & 0xFFFFFFFF
        t = (t ^ (t + (((t ^ (t >> 7)) * (t | 61)) & 0xFFFFFFFF))) & 0xFFFFFFFF
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296.0

    return _next


def normalize_seed(seed: int | str | None, fallback_key: str = "battlemap") -> int:
    """Normalize an int/string seed into an unsigned 32-bit integer."""

    if isinstance(seed, bool) or seed is None:
        return fnv1a_32(fallback_key)
    if isinstance(seed, int):
        return seed & 0xFFFFFFFF
    text = str(seed).strip()
    if not text:
        return fnv1a_32(fallback_key)
    if text.removeprefix("-").isdecimal():
        try:
            return int(text) & 0xFFFFFFFF
        except ValueError:
            # Very long numeric identifiers exceed the interpreter conversion limit.
            return fnv1a_32(text)
    return fnv1a_32(text)


# ---- theme inference -------------------------------------------------------


def infer_theme(scene_text: str, terrain: str = "") -> str:
    """Infer the most suitable battlemap theme from terrain code or scene text.

    Always returns one of ``MAP_THEMES`` (defaults to ``"field"``).
    """

    terrain_clean = str(terrain or "").strip().lower()
    if terrain_clean in _EXACT_THEME_ALIASES:
        return _EXACT_THEME_ALIASES[terrain_clean]
    for source in (terrain_clean, str(scene_text or "").strip().lower()):
        if not source:
            continue
        for theme, keywords in _load_theme_keywords():
            if any(kw in source for kw in keywords):
                return theme
    return "field"


def resolve_footprint(size: Any) -> int:
    """Convert a creature size code into its square-grid footprint (1..4)."""

    if isinstance(size, int) and not isinstance(size, bool):
        return max(1, min(4, size))
    return SIZE_FOOTPRINT.get(str(size or "").strip().lower(), 1)


# ---- dynamic sizing --------------------------------------------------------


def compute_board_dimensions(
    theme: str,
    footprints: Sequence[int],
    *,
    ambush: bool = False,
    width: int | None = None,
    height: int | None = None,
) -> tuple[int, int]:
    """Compute grid ``(cols, rows)`` sized to theme, crowd and largest footprint."""

    if width is not None and height is not None:
        return (
            max(MIN_WIDTH, min(HARD_MAX_WIDTH, int(width))),
            max(MIN_HEIGHT, min(HARD_MAX_HEIGHT, int(height))),
        )
    base_w, base_h = COMPACT_BASE if theme in {"interior", "cave"} else OPEN_BASE
    if ambush and theme in {"interior", "cave"}:
        base_w = max(MIN_WIDTH, base_w - 2)
        base_h = max(MIN_HEIGHT, base_h - 1)
    squares = sum(max(1, fp) ** 2 for fp in footprints)
    largest = max((max(1, fp) for fp in footprints), default=1)
    inner_w = max(1, base_w - 2)
    inner_h = max(1, base_h - 2)
    grow = math.sqrt(max(1.0, (squares * FLOOR_PER_SQUARE) / float(inner_w * inner_h)))
    turn = largest * 4 if largest > 1 else 0
    cols = max(math.ceil(inner_w * grow), turn) + 2
    rows = max(math.ceil(inner_h * grow), turn) + 2
    cols = max(MIN_WIDTH, min(MAX_WIDTH if largest <= 3 and squares <= 40 else HARD_MAX_WIDTH, cols))
    rows = max(MIN_HEIGHT, min(MAX_HEIGHT if largest <= 3 and squares <= 40 else HARD_MAX_HEIGHT, rows))
    if width is not None:
        cols = max(MIN_WIDTH, min(HARD_MAX_WIDTH, int(width)))
    if height is not None:
        rows = max(MIN_HEIGHT, min(HARD_MAX_HEIGHT, int(height)))
    return cols, rows


# ---- grid terrain carving --------------------------------------------------


def _is_walkable(ch: str) -> bool:
    return ch in {TILE_FLOOR, TILE_DIFFICULT, TILE_DOOR}


def _empty_grid(width: int, height: int) -> list[list[str]]:
    grid = [[TILE_FLOOR for _ in range(width)] for _ in range(height)]
    for x in range(width):
        grid[0][x] = TILE_WALL
        grid[height - 1][x] = TILE_WALL
    for y in range(height):
        grid[y][0] = TILE_WALL
        grid[y][width - 1] = TILE_WALL
    return grid


def _scatter_blobs(
    grid: list[list[str]],
    width: int,
    height: int,
    rng,
    ch: str,
    count: int,
    max_size: int,
) -> None:
    for _ in range(count):
        if width <= 4 or height <= 4:
            break
        cx = 2 + int(rng() * (width - 4))
        cy = 2 + int(rng() * (height - 4))
        size = 1 + int(rng() * max_size)
        for dy in range(size):
            for dx in range(size):
                x = cx + dx
                y = cy + dy
                if 0 < x < width - 1 and 0 < y < height - 1:
                    grid[y][x] = ch


def _carve_cave(grid: list[list[str]], width: int, height: int, rng) -> None:
    for y in range(1, height - 1):
        for x in range(1, width - 1):
            if rng() < 0.42:
                grid[y][x] = TILE_WALL
    for _ in range(4):
        next_grid = [row[:] for row in grid]
        for y in range(1, height - 1):
            for x in range(1, width - 1):
                neighbors = 0
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx, ny = x + dx, y + dy
                        if nx <= 0 or ny <= 0 or nx >= width - 1 or ny >= height - 1 or grid[ny][nx] == TILE_WALL:
                            neighbors += 1
                next_grid[y][x] = TILE_WALL if neighbors >= 5 else TILE_FLOOR
        grid[:] = next_grid


def _carve_interior(
    grid: list[list[str]],
    width: int,
    height: int,
    rng,
    *,
    one_room: bool = False,
    door_width: int = 1,
) -> None:
    for y in range(3, height - 3, 4):
        for x in range(3, width - 3, 4):
            if rng() < 0.6:
                grid[y][x] = TILE_WALL
    if one_room or width < 10 or height < 6:
        return
    wall_x = max(3, min(width - 4, int(width * (0.38 + rng() * 0.24))))
    span = max(1, min(door_width, height - 4))
    gap_y = 2 + int(rng() * max(1, height - 4 - span))
    for y in range(1, height - 1):
        if gap_y <= y < gap_y + span:
            grid[y][wall_x] = TILE_DOOR
        else:
            grid[y][wall_x] = TILE_WALL
    # Keep doorway approaches clear of pillars.
    for dy in range(span):
        if wall_x - 1 > 0:
            grid[gap_y + dy][wall_x - 1] = TILE_FLOOR
        if wall_x + 1 < width - 1:
            grid[gap_y + dy][wall_x + 1] = TILE_FLOOR


def _carve_river(grid: list[list[str]], width: int, height: int, rng) -> None:
    min_x = max(4, width // 3)
    max_x = min(width - 5, (2 * width) // 3)
    if max_x < min_x:
        min_x = max_x = max(1, width // 2)
    x = min_x + int(rng() * max(1, max_x - min_x + 1))
    ford_y = 2 + int(rng() * max(1, height - 5))
    ford_cells: list[tuple[int, int]] = []
    for y in range(1, height - 1):
        is_ford = y in (ford_y, ford_y + 1)
        for w in range(2):
            col = min(width - 2, max(1, x + w))
            if is_ford:
                grid[y][col] = TILE_DIFFICULT
                ford_cells.append((col, y))
            else:
                grid[y][col] = TILE_DEEP_WATER
        if rng() < 0.35:
            x += -1 if rng() < 0.5 else 1
            x = max(min_x, min(max_x, x))
    # Ensure bank cover does not cut off the ford.
    _scatter_blobs(grid, width, height, rng, TILE_WALL, 4, 2)
    for col, y in ford_cells:
        grid[y][col] = TILE_DIFFICULT
        for dx in (-1, 1):
            nx = col + dx
            if 0 < nx < width - 1 and grid[y][nx] == TILE_WALL:
                grid[y][nx] = TILE_FLOOR


def _carve_fence(grid: list[list[str]], width: int, height: int, rng) -> None:
    vertical = rng() < 0.5
    along = height if vertical else width
    across = width if vertical else height
    at = 3 + int(rng() * max(1, across - 6))
    start = 1 + int(rng() * max(1, along // 3))
    end = min(along - 2, start + max(3, along // 2))
    gap = start + (end - start) // 2
    for i in range(start, end + 1):
        if i in (gap, gap + 1):
            continue
        x, y = (at, i) if vertical else (i, at)
        if 0 < x < width - 1 and 0 < y < height - 1 and grid[y][x] == TILE_FLOOR:
            grid[y][x] = TILE_LOW_WALL


def _carve_theme(
    grid: list[list[str]],
    width: int,
    height: int,
    theme: str,
    rng,
    *,
    one_room: bool,
    largest_footprint: int,
) -> None:
    spread = max(1, round((width * height) / (OPEN_BASE[0] * OPEN_BASE[1])))
    if theme == "cave":
        _carve_cave(grid, width, height, rng)
        _scatter_blobs(grid, width, height, rng, TILE_DIFFICULT, 3 * spread, 2)
    elif theme == "interior":
        _carve_interior(
            grid, width, height, rng,
            one_room=one_room,
            door_width=max(1, min(2, largest_footprint)),
        )
    elif theme == "forest":
        _scatter_blobs(grid, width, height, rng, TILE_WALL, 7 * spread, 2)
        _scatter_blobs(grid, width, height, rng, TILE_DIFFICULT, 5 * spread, 2)
    elif theme == "swamp":
        _scatter_blobs(grid, width, height, rng, TILE_DEEP_WATER, 6 * spread, 3)
        _scatter_blobs(grid, width, height, rng, TILE_DIFFICULT, 6 * spread, 2)
        _scatter_blobs(grid, width, height, rng, TILE_WALL, 3 * spread, 1)
    elif theme == "riverside":
        _carve_river(grid, width, height, rng)
    else:
        _scatter_blobs(grid, width, height, rng, TILE_WALL, 4 * spread, 2)
        _scatter_blobs(grid, width, height, rng, TILE_DIFFICULT, 3 * spread, 2)
        _carve_fence(grid, width, height, rng)


# ---- placement & connectivity ----------------------------------------------


@dataclass(frozen=True, slots=True)
class _ActorSeat:
    actor_id: str
    kind: str  # "player" | "companion" | "enemy"
    actor_key: str
    name: str
    footprint: int
    side: str  # "party" | "enemy"


def _normalize_roster(
    party: Sequence[Mapping[str, Any]],
    companions: Sequence[Mapping[str, Any]],
    enemies: Sequence[Mapping[str, Any]],
) -> list[_ActorSeat]:
    seats: list[_ActorSeat] = []
    for raw_list, kind, side in (
        (party, "player", "party"),
        (companions, "companion", "party"),
        (enemies, "enemy", "enemy"),
    ):
        prefix = f"{kind}:"
        for idx, entry in enumerate(raw_list):
            if not isinstance(entry, Mapping):
                continue
            raw_id = str(entry.get("actor_id") or entry.get("id") or f"{kind}_{idx + 1}").strip()
            actor_key = raw_id[len(prefix):] if raw_id.startswith(prefix) else raw_id
            if not actor_key:
                actor_key = f"{kind}_{idx + 1}"
            actor_id = f"{prefix}{actor_key}"
            display_name = str(entry.get("name") or actor_key).strip()[:80]
            fp = resolve_footprint(entry.get("size"))
            seats.append(_ActorSeat(
                actor_id=actor_id,
                kind=kind,
                actor_key=actor_key,
                name=display_name,
                footprint=fp,
                side=side,
            ))
    return seats


def _footprint_cells(x: int, y: int, fp: int) -> list[tuple[int, int]]:
    return [(x + dx, y + dy) for dy in range(fp) for dx in range(fp)]


def _fits_footprint(
    grid: list[list[str]],
    width: int,
    height: int,
    x: int,
    y: int,
    fp: int,
    occupied: set[tuple[int, int]],
    *,
    require_walkable: bool,
    prefer_dry: bool,
) -> bool:
    if x < 1 or y < 1 or x + fp > width - 1 or y + fp > height - 1:
        return False
    for cx, cy in _footprint_cells(x, y, fp):
        if (cx, cy) in occupied:
            return False
        tile = grid[cy][cx]
        if tile == TILE_DOOR:
            return False
        if require_walkable and not _is_walkable(tile):
            return False
        if prefer_dry and tile != TILE_FLOOR:
            return False
    return True


def _pick_anchor(
    grid: list[list[str]],
    width: int,
    height: int,
    fp: int,
    occupied: set[tuple[int, int]],
    x_range: tuple[int, int],
    rng,
    *,
    target_x: float,
    target_y: float,
    require_distance_from: Sequence[tuple[int, int]] = (),
    desired_distance: int | None = None,
) -> tuple[int, int]:
    lo_x = max(1, min(width - 1 - fp, x_range[0]))
    hi_x = max(lo_x, min(width - 1 - fp, x_range[1]))

    def _candidates(xs: tuple[int, int], require_walkable: bool, prefer_dry: bool) -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        for y in range(1, height - fp):
            for x in range(xs[0], xs[1] + 1):
                if _fits_footprint(
                    grid, width, height, x, y, fp, occupied,
                    require_walkable=require_walkable,
                    prefer_dry=prefer_dry,
                ):
                    out.append((x, y))
        return out

    pool = _candidates((lo_x, hi_x), True, True)
    if not pool:
        pool = _candidates((lo_x, hi_x), True, False)
    if not pool:
        pool = _candidates((1, width - 1 - fp), True, True)
    if not pool:
        pool = _candidates((1, width - 1 - fp), True, False)
    if not pool:
        pool = _candidates((lo_x, hi_x), False, False)
    if not pool:
        pool = _candidates((1, width - 1 - fp), False, False)
    if not pool:
        # Absolute fallback when a board is physically over-packed: pick non-border anchor.
        return (lo_x, max(1, (height - fp) // 2))

    # Deterministic tie-breaking jitter.
    jitter = {cell: rng() for cell in pool}

    def _score(cell: tuple[int, int]) -> tuple[float, float, float]:
        x, y = cell
        cx = x + (fp - 1) / 2.0
        cy = y + (fp - 1) / 2.0
        if desired_distance is not None and require_distance_from:
            dist = min(
                max(abs(tx - ox), abs(ty - oy))
                for tx, ty in _footprint_cells(x, y, fp)
                for ox, oy in require_distance_from
            )
            return (abs(dist - desired_distance), abs(cy - target_y), jitter[cell])
        return (abs(cx - target_x), abs(cy - target_y), jitter[cell])

    pool.sort(key=_score)
    chosen = pool[0]
    for cx, cy in _footprint_cells(chosen[0], chosen[1], fp):
        if not _is_walkable(grid[cy][cx]):
            grid[cy][cx] = TILE_FLOOR
    return chosen


def _reachable_from(
    grid: list[list[str]],
    width: int,
    height: int,
    start: tuple[int, int],
) -> set[tuple[int, int]]:
    sx, sy = start
    if not (0 <= sx < width and 0 <= sy < height):
        return set()
    seen: set[tuple[int, int]] = {(sx, sy)}
    queue: deque[tuple[int, int]] = deque([(sx, sy)])
    while queue:
        x, y = queue.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = x + dx, y + dy
            if (
                0 < nx < width - 1
                and 0 < ny < height - 1
                and (nx, ny) not in seen
                and _is_walkable(grid[ny][nx])
            ):
                seen.add((nx, ny))
                queue.append((nx, ny))
    return seen


def _carve_corridor(
    grid: list[list[str]],
    source: tuple[int, int],
    target: tuple[int, int],
) -> None:
    x, y = source
    tx, ty = target
    while x != tx:
        x += 1 if x < tx else -1
        if grid[y][x] != TILE_DOOR:
            grid[y][x] = TILE_FLOOR
    while y != ty:
        y += 1 if y < ty else -1
        if grid[y][x] != TILE_DOOR:
            grid[y][x] = TILE_FLOOR


def _ensure_connectivity(
    grid: list[list[str]],
    width: int,
    height: int,
    anchors: Sequence[tuple[int, int]],
) -> None:
    if len(anchors) <= 1:
        return
    origin = anchors[0]
    reached = _reachable_from(grid, width, height, origin)
    for spot in anchors[1:]:
        if spot not in reached:
            _carve_corridor(grid, origin, spot)
            reached = _reachable_from(grid, width, height, origin)


def _place_actors(
    grid: list[list[str]],
    width: int,
    height: int,
    seats: Sequence[_ActorSeat],
    rng,
    *,
    theme: str,
    ambush: bool,
) -> list[tuple[_ActorSeat, tuple[int, int]]]:
    flip = rng() < 0.5
    band = max(3, width // 4)
    left_range = (1, min(width - 2, band))
    right_range = (max(1, width - 1 - band), width - 2)
    party_range = right_range if flip else left_range
    enemy_range = left_range if flip else right_range

    opening = CLOSE_OPENING_TILES if (ambush or theme == "interior") else None
    if opening is not None:
        opening = max(2, min(opening, max(2, width - 5)))

    party_seats = sorted(
        [s for s in seats if s.side == "party"],
        key=lambda s: (-s.footprint, 0 if s.kind == "player" else 1),
    )
    enemy_seats = sorted(
        [s for s in seats if s.side == "enemy"],
        key=lambda s: -s.footprint,
    )

    occupied: set[tuple[int, int]] = set()
    placed: list[tuple[_ActorSeat, tuple[int, int]]] = []
    party_cells: list[tuple[int, int]] = []
    center_y = height / 2.0
    party_tx = (party_range[0] + party_range[1]) / 2.0
    enemy_tx = (enemy_range[0] + enemy_range[1]) / 2.0

    for seat in party_seats:
        anchor = _pick_anchor(
            grid, width, height, seat.footprint, occupied, party_range, rng,
            target_x=party_tx, target_y=center_y,
        )
        cells = _footprint_cells(anchor[0], anchor[1], seat.footprint)
        occupied.update(cells)
        party_cells.extend(cells)
        placed.append((seat, anchor))

    enemy_search_range = (1, width - 2) if (opening is not None and party_cells) else enemy_range
    for seat in enemy_seats:
        anchor = _pick_anchor(
            grid, width, height, seat.footprint, occupied, enemy_search_range, rng,
            target_x=enemy_tx, target_y=center_y,
            require_distance_from=party_cells,
            desired_distance=opening,
        )
        cells = _footprint_cells(anchor[0], anchor[1], seat.footprint)
        occupied.update(cells)
        placed.append((seat, anchor))

    _ensure_connectivity(grid, width, height, [anchor for _, anchor in placed])
    return placed


# ---- walls, lights, tokens compilation -------------------------------------


def _wall_entry(
    wall_id: str,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    *,
    cell_px: int,
    door: int = 0,
    door_state: int = 0,
    blocks_move: bool = True,
    blocks_sight: bool = True,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "kind": "wall",
        "canonical_id": wall_id,
        "endpoints": {
            "x0": float(x0 * cell_px),
            "y0": float(y0 * cell_px),
            "x1": float(x1 * cell_px),
            "y1": float(y1 * cell_px),
        },
        "direction": 0,
        "door": door,
        "door_state": door_state,
        "restrictions": {
            "move": WALL_BLOCKS if blocks_move else WALL_OPEN,
            "sight": WALL_BLOCKS if blocks_sight else WALL_OPEN,
            "sound": WALL_BLOCKS if blocks_move else WALL_OPEN,
            "light": WALL_BLOCKS if blocks_sight else WALL_OPEN,
        },
    }


def _build_walls(
    grid: list[list[str]],
    width: int,
    height: int,
    cell_px: int,
) -> dict[str, dict[str, Any]]:
    def _tile(x: int, y: int) -> str:
        if x < 0 or y < 0 or x >= width or y >= height:
            return TILE_WALL
        return grid[y][x]

    walls: dict[str, dict[str, Any]] = {}
    solid_idx = 0
    low_idx = 0
    door_idx = 0

    def _emit_merged_for(target: str, *, blocks_sight: bool, prefix: str) -> None:
        nonlocal solid_idx, low_idx
        # Horizontal edges at y_edge in [1..height-1]
        for y in range(1, height):
            run_start: int | None = None
            for x in range(width):
                above = _tile(x, y - 1)
                below = _tile(x, y)
                if target == TILE_WALL:
                    has_edge = (above == TILE_WALL) != (below == TILE_WALL)
                else:
                    has_edge = (
                        (above == target and below not in {target, TILE_WALL})
                        or (below == target and above not in {target, TILE_WALL})
                    )
                if has_edge and run_start is None:
                    run_start = x
                elif not has_edge and run_start is not None:
                    if prefix == "s":
                        solid_idx += 1
                        wid = f"wall.s.{solid_idx:04d}"
                    else:
                        low_idx += 1
                        wid = f"wall.l.{low_idx:04d}"
                    walls[wid] = _wall_entry(
                        wid, run_start, y, x, y,
                        cell_px=cell_px, blocks_move=True, blocks_sight=blocks_sight,
                    )
                    run_start = None
            if run_start is not None:
                if prefix == "s":
                    solid_idx += 1
                    wid = f"wall.s.{solid_idx:04d}"
                else:
                    low_idx += 1
                    wid = f"wall.l.{low_idx:04d}"
                walls[wid] = _wall_entry(
                    wid, run_start, y, width, y,
                    cell_px=cell_px, blocks_move=True, blocks_sight=blocks_sight,
                )
        # Vertical edges at x_edge in [1..width-1]
        for x in range(1, width):
            run_start = None
            for y in range(height):
                left = _tile(x - 1, y)
                right = _tile(x, y)
                if target == TILE_WALL:
                    has_edge = (left == TILE_WALL) != (right == TILE_WALL)
                else:
                    has_edge = (
                        (left == target and right not in {target, TILE_WALL})
                        or (right == target and left not in {target, TILE_WALL})
                    )
                if has_edge and run_start is None:
                    run_start = y
                elif not has_edge and run_start is not None:
                    if prefix == "s":
                        solid_idx += 1
                        wid = f"wall.s.{solid_idx:04d}"
                    else:
                        low_idx += 1
                        wid = f"wall.l.{low_idx:04d}"
                    walls[wid] = _wall_entry(
                        wid, x, run_start, x, y,
                        cell_px=cell_px, blocks_move=True, blocks_sight=blocks_sight,
                    )
                    run_start = None
            if run_start is not None:
                if prefix == "s":
                    solid_idx += 1
                    wid = f"wall.s.{solid_idx:04d}"
                else:
                    low_idx += 1
                    wid = f"wall.l.{low_idx:04d}"
                walls[wid] = _wall_entry(
                    wid, x, run_start, x, height,
                    cell_px=cell_px, blocks_move=True, blocks_sight=blocks_sight,
                )

    _emit_merged_for(TILE_WALL, blocks_sight=True, prefix="s")
    _emit_merged_for(TILE_LOW_WALL, blocks_sight=False, prefix="l")

    for y in range(1, height - 1):
        for x in range(1, width - 1):
            if grid[y][x] == TILE_DOOR:
                door_idx += 1
                wid = f"wall.d.{door_idx:04d}"
                walls[wid] = _wall_entry(
                    wid, x, y, x, y + 1,
                    cell_px=cell_px,
                    door=1,
                    door_state=0,
                    blocks_move=True,
                    blocks_sight=True,
                )

    return walls


def _build_lights(
    grid: list[list[str]],
    width: int,
    height: int,
    theme: str,
    rng,
    *,
    cell_px: int,
    night: bool,
) -> tuple[float, dict[str, dict[str, Any]]]:
    if theme == "cave":
        darkness = 1.0
        target_count = 3 + int(rng() * 3)
        bright, dim, color, intensity = 20.0, 40.0, "#f5a65b", 0.85
    elif theme == "interior":
        darkness = 0.85 if night else 0.5
        target_count = 3 + int(rng() * 2)
        bright, dim, color, intensity = 20.0, 40.0, "#ffbe73", 0.8
    elif night:
        darkness = 1.0
        target_count = 1 + int(rng() * 3)
        bright, dim, color, intensity = 15.0, 30.0, "#ff9f43", 0.85
    else:
        return 0.0, {}

    open_cells = [
        (x, y)
        for y in range(max(1, height // 5), min(height - 1, height - max(1, height // 5)))
        for x in range(max(1, width // 5), min(width - 1, width - max(1, width // 5)))
        if _is_walkable(grid[y][x]) and grid[y][x] != TILE_DOOR
    ]
    if not open_cells:
        open_cells = [
            (x, y)
            for y in range(1, height - 1)
            for x in range(1, width - 1)
            if _is_walkable(grid[y][x]) and grid[y][x] != TILE_DOOR
        ]
    lights: dict[str, dict[str, Any]] = {}
    used: set[tuple[int, int]] = set()
    for _ in range(target_count):
        candidates = [c for c in open_cells if c not in used]
        if not candidates:
            break
        pick = candidates[int(rng() * len(candidates))]
        used.add(pick)
        lid = f"light.p.{len(lights) + 1:04d}"
        lights[lid] = {
            "schema_version": 1,
            "kind": "light",
            "canonical_id": lid,
            "position": {
                "x": float(pick[0] * cell_px + cell_px / 2.0),
                "y": float(pick[1] * cell_px + cell_px / 2.0),
            },
            "rotation": 0.0,
            "elevation": 0.0,
            "radius": {"bright": bright, "dim": dim},
            "color": color,
            "intensity": intensity,
            "angle": 360.0,
            "hidden": False,
            "provides_vision": False,
            "blocked_by_walls": True,
        }
    return darkness, lights


def _safe_token_id(kind: str, actor_key: str, taken: Mapping[str, Any]) -> str:
    clean = _SAFE_ID_RE.sub("_", actor_key).strip("_")[:48] or "x"
    candidate = f"tok.{_TOKEN_PREFIX[kind]}.{clean}"
    if candidate not in taken:
        return candidate
    suffix = 2
    while f"{candidate}.{suffix}" in taken:
        suffix += 1
    return f"{candidate}.{suffix}"


def _build_tokens(
    game_key: str,
    placed: Sequence[tuple[_ActorSeat, tuple[int, int]]],
    *,
    cell_px: int,
) -> dict[str, dict[str, Any]]:
    tokens: dict[str, dict[str, Any]] = {}
    for seat, (x, y) in placed:
        tid = _safe_token_id(seat.kind, seat.actor_key, tokens)
        tokens[tid] = {
            "schema_version": 1,
            "kind": "token",
            "canonical_id": tid,
            "actor_ref": {
                "source_kind": "game",
                "source_id": game_key,
                "kind": seat.kind,
                "id": seat.actor_key,
                "digest": "",
            },
            "position": {
                "x": float(x * cell_px + cell_px / 2.0),
                "y": float(y * cell_px + cell_px / 2.0),
                "elevation": 0.0,
                "level": 0,
            },
            "size": {
                "width": float(seat.footprint),
                "height": float(seat.footprint),
            },
            "rotation": 0.0,
            "texture": None,
            "display": {"name": seat.name},
            "disposition": 1 if seat.side == "party" else -1,
            "hidden": False,
            "locked": False,
        }
    return tokens


# ---- public entry point ----------------------------------------------------


def generate_procedural_battlemap(
    *,
    game_key: str,
    scene_id: str,
    theme: str | None = None,
    genre: str | None = None,
    scene_text: str = "",
    terrain: str = "",
    title: str = "",
    seed: int | str | None = None,
    party: Sequence[Mapping[str, Any]] = (),
    companions: Sequence[Mapping[str, Any]] = (),
    enemies: Sequence[Mapping[str, Any]] = (),
    ambush: bool = False,
    night: bool = False,
    one_room: bool = False,
    width: int | None = None,
    height: int | None = None,
    cell_pixels: int = CELL_PIXELS,
    previous_active: str = "",
) -> TacticalSceneDocument:
    """Generate and validate a deterministic procedural ``TacticalSceneDocument``."""

    resolved_theme = (
        str(theme).strip().lower()
        if theme and str(theme).strip().lower() in MAP_THEMES
        else infer_theme(scene_text or title, terrain or (theme or ""))
    )
    seed_u32 = normalize_seed(seed, f"{scene_id}:{resolved_theme}")
    rng = mulberry32(seed_u32)

    seats = _normalize_roster(party, companions, enemies)
    footprints = [s.footprint for s in seats]
    largest_fp = max(footprints, default=1)
    cols, rows = compute_board_dimensions(
        resolved_theme,
        footprints,
        ambush=ambush,
        width=width,
        height=height,
    )

    grid = _empty_grid(cols, rows)
    _carve_theme(
        grid,
        cols,
        rows,
        resolved_theme,
        rng,
        one_room=one_room,
        largest_footprint=largest_fp,
    )
    placed = _place_actors(
        grid,
        cols,
        rows,
        seats,
        rng,
        theme=resolved_theme,
        ambush=ambush,
    )

    walls = _build_walls(grid, cols, rows, cell_pixels)
    darkness, lights = _build_lights(
        grid, cols, rows, resolved_theme, rng, cell_px=cell_pixels, night=night,
    )
    tokens = _build_tokens(game_key, placed, cell_px=cell_pixels)

    difficult_cells: list[list[int]] = []
    deep_water_cells: list[list[int]] = []
    for y in range(rows):
        for x in range(cols):
            ch = grid[y][x]
            if ch == TILE_DIFFICULT:
                difficult_cells.append([x, y])
            elif ch == TILE_DEEP_WATER:
                deep_water_cells.append([x, y])

    meta: dict[str, Any] = {
        "version": 1,
        "theme": resolved_theme,
        "seed": seed_u32,
        "width": cols,
        "height": rows,
        "ambush": bool(ambush),
        "night": bool(night),
        "one_room": bool(one_room),
    }
    clean_genre = str(genre or "").strip().lower()
    if clean_genre in MAP_GENRES:
        meta["genre"] = clean_genre
    if previous_active:
        meta["previous_active"] = str(previous_active)

    diceframe_flags: dict[str, Any] = {"procedural_battlemap": meta}
    board_terrain: dict[str, Any] = {}
    if difficult_cells:
        board_terrain["difficult"] = difficult_cells
    if deep_water_cells:
        board_terrain["deep_water"] = deep_water_cells
    if board_terrain:
        diceframe_flags["board_terrain"] = board_terrain

    display_name = str(title or scene_text or resolved_theme).strip()[:120]

    raw_doc: dict[str, Any] = {
        "schema_version": 1,
        "kind": "scene",
        "canonical_id": scene_id,
        "display_name": display_name,
        "background": None,
        "dimensions": {
            "width": cols * cell_pixels,
            "height": rows * cell_pixels,
            "padding": 0.0,
            "offset_x": 0,
            "offset_y": 0,
        },
        "grid": {
            "type": "square",
            "size": cell_pixels,
            "scale": 1.0,
            "units": CELL_UNITS,
            "color": "#6c8a9e",
            "alpha": 0.28,
            "distance": CELL_DISTANCE,
        },
        "environment": {
            "darkness": darkness,
            "global_illumination": False,
            "fog": {"exploration": False, "reset_policy": ""},
            "weather": "",
        },
        "placeables": {
            "tokens": tokens,
            "walls": walls,
            "lights": lights,
        },
        "flags": {
            "diceframe": diceframe_flags,
        },
    }
    return decode_tactical_scene_document(raw_doc)


__all__ = [
    "CELL_DISTANCE",
    "CELL_PIXELS",
    "CELL_UNITS",
    "MAP_GENRES",
    "MAP_THEMES",
    "SIZE_FOOTPRINT",
    "TILE_DEEP_WATER",
    "TILE_DIFFICULT",
    "TILE_DOOR",
    "TILE_FLOOR",
    "TILE_LOW_WALL",
    "TILE_WALL",
    "compute_board_dimensions",
    "fnv1a_32",
    "generate_procedural_battlemap",
    "infer_theme",
    "mulberry32",
    "normalize_seed",
    "resolve_footprint",
]

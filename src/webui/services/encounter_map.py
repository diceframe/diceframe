"""Wilderness encounter maps: map geometry becomes a scene, actors get placed.

A wilderness map ships as a picture plus a definition written in whole-cell
coordinates; the ruleset owns that definition and hands over the expanded
geometry as plain data (``WildernessMapRuntime``).  This service is the only
place that turns that geometry into a ``TacticalSceneDocument``, because the
ruleset package may not import the scene package, and every stored scene must
pass the scene contract's own decoder first.

The same module owns actor placement, because three triggers need it and three
implementations would drift: a wilderness encounter (``prepare`` below), a
pre-combat standoff and a random-event interaction.  Placement is geometry and
nothing else -- it seats named actors on the declared spawn cells, never writes
HP, never starts a fight and never touches the combat view.  Authority stays
where it is: the scene owns positions, ``combat.enemies`` owns the fight.

Two consequences are deliberate.  Cell arithmetic is done once, on the map's
own pixel grid, so a wall written between column 3 and 4 lands on a cell edge.
And the scene id is derived from the encounter's own identity, not generated:
the same encounter prepared twice is the same scene, so a retry, a reconnect or
a reload cannot produce two copies of one ambush.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from typing import Any
import uuid
import zlib

from src.engine import module_hooks
from src.engine.module_state import ModuleStateError
from src.engine.modules import ruleset_runtime, tactical_scene
from src.engine.participant_view import Viewer
from src.tactical_scene.codec import decode_tactical_scene_document
from src.tactical_scene.contract import TacticalSceneContractError
from src.tactical_scene.ops import TacticalSceneOpError
from src.tactical_scene.procedural_battlemap import (
    MAP_THEMES,
    generate_procedural_battlemap,
    infer_theme,
    normalize_seed,
)
from src.tactical_scene.projection import project_tactical_scene_gm
from src.webui.errors import error_payload
from src.tactical_scene.portrait_textures import (
    npc_portrait_texture,
    player_portrait_texture,
    portrait_asset_ref,
)

#: ``ConnectionPool.broadcast``-shaped notifier supplied by the composition
#: root; this service never imports the scene write service to reach one.
SceneNotifier = Callable[[str, Any, dict[str, Any], dict[str, Any] | None], Awaitable[None]]

#: ``(instance, terrain, occurrence_id, locale) -> geometry | None``.
#:
#: The geometry is a ruleset fact, but this generic module may not import a
#: concrete ruleset (architecture debt ratchet).  So the composition root --
#: which is allowed to know dnd2024 -- supplies the callable, and the ruleset
#: side of it is ``dnd2024.maps.wilderness_map_scene``.  A callable instead of a
#: method on the runtime because ``dnd2024/runtime.py`` is a tracked size
#: hotspot sitting on its drift limit: the baseline comment asks the next
#: feature to pay with an extraction, not with 18 more lines.
WildernessMapSource = Callable[[Any, str, str, str], dict[str, Any] | None]

CODE_NOT_FOUND = "tactical_map_not_found"
CODE_TERRAIN_MISSING = "tactical_map_terrain_missing"
CODE_NO_REQUEST = "tactical_map_no_pending_encounter"
CODE_SPAWN_TOO_SMALL = "tactical_map_spawn_too_small"
CODE_SCENE_CONFLICT = "tactical_map_scene_conflict"
CODE_SCENE_INVALID = "tactical_map_scene_invalid"
CODE_ACTOR_INVALID = "tactical_map_actor_invalid"

#: How far placement may grow past the declared spawn cells before it gives up.
#: Six cells is more than a starting line ever needs on a 24x24 map; going
#: further turns "the map is too small for this fight" into "the enemies are
#: scattered across the whole picture".
EXPAND_RINGS = 6

#: FVTT v12 wall restriction enum.  The engine only asks "zero or not", but the
#: compatibility layer writes these values back verbatim, so a wall must carry a
#: real enum member -- writing ``1`` yields a wall Foundry cannot read.
WALL_BLOCKS = 20
WALL_OPEN = 0

#: ``door`` is the kind (0 none / 1 door / 2 secret), ``door_state`` the state
#: (0 closed / 1 open).  A secret door is still a closed door until it is found.
_DOOR_CODES: dict[str, tuple[int, int]] = {
    "none": (0, 0),
    "door": (1, 0),
    "secret": (2, 0),
    "open": (1, 1),
}

_TOKEN_PREFIX = {"player": "p", "companion": "c", "enemy": "e"}


class EncounterMapError(ValueError):
    """A map or roster this service cannot turn into a scene.

    ``code`` is the stable snake_case identifier a route or test asserts on;
    the message is for humans.
    """

    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        super().__init__(f"{code}: {detail}")


@dataclass(slots=True)
class EncounterMapDependencies:
    """Explicit seams; never the WebAPI facade and never transport objects."""

    get_instance: Callable[[str], Any | None]
    save_instance: Callable[[Any], Awaitable[None]]
    #: The terrain -> geometry source; see ``WildernessMapSource``.
    wilderness_map: WildernessMapSource
    #: The pending encounter request, or ``None``.  Read through the ruleset's
    #: gameplay view at the composition root; this service never guesses one.
    encounter_request: Callable[[Any], dict[str, Any] | None]
    #: Post-commit projection broadcast.  ``None`` means "not wired", in which
    #: case the scene is stored and clients pick it up on their next read.
    notify_scene_changed: SceneNotifier | None = None


def _error(code: str) -> dict[str, Any]:
    return error_payload(f"webui.services.encounter_map.{code}", code=code)


def scene_id_for(terrain: str, occurrence_id: str) -> str:
    """The scene identity of one encounter, derived from the encounter itself."""

    digest = zlib.crc32(str(occurrence_id or "").encode("utf-8")) & 0xFFFFFFFF
    clean = "".join(ch if ch.isalnum() else "_" for ch in str(terrain or "")).strip("_")
    return f"wild.{clean[:24] or 'map'}.{digest:08x}"


def procedural_scene_id_for(theme: str, occurrence_id: str) -> str:
    """Deterministic scene id for a procedural encounter battlemap."""

    digest = zlib.crc32(str(occurrence_id or "").encode("utf-8")) & 0xFFFFFFFF
    clean = "".join(ch if ch.isalnum() else "_" for ch in str(theme or "")).strip("_")
    return f"proc.{clean[:24] or 'field'}.{digest:08x}"


# ---- placement ------------------------------------------------------------


def place_encounter_actors(
    *,
    game_key: str,
    spawns: Mapping[str, Sequence[Sequence[int]]],
    width: int,
    height: int,
    cell_pixels: int,
    size_footprint: Mapping[str, int],
    party: Sequence[Mapping[str, Any]] = (),
    companions: Sequence[Mapping[str, Any]] = (),
    enemies: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Seat the three rosters on a map's spawn cells and build their tokens.

    Each roster entry carries an ``actor_id`` in the one spelling combat uses
    (``player:<uid>``, ``companion:<id>``, ``enemy:<id>``); players and
    companions share the party side.  Entries are placed in the order given, so
    a caller that wants a stable picture passes a stable order.

    A declared cell that is already taken (by a larger creature's footprint, for
    example) is skipped rather than overlapped; once the declared cells run out,
    the leftover actors grow outward from the last one, away from the other
    side.  Whatever still does not fit is returned as ``overflow`` instead of
    being dropped silently -- the caller decides whether to refuse.
    """

    cells = {
        "party": _cells(spawns.get("party")),
        "enemy": _cells(spawns.get("enemy")),
    }
    if not cells["party"] or not cells["enemy"]:
        raise EncounterMapError(CODE_SPAWN_TOO_SMALL, "the map declares no spawn cells")
    anchors = {group: _anchor(group_cells) for group, group_cells in cells.items()}

    seats: list[tuple[Mapping[str, Any], str, str]] = [
        *((entry, "player", "party") for entry in party),
        *((entry, "companion", "party") for entry in companions),
        *((entry, "enemy", "enemy") for entry in enemies),
    ]

    tokens: dict[str, dict[str, Any]] = {}
    placed: list[dict[str, Any]] = []
    overflow: list[str] = []
    occupied: set[tuple[int, int]] = set()
    cursor = {"party": 0, "enemy": 0}
    for entry, kind, group in seats:
        actor_id = str(entry.get("actor_id") or "")
        prefix = f"{kind}:"
        if not actor_id.startswith(prefix) or len(actor_id) == len(prefix):
            raise EncounterMapError(
                CODE_ACTOR_INVALID,
                f"{kind} roster entry must name {prefix}<id>, got {actor_id!r}",
            )
        footprint = _footprint(kind, entry.get("size"), size_footprint)
        away = anchors["enemy" if group == "party" else "party"]
        cell, consumed = _next_cell(
            cells[group], cursor[group], footprint, occupied, width, height, away,
        )
        if cell is None:
            overflow.append(actor_id)
            continue
        cursor[group] = consumed
        occupied.update(
            (cell[0] + dx, cell[1] + dy)
            for dx in range(footprint[0]) for dy in range(footprint[1])
        )
        token_id = _token_id(kind, actor_id[len(prefix):], tokens)
        tokens[token_id] = _token_document(
            token_id=token_id,
            game_key=game_key,
            kind=kind,
            actor_key=actor_id[len(prefix):],
            display_name=str(entry.get("name") or actor_id[len(prefix):]),
            cell=cell,
            footprint=footprint,
            cell_pixels=cell_pixels,
            texture=entry.get("texture") if isinstance(entry.get("texture"), dict) else None,
        )
        placed.append({"actor_id": actor_id, "token_id": token_id, "cell": list(cell)})

    return {"tokens": tokens, "placed": placed, "overflow": overflow}


def _cells(raw: Any) -> list[tuple[int, int]]:
    cells: list[tuple[int, int]] = []
    for cell in raw or []:
        if isinstance(cell, (list, tuple)) and len(cell) >= 2:
            cells.append((int(cell[0]), int(cell[1])))
    return cells


def _anchor(cells: Sequence[tuple[int, int]]) -> tuple[int, int]:
    """The middle declared cell: the point the other side is measured from."""

    x = sum(cell[0] for cell in cells) / len(cells)
    y = sum(cell[1] for cell in cells) / len(cells)
    return (int(round(x)), int(round(y)))


def _footprint(
    kind: str, size: Any, size_footprint: Mapping[str, int],
) -> tuple[int, int]:
    """How many cells this actor occupies.  Only enemies carry a size code."""

    if kind != "enemy":
        return (1, 1)
    side = int(size_footprint.get(str(size or "").strip().lower(), 1) or 1)
    return (side, side)


def _next_cell(
    declared: Sequence[tuple[int, int]],
    cursor: int,
    footprint: tuple[int, int],
    occupied: set[tuple[int, int]],
    width: int,
    height: int,
    away_from: tuple[int, int],
) -> tuple[tuple[int, int] | None, int]:
    for offset in range(cursor, len(declared)):
        cell = declared[offset]
        if _fits(cell, footprint, occupied, width, height):
            return cell, offset + 1
    anchor = declared[-1]
    for cell in _rings(anchor, away_from, width, height, EXPAND_RINGS):
        if _fits(cell, footprint, occupied, width, height):
            return cell, cursor
    return None, cursor


def _fits(
    cell: tuple[int, int],
    footprint: tuple[int, int],
    occupied: set[tuple[int, int]],
    width: int,
    height: int,
) -> bool:
    x, y = cell
    if x < 0 or y < 0 or x + footprint[0] > width or y + footprint[1] > height:
        return False
    return all(
        (x + dx, y + dy) not in occupied
        for dx in range(footprint[0]) for dy in range(footprint[1])
    )


def _rings(
    anchor: tuple[int, int],
    away_from: tuple[int, int],
    width: int,
    height: int,
    radius: int,
) -> list[tuple[int, int]]:
    """Cells around ``anchor`` by growing Chebyshev ring, farthest-from-first.

    Ring order keeps the expansion adjacent to the spawn line instead of
    jumping; the sort inside a ring pushes the new arrivals away from the
    opposing side, which is what "widen the line backwards" looks like.
    """

    ax, ay = anchor
    ordered: list[tuple[int, int]] = []
    for ring in range(1, radius + 1):
        band: list[tuple[int, int]] = []
        for dy in range(-ring, ring + 1):
            for dx in range(-ring, ring + 1):
                if max(abs(dx), abs(dy)) != ring:
                    continue
                x, y = ax + dx, ay + dy
                if 0 <= x < width and 0 <= y < height:
                    band.append((x, y))
        band.sort(key=lambda cell: (-_chebyshev(cell, away_from), cell[1], cell[0]))
        ordered.extend(band)
    return ordered


def _chebyshev(left: tuple[int, int], right: tuple[int, int]) -> int:
    return max(abs(left[0] - right[0]), abs(left[1] - right[1]))


def _token_id(kind: str, raw: str, taken: Mapping[str, Any]) -> str:
    clean = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in str(raw or "")).strip("_")
    candidate = f"tok.{_TOKEN_PREFIX[kind]}.{clean[:48] or 'x'}"
    if candidate not in taken:
        return candidate
    suffix = 2
    while f"{candidate}.{suffix}" in taken:
        suffix += 1
    return f"{candidate}.{suffix}"


def _token_document(
    *,
    token_id: str,
    game_key: str,
    kind: str,
    actor_key: str,
    display_name: str,
    cell: tuple[int, int],
    footprint: tuple[int, int],
    cell_pixels: int,
    texture: dict[str, str] | None = None,
) -> dict[str, Any]:
    """One token in the one shape the scene contract accepts.

    The position is the *centre of the top-left cell* of the footprint: the
    scene reader divides by the cell size to get cells back, so a Large
    creature's anchor stays the cell its 2x2 block starts at.
    """

    return {
        "schema_version": 1,
        "kind": "token",
        "canonical_id": token_id,
        "actor_ref": {
            "source_kind": "game",
            "source_id": game_key,
            "kind": kind,
            "id": actor_key,
            "digest": "",
        },
        "position": {
            "x": cell[0] * cell_pixels + cell_pixels / 2,
            "y": cell[1] * cell_pixels + cell_pixels / 2,
            "elevation": 0.0,
            "level": 0,
        },
        "size": {"width": float(footprint[0]), "height": float(footprint[1])},
        "rotation": 0.0,
        # Only locally materialized portrait refs land here; None keeps the
        # board's circle/initials fallback until art is bound.
        "texture": dict(texture) if texture else None,
        "display": {"name": display_name[:80]},
        "disposition": 1 if kind in {"player", "companion"} else -1,
        "hidden": False,
        "locked": False,
    }


# ---- compilation ----------------------------------------------------------


def _request_night(request: Mapping[str, Any]) -> bool | None:
    """The night the request carries, or ``None`` when it never recorded one.

    A request written before M6b has no such key, and a hand-built one could
    carry anything; both read as "no clock was captured", which draws daylight.
    Coercing ``"false"`` or ``0`` to a boolean here would invent a time of day
    out of a truthiness test, so anything that is not a real boolean is dropped.
    """

    night = request.get("night")
    return night if isinstance(night, bool) else None


def compile_scene(
    geometry: Mapping[str, Any],
    *,
    scene_id: str,
    tokens: Mapping[str, Any] | None = None,
    night: bool | None = None,
) -> dict[str, Any]:
    """Build the scene document one map geometry describes, and validate it.

    Cell coordinates become pixels here and nowhere else; difficult cells stay
    in cells because the board carries cells.  The result goes through
    ``decode_tactical_scene_document`` before it is returned, so an invalid map
    fails at compile time instead of at the table.

    ``night`` is the darkness this scene starts with, and it comes from the
    stop the encounter was rolled at -- not from the map.  A map does not know
    what time it is; the field it used to carry was a constant that only ever
    reached a CSS opacity.  ``None`` means the stop recorded no clock, and the
    scene opens in daylight, which is what every pre-M6b save draws.
    """

    cells = geometry["cells"]
    width = int(cells["width"])
    height = int(cells["height"])
    pixels = int(cells["pixels"])
    document: dict[str, Any] = {
        "schema_version": 1,
        "kind": "scene",
        "canonical_id": scene_id,
        "display_name": str(geometry.get("display_name") or geometry.get("map_id") or ""),
        "background": {**dict(geometry["background"]), "digest": ""},
        # Offsets must stay zero: the board derives its column count from
        # ``width // cell_px`` and never reads the offset, so a non-zero offset
        # shifts the whole grid without moving the picture.
        "dimensions": {
            "width": width * pixels,
            "height": height * pixels,
            "padding": 0.0,
            "offset_x": 0,
            "offset_y": 0,
        },
        "grid": {
            "type": "square",
            "size": pixels,
            "scale": 1.0,
            "units": "ft",
            "color": "#6c8a9e",
            "alpha": 0.28,
            "distance": float(cells["feet"]),
        },
        "environment": {
            # 天色跟着停点走：掷出来是夜就是夜。地图定义里那个 ``darkness``
            # 不参与这里——它是 GM 手动调场景时的初始氛围值，不是地形事实，
            # 更不是"这张图永远 0.0"那种自认的时间。
            "darkness": 1.0 if night else 0.0,
            "global_illumination": False,
            "fog": {"exploration": False, "reset_policy": ""},
            "weather": "",
        },
        "placeables": {
            "tokens": dict(tokens or {}),
            "walls": {
                wall["id"]: _wall_document(wall) for wall in geometry.get("walls") or []
            },
        },
        # Static terrain is a ruling fact, so it lives in flags: ``regions`` is
        # declared opaque and never interpreted by generic code.
        "flags": {
            "dnd2024": {
                "board_terrain": {
                    "difficult": [list(cell) for cell in geometry.get("difficult") or []],
                    **_obscured_flag(geometry.get("obscured")),
                    **_deep_water_flag(geometry.get("deep_water")),
                },
                "wilderness_variant": {
                    "terrain": str(geometry.get("terrain") or ""),
                    "map_id": str(geometry.get("map_id") or ""),
                    "occurrence_id": str(geometry.get("occurrence_id") or ""),
                },
            },
        },
    }
    try:
        return dict(decode_tactical_scene_document(document))
    except TacticalSceneContractError as exc:
        raise EncounterMapError(CODE_SCENE_INVALID, f"{exc.code}: {exc.detail}") from exc


def _deep_water_flag(raw: Any) -> dict[str, Any]:
    """The deep-water list to store in ``flags``, or nothing at all.

    Absent rather than ``[]`` for a map with no lake, for the same reason the
    obscurement block is absent: an empty list is a claim ("this map has no deep
    water"), and a map that never mentioned water made no such claim.  Shallow
    water is not here at all -- it was folded into ``difficult`` upstream,
    because on the board the two cost a walker exactly the same.
    """

    if not isinstance(raw, Iterable) or isinstance(raw, (str, bytes)):
        return {}
    points = [list(cell) for cell in raw]
    return {"deep_water": points} if points else {}


def _obscured_flag(raw: Any) -> dict[str, Any]:
    """The obscurement block to store in ``flags``, or nothing at all.

    Absent rather than ``{}`` for a map that marks none -- the same claim
    ``board.terrain`` makes, one layer up.  A level whose cell list is empty is
    dropped for the same reason: writing ``"lightly": []`` says "this map has
    no lightly obscured ground", which is not what a map that never mentioned
    the level said.
    """

    if not isinstance(raw, Mapping):
        return {}
    block: dict[str, list[list[Any]]] = {}
    for level, cells in raw.items():
        if not isinstance(cells, Iterable) or isinstance(cells, (str, bytes)):
            continue
        points = [list(cell) for cell in cells]
        if points:
            block[str(level)] = points
    return {"obscured": block} if block else {}


def _wall_document(wall: Mapping[str, Any]) -> dict[str, Any]:
    door, door_state = _DOOR_CODES.get(str(wall.get("door") or "none"), (0, 0))
    blocks_move = bool(wall.get("move", True))
    blocks_sight = bool(wall.get("sight", True))
    return {
        "schema_version": 1,
        "kind": "wall",
        "canonical_id": f"wall.{wall['id']}",
        "endpoints": {
            "x0": float(wall["x1"]),
            "y0": float(wall["y1"]),
            "x1": float(wall["x2"]),
            "y1": float(wall["y2"]),
        },
        "direction": 0,
        "door": door,
        "door_state": door_state,
        "restrictions": {
            "move": WALL_BLOCKS if blocks_move else WALL_OPEN,
            "sight": WALL_BLOCKS if blocks_sight else WALL_OPEN,
            # Sound and light follow the two channels the definition names; a
            # wall that stops movement and not sight is a window, and one that
            # stops nothing is not a wall at all.
            "sound": WALL_BLOCKS if blocks_move else WALL_OPEN,
            "light": WALL_BLOCKS if blocks_sight else WALL_OPEN,
        },
    }


# ---- rosters --------------------------------------------------------------


def encounter_rosters(instance: Any, request: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """The three rosters a pending encounter request can name.

    Players come from the save, companions from the ruleset party state, enemies
    from the request itself (already validated when it was written).  The combat
    view is deliberately not read: it only exists once a fight has started, and
    this scene is what the fight starts *from*.
    """

    players = getattr(instance, "players", None) or {}
    party = [
        {
            "actor_id": f"player:{uid}",
            "name": str((info or {}).get("character_name") or uid),
            "texture": player_portrait_texture(instance, str(uid)),
        }
        for uid, info in sorted(players.items())
    ]

    state = ruleset_runtime.read_state(instance)
    party_state = state.get("party") if isinstance(state, dict) else None
    raw_companions = party_state.get("companions") if isinstance(party_state, dict) else None
    companions = [
        {
            "actor_id": f"companion:{companion_id}",
            "name": str((companion or {}).get("name") or companion_id),
            "texture": portrait_asset_ref(companion.get("portrait")),
        }
        for companion_id, companion in sorted((raw_companions or {}).items())
        if isinstance(companion, dict) and companion.get("active", True)
    ]

    enemies: list[dict[str, Any]] = []
    for enemy in request.get("enemies") or []:
        if not isinstance(enemy, Mapping):
            continue
        enemy_id = str(enemy.get("id") or "")
        if not enemy_id:
            continue
        enemies.append({
            "actor_id": f"enemy:{enemy_id}",
            "name": str(enemy.get("name") or enemy_id),
            "size": str(enemy.get("size") or ""),
            "texture": npc_portrait_texture(instance, enemy_id),
        })
    return {"party": party, "companions": companions, "enemies": enemies}


# ---- preparation ----------------------------------------------------------


async def prepare_encounter_map(
    dependencies: EncounterMapDependencies,
    game_key: str,
    viewer: Viewer,
    *,
    activate: bool = False,
    allow_procedural: bool = False,
) -> dict[str, Any]:
    """Create (or find) the tactical scene a pending wilderness encounter uses.

    ``activate=False`` is the default because the usual caller starts the fight
    right after: the board is pointed at by ``scene_ref`` and the party's own
    exploration scene is never taken away.  ``activate=True`` is for the case
    where the players must see the picture before anything happens; it records
    the scene it displaced so the caller can put it back.

    When ``allow_procedural=True`` and no preset wilderness map is available
    (or the pending encounter omitted ``terrain``), a deterministic procedural
    battlemap is generated as a fallback so grid combat still gets a playable
    board with all party, companion and enemy tokens placed.

    Nothing here starts combat.  The scene is created atomically: either the
    whole picture, its walls and its tokens are stored, or the save is
    untouched.
    """

    if not viewer.is_gm:
        return _error("tactical_scene_forbidden")
    instance = dependencies.get_instance(game_key)
    if instance is None:
        return _error("tactical_scene_not_found")

    request = dependencies.encounter_request(instance)
    if not isinstance(request, Mapping) or str(request.get("status") or "") != "pending":
        return _error(CODE_NO_REQUEST)
    terrain = str(request.get("terrain") or "").strip()
    if not terrain and not allow_procedural:
        return _error(CODE_TERRAIN_MISSING)

    # The encounter's own identity, never a fresh uuid: this is what makes a
    # retry hit the same scene instead of a second copy of the same ambush.
    occurrence_id = str(request.get("encounter_instance_id") or "").strip()
    if not occurrence_id:
        occurrence_id = f"{terrain or 'encounter'}:{int(request.get('round') or 0)}"

    is_procedural = False
    theme_name = ""
    try:
        geometry = (
            dependencies.wilderness_map(
                instance, terrain, occurrence_id, str(getattr(instance, "language", "") or ""),
            )
            if terrain
            else None
        )
        roster = encounter_rosters(instance, request)
        if geometry is None:
            if not allow_procedural:
                return _error(CODE_NOT_FOUND)
            is_procedural = True
            narrative = module_hooks.narrative_view(instance) or {}
            scene_text = str(narrative.get("scene") or "").strip()
            theme_name = infer_theme(scene_text, terrain)
            scene_id = procedural_scene_id_for(theme_name, occurrence_id)
            night = _request_night(request) is True
            ambush = bool(request.get("ambush"))
            document = dict(generate_procedural_battlemap(
                game_key=game_key,
                scene_id=scene_id,
                theme=theme_name,
                scene_text=scene_text,
                terrain=terrain,
                title=scene_text or theme_name,
                seed=occurrence_id,
                party=roster["party"],
                companions=roster["companions"],
                enemies=roster["enemies"],
                ambush=ambush,
                night=night,
            ))
            variant_id = f"procedural:{theme_name}"
            token_count = len((document.get("placeables") or {}).get("tokens") or {})
        else:
            scene_id = scene_id_for(terrain, occurrence_id)
            placement = place_encounter_actors(
                game_key=game_key,
                spawns=geometry["spawns"],
                width=int(geometry["cells"]["width"]),
                height=int(geometry["cells"]["height"]),
                cell_pixels=int(geometry["cells"]["pixels"]),
                size_footprint=geometry.get("size_footprint") or {},
                party=roster["party"],
                companions=roster["companions"],
                enemies=roster["enemies"],
            )
            if placement["overflow"]:
                raise EncounterMapError(
                    CODE_SPAWN_TOO_SMALL,
                    f"{len(placement['overflow'])} actor(s) do not fit the spawn areas",
                )
            document = compile_scene(
                geometry, scene_id=scene_id, tokens=placement["tokens"],
                night=_request_night(request),
            )
            variant_id = str(geometry.get("map_id") or "")
            token_count = len(placement["tokens"])
    except (EncounterMapError, TacticalSceneContractError) as exc:
        code = exc.code if isinstance(exc, EncounterMapError) else CODE_SCENE_INVALID
        return _error(code)

    async with instance.authoritative_write() as entered:
        if not entered:
            return _error("rewrite_in_progress")
        # Re-read after the write gate: a reload between the two reads means this
        # lock belongs to an instance the save no longer owns.
        current: Any = dependencies.get_instance(game_key)
        if current is not instance:
            return _error("stale_run")
        async with instance._lock:
            try:
                before = tactical_scene.snapshot(instance)
                expected = tactical_scene.revision(instance)
                existing = tactical_scene.scenes(instance).get(scene_id)
            except ModuleStateError:
                return _error("tactical_scene_invalid_payload")

            if isinstance(existing, dict):
                if not _same_scene(document, existing):
                    return _error(CODE_SCENE_CONFLICT)
                return {
                    "ok": True,
                    "scene_id": scene_id,
                    "variant": variant_id,
                    "token_count": token_count,
                    "activated": tactical_scene.active_scene_ref(instance) == scene_id,
                    "idempotent": True,
                    "procedural": is_procedural,
                    **({"theme": theme_name} if theme_name else {}),
                    "scene": project_tactical_scene_gm(existing),
                }

            if activate:
                previous = tactical_scene.active_scene_ref(instance)
                if isinstance(previous, str) and previous and previous != scene_id:
                    if is_procedural:
                        document["flags"]["diceframe"]["procedural_battlemap"]["previous_active"] = previous
                    else:
                        document["flags"]["dnd2024"]["wilderness_variant"]["previous_active"] = previous

            try:
                created = tactical_scene.apply_op(
                    instance,
                    {"kind": "tactical_scene_create", "scene": document},
                    expected_revision=expected,
                )
                summary = created
                if activate:
                    summary = tactical_scene.apply_op(
                        instance,
                        {"kind": "tactical_scene_set_active", "scene_id": scene_id},
                        expected_revision=int(created["revision"]),
                    )
            except TacticalSceneOpError as exc:
                tactical_scene.restore(instance, before)
                return _error(exc.code)
            try:
                await dependencies.save_instance(instance)
            except asyncio.CancelledError:
                tactical_scene.restore(instance, before)
                raise
            except Exception:
                tactical_scene.restore(instance, before)
                return _error("save_failed")

    if dependencies.notify_scene_changed is not None:
        await dependencies.notify_scene_changed(
            game_key, instance, summary, tactical_scene.scenes(instance).get(scene_id),
        )
    return {
        "ok": True,
        "scene_id": scene_id,
        "variant": variant_id,
        "token_count": token_count,
        "activated": activate,
        "idempotent": False,
        "procedural": is_procedural,
        **({"theme": theme_name} if theme_name else {}),
        "scene": project_tactical_scene_gm(document),
    }


async def prepare_procedural_encounter_map(
    dependencies: EncounterMapDependencies,
    game_key: str,
    viewer: Viewer,
    *,
    activate: bool = False,
) -> dict[str, Any]:
    """Prepare the pending encounter map, falling back to a procedural map."""

    return await prepare_encounter_map(
        dependencies, game_key, viewer, activate=activate, allow_procedural=True,
    )


def _alive_enemy_flag(enemy: Mapping[str, Any]) -> bool:
    raw_hp = enemy.get("hp")
    if raw_hp is None:
        return True
    try:
        return int(raw_hp) > 0
    except (TypeError, ValueError):
        return True


def _collect_procedural_enemies(
    instance: Any,
    explicit_enemies: Any,
) -> list[dict[str, Any]]:
    if isinstance(explicit_enemies, Sequence) and not isinstance(explicit_enemies, (str, bytes)):
        out: list[dict[str, Any]] = []
        for idx, item in enumerate(explicit_enemies):
            if not isinstance(item, Mapping):
                continue
            eid = str(item.get("id") or item.get("actor_id") or f"enemy_{idx + 1}").strip()
            if eid.startswith("enemy:"):
                eid = eid[len("enemy:"):]
            if not eid:
                eid = f"enemy_{idx + 1}"
            out.append({
                "actor_id": f"enemy:{eid}",
                "name": str(item.get("name") or eid).strip()[:80],
                "size": str(item.get("size") or "").strip(),
            })
        return out
    state = ruleset_runtime.read_state(instance)
    pending = state.get("encounter_request") if isinstance(state, dict) else None
    if isinstance(pending, Mapping) and str(pending.get("status") or "") == "pending":
        raw_pending = pending.get("enemies") or []
        if isinstance(raw_pending, list) and raw_pending:
            return encounter_rosters(instance, pending)["enemies"]
    roster_out: list[dict[str, Any]] = []
    for idx, enemy in enumerate(module_hooks.combat_roster(instance)):
        if not isinstance(enemy, Mapping) or not _alive_enemy_flag(enemy):
            continue
        eid = str(enemy.get("id") or enemy.get("name") or f"enemy_{idx + 1}").strip()
        roster_out.append({
            "actor_id": f"enemy:{eid}",
            "name": str(enemy.get("name") or eid).strip()[:80],
            "size": str(enemy.get("size") or "").strip(),
        })
    return roster_out


async def generate_procedural_scene(
    *,
    get_instance: Callable[[str], Any | None],
    save_instance: Callable[[Any], Awaitable[None]],
    game_key: str,
    viewer: Viewer,
    theme: str | None = None,
    genre: str | None = None,
    seed: int | str | None = None,
    title: str = "",
    ambush: bool = False,
    night: bool | None = None,
    one_room: bool = False,
    enemies: Any = None,
    activate: bool = True,
    notify_scene_changed: SceneNotifier | None = None,
) -> dict[str, Any]:
    """Generate and persist a deterministic procedural battlemap for a GM request."""

    if not viewer.is_gm:
        return _error("tactical_scene_forbidden")
    instance = get_instance(game_key)
    if instance is None:
        return _error("tactical_scene_not_found")

    narrative = module_hooks.narrative_view(instance) or {}
    scene_text = str(narrative.get("scene") or "").strip()
    state = ruleset_runtime.read_state(instance)
    pending = state.get("encounter_request") if isinstance(state, dict) else None
    pending_terrain = (
        str(pending.get("terrain") or "").strip()
        if isinstance(pending, Mapping) and str(pending.get("status") or "") == "pending"
        else ""
    )
    resolved_night = (
        night
        if isinstance(night, bool)
        else (_request_night(pending) is True if isinstance(pending, Mapping) else False)
    )
    resolved_title = str(title or scene_text or "").strip()[:120]
    explicit_theme = str(theme or "").strip().lower()
    if explicit_theme and explicit_theme in MAP_THEMES:
        resolved_theme = explicit_theme
    else:
        terrain_hint = str(theme or pending_terrain)
        resolved_theme = infer_theme(resolved_title, terrain_hint)
        if resolved_theme == "field" and scene_text and scene_text != resolved_title:
            resolved_theme = infer_theme(scene_text, terrain_hint)

    if seed is None or (isinstance(seed, str) and not seed.strip()):
        seed_u32 = uuid.uuid4().int & 0xFFFFFFFF
    else:
        seed_u32 = normalize_seed(seed, f"{game_key}:{resolved_theme}")

    scene_id = f"proc.{resolved_theme}.{uuid.uuid4().hex[:8]}"
    rosters = encounter_rosters(instance, {})
    enemy_list = _collect_procedural_enemies(instance, enemies)

    async with instance.authoritative_write() as entered:
        if not entered:
            return _error("rewrite_in_progress")
        current = get_instance(game_key)
        if current is None or current is not instance:
            return _error("stale_run")
        async with instance._lock:
            try:
                before = tactical_scene.snapshot(instance)
                expected = tactical_scene.revision(instance)
                previous = tactical_scene.active_scene_ref(instance) if activate else ""
            except ModuleStateError:
                return _error("tactical_scene_invalid_payload")

            try:
                document = dict(generate_procedural_battlemap(
                    game_key=game_key,
                    scene_id=scene_id,
                    theme=resolved_theme,
                    genre=genre,
                    scene_text=scene_text,
                    terrain=pending_terrain,
                    title=resolved_title or resolved_theme,
                    seed=seed_u32,
                    party=rosters["party"],
                    companions=rosters["companions"],
                    enemies=enemy_list,
                    ambush=bool(ambush),
                    night=bool(resolved_night),
                    one_room=bool(one_room),
                    previous_active=str(previous or "") if activate and previous != scene_id else "",
                ))
            except TacticalSceneContractError:
                return _error(CODE_SCENE_INVALID)

            try:
                created = tactical_scene.apply_op(
                    instance,
                    {"kind": "tactical_scene_create", "scene": document},
                    expected_revision=expected,
                )
                summary = created
                if activate:
                    summary = tactical_scene.apply_op(
                        instance,
                        {"kind": "tactical_scene_set_active", "scene_id": scene_id},
                        expected_revision=int(created["revision"]),
                    )
            except TacticalSceneOpError as exc:
                tactical_scene.restore(instance, before)
                return _error(exc.code)
            try:
                await save_instance(instance)
            except asyncio.CancelledError:
                tactical_scene.restore(instance, before)
                raise
            except Exception:
                tactical_scene.restore(instance, before)
                return _error("save_failed")

    stored = tactical_scene.scenes(instance).get(scene_id) or document
    if notify_scene_changed is not None:
        await notify_scene_changed(game_key, instance, summary, stored)
    token_count = len((document.get("placeables") or {}).get("tokens") or {})
    return {
        "ok": True,
        "scene_id": scene_id,
        "revision": int(summary["revision"]),
        "theme": resolved_theme,
        "seed": seed_u32,
        "token_count": token_count,
        "activated": bool(activate),
        "scene": project_tactical_scene_gm(stored),
    }


def _same_scene(document: Mapping[str, Any], existing: Mapping[str, Any]) -> bool:
    """Whether two documents describe the same scene, ignoring write metadata.

    ``revision`` counts writes and ``previous_active`` records what one write
    displaced; neither changes what the table sees, so a retry that produced a
    byte-identical scene must not be reported as a conflict.
    """

    return _comparable(document) == _comparable(existing)


def _comparable(document: Mapping[str, Any]) -> dict[str, Any]:
    copy = deepcopy(dict(document))
    copy.pop("revision", None)
    flags = copy.get("flags")
    if isinstance(flags, dict):
        scope = flags.get("dnd2024")
        if isinstance(scope, dict):
            variant = scope.get("wilderness_variant")
            if isinstance(variant, dict):
                variant.pop("previous_active", None)
        df_scope = flags.get("diceframe")
        if isinstance(df_scope, dict):
            proc = df_scope.get("procedural_battlemap")
            if isinstance(proc, dict):
                proc.pop("previous_active", None)
    return copy


__all__ = [
    "EncounterMapDependencies",
    "EncounterMapError",
    "EXPAND_RINGS",
    "SceneNotifier",
    "compile_scene",
    "encounter_rosters",
    "generate_procedural_scene",
    "place_encounter_actors",
    "prepare_encounter_map",
    "prepare_procedural_encounter_map",
    "procedural_scene_id_for",
    "scene_id_for",
]

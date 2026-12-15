"""Wilderness tactical map declarations and grid geometry."""

from .tactical_map import (
    CELL_FEET,
    CELL_PIXELS,
    SIZE_CELLS,
    SIZE_FOOTPRINT,
    TacticalMapDeclarationError,
    choose_variant,
    expand_scene_geometry,
    tactical_map_rows,
    validate_tactical_maps,
    wilderness_geometry,
    wilderness_map_scene,
)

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

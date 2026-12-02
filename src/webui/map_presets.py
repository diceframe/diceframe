"""Built-in visual presets for the location map.

Presets provide only a background and a default viewport. Locations still come
from the current Lorebook or a declarative map package, so existing saves do
not need a location-data migration.

A rule or world selects a broad visual theme through its own
``map_preset`` metadata.  This module owns only the generic presets and a
neutral fallback; concrete rule ids are never branched on here.
"""

from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re
from typing import Any

from src.localization.messages import t

_TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "templates"
_TEMPLATE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

_PRESETS = {
    "fantasy": {"asset_id": "fantasy-region-v1"},
    "occult": {"asset_id": "occult-town-v1"},
    "cyber": {"asset_id": "cyber-city-v1"},
}


@lru_cache(maxsize=64)
def _read_template(kind: str, template_id: str) -> dict[str, Any]:
    template_id = str(template_id or "").strip()
    if kind not in {"rules", "worlds"} or not _TEMPLATE_ID_RE.match(template_id):
        return {}
    base_dir = (_TEMPLATES_DIR / kind).resolve()
    path = (base_dir / f"{template_id}.json").resolve()
    if not path.is_relative_to(base_dir):
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _declared_preset(template: dict[str, Any]) -> str:
    theme = str(template.get("map_preset") or "").strip().lower()
    return theme if theme in _PRESETS else ""


def _rule_theme(rule_id: str, *, _seen: frozenset[str] = frozenset()) -> str:
    clean_id = str(rule_id or "").strip()
    if not clean_id or clean_id in _seen:
        return ""
    template = _read_template("rules", clean_id)
    theme = _declared_preset(template)
    if theme:
        return theme
    parent = str(template.get("extends") or "").strip()
    if parent:
        return _rule_theme(parent, _seen=_seen | {clean_id})
    return ""


def _world_theme(world_id: str) -> str:
    world = _read_template("worlds", world_id)
    theme = _declared_preset(world)
    if theme:
        return theme
    return _rule_theme(str(world.get("default_rule") or ""))


def _preset_text(theme: str, field: str) -> str:
    return t(f"webui.map_presets.{theme}_{field}")


def builtin_map_preset(world_id: str, rule_id: str = "") -> dict[str, Any] | None:
    """Return the read-only visual preset recommended for a world and rule."""

    theme = _rule_theme(rule_id) or _world_theme(world_id)
    return _preset_for_theme(theme)


def builtin_map_preset_by_asset(asset_id: str) -> dict[str, Any] | None:
    """Return one built-in preset by its stable asset ID."""

    theme = next(
        (key for key, value in _PRESETS.items() if value["asset_id"] == str(asset_id or "")),
        "",
    )
    return _preset_for_theme(theme)


def builtin_map_options() -> list[dict[str, str]]:
    """Return the three user-selectable built-in visual themes."""

    return [
        {
            "id": value["asset_id"],
            "name": _preset_text(theme, "name"),
            "description": _preset_text(theme, "description"),
            "url": f"/v2-assets/ui/maps/{value['asset_id']}.webp",
        }
        for theme, value in _PRESETS.items()
    ]


def _preset_for_theme(theme: str) -> dict[str, Any] | None:
    preset = _PRESETS.get(theme)
    if not preset:
        return None

    asset_id = preset["asset_id"]
    name = _preset_text(theme, "name")
    return {
        "id": f"builtin:map:{asset_id}",
        "source_id": asset_id,
        "name": name,
        "description": _preset_text(theme, "description"),
        "mode": "graph",
        "plugin_id": "",
        "plugin_name": "DiceFrame",
        "background": {
            "id": asset_id,
            "ref": f"builtin:scene:{asset_id}",
            "name": name,
            "url": f"/v2-assets/ui/maps/{asset_id}.webp",
        },
        "default_view": {"x": 0, "y": 0, "zoom": 1},
    }

"""Lightweight owner UI preference persistence (data/ui_preferences.json).

Stores purely visual / ergonomics preferences (dock side, ornaments, motion
level, badge style, completed tour IDs, setup timestamp). Never affects game
mechanics or AI provider credentials.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger("trpg")

_VALID_DOCK_SIDES = frozenset({"left", "right"})
_VALID_MOTION_LEVELS = frozenset({"full", "low"})
_VALID_BADGE_STYLES = frozenset({"emblem", "illustrated"})
_DOCK_WIDTH_MIN = 280
_DOCK_WIDTH_MAX = 560

DEFAULT_UI_PREFERENCES: dict[str, Any] = {
    "dock_side": "left",
    "dock_width": 340,
    "ornaments_enabled": True,
    "motion_level": "full",
    "badge_style": "emblem",
    "completed_tours": [],
    "setup_wizard_done_at": "",
}

ALLOWED_KEYS = frozenset(DEFAULT_UI_PREFERENCES.keys())


def _preferences_path(data_dir: Path) -> Path:
    return Path(data_dir) / "ui_preferences.json"


def _sanitize_completed_tours(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        raise ValueError("completed_tours must be a list of strings")
    result: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            raise ValueError("completed_tours entries must be strings")
        token = item.strip()[:64]
        if token and token not in seen:
            seen.add(token)
            result.append(token)
        if len(result) >= 32:
            break
    return result


def validate_ui_preferences_patch(raw: Any) -> dict[str, Any]:
    """Validate and normalize a partial UI preferences payload."""
    if not isinstance(raw, dict):
        raise ValueError("preferences payload must be a JSON object")
    unknown = set(raw.keys()) - ALLOWED_KEYS
    if unknown:
        raise ValueError(f"unsupported ui preference keys: {', '.join(sorted(unknown))}")

    patch: dict[str, Any] = {}
    if "dock_side" in raw:
        val = raw["dock_side"]
        if val not in _VALID_DOCK_SIDES:
            raise ValueError("dock_side must be 'left' or 'right'")
        patch["dock_side"] = val
    if "dock_width" in raw:
        val = raw["dock_width"]
        if isinstance(val, bool) or not isinstance(val, int) or not (_DOCK_WIDTH_MIN <= val <= _DOCK_WIDTH_MAX):
            raise ValueError(f"dock_width must be an integer between {_DOCK_WIDTH_MIN} and {_DOCK_WIDTH_MAX}")
        patch["dock_width"] = val
    if "ornaments_enabled" in raw:
        val = raw["ornaments_enabled"]
        if not isinstance(val, bool):
            raise ValueError("ornaments_enabled must be a boolean")
        patch["ornaments_enabled"] = val
    if "motion_level" in raw:
        val = raw["motion_level"]
        if val not in _VALID_MOTION_LEVELS:
            raise ValueError("motion_level must be 'full' or 'low'")
        patch["motion_level"] = val
    if "badge_style" in raw:
        val = raw["badge_style"]
        if val not in _VALID_BADGE_STYLES:
            raise ValueError("badge_style must be 'emblem' or 'illustrated'")
        patch["badge_style"] = val
    if "completed_tours" in raw:
        patch["completed_tours"] = _sanitize_completed_tours(raw["completed_tours"])
    if "setup_wizard_done_at" in raw:
        val = raw["setup_wizard_done_at"]
        if not isinstance(val, str):
            raise ValueError("setup_wizard_done_at must be a string")
        patch["setup_wizard_done_at"] = val.strip()[:64]
    return patch


def read_ui_preferences(data_dir: Path) -> dict[str, Any]:
    """Read stored UI preferences with safe defaults on missing/corrupted file."""
    path = _preferences_path(data_dir)
    merged = {**DEFAULT_UI_PREFERENCES, "completed_tours": list(DEFAULT_UI_PREFERENCES["completed_tours"])}
    if not path.is_file():
        return merged
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            known_only = {k: v for k, v in raw.items() if k in ALLOWED_KEYS}
            merged.update(validate_ui_preferences_patch(known_only))
    except Exception:  # noqa: BLE001 - corrupted local preference file should not break UI
        logger.warning("Failed to read %s; falling back to defaults", path, exc_info=True)
    return merged


def write_ui_preferences(data_dir: Path, patch: dict[str, Any]) -> dict[str, Any]:
    """Merge a validated partial update and atomically persist ui_preferences.json."""
    normalized = validate_ui_preferences_patch(patch)
    current = read_ui_preferences(data_dir)
    updated = {**current, **normalized}
    path = _preferences_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(updated, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(path)
    return updated

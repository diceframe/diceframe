"""Selectable casting-time modes primitive (Plant Growth Overgrowth / Enrichment).

Pure leaf: imports only ``..timeunits``.  A spell whose catalogue ``casting_time``
offers alternative named modes (``Action (Overgrowth) or 8 hours (Enrichment)``)
cannot be scheduled by parsing that composite string directly.  This module maps
the closed set of declared modes to canonical single casting-time expressions and
validates the caller's explicit ``casting_time_mode`` pick on ``payload``.  No
default is ever guessed: mode-bearing casts without an explicit mode fail closed.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..timeunits import casting_time_to_seconds

CASTING_TIME_MODES: dict[str, dict[str, dict[str, str]]] = {
    "plant_growth": {
        "overgrowth": {"casting_time": "Action"},
        "enrichment": {"casting_time": "8 hours"},
    },
}


def has_casting_time_modes(spell_id: str) -> bool:
    """Whether the bare spell id declares selectable casting time modes."""

    return bool(CASTING_TIME_MODES.get(str(spell_id)))


def selected_mode_id(payload: Mapping[str, Any]) -> str:
    """Extract a string ``casting_time_mode`` from ``payload`` (else ``""``)."""

    raw = payload.get("casting_time_mode")
    return raw.strip() if isinstance(raw, str) else ""


def casting_time_mode_refusal(
    spell_id: str, payload: Mapping[str, Any],
) -> tuple[str, str] | None:
    """Validate the ``casting_time_mode`` parameter for a spell, or ``None``."""

    modes = CASTING_TIME_MODES.get(spell_id) or {}
    raw = payload.get("casting_time_mode")
    if not modes:
        if raw is not None and raw != "":
            return (
                "casting_time_mode_not_allowed",
                "this spell does not take a casting_time_mode",
            )
        return None
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return (
            "casting_time_mode_required",
            "choose one declared casting time mode for this spell",
        )
    if not isinstance(raw, str) or raw.strip() not in modes:
        return (
            "casting_time_mode_invalid",
            "casting_time_mode is not one of the spell's declared modes",
        )
    return None


def mode_casting_time(spell_id: str, payload: Mapping[str, Any]) -> str:
    """Canonical casting-time expression of the chosen mode (else ``""``)."""

    mode_id = selected_mode_id(payload)
    spec = (CASTING_TIME_MODES.get(spell_id) or {}).get(mode_id)
    return str(spec["casting_time"]) if spec else ""


def field_casting_time_seconds(
    spell_id: str, catalog_casting_time: str, payload: Mapping[str, Any],
) -> int | None:
    """World-clock casting seconds for this spell under the payload's mode."""

    if has_casting_time_modes(spell_id):
        text = mode_casting_time(spell_id, payload)
        return casting_time_to_seconds(text) if text else None
    return casting_time_to_seconds(catalog_casting_time)


def _combat_casting_time_ok(text: str) -> bool:
    seconds = casting_time_to_seconds(text)
    head = text.split(",", 1)[0].strip().lower()
    return bool(
        seconds is not None and 0 < seconds <= 6
        and (head.startswith("action") or head.startswith("bonus action"))
    )


def casting_time_mode_rows(
    spell_id: str, *, combat_only: bool = False,
) -> list[dict[str, Any]]:
    """Projected mode rows for V3 dropdowns (only valid parsed durations)."""

    rows: list[dict[str, Any]] = []
    for mode_id, spec in (CASTING_TIME_MODES.get(spell_id) or {}).items():
        text = str(spec["casting_time"])
        if combat_only and not _combat_casting_time_ok(text):
            continue
        seconds = casting_time_to_seconds(text)
        if seconds is None or seconds <= 0:
            continue
        rows.append({
            "id": mode_id, "casting_time": text, "time_cost_seconds": seconds,
        })
    return rows


def combat_mode_refusal(
    spell_id: str, payload: Mapping[str, Any],
) -> tuple[str, str] | None:
    """Combat-side mode validation; None means mode rules are satisfied."""

    base = casting_time_mode_refusal(spell_id, payload)
    if base is not None:
        return base
    if not has_casting_time_modes(spell_id):
        return None
    if not _combat_casting_time_ok(mode_casting_time(spell_id, payload)):
        return (
            "adjudication_casting_time_not_available_in_combat",
            "this casting time mode is not available in combat",
        )
    return None


def casting_time_mode_declaration(
    spell_id: str, payload: Mapping[str, Any],
) -> dict[str, str] | None:
    """Server-authored GM declaration row naming the chosen casting mode."""

    if not has_casting_time_modes(spell_id):
        return None
    mode_id = selected_mode_id(payload)
    text = mode_casting_time(spell_id, payload)
    if not text:
        return None
    return {"kind": "casting_time", "label": f"{mode_id} ({text})"}


__all__ = [
    "CASTING_TIME_MODES",
    "casting_time_mode_declaration",
    "casting_time_mode_refusal",
    "casting_time_mode_rows",
    "combat_mode_refusal",
    "field_casting_time_seconds",
    "has_casting_time_modes",
    "mode_casting_time",
    "selected_mode_id",
]

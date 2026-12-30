"""Optional companion payloads carried on a single item activation effect.

Kept in a leaf module (only ``items.errors``) so ``items.activation`` can stay
under the 1500-line hotspot ceiling and never close an import cycle with
``combat.catalog``.  A composite declaration still has exactly one ``effect``
mapping and one ``mode`` -- readers that project ``effect.mode`` see the primary
effect and keep working unchanged.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .errors import ItemActivationError


def condition_id_code(value: Any, allowed: Iterable[str] | None) -> str:
    """Validate one ``activation.effect.condition`` id against ``allowed``."""

    if not isinstance(value, str) or not value:
        raise ItemActivationError("activation.effect.condition must be a condition id")
    if allowed is not None and value not in frozenset(allowed):
        raise ItemActivationError(f"unknown condition: {value!r}")
    return value


def flat_temp_hp_grant(value: Any, *, label: str) -> int:
    """A positive integer temporary-HP amount (booleans are not integers)."""

    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ItemActivationError(f"{label} must be a positive integer")
    return value


def condition_temp_hp_grant(effect: Mapping[str, Any]) -> int | None:
    """Validate the optional ``temp_hp`` payload on a ``condition`` effect."""

    if "temp_hp" not in effect:
        return None
    return flat_temp_hp_grant(
        effect.get("temp_hp"), label="activation.effect.temp_hp",
    )

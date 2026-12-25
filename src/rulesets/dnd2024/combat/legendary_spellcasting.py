"""Derived facts for a legendary spellcasting option (LA-S2).

A legendary spellcasting option prints only the spell id plus the casting
numbers it reproduces (ability / save DC / attack bonus / slot level).  The
validation mixin, projection row, automatic choice and settlement all ask the
same questions about that profile -- is the spell in the deterministic effect
catalog, does it use the cast window, what slot level, does it still need a
printed DC or attack bonus -- so those answers live in this leaf module.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .spell_shapes import Window, shape_of
from .spellcasting_intent import (
    spellcasting_numeric_blocker,
    spellcasting_slot_level,
)

BLOCKED_NOT_AUTOMATED = "not_automated"
BLOCKED_MISSING_SAVE_DC = "missing_save_dc"
BLOCKED_MISSING_ATTACK_BONUS = "missing_attack_bonus"


def legendary_spellcasting_entry(effect: Mapping[str, Any]) -> dict[str, Any]:
    """The spell-listing entry equivalent of a legendary option's effect."""

    entry: dict[str, Any] = {"spell": str(effect.get("spell") or "")}
    slot_level = effect.get("slot_level")
    if slot_level is not None:
        entry["slot_level"] = slot_level
    target_scope = effect.get("target_scope")
    if target_scope is not None:
        entry["target_scope"] = str(target_scope)
    return entry


@dataclass(frozen=True)
class LegendarySpellProfile:
    entry: Mapping[str, Any]
    spell: Mapping[str, Any] | None
    spell_effect: Mapping[str, Any] | None
    shape: Any
    slot_level: int | None

    @property
    def automated(self) -> bool:
        return (
            isinstance(self.spell, Mapping)
            and isinstance(self.spell_effect, Mapping)
            and self.shape is not None
            and self.shape.window is Window.CAST
            and self.slot_level is not None
        )

    @property
    def spell_ref(self) -> str:
        return f"spell:{self.entry['spell']}"


def legendary_spellcasting_profile(
    engine: Any, effect: Mapping[str, Any],
) -> LegendarySpellProfile:
    entry = legendary_spellcasting_entry(effect)
    spell_id = str(entry["spell"])
    spell = engine.spells.get(f"spell:{spell_id}")
    spell = spell if isinstance(spell, Mapping) else None
    spell_effect = engine.catalog.spell_effects.get(spell_id)
    spell_effect = spell_effect if isinstance(spell_effect, Mapping) else None
    shape = shape_of(spell_effect) if spell_effect is not None else None
    slot_level = (
        spellcasting_slot_level(entry, spell)
        if spell is not None and spell_effect is not None else None
    )
    return LegendarySpellProfile(
        entry=entry, spell=spell, spell_effect=spell_effect,
        shape=shape, slot_level=slot_level,
    )


def legendary_spellcasting_blocker(
    profile: LegendarySpellProfile, effect: Mapping[str, Any],
) -> str:
    """``not_automated`` / ``missing_save_dc`` / ``missing_attack_bonus`` or ``""``."""

    if not profile.automated or profile.spell_effect is None:
        return BLOCKED_NOT_AUTOMATED
    blocker = spellcasting_numeric_blocker(
        effect, profile.spell_effect, profile.shape,
    )
    if blocker == "missing_save_dc":
        return BLOCKED_MISSING_SAVE_DC
    if blocker == "missing_attack_bonus":
        return BLOCKED_MISSING_ATTACK_BONUS
    return ""

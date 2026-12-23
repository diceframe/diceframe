"""Species resource pool sync and rest recovery (S3a).

``resources.species.<resource_id>`` mirrors ``resources.class.<id>`` in shape
(``{current, maximum, source_ref}``) but its rows come from active
``species.trait_rules[].uses`` declarations, resolved by ``SpeciesTraitResolver``.
Creation fills a new pool, advancement preserves spent uses, and rests refill
pools by their declared ``recovery`` policy.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.rulesets.bundle import LoadedRulesetBundle
from src.rulesets.dnd2024.character.species_resources import (
    sync_species_resources,
)
from src.rulesets.dnd2024.character.species_rules import SpeciesTraitResolver


class SpeciesResourcesMixin:
    """Synchronize and restore ``resources.species`` pools."""

    __slots__ = ()

    if TYPE_CHECKING:
        # Supplied by ``Dnd2024RestEngine``; no runtime state.
        bundle: LoadedRulesetBundle

    def _sync_species_resources(
        self, character: dict[str, Any], level: int,
    ) -> None:
        del level
        sync_species_resources(self.bundle, character)

    def _recover_species_resources(
        self, character: dict[str, Any], rest: str, events: list[dict[str, Any]],
    ) -> None:
        resources = character.get("resources")
        if not isinstance(resources, dict):
            return
        state = resources.get("species")
        if not isinstance(state, dict):
            return
        for row in SpeciesTraitResolver(self.bundle).resources(character):
            resource_id = str(row.get("resource_id") or "")
            entry = state.get(resource_id)
            if not resource_id or not isinstance(entry, dict):
                continue
            recovery = str(row.get("recovery") or "")
            if recovery == "long_rest":
                if rest != "long":
                    continue
            elif recovery == "short_or_long_rest":
                if rest not in {"short", "long"}:
                    continue
            else:
                continue
            before = int(entry.get("current", 0) or 0)
            maximum = int(entry.get("maximum", row.get("maximum", 0)) or 0)
            if maximum <= before:
                continue
            entry["current"] = maximum
            events.append({
                "type": "restore_species_resource",
                "resource_id": resource_id,
                "before": before,
                "after": maximum,
            })

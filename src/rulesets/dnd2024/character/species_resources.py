"""Species resource pool state sync (shared by rest, reconciliation and creation).

``resources.species.<resource_id>`` mirrors ``resources.class.<id>`` in shape
(``{current, maximum, source_ref}``) but its rows come from active
``species.trait_rules[].uses`` declarations, resolved by ``SpeciesTraitResolver``.
Keeping the one sync policy in the character layer lets advancement, rest
recovery and save reconciliation share the same rule: a missing pool is created
full, an existing pool preserves spent uses when its maximum changes.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.rulesets.bundle import LoadedRulesetBundle

from .species_rules import SpeciesTraitResolver

__all__ = ["sync_species_resources"]


def sync_species_resources(
    bundle: LoadedRulesetBundle, character: dict[str, Any],
) -> bool:
    """Rebuild ``character['resources']['species']``; return whether it changed.

    Rows come from ``SpeciesTraitResolver.resources`` (one row per active
    resource pool).  When no row remains, a stale ``species`` block is removed.
    The function is idempotent: a character whose pool already matches the
    resolved declaration is left byte-for-byte untouched and ``False`` is
    returned, so reconciliation can use it as a change signal.
    """

    rows = SpeciesTraitResolver(bundle).resources(character)
    resources = character.get("resources")
    if not rows:
        if isinstance(resources, dict) and "species" in resources:
            resources.pop("species", None)
            return True
        return False
    if not isinstance(resources, dict):
        resources = {}
        character["resources"] = resources
    previous_state = resources.get("species")
    previous_state = previous_state if isinstance(previous_state, Mapping) else {}
    state: dict[str, Any] = {}
    for row in rows:
        resource_id = str(row.get("resource_id") or "")
        if not resource_id:
            continue
        maximum = int(row.get("maximum", 0) or 0)
        previous = previous_state.get(resource_id)
        previous = previous if isinstance(previous, Mapping) else None
        if previous is None:
            current = maximum
        else:
            previous_max = int(previous.get("maximum", 0) or 0)
            previous_current = int(previous.get("current", previous_max) or 0)
            # preserve_spent: 升级只把上限增长的部分补成可用次数，已花掉的
            # 次数不会被扩容悄悄还回来。
            current = min(
                maximum, max(0, previous_current + max(0, maximum - previous_max)),
            )
        state[resource_id] = {
            "current": current,
            "maximum": maximum,
            "source_ref": str(row.get("source_ref") or ""),
        }
    if resources.get("species") == state:
        return False
    resources["species"] = state
    return True

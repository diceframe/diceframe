"""Bounded LLM authority projections for off-combat D&D 2024 subsystems."""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.encounters import scene_narrative_context

_MAX_ADJUDICATIONS = 15
_MAX_WORLD_EFFECTS = 15
_MAX_COMM_MESSAGES = 10
_MAX_DEAD_TIMES = 15


def project_authority_extras(gameplay: Mapping[str, Any]) -> dict[str, Any]:
    """Return bounded non-empty off-combat authority slices from ``gameplay_view``."""
    extras: dict[str, Any] = {}

    scene_facts = gameplay.get("scene_facts")
    if isinstance(scene_facts, Mapping) and scene_facts.get("facts"):
        extras["scene_facts"] = deepcopy(dict(scene_facts))

    adjudications = gameplay.get("adjudications")
    if isinstance(adjudications, list) and adjudications:
        extras["adjudications"] = deepcopy(adjudications[-_MAX_ADJUDICATIONS:])

    world_effects = gameplay.get("world_effects")
    if isinstance(world_effects, Mapping):
        effects = world_effects.get("effects")
        if isinstance(effects, list) and effects:
            extras["world_effects"] = {"effects": deepcopy(effects[-_MAX_WORLD_EFFECTS:])}
    elif isinstance(world_effects, list) and world_effects:
        extras["world_effects"] = deepcopy(world_effects[-_MAX_WORLD_EFFECTS:])

    comms = gameplay.get("communications")
    if isinstance(comms, Mapping):
        messages = comms.get("messages")
        links = comms.get("links")
        planes = comms.get("planes")
        projected: dict[str, Any] = {}
        if isinstance(messages, list) and messages:
            projected["messages"] = deepcopy(messages[-_MAX_COMM_MESSAGES:])
        if isinstance(links, list) and links:
            projected["links"] = deepcopy(links)
        if isinstance(planes, list) and planes:
            projected["planes"] = deepcopy(planes)
        if projected:
            extras["communications"] = projected

    dead_times = gameplay.get("dead_times")
    if isinstance(dead_times, list) and dead_times:
        extras["dead_times"] = deepcopy(dead_times[-_MAX_DEAD_TIMES:])

    return extras


def project_ruleset_authority(
    instance: Any,
    runtime_id: str,
    gameplay: Mapping[str, Any],
    director: Mapping[str, Any],
) -> dict[str, Any]:
    event_ledger = ruleset_runtime.read_event_ledger(instance)
    return {
        "runtime_id": runtime_id,
        "state_version": gameplay["state_version"],
        "combat": gameplay["combat"],
        "campaign": gameplay["campaign"],
        "latest_event_batch": deepcopy(event_ledger[-1]) if event_ledger else None,
        "director": director,
        "policy": "Narrate resolved events only; never invent or mutate mechanics.",
        **scene_narrative_context(gameplay.get("scene"), ruleset_runtime.read_state(instance), instance),
        **project_authority_extras(gameplay),
    }

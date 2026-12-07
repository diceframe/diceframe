"""After adventure choices: match a preset, or let the wilderness rhythm decide.

This is the second half of ``plan_director_turn``, moved out so the runtime's
composition root does not grow a second planner. The order is the contract:

1. if the deterministic Director sees a hostile situation, try to match one of
   the canonical presets -- the story's own encounter always wins;
2. otherwise the wilderness gate gets a turn (S9), and most beats it says no.

Presets are matched first on purpose: a story-bound fight must not be replaced
by a forest table just because the party happens to be outdoors.
"""

from __future__ import annotations

from typing import Any

from ..encounters import EncounterPricing, load_table
from .planner import plan_encounter_preset
from .wilderness_turn import plan_wilderness_turn, request_enemies


async def plan_director_fallback(
    runtime: Any, instance: Any, campaign: dict[str, Any], llm_client: Any,
    state: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """The preset match and the wilderness gate, in the order they must run."""

    proposal = runtime.director_proposal(instance, campaign).get("proposal") or {}
    access = runtime._encounter_access(instance, campaign)
    locale = str(getattr(instance, "language", "") or "")
    if proposal.get("kind") == "combat" and not proposal.get("encounter_preset_id"):
        presets = runtime._combat_engine(instance, access, locale).encounter_presets()
        selected = await plan_encounter_preset(instance, proposal, presets, llm_client)
        if selected is not None:
            return selected
    bundle = runtime.load_bundle(locale)
    return await plan_wilderness_turn(
        instance, campaign, llm_client,
        EncounterPricing.for_instance(instance, bundle),
        load_table(bundle, "srd_wilderness_tables"),
        state=state, access_mode=access.mode, table_id="srd_wilderness_tables",
    )


__all__ = ["plan_director_fallback", "request_enemies"]

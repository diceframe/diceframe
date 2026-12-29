"""After adventure choices: match a preset, or read the scene the road opened.

This is the second half of ``plan_director_turn``, moved out so the runtime's
composition root does not grow a second planner. The order is the contract:

1. if the deterministic Director sees a hostile situation, try to match one of
   the canonical presets -- the story's own encounter always wins;
2. otherwise, if the journey is standing in an open scene, report it.

Presets are matched first on purpose: a story-bound fight must not be replaced
by a forest scene just because the party happens to be outdoors.

Step 2 no longer rolls anything. The single d100 table is rolled once, in
``journey.roll_leg``, when the leg is walked; a leg with a scheduled encounter
rolls nothing at all. Whatever is standing on the road is therefore already in
``halt.scene`` by the time this runs, and the only job left is to price it.
"""

from __future__ import annotations

from typing import Any

from ..encounters import EncounterPricing
from .planner import plan_encounter_preset
from .wilderness_turn import plan_wilderness_turn, request_enemies


async def plan_director_fallback(
    runtime: Any, instance: Any, campaign: dict[str, Any], llm_client: Any,
    state: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """The preset match and the open road scene, in the order they must run."""

    proposal = runtime.director_proposal(instance, campaign).get("proposal") or {}
    access = runtime._encounter_access(instance, campaign)
    locale = str(getattr(instance, "language", "") or "")
    if proposal.get("kind") == "combat" and not proposal.get("encounter_preset_id"):
        presets = runtime._combat_engine(instance, access, locale).encounter_presets()
        selected = await plan_encounter_preset(instance, proposal, presets, llm_client)
        if selected is not None:
            return selected
    content_loader = getattr(runtime, "_content_bundle", None)
    bundle = (
        content_loader(locale, instance)
        if callable(content_loader)
        else runtime.load_bundle(locale)
    )
    return await plan_wilderness_turn(
        instance,
        EncounterPricing.for_instance(instance, bundle),
        state=state,
    )


__all__ = ["plan_director_fallback", "request_enemies"]

"""Gal gameplay mode (ADR-0010, ADR-0013).

Everything gal-specific lives in this package.  It may use the shared
platform (engine core, content, LLM, memory, TTS) but not the tabletop
game's own mechanics; ``tests/architecture/test_gameplay_packages.py``
enforces both directions.
"""

from __future__ import annotations

from src.gameplays.contracts import (
    BOT_SURFACE_READ_ONLY, TURN_DRIVER_NARRATIVE_ROUND, GameplayCreateRejection, GameplayCreateRequest, GameplayMode,
)

GAL_RULE_ID = "gal_narrative"


def _validate_create(request: GameplayCreateRequest) -> GameplayCreateRejection | None:
    if not request.solo:
        return GameplayCreateRejection("GAL 玩法只能创建单人局", "GAL_REQUIRES_SOLO")
    if request.rule_id != GAL_RULE_ID:
        return GameplayCreateRejection("GAL 玩法必须使用 gal_narrative 叙事规则", "GAL_REQUIRES_NARRATIVE_RULE")
    # Adventure format/runtime compatibility is validated by the lifecycle
    # resolver after the mode contract runs.  Keeping this validator concerned
    # only with GAL's own invariants lets Adventure v2 bindings reach that
    # authoritative fail-closed boundary.
    return None


# Rounds still run on the tabletop pipeline (scene progression is selected by
# ``progression_mode``); a dedicated gal driver would be bound from this package.
GAL = GameplayMode(
    mode_id="gal",
    bot_surface=BOT_SURFACE_READ_ONLY,
    validate_create=_validate_create,
    turn_driver=TURN_DRIVER_NARRATIVE_ROUND,
    progression_mode="scene",
    default_story_mode="dialogue",
    default_stage_view=True,
    ui_view="gal",
)

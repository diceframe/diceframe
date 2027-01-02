"""Composition-root wiring for the GM-only read-only scene workbench."""

from __future__ import annotations

from typing import Any

from src.webui.services.adventure_gm_workbench import (
    AdventureGmWorkbenchService,
    build_gm_scene_service,
)


def cached_gm_scene_service(api: Any, *, deps: Any) -> AdventureGmWorkbenchService:
    """Return the cached GM scene service assembled from explicit collaborators."""

    cached = getattr(api, "_gm_scene_workbench_service", None)
    if cached is not None:
        return cached
    from src.adventures.scene_context import AdventureSceneContext
    from src.engine.modules import adventure_runtime_state, table_chronicle
    from src.webui.services import adventures
    from src.webui.services._common import is_game_gm

    resolve_bound = lambda inst: adventures.resolve_bound_adventure(deps)
    scene_context = AdventureSceneContext(resolve_bound)
    service = build_gm_scene_service(
        get_game=api.get_game_instance,
        is_gm=lambda game, owner: is_game_gm(game, str(owner or ""), owner_authenticated=False),
        resolve_adventure=resolve_bound,
        turn_context_view=scene_context.turn_context_view,
        game_adventure_projection=api.game_adventure_projection,
        progress_snapshot=adventure_runtime_state.progress_snapshot,
        last_context_trace=table_chronicle.last_context_trace,
        reveals_snapshot=adventures.stored_reveals,
    )
    api._gm_scene_workbench_service = service
    return service

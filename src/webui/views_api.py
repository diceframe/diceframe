"""Declarative view-projection facade methods for ``WebAPI``.

Keeping view delegation in this mixin lets ``api.py`` expose ``module_views``
and ``game_views`` without growing the already oversized facade module.
"""

from __future__ import annotations

from typing import Any

from src.webui.services import creator_draft_preview, view_projection


class ViewsApiMixin:
    """Thin WebAPI delegates for declarative module and live-game views."""

    module_resources_service: Any
    _ruleset_gameplay_dependencies: Any
    _creator_projects: Any

    def module_views(self, module_id: str, **kwargs: Any) -> dict[str, Any]:
        return view_projection.project_module_views(
            self.module_resources_service, module_id, **kwargs,
        )

    def creator_project_views(
        self,
        owner_id: str,
        project_id: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        return creator_draft_preview.preview_creator_draft_views(
            self._creator_projects,
            owner_id,
            project_id,
            project_views=view_projection.project_module_views,
            **kwargs,
        )

    async def game_views(
        self,
        game_key: str,
        requester_id: str,
        requester_is_gm: bool = False,
        **kwargs: Any,
    ) -> dict[str, Any]:
        return await view_projection.project_game_views(
            self._ruleset_gameplay_dependencies,
            self.module_resources_service,
            game_key,
            requester_id=requester_id,
            requester_is_gm=requester_is_gm,
            **kwargs,
        )

"""Declarative view-projection facade methods for ``WebAPI``.

Keeping view delegation in this mixin lets ``api.py`` expose ``module_views``
and ``game_views`` without growing the already oversized facade module.
"""

from __future__ import annotations

from typing import Any

from src.webui.services import view_projection


class ViewsApiMixin:
    """Thin WebAPI delegates for declarative module and live-game views."""

    module_resources_service: Any
    _ruleset_gameplay_dependencies: Any

    def module_views(self, module_id: str, **kwargs: Any) -> dict[str, Any]:
        return view_projection.project_module_views(
            self.module_resources_service, module_id, **kwargs,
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

"""GM review facade methods for the WebAPI entry point.

Keeping these thin WebAPI delegations in a mixin exposes the same methods on
``WebAPI`` without growing ``src/webui/api.py`` further.
"""

from __future__ import annotations

from typing import Any

from src.webui.services import gm_review_actions, turns


class GmReviewApiMixin:
    """Thin WebAPI delegates for human-GM draft review and manual turns."""

    _turn_dependencies: Any

    async def decide_gm_draft(self, game_key: str, draft_id: str, **kwargs) -> turns.TurnResult:
        return await gm_review_actions.decide_gm_draft(
            self._turn_dependencies, game_key, draft_id,
            post_settle=lambda inst, gk: turns.post_settle_round(self._turn_dependencies, inst, gk),
            **kwargs,
        )

    async def regenerate_gm_draft(self, game_key: str, *, guidance: str = "") -> turns.TurnResult:
        return await gm_review_actions.regenerate_gm_draft(
            self._turn_dependencies, game_key, guidance=guidance,
        )

    async def submit_manual_gm_turn(self, game_key: str, **kwargs) -> turns.TurnResult:
        return await gm_review_actions.submit_manual_gm_turn(
            self._turn_dependencies, game_key,
            post_settle=lambda inst, gk: turns.post_settle_round(self._turn_dependencies, inst, gk),
            **kwargs,
        )

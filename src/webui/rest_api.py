"""Rest facade methods for the WebAPI entry point.

The rest service owns voting, approval and per-character rest plans.  Keeping
its WebAPI delegation in this mixin lets ``api.py`` expose the same methods
without growing the already oversized facade module for every rest endpoint.
"""

from __future__ import annotations

from typing import Any

from src.webui.services import ruleset_rest


class RestApiMixin:
    """Thin WebAPI delegates for rest resolution, voting and plan lifecycle."""

    _ruleset_rest_dependencies: Any
    _live_ruleset_rest_dependencies: Any

    def ruleset_rest_resolve(
        self, rule_id: str, body: dict[str, Any], language: str = "",
    ) -> dict[str, Any]:
        return ruleset_rest.resolve(
            self._ruleset_rest_dependencies, rule_id, body, language,
        )

    async def ruleset_rest_resolve_live(
        self, game_key: str, user_id: str, body: dict[str, Any],
    ) -> dict[str, Any]:
        return await ruleset_rest.resolve_live(
            self._live_ruleset_rest_dependencies, game_key, user_id, body,
        )

    async def ruleset_rest_submit_live(
        self, game_key: str, user_id: str, body: dict[str, Any],
    ) -> dict[str, Any]:
        """Shared live-rest application entry point for HTTP and Agent callers."""
        return await ruleset_rest.submit_live(
            self._live_ruleset_rest_dependencies, game_key, user_id, body,
        )

    def ruleset_rest_options(
        self, game_key: str, user_id: str,
    ) -> dict[str, Any]:
        """Read-only long-rest options for one character (terrain and study)."""
        return ruleset_rest.read_options(
            self._live_ruleset_rest_dependencies, game_key, user_id,
        )

    async def ruleset_rest_decide(
        self, game_key: str, user_id: str, is_gm: bool, body: dict[str, Any],
    ) -> dict[str, Any]:
        """DM verdict on a party rest that is waiting for approval."""
        return await ruleset_rest.decide_live(
            self._live_ruleset_rest_dependencies, game_key, user_id, is_gm, body,
        )

    async def ruleset_rest_pause_live(
        self, game_key: str, user_id: str,
    ) -> dict[str, Any]:
        """Pause one character's ongoing rest plan, keeping its remaining time."""
        return await ruleset_rest.pause_live_rest(
            self._live_ruleset_rest_dependencies, game_key, user_id,
        )

    async def ruleset_rest_resume_live(
        self, game_key: str, user_id: str,
    ) -> dict[str, Any]:
        """Resume a paused rest plan from its preserved remaining time."""
        return await ruleset_rest.resume_live_rest(
            self._live_ruleset_rest_dependencies, game_key, user_id,
        )

    async def ruleset_rest_resolve_live_party(
        self, game_key: str, user_id: str, body: dict[str, Any],
    ) -> dict[str, Any]:
        return await ruleset_rest.resolve_live_party(
            self._live_ruleset_rest_dependencies, game_key, user_id, body,
        )

"""Generation and AI rule co-creation facade methods for WebAPI.

Keeping these thin delegations in a dedicated mixin lets ``api.py`` expose the
same public contract without growing the oversized facade module.
"""

from __future__ import annotations

from typing import Any

from src.rules.capabilities import rule_capabilities_payload
from src.webui.services import generation


class GenerationApiMixin:
    """Thin WebAPI delegates for world/rule/character/text generation."""

    _generation_dependencies: Any

    async def generate_world(
        self, prompt: str, rule_id: str = "", language: str = "",
    ) -> dict[str, Any]:
        return await generation.generate_world(
            self._generation_dependencies,
            prompt,
            rule_id,
            language,
        )

    def rule_capabilities(self) -> dict[str, Any]:
        return rule_capabilities_payload()

    async def generate_rule(
        self, prompt: str, source_rule_id: str = "", language: str = "",
    ) -> dict[str, Any]:
        return await generation.generate_rule(
            self._generation_dependencies,
            prompt,
            source_rule_id,
            language,
        )

    async def ai_draft_rule(
        self,
        prompt: str,
        *,
        source_rule_id: str = "",
        current_draft: dict[str, Any] | None = None,
        history: list[dict[str, Any]] | None = None,
        language: str = "",
    ) -> dict[str, Any]:
        return await generation.ai_draft_rule(
            self._generation_dependencies,
            prompt,
            source_rule_id=source_rule_id,
            current_draft=current_draft,
            history=history,
            language=language,
        )

    async def generate_character(
        self,
        prompt: str,
        game_key: str = "",
        rule_id: str = "",
        language: str = "",
    ) -> dict[str, Any]:
        return await generation.generate_character(
            self._generation_dependencies,
            prompt,
            game_key,
            rule_id,
            language,
        )

    async def generate_text(
        self, prompt: str, system_hint: str = "", language: str = "",
    ) -> dict[str, Any]:
        return await generation.generate_text(
            self._generation_dependencies,
            prompt,
            system_hint,
            language,
        )

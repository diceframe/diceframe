"""Domain-scoped assembly modules for DiceFrame's WebUI runtime.

Each module exposes a narrow, explicitly typed ``*Dependencies`` input,
``*Bundle`` output, and ``assemble_*`` function so the domain can be
constructed and tested in isolation without instantiating ``WebAPI``.
"""

from __future__ import annotations

from src.webui.assembly.content_creator_domain import (
    ContentCreatorDomainBundle,
    ContentCreatorDomainDependencies,
    assemble_content_creator_domain,
)
from src.webui.assembly.game_domain import (
    GameDomainBundle,
    GameDomainDependencies,
    assemble_game_domain,
)
from src.webui.assembly.platform_domain import (
    AssistantAgentAssemblyDependencies,
    AssistantAgentBundle,
    PlatformDomainBundle,
    PlatformDomainDependencies,
    assemble_assistant_agent,
    assemble_platform_domain,
)

__all__ = [
    "AssistantAgentAssemblyDependencies",
    "AssistantAgentBundle",
    "ContentCreatorDomainBundle",
    "ContentCreatorDomainDependencies",
    "GameDomainBundle",
    "GameDomainDependencies",
    "PlatformDomainBundle",
    "PlatformDomainDependencies",
    "assemble_assistant_agent",
    "assemble_content_creator_domain",
    "assemble_game_domain",
    "assemble_platform_domain",
]

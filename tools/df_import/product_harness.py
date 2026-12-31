"""Narrow adapter for composition-root hooks used by the df-import smoke test.

The smoke test assembles a throwaway product instance through public APIs.  A
few wiring points (the adventure resolver and the combat-engine factory) are
still reachable only through private members of the API/runtime; every such
access is isolated here so an internal refactor only has to update this module.
"""

from __future__ import annotations

from typing import Any

from src.rulesets.dnd2024.play.contracts import EncounterAccess


def attach_adventure_resolver(api: Any, runtime: Any) -> None:
    """Give ``runtime`` the API's plugin-aware adventure resolver."""

    runtime.set_adventure_resolver(_adventure_resolver(api))


def resolve_plugin_adventure(api: Any, adventure_id: str, language: str, *, plugin_id: str) -> Any:
    """Resolve a plugin adventure binding for the combat smoke instance."""

    return _adventure_resolver(api).resolve_with_source(
        adventure_id, language, source_kind="plugin", source_id=plugin_id,
    )


def combat_engine(runtime: Any, instance: Any, language: str) -> Any:
    """Return the runtime's combat engine for ``instance`` in a sandbox."""

    return runtime._combat_engine(instance, EncounterAccess.sandbox(), language)  # noqa: SLF001


def story_combat_engine(runtime: Any, instance: Any, access: Any, language: str) -> Any:
    """Return the runtime combat engine bound to a story ``EncounterAccess``."""

    return runtime._combat_engine(instance, access, language)  # noqa: SLF001


def _adventure_resolver(api: Any) -> Any:
    return api._adventure_resolver  # noqa: SLF001 - composition wiring


__all__ = [
    "attach_adventure_resolver",
    "combat_engine",
    "story_combat_engine",
    "resolve_plugin_adventure",
]

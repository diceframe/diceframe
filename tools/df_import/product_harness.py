"""Narrow adapter for composition-root hooks used by the df-import smoke test.

The smoke test assembles a throwaway product instance through public APIs.  A
few wiring points (module-book materialisation, the adventure resolver and the
combat-engine factory) are still reachable only through private members of the
API/runtime; every such access is isolated here so an internal refactor only
has to update this module.
"""

from __future__ import annotations

from typing import Any

from src.rulesets.dnd2024.play.contracts import EncounterAccess


def wire_module_books(api: Any, host: Any, lorebook: Any) -> None:
    """Wire module-book materialisation into the API's lifecycle dependencies."""

    from src.webui.services import plugins as plugin_service

    content_deps = plugin_service.PluginContentDependencies(
        plugin_host=host,
        store=plugin_service.PluginContentStoreDependencies(
            lorebook=lorebook,
            list_games=lambda: [],
            list_character_cards=lambda: {"cards": []},
            save_character_card=lambda card: {"ok": True},
            delete_character_card=lambda card_id: {"ok": True},
            save_entry=lambda entry: {"ok": True},
        ),
        portraits=plugin_service.PluginPortraitDependencies(
            plugin_asset_path=lambda plugin_id, relative_path: host.public_asset_path(plugin_id, relative_path),
            avatar_file=lambda asset_id: None,
            generated_image_file=lambda asset_id: None,
            save_avatar_upload=lambda data, name: {"ok": False},
        ),
    )
    lifecycle_deps = api._game_lifecycle._dependencies  # noqa: SLF001 - composition wiring
    object.__setattr__(
        lifecycle_deps,
        "materialize_module_book",
        lambda source_kind, source_id, book_id: plugin_service.materialize_module_book_binding(
            content_deps, source_kind, source_id, book_id,
        ),
    )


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


def _adventure_resolver(api: Any) -> Any:
    return api._adventure_resolver  # noqa: SLF001 - composition wiring


__all__ = [
    "attach_adventure_resolver",
    "combat_engine",
    "resolve_plugin_adventure",
    "wire_module_books",
]

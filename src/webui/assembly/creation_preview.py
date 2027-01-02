"""Wire the read-only game creation preview."""
from collections.abc import Callable
from typing import Any


def preview_game_creation_from_api(
    *, load_rule: Callable[..., Any], ruleset_registry: Any,
    adventure_dependencies: Any, plugins: Any,
    load_world_template: Callable[..., Any], payload: dict[str, Any],
) -> dict[str, Any]:
    """Wire B04 preview dependencies from explicit WebAPI-provided callables."""
    from src.content_modules.module_selection import SelectionRevisionStore
    from src.webui.services import adventures, game_preview

    def _resolve_binding(
        adventure_id: str, runtime: Any, world_id: str, language: str,
        source_kind: str = "", source_id: str = "", rule_id: str = "",
    ) -> Any:
        if adventure_dependencies is None:
            return None
        return adventures.resolve_binding_for_runtime(
            adventure_dependencies, adventure_id, runtime, world_id, language,
            source_kind=source_kind, source_id=source_id, rule_id=rule_id,
        )

    from src.webui.services import content_pack_lock as content_pack_lock_service

    deps = game_preview.GamePreviewDependencies(
        load_rule=load_rule, ruleset_registry=ruleset_registry,
        resolve_adventure_binding=_resolve_binding,
        get_runtimes=lambda: list(plugins.plugins.values()) if plugins else (),
        revision_provider=lambda: getattr(plugins, "mechanics_revision", None) if plugins is not None else None,
        mechanics_available=lambda: plugins is not None,
        package_digest=content_pack_lock_service.package_semantic_digest,
        revision_store=SelectionRevisionStore(),
        load_world_template=load_world_template,
    )
    return game_preview.preview_game_creation(deps, **payload)

"""Per-game content scope resolution for runtime catalog consumers (C05).

Explicit games (C03/C04 module_selection record plus lock marker) resolve ruleset
bundles and module catalogs strictly from the packages recorded on that save.
Builder contexts carrying ``allowed_package_ids`` keep their prevalidated builder
scope.  Legacy games (no explicit selection) return ``None`` from the resolvers so
callers keep the historical global-scope catalog chain unchanged.
"""

from __future__ import annotations

import inspect
from collections.abc import Mapping
from typing import Any

from src.engine.module_state import ModuleStateError
from src.engine.modules import module_selection as sel_mod

__all__ = [
    "allowed_plugin_ids_for_instance",
    "call_with_optional_instance",
    "instance_module_sources",
    "instance_scope_runtimes",
]


def allowed_plugin_ids_for_instance(instance: Any) -> frozenset[str] | None:
    """Return the authoritative per-game allowed plugin ID set (D04).

    - ``None``: legacy/unscoped game (caller must use ``global`` scope only);
    - ``frozenset()``: explicit empty selection OR ``protected_invalid`` save (fail closed);
    - non-empty ``frozenset``: explicit game closure (only these plugin IDs may execute/render).
    """

    if instance is None:
        return None
    allowed = getattr(instance, "allowed_package_ids", None)
    if allowed is not None:
        return frozenset(str(pid) for pid in allowed if str(pid))
    status = sel_mod.inspect_selection(instance)
    mode = status.get("mode")
    if mode == sel_mod.MODE_PROTECTED_INVALID:
        return frozenset()
    if mode == sel_mod.MODE_EXPLICIT:
        return frozenset(str(pid) for pid in (status.get("selected_ids") or ()) if str(pid))
    return None


def call_with_optional_instance(
    method: Any, *args: Any, instance: Any = None, **kwargs: Any,
) -> Any:
    """Call ``method`` passing ``instance=`` when its signature accepts it.

    External ruleset runtimes implementing pre-C05 method signatures (and test
    doubles without an ``instance`` parameter) remain compatible.
    """

    if instance is None:
        return method(*args, **kwargs)
    try:
        params = inspect.signature(method).parameters
    except (TypeError, ValueError):
        return method(*args, **kwargs)
    if "instance" in params or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
    ):
        kwargs.setdefault("instance", instance)
    return method(*args, **kwargs)


def _runtime_enabled(runtime: Any) -> bool:
    if str(getattr(runtime, "status", "") or "") in {"disabled", "failed"}:
        return False
    config = getattr(runtime, "config", None)
    return not (isinstance(config, Mapping) and config.get("enabled") is False)


def instance_scope_runtimes(plugin_host: Any, instance: Any) -> tuple[Any, ...] | None:
    """Resolve the authoritative runtime tuple for a scoped context.

    Returns ``None`` only for legacy/unscoped instances.  Explicit games whose
    recorded closure references a package that is missing, unloaded, disabled
    or failed raise ``ModuleStateError`` rather than silently dropping that
    package or degrading to global/SRD content.
    """

    if instance is None or plugin_host is None:
        return None
    allowed = getattr(instance, "allowed_package_ids", None)
    if allowed is not None:
        # C01/C02 builder context: fail closed if the package vanished or was
        # disabled after context build rather than silently dropping it.
        plugins = getattr(plugin_host, "plugins", {}) or {}
        scoped_builder: list[Any] = []
        for pid in allowed:
            runtime = plugins.get(pid)
            if runtime is None or not _runtime_enabled(runtime):
                raise ModuleStateError(f"builder package is not available: {pid}")
            scoped_builder.append(runtime)
        return tuple(scoped_builder)
    status = sel_mod.inspect_selection(instance)
    mode = status.get("mode")
    if mode == sel_mod.MODE_PROTECTED_INVALID:
        raise ModuleStateError("cannot compose content for inconsistent module selection")
    if mode != sel_mod.MODE_EXPLICIT:
        return None
    plugins = getattr(plugin_host, "plugins", {}) or {}
    selected = sorted({str(pid) for pid in (status.get("selected_ids") or ()) if str(pid)})
    resolved: list[Any] = []
    for pid in selected:
        runtime = plugins.get(pid)
        if runtime is None:
            raise ModuleStateError(f"selected package is not installed: {pid}")
        if not _runtime_enabled(runtime):
            raise ModuleStateError(f"selected package is not enabled: {pid}")
        resolved.append(runtime)
    return tuple(resolved)


def instance_module_sources(
    plugin_host: Any, instance: Any, *, ruleset_registry: Any = None,
) -> list[Any] | None:
    """Per-game module catalog sources for explicit games, ``None`` for legacy.

    L5b composition failures inside an explicit closure propagate (strict) so
    callers never fall back to uncomposed global catalogs for that game.
    """

    scoped = instance_scope_runtimes(plugin_host, instance)
    if scoped is None:
        return None
    import src.webui.content_sources as content_sources

    module_sources, _core = content_sources.build_composed_dnd_sources(
        scoped, ruleset_registry=ruleset_registry, raise_on_composition_failure=True,
    )
    return list(module_sources)

"""Read-only declarative view projection for installed content modules (L4).

Combines a module's validated ``views`` contributions with its records and
locale tables, then renders the requested surfaces for one viewer role.
Visibility and action authorization are enforced here on the server: the
response never contains nodes or actions the viewer may not see.  No write
path, no browser code, no ruleset import.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from typing import Any

from src.engine.modules import ruleset_runtime
from src.knowledge.visibility import entry_visible_to_viewer
from src.localization.messages import t
from src.plugin_host.views import (
    VIEW_ACTION_RE,
    VIEW_SURFACES,
    VIEW_VISIBILITIES,
    VIEW_VISIBILITY_RANK,
    ViewRenderContext,
    load_view_locales,
    manifest_declared_mechanics_ids,
    parse_views_contributions,
    render_view_root,
    validate_view_template,
    view_diagnostic,
)

logger = logging.getLogger("trpg")

MODULE_NOT_FOUND_ERROR = "installed content module not found"
MECHANICS_DEFAULT_SURFACES: dict[str, str] = {
    "derive": "character_sheet_block",
    "available_actions": "action_bar",
    "action": "action_bar",
}
#: Player viewers never receive these builtin record kinds as $ref context.
_PLAYER_HIDDEN_TARGET_KINDS = frozenset({"adventure", "world", "rule", "npc"})
#: Surfaces that mechanics hooks cannot produce; projections for them skip WASM.
_MECHANICS_FREE_SURFACES = frozenset({
    "compendium_entry", "item_card", "spell_card", "monster_card",
})
#: Surfaces whose host component is actually mounted on an in-game V3 page
#: (the other four VIEW_SURFACES entries render only in module-detail preview).
IN_GAME_MOUNTED_VIEW_SURFACES = frozenset({
    "character_sheet_block", "action_bar", "ledger_card", "choice_dialog",
})


def _role_rank(role: str) -> int:
    return VIEW_VISIBILITY_RANK.get(str(role or ""), -1)


def _custom_kind_records(resources: Any, module_id: str, kind: str) -> dict[str, Any]:
    try:
        custom = resources.content_kinds(module_id)
    except Exception:
        logger.debug("custom content kinds unavailable for %s", module_id, exc_info=True)
        return {}
    records = custom.records.get(kind)
    return dict(records) if isinstance(records, Mapping) else {}


def _builtin_records(
    resources: Any, module_id: str, kind: str, language: str,
) -> list[dict[str, Any]]:
    try:
        catalog = resources.catalog(module_id)
    except Exception:
        logger.debug("content catalog unavailable for %s", module_id, exc_info=True)
        return []
    if kind not in getattr(catalog, "CONTENT_KINDS", frozenset()):
        return []
    try:
        listing = catalog.list_content_resources(kind=kind, language=language)
    except Exception:
        logger.debug("content resource listing failed for %s/%s", module_id, kind, exc_info=True)
        return []
    rows = listing.get(kind) if isinstance(listing, Mapping) else None
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _filter_lorebook_record(row: dict[str, Any], viewer_role: str) -> dict[str, Any]:
    if viewer_role != "player":
        return row
    entries = row.get("entries")
    if not isinstance(entries, list):
        return row
    visible = [entry for entry in entries if entry_visible_to_viewer(entry, "party")]
    return {
        **row,
        "entries": visible,
        "total_entries": len(entries),
        "hidden_entries": len(entries) - len(visible),
    }


def _load_record(
    resources: Any,
    module_id: str,
    *,
    target_kind: str,
    target_id: str,
    language: str,
    viewer_role: str,
    custom_kind_records_override: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any] | None:
    if not target_kind:
        return None
    if target_kind.startswith("pack:"):
        parts = target_kind.split(":")
        if len(parts) != 3 or parts[1] != module_id:
            return None
        if custom_kind_records_override is not None and parts[2] in custom_kind_records_override:
            override_rows = custom_kind_records_override.get(parts[2])
            records = dict(override_rows) if isinstance(override_rows, Mapping) else {}
        else:
            records = _custom_kind_records(resources, module_id, parts[2])
        if target_id:
            row = records.get(target_id)
            return dict(row) if isinstance(row, Mapping) else None
        keys = sorted(records)
        if not keys:
            return None
        row = records[keys[0]]
        return dict(row) if isinstance(row, Mapping) else None
    if viewer_role == "player" and target_kind in _PLAYER_HIDDEN_TARGET_KINDS:
        return None
    rows = _builtin_records(resources, module_id, target_kind, language)
    if target_id:
        row = next(
            (item for item in rows if str(item.get("id") or "") == target_id), None,
        )
    else:
        row = rows[0] if rows else None
    if row is None:
        return None
    if target_kind == "lorebook":
        return _filter_lorebook_record(dict(row), viewer_role)
    return dict(row)


def project_module_views(
    resources: Any,
    module_id: str,
    *,
    surface: str = "",
    target_kind: str = "",
    target_id: str = "",
    language: str = "",
    viewer_role: str = "player",
    authorize_action: Callable[[Mapping[str, Any]], bool] | None = None,
    custom_kind_records_override: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Project one module's declared views for a viewer role (read-only)."""

    role = viewer_role if viewer_role in VIEW_VISIBILITIES else "player"
    module_id = str(module_id or "")
    try:
        runtime = resources.runtime(module_id)
    except (ValueError, KeyError, TypeError):
        return {
            "ok": False,
            "error_code": "MODULE_NOT_FOUND",
            "error": t("webui.services.view_projection.module_not_found"),
        }
    manifest = dict(getattr(runtime, "manifest", {}) or {})
    directory = getattr(runtime, "directory", None)
    plugin_id = str(manifest.get("id") or module_id)
    validation = parse_views_contributions(manifest, directory=directory)
    diagnostics: list[dict[str, Any]] = []
    if validation.blockers:
        return {
            "ok": True,
            "module_id": module_id,
            "viewer_role": role,
            "language": language,
            "surfaces": [],
            "diagnostics": [view_diagnostic(
                "view_template_invalid", "; ".join(validation.blockers[:8]),
            )],
        }
    record: dict[str, Any] | None = None
    if target_kind:
        record = _load_record(
            resources,
            module_id,
            target_kind=target_kind,
            target_id=target_id,
            language=language,
            viewer_role=role,
            custom_kind_records_override=custom_kind_records_override,
        )
        if target_id and record is None:
            return {
                "ok": True,
                "module_id": module_id,
                "viewer_role": role,
                "language": language,
                "surfaces": [],
                "diagnostics": [view_diagnostic(
                    "view_target_missing", f"{target_kind}:{target_id}",
                )],
            }
    mechanics_ids = manifest_declared_mechanics_ids(manifest)
    default_locale = str(manifest.get("default_locale") or "zh-CN")
    record_cache: dict[str, dict[str, Any] | None] = {}

    def record_for(kind: str) -> dict[str, Any] | None:
        if target_kind:
            return record
        if kind not in record_cache:
            record_cache[kind] = _load_record(
                resources,
                module_id,
                target_kind=kind,
                target_id="",
                language=language,
                viewer_role=role,
                custom_kind_records_override=custom_kind_records_override,
            )
        return record_cache[kind]

    surfaces: list[dict[str, Any]] = []
    for contribution in validation.contributions:
        for binding in sorted(contribution.bindings, key=lambda item: (item.order, item.view_id)):
            if surface and binding.surface != surface:
                continue
            if target_kind and binding.target_kind != target_kind:
                continue
            if _role_rank(role) < VIEW_VISIBILITY_RANK[binding.visibility]:
                diagnostics.append(view_diagnostic(
                    "view_hidden", binding.view_id, view_id=binding.view_id,
                ))
                continue
            template = contribution.templates.get(binding.template)
            if not isinstance(template, Mapping):
                diagnostics.append(view_diagnostic(
                    "view_template_invalid", binding.template, view_id=binding.view_id,
                ))
                continue
            blockers = validate_view_template(
                template,
                plugin_id=plugin_id,
                mechanics_contribution_ids=mechanics_ids,
            )
            if blockers:
                diagnostics.append(view_diagnostic(
                    "view_template_invalid", blockers[0], view_id=binding.view_id,
                ))
                continue
            context = ViewRenderContext(
                plugin_id=plugin_id,
                viewer_role=role,
                locales=contribution.locales,
                language=language,
                default_locale=default_locale,
                record=record_for(binding.target_kind),
                authorize_action=authorize_action,
            )
            root = render_view_root(template, context)
            if root is None:
                continue
            surfaces.append({
                "surface": binding.surface,
                "view_id": binding.view_id,
                "target": {"kind": binding.target_kind},
                "root": root,
                "diagnostics": list(context.diagnostics),
            })
    return {
        "ok": True,
        "module_id": module_id,
        "viewer_role": role,
        "language": language,
        "surfaces": surfaces,
        "diagnostics": diagnostics,
    }


def _module_applies_to_game(
    manifest: Mapping[str, Any], module_id: str, runtime_id: str, adventure_source_id: str,
) -> bool:
    requires = manifest.get("requires")
    requirement_ids: set[str] = set()
    entries: Any = None
    if isinstance(requires, list):
        entries = requires
    elif isinstance(requires, Mapping) and isinstance(requires.get("rulesets"), list):
        entries = requires.get("rulesets")
    if isinstance(entries, list):
        for item in entries:
            raw_id = item.get("id") if isinstance(item, Mapping) else item
            if isinstance(raw_id, str) and (ruleset_id := raw_id.strip()):
                requirement_ids.add(ruleset_id)
    if not requirement_ids:
        return True
    normalized_runtime_id = str(runtime_id or "").strip()
    if normalized_runtime_id and normalized_runtime_id in requirement_ids:
        return True
    return bool(adventure_source_id) and adventure_source_id == module_id


def _installed_views_modules(
    resources: Any,
    *,
    runtime_id: str = "",
    adventure_source_id: str = "",
    instance: Any = None,
) -> tuple[str, ...]:
    """Active enabled content packs declaring views that apply to this game (scoped to ``instance``)."""

    from src.webui.content_scope import allowed_plugin_ids_for_instance

    query = getattr(resources, "active_content_packs", None)
    if callable(query):
        try:
            rows = query(instance=instance)
        except TypeError:
            rows = query()
    else:
        rows = ()
    allowed = allowed_plugin_ids_for_instance(instance)
    ids: list[str] = []
    for module_id, runtime in rows:
        pid = str(module_id)
        if allowed is not None and pid not in allowed:
            continue
        manifest = getattr(runtime, "manifest", None)
        if not isinstance(manifest, Mapping) or manifest.get("plugin_type") != "content-pack":
            continue
        if not _module_applies_to_game(
            manifest, pid, runtime_id, adventure_source_id,
        ):
            continue
        entries = manifest.get("declared_contributions")
        if isinstance(entries, list) and any(
            isinstance(entry, Mapping) and entry.get("kind") == "views" for entry in entries
        ):
            ids.append(pid)
    return tuple(ids)


def _modules_need_custom_kind_records(
    resources: Any, module_ids: tuple[str, ...], *, surface: str = "",
) -> bool:
    """Return True only when at least one active view binds a ``pack:`` custom kind."""

    for module_id in module_ids:
        try:
            runtime = resources.runtime(module_id)
        except Exception:
            continue
        manifest = getattr(runtime, "manifest", None)
        entries = manifest.get("declared_contributions") if isinstance(manifest, Mapping) else None
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, Mapping) or entry.get("kind") != "views":
                continue
            views = entry.get("views")
            if not isinstance(views, list):
                continue
            for binding in views:
                if not isinstance(binding, Mapping):
                    continue
                if surface and str(binding.get("surface") or "") != surface:
                    continue
                target = binding.get("target")
                target_kind = str(target.get("kind") or "") if isinstance(target, Mapping) else ""
                if target_kind.startswith("pack:"):
                    return True
    return False


def _custom_override_for_module(
    resources: Any,
    module_id: str,
    composed: Mapping[str, Mapping[str, Any]],
) -> dict[str, Mapping[str, Any]]:
    """Normalize composed custom rows to ``{kind: {record_id_field_value: row}}``."""

    result: dict[str, Mapping[str, Any]] = {
        str(kind): dict(rows) for kind, rows in composed.items()
        if isinstance(rows, Mapping)
    }
    try:
        declarations = getattr(resources.content_kinds(module_id), "declarations", ()) or ()
    except Exception:
        declarations = ()
    for declaration in declarations:
        kind = str(getattr(declaration, "content_kind", "") or "")
        rid_field = str(getattr(declaration, "record_id_field", "") or "")
        rows = result.get(kind)
        if kind and rid_field and isinstance(rows, Mapping):
            result[kind] = {
                str(rec.get(rid_field) or rid): dict(rec)
                for rid, rec in rows.items() if isinstance(rec, Mapping)
            }
    return result


def _split_pack_namespace(pack_ns: str) -> tuple[str, str] | None:
    parts = str(pack_ns or "").split(":")
    if len(parts) != 3 or parts[0] != "module" or not parts[1] or not parts[2]:
        return None
    return parts[1], parts[2]


def _local_derived(derived: Mapping[str, Any], pack_ns: str) -> dict[str, Any]:
    prefix = f"{pack_ns}."
    return {
        str(key)[len(prefix):]: value
        for key, value in derived.items()
        if isinstance(key, str) and key.startswith(prefix)
    }


def _render_mechanics_view(
    raw_view: Any,
    *,
    hook: str,
    plugin_id: str,
    contribution_id: str,
    view_id: str,
    viewer_role: str,
    locales: Mapping[str, Mapping[str, str]],
    language: str,
    default_locale: str,
    derived_local: Mapping[str, Any],
    authorize_action: Callable[[Mapping[str, Any]], bool] | None,
    diagnostics: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if not isinstance(raw_view, Mapping):
        return None
    if "surface" in raw_view:
        raw_surface = raw_view.get("surface")
        if not isinstance(raw_surface, str) or raw_surface not in VIEW_SURFACES:
            diagnostics.append(view_diagnostic(
                "view_template_invalid", "surface", view_id=view_id, plugin_id=plugin_id,
            ))
            return None
        surface = raw_surface
    else:
        surface = MECHANICS_DEFAULT_SURFACES.get(hook, "ledger_card")
    root_template = {str(key): value for key, value in raw_view.items() if key != "surface"}
    blockers = validate_view_template(
        root_template,
        plugin_id=plugin_id,
        mechanics_contribution_ids=(contribution_id,),
    )
    if blockers:
        diagnostics.append(view_diagnostic(
            "view_template_invalid", blockers[0], view_id=view_id, plugin_id=plugin_id,
        ))
        return None
    context = ViewRenderContext(
        plugin_id=plugin_id,
        viewer_role=viewer_role,
        locales=locales,
        language=language,
        default_locale=default_locale,
        derived=derived_local,
        authorize_action=authorize_action,
    )
    root = render_view_root(root_template, context)
    if root is None:
        return None
    return {
        "surface": surface,
        "view_id": view_id,
        "target": {"kind": "mechanics", "contribution_id": contribution_id},
        "root": root,
        "diagnostics": list(context.diagnostics),
    }


def _action_accepts_empty_params(schema: Any) -> bool:
    """Return True only when ``{}`` is a valid params object under ``schema``."""
    from src.plugin_host.mechanics.intent_schema import validate_intent_params

    if schema is None:
        return True
    if not isinstance(schema, Mapping):
        return False
    if schema.get("type") not in (None, "object"):
        return False
    try:
        validate_intent_params(schema, {})
    except Exception:
        return False
    return True


def _synthesized_mechanics_actionbar(
    offered: list[Mapping[str, Any]],
    rendered_mechanics: list[dict[str, Any]],
    *,
    viewer_role: str,
    language: str,
    authorize_action: Callable[[Mapping[str, Any]], bool],
    diagnostics: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Synthetic action_bar panels for offered mechanics actions without own view.

    Only actions whose intent_schema accepts an empty ``{}`` params object get a
    one-click button (``params`` stays ``{}``); actions that require params or
    use non-object / enum schemas are shown as plain label text so params such
    as ``target`` are never fabricated.
    """
    if not offered:
        return []
    existing_view_ids = {str(entry.get("view_id") or "") for entry in rendered_mechanics}
    rendered_actionbar_views = {
        str(entry.get("view_id") or "")
        for entry in rendered_mechanics
        if str(entry.get("surface") or "") == "action_bar"
    }
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in offered:
        action_id = str(item.get("id") or "")
        split = _split_pack_namespace(str(item.get("source") or ""))
        if split is None or not action_id or action_id in existing_view_ids:
            continue
        if isinstance(item.get("view"), Mapping):
            continue
        plugin_id, contribution_id = split
        if f"module:{plugin_id}:{contribution_id}.available_actions" in rendered_actionbar_views:
            continue
        needs_params = not _action_accepts_empty_params(item.get("intent_schema"))
        short_name = action_id.rsplit(".", 1)[-1]
        grouped.setdefault((plugin_id, contribution_id), []).append({
            "short": short_name,
            "action_id": action_id,
            "needs_params": needs_params,
        })

    synthesized: list[dict[str, Any]] = []
    for (plugin_id, contribution_id), rows in sorted(grouped.items()):
        children: list[dict[str, Any]] = []
        for row in rows:
            if row["needs_params"]:
                children.append({"component": "text", "text": row["short"]})
            else:
                children.append({
                    "component": "button",
                    "label": row["short"],
                    "action": {
                        "type": "mechanics.action", "action": row["action_id"], "params": {},
                    },
                })
        entry = _render_mechanics_view(
            {"component": "card", "children": children},
            hook="action",
            plugin_id=plugin_id,
            contribution_id=contribution_id,
            view_id=f"module:{plugin_id}:{contribution_id}.offered_action_bar",
            viewer_role=viewer_role,
            locales={},
            language=language,
            default_locale="en",
            derived_local={},
            authorize_action=authorize_action,
            diagnostics=diagnostics,
        )
        if entry is not None and entry["root"].get("children"):
            synthesized.append(entry)
    return synthesized


async def project_game_views(
    dependencies: Any,
    resources: Any,
    game_key: str,
    *,
    requester_id: str,
    requester_is_gm: bool = False,
    surface: str = "",
    language: str = "",
    read_only: bool = False,
    custom_kind_records_provider: Callable[[], tuple[Mapping[str, Any], bool]] | None = None,
) -> dict[str, Any]:
    """Project static module views plus mechanics hook views for one game viewer."""

    from src.engine.staged_transaction import fork_domain_state
    from src.rulesets.remote_adapter import RemoteRulesetRuntimeAdapter

    try:
        parsed_key = dependencies.parse_game_key(game_key)
        instance = dependencies.get_instance(parsed_key)
    except Exception:
        instance = None
    if instance is None:
        return {
            "ok": False,
            "error_code": "GAME_NOT_FOUND",
            "error": t("webui.errors.game_not_found"),
        }
    requester_id = str(requester_id or "")
    if not requester_id:
        return {
            "ok": False,
            "error_code": "auth_required",
            "error": t("webui.services.ruleset_gameplay.game_session_required"),
        }
    if not requester_is_gm:
        players = getattr(instance, "players", None)
        if not isinstance(players, Mapping) or requester_id not in players:
            return {
                "ok": False,
                "error_code": "PLAYER_NOT_IN_GAME",
                "error": t("webui.services.ruleset_gameplay.player_not_in_game"),
            }
    viewer_role = "gm" if requester_is_gm else "player"
    effective_requester = (
        str(getattr(instance, "gm_uid", "") or "") if requester_is_gm else requester_id
    )
    locale = str(language or getattr(instance, "language", "") or "en")
    diagnostics: list[dict[str, Any]] = []

    runtime = None
    try:
        rule = dependencies.load_rule_for_game(instance)
        if rule is not None:
            runtime = dependencies.ruleset_registry.resolve(rule.template)
    except Exception:
        runtime = None

    allowed_intents: set[str] = set()
    if runtime is not None:
        call = getattr(runtime, "available_intents", None)
        if callable(call):
            try:
                if isinstance(runtime, RemoteRulesetRuntimeAdapter):
                    available = await asyncio.to_thread(call, instance, effective_requester)
                else:
                    available = call(instance, effective_requester)
            except Exception:
                available = []
            if isinstance(available, list):
                allowed_intents = {
                    str(item.get("type") or "")
                    for item in available
                    if isinstance(item, Mapping) and item.get("type")
                }

    # Snapshot under the live lock, then run untrusted mechanics hooks off the
    # event loop against the forked copy.
    async with instance._lock:
        snapshot = fork_domain_state(instance)
    runtime_id = ruleset_runtime.bound_runtime_id(snapshot)
    adventure_binding = dict(getattr(snapshot, "adventure_binding", {}) or {})
    adventure_source_id = str(adventure_binding.get("source_id") or "")
    players = getattr(snapshot, "players", None)
    subject_uid = ""
    if isinstance(players, Mapping):
        if effective_requester in players:
            subject_uid = effective_requester
        elif requester_id in players:
            subject_uid = requester_id

    service = getattr(dependencies, "mechanics", None)
    binding_factory = getattr(dependencies, "mechanics_binding", None)
    binding = binding_factory(runtime_id) if callable(binding_factory) and runtime_id else None
    compute_mechanics = bool(service is not None and binding is not None) and (
        not surface or surface not in _MECHANICS_FREE_SURFACES
    )

    def _compute_mechanics() -> dict[str, Any]:
        result: dict[str, Any] = {
            "admit_ok": False,
            "derived": {},
            "derive_views": {},
            "actions_views": {},
            "offered": [],
        }
        if not compute_mechanics or service is None or binding is None:
            return result
        entity_resolver = None
        resolver_factory = getattr(binding, "entity_resolver", None)
        if callable(resolver_factory):
            try:
                entity_resolver = resolver_factory(
                    snapshot, actor_ref="", viewer_is_gm=requester_is_gm,
                )
            except Exception:
                entity_resolver = None
        subject_ref = f"player:{subject_uid}" if subject_uid else ""
        admit_ok = False
        admitted_actor_ref = ""
        try:
            admission = binding.admit_action(
                snapshot, requester_id=effective_requester, requester_is_gm=requester_is_gm,
            )
            admit_ok = not str(getattr(admission, "error_code", "") or "")
            if admit_ok:
                admitted_actor_ref = str(getattr(admission, "actor_ref", "") or "")
            if not subject_ref and admit_ok:
                # A GM without a seat proxies the current combat actor (policy
                # shared with mechanics.action admission); outside combat there
                # is nothing to derive for.
                subject_ref = admitted_actor_ref
        except Exception:
            admit_ok = False
        result["admit_ok"] = admit_ok
        action_subject_ref = (
            admitted_actor_ref if (admit_ok and admitted_actor_ref) else subject_ref
        )
        if not subject_ref and not action_subject_ref:
            return result
        round_index, turn_index = binding.combat_indices(snapshot)
        derived_overlay = None
        if subject_ref:
            try:
                derived_overlay = service.derive_overlay(
                    snapshot,
                    subject_ref=subject_ref,
                    viewer_is_gm=requester_is_gm,
                    locale=locale,
                    round_index=round_index,
                    turn_index=turn_index,
                    entity_resolver=entity_resolver,
                )
            except Exception:
                derived_overlay = None
                logger.debug("mechanics derive overlay skipped for views", exc_info=True)
        actions_overlay = None
        if action_subject_ref:
            try:
                actions_overlay = service.available_actions(
                    snapshot,
                    subject_ref=action_subject_ref,
                    viewer_is_gm=requester_is_gm,
                    locale=locale,
                    scope="actor",
                    round_index=round_index,
                    turn_index=turn_index,
                    entity_resolver=entity_resolver,
                )
            except Exception:
                actions_overlay = None
                logger.debug("mechanics actions overlay skipped for views", exc_info=True)
        if derived_overlay is not None:
            result["derived"] = dict(getattr(derived_overlay, "derived", {}) or {})
            result["derive_views"] = dict(getattr(derived_overlay, "views", {}) or {})
        if actions_overlay is not None:
            result["actions_views"] = dict(getattr(actions_overlay, "views", {}) or {})
            result["offered"] = [
                item for item in (getattr(actions_overlay, "actions", ()) or ())
                if isinstance(item, Mapping)
            ]
        return result

    mechanics: dict[str, Any] = {
        "admit_ok": False, "derived": {}, "derive_views": {}, "actions_views": {}, "offered": [],
    }
    if compute_mechanics:
        try:
            mechanics = await asyncio.to_thread(_compute_mechanics)
        except Exception:
            logger.debug("mechanics views projection skipped", exc_info=True)

    derived_map: Mapping[str, Any] = mechanics.get("derived") or {}
    derive_views: Mapping[str, Any] = mechanics.get("derive_views") or {}
    actions_views: Mapping[str, Any] = mechanics.get("actions_views") or {}
    offered: list[Mapping[str, Any]] = list(mechanics.get("offered") or [])
    offered_ids = {str(item.get("id") or "") for item in offered if item.get("id")}
    admit_ok = bool(mechanics.get("admit_ok"))
    derived_local_by_pack: dict[str, dict[str, Any]] = {}
    for pack_ns in derive_views:
        derived_local_by_pack[str(pack_ns)] = _local_derived(derived_map, str(pack_ns))
    for pack_ns in actions_views:
        derived_local_by_pack.setdefault(
            str(pack_ns), _local_derived(derived_map, str(pack_ns)),
        )
    for item in offered:
        source = str(item.get("source") or "")
        if source and source not in derived_local_by_pack:
            derived_local_by_pack[source] = _local_derived(derived_map, source)

    def authorize_action(action: Mapping[str, Any]) -> bool:
        if read_only:
            return False
        kind = action.get("type")
        if kind == "mechanics.action":
            raw = str(action.get("action") or "")
            match = VIEW_ACTION_RE.fullmatch(raw)
            return bool(admit_ok and match is not None and raw in offered_ids)
        if kind == "intent":
            return str(action.get("name") or "") in allowed_intents
        return False

    def pack_locales(plugin_id: str) -> tuple[Mapping[str, Mapping[str, str]], str]:
        default_locale = "zh-CN"
        locales: Mapping[str, Mapping[str, str]] = {}
        if resources is None:
            return locales, default_locale
        try:
            runtime_obj = resources.runtime(plugin_id)
            manifest = dict(getattr(runtime_obj, "manifest", {}) or {})
            default_locale = str(manifest.get("default_locale") or "zh-CN")
            directory = getattr(runtime_obj, "directory", None)
            if directory is not None:
                loaded, _blockers = load_view_locales(directory)
                locales = loaded
        except Exception:
            pass
        return locales, default_locale

    rendered_mechanics: list[dict[str, Any]] = []
    for pack_ns, raw_view in derive_views.items():
        split = _split_pack_namespace(str(pack_ns))
        if split is None:
            continue
        plugin_id, contribution_id = split
        locales, default_locale = pack_locales(plugin_id)
        entry = _render_mechanics_view(
            raw_view,
            hook="derive",
            plugin_id=plugin_id,
            contribution_id=contribution_id,
            view_id=f"{pack_ns}.derive",
            viewer_role=viewer_role,
            locales=locales,
            language=locale,
            default_locale=default_locale,
            derived_local=derived_local_by_pack.get(str(pack_ns), {}),
            authorize_action=authorize_action,
            diagnostics=diagnostics,
        )
        if entry is not None:
            rendered_mechanics.append(entry)
    for pack_ns, raw_view in actions_views.items():
        split = _split_pack_namespace(str(pack_ns))
        if split is None:
            continue
        plugin_id, contribution_id = split
        locales, default_locale = pack_locales(plugin_id)
        entry = _render_mechanics_view(
            raw_view,
            hook="available_actions",
            plugin_id=plugin_id,
            contribution_id=contribution_id,
            view_id=f"{pack_ns}.available_actions",
            viewer_role=viewer_role,
            locales=locales,
            language=locale,
            default_locale=default_locale,
            derived_local=derived_local_by_pack.get(str(pack_ns), {}),
            authorize_action=authorize_action,
            diagnostics=diagnostics,
        )
        if entry is not None:
            rendered_mechanics.append(entry)
    for action in offered:
        raw_view = action.get("view")
        if not isinstance(raw_view, Mapping):
            continue
        action_id = str(action.get("id") or "")
        source = str(action.get("source") or "")
        split = _split_pack_namespace(source)
        if split is None or not action_id:
            continue
        plugin_id, contribution_id = split
        locales, default_locale = pack_locales(plugin_id)
        entry = _render_mechanics_view(
            raw_view,
            hook="action",
            plugin_id=plugin_id,
            contribution_id=contribution_id,
            view_id=action_id,
            viewer_role=viewer_role,
            locales=locales,
            language=locale,
            default_locale=default_locale,
            derived_local=derived_local_by_pack.get(source, {}),
            authorize_action=authorize_action,
            diagnostics=diagnostics,
        )
        if entry is not None:
            rendered_mechanics.append(entry)

    if surface in ("", "action_bar") and admit_ok and not read_only:
        rendered_mechanics.extend(_synthesized_mechanics_actionbar(
            offered,
            rendered_mechanics,
            viewer_role=viewer_role,
            language=locale,
            authorize_action=authorize_action,
            diagnostics=diagnostics,
        ))
    if surface:
        rendered_mechanics = [item for item in rendered_mechanics if item["surface"] == surface]
    rendered_mechanics.sort(key=lambda item: (item["surface"], item["view_id"]))

    static_surfaces: list[dict[str, Any]] = []
    if resources is not None:
        installed_ids = _installed_views_modules(
            resources,
            runtime_id=runtime_id,
            adventure_source_id=adventure_source_id,
            instance=snapshot,
        )
        custom_sink: Mapping[str, Any] = {}
        custom_ok = False
        if installed_ids and _modules_need_custom_kind_records(
            resources, installed_ids, surface=surface,
        ):
            provider = custom_kind_records_provider or getattr(
                dependencies, "custom_view_records_provider", None,
            )
            if callable(provider):
                from src.webui.content_scope import call_with_optional_instance

                try:
                    custom_sink, custom_ok = await asyncio.to_thread(
                        call_with_optional_instance, provider, instance=snapshot,
                    )
                except Exception as exc:
                    logger.warning("custom view records provider failed (%s); using raw module records", exc)
                    custom_sink, custom_ok = {}, False
        for module_id in installed_ids:
            module_composed = custom_sink.get(module_id) if custom_ok and module_id in custom_sink else None
            custom_override = (
                _custom_override_for_module(resources, module_id, module_composed)
                if isinstance(module_composed, Mapping) else None
            )
            projected = project_module_views(
                resources,
                module_id,
                surface=surface,
                language=locale,
                viewer_role=viewer_role,
                authorize_action=authorize_action,
                custom_kind_records_override=custom_override,
            )
            if projected.get("ok"):
                for item in projected.get("surfaces") or []:
                    row = dict(item)
                    row["module_id"] = module_id
                    static_surfaces.append(row)
                diagnostics.extend(projected.get("diagnostics") or [])

    surfaces_out: list[dict[str, Any]] = []
    for item in [*static_surfaces, *rendered_mechanics]:
        row = dict(item)
        row["in_game_mounted"] = str(row.get("surface") or "") in IN_GAME_MOUNTED_VIEW_SURFACES
        surfaces_out.append(row)

    return {
        "ok": True,
        "game_key": str(game_key),
        "viewer_role": viewer_role,
        "language": locale,
        "surfaces": surfaces_out,
        "diagnostics": diagnostics,
    }


__all__ = [
    "IN_GAME_MOUNTED_VIEW_SURFACES",
    "MODULE_NOT_FOUND_ERROR",
    "project_game_views",
    "project_module_views",
]

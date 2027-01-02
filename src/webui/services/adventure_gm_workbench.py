"""Read-only GM scene/source workbench projection (R5a-1).

Composes the exact same ``SceneProjection`` and ``AdventureSourceReader`` that
the AI turn context consumes.  All mutations stay with the existing R1-5 and
R3b-4 server commands; this module never writes a save.  Dependencies are
explicit so routes cannot reach private WebAPI members.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from src.adventures.source_reading import (
    AdventureSourceReadingDependencies,
    AdventureSourceService,
    SourceReadingError,
)

DEEP_LINK_REF_PREFIXES = (
    "source_block:", "source_section:", "scene:", "npc:", "monster:", "handout:", "node:",
)
ACTOR_REF_PREFIXES = ("npc:", "monster:")
PROGRESS_KEYS = (
    "active_nodes", "completed_nodes", "closed_nodes", "node_closures",
    "focused_node_id", "scene_anchor", "scene_anchor_conflict",
    "narration_activations", "selected_choices", "choice_requests",
    "ending_node_id", "completion_suggestions", "progress_events",
)
SHARED_SOURCE_STATUS = "pending-r1-6"


class GmSceneWorkbenchError(ValueError):
    """Typed GM workbench failure with stable error code and HTTP status hint."""

    def __init__(self, code: str, message: str = "", *, status: int = 400) -> None:
        super().__init__(message or code)
        self.code = code
        self.status = int(status)


@dataclass(frozen=True)
class GmSceneWorkbenchDependencies:
    """Explicit, injectable collaborators for the GM read-only workbench."""

    get_game: Callable[[str], Any]
    is_gm: Callable[[Any, str], bool]
    resolve_adventure: Callable[[Any], Any]
    turn_context_view: Callable[[Any], dict[str, Any]]
    game_adventure_projection: Callable[[str, bool, str], dict[str, Any] | None]
    progress_snapshot: Callable[[Any], dict[str, Any]]
    last_context_trace: Callable[[Any], dict[str, Any] | None]
    reveals_snapshot: Callable[[Any], dict[str, Any]] | None = None


def ai_audit_payload(trace: dict[str, Any] | None) -> dict[str, Any] | None:
    """Whitelist safe AI execution facts; never expose provider credentials."""

    if not isinstance(trace, dict):
        return None
    turn_context = trace.get("turn_context")
    turn_context = turn_context if isinstance(turn_context, dict) else {}
    execution = trace.get("execution")
    execution = execution if isinstance(execution, dict) else {}
    execution_out = {
        key: execution[key]
        for key in ("tier", "work_type", "profile_name", "source_lookup_status", "tool_calls")
        if key in execution and isinstance(execution[key], (str, int, bool, list, dict))
    }
    return {
        "recipe": str(turn_context.get("recipe") or trace.get("recipe") or ""),
        "consumer": str(turn_context.get("consumer") or ""),
        "execution": execution_out,
        "prompt_tokens": trace.get("prompt_tokens"),
        "limit_tokens": trace.get("limit_tokens"),
        "recorded_at": str(trace.get("recorded_at") or ""),
    }


def sanitized_progress(raw: Any) -> dict[str, Any]:
    """Return only authoritative progress keys; missing keys stay absent."""

    if not isinstance(raw, dict):
        return {}
    return {key: raw[key] for key in PROGRESS_KEYS if key in raw}


def _deep_link(game_key: str, adventure_id: str, ref: str) -> dict[str, str]:
    return {
        "game_key": str(game_key),
        "adventure_id": str(adventure_id),
        "ref": str(ref),
        "route": f"/api/games/{game_key}/gm/source?ref={ref}",
    }


def _validate_ref(ref: Any) -> tuple[str, str]:
    raw = str(ref or "")
    if not raw or len(raw) > 180:
        raise GmSceneWorkbenchError("source_ref_invalid", "ref is invalid", status=400)
    prefix, _, target = raw.partition(":")
    if f"{prefix}:" not in DEEP_LINK_REF_PREFIXES or not target:
        raise GmSceneWorkbenchError("source_ref_invalid", "ref prefix is invalid", status=400)
    return raw, target


class AdventureGmWorkbenchService:
    """GM-only read model over one bound adventure and its active run."""

    def __init__(self, deps: GmSceneWorkbenchDependencies) -> None:
        self._deps = deps
        self._source_service = AdventureSourceService(AdventureSourceReadingDependencies(
            get_game=deps.get_game,
            resolve_adventure=deps.resolve_adventure,
            is_gm=deps.is_gm,
        ))

    def _authorize(self, game_key: str, run_id: str, owner: str) -> tuple[Any, dict[str, Any]]:
        game = self._deps.get_game(str(game_key or ""))
        if game is None:
            raise GmSceneWorkbenchError("game_not_found", "game does not exist", status=404)
        if not self._deps.is_gm(game, str(owner or "")):
            raise PermissionError("GM access required")
        if not run_id or str(run_id) != str(getattr(game, "run_id", "") or ""):
            raise GmSceneWorkbenchError("run_mismatch", "run changed; refresh first", status=409)
        toc = self._source_service.toc(str(game_key), str(run_id), str(owner))
        return game, toc

    def _known_refs(self, toc: dict[str, Any], graph_projection: dict[str, Any]) -> set[str]:
        refs = {str(item.get("ref") or "") for item in toc.get("sections", []) if isinstance(item, dict)}
        refs.update(str(item.get("ref") or "") for item in toc.get("blocks", []) if isinstance(item, dict))
        for key, prefix in (("scenes", "scene:"), ("npcs", "npc:"), ("handouts", "handout:")):
            rows = graph_projection.get(key)
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict) and row.get("id"):
                        refs.add(f"{prefix}{row['id']}")
        nodes = graph_projection.get("nodes")
        if isinstance(nodes, list):
            for node in nodes:
                if isinstance(node, dict) and node.get("id"):
                    refs.add(f"node:{node['id']}")
        return refs

    def current_scene(
        self,
        game_key: str,
        run_id: str,
        owner: str,
        *,
        ref: str = "",
    ) -> dict[str, Any]:
        """One read-only projection for human GM, consistent with AI's view."""

        game, toc = self._authorize(game_key, run_id, owner)
        view = self._deps.turn_context_view(game) or {}
        adapter_result = self._deps.game_adventure_projection(str(game_key), True, str(owner))
        adventure = adapter_result.get("adventure") if isinstance(adapter_result, dict) else None
        if not isinstance(adventure, dict) or not adventure.get("available"):
            reason = str(adventure.get("reason") or "package_unavailable") if isinstance(adventure, dict) else "package_unavailable"
            return {
                "ok": True,
                "available": False,
                "reason": reason,
                "projection": None,
                "adventure": (adventure or {}).get("binding") if isinstance(adventure, dict) else {},
                "permissions": {"gm_only": True, "run_id": str(run_id), "owner": str(owner)},
                "shared_sources": {"status": SHARED_SOURCE_STATUS, "resolution": "adventure-local-only"},
            }
        graph_projection = adventure.get("projection")
        graph_projection = graph_projection if isinstance(graph_projection, dict) else {}
        progress = sanitized_progress(self._deps.progress_snapshot(game))
        scene_view = view.get("scene_view") if isinstance(view.get("scene_view"), dict) else {}
        if not scene_view:
            scene_view = {
                "current_scene": graph_projection.get("current_scene"),
                "focused_node_id": progress.get("focused_node_id"),
                "scene_status": "unresolved",
            }
        known = self._known_refs(toc, graph_projection)
        deep_link = None
        if ref:
            raw, _target = _validate_ref(ref)
            if raw not in known:
                raise GmSceneWorkbenchError("source_ref_unknown", "ref is not in the bound adventure", status=404)
            deep_link = _deep_link(game_key, str(adventure.get("binding", {}).get("adventure_id", "")), raw)
        provenance = toc.get("adventure") or {}
        return {
            "ok": True,
            "available": True,
            "permissions": {"gm_only": True, "run_id": str(run_id), "owner": str(owner)},
            "adventure": provenance,
            "recipe": str(view.get("recipe") or "legacy"),
            "scene_view": scene_view,
            "projection": view.get("projection"),
            "dialogue_projection": view.get("dialogue_projection"),
            "actor_view_boundary": view.get("actor_view_boundary"),
            "graph_projection": graph_projection,
            "progress": progress,
            "source_catalog": toc,
            "reveals": adventure.get("reveals") or {},
            "scene_objectives": adventure.get("scene_objectives") or {},
            "ai_audit": ai_audit_payload(self._deps.last_context_trace(game)),
            "shared_sources": {"status": SHARED_SOURCE_STATUS, "resolution": "adventure-local-only"},
            "deep_link": deep_link,
        }

    def read_source(
        self,
        game_key: str,
        run_id: str,
        owner: str,
        ref: str,
        *,
        cursor: str = "",
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Read one full source block or one complete-block section page."""

        _game, toc = self._authorize(game_key, run_id, owner)
        raw, _target = _validate_ref(ref)
        if raw.startswith("source_block:"):
            result = self._source_service.read_block(str(game_key), str(run_id), str(owner), raw)
        elif raw.startswith("source_section:"):
            result = self._source_service.read_section(
                str(game_key), str(run_id), str(owner), raw, cursor=cursor, limit=limit,
            )
        else:
            raise GmSceneWorkbenchError("source_ref_invalid", "not a source block or section", status=400)
        adventure_id = str((toc.get("adventure") or {}).get("adventure_id") or "")
        result["deep_link"] = _deep_link(game_key, adventure_id, raw)
        return result

    def relations(self, game_key: str, run_id: str, owner: str, ref: str) -> dict[str, Any]:
        """Resolve parent/child, see-also, backlinks and NPC actor views."""

        _game, toc = self._authorize(game_key, run_id, owner)
        raw, _target = _validate_ref(ref)
        if raw.startswith(("source_block:", "source_section:", "npc:")):
            return self._source_service.relations(str(game_key), str(run_id), str(owner), raw)
        raise GmSceneWorkbenchError("source_ref_invalid", "relations support source and npc refs", status=400)

    def search(
        self,
        game_key: str,
        run_id: str,
        owner: str,
        query: str,
        *,
        section_ref: str = "",
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Bounded search returning only ref/name/path candidates."""

        self._authorize(game_key, run_id, owner)
        if section_ref and not str(section_ref).startswith("source_section:"):
            raise GmSceneWorkbenchError("source_ref_invalid", "section_ref must be a source_section ref", status=400)
        return self._source_service.search(
            str(game_key), str(run_id), str(owner), str(query),
            section_ref=str(section_ref), limit=limit,
        )

    def _actor_block(self, game_key: str, run_id: str, owner: str, ref: str,
                     *, role: str = "", usage_hint: str = "") -> dict[str, Any]:
        try:
            payload = self._source_service.read_block(str(game_key), str(run_id), str(owner), ref)
        except SourceReadingError as exc:
            if exc.code == "source_ref_unknown":
                return {"ref": ref, "missing": True, "role": role, "usage_hint": usage_hint}
            raise
        block = dict(payload.get("block") or {})
        block["role"] = role
        block["usage_hint"] = usage_hint
        return block

    def actor_dossier(self, game_key: str, run_id: str, owner: str, ref: str) -> dict[str, Any]:
        """Four-view GM actor dossier over immutable template + run state (R5a-3)."""

        game, toc = self._authorize(game_key, run_id, owner)
        raw, actor_id = _validate_ref(ref)
        prefix, _, _ = raw.partition(":")
        if f"{prefix}:" not in ACTOR_REF_PREFIXES:
            raise GmSceneWorkbenchError("source_ref_invalid", "ref must be npc: or monster:", status=400)
        resolution = self._deps.resolve_adventure(game)
        bundle = getattr(resolution, "bundle", resolution)
        entities = getattr(bundle, "entities", None)
        entities = entities if isinstance(entities, dict) else {}
        table = entities.get(prefix)
        entity = table.get(actor_id) if isinstance(table, dict) else None
        if not isinstance(entity, dict):
            raise GmSceneWorkbenchError("source_ref_unknown", "actor is not in the bound adventure", status=404)

        source_refs = [
            dict(item) for item in (entity.get("source_refs") or [])
            if isinstance(item, dict)
        ]
        raw_view = entity.get("actor_view")
        actor_view = raw_view if isinstance(raw_view, dict) else None
        knowledge_refs = [
            str(item) for item in (actor_view.get("knowledge_refs") or []) if isinstance(item, str)
        ] if actor_view else []
        dialogue_refs = [
            str(item) for item in (actor_view.get("dialogue_refs") or []) if isinstance(item, str)
        ] if actor_view else []
        read = lambda entry: self._actor_block(
            game_key, run_id, owner, str(entry.get("ref") or ""),
            role=str(entry.get("role") or ""),
            usage_hint=str(entry.get("usage_hint") or ""),
        )
        truth = [read(item) for item in source_refs if str(item.get("ref") or "").startswith("source_block:")]
        knowledge = [read({"ref": item}) for item in knowledge_refs if item.startswith("source_block:")]
        dialogue = [read({"ref": item}) for item in dialogue_refs if item.startswith("source_block:")]
        exposure = [
            {"ref": item, "usage_hint": str((actor_view or {}).get("usage_hint") or "")}
            for item in dialogue_refs + knowledge_refs
        ]
        statblock = entity.get("statblock")
        progress = sanitized_progress(self._deps.progress_snapshot(game))
        reveals_snapshot = self._deps.reveals_snapshot
        revealed = sorted(str(key) for key in (reveals_snapshot(game) or {})) if reveals_snapshot else []
        return {
            "ok": True,
            "ref": raw,
            "name": str(entity.get("name") or actor_id),
            "permissions": {"gm_only": True, "run_id": str(run_id), "player_has_secret_access": False},
            "adventure": toc.get("adventure") or {},
            "deep_link": _deep_link(
                game_key, str((toc.get("adventure") or {}).get("adventure_id") or ""), raw,
            ),
            "roleplay": {
                "actor_view_declared": actor_view is not None,
                "truth": truth,
                "knowledge": knowledge,
                "dialogue": dialogue,
                "exposure": exposure,
                "description": str(entity.get("description") or ""),
            },
            "mechanics": {
                "available": isinstance(statblock, dict) and bool(statblock),
                "statblock": statblock if isinstance(statblock, dict) else None,
                "template_ref": raw,
            },
            "run": {
                "known_refs": list(progress.get("known_refs") or []) if isinstance(progress.get("known_refs"), list) else [],
                "revealed": revealed,
                "active_nodes": list(progress.get("active_nodes") or []) if isinstance(progress.get("active_nodes"), list) else [],
                "closed_nodes": list(progress.get("closed_nodes") or []) if isinstance(progress.get("closed_nodes"), list) else [],
                "focused_node_id": progress.get("focused_node_id") or "",
                "scene_anchor": progress.get("scene_anchor") or "",
            },
            "source": {
                "source_refs": source_refs,
                "actor_view": actor_view,
                "provenance": [
                    {"ref": item.get("ref"), "provenance": item.get("provenance"), "evidence": item.get("evidence")}
                    for item in truth if item.get("provenance") or item.get("evidence")
                ],
                "see_also_refs": [
                    ref for item in truth
                    for ref in (item.get("see_also_refs") or []) if isinstance(ref, str)
                ],
            },
        }


def build_gm_scene_service(
    *,
    get_game: Callable[[str], Any],
    is_gm: Callable[[Any, str], bool],
    resolve_adventure: Callable[[Any], Any],
    turn_context_view: Callable[[Any], dict[str, Any]],
    game_adventure_projection: Callable[[str, bool, str], dict[str, Any] | None],
    progress_snapshot: Callable[[Any], dict[str, Any]],
    last_context_trace: Callable[[Any], dict[str, Any] | None],
    reveals_snapshot: Callable[[Any], dict[str, Any]] | None = None,
) -> AdventureGmWorkbenchService:
    """Explicit composition helper for the WebAPI composition root."""

    return AdventureGmWorkbenchService(GmSceneWorkbenchDependencies(
        get_game=get_game,
        is_gm=is_gm,
        resolve_adventure=resolve_adventure,
        turn_context_view=turn_context_view,
        game_adventure_projection=game_adventure_projection,
        progress_snapshot=progress_snapshot,
        last_context_trace=last_context_trace,
        reveals_snapshot=reveals_snapshot,
    ))


def map_gm_error(exc: Exception) -> tuple[int, str]:
    """Map typed GM/source errors to (status, error_code) without spoilers."""

    if isinstance(exc, PermissionError):
        return 403, "gm_only"
    if isinstance(exc, GmSceneWorkbenchError):
        return exc.status, exc.code
    if isinstance(exc, SourceReadingError):
        code = str(exc.code)
        if code in {"source_ref_invalid", "invalid_cursor", "invalid_limit", "invalid_query"}:
            return 400, code
        if code in {"source_ref_unknown", "game_not_found"}:
            return 404, code
        if code in {"run_mismatch", "adventure_binding_changed"}:
            return 409, code
        return 409, code
    return 400, "gm_scene_unavailable"


__all__ = [
    "DEEP_LINK_REF_PREFIXES",
    "GmSceneWorkbenchDependencies",
    "GmSceneWorkbenchError",
    "AdventureGmWorkbenchService",
    "ai_audit_payload",
    "build_gm_scene_service",
    "map_gm_error",
    "sanitized_progress",
]

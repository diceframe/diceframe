"""Product-path doctor and smoke checks for D&D ``tactical`` Plan v2 packages.

Plan v1 ``doctor``/``smoke`` are left untouched.  ``doctor_v2`` reuses the
shared catalog/world/visibility/budget/gate helpers and runs a v2-specific
entity matrix, strict leaf/ending graph checks and a pure-logic simulation that
mirrors ``complete_adventure_node`` (all five outcome types, handout/fact reveal
preconditions and all three progress event kinds).  ``smoke_v2`` runs the real
product assembly + sandbox combat smoke and adds a second real install pass
verifying materialized scene backgrounds (through the map-background serving
path) and story-mode ``encounter_ref`` combat through ``resolve_v2_encounter_access``.
"""

from __future__ import annotations

import asyncio
import copy
import random
import shutil
import tempfile
from collections import Counter, deque
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from scripts.package_plugin import make_zip
from scripts.validate_content_module import validate_module
from src.adventures.bundle import AdventureBundleError, AdventureBundleLoader
from src.adventures.graph_v2 import (
    ENDING_NODE_TYPE,
    AdventureGraphV2Error,
    reachable_nodes,
    validate_graph_v2,
)
from src.adventures.materialization import MAX_OPS_PER_BATCH
from src.adventures.outcomes import OutcomeError, outcomes_to_intents
from src.adventures.progress import (
    complete_milestone,
    complete_node,
    complete_objective,
    ending_node_id,
    new_progress,
)
from src.adventures.reveals import handout_entity_id, validate_handout_image_path
from src.adventures.scene_templates import (
    build_materialized_scene_document,
    lookup_node_scene_template,
    scene_source_identity,
    stable_portable_scene_id,
)
from src.compat.foundry.import_plan import sanitize_scene_document
from src.content_modules.refs import PORTABLE_SCENE_SCHEMA
from src.engine.game_instance import GameInstance
from src.engine.world.read import world_facts
from src.engine.world_state import apply_ops_to_state, fresh_world_state
from tools.df_import.build import CATALOG_DIR, validate_packaged_image
from tools.df_import.doctor import (
    _check_budgets,
    _check_degradations,
    _check_provenance,
    _check_visibility,
    _contains_key,
    _finalize,
)
from tools.df_import.doctor_common import (
    _add,
    _is_gm_reference,
    _is_terminal,
    _load_json,
    _node_index,
    _node_map,
)
from tools.df_import.doctor_graph import (
    MAX_SIM_STATES,
    _check_forced_entry,
    _check_transition_gates,
    _initial_world_state,
    _state_key,
)
from tools.df_import.doctor_world import _check_catalogs, _check_smoke_issues, _check_world
from tools.df_import.plan import blocker_issues
from tools.df_import.plan_check_v2 import check_plan_v2
from tools.df_import.plan_schema import (
    ADVENTURE_COMPILE_ONLY_KEYS,
    HANDOUT_MEDIA_ROLE,
)
from tools.df_import.plan_v2 import (
    graph_v2_from_plan,
    normalize_plan_v2,
    source_library_has_content,
)
from tools.df_import.product_harness import (
    attach_adventure_resolver,
    resolve_plugin_adventure,
    story_combat_engine,
)
from tools.df_import.smoke import (
    MAX_COMBAT_STEPS,
    PARTY,
    _build_party,
    _make_api,
    run_smoke,
)
from tools.df_import.v2_build import _packaged_specs_v2, _validate_handout_image

_SMOKE_COMBAT_OK = ("ended", "victory", "defeat")
_MAX_STORY_NODES = 8


# ---------------------------------------------------------------------------
# Story + scene product smoke
# ---------------------------------------------------------------------------



def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}

def _play_story_node(
    runtime: Any,
    players: list[dict[str, Any]],
    *,
    resolution: Any,
    node_id: str,
    world_id: str,
    language: str,
    seed: int,
) -> dict[str, Any]:
    from src.engine.modules import ruleset_runtime
    from src.engine.player_control import set_control
    from src.rulesets.dnd2024.play.contracts import resolve_v2_encounter_access

    inst = GameInstance(
        game_key=("web", f"v2-story-{node_id}", "bot"),
        world_id=world_id,
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language=language,
    )
    for index, sheet in enumerate(players):
        uid = PARTY[index][0]
        inst.players[uid] = {
            "character_name": sheet.get("character_name") or uid,
            "character_sheet": sheet,
        }
        if index == 0 and not inst.bind_ruleset_runtime(sheet["rule_binding"]):
            return {"node_id": node_id, "started": False, "outcome": "error", "errors": ["bind_ruleset"]}
        set_control(inst, uid, "ai")
    if not inst.bind_adventure(resolution.binding(world_id)):
        return {"node_id": node_id, "started": False, "outcome": "error", "errors": ["bind_adventure"]}
    try:
        bundle = runtime.load_adventure(inst, language)
    except Exception as exc:  # noqa: BLE001 - smoke reports runtime load failures
        return {"node_id": node_id, "started": False, "outcome": "error", "errors": [f"load_adventure: {exc}"]}
    if bundle is None:
        return {"node_id": node_id, "started": False, "outcome": "error", "errors": ["load_adventure None"]}

    progress = {
        "adventure_id": bundle.manifest.adventure_id,
        "active_nodes": [node_id],
        "completed_nodes": [],
    }
    access = resolve_v2_encounter_access(inst, bundle.adventure, progress, bundle=bundle)
    preset_id = str(access.encounter_preset_id or "")
    if access.mode != "story" or access.unprepared or not access.can_start:
        return {
            "node_id": node_id, "preset_id": preset_id, "started": False, "outcome": "error",
            "errors": [f"story access invalid: mode={access.mode} unprepared={access.unprepared} can_start={access.can_start}"],
        }
    engine = story_combat_engine(runtime, inst, access, language)
    if not any(p.get("id") == preset_id for p in engine.encounter_presets()):
        return {"node_id": node_id, "preset_id": preset_id, "started": False, "outcome": "error",
                "errors": ["story preset missing from engine preset table"]}
    rng = random.Random(seed)

    def apply(intent: dict[str, Any]) -> dict[str, Any]:
        version = int(ruleset_runtime.state(inst).get("version", 0) or 0)
        resolved = engine.resolve_intent(inst, {**intent, "expected_version": version}, rng)
        if not resolved.get("ok"):
            return resolved
        applied = engine.apply_batch(inst, resolved["event_batch"])
        if not applied.get("applied"):
            return {"ok": False, "error": f"apply_batch failed: {applied}"}
        return resolved

    started = apply({
        "intent_id": f"v2-story-{node_id}-start",
        "type": "combat.start",
        "submitted_by": "gm",
        "encounter_preset_id": preset_id,
        "encounter_instance_id": access.encounter_instance_id,
    })
    if not started.get("ok"):
        return {"node_id": node_id, "preset_id": preset_id, "started": False,
                "errors": [{"step": "start", "error": started}], "outcome": "error"}

    errors: list[dict[str, Any]] = []
    intents: Counter = Counter()
    steps = 0
    for step in range(MAX_COMBAT_STEPS):
        combat = (ruleset_runtime.state(inst) or {}).get("combat") or {}
        if combat.get("status") != "active":
            break
        intent = engine.next_automatic_intent(inst)
        if intent is None:
            errors.append({"step": step, "error": "no automatic intent"})
            break
        intents[str(intent.get("type"))] += 1
        resolved = apply(intent)
        if not resolved.get("ok"):
            errors.append({"step": step, "intent": intent.get("type"), "error": str(resolved)[:300]})
            break
        steps = step + 1

    combat = (ruleset_runtime.state(inst) or {}).get("combat") or {}
    if combat.get("status") != "active":
        outcome = "ended"
    else:
        outcome = "unfinished"
    return {
        "node_id": node_id,
        "preset_id": preset_id,
        "seed": seed,
        "started": True,
        "steps": steps,
        "rounds": int(combat.get("round", 0) or 0),
        "outcome": outcome,
        "intent_counts": dict(intents),
        "errors": errors,
    }


async def _run_v2_extra_smoke(
    plan: dict[str, Any], build_dir: Path, scratch: Path,
) -> dict[str, Any]:
    from src.engine.modules import tactical_scene
    from src.rulesets.dnd2024.runtime import Dnd2024Runtime

    module = plan["module"]
    plugin_id = str(module["plugin_id"])
    adventure_id = str(module.get("adventure_id") or f"plugin:{plugin_id}")
    world_id = str((plan.get("world") or {}).get("world_id") or "")
    language = str(module["language"])

    extra: dict[str, Any] = {
        "ok": False, "scenes_ok": False, "story_ok": False,
        "scene_details": [], "story_combat": [], "errors": [],
    }
    zip_path = scratch / f"{plugin_id}-v2.dfplugin"
    make_zip(build_dir, zip_path, overwrite=True)
    api, _host, store = _make_api(scratch / "data")
    try:
        installed = await api.import_module(zip_path.read_bytes())
        if not installed.get("ok"):
            extra["errors"].append(f"install: {str(installed)[:300]}")
            return extra
        enabled = await api.update_plugin_config(plugin_id, {"enabled": True})
        if not enabled.get("ok"):
            extra["errors"].append(f"enable: {str(enabled)[:300]}")
            return extra
        runtime = Dnd2024Runtime()
        attach_adventure_resolver(api, runtime)
        runtime.set_module_content_sources(api.module_content_sources)
        players = _build_party(runtime, language)
        created = await api.create_game(
            world_id,
            game_name=f"{plugin_id} v2 story smoke",
            rule_id="dnd2024_srd",
            players=players,
            language=language,
            adventure_id=adventure_id,
            adventure_source_kind="plugin",
            adventure_source_id=plugin_id,
        )
        if not created.get("ok") or not created.get("game_key"):
            extra["errors"].append(f"create_game: {str(created)[:300]}")
            return extra
        game_key = str(created["game_key"])
        instance = api.get_game_instance(game_key)
        if instance is None:
            extra["errors"].append("create_game returned a game_key but no instance is loaded")
            return extra
        bundle = runtime.load_adventure(instance, language)
        resolution = resolve_plugin_adventure(api, adventure_id, language, plugin_id=plugin_id)
        default_source = f"adventure:{bundle.manifest.adventure_id[:119]}"
        source_identity = scene_source_identity(resolution, default_source)
        scenes = tactical_scene.scenes(instance)
        graph = bundle.adventure
        active_start = set(new_progress(graph).get("active_nodes") or [])
        scene_entities = bundle.entities.get("scene") if isinstance(bundle.entities, Mapping) else {}
        scene_entities = scene_entities if isinstance(scene_entities, Mapping) else {}

        scenes_ok = True
        seen_refs: set[str] = set()
        for node in graph.get("nodes") or []:
            if not isinstance(node, Mapping) or node.get("id") not in active_start:
                continue
            scene_ref = str(node.get("scene_ref") or "")
            if not scene_ref or scene_ref in seen_refs:
                continue
            seen_refs.add(scene_ref)
            found = lookup_node_scene_template(bundle.entities, scene_ref, default_source=default_source)
            if found is None:
                continue
            entity_id, payload, _fallback = found
            scene_id = stable_portable_scene_id(source_identity, entity_id)
            materialized = scenes.get(scene_id)
            detail: dict[str, Any] = {"scene_id": scene_id, "entity_id": entity_id, "ok": True}
            if not isinstance(materialized, dict):
                detail["ok"] = False
                detail["error"] = "scene template was not materialized on game creation"
            else:
                entity = scene_entities.get(entity_id)
                bg_asset = entity.get("background_asset") if isinstance(entity, Mapping) else None
                if bg_asset:
                    background = materialized.get("background")
                    bg_ok = (
                        isinstance(background, Mapping)
                        and bool(background.get("asset_id"))
                        and str(background.get("source_path") or "").startswith("map-backgrounds/")
                    )
                    served = (
                        api.map_background_asset(game_key, str(background.get("asset_id")))
                        if bg_ok and isinstance(background, Mapping) else None
                    )
                    detail["background"] = dict(background) if isinstance(background, Mapping) else None
                    detail["background_served"] = served is not None and Path(served).is_file()
                    if not bg_ok or served is None or not Path(served).is_file():
                        detail["ok"] = False
                        detail["error"] = "materialized background missing or not served by map_background_asset"
                placeables = materialized.get("placeables") or {}
                tokens = placeables.get("tokens") if isinstance(placeables, Mapping) else {}
                walls = placeables.get("walls") if isinstance(placeables, Mapping) else {}
                expected_tokens = (payload.get("placeables") or {}).get("tokens") or {}
                expected_walls = (payload.get("placeables") or {}).get("walls") or {}
                if len(tokens or {}) != len(expected_tokens) or len(walls or {}) != len(expected_walls):
                    detail["ok"] = False
                    detail["error"] = "materialized token/wall counts differ from scene template"
            if not detail["ok"]:
                scenes_ok = False
            extra["scene_details"].append(detail)
        extra["scenes_ok"] = scenes_ok

        story_nodes = [
            str(node["id"])
            for node in graph.get("nodes") or []
            if isinstance(node, Mapping)
            and node.get("type") != "reference"
            and str(node.get("encounter_ref") or "")
        ][: _MAX_STORY_NODES]
        story_records = []
        for index, node_id in enumerate(story_nodes):
            record = _play_story_node(
                runtime, players, resolution=resolution,
                node_id=node_id, world_id=world_id, language=language, seed=5000 + index,
            )
            story_records.append(record)
            if not (
                record.get("started")
                and not record.get("errors")
                and record.get("outcome") in _SMOKE_COMBAT_OK
            ):
                extra["errors"].append(f"story_combat:{node_id}")
        extra["story_combat"] = story_records
        extra["story_ok"] = all(
            record.get("started")
            and not record.get("errors")
            and record.get("outcome") in _SMOKE_COMBAT_OK
            for record in story_records
        )
        extra["ok"] = bool(extra["scenes_ok"] and extra["story_ok"])
        return extra
    finally:
        store.close()


def _run_v2_extra(plan: dict[str, Any], build_dir: Path, run_dir: Path) -> dict[str, Any]:
    base = Path(run_dir).resolve()
    base.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="smoke-v2-", dir=base))
    try:
        return asyncio.run(_run_v2_extra_smoke(plan, build_dir, scratch))
    except Exception as exc:  # noqa: BLE001 - smoke failures become reports, not crashes
        return {
            "ok": False, "scenes_ok": False, "story_ok": False,
            "scene_details": [], "story_combat": [], "errors": [f"v2 smoke crashed: {exc}"],
        }
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def smoke_v2(plan: dict[str, Any], build_dir: str | Path, run_dir: str | Path) -> dict[str, Any]:
    """Run assembly + sandbox combat smoke plus v2 scene/story smoke."""

    normalized = normalize_plan_v2(dict(plan))
    result = run_smoke(normalized, build_dir, run_dir)
    result["v2"] = {
        "ok": False, "scenes_ok": False, "story_ok": False,
        "scene_details": [], "story_combat": [], "errors": [],
    }
    if result.get("assembly", {}).get("ok"):
        extra = _run_v2_extra(normalized, Path(build_dir).resolve(), Path(run_dir))
        result["v2"] = extra
        if not extra.get("ok"):
            result["errors"].extend(extra.get("errors") or ["v2 smoke failed"])
    if not result.get("ok"):
        result["ok"] = False
    else:
        result["ok"] = bool(result["v2"].get("ok"))
    return result


# ---------------------------------------------------------------------------
# Pure-logic progress simulation (mirrors complete_adventure_node)
# ---------------------------------------------------------------------------


def _complete_state_v2(
    current: dict[str, Any],
    graph: dict[str, Any],
    node_id: str,
    choice_id: str,
    *,
    entities: Mapping[str, Any],
    catalog: Any,
    plugin_id: str,
) -> tuple[dict[str, Any] | None, str]:
    progress = copy.deepcopy(current["progress"])
    world_state = copy.deepcopy(current["world_state"])
    node = _node_map(graph)[node_id]
    instance = SimpleNamespace(world_state=world_state)
    default_source = f"module:{plugin_id}"

    def converter(raw_ref: Any, source: str, recipient: str) -> dict[str, Any]:
        if catalog is None:
            raise OutcomeError("item_reward requires a loaded catalog")
        from src.rulesets.dnd2024.content.rewards import reward_intent_from_ref

        return reward_intent_from_ref(
            catalog, raw_ref, default_source=str(source or default_source),
            recipient_uid=recipient,
        )

    try:
        intents = outcomes_to_intents(
            node.get("on_complete") or [],
            reward_converter=converter if catalog is not None else None,
            default_source=default_source,
            recipient_uid="",
        )
    except Exception as exc:  # noqa: BLE001 - invalid outcomes fail simulation
        return None, f"{node_id}: invalid on_complete: {exc}"

    handout_entities = _mapping(entities.get("handout"))
    fact_reveal_ops: list[dict[str, Any]] = []
    try:
        facts = world_facts(world_state)
        for reveal in intents.get("reveal_intents") or []:
            ref = str(reveal.get("ref") or "")
            if reveal.get("kind") == "handout":
                entity = handout_entities.get(handout_entity_id(ref))
                if not isinstance(entity, Mapping):
                    raise OutcomeError(f"handout reveal target is missing: {ref}")
                if entity.get("image") is not None:
                    validate_handout_image_path(entity["image"])
            else:
                fact = facts.get(ref)
                if not isinstance(fact, Mapping) or "value" not in fact:
                    raise OutcomeError(f"fact reveal target does not exist: {ref}")
                fact_reveal_ops.append({
                    "op": "set_fact", "key": ref,
                    "value": copy.deepcopy(fact["value"]), "visibility": "public",
                })
        ops = [*(intents.get("world_ops") or []), *fact_reveal_ops]
        for start in range(0, len(ops), MAX_OPS_PER_BATCH):
            instance.world_state, _summary = apply_ops_to_state(
                instance.world_state, ops[start:start + MAX_OPS_PER_BATCH],
            )
        complete_node(
            progress, graph, node_id,
            instance=instance,
            choice_id=choice_id if node.get("choice_mode") == "exclusive" else "",
        )
        for event in intents.get("progress_events") or []:
            kind = str(event.get("kind") or "")
            target = str(event.get("id") or "")
            if kind == "node_completed":
                complete_node(progress, graph, target)
            elif kind == "objective_completed":
                complete_objective(progress, target, graph=graph)
            elif kind == "milestone_reached":
                complete_milestone(progress, target, graph=graph)
            else:
                raise OutcomeError(f"unsupported progress event kind: {kind}")
    except Exception as exc:  # noqa: BLE001 - ProgressError/OutcomeError/world op errors fail closed
        return None, f"{node_id}: completion failed: {exc}"
    return {"progress": progress, "world_state": instance.world_state}, ""


def _simulate_v2(
    graph: dict[str, Any],
    initial_state: dict[str, Any],
    *,
    entities: Mapping[str, Any],
    catalog: Any,
    plugin_id: str,
) -> dict[str, Any]:
    nodes = _node_map(graph)
    references = {nid for nid, node in nodes.items() if _is_gm_reference(node)}
    start = {"progress": new_progress(graph), "world_state": copy.deepcopy(initial_state)}
    failures: list[str] = []
    reached_terminals: set[str] = set()
    residual_at_terminal: dict[str, list[str]] = {}
    seen = {_state_key(start)}
    states = [start]
    queue: deque[dict[str, Any]] = deque([start])
    truncated = False
    while queue:
        if len(states) >= MAX_SIM_STATES:
            truncated = True
            break
        current = queue.popleft()
        active = [str(item) for item in (current["progress"].get("active_nodes") or [])]
        candidates = [nid for nid in active if nid in nodes and nid not in references]
        for node_id in candidates:
            node = nodes[node_id]
            transitions = node.get("transitions") or []
            if node.get("choice_mode") == "exclusive" and transitions:
                branches = [{"choice_id": str(t.get("choice_id") or "")} for t in transitions]
            else:
                branches = [{"choice_id": ""}]
            for branch in branches:
                nxt, failure = _complete_state_v2(
                    current, graph, node_id, branch["choice_id"],
                    entities=entities, catalog=catalog, plugin_id=plugin_id,
                )
                if failure or nxt is None:
                    failures.append(failure or f"{node_id}: simulation returned no state")
                    continue
                if _is_terminal(node) or node.get("type") == ENDING_NODE_TYPE:
                    reached_terminals.add(node_id)
                    residual = sorted(
                        item for item in (nxt["progress"].get("active_nodes") or [])
                        if item in nodes and item not in references
                    )
                    if residual and node_id not in residual_at_terminal:
                        residual_at_terminal[node_id] = residual
                key = _state_key(nxt)
                if key in seen:
                    continue
                seen.add(key)
                states.append(nxt)
                queue.append(nxt)
    return {
        "states": states,
        "terminal_reached": reached_terminals,
        "residual_at_terminal": residual_at_terminal,
        "failures": failures,
        "truncated": truncated,
    }


def _check_graph_structure_v2(
    graph: dict[str, Any],
    plan: dict[str, Any],
    simulation: dict[str, Any],
    issues: list[dict[str, str]],
) -> dict[str, bool]:
    nodes = _node_map(graph)
    checks: dict[str, bool] = {}
    verification = _mapping(plan.get("verification"))
    expected_terminals = [str(item) for item in verification.get("expected_terminal_nodes") or []]

    reachable = reachable_nodes(graph, list(graph.get("start_node_ids") or []))
    unreachable = [
        str(node.get("id")) for node in graph.get("nodes") or []
        if str(node.get("id")) not in reachable
    ]
    for node_id in unreachable:
        _add(
            issues, "node_unreachable", "blocker",
            f"adventure.nodes[{_node_index(graph, node_id)}]",
            f"node {node_id} is not reachable from start_node_ids",
            expected="reachable from a start node", actual="unreachable",
            fix="connect it with a transition from a reachable node or remove it",
        )
    checks["graph_reachability"] = not unreachable

    ending_nodes = [
        str(node.get("id")) for node in graph.get("nodes") or []
        if isinstance(node, Mapping) and node.get("type") == ENDING_NODE_TYPE
    ]
    reachable_endings = [node_id for node_id in ending_nodes if node_id in reachable]
    ending_ok = bool(reachable_endings)
    if not ending_ok:
        _add(
            issues, "ending_unreachable", "blocker", "adventure.nodes",
            "tactical Plan v2 requires at least one ending node reachable from start_node_ids",
            expected="at least one reachable node with type='ending'",
            actual=f"endings={ending_nodes}",
            fix="mark a reachable terminal node as type='ending'",
        )
    checks["ending"] = ending_ok
    checks["terminal"] = ending_ok

    dead_ok = True
    for index, node in enumerate(graph.get("nodes") or []):
        if not isinstance(node, Mapping):
            continue
        node_id = str(node.get("id") or "")
        if node.get("type") in (ENDING_NODE_TYPE, "reference") or node.get("transitions"):
            continue
        dead_ok = False
        _add(
            issues, "dead_end", "blocker", f"adventure.nodes[{index}]",
            f"node {node_id} has no transitions; tactical v2 forbids non-ending non-reference leaves",
            expected="a non-empty transitions list, type='ending', or type='reference'",
            actual=f"type={node.get('type')!r} transitions=[] optional={node.get('optional')}",
            fix=f"add a transition out of {node_id} or change its type to 'ending'/'reference'",
        )
    for index, node_id in enumerate(expected_terminals):
        if node_id not in nodes:
            dead_ok = False
            _add(
                issues, "terminal_missing", "blocker",
                f"verification.expected_terminal_nodes[{index}]",
                f"declared terminal {node_id} does not exist",
                expected="an existing node id", actual=node_id,
                fix="remove it from expected_terminal_nodes or add the node",
            )
    checks["graph_dead_end"] = dead_ok

    sim_ok = True
    if simulation.get("truncated"):
        sim_ok = False
        _add(
            issues, "chapter_progress_sim_failed", "blocker", "adventure.nodes",
            f"progress simulation exceeded {MAX_SIM_STATES} states",
            expected="a bounded, fully explored progress graph", actual=f">{MAX_SIM_STATES} states",
            fix="reduce parallel branches or make optional side scenes mutually exclusive",
        )
    for failure in sorted(set(simulation.get("failures") or []))[:32]:
        sim_ok = False
        _add(
            issues, "chapter_progress_sim_failed", "blocker", "adventure.nodes",
            f"progress simulation failed: {failure}",
            expected="every active node can be completed through product progress functions",
            actual=failure,
            fix="fix the node's on_complete outcomes or transitions",
        )
    expected_missing = sorted(
        node_id for node_id in expected_terminals
        if node_id in nodes and node_id not in (simulation.get("terminal_reached") or set())
    )
    if expected_missing:
        sim_ok = False
        _add(
            issues, "chapter_progress_sim_failed", "blocker",
            "verification.expected_terminal_nodes",
            "declared terminals are not reached by the pure-logic simulation",
            expected="every expected terminal node is reachable",
            actual="not reached: " + ", ".join(expected_missing),
            fix="check the gates on the path to those terminals",
        )
    checks["chapter_progress"] = sim_ok
    for terminal_id, residual in sorted((simulation.get("residual_at_terminal") or {}).items()):
        if terminal_id in expected_terminals:
            _add(
                issues, "terminal_residual_active", "warning",
                f"adventure.nodes[{_node_index(graph, terminal_id)}]",
                f"nodes are still active after terminal {terminal_id} is reached",
                expected="parallel branches may remain open", actual=", ".join(sorted(residual)),
                fix="expected for parallel branches; recorded only",
            )
    return checks


# ---------------------------------------------------------------------------
# Compiled bundle entity matrix
# ---------------------------------------------------------------------------


def _check_compiled_entities(
    bundle: Any,
    plan: dict[str, Any],
    issues: list[dict[str, str]],
) -> dict[str, bool]:
    checks: dict[str, bool] = {}
    adventure = _mapping(plan.get("adventure"))
    module = _mapping(plan.get("module"))
    plugin_id = str(module.get("plugin_id") or "")
    entities = bundle.entities if isinstance(bundle.entities, Mapping) else {}
    bundle_root = Path(bundle.root)

    milestone_adv = adventure.get("milestone_advancement") or []
    adv_tables = bundle.list("advancement_table")
    adv_ok = len(adv_tables) == (1 if milestone_adv else 0)
    if adv_tables and adv_tables[0].get("milestones") != milestone_adv:
        adv_ok = False
    if not adv_ok:
        _add(
            issues, "advancement_table_mismatch", "blocker",
            f"adventure.milestone_advancement / {bundle_root.name}/content/advancement.json",
            "compiled advancement_table does not match adventure.milestone_advancement",
            expected=str(milestone_adv), actual=str([t.get("milestones") for t in adv_tables]),
            fix="rebuild with df-import build",
        )
    checks["advancement_table"] = adv_ok

    scene_rows = [row for row in adventure.get("scenes") or [] if isinstance(row, Mapping)]
    expected_scene_ids = {str(row.get("scene_id") or "") for row in scene_rows}
    actual_scene_ids = set(bundle.entities.get("scene") or {})
    scene_ok = expected_scene_ids == actual_scene_ids
    probe_instance = SimpleNamespace(players={}, npcs={}, game_key="web:doctor:probe")
    dummy_bg = {
        "asset_id": "0" * 64, "digest": "0" * 64,
        "source_path": f"map-backgrounds/{'0' * 64}.webp", "mime": "image/webp",
    }
    for row in scene_rows:
        scene_id = str(row.get("scene_id") or "")
        entity = entities.get("scene", {}).get(scene_id)
        if not isinstance(entity, Mapping):
            continue
        rel_bg = str(entity.get("background_asset") or "")
        bg_path = (bundle_root / rel_bg).resolve() if rel_bg else None
        found = lookup_node_scene_template(
            bundle.entities, f"scene:{scene_id}", default_source=f"module:{plugin_id}",
        )
        try:
            if found is None or entity.get("spec") != PORTABLE_SCENE_SCHEMA:
                raise ValueError("scene entity is not a portable tactical-scene-v1 template")
            _eid, payload, fallback = found
            clean, _ = sanitize_scene_document(payload)
            if rel_bg:
                clean["background"] = dict(dummy_bg)
            build_materialized_scene_document(
                clean, scene_id="modscene.doctor", fallback_name=fallback,
                instance=probe_instance, game_key="web:doctor:probe",
            )
        except Exception as exc:  # noqa: BLE001 - probe failures become doctor issues
            scene_ok = False
            _add(
                issues, "scene_template_invalid", "blocker",
                f"content/scenes/{scene_id}.json",
                f"portable scene template fails materialization probe: {exc}",
                expected="sanitize + build_materialized_scene_document succeeds",
                actual=str(exc), fix="rebuild with df-import build",
            )
            continue
        if not rel_bg or bg_path is None or not bg_path.is_file() or not bg_path.is_relative_to(bundle_root.resolve()):
            scene_ok = False
            _add(
                issues, "scene_background_missing", "blocker",
                f"content/scenes/{scene_id}.json.background_asset",
                f"scene background_asset does not resolve to a bundle file: {rel_bg!r}",
                expected="an existing image file inside the bundle root", actual=rel_bg or "(empty)",
                fix="rebuild with df-import build",
            )
    if not scene_ok:
        _add(
            issues, "scene_entities_mismatch", "blocker", "adventure.scenes",
            "compiled scene entities do not match adventure.scenes",
            expected=str(sorted(expected_scene_ids)), actual=str(sorted(actual_scene_ids)),
            fix="rebuild with df-import build",
        )
    checks["scene_entities"] = scene_ok

    npc_rows = [row for row in adventure.get("npc_entities") or [] if isinstance(row, Mapping)]
    expected_npc_ids = {str(row.get("npc_id") or "") for row in npc_rows}
    actual_npc_ids = set(bundle.entities.get("npc") or {})
    npc_ok = expected_npc_ids == actual_npc_ids and all(
        str(entities.get("npc", {}).get(str(row.get("npc_id")), {}).get("name") or "") == str(row.get("name") or "")
        for row in npc_rows
    )
    if not npc_ok:
        _add(
            issues, "npc_entities_mismatch", "blocker", "adventure.npc_entities",
            "compiled npc entities do not match adventure.npc_entities",
            expected=str(sorted(expected_npc_ids)), actual=str(sorted(actual_npc_ids)),
            fix="rebuild with df-import build",
        )
    checks["npc_entities"] = npc_ok

    handout_rows = [row for row in adventure.get("handouts") or [] if isinstance(row, Mapping)]
    expected_handout_ids = {str(row.get("handout_id") or "") for row in handout_rows}
    actual_handout_ids = set(bundle.entities.get("handout") or {})
    handout_ok = expected_handout_ids == actual_handout_ids
    for row in handout_rows:
        hid = str(row.get("handout_id") or "")
        entity = entities.get("handout", {}).get(hid)
        if not isinstance(entity, Mapping):
            handout_ok = False
            continue
        image = entity.get("image")
        aid = str(row.get("asset_id") or "")
        if aid:
            try:
                validate_handout_image_path(image)
            except ValueError as exc:
                handout_ok = False
                _add(issues, "handout_image_invalid", "blocker", f"content/handouts/{hid}.json.image",
                     f"handout image path is invalid: {exc}", expected="safe bundle-relative image path",
                     actual=str(image), fix="rebuild with df-import build")
                continue
            image_path = (bundle_root / str(image)).resolve()
            if not image_path.is_file() or not image_path.is_relative_to(bundle_root.resolve()):
                handout_ok = False
                _add(issues, "handout_image_invalid", "blocker", f"content/handouts/{hid}.json.image",
                     "handout image file is missing inside the bundle", expected=str(image),
                     actual="missing", fix="rebuild with df-import build")
        elif image is not None:
            handout_ok = False
            _add(issues, "handout_image_invalid", "blocker", f"content/handouts/{hid}.json.image",
                 "text-only handout must not declare an image", expected="no image key", actual=str(image),
                 fix="rebuild with df-import build")
    if not handout_ok:
        _add(
            issues, "handout_entities_mismatch", "blocker", "adventure.handouts",
            "compiled handout entities do not match adventure.handouts",
            expected=str(sorted(expected_handout_ids)), actual=str(sorted(actual_handout_ids)),
            fix="rebuild with df-import build",
        )
    checks["handout_entities"] = handout_ok

    catalogs_entities = bundle.list("encounter_catalog")
    catalog_ids = set(bundle.entities.get("encounter_catalog") or {})
    preset_ids = {
        str(preset.get("id") or "")
        for entity in catalogs_entities
        for preset in entity.get("presets") or []
        if isinstance(preset, Mapping)
    }
    graph = bundle.adventure
    enc_ok = len(catalogs_entities) <= 1
    for index, node in enumerate(graph.get("nodes") or []):
        if not isinstance(node, Mapping):
            continue
        ref = str(node.get("encounter_ref") or "")
        if not ref:
            continue
        kind, _, rid = ref.partition(":")
        if kind == "encounter_profile" and rid not in preset_ids:
            enc_ok = False
            _add(
                issues, "encounter_ref_unresolved", "blocker",
                f"adventure.nodes[{index}].encounter_ref",
                f"node encounter_ref {ref!r} is not an embedded encounter preset",
                expected=f"preset id in {sorted(preset_ids)}", actual=ref,
                fix="declare the encounter in catalogs.encounters so it compiles into encounter_catalog",
            )
        elif kind == "encounter_catalog":
            if rid not in catalog_ids:
                enc_ok = False
                _add(
                    issues, "encounter_ref_unresolved", "blocker",
                    f"adventure.nodes[{index}].encounter_ref",
                    f"node encounter_ref {ref!r} does not resolve to an embedded encounter_catalog",
                    expected="an existing encounter_catalog id", actual=ref,
                    fix="fix encounter_ref",
                )
        elif kind != "encounter_profile":
            enc_ok = False
            _add(
                issues, "encounter_ref_unresolved", "blocker",
                f"adventure.nodes[{index}].encounter_ref",
                f"unsupported encounter_ref prefix in {ref!r}",
                expected="encounter_profile:<id> or encounter_catalog:<id>", actual=ref,
                fix="use encounter_profile:<encounter_id> from catalogs.encounters",
            )
    checks["encounter_catalog"] = enc_ok
    return checks


# ---------------------------------------------------------------------------
# Packaged media checks on the built tree
# ---------------------------------------------------------------------------


def _check_packaged_assets_v2(
    build_path: Path,
    plan: dict[str, Any],
    chapter_dir: str,
    plugin_manifest: dict[str, Any],
    source_root: Path | None,
    issues: list[dict[str, str]],
) -> bool:
    specs = _packaged_specs_v2(plan)
    bundle_root_rel = f"adventures/{chapter_dir}"
    allowed: set[str] = set()
    raw_contributes = plugin_manifest.get("contributes")
    contributes: dict[str, Any] = _mapping(raw_contributes)
    capabilities = plugin_manifest.get("capabilities") or []
    ok = True

    for spec in specs:
        target_path = spec["target_path"]
        if target_path:
            allowed.add(target_path)
            target_file = build_path / target_path
            if not target_file.is_file():
                ok = False
                _add(issues, "packaged_asset_invalid", "blocker", target_path,
                     "declared packaged asset file is missing", expected=target_path, actual="missing",
                     fix="rebuild with df-import build")
            family = spec["family"]
            if spec["pattern"] not in (contributes.get(family) or []):
                ok = False
                _add(issues, "packaged_asset_invalid", "blocker", f"plugin.json.contributes.{family}",
                     f"plugin manifest does not declare {spec['pattern']} under {family}",
                     expected=str(spec["pattern"]), actual=str(contributes.get(family)),
                     fix="rebuild with df-import build")
            if spec["role"] == "scene_image" and "content.scene-image" not in capabilities:
                ok = False
                _add(issues, "packaged_asset_invalid", "blocker", "plugin.json.capabilities",
                     "packaged scene_image requires capability content.scene-image",
                     expected="content.scene-image", actual=str(capabilities),
                     fix="rebuild with df-import build")
        bundle_rel = f"{bundle_root_rel}/{spec['bundle_path']}"
        allowed.add(bundle_rel)
        bundle_file = build_path / bundle_rel
        if not bundle_file.is_file():
            ok = False
            _add(issues, "packaged_asset_invalid", "blocker", bundle_rel,
                 "bundle asset copy is missing", expected=bundle_rel, actual="missing",
                 fix="rebuild with df-import build")
            continue
        data = bundle_file.read_bytes()
        try:
            if spec["role"] == HANDOUT_MEDIA_ROLE:
                _validate_handout_image(
                    f"assets/handouts/{spec['asset_id']}{Path(spec['source_path']).suffix.lower()}",
                    data,
                )
            else:
                validate_packaged_image(spec["role"], spec["target_path"], data)
        except Exception as exc:  # noqa: BLE001 - image errors become doctor issues
            ok = False
            _add(issues, "packaged_asset_invalid", "blocker", bundle_rel,
                 f"packaged image failed validation: {exc}", expected="decodable matching image",
                 actual=str(exc), fix="replace media file with a valid image and rebuild")
        if source_root is not None:
            source_file = (source_root / spec["source_path"]).resolve()
            if source_file.is_file() and source_file.read_bytes() != data:
                ok = False
                _add(issues, "packaged_asset_invalid", "blocker", bundle_rel,
                     "packaged asset bytes differ from the source media file",
                     expected=f"sha256 of {spec['source_path']}", actual="bytes differ",
                     fix="rebuild with df-import build from the current run media")

    if specs and any(spec["role"] == "scene_image" for spec in specs):
        world = _mapping(plan.get("world"))
        world_id = str(world.get("world_id") or "")
        template = _load_json(build_path / "content" / "worlds" / f"{world_id}.json") or {}
        scene_specs = [spec for spec in specs if spec["role"] == "scene_image"]
        expected_first = [{"kind": "asset", "path": spec["target_path"]} for spec in scene_specs]
        if template.get("scene_image") != expected_first[0]:
            ok = False
            _add(issues, "packaged_asset_invalid", "blocker",
                 f"content/worlds/{world_id}.json.scene_image",
                 "world template scene_image does not point at the first packaged scene_image",
                 expected=str(expected_first[0]), actual=str(template.get("scene_image")),
                 fix="rebuild with df-import build")

    for path in sorted(build_path.rglob("*")):
        if path.is_dir() or path.suffix.lower() == ".json":
            continue
        rel = path.relative_to(build_path).as_posix()
        if rel not in allowed:
            ok = False
            _add(issues, "packaged_asset_invalid", "blocker", rel,
                 "package contains an undeclared non-JSON file",
                 expected="only declared scene/portrait/handout images", actual=rel,
                 fix="remove the file or declare it in media.assets and rebuild")
    return ok


# ---------------------------------------------------------------------------
# Main doctor entry point
# ---------------------------------------------------------------------------


def doctor_v2(
    plan_raw: dict[str, Any],
    build_dir: str | Path,
    *,
    work_root: str | Path | None = None,
    run_dir: str | Path | None = None,
    run_smoke_checks: bool = True,
) -> dict[str, Any]:
    """Run Plan v2 static, package, entity-matrix, graph and smoke checks."""

    build_path = Path(build_dir)
    issues: list[dict[str, str]] = []
    checks: dict[str, bool] = {}
    skipped_smoke: dict[str, Any] = {
        "ok": False, "skipped": True, "assembly": {"steps": [], "ok": False}, "combat": [], "errors": [],
    }

    raw = dict(plan_raw) if isinstance(plan_raw, dict) else {}
    plan_issues = check_plan_v2(raw)
    plan_blockers = blocker_issues(plan_issues)
    checks["plan"] = not plan_blockers
    checks["open_questions"] = not [
        item for item in plan_issues if item.get("code") == "open_question_blocking"
    ]
    issues.extend(item for item in plan_issues if item.get("code") != "plan_source_pages_missing")
    if plan_blockers:
        return _finalize(
            issues, checks, plan=None, build_path=build_path,
            smoke_result=skipped_smoke, smoke_required=False,
        )
    plan = normalize_plan_v2(raw)
    if source_library_has_content(plan):
        # Temporary R2-1 safety gate: source input is valid, but its compiler is
        # delivered in R2-2. An old or synthetic build must not look publishable.
        _add(
            issues, "source_library_compilation_unavailable", "blocker", "source_library",
            "source_library compilation is unavailable before R2-2",
            expected="compiled source entities and node/resource references",
            actual="source input present; compiler not available in this change",
            fix="use the R2-2 compiler before building or publishing this Plan",
        )
        return _finalize(
            issues, checks, plan=plan, build_path=build_path,
            smoke_result=skipped_smoke, smoke_required=False,
        )
    module = _mapping(plan.get("module"))
    plugin_id = str(module.get("plugin_id") or "")
    language = str(module.get("language") or "")
    chapter_dir = str(_load_chapter_dir(plan))
    bundle_root_rel = f"adventures/{chapter_dir}"

    # --- package contract
    package_ok = build_path.is_dir() and (build_path / "plugin.json").is_file()
    manifest: dict[str, Any] = {}
    adventure_manifest: dict[str, Any] = {}
    if not package_ok:
        _add(issues, "package_invalid", "blocker", "plugin.json",
             "build directory is missing or has no plugin.json", expected=f"built plugin at {build_path}",
             actual="missing", fix="run df-import build first")
    else:
        manifest_raw = _load_json(build_path / "plugin.json")
        manifest = manifest_raw if isinstance(manifest_raw, dict) else {}
        adv_m_raw = _load_json(build_path / "adventures" / chapter_dir / "manifest.json")
        adventure_manifest = adv_m_raw if isinstance(adv_m_raw, dict) else {}
        try:
            report = validate_module(build_path)
        except Exception as exc:  # noqa: BLE001 - validator failures become doctor issues
            report = {"ok": False, "errors": [f"validator raised: {exc}"]}
        if not report.get("ok"):
            package_ok = False
            for message in report.get("errors") or ["validate_content_module rejected the package"]:
                _add(issues, "package_invalid", "blocker", "plugin.json", str(message),
                     expected="validate_content_module.py passes", actual=str(message),
                     fix="fix the built package so the standard module validator accepts it")
    checks["package"] = package_ok

    # --- reference_policy: required adventure-local on the bundle manifest only
    ref_ok = True
    if adventure_manifest.get("reference_policy") != "adventure-local":
        ref_ok = False
        _add(issues, "reference_policy_invalid", "blocker",
             f"{bundle_root_rel}/manifest.json.reference_policy",
             "v2 tactical bundle manifest must declare reference_policy='adventure-local'",
             expected="adventure-local", actual=str(adventure_manifest.get("reference_policy")),
             fix="rebuild with df-import build")
    if build_path.is_dir():
        for path in sorted(build_path.rglob("*.json")):
            relative = path.relative_to(build_path).as_posix()
            if relative == f"{bundle_root_rel}/manifest.json":
                continue
            payload = _load_json(path)
            if payload is not None and _contains_key(payload, "reference_policy"):
                ref_ok = False
                _add(issues, "reference_policy_present", "blocker", relative,
                     "only the adventure manifest may carry reference_policy",
                     expected="no reference_policy key", actual=relative,
                     fix="remove reference_policy from non-manifest output JSON")
    checks["reference_policy"] = ref_ok

    # --- packaged media and asset containment
    media_root = Path(work_root).resolve() if work_root else None
    source_root_dir = media_root if (media_root is not None and (media_root / "media").is_dir()) else None
    if run_dir is not None and source_root_dir is None:
        candidate = Path(run_dir).resolve()
        if (candidate / "media").is_dir():
            source_root_dir = candidate
    checks["packaged_assets"] = (
        _check_packaged_assets_v2(
            build_path, plan, chapter_dir, manifest, source_root_dir, issues,
        ) if build_path.is_dir() else False
    )

    # --- runtime requirement
    req = _mapping(adventure_manifest.get("required_runtime"))
    runtime_ok = str(req.get("id") or "") == "core:dnd2024" and str(adventure_manifest.get("format") or "") == "diceframe:adventure-graph-v2"
    if not runtime_ok:
        _add(issues, "runtime_requirement_wrong", "blocker",
             f"{bundle_root_rel}/manifest.json.required_runtime",
             "tactical package must target core:dnd2024 and diceframe:adventure-graph-v2",
             expected="core:dnd2024", actual=str(req), fix="rebuild with df-import build")
    checks["runtime_requirement"] = runtime_ok

    # --- bundle loader + pure graph JSON check
    graph: dict[str, Any] | None = None
    bundle = None
    entities: Mapping[str, Any] = {}
    if build_path.is_dir():
        try:
            bundle = AdventureBundleLoader(build_path / "adventures").load(chapter_dir, language)
            entities = bundle.entities
            graph = validate_graph_v2(bundle.adventure)
        except (AdventureBundleError, AdventureGraphV2Error, ValueError) as exc:
            _add(issues, "package_invalid", "blocker", bundle_root_rel,
                 f"bundle loader / validate_graph_v2 rejected the v2 package: {exc}",
                 expected="valid diceframe:adventure-graph-v2 bundle", actual=str(exc),
                 fix="rebuild with df-import build")
            bundle = None
            graph = None
    checks["bundle"] = graph is not None and bundle is not None

    clean_ok = True
    raw_adventure_doc = _load_json(build_path / bundle_root_rel / "adventure.json") or {}
    if isinstance(raw_adventure_doc, dict):
        if any(key in raw_adventure_doc for key in ADVENTURE_COMPILE_ONLY_KEYS):
            clean_ok = False
        for node in raw_adventure_doc.get("nodes") or []:
            if isinstance(node, dict) and "source_pages" in node:
                clean_ok = False
    else:
        clean_ok = False
    expected_graph = graph_v2_from_plan(plan)
    if isinstance(raw_adventure_doc, dict) and raw_adventure_doc != expected_graph:
        clean_ok = False
        _add(issues, "adventure_graph_mismatch", "blocker",
             f"{bundle_root_rel}/adventure.json",
             "adventure.json differs from the deterministic projection of plan.json",
             expected="graph_v2_from_plan(plan) exact match", actual="differs",
             fix="rebuild with df-import build from this plan")
    if not clean_ok:
        _add(issues, "plan_keys_leaked", "blocker", f"{bundle_root_rel}/adventure.json",
             "adventure.json carries Plan-only compile keys or differs from the Plan",
             expected="compile-only keys and source_pages absent", actual="found",
             fix="rebuild with df-import build")
    checks["graph_clean"] = clean_ok

    catalog = None
    if build_path.is_dir():
        catalog_checks, catalog = _check_catalogs(
            build_path, plan, graph or {"nodes": []}, manifest, issues,
        )
        checks.update(catalog_checks)
        if catalog is not None:
            item_ok = _check_item_reward_refs(plan, catalog, issues)
            checks["item_reward_refs"] = item_ok
        else:
            checks["item_reward_refs"] = not _has_item_rewards(plan)

    if graph is None or bundle is None:
        for key in ("world_template", "world_id", "lorebook", "advancement_table", "scene_entities",
                    "npc_entities", "handout_entities", "encounter_catalog"):
            checks.setdefault(key, False)
        smoke_result = _maybe_run_smoke(plan, graph, build_path, work_root, run_smoke_checks, issues, checks)
        return _finalize(
            issues, checks, plan=plan, build_path=build_path,
            smoke_result=smoke_result, smoke_required=run_smoke_checks,
        )

    checks.update(_check_compiled_entities(bundle, plan, issues))

    template_ok, world_ok, lore_ok = _check_world(
        build_path, plan, graph, manifest, adventure_manifest, chapter_dir, issues,
    )
    checks["world_template"] = template_ok
    checks["world_id"] = world_ok
    checks["lorebook"] = lore_ok

    try:
        initial_state = _initial_world_state(bundle)
        seed_error = ""
    except Exception as exc:  # noqa: BLE001 - invalid world seed fails simulation
        initial_state = fresh_world_state()
        seed_error = str(exc)
    if seed_error:
        _add(issues, "chapter_progress_sim_failed", "blocker", "adventure.world_seed",
             f"world seed ops were rejected: {seed_error}", expected="accepted world_seed ops",
             actual=seed_error, fix="fix world_seed facts/entities")
        simulation: dict[str, Any] = {
            "states": [], "terminal_reached": set(), "residual_at_terminal": {}, "failures": [], "truncated": False,
        }
    else:
        simulation = _simulate_v2(
            graph, initial_state, entities=entities, catalog=catalog, plugin_id=plugin_id,
        )
    checks.update(_check_graph_structure_v2(graph, plan, simulation, issues))
    checks["gates"] = _check_transition_gates(graph, issues)
    checks["forced_entry"] = _check_forced_entry(graph, plan, issues)

    player_ok, gm_ok = _check_visibility(graph, plan, simulation["states"], issues)
    checks["visibility_player"] = player_ok
    checks["visibility_gm"] = gm_ok
    description_ok, scene_budget_ok = _check_budgets(graph, plan, simulation["states"], language, issues)
    checks["description_budget"] = description_ok
    checks["scene_context_budget"] = scene_budget_ok
    checks["degradations"] = _check_degradations(plan, graph, issues)
    checks["provenance"] = _check_provenance(plan, issues)

    spoiler_ok = True
    if run_dir is not None:
        report_path = Path(run_dir) / "report.json"
        if report_path.is_file():
            payload = _load_json(report_path)
            if payload is not None:
                from tools.df_import.report import scan_report_payload

                found = scan_report_payload(payload, plan)
                if found:
                    spoiler_ok = False
                    _add(issues, "report_contains_spoiler", "blocker", "report.json",
                         f"report repeats {len(found)} spoiler token(s)",
                         expected="zero spoiler strings in report.json", actual=f"{len(found)}",
                         fix="regenerate report.json with df-import report")
    checks["report_spoiler"] = spoiler_ok

    smoke_result = _maybe_run_smoke(plan, graph, build_path, work_root, run_smoke_checks, issues, checks)
    return _finalize(
        issues, checks, plan=plan, build_path=build_path,
        smoke_result=smoke_result, smoke_required=run_smoke_checks,
    )


def _has_item_rewards(plan: Mapping[str, Any]) -> bool:
    for node in (plan.get("adventure") or {}).get("nodes") or []:
        for outcome in (node.get("on_complete") or []):
            if isinstance(outcome, Mapping) and outcome.get("type") == "item_reward":
                return True
    return False


def _check_item_reward_refs(plan: dict[str, Any], catalog: Any, issues: list[dict[str, str]]) -> bool:
    from src.rulesets.dnd2024.content.rewards import reward_intent_from_ref

    ok = True
    plugin_id = str((plan.get("module") or {}).get("plugin_id") or "")
    for node_index, node in enumerate((plan.get("adventure") or {}).get("nodes") or []):
        for o_index, outcome in enumerate(node.get("on_complete") or []):
            if not isinstance(outcome, Mapping) or outcome.get("type") != "item_reward":
                continue
            try:
                reward_intent_from_ref(
                    catalog, outcome.get("ref"),
                    default_source=f"module:{plugin_id}", recipient_uid="",
                )
            except Exception as exc:  # noqa: BLE001 - reward errors fail closed
                ok = False
                _add(issues, "item_reward_unresolved", "blocker",
                     f"adventure.nodes[{node_index}].on_complete[{o_index}].ref",
                     f"item_reward ref cannot be converted by DnD runtime: {exc}",
                     expected="resolvable item ContentRef in module catalog", actual=str(outcome.get("ref")),
                     fix="fix the item_reward ref or catalogs.items entry")
    return ok


def _load_chapter_dir(plan: Mapping[str, Any]) -> str:
    module = _mapping(plan.get("module"))
    explicit = str(module.get("chapter_dir") or "").strip()
    if explicit:
        return explicit
    adventure = _mapping(plan.get("adventure"))
    chapters = adventure.get("chapters") or []
    if chapters and isinstance(chapters[0], Mapping) and chapters[0].get("id"):
        return str(chapters[0]["id"])
    return "chapter"


def _maybe_run_smoke(
    plan: dict[str, Any],
    graph: dict[str, Any] | None,
    build_path: Path,
    work_root: str | Path | None,
    run_smoke_checks: bool,
    issues: list[dict[str, str]],
    checks: dict[str, bool],
) -> dict[str, Any]:
    skipped: dict[str, Any] = {
        "ok": False, "skipped": True, "assembly": {"steps": [], "ok": False}, "combat": [], "errors": [],
    }
    if not run_smoke_checks or not build_path.is_dir():
        return skipped
    try:
        smoke_result = smoke_v2(plan, build_path, work_root or build_path.parent)
    except Exception as exc:  # noqa: BLE001 - smoke crashes become issues via errors
        smoke_result = {
            "ok": False, "assembly": {"steps": [], "ok": False}, "combat": [],
            "errors": [f"smoke crashed: {exc}"],
        }
    assembly_ok, combat_ok = _check_smoke_issues(plan, graph or {"nodes": []}, smoke_result, issues)
    checks["assembly"] = assembly_ok
    checks["combat"] = combat_ok
    v2_block = _mapping(smoke_result.get("v2"))
    scenes_ok = bool(v2_block.get("scenes_ok")) if smoke_result.get("assembly", {}).get("ok") else False
    story_ok = bool(v2_block.get("story_ok")) if smoke_result.get("assembly", {}).get("ok") else False
    checks["v2_scenes"] = scenes_ok
    checks["story_combat"] = story_ok
    if not scenes_ok:
        _add(issues, "scene_smoke_failed", "blocker", "smoke.v2.scenes",
             "materialized scene/background checks did not pass in product smoke",
             expected="all active portable scenes materialize with served backgrounds",
             actual=str(v2_block.get("scene_details") or v2_block.get("errors"))[:400],
             fix="inspect smoke.v2.scene_details")
    for index, record in enumerate(v2_block.get("story_combat") or []):
        if isinstance(record, Mapping) and (
            not record.get("started")
            or record.get("errors")
            or record.get("outcome") not in _SMOKE_COMBAT_OK
        ):
            story_ok = False
            checks["story_combat"] = False
            _add(issues, "story_combat_failed", "blocker",
                 f"smoke.v2.story_combat[{index}]", "story-mode encounter combat failed to settle",
                 expected="story combat.start accepted and combat settles",
                 actual=str(record)[:400],                 fix="check node encounter_ref and embedded preset enemies")
    return smoke_result


__all__ = ["doctor_v2", "smoke_v2"]

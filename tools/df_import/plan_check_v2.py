"""Offline Plan v2 static validation for the D&D ``tactical`` import profile.

Plan v1 ``check_plan`` is never branched by version (legacy stays byte-for-byte
compatible).  ``check_plan_v2`` reuses ``check_plan`` on a v1-compatible view of
the shared sections and runs the v2-only rules on the original payload: exact
identity, closed key sets, all five ``on_complete`` outcome types through
``src.adventures.outcomes.validate_outcome`` plus target resolution, the four
compile-only ``adventure`` declarations, leaf/ending invariants and a full
``validate_graph_v2`` rehearsal when static blockers are clear.
"""

from __future__ import annotations

import copy
import math
from typing import Any

from src.adventures.gate_syntax import validate_gates
from src.adventures.graph_v2 import (
    MAX_GM_NOTES_CHARS,
    MAX_OUTCOMES_PER_NODE,
    MAX_REFS_PER_NODE,
)
from src.adventures.outcomes import OutcomeError, validate_close_outcome, validate_outcome
from src.adventures.reveals import handout_entity_id
from src.adventures.source_blocks import (
    MAX_SOURCE_BLOCK_TEXT_CHARS,
    MAX_SOURCE_REFS_PER_NODE,
    MAX_SOURCE_TITLE_CHARS,
    SOURCE_REF_ROLES,
    is_source_ref,
)
from src.content_modules.refs import parse_content_ref
from tools.df_import.plan_check import check_plan
from tools.df_import.plan_schema import (
    ADVENTURE_KEYS_V2,
    HANDOUT_MEDIA_ROLE,
    ID_RE,
    MAX_MILESTONE_ADVANCEMENT,
    MAX_SCENE_PLAN_RECORDS,
    MAX_SCENE_TOKENS,
    MAX_SCENE_WALLS,
    NODE_KEYS_V2,
    PACKAGED_ASSET_ID_RE,
    PLAN_VERSION_V2,
    ACTOR_VIEW_PLAN_KEYS,
    SOURCE_BLOCK_PLAN_KEYS,
    SOURCE_EVIDENCE_KEYS,
    SOURCE_LIBRARY_KEYS_V2,
    SOURCE_PROVENANCE_KEYS,
    SOURCE_PROVENANCE_KINDS,
    SOURCE_PROVENANCE_RELATIONS,
    SOURCE_RESOLUTIONS,
    SOURCE_SECTION_PLAN_KEYS,
    TACTICAL_PROFILE_ID,
    TACTICAL_RUNTIME_ID,
    TOP_KEYS_V2,
    _ADVENTURE_KEYS,
    _HANDOUT_PLAN_KEYS,
    _MILESTONE_ADVANCEMENT_KEYS,
    _MODULE_KEYS,
    _NODE_KEYS,
    _NPC_ENTITY_PLAN_KEYS,
    _SCENE_PLAN_KEYS,
    _SCENE_TOKEN_KEYS,
    _SCENE_WALL_KEYS,
    issue,
)
from tools.df_import.plan_schema import (
    MAX_SOURCE_EVIDENCE_PER_BLOCK,
    MAX_SOURCE_LIBRARY_RECORDS,
)

_MAX_ID_CHARS = 120
_FIELD_FIX = "fix the value per the tactical Plan v2 field contract"
_SOURCE_REF_ENTRY_KEYS = ("ref", "role", "conditions", "usage_hint")


def _items(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _records(value: Any) -> list[dict[str, Any]]:
    return [item for item in _items(value) if isinstance(item, dict)]


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_int_in(value: Any, minimum: int, maximum: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and minimum <= value <= maximum


def _err(
    code: str, path: str, message: str, issues: list[dict[str, str]],
    *, expected: str = "", actual: str = "", fix: str = _FIELD_FIX,
) -> None:
    issues.append(issue(code, "blocker", path, message, expected=expected, actual=actual, fix=fix))


def _check_extra_keys(
    row: dict[str, Any], allowed: tuple[str, ...], path: str, issues: list[dict[str, str]],
) -> None:
    extra = sorted(set(row) - set(allowed))
    if extra:
        where = f"{path}.{extra[0]}" if path else f"$.{extra[0]}"
        _err("plan_unknown_field", where, f"unknown field {extra[0]!r}", issues)


def _check_id(value: Any, path: str, issues: list[dict[str, str]]) -> str:
    if not isinstance(value, str) or not value.strip():
        _err("plan_field_invalid", path, "required id is missing", issues)
        return ""
    if not ID_RE.fullmatch(value) or len(value) > _MAX_ID_CHARS:
        _err(
            "plan_id_rule_invalid", path,
            "id must be a lowercase ASCII slug of at most 120 characters", issues,
            expected="^[a-z0-9][a-z0-9_.-]*$ (<=120 chars)", actual=value,
        )
        return ""
    return value


def _check_text(value: Any, path: str, label: str, issues: list[dict[str, str]]) -> None:
    if not isinstance(value, str) or not value.strip():
        _err("plan_field_invalid", path, f"{label} must be a non-empty string", issues)


def _check_local_ref(
    value: Any, prefix: str, known_ids: set[str], path: str, issues: list[dict[str, str]],
) -> None:
    if not isinstance(value, str) or not value.startswith(f"{prefix}:"):
        _err("plan_field_invalid", path, f"reference must be {prefix}:<id>", issues, actual=repr(value))
        return
    ref_id = value.split(":", 1)[1]
    if not ID_RE.fullmatch(ref_id) or len(ref_id) > _MAX_ID_CHARS:
        _err("plan_field_invalid", path, f"reference {prefix}:<id> has an invalid id", issues, actual=value)
        return
    if ref_id not in known_ids:
        target_key = {"scene": "scenes", "npc": "npc_entities", "handout": "handouts"}[prefix]
        _err(
            "plan_reference_unresolved", path,
            f"{prefix} reference does not resolve to a declared record", issues,
            actual=value, fix=f"declare it in adventure.{target_key}",
        )


def _check_item_reward_ref(
    raw_ref: Any, plugin_id: str, item_ids: set[str], path: str, issues: list[dict[str, str]],
) -> None:
    owner_source = f"module:{plugin_id}" if plugin_id else ""
    if not isinstance(raw_ref, (str, dict)) or (isinstance(raw_ref, str) and not raw_ref.strip()):
        _err(
            "plan_field_invalid", path,
            "item_reward ref must be a kind:id string or a content ref object", issues,
            actual=repr(raw_ref),
        )
        return
    try:
        parsed = parse_content_ref(raw_ref, default_source=owner_source)
    except ValueError as exc:
        _err("plan_field_invalid", path, str(exc), issues)
        return
    if parsed.kind != "item":
        _err(
            "plan_field_invalid", path, "item_reward ref must point at an item", issues,
            actual=parsed.canonical(),
        )
        return
    if not owner_source or parsed.source != owner_source or parsed.id not in item_ids:
        _err(
            "plan_reference_unresolved", path,
            "item_reward ref does not resolve to an item in catalogs.items", issues,
            expected=f"item:<item_id> under {owner_source}", actual=parsed.canonical(),
            fix="declare the item in catalogs.items and reference item:<item_id>",
        )


def _v1_projection(raw: dict[str, Any]) -> dict[str, Any]:
    """View passed to ``check_plan`` so shared sections are checked once.

    V2-only keys and ``on_complete`` are stripped here because the v2 checks
    validate them on the original payload; packaged ``handout_image`` roles are
    mapped to ``scene_image`` only to reuse v1 path/suffix/asset_id rules.
    """

    view = copy.deepcopy(raw)
    view.pop("runtime", None)
    view.pop("profile", None)
    view.pop("source_library", None)  # R2-1：v2 专有通道，v1 视图不可见
    view["plan_version"] = 1

    module = view.get("module")
    if isinstance(module, dict):
        view["module"] = {k: v for k, v in module.items() if k in _MODULE_KEYS}

    adventure = view.get("adventure")
    if isinstance(adventure, dict):
        view["adventure"] = {k: v for k, v in adventure.items() if k in _ADVENTURE_KEYS}
        nodes = view["adventure"].get("nodes")
        if isinstance(nodes, list):
            view["adventure"]["nodes"] = [
                {
                    k: v for k, v in node.items()
                    if k in _NODE_KEYS and k not in ("on_complete", "on_close", "scene_ref", "npc_refs")
                }
                if isinstance(node, dict) else node
                for node in nodes
            ]

    media = view.get("media")
    if isinstance(media, dict) and isinstance(media.get("assets"), list):
        for asset in media["assets"]:
            if (
                isinstance(asset, dict)
                and asset.get("handling") == "packaged"
                and asset.get("role") == HANDOUT_MEDIA_ROLE
            ):
                asset["role"] = "scene_image"
    return view


def _check_milestone_advancement(
    adv: dict[str, Any], milestone_ids: set[str], issues: list[dict[str, str]],
) -> None:
    rows = adv.get("milestone_advancement", [])
    path = "adventure.milestone_advancement"
    if not isinstance(rows, list):
        _err("plan_field_invalid", path, "must be an array", issues)
        return
    if len(rows) > MAX_MILESTONE_ADVANCEMENT:
        _err("plan_field_invalid", path, "exceeds maximum binding count", issues, actual=str(len(rows)))
    seen: set[str] = set()
    for index, row in enumerate(rows):
        row_path = f"{path}[{index}]"
        if not isinstance(row, dict):
            _err("plan_field_invalid", row_path, "binding must be an object", issues)
            continue
        _check_extra_keys(row, _MILESTONE_ADVANCEMENT_KEYS, row_path, issues)
        milestone_id = row.get("milestone_id")
        if not isinstance(milestone_id, str) or not milestone_id:
            _err("plan_field_invalid", f"{row_path}.milestone_id", "milestone_id is required", issues)
        else:
            if milestone_id in seen:
                _err("plan_duplicate_id", f"{row_path}.milestone_id", "duplicate milestone_id", issues, actual=milestone_id)
            seen.add(milestone_id)
            if milestone_id not in milestone_ids:
                _err(
                    "plan_reference_unresolved", f"{row_path}.milestone_id",
                    "milestone_advancement references an undeclared milestone", issues,
                    actual=milestone_id, fix="reference an id in adventure.milestones",
                )
        if not _is_int_in(row.get("target_level"), 1, 20):
            _err(
                "plan_field_invalid", f"{row_path}.target_level",
                "target_level must be an integer 1..20", issues, actual=repr(row.get("target_level")),
            )


def _check_scene_tokens(
    tokens: Any, path: str, npc_ids: set[str], issues: list[dict[str, str]],
) -> None:
    if not isinstance(tokens, list):
        _err("plan_field_invalid", path, "must be an array", issues)
        return
    if len(tokens) > MAX_SCENE_TOKENS:
        _err("plan_field_invalid", path, "token count exceeds maximum", issues, actual=str(len(tokens)))
    seen: set[str] = set()
    for index, token in enumerate(tokens):
        t_path = f"{path}[{index}]"
        if not isinstance(token, dict):
            _err("plan_field_invalid", t_path, "token must be an object", issues)
            continue
        _check_extra_keys(token, _SCENE_TOKEN_KEYS, t_path, issues)
        token_id = _check_id(token.get("token_id"), f"{t_path}.token_id", issues)
        if token_id:
            if token_id in seen:
                _err("plan_duplicate_id", f"{t_path}.token_id", "duplicate token_id in scene", issues, actual=token_id)
            seen.add(token_id)
        for axis in ("x", "y"):
            if not _is_number(token.get(axis)):
                _err("plan_field_invalid", f"{t_path}.{axis}", "must be a finite number", issues, actual=repr(token.get(axis)))
        if "npc_ref" in token and token["npc_ref"] not in (None, ""):
            _check_local_ref(token["npc_ref"], "npc", npc_ids, f"{t_path}.npc_ref", issues)
        if "disposition" in token and (
            not isinstance(token["disposition"], int) or isinstance(token["disposition"], bool)
        ):
            _err("plan_field_invalid", f"{t_path}.disposition", "must be an integer", issues, actual=repr(token["disposition"]))
        if "hidden" in token and not isinstance(token["hidden"], bool):
            _err("plan_field_invalid", f"{t_path}.hidden", "must be a boolean", issues, actual=repr(token["hidden"]))


def _check_scene_walls(walls: Any, path: str, issues: list[dict[str, str]]) -> None:
    if not isinstance(walls, list):
        _err("plan_field_invalid", path, "must be an array", issues)
        return
    if len(walls) > MAX_SCENE_WALLS:
        _err("plan_field_invalid", path, "wall count exceeds maximum", issues, actual=str(len(walls)))
    seen: set[str] = set()
    for index, wall in enumerate(walls):
        w_path = f"{path}[{index}]"
        if not isinstance(wall, dict):
            _err("plan_field_invalid", w_path, "wall must be an object", issues)
            continue
        _check_extra_keys(wall, _SCENE_WALL_KEYS, w_path, issues)
        wall_id = _check_id(wall.get("wall_id"), f"{w_path}.wall_id", issues)
        if wall_id:
            if wall_id in seen:
                _err("plan_duplicate_id", f"{w_path}.wall_id", "duplicate wall_id in scene", issues, actual=wall_id)
            seen.add(wall_id)
        for coord in ("x0", "y0", "x1", "y1"):
            if not _is_number(wall.get(coord)):
                _err("plan_field_invalid", f"{w_path}.{coord}", "must be a finite number", issues, actual=repr(wall.get(coord)))
        for flag in ("door", "door_state"):
            if flag in wall and not _is_int_in(wall[flag], 0, 2):
                _err("plan_field_invalid", f"{w_path}.{flag}", "must be an integer 0..2", issues, actual=repr(wall[flag]))


def _check_scenes(
    adv: dict[str, Any], npc_ids: set[str], scene_asset_ids: set[str],
    issues: list[dict[str, str]],
) -> None:
    rows = adv.get("scenes", [])
    path = "adventure.scenes"
    if not isinstance(rows, list):
        _err("plan_field_invalid", path, "must be an array", issues)
        return
    if len(rows) > MAX_SCENE_PLAN_RECORDS:
        _err("plan_field_invalid", path, "scene count exceeds maximum", issues, actual=str(len(rows)))
    seen_scenes: set[str] = set()
    for index, scene in enumerate(rows):
        s_path = f"{path}[{index}]"
        if not isinstance(scene, dict):
            _err("plan_field_invalid", s_path, "scene must be an object", issues)
            continue
        _check_extra_keys(scene, _SCENE_PLAN_KEYS, s_path, issues)
        scene_id = _check_id(scene.get("scene_id"), f"{s_path}.scene_id", issues)
        if scene_id:
            if scene_id in seen_scenes:
                _err("plan_duplicate_id", f"{s_path}.scene_id", "duplicate scene_id", issues, actual=scene_id)
            seen_scenes.add(scene_id)
        _check_text(scene.get("name"), f"{s_path}.name", "scene name", issues)
        asset_id = scene.get("asset_id")
        if not isinstance(asset_id, str) or not PACKAGED_ASSET_ID_RE.fullmatch(asset_id):
            _err("plan_field_invalid", f"{s_path}.asset_id", "scene asset_id must be a packaged asset id", issues, actual=repr(asset_id))
        elif asset_id not in scene_asset_ids:
            _err(
                "plan_reference_unresolved", f"{s_path}.asset_id",
                "scene asset_id does not resolve to a packaged scene_image asset", issues,
                actual=asset_id, fix="set a media.assets entry handling='packaged' and role='scene_image'",
            )
        _check_scene_tokens(scene.get("tokens", []), f"{s_path}.tokens", npc_ids, issues)
        _check_scene_walls(scene.get("walls", []), f"{s_path}.walls", issues)


def _resolution_index(sections: list[dict[str, Any]], blocks: list[dict[str, Any]]) -> dict[str, str]:
    index: dict[str, str] = {}
    for section in sections:
        section_id = section.get("section_id")
        if isinstance(section_id, str) and section_id:
            index[f"source_section:{section_id}"] = str(section.get("resolution", "compile"))
    for block in blocks:
        block_id = block.get("block_id")
        if isinstance(block_id, str) and block_id:
            index[f"source_block:{block_id}"] = str(block.get("resolution", "compile"))
    return index


def _check_actor_view(
    view: Any,
    path: str,
    *,
    gm_refs: set[str],
    source_index: dict[str, str],
    issues: list[dict[str, str]],
) -> None:
    if not isinstance(view, dict):
        _err("plan_field_invalid", path, "actor_view must be an object", issues)
        return
    _check_extra_keys(view, ACTOR_VIEW_PLAN_KEYS, path, issues)
    for key in ACTOR_VIEW_PLAN_KEYS:
        if key not in view or view[key] is None:
            continue
        refs = view[key]
        list_path = f"{path}.{key}"
        if not isinstance(refs, list) or len(refs) > 16:
            _err("plan_field_invalid", list_path, "actor_view list must have at most 16 refs", issues)
            continue
        for index, item in enumerate(refs):
            ref_path = f"{list_path}[{index}]"
            ref = item if isinstance(item, str) else ""
            if not is_source_ref(ref):
                _err("plan_field_invalid", ref_path, "actor_view entry is not a source ref", issues)
                continue
            if source_index.get(ref) == "dropped" or ref not in source_index:
                _err("plan_reference_unresolved", ref_path, "actor_view ref is not compiled", issues, actual=ref)
            if ref not in gm_refs:
                _err("plan_actor_view_outside_source_refs", ref_path, "actor_view ref must be declared in this NPC's source_refs", issues, actual=ref)


def _check_npcs_and_handouts(
    adv: dict[str, Any], handout_asset_ids: set[str], issues: list[dict[str, str]],
    *,
    source_index: dict[str, str],
) -> None:
    npc_rows = adv.get("npc_entities", [])
    if not isinstance(npc_rows, list):
        _err("plan_field_invalid", "adventure.npc_entities", "must be an array", issues)
    else:
        if len(npc_rows) > MAX_SCENE_PLAN_RECORDS:
            _err("plan_field_invalid", "adventure.npc_entities", "count exceeds maximum", issues, actual=str(len(npc_rows)))
        seen_npcs: set[str] = set()
        for index, row in enumerate(npc_rows):
            path = f"adventure.npc_entities[{index}]"
            if not isinstance(row, dict):
                _err("plan_field_invalid", path, "npc entity must be an object", issues)
                continue
            _check_extra_keys(row, _NPC_ENTITY_PLAN_KEYS, path, issues)
            npc_id = _check_id(row.get("npc_id"), f"{path}.npc_id", issues)
            if npc_id:
                if npc_id in seen_npcs:
                    _err("plan_duplicate_id", f"{path}.npc_id", "duplicate npc_id", issues, actual=npc_id)
                seen_npcs.add(npc_id)
            _check_text(row.get("name"), f"{path}.name", "npc name", issues)
            if "description" in row and not isinstance(row["description"], str):
                _err("plan_field_invalid", f"{path}.description", "must be a string", issues)
            if "actor_view" in row and row["actor_view"] is not None:
                gm_refs = {
                    str(entry.get("ref") or "")
                    for entry in _records(row.get("source_refs"))
                    if isinstance(entry, dict)
                }
                _check_actor_view(
                    row["actor_view"], f"{path}.actor_view",
                    gm_refs=gm_refs, source_index=source_index, issues=issues,
                )

    handout_rows = adv.get("handouts", [])
    if not isinstance(handout_rows, list):
        _err("plan_field_invalid", "adventure.handouts", "must be an array", issues)
        return
    if len(handout_rows) > MAX_SCENE_PLAN_RECORDS:
        _err("plan_field_invalid", "adventure.handouts", "count exceeds maximum", issues, actual=str(len(handout_rows)))
    seen_handouts: set[str] = set()
    for index, row in enumerate(handout_rows):
        path = f"adventure.handouts[{index}]"
        if not isinstance(row, dict):
            _err("plan_field_invalid", path, "handout must be an object", issues)
            continue
        _check_extra_keys(row, _HANDOUT_PLAN_KEYS, path, issues)
        handout_id = _check_id(row.get("handout_id"), f"{path}.handout_id", issues)
        if handout_id:
            if handout_id in seen_handouts:
                _err("plan_duplicate_id", f"{path}.handout_id", "duplicate handout_id", issues, actual=handout_id)
            seen_handouts.add(handout_id)
        _check_text(row.get("name"), f"{path}.name", "handout name", issues)
        if "description" in row and not isinstance(row["description"], str):
            _err("plan_field_invalid", f"{path}.description", "must be a string", issues)
        if "asset_id" in row and row["asset_id"] not in (None, ""):
            asset_id = row["asset_id"]
            if not isinstance(asset_id, str) or asset_id not in handout_asset_ids:
                _err(
                    "plan_reference_unresolved", f"{path}.asset_id",
                    "handout asset_id does not resolve to a packaged handout_image asset", issues,
                    actual=repr(asset_id), fix="set a media.assets entry handling='packaged' and role='handout_image'",
                )


def _fact_keys_available(adventure: dict[str, Any]) -> set[str]:
    keys: set[str] = set()
    seed = adventure.get("world_seed")
    if isinstance(seed, dict):
        for fact in _records(seed.get("facts")):
            key = fact.get("key")
            if isinstance(key, str) and key:
                keys.add(key)
    for node in _records(adventure.get("nodes")):
        for outcome in [* _records(node.get("on_complete")), * _records(node.get("on_close"))]:
            if outcome.get("type") != "world_op":
                continue
            op = outcome.get("op")
            if isinstance(op, dict) and op.get("op") == "set_fact":
                key = op.get("key")
                if isinstance(key, str) and key:
                    keys.add(key)
    return keys


def _check_outcomes(
    node: dict[str, Any], node_path: str, target_maps: dict[str, set[str]],
    plugin_id: str, item_ids: set[str], handout_ids: set[str], fact_keys: set[str],
    issues: list[dict[str, str]],
    *,
    closing: bool = False,
) -> None:
    field = "on_close" if closing else "on_complete"
    outcomes = node.get(field, [])
    oc_path = f"{node_path}.{field}"
    validator = validate_close_outcome if closing else validate_outcome
    if outcomes is None:
        return
    if not isinstance(outcomes, list):
        _err("plan_field_invalid", oc_path, "must be an array", issues)
        return
    if len(outcomes) > MAX_OUTCOMES_PER_NODE:
        _err("plan_field_invalid", oc_path, f"{field} exceeds {MAX_OUTCOMES_PER_NODE} entries", issues, actual=str(len(outcomes)))
    for o_index, outcome in enumerate(outcomes):
        o_path = f"{oc_path}[{o_index}]"
        try:
            normalized = validator(outcome)
        except OutcomeError as exc:
            _err("plan_field_invalid", o_path, str(exc), issues)
            continue
        outcome_type = normalized["type"]
        if outcome_type == "item_reward":
            _check_item_reward_ref(normalized.get("ref"), plugin_id, item_ids, f"{o_path}.ref", issues)
        elif outcome_type == "progress_event":
            event_kind = str(normalized.get("kind") or "")
            ref_id = normalized.get("id")
            target_ids = target_maps.get(event_kind, set())
            if not ref_id:
                _err("plan_field_invalid", f"{o_path}.id", "progress_event requires a non-empty id", issues)
            elif ref_id not in target_ids:
                _outcome_ref_missing(event_kind, str(ref_id), f"{o_path}.id", issues)
        elif outcome_type == "reveal":
            ref = str(normalized.get("ref") or "")
            if normalized.get("kind") == "handout":
                if handout_entity_id(ref) not in handout_ids:
                    _err(
                        "plan_reference_unresolved", f"{o_path}.ref",
                        "handout reveal target is not declared in adventure.handouts", issues,
                        actual=ref, fix="add a matching entry to adventure.handouts",
                    )
            elif ref not in fact_keys:
                _err(
                    "plan_reference_unresolved", f"{o_path}.ref",
                    "fact reveal target is neither a seed fact nor a declared set_fact op", issues,
                    actual=ref, fix="seed the fact in world_seed.facts or set it via a world_op set_fact",
                )


def _outcome_ref_missing(event_kind: str, ref_id: str, path: str, issues: list[dict[str, str]]) -> None:
    _err(
        "plan_reference_unresolved", path,
        f"{event_kind} target does not exist in the graph", issues,
        actual=ref_id, fix="reference a declared node/objective/milestone id",
    )


def _collect_ids(rows: Any) -> set[str]:
    result: set[str] = set()
    for row in _records(rows):
        value = row.get("id")
        if isinstance(value, str) and value:
            result.add(value)
    return result


def _collect_key(rows: Any, key: str) -> set[str]:
    result: set[str] = set()
    for row in _records(rows):
        value = row.get(key)
        if isinstance(value, str) and value:
            result.add(value)
    return result


def _check_nodes(
    adv: dict[str, Any], npc_ids: set[str], scene_ids: set[str], handout_ids: set[str],
    item_ids: set[str], plugin_id: str, issues: list[dict[str, str]],
) -> None:
    raw_nodes = adv.get("nodes")
    target_maps = {
        "node_completed": _collect_ids(raw_nodes),
        "objective_completed": _collect_ids(adv.get("objectives")),
        "milestone_reached": _collect_ids(adv.get("milestones")),
    }
    fact_keys = _fact_keys_available(adv)

    if isinstance(raw_nodes, list):
        for index, raw_node in enumerate(raw_nodes):
            if not isinstance(raw_node, dict):
                continue
            path = f"adventure.nodes[{index}]"
            _check_extra_keys(raw_node, NODE_KEYS_V2, path, issues)
            if "gm_notes" in raw_node:
                gm_notes = raw_node["gm_notes"]
                if not isinstance(gm_notes, str) or len(gm_notes) > MAX_GM_NOTES_CHARS:
                    _err(
                        "plan_field_invalid", f"{path}.gm_notes",
                        f"gm_notes must be a string of at most {MAX_GM_NOTES_CHARS} characters", issues,
                    )
            _check_outcomes(
                raw_node, path, target_maps, plugin_id, item_ids, handout_ids, fact_keys, issues,
            )
            _check_outcomes(
                raw_node, path, target_maps, plugin_id, item_ids, handout_ids, fact_keys, issues,
                closing=True,
            )
            scene_ref = raw_node.get("scene_ref")
            if scene_ref is not None and scene_ref != "":
                _check_local_ref(scene_ref, "scene", scene_ids, f"{path}.scene_ref", issues)
            npc_refs = raw_node.get("npc_refs")
            if npc_refs is not None:
                if not isinstance(npc_refs, list):
                    _err("plan_field_invalid", f"{path}.npc_refs", "npc_refs must be an array", issues)
                else:
                    if len(npc_refs) > MAX_REFS_PER_NODE:
                        _err("plan_field_invalid", f"{path}.npc_refs", f"npc_refs exceeds {MAX_REFS_PER_NODE} entries", issues)
                    for r_index, ref in enumerate(npc_refs):
                        _check_local_ref(ref, "npc", npc_ids, f"{path}.npc_refs[{r_index}]", issues)
            if raw_node.get("type") not in ("ending", "reference") and not raw_node.get("transitions"):
                _err(
                    "plan_leaf_node_forbidden", f"{path}.transitions",
                    "non-ending, non-reference nodes must declare at least one outgoing transition", issues,
                    fix="add a transition to a declared node, set type='reference', or set type='ending'",
                )

    adjacency: dict[str, list[str]] = {}
    for node in _records(raw_nodes):
        nid = node.get("id")
        if isinstance(nid, str) and nid:
            adjacency[nid] = [
                str(tr["to"]) for tr in _records(node.get("transitions"))
                if isinstance(tr.get("to"), str) and tr["to"]
            ]
    reachable: set[str] = set()
    queue: list[str] = [s for s in _items(adv.get("start_node_ids")) if isinstance(s, str)]
    while queue:
        current = queue.pop(0)
        if current in reachable:
            continue
        reachable.add(current)
        for nxt in adjacency.get(current, []):
            if nxt not in reachable:
                queue.append(nxt)
    endings = {
        str(n["id"]) for n in _records(raw_nodes)
        if n.get("type") == "ending" and isinstance(n.get("id"), str)
    }
    if not (reachable & endings):
        message = (
            "adventure must declare at least one reachable ending node"
            if not endings else "no ending node is reachable from adventure.start_node_ids"
        )
        _err("plan_ending_unreachable", "adventure.nodes", message, issues)


def _all_blocks_authored(raw: dict[str, Any]) -> bool:
    """R2-2：纯 authored 源文库不需要原始 PDF 的 ``source`` 声明。"""

    library = raw.get("source_library")
    if not isinstance(library, dict):
        return False
    blocks = library.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        return False
    for block in blocks:
        if not isinstance(block, dict):
            return False
        provenance = block.get("provenance")
        if not isinstance(provenance, dict) or provenance.get("kind") != "authored":
            return False
    return True


def _check_world_and_source(raw: dict[str, Any], issues: list[dict[str, str]]) -> None:
    source = raw.get("source")
    # R2-2：纯 authored 源文库（原创模组、无 PDF）可完全省略 source；
    # 其余情况（含 extracted/adapted 块或无源文库的旧 Plan）沿用原必填规则。
    if source is None:
        if not _all_blocks_authored(raw):
            _err("plan_field_invalid", "source", "tactical profile requires a source object", issues)
    elif isinstance(source, dict):
        if isinstance(source.get("files"), list) and not source["files"]:
            _err("plan_field_invalid", "source.files", "tactical profile requires at least one source file", issues)
        elif source.get("files") is None:
            _err("plan_field_invalid", "source.files", "source.files must be declared", issues)
        if isinstance(source.get("sections"), list) and not source["sections"]:
            _err("plan_field_invalid", "source.sections", "tactical profile requires at least one source section", issues)
        elif source.get("sections") is None:
            _err("plan_field_invalid", "source.sections", "source.sections must be declared", issues)
    else:
        _err("plan_field_invalid", "source", "tactical profile requires a source object", issues)

    world = raw.get("world")
    if not isinstance(world, dict):
        _err("plan_field_invalid", "world", "tactical profile requires a world object", issues)
        return
    _check_text(world.get("world_id"), "world.world_id", "world_id", issues)
    if not isinstance(world.get("template"), dict) or not world["template"]:
        _err("plan_field_invalid", "world.template", "tactical profile requires a non-empty world.template", issues)
    # R2-1（主计划 §8.2；裁决 2027-01-02）：取消新 tactical world.book 必填——
    # 新模组不以 Book 为前置；带 book 的 legacy 输入仍在显式兼容边界内接受。
    template = world.get("template")
    if isinstance(template, dict):
        # R2-1（裁决 2027-01-02）：source_pages 存在时必须合法；"派生展示文本
        # 出处校验非空"按裁决落在 v2_doctor，不在 build 门禁的 issue 精确断言面。
        source_pages = template.get("source_pages")
        if source_pages is not None and (
            not isinstance(source_pages, list)
            or not source_pages
            or not all(_is_int_in(page, 1, 10_000) for page in source_pages)
        ):
            _err(
                "plan_field_invalid", "world.template.source_pages",
                "world.template.source_pages must be a non-empty list of page integers", issues,
            )
    if not isinstance(world.get("book"), dict) and not isinstance(raw.get("source_library"), dict):
        issues.append(issue(
            "plan_guidance_channel_missing", "warning", "world.book",
            "plan declares neither world.book nor source_library: no GM guidance channel",
            expected="world.book (legacy) or source_library (R2 source contract)",
            actual="neither", fix="declare a source_library or a legacy book",
        ))


def _check_source_library_section(
    index: int, section: dict[str, Any], section_ids: dict[str, dict[str, Any]],
    issues: list[dict[str, str]],
) -> None:
    path = f"source_library.sections[{index}]"
    _check_extra_keys(section, SOURCE_SECTION_PLAN_KEYS, path, issues)
    section_id = section.get("section_id")
    if not isinstance(section_id, str) or not ID_RE.fullmatch(section_id or ""):
        _err("plan_field_invalid", f"{path}.section_id", "section_id must match the plan id pattern", issues)
    else:
        if section_id in section_ids:
            _err("plan_field_invalid", f"{path}.section_id", "section_id is not unique", issues)
        else:
            section_ids[section_id] = section
    _check_text(section.get("title"), f"{path}.title", "title", issues)
    if isinstance(section.get("title"), str) and len(section["title"]) > MAX_SOURCE_TITLE_CHARS:
        _err("plan_field_invalid", f"{path}.title", f"title exceeds {MAX_SOURCE_TITLE_CHARS} characters", issues)
    order = section.get("order")
    if not _is_int_in(order, 1, 10_000):
        _err("plan_field_invalid", f"{path}.order", "order must be a positive integer", issues)
    resolution = section.get("resolution", "compile")
    if resolution not in SOURCE_RESOLUTIONS:
        _err("plan_field_invalid", f"{path}.resolution", f"resolution must be one of {SOURCE_RESOLUTIONS}", issues)


def _check_block_provenance(
    block: dict[str, Any], path: str, issues: list[dict[str, str]],
) -> str | None:
    """Validate block provenance against the R1 closed matrix; return kind or None."""

    if "provenance" not in block:
        _err(
            "plan_field_invalid", f"{path}.provenance",
            "provenance is required (kind authored|extracted|adapted)", issues,
        )
        return None
    provenance = block.get("provenance")
    if not isinstance(provenance, dict):
        _err("plan_field_invalid", f"{path}.provenance", "provenance must be an object", issues)
        return None
    extra = sorted(set(provenance) - set(SOURCE_PROVENANCE_KEYS))
    if extra:
        _err(
            "plan_field_invalid", f"{path}.provenance.{extra[0]}",
            f"unknown field {extra[0]!r}", issues,
        )
    kind = provenance.get("kind")
    if kind not in SOURCE_PROVENANCE_KINDS:
        _err(
            "plan_field_invalid", f"{path}.provenance.kind",
            f"kind must be one of {SOURCE_PROVENANCE_KINDS}", issues,
            actual=repr(kind),
        )
        kind = None
    if "revision" in provenance:
        revision = provenance.get("revision")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            _err(
                "plan_field_invalid", f"{path}.provenance.revision",
                "revision must be a positive integer", issues, actual=repr(revision),
            )
    elif kind in ("authored", "adapted"):
        _err(
            "plan_field_invalid", f"{path}.provenance.revision",
            f"revision is required for kind {kind!r}", issues,
        )
    if "relation" in provenance:
        relation = provenance.get("relation")
        if kind != "adapted":
            _err(
                "plan_field_invalid", f"{path}.provenance.relation",
                "relation is only allowed for adapted blocks", issues,
            )
        elif relation not in SOURCE_PROVENANCE_RELATIONS:
            _err(
                "plan_field_invalid", f"{path}.provenance.relation",
                f"relation must be one of {SOURCE_PROVENANCE_RELATIONS}", issues,
                actual=repr(relation),
            )
    elif kind == "adapted":
        _err(
            "plan_field_invalid", f"{path}.provenance.relation",
            "relation is required for adapted blocks", issues,
        )
    return kind


def _check_block_evidence(
    block: dict[str, Any], kind: str | None, path: str, issues: list[dict[str, str]],
) -> None:
    if kind is None:
        return
    evidence = block.get("evidence")
    if kind == "authored":
        if "evidence" in block and (not isinstance(evidence, list) or evidence):
            _err(
                "plan_field_invalid", f"{path}.evidence",
                "authored blocks must not carry physical evidence (omit it or use [])", issues,
            )
        return
    if not isinstance(evidence, list) or not evidence:
        _err("plan_field_invalid", f"{path}.evidence", "evidence must be a non-empty array", issues)
        return
    if len(evidence) > MAX_SOURCE_EVIDENCE_PER_BLOCK:
        _err(
            "plan_field_invalid", f"{path}.evidence",
            f"evidence exceeds {MAX_SOURCE_EVIDENCE_PER_BLOCK} entries", issues,
        )
    previous: tuple[int, int] | None = None
    for e_index, row in enumerate(_records(evidence)):
        e_path = f"{path}.evidence[{e_index}]"
        _check_extra_keys(row, SOURCE_EVIDENCE_KEYS, e_path, issues)
        for field_name in ("source_sha256", "quote_sha256"):
            value = row.get(field_name)
            if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value.lower()) or value.lower() != value:
                _err("plan_field_invalid", f"{e_path}.{field_name}", f"{field_name} must be a lowercase 64-hex digest", issues)
        page = row.get("page")
        if isinstance(page, bool) or not isinstance(page, int) or not 1 <= page <= 10_000:
            _err("plan_field_invalid", f"{e_path}.page", "page must be a positive integer", issues)
            page = 0
        char_start = row.get("char_start")
        char_end = row.get("char_end")
        if (
            isinstance(char_start, bool) or not isinstance(char_start, int)
            or isinstance(char_end, bool) or not isinstance(char_end, int)
            or not 0 <= char_start <= 10_000_000 or not 0 <= char_end <= 10_000_000
            or char_start > char_end
        ):
            _err("plan_field_invalid", f"{e_path}.char_start", "char offsets must satisfy 0 <= char_start <= char_end", issues)
            char_start, char_end = 0, 0
        current = (page, char_start)
        if previous is not None and current < previous:
            _err("plan_field_invalid", f"{e_path}", "evidence must be ordered by (page, char_start) without going back", issues)
        previous = current


def _check_source_library_blocks(
    blocks: Any, section_ids: dict[str, dict[str, Any]], issues: list[dict[str, str]],
) -> None:
    declared_block_ids = {
        str(row.get("block_id")) for row in blocks if isinstance(row.get("block_id"), str)
    }
    block_ids: set[str] = set()
    section_orders: dict[str, set[int]] = {}
    for index, block in enumerate(_records(blocks)):
        path = f"source_library.blocks[{index}]"
        _check_extra_keys(block, SOURCE_BLOCK_PLAN_KEYS, path, issues)
        block_id = block.get("block_id")
        if not isinstance(block_id, str) or not ID_RE.fullmatch(block_id or ""):
            _err("plan_field_invalid", f"{path}.block_id", "block_id must match the plan id pattern", issues)
        elif block_id in block_ids:
            _err("plan_field_invalid", f"{path}.block_id", "block_id is not unique", issues)
        else:
            block_ids.add(block_id)
        _check_text(block.get("name"), f"{path}.name", "name", issues)
        section_ref = str(block.get("section_ref") or "")
        if section_ref != f"source_section:{section_ref.partition(':')[2]}" or section_ref.partition(":")[2] not in section_ids:
            _err("plan_field_invalid", f"{path}.section_ref", f"section_ref does not resolve to a declared section: {section_ref!r}", issues)
        else:
            orders = section_orders.setdefault(section_ref.partition(":")[2], set())
            order = block.get("order")
            if isinstance(order, bool) or not isinstance(order, int) or not 1 <= order <= 10_000:
                _err("plan_field_invalid", f"{path}.order", "order must be a positive integer", issues)
            elif order in orders:
                _err("plan_field_invalid", f"{path}.order", f"duplicate order {order} within section {section_ref.partition(':')[2]!r}", issues)
            else:
                orders.add(order)
        text = block.get("text")
        if not isinstance(text, str) or not text.strip():
            _err("plan_field_invalid", f"{path}.text", "text must be a non-empty string", issues)
        elif len(text) > MAX_SOURCE_BLOCK_TEXT_CHARS:
            _err("plan_field_invalid", f"{path}.text", f"text exceeds {MAX_SOURCE_BLOCK_TEXT_CHARS} characters", issues)
        resolution = block.get("resolution", "compile")
        if resolution not in SOURCE_RESOLUTIONS:
            _err("plan_field_invalid", f"{path}.resolution", f"resolution must be one of {SOURCE_RESOLUTIONS}", issues)
        kind = _check_block_provenance(block, path, issues)
        _check_block_evidence(block, kind, path, issues)
        see_also = block.get("see_also_refs")
        if see_also is not None:
            if not isinstance(see_also, list):
                _err("plan_field_invalid", f"{path}.see_also_refs", "see_also_refs must be an array", issues)
            else:
                for s_index, ref in enumerate(see_also):
                    target_id = str(ref or "").partition(":")[2]
                    kind_name = str(ref or "").partition(":")[0]
                    ok = kind_name in ("source_section", "source_block") and bool(target_id) and (
                        target_id in section_ids or target_id in declared_block_ids
                    )
                    if not ok:
                        _err("plan_field_invalid", f"{path}.see_also_refs[{s_index}]", f"see_also_refs entry does not resolve to a declared section/block: {ref!r}", issues)


def _source_resolution_index(library: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """Map ``kind:id`` -> (kind, resolution) for declared source targets."""

    index: dict[str, tuple[str, str]] = {}
    for section in _records(library.get("sections")):
        section_id = section.get("section_id")
        if isinstance(section_id, str) and section_id:
            resolution = section.get("resolution", "compile")
            index[f"source_section:{section_id}"] = ("section", str(resolution))
    for block in _records(library.get("blocks")):
        block_id = block.get("block_id")
        if isinstance(block_id, str) and block_id:
            resolution = block.get("resolution", "compile")
            index[f"source_block:{block_id}"] = ("block", str(resolution))
    return index


def _check_source_library_references(raw: dict[str, Any], issues: list[dict[str, str]]) -> None:
    """R2-2: dropped targets are never referenced; index_only is lookup-only."""

    library = raw.get("source_library")
    if not isinstance(library, dict):
        return
    index = _source_resolution_index(library)
    dropped = {ref for ref, (_kind, resolution) in index.items() if resolution == "dropped"}
    index_only = {ref for ref, (_kind, resolution) in index.items() if resolution == "index_only"}
    if dropped:
        for s_index, section in enumerate(_records(library.get("sections"))):
            parent_ref = str(section.get("parent_ref") or "")
            if parent_ref in dropped:
                _err(
                    "source_target_dropped", f"source_library.sections[{s_index}].parent_ref",
                    "parent_ref points at a dropped section", issues,
                )
        for b_index, block in enumerate(_records(library.get("blocks"))):
            section_ref = str(block.get("section_ref") or "")
            if section_ref in dropped:
                _err(
                    "source_target_dropped", f"source_library.blocks[{b_index}].section_ref",
                    "section_ref points at a dropped section", issues,
                )
            for s_index, ref in enumerate(_items(block.get("see_also_refs"))):
                if str(ref) in dropped:
                    _err(
                        "source_target_dropped", f"source_library.blocks[{b_index}].see_also_refs[{s_index}]",
                        "see_also_refs points at a dropped source target", issues,
                    )
    raw_adventure = raw.get("adventure")
    adv: dict[str, Any] = raw_adventure if isinstance(raw_adventure, dict) else {}
    resource_refs: list[tuple[str, Any]] = []
    for n_index, node in enumerate(_records(adv.get("nodes"))):
        resource_refs.append((f"adventure.nodes[{n_index}]", node.get("source_refs")))
    for s_index, scene in enumerate(_records(adv.get("scenes"))):
        resource_refs.append((f"adventure.scenes[{s_index}]", scene.get("source_refs")))
    for p_index, npc in enumerate(_records(adv.get("npc_entities"))):
        resource_refs.append((f"adventure.npc_entities[{p_index}]", npc.get("source_refs")))
    for base_path, refs in resource_refs:
        for r_index, entry in enumerate(_records(refs)):
            ref = str(entry.get("ref") or "")
            target = index.get(ref)
            if target is None:
                continue  # 未解析目标已由闭集校验报告
            if ref in dropped:
                _err(
                    "source_target_dropped", f"{base_path}.source_refs[{r_index}].ref",
                    "source_refs points at a dropped source target", issues,
                )
            elif ref in index_only and entry.get("role") != "reference":
                _err(
                    "source_role_not_allowed", f"{base_path}.source_refs[{r_index}].role",
                    "index_only source targets allow only role 'reference'", issues,
                    actual=repr(entry.get("role")),
                )


def _check_source_library(raw: dict[str, Any], issues: list[dict[str, str]]) -> None:
    """R2-1/R2-2 source library input contract (§3/§8.2; compiler in R2-2)."""

    library = raw.get("source_library")
    if library is None:
        return
    if not isinstance(library, dict):
        _err("plan_field_invalid", "source_library", "source_library must be an object", issues)
        return
    _check_extra_keys(library, SOURCE_LIBRARY_KEYS_V2, "source_library", issues)
    sections = _records(library.get("sections"))
    if len(sections) > MAX_SOURCE_LIBRARY_RECORDS:
        _err("plan_field_invalid", "source_library.sections", f"sections exceed {MAX_SOURCE_LIBRARY_RECORDS} records", issues)
    if not sections:
        _err("plan_field_invalid", "source_library.sections", "source_library requires at least one section", issues)
    section_ids: dict[str, dict[str, Any]] = {}
    for index, section in enumerate(sections):
        _check_source_library_section(index, section, section_ids, issues)
    # 章节同父 order 唯一（镜像 R1 bundle 校验）；二次扫描允许 parent 前向声明。
    parent_orders: dict[tuple[str, int], int] = {}
    for index, section in enumerate(sections):
        parent = str(section.get("parent_ref") or "").partition(":")[2]
        order = section.get("order")
        if (
            parent and parent in section_ids
            and isinstance(order, int) and not isinstance(order, bool) and 1 <= order <= 10_000
        ):
            key = (parent, order)
            if key in parent_orders:
                _err(
                    "plan_field_invalid", f"source_library.sections[{index}].order",
                    f"duplicate order {order} within parent section {parent!r}", issues,
                )
            else:
                parent_orders[key] = index
    blocks = _records(library.get("blocks"))
    if len(blocks) > MAX_SOURCE_LIBRARY_RECORDS:
        _err("plan_field_invalid", "source_library.blocks", f"blocks exceed {MAX_SOURCE_LIBRARY_RECORDS} records", issues)
    _check_source_library_blocks(blocks, section_ids, issues)
    has_content = bool(sections or blocks)
    if blocks and all(str(block.get("resolution", "compile")) == "dropped" for block in blocks):
        _err(
            "plan_field_invalid", "source_library.blocks",
            "source_library must compile at least one block (all blocks are dropped)", issues,
        )
    if has_content:
        resolution_index = _source_resolution_index(library)
        compiled = [
            resolution for _kind, resolution in resolution_index.values()
            if resolution in ("compile", "index_only")
        ]
        if resolution_index and not compiled:
            _err(
                "plan_field_invalid", "source_library",
                "source_library must compile at least one section or block (all records are dropped)", issues,
            )
        world = raw.get("world")
        book = world.get("book") if isinstance(world, dict) else None
        entries = book.get("entries") if isinstance(book, dict) else None
        if isinstance(entries, list) and entries:
            _err(
                "plan_source_library_conflicts_with_book", "source_library",
                "source_library and world.book.entries are mutually exclusive guidance channels", issues,
                fix="remove world.book.entries or drop the source_library",
            )
    _check_source_library_references(raw, issues)


def _check_source_refs_list(
    refs: Any, path: str, block_ids: set[str], section_ids: set[str],
    issues: list[dict[str, str]],
) -> None:
    if refs is None:
        return
    if not isinstance(refs, list) or len(refs) > MAX_SOURCE_REFS_PER_NODE:
        _err("plan_field_invalid", f"{path}.source_refs", f"source_refs must be an array of at most {MAX_SOURCE_REFS_PER_NODE} entries", issues)
        return
    for r_index, entry in enumerate(_records(refs)):
        entry_path = f"{path}.source_refs[{r_index}]"
        extra = sorted(set(entry) - set(_SOURCE_REF_ENTRY_KEYS))
        if extra:
            _err("plan_field_invalid", entry_path, f"unknown field: {extra[0]!r}", issues)
        ref = str(entry.get("ref") or "")
        target_id = ref.partition(":")[2]
        kind = ref.partition(":")[0]
        if kind == "source_block":
            ok = target_id in block_ids
        elif kind == "source_section":
            ok = target_id in section_ids
        else:
            ok = False
        if not ref or not ok:
            _err("plan_field_invalid", f"{entry_path}.ref", f"ref does not resolve to a declared source target: {ref!r}", issues)
        role = entry.get("role")
        if role not in SOURCE_REF_ROLES:
            _err("plan_field_invalid", f"{entry_path}.role", f"role must be one of {SOURCE_REF_ROLES}", issues)
        if role == "reference" and not isinstance(entry.get("usage_hint"), str):
            _err("plan_field_invalid", f"{entry_path}.usage_hint", "reference role requires a usage_hint", issues)
        conditions = entry.get("conditions")
        if conditions not in (None, []):
            try:
                validate_gates(conditions, label=entry_path)
            except ValueError as exc:
                _err("plan_field_invalid", f"{entry_path}.conditions", str(exc), issues)


def _check_node_source_refs(
    raw_nodes: Any, library: Any, issues: list[dict[str, str]],
    *,
    adv: dict[str, Any] | None = None,
) -> None:
    """Plan-side ``source_refs`` closed-set check; mirrors the R1 bundle contract.

    R2-3 extends the same four-field closed set to ``scenes[].source_refs`` and
    ``npc_entities[].source_refs`` (the bundle-level resource consumer kinds).
    """

    block_ids: set[str] = set()
    section_ids: set[str] = set()
    if isinstance(library, dict):
        block_ids = {str(row.get("block_id")) for row in _records(library.get("blocks"))}
        section_ids = {str(row.get("section_id")) for row in _records(library.get("sections"))}
    for index, raw_node in enumerate(_records(raw_nodes)):
        _check_source_refs_list(
            raw_node.get("source_refs"), f"adventure.nodes[{index}]",
            block_ids, section_ids, issues,
        )
    if not isinstance(adv, dict):
        return
    for index, scene in enumerate(_records(adv.get("scenes"))):
        _check_source_refs_list(
            scene.get("source_refs"), f"adventure.scenes[{index}]",
            block_ids, section_ids, issues,
        )
    for index, npc in enumerate(_records(adv.get("npc_entities"))):
        _check_source_refs_list(
            npc.get("source_refs"), f"adventure.npc_entities[{index}]",
            block_ids, section_ids, issues,
        )


def _rehearse_graph_v2(raw: dict[str, Any], issues: list[dict[str, str]]) -> None:
    from src.adventures.graph_v2 import AdventureGraphV2Error, validate_graph_v2

    from tools.df_import.plan_schema import PlanError
    from tools.df_import.plan_v2 import graph_v2_from_plan, normalize_plan_v2

    try:
        graph = graph_v2_from_plan(normalize_plan_v2(raw))
        validate_graph_v2(graph)
    except (AdventureGraphV2Error, OutcomeError, PlanError) as exc:
        _err(
            "plan_graph_v2_invalid", "adventure",
            f"projected adventure graph fails validate_graph_v2: {exc}", issues,
            fix="fix the graph fields reported by validate_graph_v2",
        )


def check_plan_v2(raw: Any) -> list[dict[str, str]]:
    """Return all structural, reference and graph issues for a Plan v2 payload."""

    if not isinstance(raw, dict):
        return [issue(
            "plan_invalid", "blocker", "$", "plan root must be an object",
            expected="JSON object", actual=type(raw).__name__, fix="rewrite plan.json as an object",
        )]

    own: list[dict[str, str]] = []
    _check_extra_keys(raw, TOP_KEYS_V2, "", own)
    if raw.get("runtime") != TACTICAL_RUNTIME_ID:
        _err(
            "plan_field_invalid", "runtime", "tactical profile requires runtime='core:dnd2024'", own,
            actual=repr(raw.get("runtime")),
        )
    if raw.get("profile") != TACTICAL_PROFILE_ID:
        _err(
            "plan_field_invalid", "profile", "tactical profile requires profile='tactical'", own,
            actual=repr(raw.get("profile")),
        )
    version = raw.get("plan_version")
    if not isinstance(version, int) or isinstance(version, bool) or version != PLAN_VERSION_V2:
        _err(
            "plan_version_unsupported", "plan_version", "unsupported plan_version for tactical profile", own,
            expected=str(PLAN_VERSION_V2), actual=repr(version), fix="set plan_version to 2",
        )

    module = raw.get("module")
    if isinstance(module, dict) and "runtime" in module and module.get("runtime") != TACTICAL_RUNTIME_ID:
        _err("plan_field_invalid", "module.runtime", "module.runtime must equal top-level runtime", own, actual=repr(module.get("runtime")))

    _check_world_and_source(raw, own)
    _check_source_library(raw, own)

    media = raw.get("media")
    scene_asset_ids: set[str] = set()
    handout_asset_ids: set[str] = set()
    for asset in _records(media.get("assets") if isinstance(media, dict) else None):
        if asset.get("handling") != "packaged":
            continue
        aid = asset.get("asset_id")
        if not isinstance(aid, str):
            continue
        if asset.get("role") == "scene_image":
            scene_asset_ids.add(aid)
        elif asset.get("role") == HANDOUT_MEDIA_ROLE:
            handout_asset_ids.add(aid)

    adv = raw.get("adventure")
    if isinstance(adv, dict):
        _check_extra_keys(adv, ADVENTURE_KEYS_V2, "adventure", own)
        milestone_ids = _collect_ids(adv.get("milestones"))
        if not milestone_ids:
            _err("plan_field_invalid", "adventure.milestones", "tactical profile requires at least one milestone", own)
        catalogs = raw.get("catalogs")
        item_ids = _collect_key(catalogs.get("items") if isinstance(catalogs, dict) else None, "item_id")
        plugin_id = str(module.get("plugin_id") or "") if isinstance(module, dict) else ""

        npc_ids = _collect_key(adv.get("npc_entities"), "npc_id")
        scene_ids = _collect_key(adv.get("scenes"), "scene_id")
        handout_ids = _collect_key(adv.get("handouts"), "handout_id")
        _check_milestone_advancement(adv, milestone_ids, own)
        _check_scenes(adv, npc_ids, scene_asset_ids, own)
        library = raw.get("source_library")
        source_index = (
            _resolution_index(
                _records(library.get("sections")) if isinstance(library, dict) else [],
                _records(library.get("blocks")) if isinstance(library, dict) else [],
            )
            if isinstance(library, dict) else {}
        )
        _check_npcs_and_handouts(adv, handout_asset_ids, own, source_index=source_index)
        _check_nodes(adv, npc_ids, scene_ids, handout_ids, item_ids, plugin_id, own)
        _check_node_source_refs(adv.get("nodes"), raw.get("source_library"), own, adv=adv)
    else:
        _err("plan_field_invalid", "adventure", "required adventure object is missing", own)

    merged: list[dict[str, str]] = list(check_plan(_v1_projection(raw)))
    seen_keys = {(item["code"], item["path"]) for item in merged}
    for item in own:
        key = (item["code"], item["path"])
        if key not in seen_keys:
            merged.append(item)
            seen_keys.add(key)

    if not any(item["severity"] == "blocker" for item in merged):
        _rehearse_graph_v2(raw, merged)
    return merged


__all__ = ["check_plan_v2"]

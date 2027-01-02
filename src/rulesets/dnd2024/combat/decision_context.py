"""D16 structured spatial facts and observation-view projections (C01).

Everything here is a pure, rebuildable derivation (never stored in canonical):

* ``observation_view`` is the D3 observing view for one actor: either derived
  from the engine's real visibility query (``vision.visible_cells`` over walls,
  light and senses) or from an explicitly declared observed actor set.  Hidden
  creatures never enter the filtered combat copy, the target list or any fact.
* ``structured_spatial_facts`` is the default compact context: per-spell facts
  plus the top-K precomputed area origins with **grid-cell coordinates**
  (``area_origin`` is in board cells, never feet), shape/range, enemy/friendly
  hit counts and target lists, concentration/resource conditions and the
  conservative movement path risk from observed hostiles only.
* ``candidate_preview`` returns the compact spell rows without precomputed
  origins; paging helpers expose the full grid and every valid origin on demand.
* Required facts that cannot be derived (missing position, undeclared catalog
  effect) are reported in ``missing``/``remediation`` instead of being dropped.
  A spell declared in the bundle's ``spell_gap`` ledger has no effect by design
  and is reported at row level (``not_automated:<id>``) rather than as a gap.
  The observation view fails closed: when sight geometry is unavailable (grid
  actor without a position, theater combat, empty visibility or a visibility
  error) the model projection only contains the actor itself plus an explicit
  ``observation:<reason>`` gap; the full participant list is only the
  ``authoritative=True`` GM view.  Unlocatable targets are reported through the
  id-free ``observation:unlocatable_targets`` marker so an unseen participant
  is never named in the model projection.

No engine or turn-control import lives here.  Area-origin geometry comes from
``targeting.area_origin_facts`` (a leaf after C01), so the bridge derives its
spellcasting candidates from the same shared geometry without a cycle.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import Any

from src.engine.modules import ruleset_runtime

from .board_terrain import footprint_cells
from .enemy_spellcasting_view import enemy_spellcasting_rows
from .primitives import CombatIntentError, actor_kind, actor_side
from .spatial import SpatialError, position_of
from .spell_area_facts import takes_chosen_targets
from .spellcasting_intent import eligible_spell_targets
from .targeting import area_origin_facts
from .vision import visible_cells

COORDINATE_SYSTEM = "grid_cells"
DEFAULT_TOP_ORIGINS = 3
DEFAULT_PAGE_SIZE = 20
_DEFAULT_REACH_FT = 5


def _combat_read(instance: Any) -> dict[str, Any]:
    return ruleset_runtime.read_state(instance).get("combat") or {}


def _actor_side(actor_id: str, view: Mapping[str, Any]) -> str:
    kind, _ = actor_kind(actor_id)
    side = actor_side(kind)
    if side:
        return side
    return str(view.get("side") or "")


def _safe_actor_view(engine: Any, instance: Any, combat: Mapping[str, Any], actor_id: str) -> dict[str, Any]:
    try:
        view = engine._actor_view(instance, dict(combat), actor_id)
    except Exception:
        return {"actor_id": actor_id}
    return dict(view) if isinstance(view, Mapping) else {"actor_id": actor_id}


def _all_targets(engine: Any, instance: Any, combat: Mapping[str, Any]) -> list[dict[str, Any]]:
    try:
        rows = engine._all_targets(instance, dict(combat))
    except Exception:
        return []
    return [dict(row) for row in rows if isinstance(row, Mapping) and row.get("actor_id")]


def _occupied_cells(combat: Mapping[str, Any], actor_id: str) -> set[tuple[int, int]]:
    try:
        seat = position_of(combat, actor_id)
    except SpatialError:
        return set()
    footprint = seat.get("footprint")
    return set(footprint_cells(
        (int(seat.get("x", 0) or 0), int(seat.get("y", 0) or 0)),
        footprint if isinstance(footprint, Mapping) else None,
    ))


def _is_grid(combat: Mapping[str, Any]) -> bool:
    board = combat.get("board")
    return (
        str(combat.get("position_mode") or "") == "grid"
        and isinstance(board, Mapping)
    )


def _position_ok(combat: Mapping[str, Any], actor_id: str) -> bool:
    try:
        position_of(combat, actor_id)
    except SpatialError:
        return False
    return True


def _observation(
    engine: Any,
    instance: Any,
    actor_id: str,
    *,
    observed_actor_ids: Sequence[str] | None = None,
    authoritative: bool = False,
) -> dict[str, Any]:
    combat = _combat_read(instance)
    all_targets = _all_targets(engine, instance, combat)
    target_ids = [str(row["actor_id"]) for row in all_targets]
    actor_view = _safe_actor_view(engine, instance, combat, actor_id)
    missing: list[str] = []
    grid = _is_grid(combat)
    actor_position_ok = True
    unlocatable: list[str] = []
    if grid:
        if _position_ok(combat, actor_id):
            locatable: set[str] = {actor_id}
        else:
            actor_position_ok = False
            missing.append(f"position:{actor_id}")
            locatable = set()
        for target_id in target_ids:
            if target_id == actor_id:
                continue
            if _position_ok(combat, target_id):
                locatable.add(target_id)
            else:
                unlocatable.append(target_id)
    else:
        locatable = set(target_ids)

    if authoritative:
        # GM authority already knows every participant; naming each missing
        # position is safe here.
        for target_id in sorted(unlocatable):
            missing.append(f"position:{target_id}")
        observed = sorted({actor_id, *target_ids})
        source = "authoritative"
    elif observed_actor_ids is not None:
        declared = {
            actor_id, *(str(item) for item in observed_actor_ids if str(item)),
        }
        for target_id in sorted(unlocatable):
            if target_id in declared:
                missing.append(f"position:{target_id}")
        if any(target_id not in declared for target_id in unlocatable):
            missing.append("observation:unlocatable_targets")
        observed = sorted(declared)
        source = "explicit"
    else:
        # Model-facing observation never names an unlocatable target: an unseen
        # participant's identity must not leak through the gap list (V26).  A
        # single id-free marker reports the gap instead.
        if unlocatable:
            missing.append("observation:unlocatable_targets")
        if not grid:
            # Theater has no sight geometry: fail closed rather than exposing
            # every participant; callers that want a declared public view pass
            # an explicit ``observed_actor_ids`` set.
            missing.append("observation:theater")
            observed = [actor_id]
            source = "fail_closed"
        elif not actor_position_ok:
            missing.append("observation:actor_position")
            observed = [actor_id]
            source = "fail_closed"
        else:
            reason = ""
            try:
                cells = set(visible_cells(combat, actor_view))
            except Exception:
                cells = set()
                reason = "visibility_unavailable"
            if not reason and not cells:
                reason = "visibility_empty"
            if reason:
                missing.append(f"observation:{reason}")
                observed = [actor_id]
                source = "fail_closed"
            else:
                observed_set = {actor_id}
                for target_id in target_ids:
                    if target_id in locatable and _occupied_cells(combat, target_id) & cells:
                        observed_set.add(target_id)
                observed = sorted(observed_set)
                source = "visibility"

    observed_set = set(observed)
    raw_positions = combat.get("spatial_position")
    positions = raw_positions if isinstance(raw_positions, Mapping) else {}
    combat_view = {
        **combat,
        "spatial_position": {
            key: deepcopy(value)
            for key, value in positions.items()
            if str(key) in observed_set
        },
    }
    observed_targets = [
        row for row in all_targets
        if str(row.get("actor_id") or "") in observed_set
        and str(row.get("actor_id") or "") != actor_id
        and (not grid or str(row.get("actor_id") or "") in locatable)
    ]
    return {
        "actor_id": actor_id,
        "actor_side": _actor_side(actor_id, actor_view),
        "actor_view": actor_view,
        "source": source,
        "observed_actor_ids": observed,
        "combat": combat_view,
        "targets": observed_targets,
        "missing": missing,
        "grid": grid,
    }


def observation_view(
    engine: Any,
    instance: Any,
    actor_id: str,
    *,
    observed_actor_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """D3 observing view: only actors this actor can perceive (or declared set)."""

    return _observation(
        engine, instance, actor_id, observed_actor_ids=observed_actor_ids,
    )


def _spell_rows(engine: Any, instance: Any, actor_id: str) -> list[Mapping[str, Any]]:
    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    rows = engine.available_intents(instance, gm_uid) if gm_uid else []
    out: list[Mapping[str, Any]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        if str(row.get("type") or "") != "spellcasting":
            continue
        if str(row.get("actor_id") or "") != actor_id:
            continue
        out.append(row)
    if out or not str(actor_id).startswith("enemy:"):
        return out
    # The action cost may already be spent this turn, which hides the action
    # from ``available_intents``.  Per-day resources, concentration and
    # blockers must still be reported instead of silently disappearing.
    combat = _combat_read(instance)
    actor_view = _safe_actor_view(engine, instance, combat, actor_id)
    if str(actor_view.get("kind") or "") != "enemy":
        return out
    economy = combat.get("economy")
    return [
        dict(row) for row in enemy_spellcasting_rows(
            engine, instance, dict(combat), actor_view,
            dict(economy) if isinstance(economy, Mapping) else {},
            version=0, include_spent=True,
        )
    ]


def _eligible_targets(
    spell: Mapping[str, Any], actor_id: str, side: str,
    targets: Sequence[Mapping[str, Any]],
) -> list[str]:
    return eligible_spell_targets(spell, actor_id, side, targets)


def _effect_of(engine: Any, spell_id: str) -> Mapping[str, Any] | None:
    catalog = getattr(engine, "catalog", None)
    effects = getattr(catalog, "spell_effects", None)
    if not isinstance(effects, Mapping):
        return None
    effect = effects.get(spell_id)
    return effect if isinstance(effect, Mapping) else None


def _unautomated_spell_ids(engine: Any) -> frozenset[str]:
    """Spells the bundle declares as intentionally not automated (``spell_gap``).

    A spell listed there has no ``spell_effects`` row by design (reference-only
    spells); absence of an effect is a catalog gap only when the spell is not
    declared as a design gap.
    """

    bundle = getattr(engine, "bundle", None)
    if bundle is None:
        return frozenset()
    try:
        rows = bundle.list("spell_gap")
    except Exception:
        return frozenset()
    ids: set[str] = set()
    for row in rows or ():
        if not isinstance(row, Mapping):
            continue
        spells = row.get("spells")
        if isinstance(spells, Mapping):
            ids.update(str(key) for key in spells)
        elif isinstance(spells, (list, tuple, set)):
            ids.update(str(key) for key in spells)
    return frozenset(ids)


def _origin_facts(
    observation: Mapping[str, Any], actor_id: str, effect: Mapping[str, Any],
) -> dict[str, Any]:
    if observation["missing"]:
        return {
            "status": "unavailable",
            "reason": ",".join(observation["missing"]),
            "origins": [],
        }
    if not observation["grid"]:
        return {"status": "not_grid", "reason": "theater_position", "origins": []}
    return {
        "status": "ok",
        "reason": "",
        "origins": area_origin_facts(
            observation["combat"], actor_id, effect,
            observation["targets"], observation["actor_side"],
        ),
    }


def _spell_entries(
    engine: Any, instance: Any, actor_id: str, observation: Mapping[str, Any],
    *, include_origins: bool, top_k: int,
) -> tuple[list[dict[str, Any]], list[str]]:
    missing: list[str] = list(observation["missing"])
    unautomated = _unautomated_spell_ids(engine)
    entries: list[dict[str, Any]] = []
    for row in _spell_rows(engine, instance, actor_id):
        action_id = str(row.get("action_id") or "")
        for spell in row.get("spells") or []:
            if not isinstance(spell, Mapping):
                continue
            spell_ref = str(spell.get("spell_ref") or "")
            spell_id = str(spell.get("spell_id") or spell_ref.removeprefix("spell:"))
            if not spell_ref:
                continue
            effect = _effect_of(engine, spell_id)
            available = bool(spell.get("available"))
            origin_reason = ""
            if effect is None:
                if spell_id in unautomated:
                    # Declared design gap (``spell_gap``): reference-only spell,
                    # recorded at row level instead of flagging the whole
                    # participant as incomplete.
                    origin_reason = f"not_automated:{spell_id}"
                else:
                    # Undeclared catalog gap: required context even when the
                    # projector already marked the spell unavailable.
                    origin_reason = f"missing_spell_effect:{spell_id}"
                    gap = f"spell_effect:{spell_id}"
                    if gap not in missing:
                        missing.append(gap)
            mode = str(spell.get("mode") or "")
            entry: dict[str, Any] = {
                "action_id": action_id,
                "spell_ref": spell_ref,
                "spell_id": spell_id,
                "name": str(spell.get("name") or spell_id),
                "level": spell.get("level"),
                "slot_level": spell.get("slot_level"),
                "available": available,
                "blocked_reason": str(spell.get("blocked_reason") or ""),
                "mode": mode,
                "shape": spell.get("shape"),
                "range_ft": spell.get("range"),
                "size_ft": spell.get("size_ft"),
                "width_ft": spell.get("width_ft"),
                "length_ft": spell.get("length_ft"),
                "origin_mode": spell.get("origin_mode"),
                "target_side": spell.get("target_side"),
                "target_count": spell.get("target_count"),
                "repeat_targets": bool(spell.get("repeat_targets")),
                "usage": deepcopy(spell.get("usage")),
                "remaining": spell.get("remaining"),
                "concentration": (
                    bool(effect.get("concentration")) if effect is not None else None
                ),
            }
            if effect is None:
                if include_origins:
                    entry["origins_status"] = "unavailable"
                    entry["origins_unavailable_reason"] = origin_reason
                entry["targets"] = _eligible_targets(
                    spell, actor_id, observation["actor_side"], observation["targets"],
                )
            elif mode == "area" and not takes_chosen_targets(effect):
                if include_origins:
                    facts = _origin_facts(observation, actor_id, effect)
                    entry["origins_status"] = facts["status"]
                    if facts["status"] == "ok":
                        origins = facts["origins"]
                        entry["top_origins"] = deepcopy(origins[:top_k])
                        entry["total_valid_origin_count"] = len(origins)
                        entry["best_zero_friendly_fire_origin"] = next(
                            (deepcopy(row) for row in origins if int(row["friendly_hits"]) == 0),
                            None,
                        )
                        entry["origins_page"] = {
                            "top_k": top_k,
                            "returned": min(top_k, len(origins)),
                            "total": len(origins),
                            "has_more": len(origins) > top_k,
                            "page_size": DEFAULT_PAGE_SIZE,
                        }
                    else:
                        entry["top_origins"] = []
                        entry["origins_unavailable_reason"] = facts["reason"]
            else:
                entry["targets"] = _eligible_targets(
                    spell, actor_id, observation["actor_side"], observation["targets"],
                )
            entries.append(entry)
    entries.sort(key=lambda row: (str(row["spell_ref"]), str(row["action_id"])))
    return entries, missing


def _threat_reach_ft(view: Mapping[str, Any]) -> int:
    reaches: list[int] = []
    for attack in view.get("attacks") or []:
        if not isinstance(attack, Mapping):
            continue
        for key in ("reach_ft", "reach", "range"):
            value = attack.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
                reaches.append(int(value))
                break
    return max(reaches) if reaches else _DEFAULT_REACH_FT


def _path_risk(
    engine: Any, instance: Any, observation: Mapping[str, Any], actor_id: str,
) -> dict[str, Any]:
    combat = observation["combat"]
    cell_size = int((combat.get("board") or {}).get("cell_size") or 5)
    if cell_size <= 0:
        cell_size = 5
    threat_sources: dict[str, int] = {}
    threatened: set[str] = set()
    board = combat.get("board") if isinstance(combat.get("board"), Mapping) else {}
    width = int(board.get("width") or 0)
    height = int(board.get("height") or 0)
    for target in observation["targets"]:
        target_id = str(target.get("actor_id") or "")
        if not target_id or target_id == actor_id:
            continue
        if str(target.get("side") or "") == observation["actor_side"]:
            continue
        if bool(target.get("is_dead")) or int(target.get("hp") or 0) <= 0:
            continue
        view = _safe_actor_view(engine, instance, combat, target_id)
        reach_ft = _threat_reach_ft(view)
        threat_sources[target_id] = reach_ft
        cells = _occupied_cells(combat, target_id)
        if not cells:
            continue
        reach_cells = max(1, math.ceil(reach_ft / cell_size))
        for cx, cy in cells:
            for dx in range(-reach_cells, reach_cells + 1):
                for dy in range(-reach_cells, reach_cells + 1):
                    nx, ny = cx + dx, cy + dy
                    if width > 0 and not 0 <= nx < width:
                        continue
                    if height > 0 and not 0 <= ny < height:
                        continue
                    threatened.add(f"{nx},{ny}")
    return {
        "source": "observed_targets",
        "threat_sources": dict(sorted(threat_sources.items())),
        "threatened_cells": sorted(threatened),
    }


def _economy(combat: Mapping[str, Any]) -> dict[str, Any]:
    economy = combat.get("economy") or {}
    return {
        key: economy.get(key)
        for key in ("action", "bonus_action", "reaction", "movement")
        if key in economy
    }


def _resources(actor_view: Mapping[str, Any]) -> dict[str, Any]:
    slots = actor_view.get("slots")
    return {
        "slots": deepcopy(slots) if isinstance(slots, Mapping) else {},
        "spell_save_dc": actor_view.get("spell_save_dc"),
        "spell_attack_bonus": actor_view.get("spell_attack_bonus"),
    }


def structured_spatial_facts(
    engine: Any,
    instance: Any,
    actor_id: str,
    *,
    observed_actor_ids: Sequence[str] | None = None,
    top_k: int = DEFAULT_TOP_ORIGINS,
    authoritative: bool = False,
) -> dict[str, Any]:
    """Compact D16 spatial facts derived from the actor's observation view."""

    observation = _observation(
        engine, instance, actor_id,
        observed_actor_ids=observed_actor_ids, authoritative=authoritative,
    )
    entries, missing = _spell_entries(
        engine, instance, actor_id, observation,
        include_origins=True, top_k=max(1, int(top_k)),
    )
    combat = observation["combat"]
    board = combat.get("board") if isinstance(combat.get("board"), Mapping) else {}
    remediation = ["refill", "escalate", "human"] if missing else []
    return {
        "status": "incomplete" if missing else "complete",
        "actor": actor_id,
        "coordinate_system": COORDINATE_SYSTEM,
        "cell_size_ft": int(board.get("cell_size") or 5),
        "observation": {
            "source": observation["source"],
            "observed_actor_ids": list(observation["observed_actor_ids"]),
        },
        "economy": _economy(combat),
        "concentration": deepcopy(observation["actor_view"].get("concentration")),
        "resources": _resources(observation["actor_view"]),
        "path_risk": _path_risk(engine, instance, observation, actor_id),
        "spells": entries,
        "missing": missing,
        "remediation": remediation,
    }


def candidate_preview(
    engine: Any,
    instance: Any,
    actor_id: str,
    *,
    observed_actor_ids: Sequence[str] | None = None,
    authoritative: bool = False,
) -> dict[str, Any]:
    """Compact spell preview rows; precomputed origins stay out of this view."""

    observation = _observation(
        engine, instance, actor_id,
        observed_actor_ids=observed_actor_ids, authoritative=authoritative,
    )
    entries, _missing = _spell_entries(
        engine, instance, actor_id, observation,
        include_origins=False, top_k=0,
    )
    preview_rows: list[dict[str, Any]] = []
    for entry in entries:
        row = {
            key: deepcopy(entry[key])
            for key in (
                "action_id", "spell_ref", "name", "level", "slot_level",
                "available", "blocked_reason", "mode", "shape", "range_ft",
                "size_ft", "width_ft", "length_ft", "origin_mode", "target_side",
                "target_count", "concentration", "usage", "remaining",
            )
            if key in entry
        }
        if "targets" in entry:
            row["targets"] = list(entry["targets"])
        preview_rows.append(row)
    return {
        "actor": actor_id,
        "coordinate_system": COORDINATE_SYSTEM,
        "observation_source": observation["source"],
        "spells": preview_rows,
    }


def paged_grid(
    engine: Any,
    instance: Any,
    actor_id: str,
    *,
    page: int = 0,
    page_size: int = DEFAULT_PAGE_SIZE,
    observed_actor_ids: Sequence[str] | None = None,
    authoritative: bool = False,
) -> dict[str, Any]:
    """Full board/actor grid, paged, derived from the observation view."""

    observation = _observation(
        engine, instance, actor_id,
        observed_actor_ids=observed_actor_ids, authoritative=authoritative,
    )
    combat = _combat_read(instance)
    raw_board = combat.get("board")
    board: Mapping[str, Any] = raw_board if isinstance(raw_board, Mapping) else {}
    size = max(1, int(page_size))
    current = max(0, int(page))
    items: list[dict[str, Any]] = []
    for observed_id in observation["observed_actor_ids"]:
        try:
            seat = position_of(observation["combat"], observed_id)
        except SpatialError:
            continue
        footprint = seat.get("footprint")
        items.append({
            "actor_id": observed_id,
            "x": int(seat.get("x", 0) or 0),
            "y": int(seat.get("y", 0) or 0),
            "footprint": deepcopy(footprint) if isinstance(footprint, Mapping) else {"w": 1, "h": 1},
        })
    items.sort(key=lambda row: str(row["actor_id"]))
    total = len(items)
    start = current * size
    chunk = items[start:start + size]
    total_pages = max(1, math.ceil(total / size)) if total else 0
    return {
        "coordinate_system": COORDINATE_SYSTEM,
        "board": {
            "width": int(board.get("width") or 0),
            "height": int(board.get("height") or 0),
        },
        "cell_size_ft": int(board.get("cell_size") or 5),
        "walls": deepcopy(board.get("walls") or []),
        "items": chunk,
        "page": current,
        "page_size": size,
        "total": total,
        "total_pages": total_pages,
        "has_more": start + len(chunk) < total,
    }


def paged_origins(
    engine: Any,
    instance: Any,
    actor_id: str,
    *,
    spell_ref: str | None = None,
    page: int = 0,
    page_size: int = DEFAULT_PAGE_SIZE,
    observed_actor_ids: Sequence[str] | None = None,
    authoritative: bool = False,
) -> dict[str, Any]:
    """Every valid area origin for the actor, paged on demand."""

    observation = _observation(
        engine, instance, actor_id,
        observed_actor_ids=observed_actor_ids, authoritative=authoritative,
    )
    items: list[dict[str, Any]] = []
    for row in _spell_rows(engine, instance, actor_id):
        for spell in row.get("spells") or []:
            if not isinstance(spell, Mapping):
                continue
            ref = str(spell.get("spell_ref") or "")
            if not ref or (spell_ref is not None and ref != spell_ref):
                continue
            if not spell.get("available") or spell.get("blocked_reason"):
                continue
            mode = str(spell.get("mode") or "")
            if mode != "area":
                continue
            effect = _effect_of(engine, str(spell.get("spell_id") or ref.removeprefix("spell:")))
            if effect is None or takes_chosen_targets(effect):
                continue
            facts = _origin_facts(observation, actor_id, effect)
            if facts["status"] != "ok":
                continue
            for origin in facts["origins"]:
                items.append({
                    "spell_ref": ref,
                    "spell_id": str(spell.get("spell_id") or ref.removeprefix("spell:")),
                    **deepcopy(origin),
                })
    items.sort(key=lambda row: (
        str(row["spell_ref"]),
        -int(row["enemy_hits"]),
        int(row["friendly_hits"]),
        float(row["area_origin"]["x"]),
        float(row["area_origin"]["y"]),
        float(row.get("direction_deg", 0.0)),
    ))
    size = max(1, int(page_size))
    current = max(0, int(page))
    total = len(items)
    start = current * size
    chunk = items[start:start + size]
    total_pages = max(1, math.ceil(total / size)) if total else 0
    return {
        "coordinate_system": COORDINATE_SYSTEM,
        "spell_ref": spell_ref,
        "items": chunk,
        "page": current,
        "page_size": size,
        "total": total,
        "total_pages": total_pages,
        "has_more": start + len(chunk) < total,
    }


def decision_context_bundle(
    engine: Any,
    instance: Any,
    decision_ref: str,
    viewer_ref: str,
    *,
    authoritative: bool = False,
    page: int = 0,
    page_size: int = DEFAULT_PAGE_SIZE,
    observed_actor_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Knowledge-limited context bundle for one decision/viewer (D3/D16)."""

    combat = _combat_read(instance)
    try:
        actor_id = str(engine._current_actor(combat))
    except (CombatIntentError, Exception):
        actor_id = ""
    if not actor_id:
        return {
            "decision_ref": decision_ref,
            "viewer_ref": viewer_ref,
            "authoritative": bool(authoritative),
            "actor": "",
            "status": "incomplete",
            "missing": ["current_actor"],
            "remediation": ["refill", "escalate", "human"],
            "coordinate_system": COORDINATE_SYSTEM,
        }
    scope_ids = None if authoritative else observed_actor_ids
    facts = structured_spatial_facts(
        engine, instance, actor_id,
        observed_actor_ids=scope_ids, authoritative=authoritative,
    )
    return {
        "decision_ref": decision_ref,
        "viewer_ref": viewer_ref,
        "authoritative": bool(authoritative),
        "actor": actor_id,
        "status": facts["status"],
        "missing": list(facts["missing"]),
        "remediation": list(facts["remediation"]),
        "coordinate_system": COORDINATE_SYSTEM,
        "cell_size_ft": facts["cell_size_ft"],
        "observation": facts["observation"],
        "candidate_preview": candidate_preview(
            engine, instance, actor_id,
            observed_actor_ids=scope_ids, authoritative=authoritative,
        ),
        "spatial_facts": facts,
        "grid_page": paged_grid(
            engine, instance, actor_id,
            page=page, page_size=page_size,
            observed_actor_ids=scope_ids, authoritative=authoritative,
        ),
        "origins_page": paged_origins(
            engine, instance, actor_id,
            page=page, page_size=page_size,
            observed_actor_ids=scope_ids, authoritative=authoritative,
        ),
    }

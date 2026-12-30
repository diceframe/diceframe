"""Validation for the optional, server-only investigation data of a v2 adventure.

The graph returned for ordinary projections never contains the catalogue or puzzle keys.
"""
from __future__ import annotations

import re
from typing import Any

from src.adventures.investigation_validator import validate_investigation_package

_ID = re.compile(r"[A-Za-z0-9_.-]{1,128}")


def _identifier(value: object) -> None:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError("invalid investigation identifier")


def _strings(row: dict, keys: tuple[str, ...]) -> None:
    for key in keys:
        if key in row and (not isinstance(row[key], str) or len(row[key]) > 8192):
            raise ValueError(f"invalid {key}")


def _items(value: Any, limit: int) -> list[dict]:
    if not isinstance(value, list) or len(value) > limit or not all(isinstance(x, dict) for x in value):
        raise ValueError("invalid investigation collection")
    return value


def validate_block(block: Any) -> None:
    if not isinstance(block, dict) or set(block) - {"catalog", "puzzles", "agendas", "required_hypotheses"}:
        raise ValueError("unexpected investigation fields")
    catalog = block.get("catalog", {})
    if not isinstance(catalog, dict) or len(catalog) > 256:
        raise ValueError("invalid catalog")
    keys = set()
    for iid, item in catalog.items():
        _identifier(iid)
        if not isinstance(item, dict) or item.get("item_id", iid) != iid:
            raise ValueError("inconsistent item id")
        _strings(item, ("title", "source_location"))
        if "title" in item and not str(item["title"]).strip():
            raise ValueError("invalid title")
        if item.get("visibility", "recipient_only") not in ("recipient_only", "public"):
            raise ValueError("invalid visibility")
        facets = item.get("facets")
        if not isinstance(facets, dict) or not facets:
            raise ValueError("missing facets")
        for fid, facet in facets.items():
            _identifier(fid)
            if not isinstance(facet, dict) or facet.get("facet_id", fid) != fid:
                raise ValueError("inconsistent facet id")
            keys.add((iid, fid))
            if len(keys) > 512:
                raise ValueError("too many facets")
            _strings(facet, ("label", "text", "required_action_tag", "required_skill", "required_difficulty"))
            if facet.get("required_difficulty", "regular") not in ("regular", "hard", "extreme"):
                raise ValueError("invalid investigation difficulty")
            if facet.get("requires_check") and not facet.get("required_skill"):
                raise ValueError("missing required skill id")
            for field in ("requires_check", "requires_action", "optional", "sensitive"):
                if field in facet and type(facet[field]) is not bool:
                    raise ValueError(f"invalid {field}")
            for field in ("version", "required_verdict_rank", "blocked_after_minute"):
                if field in facet and (type(facet[field]) is not int or facet[field] < 0):
                    raise ValueError(f"invalid {field}")
            for field in ("prerequisite_facets", "supports_hypotheses"):
                values = facet.get(field, [])
                if not isinstance(values, list) or not all(isinstance(x, str) for x in values):
                    raise ValueError(f"invalid {field}")
    goals = block.get("required_hypotheses", [])
    if not isinstance(goals, list) or not all(isinstance(x, str) for x in goals):
        raise ValueError("invalid required hypotheses")
    result = validate_investigation_package({"investigation": block})
    if not result["ok"]:
        raise ValueError(result["errors"][0]["code"])
    ids = set()
    for spec in _items(block.get("puzzles", []), 64):
        pid = spec.get("puzzle_id")
        _identifier(pid)
        if pid in ids:
            raise ValueError("duplicate puzzle id")
        ids.add(pid)
        _strings(spec, ("title", "prompt"))
        if not spec.get("title") or not str(spec.get("title")).strip() or not isinstance(spec.get("options", []), list):
            raise ValueError("invalid puzzle")
        kind, solution = spec.get("kind"), spec.get("solution")
        if not (
            (kind == "code_lock" and type(solution) in (str, int) and str(solution).strip())
            or (kind in ("ordering", "clue_synthesis") and isinstance(solution, list)
                and solution and all(isinstance(x, str) and x.strip() for x in solution))
            or (kind == "matching" and isinstance(solution, dict) and solution)
        ):
            raise ValueError("invalid puzzle solution")
        if kind == "clue_synthesis" and not set(solution).issubset(catalog):
            raise ValueError("unknown synthesis item")
        reward = spec.get("reward", {})
        if not isinstance(reward, dict) or type(spec.get("max_attempts", 3)) is not int:
            raise ValueError("invalid puzzle parameters")
        if {"grant_item_id", "grant_facet_id"} & reward.keys():
            r_item_id = reward.get("grant_item_id")
            r_facet_id = reward.get("grant_facet_id")
            if (r_item_id, r_facet_id) not in keys:
                raise ValueError("unknown reward facet")
            r_facet = catalog[r_item_id]["facets"][r_facet_id]
            if r_facet.get("requires_check") or (
                r_facet.get("requires_action") and str(r_facet.get("required_action_tag") or "").strip()
            ):
                raise ValueError("puzzle reward facet cannot require check or action tag")
    seen_agenda_ids: set[str] = set()
    npc_windows: dict[str, list[tuple[str, int, int]]] = {}
    for row in _items(block.get("agendas", []), 128):
        allowed = ("npc_id", "location", "action_label", "agenda_id", "trace_on_complete",
                   "trace_on_disrupt", "fallback_route")
        _strings(row, allowed)
        if (set(row) - set(allowed) - {"start_minute", "end_minute"}
                or not all(isinstance(row.get(k), str) and row.get(k).strip() for k in allowed[:3])
                or any(type(row.get(k)) is not int for k in ("start_minute", "end_minute"))
                or not 0 <= row["start_minute"] <= row["end_minute"]):
            raise ValueError("invalid NPC agenda")
        agenda_id = str(row.get("agenda_id") or "").strip()
        if agenda_id:
            if agenda_id in seen_agenda_ids:
                raise ValueError("duplicate agenda id")
            seen_agenda_ids.add(agenda_id)
        npc_id = row["npc_id"].strip()
        location = row["location"].strip()
        s_min, e_min = row["start_minute"], row["end_minute"]
        for ex_loc, ex_s, ex_e in npc_windows.get(npc_id, ()):
            if ex_loc != location and not (e_min < ex_s or s_min > ex_e):
                raise ValueError("conflicting NPC agenda")
        npc_windows.setdefault(npc_id, []).append((location, s_min, e_min))

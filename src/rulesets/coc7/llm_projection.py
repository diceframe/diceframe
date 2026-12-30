"""Bounded, viewer-scoped projections of Advanced CoC 7e state.

Keeps ``coc7/runtime.py`` concise while giving both ``gameplay_view`` and
``build_llm_view`` authoritative, bounded, sanitized views of sanity, combat,
chase, mythos, and contacts state.
"""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

_MAX_STUDIED_KEYS = 20
_MAX_KNOWN_SPELLS = 30
_MAX_CASTS = 10
_MAX_CONTACTS = 20
_MAX_LLM_LOG = 5
_MAX_LLM_CONTACTS = 10
_MAX_LLM_CASTS = 5
_MAX_LLM_TRAITS = 10

_CONTACT_FIELDS = (
    "contact_request_id",
    "actor_uid",
    "contact_name",
    "domain",
    "tier",
    "required_difficulty",
    "in_occupation_domain",
    "check_succeeded",
    "favor_granted",
    "cost_note",
    "branch_epoch",
    "resolution_id",
    "at",
)


def project_mythos_for_viewer(
    coc_state: Mapping[str, Any],
    viewer_id: str = "",
    *,
    viewer_is_gm: bool = False,
) -> dict[str, Any]:
    """Viewer-scoped bounded projection of mythos studies, spells, and casts."""
    raw = coc_state.get("mythos")
    mythos = raw if isinstance(raw, Mapping) else {}

    studied_out: dict[str, list[str]] = {}
    raw_studied = mythos.get("studied")
    if isinstance(raw_studied, Mapping):
        for uid, entries in raw_studied.items():
            if not viewer_is_gm and uid != viewer_id:
                continue
            if isinstance(entries, Mapping):
                studied_out[str(uid)] = [str(k) for k in list(entries.keys())[-_MAX_STUDIED_KEYS:]]
            elif isinstance(entries, list):
                studied_out[str(uid)] = [str(k) for k in entries[-_MAX_STUDIED_KEYS:]]

    spells_out: dict[str, list[str]] = {}
    raw_spells = mythos.get("known_spells")
    if isinstance(raw_spells, Mapping):
        for uid, spells in raw_spells.items():
            if not viewer_is_gm and uid != viewer_id:
                continue
            if isinstance(spells, (list, tuple)):
                spells_out[str(uid)] = [str(s) for s in spells[-_MAX_KNOWN_SPELLS:]]

    casts_out: list[dict[str, Any]] = []
    raw_casts = mythos.get("casts")
    if isinstance(raw_casts, list):
        for entry in raw_casts:
            if not isinstance(entry, Mapping):
                continue
            if not viewer_is_gm and entry.get("actor_uid") != viewer_id:
                continue
            row: dict[str, Any] = {
                "cast_id": str(entry.get("cast_id") or ""),
                "actor_uid": str(entry.get("actor_uid") or ""),
                "spell_id": str(entry.get("spell_id") or ""),
                "mp_spent": int(entry.get("mp_spent", 0) or 0),
                "hp_burned": int(entry.get("hp_burned", 0) or 0),
                "at": str(entry.get("at") or ""),
            }
            san_ev = entry.get("san_event")
            if isinstance(san_ev, Mapping):
                row["effective_san_loss"] = int(san_ev.get("effective_loss", 0) or 0)
            casts_out.append(row)

    return {
        "studied": studied_out,
        "known_spells": spells_out,
        "casts": casts_out[-_MAX_CASTS:],
    }


def project_contacts_for_viewer(
    coc_state: Mapping[str, Any],
    viewer_id: str = "",
    *,
    viewer_is_gm: bool = False,
) -> list[dict[str, Any]]:
    """Viewer-scoped bounded projection of recorded contact outcomes."""
    raw = coc_state.get("contacts")
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, Mapping):
            continue
        if not viewer_is_gm and entry.get("actor_uid") != viewer_id:
            continue
        out.append({field: deepcopy(entry[field]) for field in _CONTACT_FIELDS if field in entry})
    return out[-_MAX_CONTACTS:]


def _summarize_sanity_for_llm(
    sanity_view: Mapping[str, Any],
) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for uid, entry in sanity_view.items():
        if not isinstance(entry, Mapping):
            continue
        bout = entry.get("bout")
        row: dict[str, Any] = {
            "sanity": entry.get("sanity"),
            "max_sanity": entry.get("max_sanity"),
            "madness_state": str(entry.get("madness_state") or "sane"),
            "permanent_insanity": bool(entry.get("permanent_insanity", False)),
            "daily_loss": int(entry.get("daily_loss", 0) or 0),
            "day_start_san": int(entry.get("day_start_san", 0) or 0),
            "indefinite_threshold": int(entry.get("indefinite_threshold", 0) or 0),
            "deceased": bool(entry.get("deceased", False)),
        }
        if isinstance(bout, Mapping) and bout.get("active"):
            row["bout"] = {
                "active": True,
                "kind": str(bout.get("kind") or ""),
                "mode": str(bout.get("mode") or ""),
                "remaining_rounds": int(bout.get("remaining_rounds", 0) or 0),
                "symptom": str(bout.get("symptom") or ""),
            }
        phobias = entry.get("phobias") or []
        if phobias:
            row["phobias"] = [str(p) for p in list(phobias)[:_MAX_LLM_TRAITS]]
        manias = entry.get("manias") or []
        if manias:
            row["manias"] = [str(m) for m in list(manias)[:_MAX_LLM_TRAITS]]
        summary[str(uid)] = row
    return summary


def _summarize_combat_for_llm(combat: Any) -> dict[str, Any] | None:
    if not isinstance(combat, Mapping) or not combat.get("active"):
        return None
    participants: dict[str, dict[str, Any]] = {}
    raw_parts = combat.get("participants")
    if isinstance(raw_parts, Mapping):
        for cid, p in raw_parts.items():
            if not isinstance(p, Mapping):
                continue
            participants[str(cid)] = {
                "actor_id": str(p.get("actor_id") or cid),
                "name": str(p.get("name") or cid),
                "side": str(p.get("side") or "enemy"),
                "hp": p.get("hp"),
                "max_hp": p.get("max_hp"),
                "major_wound": bool(p.get("major_wound", False)),
                "unconscious": bool(p.get("unconscious", False)),
                "dying": bool(p.get("dying", False)),
                "dead": bool(p.get("dead", False)),
                "jammed": bool(p.get("jammed", False)),
            }
    raw_log = combat.get("log")
    return {
        "active": True,
        "round": int(combat.get("round", 1) or 1),
        "current_actor_id": str(combat.get("current_actor_id") or ""),
        "pending_defense": deepcopy(combat.get("pending_defense")) if isinstance(combat.get("pending_defense"), Mapping) else None,
        "participants": participants,
        "recent_log": deepcopy(raw_log[-_MAX_LLM_LOG:]) if isinstance(raw_log, list) else [],
    }


def _summarize_chase_for_llm(chase: Any) -> dict[str, Any] | None:
    if not isinstance(chase, Mapping) or not chase.get("active"):
        return None
    participants: dict[str, dict[str, Any]] = {}
    raw_parts = chase.get("participants")
    if isinstance(raw_parts, Mapping):
        for pid, p in raw_parts.items():
            if not isinstance(p, Mapping):
                continue
            participants[str(pid)] = {
                "actor_id": str(p.get("actor_id") or pid),
                "name": str(p.get("name") or pid),
                "role": str(p.get("role") or ""),
                "position": int(p.get("position", 0) or 0),
                "status": str(p.get("status") or "active"),
            }
    raw_log = chase.get("log")
    return {
        "active": True,
        "mode": str(chase.get("mode") or "on_foot"),
        "round": int(chase.get("round", 1) or 1),
        "current_actor_id": str(chase.get("current_actor_id") or ""),
        "participants": participants,
        "recent_log": deepcopy(raw_log[-_MAX_LLM_LOG:]) if isinstance(raw_log, list) else [],
    }


def build_coc7_llm_authority(
    *,
    runtime_id: str,
    branch_epoch: int,
    sanity_view: Mapping[str, Any],
    combat: Any,
    chase: Any,
    mythos_view: Mapping[str, Any],
    contacts_view: list[dict[str, Any]],
) -> dict[str, Any]:
    """Assemble bounded authoritative CoC 7e context for the GM LLM."""
    authority: dict[str, Any] = {
        "runtime_id": runtime_id,
        "branch_epoch": branch_epoch,
        "sanity": _summarize_sanity_for_llm(sanity_view),
        "combat": _summarize_combat_for_llm(combat),
        "chase": _summarize_chase_for_llm(chase),
        "policy": "Narrate resolved events only; never invent or mutate mechanics.",
    }
    studied = mythos_view.get("studied") or {}
    known_spells = mythos_view.get("known_spells") or {}
    casts = list(mythos_view.get("casts") or [])[-_MAX_LLM_CASTS:]
    if studied or known_spells or casts:
        authority["mythos"] = {
            "studied": deepcopy(dict(studied)),
            "known_spells": deepcopy(dict(known_spells)),
            "recent_casts": deepcopy(casts),
        }
    if contacts_view:
        authority["contacts"] = deepcopy(contacts_view[-_MAX_LLM_CONTACTS:])
    return authority


def project_coc7_combat_roster(coc_state: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return active non-player combatants for generic tactical-scene token generation."""
    combat = coc_state.get("combat")
    if not isinstance(combat, Mapping) or not combat.get("active"):
        return []
    raw_parts = combat.get("participants")
    if not isinstance(raw_parts, Mapping):
        return []
    roster: list[dict[str, Any]] = []
    for cid, p in raw_parts.items():
        if not isinstance(p, Mapping):
            continue
        if p.get("side") == "player" or p.get("dead"):
            continue
        raw_hp = p.get("hp")
        if isinstance(raw_hp, int) and not isinstance(raw_hp, bool) and raw_hp <= 0:
            continue
        actor_id = str(p.get("actor_id") or cid)
        roster.append({
            "id": actor_id,
            "name": str(p.get("name") or actor_id),
            "hp": raw_hp,
            "side": str(p.get("side") or "enemy"),
        })
    return roster

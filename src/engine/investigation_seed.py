"""Prepare the private part of a resolved adventure before publishing a new run."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from src.engine.modules import investigation, npc_schedules, puzzles


def prepare_investigation(instance: Any, block: dict) -> dict:
    candidate = SimpleNamespace(modules={})
    if block.get("catalog"):
        investigation.require_writable(instance)
        investigation.register_catalog(candidate, block["catalog"])
    if block.get("required_hypotheses"):
        investigation.require_writable(instance)
        slot = candidate.modules.setdefault(investigation.MODULE_NAME, investigation.fresh())
        slot["required_hypotheses"] = [
            str(h).strip() for h in block["required_hypotheses"] if str(h).strip()
        ]
    for spec in block.get("puzzles", []):
        puzzles.require_writable(instance)
        puzzles.register_puzzle(candidate, spec)
    for agenda in block.get("agendas", []):
        npc_schedules.require_writable(instance)
        if agenda.get("agenda_id") in candidate.modules.get(npc_schedules.MODULE_NAME, {}).get("agendas", {}):
            raise ValueError("duplicate agenda id")
        if not npc_schedules.register_agenda(candidate, **agenda)["ok"]:
            raise ValueError("conflicting NPC agenda")
    # These are initial conditions, not the first turn's reversible edits.
    for slot in candidate.modules.values():
        slot["_before_round"] = None
    return candidate.modules

"""Policy constants and narration receipts for planner ``state_mutations``.

Settlement lives in :mod:`src.commands.state_mutation_settlement`: the
commands layer can reach the generic item identity/ownership helpers and the
ruleset hooks, while the engine layer must stay free of commands imports.
This module keeps the shared limits/kinds consumed by the planner and the
prompt receipt renderer that narration prompt injection reads.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.engine import module_hooks

MAX_STATE_MUTATIONS = 8
MAX_MUTATION_QTY = 20
MAX_RESOURCE_DELTA = 200
PLAYER_MUTATION_KINDS = (
    "inventory_consume", "inventory_add", "inventory_damage",
    "inventory_repair", "resource_delta",
)
WORLD_MUTATION_KINDS = ("scene_change", "quest_update", "npc_upsert", "memory_note")
MUTATION_KINDS = (*PLAYER_MUTATION_KINDS, *WORLD_MUTATION_KINDS)


def collect_planned_memory_notes(instance: Any) -> list[str]:
    """Return deduplicated memory_note entries settled in the planner phase for this round."""
    receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    if not isinstance(receipts, list):
        return []
    notes: list[str] = []
    seen: set[str] = set()
    for r in receipts:
        if not isinstance(r, Mapping):
            continue
        if r.get("kind") == "memory_note" and r.get("status") == "applied":
            content = str(r.get("memory_content") or "").strip()
            if content and content not in seen:
                seen.add(content)
                notes.append(content)
    return notes


def _handle_suffix(r: Mapping[str, Any]) -> str:
    instance_id = str(r.get("item_instance_id") or "")
    if not instance_id:
        return ""
    slot = str(r.get("slot") or "")
    return f" [{instance_id}, {slot}]" if slot else f" [{instance_id}]"


def _candidate_text(candidates: Any) -> str:
    if not isinstance(candidates, list):
        return ""
    parts: list[str] = []
    for entry in candidates[:10]:
        if not isinstance(entry, Mapping):
            continue
        name = str(entry.get("name") or "")
        instance_id = str(entry.get("item_instance_id") or "")
        slot = str(entry.get("slot") or "")
        label = f"{instance_id} {name}" if instance_id else name
        if slot:
            label += f"@{slot}"
        parts.append(f"{label}({entry.get('qty', 1)})")
    return "; candidates: " + ", ".join(parts) if parts else ""


def format_state_mutations_block(instance: Any) -> str:
    """Format server-settled state mutation receipts for the GM narration prompt."""
    receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    if not isinstance(receipts, list) or not receipts:
        return ""

    lines = [
        "[SERVER-SETTLED STATE MUTATIONS (AUTHORITATIVE)]",
        "The server has already validated and applied or rejected the following state changes for this round.",
        "Honor every line faithfully. Do NOT emit duplicate USE:/LOOT:/HP:/SCENE:/QUEST:/NPC:/MEMORY: protocol tags for items or world updates already marked APPLIED below.",
    ]
    for r in receipts:
        if not isinstance(r, Mapping):
            continue
        actor = str(r.get("character_name") or r.get("player") or "")
        kind = str(r.get("kind") or "")
        status = str(r.get("status") or "")
        if status == "applied":
            if kind == "inventory_consume":
                lines.append(
                    f"- APPLIED: {actor} consumed {r.get('quantity', 1)}x {r.get('item')}{_handle_suffix(r)} (remaining: {r.get('remaining', 0)})."
                )
            elif kind == "inventory_add":
                broken = " [broken]" if r.get("broken") is True else ""
                lines.append(
                    f"- APPLIED: {actor} gained {r.get('quantity', 1)}x {r.get('item')}{_handle_suffix(r)}{broken} (now holds: {r.get('remaining', 1)})."
                )
            elif kind == "inventory_damage":
                note = str(r.get("reason") or "")
                detail = f" ({note})" if note else ""
                lines.append(
                    f"- APPLIED: {actor} broke {r.get('item')}{_handle_suffix(r)}{detail}; it cannot be equipped until repaired."
                )
            elif kind == "inventory_repair":
                lines.append(
                    f"- APPLIED: {actor} repaired {r.get('item')}{_handle_suffix(r)}; it can be equipped again."
                )
            elif kind == "resource_delta":
                lines.append(
                    f"- APPLIED: {actor} {r.get('resource')} changed {r.get('before')} -> {r.get('after')}."
                )
            elif kind == "scene_change":
                lines.append(f"- APPLIED: Current scene changed to '{r.get('scene')}'.")
            elif kind == "quest_update":
                lines.append(
                    f"- APPLIED: Quest '{r.get('quest_name')}' updated to status={r.get('quest_status')}."
                )
            elif kind == "npc_upsert":
                lines.append(
                    f"- APPLIED: NPC '{r.get('npc_name')}' registered/updated (relation={r.get('npc_relation')})."
                )
            elif kind == "memory_note":
                lines.append(f"- APPLIED: Long-term memory queued: '{r.get('memory_content')}'.")
        elif status == "rejected":
            code = str(r.get("code") or "REJECTED")
            subject = str(r.get("item") or r.get("resource") or r.get("npc_name") or "")
            extra = f" (available: {r.get('available')})" if "available" in r else ""
            candidates = _candidate_text(r.get("candidates"))
            lines.append(
                f"- REJECTED [{code}]: {actor or 'world'} cannot apply {kind} on {subject}{extra}{candidates}; honor this refusal faithfully in narration."
            )
    return "\n".join(lines) if len(lines) > 3 else ""


__all__ = [
    "MAX_MUTATION_QTY",
    "MAX_RESOURCE_DELTA",
    "MAX_STATE_MUTATIONS",
    "MUTATION_KINDS",
    "PLAYER_MUTATION_KINDS",
    "WORLD_MUTATION_KINDS",
    "collect_planned_memory_notes",
    "format_state_mutations_block",
]

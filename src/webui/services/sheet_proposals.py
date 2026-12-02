"""In-game character sheet change proposals (player requests -> GM approval).

When a player wants to adjust GM-owned mechanical fields (attributes, skills,
equipment, HP, currency, etc.) after a table is underway, they submit a
lightweight proposal instead of hitting a dead-end 403.  The GM reviews the
diff and approves (applying through the authoritative sheet update path) or
rejects without mutating game state.
"""

from __future__ import annotations

import copy
import time
import uuid
from typing import Any, Awaitable, Callable

from src.localization.messages import t as _t
from src.webui.character_sheet_authority import EDITABLE_SHEET_FIELDS


MAX_PROPOSALS_PER_GAME = 100
MAX_REASON_CHARS = 300


def _proposal_store(inst: Any) -> list[dict[str, Any]]:
    raw = getattr(inst, "sheet_change_proposals", None)
    if not isinstance(raw, list):
        raw = []
        setattr(inst, "sheet_change_proposals", raw)
    return raw


def list_sheet_proposals(
    inst: Any,
    *,
    viewer_uid: str,
    is_gm: bool,
) -> dict[str, Any]:
    proposals = _proposal_store(inst)
    visible = [
        copy.deepcopy(item)
        for item in proposals
        if is_gm or str(item.get("user_id") or "") == str(viewer_uid or "")
    ]
    pending_count = sum(1 for item in visible if item.get("status") == "pending")
    return {
        "ok": True,
        "proposals": visible,
        "pending_count": pending_count,
    }


def create_sheet_proposal(
    inst: Any,
    *,
    user_id: str,
    updates: dict[str, Any],
    reason: str = "",
    persist_callback: Callable[[Any], None] | None = None,
) -> dict[str, Any]:
    if user_id not in getattr(inst, "players", {}):
        return {"ok": False, "error_code": "CHARACTER_NOT_FOUND", "error": _t("webui.services.sheet_proposals.character_not_found")}
    if not isinstance(updates, dict) or not updates:
        return {"ok": False, "error_code": "EMPTY_PROPOSAL", "error": _t("webui.services.sheet_proposals.empty_proposal")}

    filtered: dict[str, Any] = {}
    for key, value in updates.items():
        if key in EDITABLE_SHEET_FIELDS:
            filtered[key] = copy.deepcopy(value)
    if not filtered:
        return {"ok": False, "error_code": "NO_EDITABLE_FIELDS", "error": _t("webui.services.sheet_proposals.no_editable_fields")}

    sheet = inst.get_character_sheet(user_id) or {}
    before = {key: copy.deepcopy(sheet.get(key)) for key in filtered}
    clean_reason = str(reason or "").strip()[:MAX_REASON_CHARS]
    proposal = {
        "id": f"prop_{uuid.uuid4().hex[:12]}",
        "user_id": user_id,
        "character_name": str(sheet.get("character_name") or user_id),
        "changes": filtered,
        "before": before,
        "fields": sorted(filtered.keys()),
        "reason": clean_reason,
        "status": "pending",
        "created_at": int(time.time()),
        "resolved_at": None,
        "resolved_by": "",
        "reviewer_note": "",
    }
    store = _proposal_store(inst)
    store.append(proposal)
    if len(store) > MAX_PROPOSALS_PER_GAME:
        # 优先淘汰已处理的历史记录，保留 pending。
        resolved_idx = next((idx for idx, row in enumerate(store) if row.get("status") != "pending"), 0)
        store.pop(resolved_idx)
    if persist_callback is not None:
        persist_callback(inst)
    return {"ok": True, "proposal": copy.deepcopy(proposal)}


async def resolve_sheet_proposal(
    inst: Any,
    *,
    proposal_id: str,
    decision: str,
    reviewer_uid: str,
    note: str = "",
    apply_update: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]],
    persist_callback: Callable[[Any], None] | None = None,
) -> dict[str, Any]:
    clean_decision = str(decision or "").strip().lower()
    if clean_decision not in {"approve", "reject"}:
        return {"ok": False, "error_code": "INVALID_DECISION", "error": _t("webui.services.sheet_proposals.invalid_decision")}
    store = _proposal_store(inst)
    proposal = next((row for row in store if str(row.get("id") or "") == str(proposal_id or "")), None)
    if proposal is None:
        return {"ok": False, "error_code": "PROPOSAL_NOT_FOUND", "error": _t("webui.services.sheet_proposals.proposal_not_found")}
    if proposal.get("status") != "pending":
        return {"ok": False, "error_code": "PROPOSAL_ALREADY_RESOLVED", "error": _t("webui.services.sheet_proposals.proposal_already_resolved")}

    clean_note = str(note or "").strip()[:MAX_REASON_CHARS]
    if clean_decision == "approve":
        applied = await apply_update(str(proposal["user_id"]), copy.deepcopy(proposal["changes"]))
        if not applied.get("ok"):
            return applied
        proposal["status"] = "approved"
    else:
        proposal["status"] = "rejected"
    proposal["resolved_at"] = int(time.time())
    proposal["resolved_by"] = str(reviewer_uid or "")
    proposal["reviewer_note"] = clean_note
    if persist_callback is not None:
        persist_callback(inst)
    return {"ok": True, "proposal": copy.deepcopy(proposal)}

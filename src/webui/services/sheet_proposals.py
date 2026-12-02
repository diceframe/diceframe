"""In-game character sheet change proposals (player requests -> GM approval).

When a player wants to adjust GM-owned mechanical fields (attributes, skills,
equipment, HP, currency, etc.) after a table is underway, they submit a
lightweight proposal instead of hitting a dead-end 403.  The GM reviews the
diff and approves (applying through the authoritative sheet update path) or
rejects without mutating game state.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import time
import uuid
import weakref
from typing import Any, Awaitable, Callable

from src.engine.modules.sheet_proposals import proposals_list
from src.webui.character_sheet_authority import EDITABLE_SHEET_FIELDS
from src.webui.errors import error_payload


MAX_PROPOSALS_PER_GAME = 100
MAX_REASON_CHARS = 300
_FALLBACK_LOCKS: "weakref.WeakKeyDictionary[Any, asyncio.Lock]" = weakref.WeakKeyDictionary()


def _proposal_store(inst: Any) -> list[dict[str, Any]]:
    return proposals_list(inst)


def _proposal_lock(inst: Any) -> asyncio.Lock:
    existing = getattr(inst, "_sheet_proposal_lock", None)
    if isinstance(existing, asyncio.Lock):
        return existing
    try:
        lock = _FALLBACK_LOCKS.get(inst)
        if lock is None:
            lock = asyncio.Lock()
            _FALLBACK_LOCKS[inst] = lock
        return lock
    except TypeError:
        lock = asyncio.Lock()
        setattr(inst, "_sheet_proposal_lock", lock)
        return lock


async def _maybe_persist(
    persist_callback: Callable[[Any], Any] | None,
    inst: Any,
) -> None:
    if persist_callback is None:
        return
    result = persist_callback(inst)
    if inspect.isawaitable(result):
        await result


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
        return error_payload("webui.services.sheet_proposals.character_not_found", code="character_not_found")
    if not isinstance(updates, dict) or not updates:
        return error_payload("webui.services.sheet_proposals.empty_proposal", code="empty_proposal")

    filtered: dict[str, Any] = {}
    for key, value in updates.items():
        if key in EDITABLE_SHEET_FIELDS:
            filtered[key] = copy.deepcopy(value)
    if not filtered:
        return error_payload("webui.services.sheet_proposals.no_editable_fields", code="no_editable_fields")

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
    if len(store) >= MAX_PROPOSALS_PER_GAME:
        # 优先淘汰已处理的历史记录，保留 pending；若全部待审则拒绝新提交，避免静默丢单。
        resolved_idx = next((idx for idx, row in enumerate(store) if row.get("status") != "pending"), None)
        if resolved_idx is None:
            return error_payload("webui.services.sheet_proposals.queue_full", code="proposal_queue_full")
        store.pop(resolved_idx)
    store.append(proposal)
    if persist_callback is not None:
        res = persist_callback(inst)
        if inspect.isawaitable(res):
            raise RuntimeError("async persist_callback must be awaited by the caller")
    return {"ok": True, "proposal": copy.deepcopy(proposal)}


async def resolve_sheet_proposal(
    inst: Any,
    *,
    proposal_id: str,
    decision: str,
    reviewer_uid: str,
    note: str = "",
    apply_update: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]],
    persist_callback: Callable[[Any], Any] | None = None,
) -> dict[str, Any]:
    clean_decision = str(decision or "").strip().lower()
    if clean_decision not in {"approve", "reject"}:
        return error_payload("webui.services.sheet_proposals.invalid_decision", code="invalid_decision")
    async with _proposal_lock(inst):
        store = _proposal_store(inst)
        proposal = next((row for row in store if str(row.get("id") or "") == str(proposal_id or "")), None)
        if proposal is None:
            return error_payload("webui.services.sheet_proposals.proposal_not_found", code="proposal_not_found")
        if proposal.get("status") != "pending":
            return error_payload("webui.services.sheet_proposals.proposal_already_resolved", code="proposal_already_resolved")

        clean_note = str(note or "").strip()[:MAX_REASON_CHARS]
        proposal["status"] = "resolving"
        try:
            if clean_decision == "approve":
                applied = await apply_update(str(proposal["user_id"]), copy.deepcopy(proposal["changes"]))
                if not applied.get("ok"):
                    proposal["status"] = "pending"
                    return applied
                proposal["status"] = "approved"
            else:
                proposal["status"] = "rejected"
        except Exception:
            proposal["status"] = "pending"
            raise
        proposal["resolved_at"] = int(time.time())
        proposal["resolved_by"] = str(reviewer_uid or "")
        proposal["reviewer_note"] = clean_note
        await _maybe_persist(persist_callback, inst)
        return {"ok": True, "proposal": copy.deepcopy(proposal)}

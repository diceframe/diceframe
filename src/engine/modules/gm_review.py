"""Human GM / Keeper draft review & AI takeover controller (Stage C).

Implements 02-Roadmap.md §4:
- Modes: ``ai`` (autonomous AI GM), ``human_review`` (AI drafts staged for human review),
  ``human_full`` (human GM authors directly; AI pauses adjudication).
- Per-recipient draft preview so human GM sees exact public narration + private deliveries
  per seat BEFORE approving.
- Idempotent single-settlement on approve/reject so resuming AI never double-adjudicates.
- Non-GM seats NEVER see pending unapproved drafts.
"""
from __future__ import annotations

import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Mapping

from src.engine import module_hooks
from src.engine.module_state import (
    ModuleStateError,
    ModuleStateSpec,
    get_module_state,
    register_module_state,
)
import src.engine.modules.progression_state as progression_state

MODULE_NAME = "gm_review"
SCHEMA_VERSION = 1
VALID_MODES: frozenset[str] = frozenset({"ai", "human_review", "human_full"})


def fresh() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "takeover_mode": "ai",
        "drafts": {},
        "_before_round": None,
        "_round_snapshots": {},
    }


def ensure(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return fresh()
    if type(raw.get("schema_version")) is not int or raw["schema_version"] != SCHEMA_VERSION:
        return dict(raw)
    out = dict(raw)
    if out.get("takeover_mode") not in VALID_MODES:
        out["takeover_mode"] = "ai"
    if not isinstance(out.get("drafts"), dict):
        out["drafts"] = {}
    if not isinstance(out.get("_round_snapshots"), dict):
        out["_round_snapshots"] = {}
    return out


def _require_v1(raw: Any) -> dict[str, Any]:
    if raw is None:
        return fresh()
    if not isinstance(raw, dict) or type(raw.get("schema_version")) is not int or raw["schema_version"] != SCHEMA_VERSION:
        raise ModuleStateError("unsupported gm_review schema")
    return ensure(raw)


def require_writable(instance: Any) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is not None:
        _require_v1(raw)


def _slice(slot: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "takeover_mode": str(slot.get("takeover_mode") or "ai"),
        "drafts": deepcopy(slot.get("drafts") or {}),
    }


def _ensure_before_round(slot: dict[str, Any]) -> None:
    if slot.get("_before_round") is None:
        slot["_before_round"] = _slice(slot)


def set_takeover_mode(instance: Any, mode: str) -> str:
    require_writable(instance)
    clean = str(mode or "").strip().casefold()
    if clean not in VALID_MODES:
        raise ValueError(f"unsupported takeover_mode: {mode!r}")
    slot = get_module_state(instance, MODULE_NAME)
    _ensure_before_round(slot)
    slot["takeover_mode"] = clean
    return clean


def stage_draft(
    instance: Any,
    *,
    public_narration: str,
    private_deliveries: Mapping[str, str] | None = None,
    author: str = "ai",
    draft_id: str = "",
) -> dict[str, Any]:
    """Stage a candidate turn draft for GM inspection before publishing."""
    require_writable(instance)
    slot = get_module_state(instance, MODULE_NAME)
    _ensure_before_round(slot)
    did = str(draft_id or "").strip() or f"drf_{uuid.uuid4().hex[:12]}"
    if did in slot["drafts"]:
        raise ValueError("duplicate draft_id")
    deliveries = {
        str(uid).strip(): str(txt).strip()
        for uid, txt in (private_deliveries or {}).items()
        if str(uid).strip() and str(txt).strip()
    }
    draft = {
        "draft_id": did,
        "round": progression_state.round_value(instance),
        "author": str(author or "ai"),
        "public_narration": str(public_narration or "").strip(),
        "private_deliveries": deliveries,
        "status": "pending",
        "decision_reason": "",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "decided_at": None,
    }
    slot["drafts"][did] = draft
    return deepcopy(draft)


def preview_draft_for_recipient(instance: Any, draft_id: str, recipient_uid: str) -> dict[str, Any]:
    """Show the exact combined view a specific seat will receive if this draft is approved."""
    raw = instance.modules.get(MODULE_NAME)
    slot = _require_v1(raw)
    draft = (slot.get("drafts") or {}).get(str(draft_id or "").strip())
    if not isinstance(draft, Mapping):
        return {"ok": False, "reason": "draft_not_found"}
    uid = str(recipient_uid or "").strip()
    priv = (draft.get("private_deliveries") or {}).get(uid, "")
    return {
        "ok": True,
        "draft_id": draft["draft_id"],
        "recipient_uid": uid,
        "public_narration": str(draft.get("public_narration") or ""),
        "private_text": str(priv or ""),
        "status": str(draft.get("status") or "pending"),
    }


def decide_draft(
    instance: Any,
    *,
    draft_id: str,
    decision: str,
    edited_public_narration: str | None = None,
    edited_private_deliveries: Mapping[str, str] | None = None,
    reason: str = "",
) -> dict[str, Any]:
    """Approve or reject a staged draft idempotently (prevents double adjudication)."""
    require_writable(instance)
    clean_dec = str(decision or "").strip().casefold()
    if clean_dec not in {"approve", "reject"}:
        raise ValueError(f"unsupported draft decision: {decision!r}")
    slot = get_module_state(instance, MODULE_NAME)
    _ensure_before_round(slot)
    draft = (slot.get("drafts") or {}).get(str(draft_id or "").strip())
    if not isinstance(draft, dict):
        return {"ok": False, "reason": "draft_not_found"}

    target_status = "approved" if clean_dec == "approve" else "rejected"
    if draft.get("status") != "pending":
        if draft.get("status") == target_status:
            return {"ok": True, "already_decided": True, "draft": deepcopy(draft)}
        return {"ok": False, "reason": "draft_already_decided", "draft": deepcopy(draft)}

    if edited_public_narration is not None:
        draft["public_narration"] = str(edited_public_narration).strip()
    if edited_private_deliveries is not None:
        draft["private_deliveries"] = {
            str(u).strip(): str(v).strip()
            for u, v in edited_private_deliveries.items()
            if str(u).strip() and str(v).strip()
        }
    draft["status"] = target_status
    draft["decision_reason"] = str(reason or "").strip()
    draft["decided_at"] = datetime.now(timezone.utc).isoformat()
    return {"ok": True, "already_decided": False, "draft": deepcopy(draft)}


def project_for_gm(instance: Any) -> dict[str, Any]:
    raw = instance.modules.get(MODULE_NAME)
    slot = _require_v1(raw)
    return {
        "schema_version": SCHEMA_VERSION,
        "takeover_mode": str(slot.get("takeover_mode") or "ai"),
        "drafts": list(deepcopy(slot.get("drafts") or {}).values()),
    }


def _on_round_begin(instance: Any) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return
    slot = _require_v1(raw)
    slot["_before_round"] = _slice(slot)
    instance.modules[MODULE_NAME] = slot


def _on_round_commit(instance: Any, entry: dict[str, Any], _pre: Any) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return
    slot = _require_v1(raw)
    before = slot.get("_before_round") if isinstance(slot.get("_before_round"), dict) else _slice(slot)
    if before == _slice(slot) and before == _slice(fresh()):
        return
    round_num = int(entry.get("round", progression_state.round_value(instance)) or 0)
    entry["pre_gm_review"] = deepcopy(before)
    slot["_round_snapshots"][str(round_num)] = deepcopy(before)
    slot["_before_round"] = _slice(slot)
    instance.modules[MODULE_NAME] = slot


def _on_round_abort(instance: Any) -> bool:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return False
    slot = _require_v1(raw)
    before = slot.get("_before_round")
    if isinstance(before, dict):
        slot["takeover_mode"] = str(before.get("takeover_mode") or "ai")
        slot["drafts"] = deepcopy(before.get("drafts") or {})
        instance.modules[MODULE_NAME] = slot
        return True
    return False


def _on_round_rewind(instance: Any, entry: Any, target_round: int, source: str) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return
    slot = _require_v1(raw)
    snap = entry.get("pre_gm_review") if isinstance(entry, Mapping) and isinstance(entry.get("pre_gm_review"), Mapping) else slot.get("_round_snapshots", {}).get(str(target_round))
    if isinstance(snap, Mapping):
        slot["takeover_mode"] = str(snap.get("takeover_mode") or "ai")
        slot["drafts"] = deepcopy(snap.get("drafts") or {})
        slot["_before_round"] = deepcopy(dict(snap))
    else:
        slot["takeover_mode"] = "ai"
        slot["drafts"] = {}
        slot["_before_round"] = _slice(slot)
    if source != module_hooks.REWIND_SOURCE_SWIPE:
        for key in list(slot.get("_round_snapshots", {}).keys()):
            try:
                if int(key) >= int(target_round):
                    slot["_round_snapshots"].pop(key, None)
            except ValueError:
                pass
    instance.modules[MODULE_NAME] = slot


def _on_instance_reset(instance: Any) -> None:
    require_writable(instance)
    instance.modules[MODULE_NAME] = fresh()


register_module_state(ModuleStateSpec(MODULE_NAME, SCHEMA_VERSION, fresh, ensure))
module_hooks.register(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.ROUND_PROCESSING_BEGIN, MODULE_NAME, _on_round_begin)
module_hooks.register(module_hooks.ROUND_COMMIT, MODULE_NAME, _on_round_commit)
module_hooks.register(module_hooks.ROUND_ABORT, MODULE_NAME, _on_round_abort)
module_hooks.register(module_hooks.ROUND_REWIND_RESTORE, MODULE_NAME, _on_round_rewind)
module_hooks.register(module_hooks.ROUND_RECOVERY_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_RESET_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_NEW_RUN_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_RESET, MODULE_NAME, _on_instance_reset)

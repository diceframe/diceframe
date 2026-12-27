"""Long-term campaign replay telemetry and per-role visibility diff audit (Stage C).

Implements 02-Roadmap.md §4:
- Records per-turn LLM request count, retries, token usage, and latency.
- Builds deterministic per-role visibility diffs across investigation evidence,
  personal perception overlays, and split-party remote messages for GM/eval inspection.
"""
from __future__ import annotations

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

MODULE_NAME = "campaign_eval"
SCHEMA_VERSION = 1


def fresh() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "turns": [],
    }


def ensure(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return fresh()
    if type(raw.get("schema_version")) is not int or raw["schema_version"] != SCHEMA_VERSION:
        return dict(raw)
    out = dict(raw)
    if not isinstance(out.get("turns"), list):
        out["turns"] = []
    return out


def _require_v1(raw: Any) -> dict[str, Any]:
    if raw is None:
        return fresh()
    if not isinstance(raw, dict) or type(raw.get("schema_version")) is not int or raw["schema_version"] != SCHEMA_VERSION:
        raise ModuleStateError("unsupported campaign_eval schema")
    return ensure(raw)


def require_writable(instance: Any) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is not None:
        _require_v1(raw)


def record_turn_telemetry(
    instance: Any,
    *,
    round_number: int,
    llm_requests: int = 1,
    retry_count: int = 0,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    elapsed_ms: int = 0,
) -> dict[str, Any]:
    require_writable(instance)
    slot = get_module_state(instance, MODULE_NAME)
    entry = {
        "round": int(round_number),
        "llm_requests": max(0, int(llm_requests)),
        "retry_count": max(0, int(retry_count)),
        "prompt_tokens": max(0, int(prompt_tokens)),
        "completion_tokens": max(0, int(completion_tokens)),
        "elapsed_ms": max(0, int(elapsed_ms)),
        "at": datetime.now(timezone.utc).isoformat(),
    }
    slot["turns"].append(entry)
    return deepcopy(entry)


def build_visibility_diff(instance: Any) -> dict[str, Any]:
    """Compare authorized projections per seated player across investigation, perception, and splits."""
    import src.engine.modules.investigation as investigation
    import src.engine.modules.party_splits as party_splits
    import src.engine.modules.perception as perception

    players = sorted((getattr(instance, "players", None) or {}).keys())
    per_seat: dict[str, dict[str, Any]] = {}
    for uid in players:
        inv = investigation.project_for_viewer(instance, uid, viewer_is_gm=False, include_notes=False)
        perc = perception.project_for_viewer(instance, uid, viewer_is_gm=False)
        spl = party_splits.project_for_viewer(instance, uid, viewer_is_gm=False)
        facet_keys = sorted(
            f"{item['item_id']}:{f['facet_id']}"
            for item in (inv.get("items") or [])
            for f in (item.get("facets") or [])
        )
        per_seat[uid] = {
            "evidence_facets": facet_keys,
            "perception_overlay_ids": sorted(o["overlay_id"] for o in (perc.get("overlays") or [])),
            "subgroup_ids": sorted((spl.get("groups") or {}).keys()),
            "visible_message_ids": sorted(m["message_id"] for m in (spl.get("messages") or [])),
        }

    # Compute unique-to-seat counts so evaluators can verify information asymmetry cleanly.
    asymmetric_seats = 0
    if len(players) >= 2:
        signatures = {
            (
                tuple(v["evidence_facets"]),
                tuple(v["perception_overlay_ids"]),
                tuple(v["subgroup_ids"]),
                tuple(v["visible_message_ids"]),
            )
            for v in per_seat.values()
        }
        asymmetric_seats = len(signatures)

    return {
        "seat_count": len(players),
        "distinct_view_count": asymmetric_seats,
        "seats": per_seat,
    }


def summarize_campaign_eval(instance: Any) -> dict[str, Any]:
    raw = instance.modules.get(MODULE_NAME)
    slot = _require_v1(raw)
    turns = [t for t in (slot.get("turns") or []) if isinstance(t, Mapping)]
    total_turns = len(turns)
    total_requests = sum(int(t.get("llm_requests", 0)) for t in turns)
    total_retries = sum(int(t.get("retry_count", 0)) for t in turns)
    total_tokens = sum(int(t.get("prompt_tokens", 0)) + int(t.get("completion_tokens", 0)) for t in turns)
    return {
        "schema_version": SCHEMA_VERSION,
        "total_turns": total_turns,
        "total_llm_requests": total_requests,
        "avg_requests_per_turn": round(total_requests / total_turns, 2) if total_turns else 0.0,
        "total_retries": total_retries,
        "total_tokens": total_tokens,
        "visibility_diff": build_visibility_diff(instance),
    }


def _on_instance_reset(instance: Any) -> None:
    require_writable(instance)
    instance.modules[MODULE_NAME] = fresh()


register_module_state(ModuleStateSpec(MODULE_NAME, SCHEMA_VERSION, fresh, ensure))
module_hooks.register(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_RESET_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_NEW_RUN_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_RESET, MODULE_NAME, _on_instance_reset)

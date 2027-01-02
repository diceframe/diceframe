"""Pure read-only repair preview shared by import diagnostics and GM lock UI.

Kept separate from ``content_pack_lock.py`` so it can inspect ``GameState``,
``run_finale`` and ``module_selection`` without adding edges to the engine
module import graph cycle.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
import logging
from typing import Any

from src.engine.game_state import GameState
from src.engine.modules import content_pack_lock as lock_mod
from src.engine.modules import module_selection as sel_mod
from src.engine.modules import run_finale
from src.engine.modules.ruleset_runtime import bound_runtime_id

logger = logging.getLogger("trpg")

_InventoryChecker = Callable[[Any, set[str] | None], Mapping[str, Mapping[str, Any]] | None]
_CompositionChecker = Callable[[Any, set[str] | None], str]


def repair_preview(
    instance: Any,
    *,
    inventory_checker: _InventoryChecker | None = None,
    composition_checker: _CompositionChecker | None = None,
) -> dict[str, Any]:
    """Build a pure read-only repair preview for one save without mutating slots."""

    sel = sel_mod.inspect_selection(instance)
    status = lock_mod.evaluate(instance)
    mode = str(sel.get("mode") or sel_mod.MODE_LEGACY)
    diffs = list(status.get("diffs") or [])
    missing_ids = sorted({
        str(item.get("id") or "")
        for item in diffs
        if isinstance(item, Mapping) and item.get("change") == "not_enabled" and item.get("id")
    })
    comp_err = next(
        (
            str(item.get("detail") or item.get("change") or "")
            for item in diffs
            if isinstance(item, Mapping) and item.get("change") == "composition_failed"
        ),
        "",
    )
    state_ended = getattr(instance, "state", None) == GameState.ENDED
    finale_writable = run_finale.writable(instance)
    save_rt = str(bound_runtime_id(instance) or "")
    inv_fn = inventory_checker if inventory_checker is not None else lock_mod.get_inventory_provider()
    comp_fn = composition_checker if composition_checker is not None else lock_mod.get_composition_checker()
    restamp_allowed = False
    restamp_blocked_reason = ""
    hint = "none"

    if not status.get("locked"):
        restamp_blocked_reason = ""
        hint = "none"
    elif state_ended:
        restamp_blocked_reason = "RUN_ENDED"
        hint = "run_ended_read_only"
    elif not finale_writable:
        restamp_blocked_reason = "RUN_READ_ONLY"
        hint = "run_ended_read_only"
    elif mode == sel_mod.MODE_PROTECTED_INVALID:
        record = sel_mod.rebindable_record(instance)
        reasons = list(sel.get("reasons") or [])
        if "selection_version_unknown" in reasons or "composition_policy_unsupported" in reasons:
            restamp_blocked_reason = "selection_version_unknown"
            hint = "upgrade_required"
        elif record is None:
            restamp_blocked_reason = reasons[0] if reasons else "module_selection_invalid"
            hint = "manual_recovery_required"
        else:
            pids = set(record["package_ids"])
            if inv_fn is None:
                restamp_blocked_reason = "inventory_unavailable"
                hint = "manual_recovery_required"
            else:
                try:
                    entries = inv_fn(instance, pids)
                except Exception as exc:
                    logger.warning("content pack repair preview inventory failed (%s)", exc)
                    entries = None
                if entries is None:
                    restamp_blocked_reason = "inventory_unavailable"
                    hint = "manual_recovery_required"
                else:
                    live_missing = sorted(pids - set(entries))
                    if live_missing:
                        missing_ids = sorted(set(missing_ids) | set(live_missing))
                        restamp_blocked_reason = "missing_selected_packages"
                        hint = "restore_missing_packs"
                    else:
                        live_comp = ""
                        if comp_fn is not None:
                            try:
                                live_comp = str(comp_fn(instance, pids) or "")
                            except Exception as exc:
                                live_comp = str(exc) or "composition_failed"
                        if live_comp:
                            comp_err = live_comp
                            restamp_blocked_reason = "composition_failed"
                            hint = "manual_recovery_required"
                        else:
                            restamp_allowed = True
                            hint = "review_and_restamp"
    elif mode == sel_mod.MODE_LEGACY and any(
        isinstance(item, Mapping) and item.get("change") == "stamp_invalid" for item in diffs
    ):
        if inv_fn is None:
            restamp_blocked_reason = "inventory_unavailable"
            hint = "manual_recovery_required"
        else:
            live_comp = ""
            if comp_fn is not None:
                try:
                    live_comp = str(comp_fn(instance, None) or "")
                except Exception as exc:
                    live_comp = str(exc) or "composition_failed"
            if live_comp:
                comp_err = live_comp
                restamp_blocked_reason = "composition_failed"
                hint = "manual_recovery_required"
            else:
                restamp_allowed = True
                hint = "review_and_restamp"
    elif missing_ids:
        restamp_blocked_reason = "missing_selected_packages"
        hint = "restore_missing_packs"
    elif comp_err:
        restamp_blocked_reason = "composition_failed"
        hint = "manual_recovery_required"
    else:
        restamp_allowed = True
        hint = "review_and_restamp"

    return {
        "mode": mode,
        "runtime_id": save_rt,
        "stamped": bool(status.get("stamped")),
        "locked": bool(status.get("locked")),
        "stamp_fingerprint": str(status.get("stamp_fingerprint") or ""),
        "diffs": diffs,
        "missing_ids": missing_ids,
        "composition_error": comp_err,
        "restamp_allowed": restamp_allowed,
        "restamp_blocked_reason": restamp_blocked_reason,
        "recovery_hint_code": hint,
        "module_selection": dict(status.get("module_selection") or {}) if isinstance(status.get("module_selection"), Mapping) else None,
    }

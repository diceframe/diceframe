"""Shared gameplay write preflight used by intent submission and turn control.

Kept independent of ``ruleset_gameplay`` and ``turn_control_api`` so both
orchestration modules call the exact same write-admission checks (C06 L-3).
"""

from __future__ import annotations

from typing import Any

from src.engine import module_hooks, progression
from src.engine.modules import ruleset_runtime, session_stats
from src.localization.messages import t
from src.webui.mechanics_gameplay import (
    ensure_compatible_adventure_binding,
    intent_write_error,
)


def _error(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_code": code, "code": code, "error": message}


async def check_gameplay_write_preflight(
    dependencies: Any,
    instance: Any,
    runtime: Any,
    requester_id: str,
    requester_is_gm: bool,
) -> dict[str, Any] | None:
    """Run the shared admission, writability, seat-hook and binding gates."""

    current = dependencies.get_instance(instance.game_key)
    if current is None or current is not instance:
        return _error("GAME_CHANGED", t("webui.services.ruleset_gameplay.game_replaced_refresh"))
    admission = intent_write_error(current, requester_id, requester_is_gm)
    if admission:
        return admission
    if (
        ruleset_runtime.bound_runtime_id(current) != runtime.runtime_id
        or not ruleset_runtime.binding_contract_compatible(
            ruleset_runtime.read_binding(current), runtime,
        )
    ):
        return _error(
            "RULESET_BINDING_MISMATCH",
            t("webui.services.ruleset_gameplay.save_not_bound_to_runtime"),
        )
    progression.require_writable(current)
    session_stats.require_writable(current)
    ruleset_runtime.require_writable(current)
    if not current.run_writable():
        return _error(
            "run_not_writable",
            t("webui.services.ruleset_gameplay.run_not_writable"),
        )
    module_hooks.run(module_hooks.SEAT_PREFLIGHT, current)
    return await ensure_compatible_adventure_binding(dependencies, runtime, current)

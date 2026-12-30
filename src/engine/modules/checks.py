"""Round check records and manual roll requests; reset preserves manual rolls."""

from __future__ import annotations

from copy import deepcopy
from typing import Any
from uuid import uuid4

from src.engine.game_state import GameState

from src.engine.contracts import CheckResult
from src.engine import module_hooks
from src.engine.module_state import (
    ModuleStateError, ModuleStateSpec, get_module_state, read_module_state, register_module_state,
)

MODULE_NAME = "checks"
SCHEMA_VERSION = 1


def _is_valid_player_roll(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    pending_effects = value.get("pending_effects")
    if pending_effects is not None and not isinstance(pending_effects, dict):
        return False
    return (
        isinstance(value.get("token"), str)
        and bool(value["token"])
        and isinstance(value.get("entries"), list)
        and isinstance(value.get("runtime"), bool)
        and isinstance(value.get("deferred_indexes"), list)
        and isinstance(value.get("unpriced_purchase_intents"), list)
    )


def fresh() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "last_check": None,
        "last_checks": [],
        "round_checks_prepared": False,
        "manual_roll_requests": [],
    }


def ensure(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return fresh()
    if raw.get("schema_version") != SCHEMA_VERSION:
        return raw
    if not isinstance(raw.get("last_check"), dict):
        raw["last_check"] = None
    for key in ("last_checks", "manual_roll_requests"):
        if not isinstance(raw.get(key), list):
            raw[key] = []
    raw["round_checks_prepared"] = bool(raw.get("round_checks_prepared", False))
    raw_epoch = raw.get("branch_epoch")
    if type(raw_epoch) is not int or raw_epoch <= 0:
        raw.pop("branch_epoch", None)
    if "player_roll_mode" in raw and raw["player_roll_mode"] not in ("off", "self", "party"):
        raw["player_roll_mode"] = "off"
    if "player_roll" in raw and not _is_valid_player_roll(raw["player_roll"]):
        raw["player_roll"] = None
    return raw


def require_writable(instance: Any) -> None:
    """Read-only transaction preflight; never repair or materialize a slot."""
    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        raise ModuleStateError("instance has no module state container")
    slot = modules.get(MODULE_NAME)
    if not isinstance(slot, dict):
        return  # Missing/corrupt slots have the documented fresh default.
    if slot.get("schema_version") != SCHEMA_VERSION:
        raise ModuleStateError(f"unsupported checks module schema: {slot.get('schema_version')!r}")


def last_check(instance: Any) -> CheckResult | None:
    return get_module_state(instance, MODULE_NAME)["last_check"]


def replace_last_check(instance: Any, value: CheckResult | None) -> None:
    get_module_state(instance, MODULE_NAME)["last_check"] = value


def last_checks(instance: Any) -> list[CheckResult]:
    return get_module_state(instance, MODULE_NAME)["last_checks"]


def replace_last_checks(instance: Any, value: list[CheckResult]) -> None:
    get_module_state(instance, MODULE_NAME)["last_checks"] = value


def round_checks_prepared(instance: Any) -> bool:
    return get_module_state(instance, MODULE_NAME)["round_checks_prepared"]


def replace_round_checks_prepared(instance: Any, value: bool) -> None:
    get_module_state(instance, MODULE_NAME)["round_checks_prepared"] = value


def manual_roll_requests(instance: Any) -> list[dict[str, Any]]:
    return get_module_state(instance, MODULE_NAME)["manual_roll_requests"]


def replace_manual_roll_requests(instance: Any, value: list[dict[str, Any]]) -> None:
    get_module_state(instance, MODULE_NAME)["manual_roll_requests"] = value


def record(instance: Any, check: CheckResult) -> None:
    require_writable(instance)
    slot = get_module_state(instance, MODULE_NAME)
    slot["last_checks"].append(check)
    slot["last_check"] = check


def sync_last(instance: Any, check: CheckResult) -> None:
    require_writable(instance)
    replace_last_check(instance, dict(check))


def mark_prepared(instance: Any) -> None:
    require_writable(instance)
    slot = get_module_state(instance, MODULE_NAME)
    if slot["last_checks"]:
        slot["last_check"] = slot["last_checks"][-1]
    slot["round_checks_prepared"] = True


def clear_round(instance: Any, *, prepared: bool = False) -> None:
    require_writable(instance)
    slot = get_module_state(instance, MODULE_NAME)
    slot["last_check"] = None
    slot["last_checks"].clear()
    slot["round_checks_prepared"] = prepared
    slot.pop("player_roll", None)


def invalidate_prepared(instance: Any) -> None:
    require_writable(instance)
    replace_round_checks_prepared(instance, False)


def add_manual_roll_request(instance: Any, req: dict[str, Any]) -> None:
    require_writable(instance)
    manual_roll_requests(instance).append(req)


def player_roll_mode(instance: Any) -> str:
    mode = get_module_state(instance, MODULE_NAME).get("player_roll_mode", "off")
    return mode if mode in ("self", "party") else "off"


def set_player_roll_mode(instance: Any, mode: str) -> None:
    require_writable(instance)
    if mode not in ("off", "self", "party"):
        raise ValueError("invalid player roll mode")
    slot = get_module_state(instance, MODULE_NAME)
    if mode == "off":
        slot.pop("player_roll_mode", None)
    else:
        slot["player_roll_mode"] = mode


def player_roll(instance: Any) -> dict | None:
    value = get_module_state(instance, MODULE_NAME).get("player_roll")
    return value if _is_valid_player_roll(value) else None


def clear_player_roll(instance: Any) -> None:
    require_writable(instance)
    get_module_state(instance, MODULE_NAME).pop("player_roll", None)


def has_unsettled_player_roll(instance: Any) -> bool:
    return player_roll(instance) is not None and not round_checks_prepared(instance)


def player_roll_waiting(instance: Any) -> bool:
    return (
        instance.state == GameState.ACTIVE_JUDGMENT
        and has_unsettled_player_roll(instance)
    )


def stage_player_roll(
    instance: Any,
    entries: list[dict],
    *,
    runtime: bool,
    deferred_indexes: list[int] | None = None,
    pending_effects: dict[str, Any] | None = None,
) -> None:
    require_writable(instance)
    payload: dict[str, Any] = {
        "token": uuid4().hex,
        "entries": deepcopy(entries),
        "runtime": bool(runtime),
        "deferred_indexes": [int(i) for i in (deferred_indexes or [])],
        "unpriced_purchase_intents": deepcopy(
            list(getattr(instance, "round_unpriced_purchase_intents", None) or []),
        ),
    }
    if isinstance(pending_effects, dict):
        payload["pending_effects"] = deepcopy(pending_effects)
    get_module_state(instance, MODULE_NAME)["player_roll"] = payload


def public_player_roll(instance: Any, viewer_uid: str) -> dict | None:
    if not viewer_uid or viewer_uid != instance.gm_uid or not player_roll_waiting(instance):
        return None
    pending = player_roll(instance)
    if pending is None:
        return None
    return {"token": pending["token"], "checks": pending["entries"]}


def branch_epoch(instance: Any) -> int:
    """Read-only monotonic branch counter incremented on rollback, swipe, or round abort."""
    slot = read_module_state(instance, MODULE_NAME)
    raw = slot.get("branch_epoch", 0)
    return raw if type(raw) is int and raw >= 0 else 0


def bump_branch_epoch(instance: Any) -> int:
    """Advance the branch epoch so check resolutions from discarded branches expire."""
    require_writable(instance)
    slot = get_module_state(instance, MODULE_NAME)
    next_epoch = branch_epoch(instance) + 1
    slot["branch_epoch"] = next_epoch
    return next_epoch


def _on_round_abort(instance: Any) -> bool:
    bump_branch_epoch(instance)
    return False


def _on_round_rewind(instance: Any, entry: Any, target_round: int, source: str) -> None:
    del entry, target_round, source
    bump_branch_epoch(instance)


SPEC = ModuleStateSpec(name=MODULE_NAME, schema_version=SCHEMA_VERSION, fresh=fresh, ensure=ensure)
register_module_state(SPEC)
module_hooks.register(module_hooks.ROUND_ABORT, MODULE_NAME, _on_round_abort)
module_hooks.register(module_hooks.ROUND_REWIND_RESTORE, MODULE_NAME, _on_round_rewind)

"""Ruleset binding storage; ruleset packages own state and event ledger contents."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.engine.module_state import (
    ModuleStateError, ModuleStateSpec, get_module_state, read_module_state, register_module_state,
)
from src.ruleset_contract_version import (
    is_supported_contract_version,
    parse_contract_version,
    runtime_contract_version,
)

MODULE_NAME = "ruleset_runtime"
SCHEMA_VERSION = 1


def fresh() -> dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "binding": {}, "state": {}, "event_ledger": []}


def _schema_version_supported(value: Any) -> bool:
    return not isinstance(value, bool) and value == SCHEMA_VERSION


def ensure(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return fresh()
    if not _schema_version_supported(raw.get("schema_version")):
        return raw
    for key in ("binding", "state"):
        if not isinstance(raw.get(key), dict):
            raw[key] = {}
    if not isinstance(raw.get("event_ledger"), list):
        raw["event_ledger"] = []
    return raw


def require_writable(instance: Any) -> None:
    """Read-only transaction preflight; never repair or materialize a slot."""
    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        raise ModuleStateError("instance has no module state container")
    slot = modules.get(MODULE_NAME)
    if not isinstance(slot, dict):
        return
    if not _schema_version_supported(slot.get("schema_version")):
        raise ModuleStateError(f"unsupported ruleset_runtime module schema: {slot.get('schema_version')!r}")


class RulesetBindingError(ValueError):
    code = "RULESET_BINDING_MISMATCH"

    def __init__(self) -> None:
        super().__init__("存档未绑定当前权威规则运行时")


def bound_runtime_id(instance: Any) -> str:
    """Read the binding without repairing or materializing module state."""
    modules = getattr(instance, "modules", None)
    slot = modules.get(MODULE_NAME) if isinstance(modules, dict) else None
    raw = slot.get("binding") if isinstance(slot, dict) else None
    runtime_id = raw.get("id") if isinstance(raw, dict) else None
    return runtime_id if isinstance(runtime_id, str) else ""


def require_binding(instance: Any, runtime_id: str) -> None:
    """Reject writes whose runtime does not own the saved binding."""
    if not runtime_id or bound_runtime_id(instance) != runtime_id:
        raise RulesetBindingError()


def binding_contract_compatible(binding: Any, runtime: Any) -> bool:
    """Whether ``runtime`` may serve a save bound under ``binding`` (fail closed).

    Missing ``contract_version`` in a legacy binding means the baseline
    version.  A binding written under a newer contract than the runtime
    implements, or newer than this host supports, is rejected instead of being
    guessed or silently downgraded.
    """

    if not isinstance(binding, dict):
        return False
    try:
        saved = parse_contract_version(binding.get("contract_version"))
        served = runtime_contract_version(runtime)
    except ValueError:
        return False
    return is_supported_contract_version(saved) and saved <= served


def binding_identity(binding: Any) -> dict[str, Any] | None:
    """Canonical comparison shape for runtime-shaped or stored bindings.

    Missing ``contract_version`` means the baseline version, so legacy saves
    and cards keep matching after the field was introduced.
    """

    if not isinstance(binding, dict):
        return None
    try:
        contract_version = parse_contract_version(binding.get("contract_version"))
    except ValueError:
        return None
    if not is_supported_contract_version(contract_version):
        return None
    raw_version = binding.get("version", binding.get("runtime_version", 0))
    try:
        runtime_version = int(raw_version or 0)
        state_schema_version = int(binding.get("state_schema_version", 0) or 0)
    except (TypeError, ValueError):
        return None
    normalized = {
        "id": str(binding.get("id") or binding.get("runtime_id") or ""),
        "version": runtime_version,
        "content_version": str(binding.get("content_version") or ""),
        "state_schema_version": state_schema_version,
        "contract_version": contract_version,
    }
    return normalized if all(normalized.values()) else None


def normalized_runtime_binding(binding: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize a runtime's ``game_binding`` result to the stored shape.

    ``contract_version`` is persisted only when the caller supplied it, so
    legacy callers keep their exact stored shape; comparisons treat a missing
    field as the baseline version.
    """

    identity = binding_identity(binding)
    if identity is None:
        return None
    normalized = {
        "id": identity["id"],
        "version": identity["version"],
        "content_version": identity["content_version"],
        "state_schema_version": identity["state_schema_version"],
    }
    if isinstance(binding, dict) and binding.get("contract_version") is not None:
        normalized["contract_version"] = identity["contract_version"]
    return normalized


def bindings_satisfied(current: Any, candidate: Any) -> bool:
    """Whether an existing stored binding already matches ``candidate``."""

    existing_identity = binding_identity(current)
    candidate_identity = binding_identity(candidate)
    return bool(
        existing_identity and candidate_identity and existing_identity == candidate_identity
    )


def read_slot(instance: Any) -> dict[str, Any]:
    """Read-only access to ruleset_runtime slot without repairing or materializing."""
    return read_module_state(instance, MODULE_NAME)


def read_binding(instance: Any) -> dict[str, Any]:
    """Read binding without repairing, materializing or exposing live mutable state."""
    raw = read_slot(instance).get("binding")
    return raw if isinstance(raw, dict) else {}


def read_state(instance: Any) -> dict[str, Any]:
    """Read ruleset state without repairing, materializing or exposing live mutable state."""
    raw = read_slot(instance).get("state")
    return raw if isinstance(raw, dict) else {}


def read_event_ledger(instance: Any) -> list[dict[str, Any]]:
    """Read event ledger without repairing, materializing or exposing live mutable state."""
    raw = read_slot(instance).get("event_ledger")
    return raw if isinstance(raw, list) else []


def binding(instance: Any) -> dict[str, Any]:
    return get_module_state(instance, MODULE_NAME)["binding"]


def replace_binding(instance: Any, value: dict[str, Any]) -> None:
    get_module_state(instance, MODULE_NAME)["binding"] = value


def state(instance: Any) -> dict[str, Any]:
    return get_module_state(instance, MODULE_NAME)["state"]


def replace_state(instance: Any, value: dict[str, Any]) -> None:
    get_module_state(instance, MODULE_NAME)["state"] = value


def event_ledger(instance: Any) -> list[dict[str, Any]]:
    return get_module_state(instance, MODULE_NAME)["event_ledger"]


def replace_event_ledger(instance: Any, value: list[dict[str, Any]]) -> None:
    get_module_state(instance, MODULE_NAME)["event_ledger"] = value


def persisted_state(instance: Any) -> dict[str, Any]:
    """Preserve encode-only omission of unbound state without changing live data.

    Follow-up: rest sessions on unbound games still disappear on reload.
    Unknown slot versions remain opaque, just like other module slots.
    """
    slot = instance.modules[MODULE_NAME]
    if not _schema_version_supported(slot.get("schema_version")):
        return slot
    return slot if slot.get("binding") else fresh()


def bind(instance: Any, normalized: dict[str, Any]) -> None:
    require_writable(instance)
    replace_binding(instance, normalized)
    if not state(instance):
        replace_state(instance, {"state_schema_version": normalized["state_schema_version"]})


def copy_binding_for_new_run(candidate: Any, source: Any) -> None:
    require_writable(source)
    require_writable(candidate)
    replace_binding(candidate, deepcopy(binding(source)))
    replace_state(candidate, (
        {"state_schema_version": int(binding(source).get("state_schema_version", 1) or 1)}
        if binding(source) else {}
    ))


def reset(instance: Any, saved_binding: dict[str, Any]) -> None:
    require_writable(instance)
    replace_binding(instance, saved_binding)
    replace_state(instance, (
        {"state_schema_version": int(saved_binding.get("state_schema_version", 1) or 1)}
        if saved_binding else {}
    ))
    event_ledger(instance).clear()


def restore_from_transaction(instance: Any, snapshot: dict[str, Any]) -> None:
    require_writable(instance)
    replace_state(instance, deepcopy(snapshot["ruleset_state"]))
    replace_event_ledger(instance, deepcopy(snapshot["event_ledger"]))


def round_entry_snapshot(instance: Any) -> dict[str, Any]:
    """Judgment-entry record: full state copy, ledger as an append-only mark.

    The ledger only grows inside a round, so its length plus the last batch id
    identify the entry point without persisting a second copy of the ledger.
    """
    ledger = event_ledger(instance)
    last = ledger[-1] if ledger and isinstance(ledger[-1], dict) else {}
    return {
        "state": deepcopy(state(instance)),
        "ledger_length": len(ledger),
        "ledger_last_batch_id": str(last.get("batch_id") or ""),
    }


def restore_round_entry(instance: Any, entry: Any) -> bool:
    """Roll state and ledger back to a ``round_entry_snapshot``.

    The ledger is truncated only when it still extends the recorded entry;
    if it was replaced meanwhile it is left alone. Returns whether the ledger
    was rewound (state is always restored for a well-formed entry).
    """
    if not isinstance(entry, dict) or not isinstance(entry.get("state"), dict):
        return False
    require_writable(instance)
    replace_state(instance, deepcopy(entry["state"]))
    length = entry.get("ledger_length")
    ledger = event_ledger(instance)
    if type(length) is not int or length < 0 or length > len(ledger):
        return False
    # With an empty entry ledger there is no marker to distinguish an
    # append-only extension from a ledger that was replaced wholesale.  Keep
    # the current ledger rather than clearing unrelated events; the caller
    # still restores the ruleset state and logs the ambiguous ledger.
    if length == 0 and ledger:
        return False
    if length:
        last = ledger[length - 1]
        last_id = str(last.get("batch_id") or "") if isinstance(last, dict) else ""
        if last_id != str(entry.get("ledger_last_batch_id") or ""):
            return False
    del ledger[length:]
    return True


SPEC = ModuleStateSpec(name=MODULE_NAME, schema_version=SCHEMA_VERSION, fresh=fresh, ensure=ensure)
register_module_state(SPEC)


def register_round_lifecycle(owner: str, *, begin, commit, abort, rewind) -> None:
    """Register a ruleset owner's transaction callbacks through the module boundary."""
    from src.engine import module_hooks

    module_hooks.register(module_hooks.ROUND_PROCESSING_BEGIN, owner, begin)
    module_hooks.register(module_hooks.ROUND_COMMIT, owner, commit)
    module_hooks.register(module_hooks.ROUND_ABORT, owner, abort)
    module_hooks.register(module_hooks.ROUND_REWIND_RESTORE, owner, rewind)

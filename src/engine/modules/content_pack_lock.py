"""Lazy per-save content-pack baseline lock (L5d1 minimal read-only lock).

The slot under ``instance.modules['content_pack_lock']`` is NOT an eager
``ModuleStateSpec`` (mirroring ``mechanics_state.py``): eager specs insert a key
into every save. Missing slot = unstamped save. Allowed hook answers are always
``None`` so ``module_hooks.ask`` never short-circuits later write-gate modules.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
import hashlib
import json
import logging
from typing import Any

from src.engine import module_hooks

logger = logging.getLogger("trpg")

MODULE_NAME = "content_pack_lock"
SCHEMA_VERSION = 1

# Provider: (instance, pids | None) -> {pid: {"version": str, "digest": str}}.
# pids=None returns the stamp-domain candidates; a set asks current enabled rows
# for exactly those pids (bypassing domain filters for baseline comparison).
_InventoryProvider = Callable[[Any, set[str] | None], Mapping[str, Mapping[str, Any]] | None]
_DriftProvider = Callable[[Any, set[str]], list[dict[str, Any]]]
_CompositionChecker = Callable[[Any, set[str] | None], str]
_inventory_provider: _InventoryProvider | None = None
_environment_drift_provider: _DriftProvider | None = None
_composition_checker: _CompositionChecker | None = None
_SelectionGuard = Callable[[Any], Mapping[str, Any]]
_selection_guard: _SelectionGuard | None = None


def set_selection_guard_provider(provider: _SelectionGuard | None) -> None:
    """Register the optional explicit-selection consistency guard (injected by module_selection)."""

    global _selection_guard
    _selection_guard = provider


def _selection_state(instance: Any) -> Mapping[str, Any] | None:
    if _selection_guard is not None:
        return _selection_guard(instance)
    # Fail-closed fallback if the selection guard DI was never registered:
    # raw selection/lock-marker evidence must not silently revert to legacy.
    modules = getattr(instance, "modules", None)
    if isinstance(modules, Mapping):
        lock_slot = modules.get(MODULE_NAME)
        if "module_selection" in modules or (isinstance(lock_slot, Mapping) and "selection_digest" in lock_slot):
            return {
                "mode": "protected_invalid", "locked": True, "present": True,
                "reasons": ["selection_guard_unavailable"], "selected_ids": [],
            }
    return None


def set_inventory_provider(provider: _InventoryProvider | None) -> None:
    global _inventory_provider
    _inventory_provider = provider


def set_environment_drift_provider(provider: _DriftProvider | None) -> None:
    global _environment_drift_provider
    _environment_drift_provider = provider


def set_composition_checker(provider: _CompositionChecker | None) -> None:
    """Register an optional read-only composition-health checker ``(instance, pids | None) -> error``."""

    global _composition_checker
    _composition_checker = provider


def get_inventory_provider() -> _InventoryProvider | None:
    return _inventory_provider


def get_composition_checker() -> _CompositionChecker | None:
    return _composition_checker


def _save_runtime_id(instance: Any) -> str:
    from src.engine.modules.ruleset_runtime import bound_runtime_id

    return bound_runtime_id(instance)


def _digest_json(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def fingerprint_of_packages(packages: Mapping[str, Any]) -> str:
    return _digest_json(packages)


def _normalize_packages(entries: Any) -> dict[str, dict[str, str]]:
    if not isinstance(entries, Mapping):
        return {}
    out: dict[str, dict[str, str]] = {}
    for key, item in entries.items():
        if not isinstance(key, str) or not key or not isinstance(item, Mapping):
            continue
        version, digest = item.get("version"), item.get("digest")
        if isinstance(version, str) and isinstance(digest, str) and digest.startswith("sha256:"):
            out[key] = {"version": version, "digest": digest}
    return out


def _valid_stamp(raw: Any) -> bool:
    if not isinstance(raw, dict) or type(raw.get("schema_version")) is not int or raw["schema_version"] != SCHEMA_VERSION:
        return False
    pkgs = raw.get("packages")
    norm = _normalize_packages(pkgs)
    return bool(norm) and isinstance(pkgs, Mapping) and len(norm) == len(pkgs)


def _raw_slot(instance: Any) -> Any:
    modules = getattr(instance, "modules", None)
    return modules.get(MODULE_NAME) if isinstance(modules, dict) else None


def _inventory_diffs(
    instance: Any,
    packages: Mapping[str, Mapping[str, str]],
) -> list[dict[str, Any]]:
    """Compare stamped entries against enabled inventory (fail closed on error)."""

    provider = _inventory_provider
    if provider is None:
        return [
            {"id": pid, "change": "not_enabled", "expected_version": entry["version"]}
            for pid, entry in sorted(packages.items())
        ]
    try:
        current = provider(instance, set(packages)) or {}
    except Exception as exc:
        logger.warning("content pack lock inventory failed (%s); keeping save read-only", exc)
        return [{"id": "", "change": "inventory_unavailable"}]
    diffs: list[dict[str, Any]] = []
    for pid, expected in sorted(packages.items()):
        cur = current.get(pid) if isinstance(current, Mapping) else None
        if not isinstance(cur, Mapping):
            diffs.append({"id": pid, "change": "not_enabled", "expected_version": expected["version"]})
            continue
        cur_version = str(cur.get("version") or "")
        if cur_version != expected["version"] or cur.get("digest") != expected["digest"]:
            diffs.append({
                "id": pid,
                "change": "version_changed" if cur_version != expected["version"] else "digest_changed",
                "expected_version": expected["version"], "actual_version": cur_version,
            })
    return diffs


def evaluate(instance: Any) -> dict[str, Any]:
    """Pure read-only status of the save's content-pack lock (never materializes slots).

    When ``module_selection`` evidence exists, delegates write-lock truth to the
    selection guard: half-written/contradictory state locks; a valid explicit
    selection compares only its saved closure baseline and ignores unselected
    global ``patch_added`` drift.  Legacy saves keep the exact original path.
    """

    sel = _selection_state(instance)
    mode = str(sel.get("mode") or "") if sel is not None else ""

    raw = _raw_slot(instance)
    if sel is not None and mode == "protected_invalid":
        reasons = [str(code) for code in (sel.get("reasons") or [])]
        if isinstance(raw, dict) and _valid_stamp(raw):
            fp = fingerprint_of_packages(_normalize_packages(raw["packages"]))
        elif raw is not None:
            fp = _digest_json(raw)
        else:
            # Missing lock slot on a protected save still gets a non-empty,
            # deterministic stale-guard fingerprint bound to the record digest
            # so an explicit GM recovery can re-bind the missing lock.
            fp = _digest_json({
                "missing_lock": True,
                "record_digest": str(sel.get("record_digest") or ""),
                "reasons": reasons,
            })
        return {
            "stamped": raw is not None, "locked": True, "stamp_fingerprint": fp,
            "diffs": [{"id": "", "change": code} for code in reasons[:16]],
            "module_selection": {"mode": "protected_invalid", "reasons": reasons},
        }
    if raw is None:
        return {"stamped": False, "locked": False, "stamp_fingerprint": "", "diffs": []}
    if not _valid_stamp(raw):
        return {
            "stamped": True, "locked": True, "stamp_fingerprint": _digest_json(raw),
            "diffs": [{"id": "", "change": "stamp_invalid"}],
        }
    packages = _normalize_packages(raw["packages"])
    fingerprint = fingerprint_of_packages(packages)
    diffs = _inventory_diffs(instance, packages)
    if sel is not None and mode == "explicit":
        # Scoped drift provider handles scoped composition; ignore any global
        # patch_added additions outside this game's selection.
        if _environment_drift_provider is not None:
            try:
                extra_diffs = _environment_drift_provider(instance, set(packages)) or []
                for item in extra_diffs:
                    if isinstance(item, Mapping) and item.get("change") != "patch_added":
                        diffs.append(dict(item))
            except Exception as exc:
                logger.warning("explicit content pack drift check failed (%s); keeping save read-only", exc)
                diffs.append({"id": "", "change": "inventory_unavailable"})
        return {
            "stamped": True, "locked": bool(diffs), "stamp_fingerprint": fingerprint,
            "diffs": diffs,
            "module_selection": {
                "mode": "explicit",
                "selected_ids": list(sel.get("selected_ids") or []),
                "requested": list(sel.get("requested") or []),
                "runtime_id": str(sel.get("runtime_id") or ""),
            },
        }
    if _environment_drift_provider is not None:
        try:
            extra_diffs = _environment_drift_provider(instance, set(packages)) or []
            for item in extra_diffs:
                if isinstance(item, Mapping):
                    diffs.append(dict(item))
        except Exception as exc:
            logger.warning("content pack lock drift check failed (%s); keeping save read-only", exc)
            diffs.append({"id": "", "change": "inventory_unavailable"})
    return {"stamped": True, "locked": bool(diffs), "stamp_fingerprint": fingerprint, "diffs": diffs}


def rebase_lock(
    instance: Any,
    packages: Mapping[str, Any],
    runtime_id: str = "",
    *,
    selection_digest: str = "",
) -> str:
    """Atomically replace the stamp baseline in memory; returns the new fingerprint."""

    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        return ""
    pkgs = _normalize_packages(packages)
    if not pkgs:
        modules.pop(MODULE_NAME, None)
        return ""
    fingerprint = fingerprint_of_packages(pkgs)
    slot: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "stamp_fingerprint": fingerprint,
        "runtime_id": str(runtime_id or _save_runtime_id(instance) or ""), "packages": pkgs,
    }
    if selection_digest:
        slot["selection_digest"] = str(selection_digest)
    modules[MODULE_NAME] = slot
    return fingerprint


def _write_allowed(instance: Any) -> bool | None:
    """Pure read-only write admission; never materializes or mutates save state."""

    sel = _selection_state(instance)
    if _raw_slot(instance) is None and not (sel and sel.get("present")):
        return None
    return False if evaluate(instance)["locked"] else None


def ensure_stamped(instance: Any) -> None:
    """Stamp an unstamped save right before an authoritative non-admin persist."""

    sel = _selection_state(instance)
    if sel and sel.get("present"):
        # Never stamp or overwrite an explicit or half-written explicit save.
        return
    if _raw_slot(instance) is not None or _inventory_provider is None:
        return
    pkgs = _normalize_packages(_inventory_provider(instance, None) or {})
    if pkgs:
        rebase_lock(instance, pkgs, _save_runtime_id(instance))


def _preflight_inventory(instance: Any) -> None:
    """Fail closed before reset / new-run if the inventory provider is unavailable."""

    sel = _selection_state(instance)
    if sel and sel.get("locked"):
        raise RuntimeError("module selection state is inconsistent before reset/new-run")
    if sel and sel.get("mode") == "explicit":
        if _inventory_provider is None:
            raise RuntimeError("content pack lock inventory provider unavailable")
        selected = {str(pid) for pid in (sel.get("selected_ids") or ())}
        available = _inventory_provider(instance, selected) or {}
        if not isinstance(available, Mapping) or not selected.issubset({str(k) for k in available}):
            raise RuntimeError("selected content packages unavailable before reset/new-run")
        return
    if _inventory_provider is None:
        if _raw_slot(instance) is not None:
            raise RuntimeError("content pack lock inventory provider unavailable")
        return
    _inventory_provider(instance, None)


def _restamp_current(instance: Any) -> None:
    sel = _selection_state(instance)
    if sel and sel.get("locked"):
        # Fail closed even when a caller bypasses INSTANCE_RESET_PREFLIGHT.
        raise RuntimeError("module selection state is inconsistent before reset/new-run")
    if sel and sel.get("present"):
        # Reset / inherited new run keeps the explicit selection and its lock;
        # never rebind an explicit save to the global enabled set.
        return
    if _inventory_provider is None:
        if _raw_slot(instance) is not None:
            raise RuntimeError("content pack lock inventory provider unavailable")
        return
    pkgs = _normalize_packages(_inventory_provider(instance, None) or {})
    rebase_lock(instance, pkgs, _save_runtime_id(instance))


def _instance_reset(instance: Any) -> None:
    _restamp_current(instance)


def _instance_new_run(candidate: Any, _source: Any = None) -> None:
    if _source is not None:
        src_sel = _selection_state(_source)
        if src_sel and src_sel.get("locked"):
            # Never launder a half-written source into a clean candidate even if
            # a caller skipped INSTANCE_NEW_RUN_PREFLIGHT.
            raise RuntimeError("module selection state is inconsistent before new-run")
        if src_sel and src_sel.get("mode") == "explicit":
            src_modules = getattr(_source, "modules", None)
            cand_modules = getattr(candidate, "modules", None)
            if not isinstance(src_modules, dict) or not isinstance(cand_modules, dict):
                raise RuntimeError("module state container unavailable for explicit new-run")
            pair = (src_modules.get("module_selection"), src_modules.get(MODULE_NAME))
            if not isinstance(pair[0], dict) or not isinstance(pair[1], dict):
                raise RuntimeError("explicit selection pair missing on source before new-run")
            cand_modules["module_selection"] = deepcopy(pair[0])
            cand_modules[MODULE_NAME] = deepcopy(pair[1])
            return
    _restamp_current(candidate)


module_hooks.register(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, MODULE_NAME, _write_allowed)
module_hooks.register(module_hooks.SAVE_BEFORE_PERSIST, MODULE_NAME, ensure_stamped)
module_hooks.register(module_hooks.INSTANCE_RESET_PREFLIGHT, MODULE_NAME, _preflight_inventory)
module_hooks.register(module_hooks.INSTANCE_NEW_RUN_PREFLIGHT, MODULE_NAME, _preflight_inventory)
module_hooks.register(module_hooks.INSTANCE_RESET, MODULE_NAME, _instance_reset)
module_hooks.register(module_hooks.INSTANCE_NEW_RUN, MODULE_NAME, _instance_new_run)

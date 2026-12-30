"""Lazy per-save content-pack baseline lock (L5d1 minimal read-only lock).

The slot under ``instance.modules['content_pack_lock']`` is NOT an eager
``ModuleStateSpec`` (mirroring ``mechanics_state.py``): eager specs insert a key
into every save. Missing slot = unstamped save. Allowed hook answers are always
``None`` so ``module_hooks.ask`` never short-circuits later write-gate modules.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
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
_InventoryProvider = Callable[[Any, set[str] | None], Mapping[str, Mapping[str, Any]]]
_DriftProvider = Callable[[Any, set[str]], list[dict[str, Any]]]
_inventory_provider: _InventoryProvider | None = None
_environment_drift_provider: _DriftProvider | None = None


def set_inventory_provider(provider: _InventoryProvider | None) -> None:
    global _inventory_provider
    _inventory_provider = provider


def set_environment_drift_provider(provider: _DriftProvider | None) -> None:
    global _environment_drift_provider
    _environment_drift_provider = provider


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


def evaluate(instance: Any) -> dict[str, Any]:
    """Pure read-only status of the save's content-pack lock (never materializes slots)."""

    raw = _raw_slot(instance)
    if raw is None:
        return {"stamped": False, "locked": False, "stamp_fingerprint": "", "diffs": []}
    if not _valid_stamp(raw):
        return {
            "stamped": True, "locked": True, "stamp_fingerprint": _digest_json(raw),
            "diffs": [{"id": "", "change": "stamp_invalid"}],
        }
    packages = _normalize_packages(raw["packages"])
    fingerprint = fingerprint_of_packages(packages)
    provider = _inventory_provider
    if provider is None:
        return {
            "stamped": True, "locked": True, "stamp_fingerprint": fingerprint,
            "diffs": [
                {"id": pid, "change": "not_enabled", "expected_version": entry["version"]}
                for pid, entry in sorted(packages.items())
            ],
        }
    try:
        current = provider(instance, set(packages)) or {}
    except Exception as exc:
        logger.warning("content pack lock inventory failed (%s); keeping save read-only", exc)
        return {
            "stamped": True, "locked": True, "stamp_fingerprint": fingerprint,
            "diffs": [{"id": "", "change": "inventory_unavailable"}],
        }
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


def rebase_lock(instance: Any, packages: Mapping[str, Any], runtime_id: str = "") -> str:
    """Atomically replace the stamp baseline in memory; returns the new fingerprint."""

    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        return ""
    pkgs = _normalize_packages(packages)
    if not pkgs:
        modules.pop(MODULE_NAME, None)
        return ""
    fingerprint = fingerprint_of_packages(pkgs)
    modules[MODULE_NAME] = {
        "schema_version": SCHEMA_VERSION, "stamp_fingerprint": fingerprint,
        "runtime_id": str(runtime_id or _save_runtime_id(instance) or ""), "packages": pkgs,
    }
    return fingerprint


def _write_allowed(instance: Any) -> bool | None:
    """Pure read-only write admission; never materializes or mutates save state."""

    if _raw_slot(instance) is None:
        return None
    return False if evaluate(instance)["locked"] else None


def ensure_stamped(instance: Any) -> None:
    """Stamp an unstamped save right before an authoritative non-admin persist."""

    if _raw_slot(instance) is not None or _inventory_provider is None:
        return
    pkgs = _normalize_packages(_inventory_provider(instance, None) or {})
    if pkgs:
        rebase_lock(instance, pkgs, _save_runtime_id(instance))


def _preflight_inventory(instance: Any) -> None:
    """Fail closed before reset / new-run if the inventory provider is unavailable."""

    if _inventory_provider is None:
        if _raw_slot(instance) is not None:
            raise RuntimeError("content pack lock inventory provider unavailable")
        return
    _inventory_provider(instance, None)


def _restamp_current(instance: Any) -> None:
    if _inventory_provider is None:
        if _raw_slot(instance) is not None:
            raise RuntimeError("content pack lock inventory provider unavailable")
        return
    pkgs = _normalize_packages(_inventory_provider(instance, None) or {})
    rebase_lock(instance, pkgs, _save_runtime_id(instance))


def _instance_reset(instance: Any) -> None:
    _restamp_current(instance)


def _instance_new_run(candidate: Any, _source: Any = None) -> None:
    _restamp_current(candidate)


module_hooks.register(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, MODULE_NAME, _write_allowed)
module_hooks.register(module_hooks.SAVE_BEFORE_PERSIST, MODULE_NAME, ensure_stamped)
module_hooks.register(module_hooks.INSTANCE_RESET_PREFLIGHT, MODULE_NAME, _preflight_inventory)
module_hooks.register(module_hooks.INSTANCE_NEW_RUN_PREFLIGHT, MODULE_NAME, _preflight_inventory)
module_hooks.register(module_hooks.INSTANCE_RESET, MODULE_NAME, _instance_reset)
module_hooks.register(module_hooks.INSTANCE_NEW_RUN, MODULE_NAME, _instance_new_run)

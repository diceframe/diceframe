"""Rule-semantic content-pack inventory, digest and GM re-stamp for L5d1."""
from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping
import hashlib
import json
from pathlib import Path
from typing import Any

from src.engine.modules import content_pack_lock as lock_mod
from src.localization.messages import t

_SEMANTIC_BLOCK_KINDS = frozenset({"definition_patch", "mechanics", "content"})
_DIGEST_CACHE: dict[tuple[Any, ...], list[list[str]]] = {}
_service_get_runtimes: Callable[[], Iterable[Any]] | None = None
_service_default_rt: Callable[[], str] | None = None


def clear_digest_cache() -> None:
    _DIGEST_CACHE.clear()


def _ruleset_reqs(manifest: Mapping[str, Any]) -> list[str]:
    req = manifest.get("requires")
    items: Any = req.get("rulesets") if isinstance(req, Mapping) else (req if isinstance(req, list) else [])
    if not isinstance(items, list):
        return []
    out: list[str] = []
    for item in items:
        if isinstance(item, Mapping) and item.get("id"):
            out.append(str(item["id"]))
        elif isinstance(item, str) and item:
            out.append(item)
    return out


def _runtime_enabled(rt: Any) -> bool:
    manifest = getattr(rt, "manifest", None)
    if not isinstance(manifest, Mapping) or manifest.get("plugin_type") != "content-pack":
        return False
    if str(getattr(rt, "status", "") or "") in {"disabled", "failed"}:
        return False
    config = getattr(rt, "config", None)
    return not (isinstance(config, Mapping) and config.get("enabled") is False)


def _data_files_for_digest(runtime: Any, manifest: Mapping[str, Any]) -> list[tuple[str, Path]]:
    """Collect sorted (relpath, path) for rule-data JSON files inside package root."""

    root = Path(getattr(runtime, "directory", "") or ".").resolve()
    cat_base = Path(getattr(runtime, "ruleset_catalogs_root", None) or root)
    adv_base = getattr(runtime, "adventure_packages_root", None)
    pairs: list[tuple[Path, str]] = []
    for d in (manifest.get("ruleset_catalogs") or ()) if isinstance(manifest.get("ruleset_catalogs"), list) else ():
        if isinstance(d, str):
            pairs.append((cat_base, d))
    for d in (getattr(runtime, "ruleset_catalog_directories", None) or ()):
        if isinstance(d, str):
            pairs.append((cat_base, d))
    if adv_base is not None:
        for d in (getattr(runtime, "adventure_package_directories", None) or ()):
            if isinstance(d, str):
                pairs.append((Path(adv_base), d))
    for entry in manifest.get("declared_contributions") or ():
        if isinstance(entry, Mapping) and entry.get("kind") == "content" and isinstance(entry.get("directory"), str):
            pairs.append((root, str(entry["directory"])))

    by_rel: dict[str, Path] = {}
    for base, subdir in pairs:
        try:
            base_r = base.resolve()
            target = (base_r / subdir).resolve()
            target.relative_to(base_r)
        except (OSError, ValueError):
            continue
        if not target.is_dir():
            continue
        for path in target.glob("*.json"):
            try:
                rp = path.resolve()
                by_rel[rp.relative_to(root).as_posix()] = rp
            except (OSError, ValueError):
                continue  # Skip symlinks or paths escaping package root.
    return sorted(by_rel.items())


def _semantic_file_hashes(runtime: Any, manifest: Mapping[str, Any]) -> list[list[str]]:
    root = Path(getattr(runtime, "directory", "") or ".").resolve()
    files = _data_files_for_digest(runtime, manifest)
    stat_sig: list[tuple[str, int, int]] = []
    for rel, path in files:
        try:
            st = path.stat()
            stat_sig.append((rel, st.st_mtime_ns, st.st_size))
        except OSError:
            stat_sig.append((rel, -1, -1))
    key = (str(root), id(runtime), tuple(stat_sig))
    cached = _DIGEST_CACHE.get(key)
    if cached is not None:
        return cached
    rows: list[list[str]] = []
    for rel, path in files:
        try:
            rows.append([rel, hashlib.sha256(path.read_bytes()).hexdigest()])
        except OSError:
            continue
    if len(_DIGEST_CACHE) > 512:
        _DIGEST_CACHE.clear()
    _DIGEST_CACHE[key] = rows
    return rows


def package_semantic_digest(runtime: Any, *, manifest: Mapping[str, Any] | None = None) -> str:
    """Digest of rule-semantic data only (ignores README, locales and views blocks)."""

    m = dict(manifest if manifest is not None else (getattr(runtime, "manifest", None) or {}))
    blocks = [
        entry for entry in (m.get("declared_contributions") or ())
        if isinstance(entry, Mapping) and entry.get("kind") in _SEMANTIC_BLOCK_KINDS
    ]
    payload = {
        "version": str(m.get("version") or ""), "ruleset_catalogs": m.get("ruleset_catalogs"),
        "blocks": blocks, "files": _semantic_file_hashes(runtime, m),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def _ref_from_module(ref: Any, pid: str) -> bool:
    return isinstance(ref, Mapping) and str(ref.get("source_id") or "") == pid and str(ref.get("source_kind") or "") in {"module", "plugin"}


def content_pack_applies_to_save(rt: Any, instance: Any, save_rt: str, default_rt: str) -> bool:
    manifest = dict(getattr(rt, "manifest", None) or {})
    pid = str(manifest.get("id") or "")
    binding = getattr(instance, "adventure_binding", None)
    if isinstance(binding, Mapping) and binding.get("source_kind") == "plugin" and binding.get("source_id") == pid:
        return True
    raw_modules = getattr(instance, "modules", None)
    modules = raw_modules if isinstance(raw_modules, Mapping) else {}
    cb_raw = modules.get("content_binding")
    cb = cb_raw if isinstance(cb_raw, Mapping) else {}
    if _ref_from_module(cb.get("world_ref"), pid):
        return True
    raw_refs = cb.get("book_refs")
    refs = raw_refs if isinstance(raw_refs, list) else []
    if any(_ref_from_module(ref, pid) for ref in refs):
        return True
    mech_raw = modules.get("mechanics")
    if isinstance(mech_raw, Mapping) and pid in mech_raw:
        return True

    reqs = _ruleset_reqs(manifest)
    if reqs:
        return bool(save_rt) and save_rt in reqs
    # Ruleset-neutral manifest: include only when catalogs or patches target this runtime.
    if (manifest.get("ruleset_catalogs") or getattr(rt, "ruleset_catalog_directories", ())) and save_rt and save_rt == default_rt:
        return True
    raw_contribs = manifest.get("declared_contributions")
    for entry in (raw_contribs if isinstance(raw_contribs, list) else []):
        if not isinstance(entry, Mapping) or entry.get("kind") != "definition_patch":
            continue
        raw_target = entry.get("target")
        target: Mapping[str, Any] = raw_target if isinstance(raw_target, Mapping) else {}
        if target.get("scope") == "host" or (target.get("scope") == "ruleset" and save_rt and target.get("runtime_id") == save_rt):
            return True
    return False


def candidate_entries(
    runtimes: Iterable[Any],
    instance: Any,
    default_runtime_id: str,
    pids: set[str] | None = None,
) -> dict[str, dict[str, str]]:
    from src.engine.modules.ruleset_runtime import bound_runtime_id

    save_rt = bound_runtime_id(instance)
    out: dict[str, dict[str, str]] = {}
    for rt in runtimes:
        if not _runtime_enabled(rt):
            continue
        manifest = getattr(rt, "manifest", None) or {}
        pid = str(manifest.get("id") or "")
        if not pid or (pids is not None and pid not in pids):
            continue
        if pids is None and not content_pack_applies_to_save(rt, instance, save_rt, default_runtime_id):
            continue
        out[pid] = {"version": str(manifest.get("version") or ""), "digest": package_semantic_digest(rt)}
    return out


def setup_content_pack_lock(
    get_runtimes: Callable[[], Iterable[Any]],
    default_runtime_id_provider: Callable[[], str],
) -> None:
    global _service_get_runtimes, _service_default_rt
    _service_get_runtimes, _service_default_rt = get_runtimes, default_runtime_id_provider

    def _provider(instance: Any, pids: set[str] | None = None) -> Mapping[str, Mapping[str, str]]:
        return candidate_entries(
            tuple(get_runtimes() or ()), instance, str(default_runtime_id_provider() or ""), pids=pids,
        )

    lock_mod.set_inventory_provider(_provider)


async def restamp_game_lock(
    instance: Any,
    save_instance: Callable[[Any], Awaitable[None]],
    expected_fingerprint: str,
) -> tuple[int, dict[str, Any]]:
    """GM-only atomic baseline re-stamp; caller must enforce GM authorization."""

    from src.engine.modules.ruleset_runtime import bound_runtime_id

    async with instance.authoritative_write(administrative=True) as entered:
        if not entered:
            return 409, {
                "ok": False, "error_code": "RUN_READ_ONLY",
                "error": t("webui.run_write_admission.run_read_only"),
            }
        current = lock_mod.evaluate(instance)
        if not expected_fingerprint or current["stamp_fingerprint"] != expected_fingerprint:
            return 409, {
                "ok": False, "error_code": "STALE_GUARD",
                "error": t("webui.services.content_pack_lock.stale_fingerprint"),
            }
        entries: dict[str, Any] = {}
        if _service_get_runtimes is not None and _service_default_rt is not None:
            entries = candidate_entries(
                tuple(_service_get_runtimes() or ()), instance, str(_service_default_rt() or ""), pids=None,
            )
        new_fp = lock_mod.rebase_lock(instance, entries, bound_runtime_id(instance))
        await save_instance(instance)
    return 200, {"ok": True, "locked": False, "stamp_fingerprint": new_fp}

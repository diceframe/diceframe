"""Rule-semantic content-pack inventory, digest and GM re-stamp for L5d1."""
from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from typing import Any

from src.engine.game_state import GameState
from src.engine.module_state import ModuleStateError
from src.engine.modules import content_pack_lock as lock_mod, module_selection as sel_mod, run_finale
from src.localization.messages import t
from src.plugin_host.requirements import parse_ruleset_runtime_declaration
from src.webui.services import runtime_lock_digest

_SEMANTIC_BLOCK_KINDS = frozenset({"definition_patch", "mechanics", "content"})
_SEMANTIC_CONTRIBUTE_FIELDS = frozenset({
    "rules", "world_templates", "worlds", "lorebooks", "adventure_resources",
    "character_templates", "characters", "npcs", "npc", "items", "spells",
    "classes", "map_definitions", "map_locations",
})
_DIGEST_CACHE: dict[tuple[Any, ...], list[list[str]]] = {}
_COMPOSITION_HEALTH_CACHE: dict[tuple[Any, ...], str] = {}
_service_get_runtimes: Callable[[], Iterable[Any]] | None = None
_service_all_runtimes: Callable[[], Iterable[Any]] | None = None
_service_default_rt: Callable[[], str] | None = None
_service_revision_provider: Callable[[], Any] | None = None
_service_composition_checker: Callable[[tuple[Any, ...], str, str], str] | None = None


def clear_digest_cache() -> None:
    _DIGEST_CACHE.clear()
    _COMPOSITION_HEALTH_CACHE.clear()
    runtime_lock_digest.clear_digest_cache()


def _current_revision() -> Any:
    if _service_revision_provider is None:
        return None
    try:
        return _service_revision_provider()
    except Exception:
        return None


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


def _ruleset_runtime_enabled(rt: Any) -> bool:
    manifest = getattr(rt, "manifest", None)
    if not isinstance(manifest, Mapping) or manifest.get("plugin_type") != "ruleset-runtime":
        return False
    if str(getattr(rt, "status", "") or "") in {"disabled", "failed"}:
        return False
    config = getattr(rt, "config", None)
    # Registration requires a truthy config.enabled; stay aligned with it.
    return bool(isinstance(config, Mapping) and config.get("enabled"))


def _ruleset_runtime_entry(
    rt: Any, manifest: Mapping[str, Any], save_rt: str,
) -> dict[str, str] | None:
    try:
        declaration = parse_ruleset_runtime_declaration(manifest)
    except ValueError:
        return None
    if not save_rt or declaration["runtime_id"] != save_rt:
        return None
    digest = runtime_lock_digest.runtime_semantic_digest(
        rt,
        manifest=manifest,
        declaration=declaration,
        base_files=_data_files_for_digest(rt, manifest),
    )
    return {"version": str(manifest.get("version") or ""), "digest": digest}


def _is_locale_path(rel_posix: str) -> bool:
    return "locales" in Path(rel_posix).parts


def _add_root_file(root: Path, path: Path, by_rel: dict[str, Path]) -> None:
    try:
        if path.is_symlink() or not path.is_file():
            return
        rp = path.resolve()
        rel = rp.relative_to(root).as_posix()
    except (OSError, ValueError):
        return
    if not _is_locale_path(rel):
        by_rel[rel] = rp


def _add_json_tree(root: Path, base: Path, subdir: str, by_rel: dict[str, Path]) -> None:
    try:
        base_r = base.resolve()
        target = (base_r / subdir).resolve()
        target.relative_to(base_r)
    except (OSError, ValueError):
        return
    if not target.is_dir():
        return
    for path in target.rglob("*.json"):
        _add_root_file(root, path, by_rel)


def _collect_contribute_files(root: Path, manifest: Mapping[str, Any], by_rel: dict[str, Path]) -> None:
    contributes = manifest.get("contributes")
    if not isinstance(contributes, Mapping):
        return
    for field, raw_value in contributes.items():
        if str(field) not in _SEMANTIC_CONTRIBUTE_FIELDS:
            continue
        patterns = raw_value if isinstance(raw_value, list) else [raw_value]
        for pattern in patterns:
            if not isinstance(pattern, str) or not pattern.strip():
                continue
            normalized = pattern.strip().replace("\\", "/")
            candidate = Path(normalized)
            if candidate.is_absolute() or any(part in ("..", "") for part in candidate.parts):
                continue
            try:
                matches = sorted(root.glob(normalized))
            except (OSError, ValueError):
                continue
            for match in matches:
                if match.is_dir() and not match.is_symlink():
                    for path in match.rglob("*.json"):
                        _add_root_file(root, path, by_rel)
                else:
                    _add_root_file(root, match, by_rel)


def _data_files_for_digest(runtime: Any, manifest: Mapping[str, Any]) -> list[tuple[str, Path]]:
    """Collect sorted (relpath, path) for rule-semantic files inside package root."""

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
    else:
        for d in (manifest.get("adventure_packages") or ()) if isinstance(manifest.get("adventure_packages"), list) else ():
            if isinstance(d, str):
                pairs.append((root, d))

    by_rel: dict[str, Path] = {}
    for entry in manifest.get("declared_contributions") or ():
        if not isinstance(entry, Mapping):
            continue
        kind = entry.get("kind")
        if kind == "content" and isinstance(entry.get("directory"), str):
            pairs.append((root, str(entry["directory"])))
        elif kind == "mechanics" and isinstance(entry.get("entry"), str):
            rel_entry = str(entry["entry"]).strip().replace("\\", "/")
            cand = Path(rel_entry)
            if rel_entry and not cand.is_absolute() and ".." not in cand.parts:
                _add_root_file(root, root / cand, by_rel)

    for base, subdir in pairs:
        _add_json_tree(root, base, subdir, by_rel)
    _collect_contribute_files(root, manifest, by_rel)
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
    key = (str(root), id(runtime), _current_revision(), str(manifest.get("version") or ""), tuple(stat_sig))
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
    raw_contributes = m.get("contributes")
    semantic_contributes = (
        {str(k): raw_contributes[k] for k in sorted(raw_contributes) if str(k) in _SEMANTIC_CONTRIBUTE_FIELDS}
        if isinstance(raw_contributes, Mapping)
        else {}
    )
    payload = {
        "version": str(m.get("version") or ""), "ruleset_catalogs": m.get("ruleset_catalogs"),
        "contributes": semantic_contributes,
        "blocks": blocks, "files": _semantic_file_hashes(runtime, m),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def _ref_from_module(ref: Any, pid: str) -> bool:
    return isinstance(ref, Mapping) and str(ref.get("source_id") or "") == pid and str(ref.get("source_kind") or "") in {"module", "plugin"}


def _target_matches_save(target: Any, save_rt: str) -> bool:
    if not isinstance(target, Mapping):
        return False
    scope = target.get("scope")
    return scope == "host" or (scope == "ruleset" and bool(save_rt) and target.get("runtime_id") == save_rt)


def _has_applicable_definition_patch(rt: Any, save_rt: str) -> bool:
    manifest = getattr(rt, "manifest", None)
    if not isinstance(manifest, Mapping):
        return False
    raw_contribs = manifest.get("declared_contributions")
    for entry in (raw_contribs if isinstance(raw_contribs, list) else []):
        if isinstance(entry, Mapping) and entry.get("kind") == "definition_patch":
            if _target_matches_save(entry.get("target"), save_rt):
                return True
    return False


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
    if reqs and save_rt and save_rt in reqs:
        return True

    # Declared contributions may target host or this ruleset even when requires.rulesets differs.
    raw_contribs = manifest.get("declared_contributions")
    for entry in (raw_contribs if isinstance(raw_contribs, list) else []):
        if not isinstance(entry, Mapping):
            continue
        kind = entry.get("kind")
        if kind in {"definition_patch", "content", "mechanics"}:
            if _target_matches_save(entry.get("target"), save_rt):
                return True
            if kind == "mechanics" and not isinstance(entry.get("target"), Mapping) and not reqs:
                return True

    if reqs:
        return False
    # Ruleset-neutral legacy catalog pack targets the host's default ruleset runtime.
    return bool(
        (manifest.get("ruleset_catalogs") or getattr(rt, "ruleset_catalog_directories", ()))
        and save_rt
        and save_rt == default_rt
    )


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
        manifest = getattr(rt, "manifest", None) or {}
        if isinstance(manifest, Mapping) and manifest.get("plugin_type") == "ruleset-runtime":
            if not _ruleset_runtime_enabled(rt):
                continue
            pid = str(manifest.get("id") or "")
            if not pid or (pids is not None and pid not in pids):
                continue
            entry = _ruleset_runtime_entry(rt, manifest, save_rt)
            if entry is not None:
                out[pid] = entry
            continue
        if not _runtime_enabled(rt):
            continue
        pid = str(manifest.get("id") or "")
        if not pid or (pids is not None and pid not in pids):
            continue
        if pids is None and not content_pack_applies_to_save(rt, instance, save_rt, default_runtime_id):
            continue
        out[pid] = {"version": str(manifest.get("version") or ""), "digest": package_semantic_digest(rt)}
    return out


def _l5b_composition_error(
    runtimes: tuple[Any, ...],
    save_rt: str,
    default_rt: str,
) -> str:
    checker = _service_composition_checker
    if checker is None:
        return ""
    sig = (
        _current_revision(),
        save_rt,
        default_rt,
        tuple(sorted(
            (
                str((getattr(rt, "manifest", {}) or {}).get("id") or ""),
                str((getattr(rt, "manifest", {}) or {}).get("version") or ""),
                str(getattr(rt, "directory", "") or ""),
                _runtime_enabled(rt),
                package_semantic_digest(rt) if _runtime_enabled(rt) else "",
            )
            for rt in runtimes
            if isinstance(getattr(rt, "manifest", None), Mapping)
        )),
    )
    cached = _COMPOSITION_HEALTH_CACHE.get(sig)
    if cached is not None:
        return cached
    try:
        err = str(checker(runtimes, save_rt, default_rt) or "")
    except Exception as exc:
        err = str(exc) or "composition_failed"
    if len(_COMPOSITION_HEALTH_CACHE) > 128:
        _COMPOSITION_HEALTH_CACHE.clear()
    _COMPOSITION_HEALTH_CACHE[sig] = err
    return err


def _has_applicable_rule_contribution(rt: Any, save_rt: str) -> bool:
    """True when an unstamped pack contributes patches, catalogs, or mechanics affecting ``save_rt``."""
    manifest = getattr(rt, "manifest", None)
    if not isinstance(manifest, Mapping):
        return False
    reqs = _ruleset_reqs(manifest)
    ruleset_matches = (not reqs) or (bool(save_rt) and save_rt in reqs)
    raw_contribs = manifest.get("declared_contributions")
    for entry in (raw_contribs if isinstance(raw_contribs, list) else []):
        if not isinstance(entry, Mapping):
            continue
        kind = entry.get("kind")
        if kind == "definition_patch" and _target_matches_save(entry.get("target"), save_rt):
            return True
        if kind == "mechanics":
            target = entry.get("target")
            if target is not None:
                if _target_matches_save(target, save_rt):
                    return True
            elif ruleset_matches:
                return True
    catalogs = manifest.get("ruleset_catalogs")
    if isinstance(catalogs, list) and any(str(item or "").strip() for item in catalogs) and ruleset_matches:
        return True
    if getattr(rt, "ruleset_catalogs_root", None) is not None and bool(getattr(rt, "ruleset_catalog_directories", None)) and ruleset_matches:
        return True
    return False


def _scoped_runtimes(runtimes: tuple[Any, ...], pids: set[str]) -> tuple[Any, ...]:
    out = []
    for rt in runtimes:
        manifest = getattr(rt, "manifest", None) or {}
        if isinstance(manifest, Mapping) and str(manifest.get("id") or "") in pids:
            out.append(rt)
    return tuple(out)


def _environment_drift(instance: Any, stamped_pids: set[str]) -> list[dict[str, Any]]:
    from src.engine.modules.ruleset_runtime import bound_runtime_id

    sel = sel_mod.inspect_selection(instance)
    if sel["mode"] == sel_mod.MODE_PROTECTED_INVALID:
        return [
            {"id": "", "change": code} for code in (sel["reasons"][:8] or ["module_selection_invalid"])
        ]
    if _service_get_runtimes is None or _service_default_rt is None:
        return []
    runtimes = tuple(_service_get_runtimes() or ())
    default_rt = str(_service_default_rt() or "")
    save_rt = bound_runtime_id(instance)
    if sel["mode"] == sel_mod.MODE_EXPLICIT:
        # Explicit scope: composition health is checked only for the saved
        # selection's locked packages (looked up in ALL host plugins so that
        # explicit_games_only candidates resolve), never against global patches.
        all_runtimes = tuple(_service_all_runtimes() or ()) if _service_all_runtimes is not None else runtimes
        comp_err = _l5b_composition_error(_scoped_runtimes(all_runtimes, set(stamped_pids)), save_rt, default_rt)
        return [{"id": "", "change": "composition_failed", "detail": comp_err}] if comp_err else []
    diffs: list[dict[str, Any]] = []
    added_patches: list[tuple[str, str]] = []
    for rt in runtimes:
        if not _runtime_enabled(rt):
            continue
        manifest = getattr(rt, "manifest", None) or {}
        pid = str(manifest.get("id") or "")
        if not pid or pid in stamped_pids:
            continue
        if _has_applicable_rule_contribution(rt, save_rt):
            added_patches.append((pid, str(manifest.get("version") or "")))
    for pid, ver in sorted(added_patches):
        diffs.append({"id": pid, "change": "patch_added", "actual_version": ver})
    comp_err = _l5b_composition_error(runtimes, save_rt, default_rt)
    if comp_err:
        diffs.append({"id": "", "change": "composition_failed", "detail": comp_err})
    return diffs


def setup_content_pack_lock(
    get_runtimes: Callable[[], Iterable[Any]],
    default_runtime_id_provider: Callable[[], str],
    *,
    revision_provider: Callable[[], Any] | None = None,
    composition_health_checker: Callable[[tuple[Any, ...], str, str], str] | None = None,
    get_all_runtimes: Callable[[], Iterable[Any]] | None = None,
) -> None:
    global _service_get_runtimes, _service_all_runtimes, _service_default_rt, _service_revision_provider, _service_composition_checker
    _service_get_runtimes = get_runtimes
    _service_all_runtimes = get_all_runtimes
    _service_default_rt = default_runtime_id_provider
    _service_revision_provider = revision_provider
    _service_composition_checker = composition_health_checker
    clear_digest_cache()

    def _provider(instance: Any, pids: set[str] | None = None) -> Mapping[str, Mapping[str, str]]:
        # pids=None (legacy stamp / legacy impact domain) uses global scope only;
        # pids given (explicit selection domain) looks up those exact pids across
        # all installed host runtimes, including explicit_games_only candidates.
        source = get_all_runtimes if (pids is not None and get_all_runtimes is not None) else get_runtimes
        return candidate_entries(
            tuple(source() or ()), instance, str(default_runtime_id_provider() or ""), pids=pids,
        )

    lock_mod.set_inventory_provider(_provider)
    lock_mod.set_environment_drift_provider(_environment_drift)


async def restamp_game_lock(
    instance: Any,
    save_instance: Callable[[Any], Awaitable[None]],
    expected_fingerprint: str,
    *,
    get_instance: Callable[[], Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    """GM-only atomic baseline re-stamp; caller must enforce GM authorization."""

    from src.engine.modules.ruleset_runtime import bound_runtime_id

    async with instance.authoritative_write(administrative=True) as entered:
        if not entered:
            return 409, {
                "ok": False, "error_code": "RUN_READ_ONLY",
                "error": t("webui.run_write_admission.run_read_only"),
            }
        if get_instance is not None and get_instance() is not instance:
            return 409, {
                "ok": False, "error_code": "STALE_GUARD",
                "error": t("webui.services.content_pack_lock.stale_fingerprint"),
            }
        if instance.state == GameState.ENDED:
            return 409, {
                "ok": False, "error_code": "RUN_ENDED",
                "error": t("webui.run_write_admission.run_read_only"),
            }
        if not run_finale.writable(instance):
            return 409, {
                "ok": False, "error_code": "RUN_READ_ONLY",
                "error": t("webui.run_write_admission.run_read_only"),
            }
        in_flight = getattr(instance, "round_processing_in_flight", None)
        process_lock = getattr(instance, "_process_lock", None)
        if (callable(in_flight) and in_flight()) or (process_lock is not None and process_lock.locked()):
            return 409, {
                "ok": False, "error_code": "ROUND_PROCESSING",
                "error": t("webui.run_write_admission.run_read_only"),
            }
        current = lock_mod.evaluate(instance)
        if not expected_fingerprint or current["stamp_fingerprint"] != expected_fingerprint:
            return 409, {
                "ok": False, "error_code": "STALE_GUARD",
                "error": t("webui.services.content_pack_lock.stale_fingerprint"),
            }
        if _service_get_runtimes is None or _service_default_rt is None:
            return 409, {
                "ok": False, "error_code": "RUN_READ_ONLY",
                "error": t("webui.run_write_admission.run_read_only"),
            }
        runtimes = tuple(_service_get_runtimes() or ())
        default_rt = str(_service_default_rt() or "")
        save_rt = bound_runtime_id(instance)
        sel = sel_mod.inspect_selection(instance)
        modules = getattr(instance, "modules", None)
        if sel["mode"] == sel_mod.MODE_LEGACY:
            comp_err = _l5b_composition_error(runtimes, save_rt, default_rt)
            if comp_err:
                return 409, {
                    "ok": False, "error_code": "RUN_READ_ONLY",
                    "error": t("webui.services.content_pack_lock.run_locked", packs=comp_err),
                }
            entries = candidate_entries(runtimes, instance, default_rt, pids=None)
            had_slot = isinstance(modules, dict) and lock_mod.MODULE_NAME in modules
            old_slot = deepcopy(modules.get(lock_mod.MODULE_NAME)) if had_slot and isinstance(modules, dict) else None
            new_fp = lock_mod.rebase_lock(instance, entries, save_rt)
            try:
                await save_instance(instance)
            except BaseException:
                if isinstance(modules, dict):
                    if had_slot:
                        modules[lock_mod.MODULE_NAME] = old_slot
                    else:
                        modules.pop(lock_mod.MODULE_NAME, None)
                raise
            return 200, {"ok": True, "locked": False, "stamp_fingerprint": new_fp}

        # Explicit / half-written saves: re-stamp ONLY when the saved record
        # itself is self-consistent and runtime-bound. Lookup runs across ALL
        # installed host runtimes so explicit_games_only candidates remain
        # re-verifiable, while never folding unselected global packages in.
        if not isinstance(modules, dict):
            return 409, {
                "ok": False, "error_code": "RUN_READ_ONLY",
                "error": t("webui.services.content_pack_lock.run_locked", packs="module_selection"),
            }
        all_runtimes = tuple(_service_all_runtimes() or ()) if _service_all_runtimes is not None else runtimes
        record = sel_mod.rebindable_record(instance)
        pids = set(record["package_ids"]) if record is not None else set()
        entries = candidate_entries(all_runtimes, instance, default_rt, pids=pids) if record is not None else {}
        comp_err = (
            _l5b_composition_error(_scoped_runtimes(all_runtimes, pids), save_rt, default_rt)
            if record is not None and set(entries) == pids and bool(entries)
            else "selection_not_restampable"
        )
        if record is None or comp_err or not entries or set(entries) != pids:
            reason_text = ",".join(sel["reasons"][:4]) or "module_selection_not_restampable"
            return 409, {
                "ok": False, "error_code": "RUN_READ_ONLY",
                "error": t("webui.services.content_pack_lock.run_locked", packs=reason_text),
            }
        try:
            pair = sel_mod.build_explicit_slots(
                runtime_id=str(record["runtime_id"]),
                requested=list(record["requested"]),
                closure=list(record["closure"]),
                packages=entries,
            )
        except ModuleStateError:
            return 409, {
                "ok": False, "error_code": "RUN_READ_ONLY",
                "error": t("webui.services.content_pack_lock.run_locked", packs="module_selection"),
            }
        names = (sel_mod.MODULE_NAME, lock_mod.MODULE_NAME)
        old_slots = {name: deepcopy(modules.get(name)) for name in names}
        had_slots = {name: name in modules for name in names}
        for name in names:
            modules[name] = deepcopy(pair[name])
        try:
            await save_instance(instance)
        except BaseException:
            for name in names:
                if had_slots[name]:
                    modules[name] = old_slots[name]
                else:
                    modules.pop(name, None)
            raise
        new_fp = str(pair[lock_mod.MODULE_NAME]["stamp_fingerprint"])
    return 200, {"ok": True, "locked": False, "stamp_fingerprint": new_fp}


def repair_preview(instance: Any) -> dict[str, Any]:
    """Pure read-only admin repair preview for one save (never mutates slots)."""

    from src.engine.modules.ruleset_runtime import bound_runtime_id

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
            # Even when lock_mod.evaluate() returned early (missing/invalid lock
            # slot), verify live inventory and scoped composition health so
            # repair_preview() strictly agrees with restamp_game_lock().
            pids = set(record["package_ids"])
            if _service_get_runtimes is None or _service_default_rt is None:
                restamp_blocked_reason = "inventory_unavailable"
                hint = "manual_recovery_required"
            else:
                runtimes = tuple(_service_get_runtimes() or ())
                all_runtimes = tuple(_service_all_runtimes() or ()) if _service_all_runtimes is not None else runtimes
                default_rt = str(_service_default_rt() or "")
                entries = candidate_entries(all_runtimes, instance, default_rt, pids=pids)
                live_missing = sorted(pids - set(entries))
                if live_missing:
                    missing_ids = sorted(set(missing_ids) | set(live_missing))
                    restamp_blocked_reason = "missing_selected_packages"
                    hint = "restore_missing_packs"
                else:
                    live_comp = _l5b_composition_error(_scoped_runtimes(all_runtimes, pids), save_rt, default_rt)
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
        # Legacy stamp_invalid returned early from evaluate() without running
        # composition health; mirror restamp_game_lock()'s check here.
        if _service_get_runtimes is None or _service_default_rt is None:
            restamp_blocked_reason = "inventory_unavailable"
            hint = "manual_recovery_required"
        else:
            runtimes = tuple(_service_get_runtimes() or ())
            default_rt = str(_service_default_rt() or "")
            live_comp = _l5b_composition_error(runtimes, save_rt, default_rt)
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

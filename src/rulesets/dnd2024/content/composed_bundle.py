"""Derived ``LoadedRulesetBundle`` view for L5b-composed monsters, items and spells.

Wraps the spell derived-bundle projection and merges the already-composed
``monster`` and ``item`` records from the same single-composition snapshot so
pricing, scene views and combat/character readers of ``bundle`` agree atomically
with ``content_catalog``. Pure ``load_bundle`` and on-disk SRD files stay
untouched; failures fall back as a whole to the pure SRD bundle with a warning.
"""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import logging
from pathlib import Path
import threading
from typing import Any

from src.engine.module_state import ModuleStateError
from src.rulesets.bundle import LoadedRulesetBundle
from src.rulesets.dnd2024.content.contracts import GROWTH_KINDS
from src.rulesets.dnd2024.content.growth_compose import (
    build_growth_entities,
    growth_grouped_from_sources,
)
from src.rulesets.dnd2024.projections import (
    _COMBAT_CATALOG,
    _COMBAT_CATALOG_VALIDATED,
    _SPELL_CATALOG,
)
from src.rulesets.dnd2024.spells import composed_bundle as _spell_cb

logger = logging.getLogger("trpg")

_BASE_ITEM_NAMES_CACHE_KEY = "dnd2024.base_item_names"
_BUNDLE_CACHE_MAXSIZE = 32
_BUNDLE_CATALOG_KINDS = frozenset({"monster", "item"})
_PROVIDER_CONTENT_KINDS = frozenset({"spell", "monster", "item", *GROWTH_KINDS})


def _rebuild_monster_entities(
    base_mc: Mapping[str, Any], resolved: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    base_rows: dict[str, dict[str, Any]] = {}
    for payload in base_mc.values():
        if not isinstance(payload, Mapping):
            continue
        for entry in payload.get("entries") or []:
            if isinstance(entry, Mapping) and entry.get("id"):
                base_rows[str(entry["id"])] = deepcopy(dict(entry))

    rows: list[dict[str, Any]] = []
    for pid, base_row in base_rows.items():
        if pid in resolved:
            rec = resolved[pid]
            row = {k: deepcopy(v) for k, v in rec.items() if k != "profile_id"}
            row["id"] = pid
            # Keep original SRD provenance when the composed record only carries
            # the normalized ``core:srd`` catalog source label.
            if (
                row.get("source_ref") in (None, "", "core:srd")
                and isinstance(base_row.get("source_ref"), str)
                and base_row["source_ref"]
            ):
                row["source_ref"] = base_row["source_ref"]
            # Sync speeds["walk"] when ``speed`` was set without explicitly updating ``speeds``.
            if "speed" in row and row["speed"] is not None:
                speed_val = int(row["speed"])
                base_speeds = base_row.get("speeds")
                cur_speeds = row.get("speeds")
                if not isinstance(cur_speeds, Mapping):
                    row["speeds"] = {"walk": speed_val}
                elif cur_speeds == base_speeds or "walk" not in cur_speeds:
                    row["speeds"] = {**dict(cur_speeds), "walk": speed_val}
            rows.append(row)
        else:
            row = deepcopy(base_row)
            row["id"] = pid
            rows.append(row)

    for pid in sorted(resolved):
        if pid in base_rows:
            continue
        rec = resolved[pid]
        row = {k: deepcopy(v) for k, v in rec.items() if k != "profile_id"}
        row["id"] = pid
        if "speeds" not in row or not isinstance(row.get("speeds"), Mapping):
            speed_raw = row.get("speed")
            walk = 30 if speed_raw is None else int(speed_raw)
            row["speeds"] = {"walk": walk}
        elif "speed" in row and row["speed"] is not None and "walk" not in row["speeds"]:
            row["speeds"] = {**dict(row["speeds"]), "walk": int(row["speed"])}
        rows.append(row)

    result = {str(k): deepcopy(v) for k, v in base_mc.items() if isinstance(v, Mapping)}
    if not result:
        if rows:
            result["srd_monsters"] = {
                "schema_version": 1,
                "kind": "monster_catalog",
                "id": "srd_monsters",
                "source_ref": "core:srd",
                "automation_level": "deterministic",
                "entries": rows,
            }
        return result
    first_key = "srd_monsters" if "srd_monsters" in result else sorted(result)[0]
    for key in result:
        result[key] = {**result[key], "entries": rows if key == first_key else []}
    return result


def _rebuild_item_entities(
    base_items: Mapping[str, Any],
    resolved: Mapping[str, Mapping[str, Any]] | Iterable[tuple[str, Mapping[str, Any]]],
    *,
    en_base_items: Mapping[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    items: dict[str, dict[str, Any]] = {
        str(k): deepcopy(dict(v)) for k, v in base_items.items() if isinstance(v, Mapping)
    }
    en_defaults = en_base_items if isinstance(en_base_items, Mapping) else items
    ordered_entries = (
        list(resolved.items()) if isinstance(resolved, Mapping) else list(resolved)
    )
    applied_targets: set[str] = set()
    for _item_id, rec in ordered_entries:
        if not isinstance(rec, Mapping):
            continue
        ref = str(rec.get("ruleset_item_ref") or "").strip()
        if not ref or not ref.startswith("item:"):
            continue  # Pure reward wrapper never overwrites or fabricates an equip row.
        target_id = ref.removeprefix("item:").strip()
        if not target_id or target_id not in items or target_id in applied_targets:
            continue
        applied_targets.add(target_id)
        row = deepcopy(items[target_id])
        en_row = en_defaults.get(target_id)
        en_name = str(en_row.get("name") or "") if isinstance(en_row, Mapping) else ""
        en_desc = str(en_row.get("description") or "") if isinstance(en_row, Mapping) else ""
        raw_name = rec.get("name")
        if isinstance(raw_name, str) and raw_name.strip() and raw_name != en_name:
            row["name"] = raw_name
        raw_desc = rec.get("description")
        if isinstance(raw_desc, str) and raw_desc.strip() and raw_desc != en_desc:
            row["description"] = raw_desc
        items[target_id] = row
    return items


def _ordered_item_records(catalog: Any) -> list[tuple[str, Mapping[str, Any]]]:
    sources_fn = getattr(catalog, "sources", None)
    if callable(sources_fn):
        ordered: list[tuple[str, Mapping[str, Any]]] = []
        seen_ids: set[str] = set()
        for source in sources_fn():
            by_id = sorted(
                (str(record_id), rec)
                for (kind, record_id), rec in source.records.items()
                if kind == "item"
            )
            for record_id, rec in by_id:
                if record_id in seen_ids:
                    continue
                seen_ids.add(record_id)
                ordered.append((record_id, rec))
        return ordered
    return list(catalog.records_for("item").items())


def _filter_source_for_bundle(item: Any) -> Any | None:
    if hasattr(item, "label") and hasattr(item, "records"):
        return item
    if isinstance(item, (tuple, list)) and len(item) == 2 and isinstance(item[1], Mapping):
        filtered = {
            str(kind): bucket
            for kind, bucket in item[1].items()
            if str(kind) in _BUNDLE_CATALOG_KINDS and isinstance(bucket, Mapping) and bucket
        }
        if not filtered:
            return None
        return (str(item[0]), filtered)
    return None


def _build_snapshot_catalog(
    module_sources: Iterable[Any],
    core_composed: Iterable[Any] | None,
    *,
    owning_module_id: str = "",
    adventure_source: tuple[str, Mapping[str, Mapping[str, Any]]] | None = None,
) -> Any:
    from src.rulesets.dnd2024.content.catalog import (
        catalog_from_runtime_sources,
        core_catalog_sources,
    )
    from src.rulesets.dnd2024.content.provider import ordered_sources

    chain: list[Any] = []
    if adventure_source is not None and adventure_source[0] and adventure_source[1]:
        filtered_adv = _filter_source_for_bundle(adventure_source)
        if filtered_adv is not None:
            chain.append(filtered_adv)
    raw_mod_core: list[Any] = []
    for item in module_sources or []:
        filtered = _filter_source_for_bundle(item)
        if filtered is not None:
            raw_mod_core.append(filtered)
    if core_composed is not None:
        for item in core_composed:
            filtered = _filter_source_for_bundle(item)
            if filtered is not None:
                raw_mod_core.append(filtered)
    else:
        raw_mod_core.extend(core_catalog_sources())
    chain.extend(ordered_sources(raw_mod_core, owning_module_id=owning_module_id))
    return catalog_from_runtime_sources(chain)


def build_composed_dnd_bundle(
    base_bundle: LoadedRulesetBundle,
    module_sources: Iterable[Any],
    core_composed: Iterable[Any] | None,
    *,
    owning_module_id: str = "",
    adventure_source: tuple[str, Mapping[str, Mapping[str, Any]]] | None = None,
    catalog: Any = None,
    en_base_bundle: LoadedRulesetBundle | None = None,
) -> LoadedRulesetBundle:
    """Return a derived bundle whose spell/monster/item views share one snapshot."""
    composed = _spell_cb.build_composed_spell_bundle(
        base_bundle,
        module_sources,
        core_composed,
        owning_module_id=owning_module_id,
        validate_combat=False,
    )
    snapshot_catalog = catalog
    if snapshot_catalog is None:
        snapshot_catalog = _build_snapshot_catalog(
            module_sources,
            core_composed,
            owning_module_id=owning_module_id,
            adventure_source=adventure_source,
        )

    base_items = base_bundle.entities.get("item") or {}
    base_item_names = {
        str(k): str(v.get("name") or "")
        for k, v in base_items.items()
        if isinstance(v, Mapping) and str(v.get("name") or "").strip()
    }
    en_base_items = (
        en_base_bundle.entities.get("item")
        if en_base_bundle is not None
        else None
    )

    new_entities = dict(composed.entities)
    new_entities["monster_catalog"] = _rebuild_monster_entities(
        base_bundle.entities.get("monster_catalog") or {},
        snapshot_catalog.records_for("monster"),
    )
    new_entities["item"] = _rebuild_item_entities(
        base_items,
        _ordered_item_records(snapshot_catalog),
        en_base_items=en_base_items,
    )
    growth_grouped = growth_grouped_from_sources(
        [*(core_composed or []), *(module_sources or [])],
    )
    new_entities.update(build_growth_entities(base_bundle.entities, growth_grouped))
    final = replace(composed, entities=new_entities)

    spell_cat = composed.derived(_SPELL_CATALOG, lambda: None)
    descs = composed.derived(_spell_cb._SPELL_DESCRIPTIONS_CACHE_KEY, dict)
    scoped_effects = composed.derived(_spell_cb._SCOPED_SPELL_EFFECTS_CACHE_KEY, dict)
    scoped_spells = getattr(spell_cat, "scoped_spells", None) or {}
    provider_sources = getattr(spell_cat, "provider_sources", None) or {}

    enriched_combat_cat = _spell_cb.build_validated_combat_catalog(
        final,
        scoped_spells=scoped_spells,
        scoped_effects=scoped_effects,
        provider_sources=provider_sources,
    )
    final.derived(_COMBAT_CATALOG_VALIDATED, lambda: enriched_combat_cat)
    final.derived(_COMBAT_CATALOG, lambda: enriched_combat_cat)
    final.derived(_SPELL_CATALOG, lambda: spell_cat)
    final.derived(_spell_cb._SPELL_DESCRIPTIONS_CACHE_KEY, lambda: descs)
    final.derived(_spell_cb._SCOPED_SPELL_EFFECTS_CACHE_KEY, lambda: scoped_effects)
    final.derived(_BASE_ITEM_NAMES_CACHE_KEY, lambda: base_item_names)
    return final


def _plugin_is_enabled(runtime: Any) -> bool:
    status = str(getattr(runtime, "status", "") or "")
    config = getattr(runtime, "config", None)
    return status not in {"disabled", "failed"} and not (
        isinstance(config, Mapping) and config.get("enabled") is False
    )


def _plugin_fingerprint(runtimes: Iterable[Any]) -> tuple[Any, ...]:
    entries: list[tuple[Any, ...]] = []
    for runtime in runtimes:
        manifest = getattr(runtime, "manifest", None) or {}
        pid = str(manifest.get("id") or "")
        version = str(manifest.get("version") or "")
        enabled = _plugin_is_enabled(runtime)
        raw_dir = getattr(runtime, "directory", None)
        dir_str = str(raw_dir) if raw_dir is not None else ""
        file_stats: list[tuple[str, int, int]] = []
        if raw_dir is not None:
            root = Path(raw_dir)
            if enabled and root.is_dir():
                for path in sorted(root.rglob("*")):
                    if not path.is_file():
                        continue
                    try:
                        st = path.stat()
                    except OSError:
                        continue
                    rel = path.relative_to(root).as_posix()
                    file_stats.append((rel, int(st.st_mtime_ns), int(st.st_size)))
            elif not enabled:
                manifest_path = root / "plugin.json"
                if manifest_path.is_file():
                    try:
                        st = manifest_path.stat()
                        file_stats.append(("plugin.json", int(st.st_mtime_ns), int(st.st_size)))
                    except OSError:
                        pass
        entries.append((pid, version, dir_str, enabled, tuple(file_stats)))
    entries.sort(key=lambda item: (item[0], item[1], item[2]))
    return tuple(entries)


def _binding_fingerprint(instance: Any) -> tuple[str, str, str, str, str]:
    binding = getattr(instance, "adventure_binding", None)
    if not isinstance(binding, Mapping):
        return ("", "", "", "", "")
    source_kind = str(binding.get("source_kind") or "")
    source_id = str(binding.get("source_id") or "")
    owning = source_id if source_kind == "plugin" else ""
    adventure_id = str(binding.get("adventure_id") or "")
    content_version = str(binding.get("content_version") or "")
    return (owning, source_kind, source_id, adventure_id, content_version)


def _adventure_source_fingerprint(
    adv_source: tuple[str, Mapping[str, Mapping[str, Any]]] | None,
) -> tuple[str, str]:
    if adv_source is None or not adv_source[0] or not adv_source[1]:
        return ("", "")
    raw = json.dumps(adv_source[1], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return (str(adv_source[0]), digest)


def make_dnd_bundle_provider(
    runtimes_provider: Callable[[], Iterable[Any]],
    compose_sources: Callable[..., tuple[list[Any], list[Any] | None]],
    ruleset_registry: Any,
    *,
    instance_runtimes_provider: Callable[[Any], Iterable[Any]] | None = None,
) -> Callable[..., LoadedRulesetBundle]:
    """Return a ``(locale, instance, base_loader, adventure_local_for_instance=None)`` provider.

    ``instance_runtimes_provider`` (C01 seam) lets a caller scope composition
    to ONE game's explicitly allowed packages: when the request carries a
    non-None ``instance`` and the callable is set, its return value replaces
    the global runtime list, so two contexts that differ by one content pack
    produce isolated builder views (A can consume a background, B neither
    sees nor accepts it).  ``None`` keeps the legacy global behavior byte
    for byte.  The bundle cache keys on the runtime fingerprint, so
    instance-scoped compositions never collide with global ones.
    """

    cache: OrderedDict[tuple[Any, ...], LoadedRulesetBundle] = OrderedDict()
    cache_lock = threading.Lock()

    def _cache_get(key: tuple[Any, ...]) -> LoadedRulesetBundle | None:
        with cache_lock:
            hit = cache.get(key)
            if hit is not None:
                cache.move_to_end(key)
            return hit

    def _cache_put(key: tuple[Any, ...], value: LoadedRulesetBundle) -> None:
        with cache_lock:
            cache[key] = value
            cache.move_to_end(key)
            while len(cache) > _BUNDLE_CACHE_MAXSIZE:
                cache.popitem(last=False)

    def provider(
        locale: str,
        instance: Any,
        base_loader: Callable[[str], LoadedRulesetBundle],
        adventure_local_for_instance: Callable[..., Any] | None = None,
    ) -> LoadedRulesetBundle:
        norm_locale = str(locale or "").replace("_", "-")
        base_bundle = base_loader(locale)
        binding_fp = _binding_fingerprint(instance)
        owning = binding_fp[0]
        scoped = None
        if instance is not None and callable(instance_runtimes_provider):
            # Scope resolution errors (protected_invalid, missing/disabled
            # selected packages) must never degrade an explicit game to SRD.
            scoped = instance_runtimes_provider(instance)
        is_scoped = scoped is not None
        try:
            if scoped is not None:
                runtimes = tuple(scoped)
            else:
                runtimes = tuple(runtimes_provider() or ())
            adv_source: tuple[str, Mapping[str, Mapping[str, Any]]] | None = None
            if instance is not None and callable(adventure_local_for_instance):
                raw_adv = adventure_local_for_instance(instance, locale)
                if (
                    isinstance(raw_adv, (tuple, list))
                    and len(raw_adv) == 2
                    and raw_adv[0]
                    and isinstance(raw_adv[1], Mapping)
                ):
                    adv_source = (str(raw_adv[0]), raw_adv[1])

            cache_key = (
                norm_locale,
                id(base_bundle),
                _plugin_fingerprint(runtimes),
                binding_fp,
                _adventure_source_fingerprint(adv_source),
                id(build_composed_dnd_bundle),
                id(_spell_cb.build_composed_spell_bundle),
            )
            cached = _cache_get(cache_key)
            if cached is not None:
                return cached

            module_sources, core_composed = compose_sources(
                runtimes, ruleset_registry=ruleset_registry,
            )
            has_module_content = any(
                isinstance(item, (tuple, list)) and isinstance(item[1], Mapping)
                and bool(set(item[1]) & _PROVIDER_CONTENT_KINDS)
                for item in (module_sources or [])
            )
            has_adv_content = (
                adv_source is not None
                and bool(set(adv_source[1]) & _PROVIDER_CONTENT_KINDS)
            )
            if core_composed is None and not has_module_content and not has_adv_content:
                _cache_put(cache_key, base_bundle)
                return base_bundle

            en_base_bundle: LoadedRulesetBundle | None = base_bundle
            if norm_locale.lower() not in {"", "en"}:
                try:
                    en_base_bundle = base_loader("en")
                except Exception:  # noqa: BLE001 - mock loaders may only serve current locale
                    en_base_bundle = base_bundle

            derived = build_composed_dnd_bundle(
                base_bundle,
                module_sources,
                core_composed,
                owning_module_id=owning,
                adventure_source=adv_source,
                en_base_bundle=en_base_bundle,
            )
            _cache_put(cache_key, derived)
            return derived
        except Exception as exc:  # noqa: BLE001 - legacy games keep pure-SRD fallback
            if is_scoped:
                if isinstance(exc, ModuleStateError):
                    raise
                # Typed scope failure (still a ValueError subclass): explicit
                # callers like journey_camps must roll back, not skip as a rest
                # refusal or fall back to unscoped catalogs.
                raise ModuleStateError(str(exc)) from exc
            logger.warning(
                "composed spell bundle failed (%s); falling back to base SRD bundle", exc,
            )
            return base_bundle

    return provider

"""Derived ``LoadedRulesetBundle`` view for L5b-composed monsters, items and spells.

Wraps the spell derived-bundle projection and merges the already-resolved
``DndContentCatalog`` ``monster`` and ``item`` buckets so pricing, scene views and
combat/character readers of ``bundle`` see the same records as ``content_catalog``.
Pure ``load_bundle`` and on-disk SRD files stay untouched; failures fall back as a
whole to the pure SRD bundle with a warning.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from dataclasses import replace
import logging
from typing import Any

from src.rulesets.bundle import LoadedRulesetBundle
from src.rulesets.dnd2024.projections import _COMBAT_CATALOG_VALIDATED, _SPELL_CATALOG
from src.rulesets.dnd2024.spells import composed_bundle as _spell_cb

logger = logging.getLogger("trpg")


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
        row = deepcopy(base_row)
        if pid in resolved:
            row.update({k: deepcopy(v) for k, v in resolved[pid].items() if k != "profile_id"})
        row["id"] = pid
        rows.append(row)
    for pid in sorted(resolved):
        if pid in base_rows:
            continue
        row = {k: deepcopy(v) for k, v in resolved[pid].items() if k != "profile_id"}
        row["id"] = pid
        row.setdefault("speeds", {"walk": int(row.get("speed") or 30)})
        rows.append(row)

    result = {str(k): deepcopy(v) for k, v in base_mc.items() if isinstance(v, Mapping)}
    first_key = "srd_monsters" if "srd_monsters" in result else (sorted(result)[0] if result else "srd_monsters")
    for key in result:
        result[key] = {**result[key], "entries": rows if key == first_key else []}
    return result


def _rebuild_item_entities(
    base_items: Mapping[str, Any], resolved: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    items: dict[str, dict[str, Any]] = {
        str(k): deepcopy(dict(v)) for k, v in base_items.items() if isinstance(v, Mapping)
    }
    for item_id, rec in resolved.items():
        ref = str(rec.get("ruleset_item_ref") or "").strip()
        target_id = ref.removeprefix("item:") if ref else str(item_id)
        if target_id not in items:
            continue  # Pure reward wrapper never fabricates an equip entity row.
        row = deepcopy(items[target_id])
        if isinstance(rec.get("name"), str) and rec["name"].strip():
            row["name"] = str(rec["name"])
        if isinstance(rec.get("description"), str) and rec["description"].strip():
            row["description"] = str(rec["description"])
        items[target_id] = row
    return items


def build_composed_dnd_bundle(
    base_bundle: LoadedRulesetBundle,
    module_sources: Iterable[Any],
    core_composed: Iterable[Any] | None,
    *,
    owning_module_id: str = "",
    catalog: Any = None,
) -> LoadedRulesetBundle:
    """Return a derived bundle whose spell/monster/item views share one snapshot."""
    from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog

    composed = _spell_cb.build_composed_spell_bundle(
        base_bundle, module_sources, core_composed, owning_module_id=owning_module_id,
    )
    if catalog is None:
        return composed

    new_entities = dict(composed.entities)
    new_entities["monster_catalog"] = _rebuild_monster_entities(
        base_bundle.entities.get("monster_catalog") or {},
        catalog.records_for("monster"),
    )
    new_entities["item"] = _rebuild_item_entities(
        base_bundle.entities.get("item") or {},
        catalog.records_for("item"),
    )
    final = replace(composed, entities=new_entities)

    combat_cat = Dnd2024CombatCatalog.from_bundle(final, validate_items=False)
    spell_cat = composed.derived(_SPELL_CATALOG, lambda: None)
    descs = composed.derived("dnd2024.spell_descriptions", lambda: {})
    final.derived(_COMBAT_CATALOG_VALIDATED, lambda: combat_cat)
    final.derived(_SPELL_CATALOG, lambda: spell_cat)
    final.derived("dnd2024.spell_descriptions", lambda: descs)
    return final


def make_dnd_bundle_provider(
    runtimes_provider: Callable[[], Iterable[Any]],
    compose_sources: Callable[..., tuple[list[Any], list[Any] | None]],
    ruleset_registry: Any,
) -> Callable[..., LoadedRulesetBundle]:
    """Return a ``(locale, instance, base_loader, catalog_for_instance=None)`` provider."""

    def provider(
        locale: str,
        instance: Any,
        base_loader: Callable[[str], LoadedRulesetBundle],
        catalog_for_instance: Callable[[Any], Any] | None = None,
    ) -> LoadedRulesetBundle:
        binding = getattr(instance, "adventure_binding", None)
        owning = ""
        if isinstance(binding, dict) and str(binding.get("source_kind") or "") == "plugin":
            owning = str(binding.get("source_id") or "")
        try:
            runtimes = tuple(runtimes_provider() or ())
            module_sources, core_composed = compose_sources(runtimes, ruleset_registry=ruleset_registry)
            has_module_content = any(
                isinstance(item, (tuple, list)) and isinstance(item[1], Mapping)
                and bool(set(item[1]) & {"spell", "monster", "item"})
                for item in (module_sources or [])
            )
            if core_composed is None and not has_module_content:
                return base_loader(locale)
            catalog = catalog_for_instance(instance) if callable(catalog_for_instance) else None
            return build_composed_dnd_bundle(
                base_loader(locale), module_sources, core_composed,
                owning_module_id=owning, catalog=catalog,
            )
        except Exception as exc:  # noqa: BLE001 - two-tier runtime fallback to pure SRD
            logger.warning(
                "composed spell bundle failed (%s); falling back to base SRD bundle", exc,
            )
            return base_loader(locale)

    return provider

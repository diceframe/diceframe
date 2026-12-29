"""Derived ``LoadedRulesetBundle`` view for L5b-composed native ``spell`` content.

Pure in-memory projection: never mutates the cached base bundle and never
touches on-disk SRD files. Callers prefill ``_derived`` so ``projections.spell_catalog``
and ``spell_descriptions`` serve the composed view while ``Dnd2024SpellCatalog.from_bundle``
strict SRD checks stay untouched for ``load_bundle``.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from dataclasses import replace
import logging
from typing import Any

from src.rulesets.bundle import LoadedRulesetBundle
from src.rulesets.dnd2024.content.contracts import build_core_spell_records
from src.rulesets.dnd2024.content.provider import ordered_sources
from src.rulesets.dnd2024.projections import _SPELL_CATALOG

from .catalog import Dnd2024SpellCatalog
from .descriptions import spell_descriptions

logger = logging.getLogger("trpg")

_SPELL_DESCRIPTIONS_CACHE_KEY = "dnd2024.spell_descriptions"
_NON_ROW_KEYS = frozenset({"name", "description", "effect"})


def build_composed_spell_bundle(
    base_bundle: LoadedRulesetBundle,
    module_sources: Iterable[Any],
    core_composed: Iterable[Any] | None,
    *,
    owning_module_id: str = "",
) -> LoadedRulesetBundle:
    """Return a derived bundle whose spell catalog and ``spell_effects`` match composition."""
    from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog

    chain = ordered_sources(
        [*(module_sources or []), *(core_composed or [])],
        owning_module_id=owning_module_id,
    )
    defaults = build_core_spell_records()
    raw_base = base_bundle.get("spell_catalog", "srd_spells") or {}
    base_labels = raw_base.get("labels") or {}
    base_descs = spell_descriptions(base_bundle)

    rows: dict[str, dict[str, Any]] = {}
    labels: dict[str, str] = {}
    descs: dict[str, str] = {}
    effects: dict[str, dict[str, Any]] = {}
    for item in chain:
        label, nested = (item.label, item.records) if hasattr(item, "label") else (item[0], item[1])
        spell_bucket = nested.get("spell", {}) if isinstance(nested, Mapping) else {}
        if isinstance(label, str) and label == "core:srd":
            for sid, rec in sorted(spell_bucket.items()):
                if sid in rows:
                    continue
                row = {k: deepcopy(v) for k, v in rec.items() if k not in _NON_ROW_KEYS}
                rows[sid] = row
                name_val = str(rec.get("name") or sid)
                if name_val == defaults.get(sid, {}).get("name") and sid in base_labels:
                    name_val = str(base_labels[sid])
                labels[sid] = name_val
                desc_val = rec.get("description")
                if desc_val == defaults.get(sid, {}).get("description"):
                    desc_val = base_descs.get(sid)
                if isinstance(desc_val, str) and desc_val.strip():
                    descs[sid] = desc_val
                if rec.get("effect") is not None:
                    effects[sid] = deepcopy(rec["effect"])
        else:
            for sid, rec in spell_bucket.items():
                if sid in rows or not isinstance(rec, Mapping):
                    continue
                rows[sid] = {k: deepcopy(v) for k, v in rec.items() if k not in _NON_ROW_KEYS}
                labels[sid] = str(rec.get("name") or sid)
                if isinstance(rec.get("description"), str) and rec["description"].strip():
                    descs[sid] = rec["description"]
                if rec.get("effect") is not None:
                    effects[sid] = deepcopy(rec["effect"])

    # Core spells from fast-path (core_composed is None) not present above fill from SRD base.
    for sid, rec in defaults.items():
        if sid not in rows:
            rows[sid] = {k: deepcopy(v) for k, v in rec.items() if k not in _NON_ROW_KEYS}
            labels[sid] = str(base_labels.get(sid) or rec["name"])
            if isinstance(base_descs.get(sid), str):
                descs[sid] = base_descs[sid]
            if rec.get("effect") is not None:
                effects[sid] = deepcopy(rec["effect"])

    new_entities = dict(base_bundle.entities)
    spell_entity = deepcopy(new_entities["spell_catalog"]["srd_spells"])
    spell_entity["spells"] = [rows[sid] for sid in sorted(rows)]
    spell_entity["labels"] = {sid: labels[sid] for sid in sorted(rows)}
    new_entities["spell_catalog"] = {
        **new_entities["spell_catalog"], "srd_spells": spell_entity,
    }
    combat_entity = deepcopy(new_entities["combat_catalog"]["srd_combat_core"])
    combat_entity["spell_effects"] = {
        sid: deepcopy(effects[sid]) for sid in sorted(effects) if sid in rows
    }
    new_entities["combat_catalog"] = {
        **new_entities["combat_catalog"], "srd_combat_core": combat_entity,
    }
    composed = replace(base_bundle, entities=new_entities)

    # Cross-record hard gate on the derived view (mode shapes, conditions, summon, scaling).
    Dnd2024CombatCatalog.from_bundle(composed, validate_items=False)
    spell_cat = Dnd2024SpellCatalog(
        content_version=composed.manifest.content_version,
        source_ref=str(spell_entity.get("source_ref") or ""),
        labels={str(k): str(v) for k, v in spell_entity["labels"].items()},
        spells={str(r["id"]): deepcopy(r) for r in spell_entity["spells"]},
        descriptions={sid: descs[sid] for sid in sorted(descs)},
    )
    composed.derived(_SPELL_CATALOG, lambda: spell_cat)
    composed.derived(_SPELL_DESCRIPTIONS_CACHE_KEY, lambda: dict(descs))
    return composed


def make_spell_bundle_provider(
    runtimes_provider: Callable[[], Iterable[Any]],
    compose_sources: Callable[..., tuple[list[Any], list[Any] | None]],
    ruleset_registry: Any,
) -> Callable[[str, Any, Callable[[str], LoadedRulesetBundle]], LoadedRulesetBundle]:
    """Return a two-tier ``(locale, instance, base_loader) -> bundle`` provider."""

    def provider(
        locale: str, instance: Any, base_loader: Callable[[str], LoadedRulesetBundle],
        _catalog_for_instance: Callable[[Any], Any] | None = None,
    ) -> LoadedRulesetBundle:
        binding = getattr(instance, "adventure_binding", None)
        owning = ""
        if isinstance(binding, dict) and str(binding.get("source_kind") or "") == "plugin":
            owning = str(binding.get("source_id") or "")
        try:
            runtimes = tuple(runtimes_provider() or ())
            module_sources, core_composed = compose_sources(runtimes, ruleset_registry=ruleset_registry)
            has_module_spell = any(
                isinstance(item, (tuple, list)) and isinstance(item[1], Mapping) and "spell" in item[1]
                for item in (module_sources or [])
            )
            if core_composed is None and not has_module_spell:
                return base_loader(locale)
            return build_composed_spell_bundle(
                base_loader(locale), module_sources, core_composed, owning_module_id=owning,
            )
        except Exception as exc:  # noqa: BLE001 - two-tier runtime fallback to pure SRD
            logger.warning(
                "composed spell bundle failed (%s); falling back to base SRD bundle", exc,
            )
            return base_loader(locale)

    return provider

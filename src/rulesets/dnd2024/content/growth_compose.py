"""Pure shared assembler for C5 growth prototypes (design §4.1).

Shared by offline ``catalog.validate_growth_projection`` and runtime
``composed_bundle.build_composed_dnd_bundle``: plain mappings in and out.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.content_modules.refs import parse_content_ref
from src.rulesets.dnd2024.content.contracts import (
    BACKGROUND_PROTOTYPE_KEYS,
    CLASS_PROTOTYPE_KEYS,
    FEAT_PROTOTYPE_KEYS,
    GROWTH_KINDS,
    SPECIES_PROTOTYPE_KEYS,
    validate_background_prototype,
    validate_class_feature_prototype,
    validate_class_prototype,
    validate_feat_prototype,
    validate_species_prototype,
    validate_subclass_prototype,
)

_CORE_LABEL = "core:srd"
_PROGRESSION_ENTITY_ID = "srd_classes"
_SUBCLASS_ENTITY_ID = "srd_subclasses"
_FEATURE_ENTITY_ID = "srd_class_features"
_LOCAL_FEATURE_KEYS = (
    "parameters", "capabilities", "choice", "effect_items",
    "equipment_requirement", "resource_id", "check_modifiers",
)


def growth_grouped_from_sources(items: Any) -> dict[str, dict[str, dict[str, dict[str, Any]]]]:
    """Normalize ``CatalogSource`` / ``(label, mapping)`` items into growth-only ``grouped``."""

    grouped: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}
    for item in items or []:
        if hasattr(item, "label") and hasattr(item, "records"):
            label = str(item.label)
            pairs = [(k, rid, rec) for (k, rid), rec in item.records.items() if k in GROWTH_KINDS]
        elif isinstance(item, (tuple, list)) and len(item) == 2 and isinstance(item[1], Mapping):
            label = str(item[0])
            pairs = [
                (kind, rid, rec)
                for kind, bucket in item[1].items() if kind in GROWTH_KINDS and isinstance(bucket, Mapping)
                for rid, rec in bucket.items()
            ]
        else:
            continue
        for kind, record_id, record in pairs:
            if isinstance(record, Mapping):
                grouped.setdefault(label, {}).setdefault(kind, {})[str(record_id)] = deepcopy(dict(record))
    return grouped


def _first_entity_row(container: Any) -> dict[str, Any]:
    if isinstance(container, Mapping) and container:
        value = next(iter(container.values()))
        if isinstance(value, Mapping):
            return deepcopy(dict(value))
    return {}


def _feature_signature(rec: Mapping[str, Any]) -> str:
    keys = sorted(k for k in (*_LOCAL_FEATURE_KEYS, "summary") if k in rec and rec[k] is not None)
    return repr(tuple((key, rec[key]) for key in keys))


def _subclass_start_level(row: Mapping[str, Any]) -> int:
    by_level = row.get("feature_ids_by_level") or {}
    non_empty = [int(level) for level, ids in by_level.items() if ids]
    return min(non_empty or [int(level) for level in by_level])


def _resolved_class_id(
    class_ref: Any, default_source: str, available_class_sources: set[tuple[str, str]],
) -> str:
    ref = parse_content_ref(class_ref, default_source=default_source)
    if ref.kind != "class":
        raise ValueError(f"class_ref must reference a class: {class_ref!r}")
    if (str(ref.source), str(ref.id)) not in available_class_sources:
        raise ValueError(
            f"class_ref {class_ref!r} from {default_source} resolves to undeclared "
            f"class at source {ref.source}: {ref.id}"
        )
    return str(ref.id)


def core_growth_records(base_entities: Mapping[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    """Derive locale-independent ``core:srd`` prototypes (``name`` = canonical id).

    Comparing ``grouped['core:srd']`` against this base never mistakes a locale
    overlay (e.g. zh-CN labels) for an author Patch of ``name``/``description``.
    """

    out: dict[str, dict[str, dict[str, Any]]] = {kind: {} for kind in GROWTH_KINDS}
    simple_specs = (
        ("feat", FEAT_PROTOTYPE_KEYS, validate_feat_prototype),
        ("species", SPECIES_PROTOTYPE_KEYS, validate_species_prototype),
        ("background", BACKGROUND_PROTOTYPE_KEYS, validate_background_prototype),
        ("class", CLASS_PROTOTYPE_KEYS, validate_class_prototype),
    )
    for kind, keys, validator in simple_specs:
        for rid, row in (base_entities.get(kind) or {}).items():
            if isinstance(row, Mapping):
                rec = {k: deepcopy(v) for k, v in row.items() if k in keys}
                rec["name"] = str(rid)
                out[kind][str(rid)] = validator(rec, owner_source=_CORE_LABEL)

    subclasses = _first_entity_row(base_entities.get("subclass_catalog")).get("subclasses") or {}
    if isinstance(subclasses, Mapping):
        for value in subclasses.values():
            rows = [value] if isinstance(value, Mapping) else list(value or [])
            for row in rows:
                if not isinstance(row, Mapping):
                    continue
                sid = str(row.get("id") or "")
                rec = {
                    "subclass_id": sid,
                    "class_ref": str(row.get("class_ref") or ""),
                    "name": sid,
                    "feature_ids_by_level": deepcopy(row.get("feature_ids_by_level") or {}),
                    "source_ref": str(row.get("source_ref") or _CORE_LABEL),
                }
                out["subclass"][sid] = validate_subclass_prototype(rec, owner_source=_CORE_LABEL)

    cf_classes = _first_entity_row(base_entities.get("class_feature_catalog")).get("classes") or {}
    if isinstance(cf_classes, Mapping):
        for cid, bucket in cf_classes.items():
            for row in (bucket or {}).get("features") or []:
                if not isinstance(row, Mapping) or not row.get("id"):
                    continue
                local_id = str(row["id"])
                rec = {
                    "prototype_id": f"{cid}__{local_id}",
                    "class_ref": f"class:{cid}",
                    "local_id": local_id,
                    "name": local_id,
                    "minimum_level": int(row.get("minimum_level") or 1),
                    "source_ref": str(row.get("source_ref") or _CORE_LABEL),
                    **{k: deepcopy(row[k]) for k in _LOCAL_FEATURE_KEYS if k in row},
                }
                if row.get("summary"):
                    rec["summary"] = str(row["summary"])
                out["class_feature"][rec["prototype_id"]] = validate_class_feature_prototype(rec, owner_source=_CORE_LABEL)
    return out


def _package_records(
    grouped: Mapping[str, Mapping[str, Mapping[str, Mapping[str, Any]]]],
    kind: str,
    reserved_keys: set[str],
) -> list[tuple[str, str, dict[str, Any]]]:
    """Flatten non-core prototype records for ``kind``, refusing runtime-key collisions."""

    out: list[tuple[str, str, dict[str, Any]]] = []
    seen: dict[str, str] = {}
    id_field = "subclass_id" if kind == "subclass" else "id"
    for label in sorted(label for label in grouped if label != _CORE_LABEL):
        bucket = (grouped.get(label) or {}).get(kind) or {}
        for rid, rec in sorted(bucket.items()):
            key = str(rec.get(id_field) or rid)
            if key in reserved_keys or key in seen:
                other = _CORE_LABEL if key in reserved_keys else seen[key]
                raise ValueError(
                    f"growth {kind} id collision on {key!r}: declared by {other} and {label}"
                )
            seen[key] = label
            out.append((label, str(rid), deepcopy(dict(rec))))
    return out


def _build_entity_table(
    base_table: Any,
    kind: str,
    core_map: Mapping[str, Mapping[str, Any]],
    srd_protos: Mapping[str, Mapping[str, Any]],
    package_rows: list[tuple[str, str, dict[str, Any]]],
) -> dict[str, dict[str, Any]]:
    rows = {str(k): deepcopy(dict(v)) for k, v in (base_table or {}).items() if isinstance(v, Mapping)}
    for rid, rec in core_map.items():
        base_rec = srd_protos.get(rid)
        if rid in rows and base_rec is not None and dict(rec) != dict(base_rec):
            for key, value in rec.items():
                if (key == "source_ref" and value in ("", _CORE_LABEL)) or (key == "name" and value == rid):
                    continue  # Keep default source_ref and locale display name.
                rows[rid][key] = deepcopy(value)
    default_ref = next(
        (str(r.get("class_progression_ref")) for r in rows.values() if r.get("class_progression_ref")),
        f"progression_catalog:{_PROGRESSION_ENTITY_ID}",
    )
    for label, rid, rec in package_rows:
        key = str(rec.get("id") or rid)
        row = deepcopy(rec)
        row.update({
            "id": key,
            "kind": kind,
            "schema_version": 1,
            "source_ref": str(rec.get("source_ref") or label),
        })
        row.setdefault("automation_level", "guided" if kind in {"class", "feat"} else "deterministic")
        if kind == "class":
            row["class_progression_ref"] = default_ref
        rows[key] = row
    return rows


def build_growth_entities(
    base_entities: Mapping[str, Any],
    grouped: Mapping[str, Mapping[str, Mapping[str, Mapping[str, Any]]]],
) -> dict[str, dict[str, Any]]:
    """Compile composed growth prototypes into the 7 runtime ``entities`` keys."""

    srd_protos = core_growth_records(base_entities)
    grouped_core = grouped.get(_CORE_LABEL) or {}
    core_map: dict[str, dict[str, dict[str, Any]]] = {}
    for kind in GROWTH_KINDS:
        core_map[kind] = {
            rid: deepcopy(dict(rec))
            for rid, rec in {**srd_protos[kind], **(grouped_core.get(kind) or {})}.items() if isinstance(rec, Mapping)
        }
    non_core: dict[str, list[tuple[str, str, dict[str, Any]]]] = {}
    for kind in GROWTH_KINDS:
        reserved = {str(k) for k in core_map[kind]} if kind != "subclass" else {
            str(rec["subclass_id"]) for rec in srd_protos["subclass"].values()
        }
        non_core[kind] = _package_records(grouped, kind, reserved)

    entities_out = {
        kind: _build_entity_table(
            base_entities.get(kind), kind, core_map[kind], srd_protos[kind], non_core[kind],
        )
        for kind in ("class", "feat", "species", "background")
    }
    classes_out = entities_out["class"]
    # Source-aware class_ref resolution: (resolved_source_label, class_id) must exist.
    available_class_sources = {(_CORE_LABEL, str(cid)) for cid in (base_entities.get("class") or {})}
    for label, kinds in grouped.items():
        available_class_sources.update((str(label), str(rid)) for rid in (kinds.get("class") or {}))
    available_class_sources.update((label, str(rec.get("id") or rid)) for label, rid, rec in non_core["class"])
    # Subclass table: one runtime list per class, labels and summaries filled.
    sc_entity = _first_entity_row(base_entities.get("subclass_catalog"))
    raw_srd_subs = sc_entity.get("subclasses") or {}
    by_class: dict[str, list[dict[str, Any]]] = {}
    for cid in classes_out:
        raw_val = raw_srd_subs.get(cid)
        by_class[cid] = [deepcopy(dict(r)) for r in ([raw_val] if isinstance(raw_val, Mapping) else list(raw_val or []))]
    labels = deepcopy(dict(sc_entity.get("labels") or {}))
    summaries = deepcopy(dict(sc_entity.get("summaries") or {}))
    for sid, base_rec in srd_protos["subclass"].items():
        sub_rec = core_map["subclass"].get(sid)
        if sub_rec is None or dict(sub_rec) == dict(base_rec):
            continue
        for rows in by_class.values():
            for row in rows:
                if str(row.get("id")) == sid:
                    row["feature_ids_by_level"] = deepcopy(sub_rec["feature_ids_by_level"])
        if str(sub_rec["name"]) != sid: labels[sid] = str(sub_rec["name"])
        if str(sub_rec.get("description") or "").strip(): summaries[sid] = str(sub_rec["description"]).strip()

    for label, rid, rec in non_core["subclass"]:
        sid = str(rec.get("subclass_id") or rid)
        cid = _resolved_class_id(rec["class_ref"], label, available_class_sources)
        if cid not in classes_out: raise ValueError(f"subclass {sid} references unknown class:{cid}")
        by_class.setdefault(cid, []).append({
            "id": sid,
            "class_ref": f"class:{cid}",
            "source_ref": str(rec.get("source_ref") or label),
            "feature_ids_by_level": deepcopy(rec["feature_ids_by_level"]),
        })
        labels[sid] = str(rec["name"])
        if str(rec.get("description") or "").strip(): summaries[sid] = str(rec["description"]).strip()
    for cid in classes_out:
        rows = by_class.get(cid) or []
        if not rows: raise ValueError(f"class {cid} must have at least one subclass")
        starts = {_subclass_start_level(row) for row in rows}
        if len(starts) != 1: raise ValueError(f"subclass start level mismatch for class:{cid}: {sorted(starts)}")

    sc_out = deepcopy(sc_entity)
    sc_out.update({
        "subclasses": by_class,
        "labels": dict(sorted(labels.items())),
        "summaries": dict(sorted(summaries.items())),
    })
    entities_out["subclass_catalog"] = {_SUBCLASS_ENTITY_ID: sc_out}
    # Class feature catalog and main-class progression.
    cf_entity = _first_entity_row(base_entities.get("class_feature_catalog"))
    cf_classes = deepcopy(dict(cf_entity.get("classes") or {}))
    for cid in classes_out: cf_classes.setdefault(cid, {"features": []})
    cf_labels = deepcopy(dict(cf_entity.get("labels") or {}))
    srd_labels = dict(cf_labels)
    prog_entity = _first_entity_row(base_entities.get("progression_catalog"))
    prog_classes = deepcopy(dict(prog_entity.get("classes") or {}))
    for cid in classes_out:
        if cid not in prog_classes:
            lvl1 = list(classes_out[cid].get("level_1_feature_ids") or [])
            prog_classes[cid] = {
                "source_ref": str(classes_out[cid].get("source_ref") or _CORE_LABEL),
                "features_by_level": [lvl1 if lvl == 1 else [] for lvl in range(1, 21)], "tracks": {},
            }
    for pid, base_rec in srd_protos["class_feature"].items():
        feat_rec = core_map["class_feature"].get(pid)
        if feat_rec is None or dict(feat_rec) == dict(base_rec):
            continue
        cid = _resolved_class_id(feat_rec["class_ref"], _CORE_LABEL, available_class_sources)
        local_id = str(feat_rec.get("local_id") or pid.split("__", 1)[-1])
        for row in cf_classes.get(cid, {}).get("features") or []:
            if str(row.get("id")) == local_id:
                for key in _LOCAL_FEATURE_KEYS:
                    if key in feat_rec: row[key] = deepcopy(feat_rec[key])
                if "summary" in feat_rec: row["summary"] = str(feat_rec["summary"])
        if cid in cf_classes and str(feat_rec["name"]) != local_id: cf_labels[local_id] = str(feat_rec["name"])

    pending: list[tuple[str, dict[str, Any]]] = []
    names_seen: dict[str, str] = {}
    mechs_seen: dict[str, str] = {}
    for label, rid, rec in non_core["class_feature"]:
        cid = _resolved_class_id(rec["class_ref"], label, available_class_sources)
        if cid not in classes_out: raise ValueError(f"class_feature {rid} references unknown class:{cid}")
        local_id = str(rec.get("local_id") or rec.get("prototype_id") or rid)
        name, mech = str(rec["name"]), _feature_signature(rec)
        if names_seen.setdefault(local_id, name) != name or mechs_seen.setdefault(local_id, mech) != mech:
            raise ValueError(f"class_feature local_id {local_id!r} has conflicting name or mechanics")
        if local_id in srd_labels and srd_labels[local_id] != name:
            raise ValueError(f"class_feature local_id {local_id!r} conflicts with an existing core label")

        target_owners: list[str] = []
        for sub_row in by_class.get(cid, []):
            if any(local_id in ids for ids in (sub_row.get("feature_ids_by_level") or {}).values()):
                if f"subclass:{sub_row['id']}" not in target_owners:
                    target_owners.append(f"subclass:{sub_row['id']}")
        for owner in target_owners or [f"class:{cid}"]:
            feat_row: dict[str, Any] = {
                "id": local_id,
                "owner": owner,
                "minimum_level": int(rec["minimum_level"]),
                "source_ref": str(rec.get("source_ref") or label),
                "summary": str(rec.get("summary") or ""),
                **{k: deepcopy(rec[k]) for k in _LOCAL_FEATURE_KEYS if k in rec},
            }
            pending.append((cid, feat_row))
    existing_pairs = {
        (str(row.get("owner") or ""), str(row.get("id") or ""))
        for bucket in cf_classes.values() for row in (bucket.get("features") or [])
    }
    added_pairs: set[tuple[str, str]] = set()
    for cid, row in pending:
        pair = (str(row["owner"]), str(row["id"]))
        if pair not in existing_pairs and pair not in added_pairs:
            cf_classes[cid].setdefault("features", []).append(row)
            added_pairs.add(pair)
        if str(row["owner"]) == f"class:{cid}":
            feature_list = prog_classes[cid]["features_by_level"][int(row["minimum_level"]) - 1]
            if str(row["id"]) not in feature_list: feature_list.append(str(row["id"]))

    cf_out = deepcopy(cf_entity)
    for local_id, name in names_seen.items():
        cf_labels[local_id] = name
    cf_out.update({"classes": cf_classes, "labels": dict(sorted(cf_labels.items()))})
    entities_out["class_feature_catalog"] = {_FEATURE_ENTITY_ID: cf_out}
    prog_out = deepcopy(prog_entity)
    prog_out["classes"] = prog_classes
    entities_out["progression_catalog"] = {_PROGRESSION_ENTITY_ID: prog_out}
    return entities_out

"""Two-stage narrative spell settlement: reserve, confirm, reject.

Reserve is free and records the cast intent plus an ``auto_facts`` snapshot;
only a GM confirmation spends the resource, moves the clock and writes the
scene / long-effect facts.  A rejection is free.  The helpers here are pure
except for reading the instance's character rows for the material check; the
field engine owns the ownership checks, slot re-checks and event assembly.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from ..spells.narratives import validate_fact_value
from .expiry import minutes_for_narrative, narrative_is_permanent
from .facts_schema import SceneFactError, normalize_scene_action
from .refs import DeclarationRefError, validate_declaration_refs

MAX_PENDING = 50
MAX_CLOSED = 20
MAX_REASON = 200

_EFFECT_SLOTS = frozenset({"caster.long_effect", "target.long_effect"})
_MATERIAL_WORDS = frozenset({
    "diamond", "pearl", "ruby", "sapphire", "opal", "jade", "gold", "silver",
    "platinum", "gem", "dust", "incense", "ivory", "onyx", "crystal",
    "mistletoe", "herb", "oil", "salt", "powder", "ink", "chalk", "wire",
})
_STOP_WORDS = frozenset({
    "worth", "spell", "consumes", "which", "that", "with", "such", "from",
    "set", "the", "and", "for",
})


class NarrativeRefusal(Exception):
    """Stable snake_case refusal raised by the narrative helpers."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = str(code)
        self.message = str(message)


def reservation_id_for(intent_id: str) -> str:
    digest = hashlib.sha256(str(intent_id or "").encode("utf-8")).hexdigest()
    return "nr_" + digest[:16]


def pending_count(state: Mapping[str, Any] | None) -> int:
    reservations = state.get("reservations") if isinstance(state, Mapping) else None
    if not isinstance(reservations, Mapping):
        return 0
    return sum(
        1 for record in reservations.values()
        if isinstance(record, Mapping) and record.get("status") == "pending"
    )


def reservation_record(state: Mapping[str, Any] | None, reservation_id: str) -> dict[str, Any] | None:
    reservations = state.get("reservations") if isinstance(state, Mapping) else None
    if not isinstance(reservations, Mapping):
        return None
    record = reservations.get(reservation_id)
    return dict(record) if isinstance(record, Mapping) else None


# -- declarations -----------------------------------------------------------


def validate_declarations(entry: Mapping[str, Any], intent: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw_targets = entry.get("targets")
    targets: Mapping[str, Any] = raw_targets if isinstance(raw_targets, Mapping) else {}
    kind = str(targets.get("kind") or "")
    raw = intent.get("declarations")
    if kind == "self":
        if raw not in (None, []):
            raise NarrativeRefusal(
                "narrative_declarations_not_allowed",
                "this spell targets the caster and takes no declaration references",
            )
        return []
    if raw is None or raw == []:
        raise NarrativeRefusal(
            "narrative_declarations_required",
            "this narrative spell requires a declaration reference",
        )
    limit = int(targets.get("max") or 1)
    try:
        declared = validate_declaration_refs(raw, limit=limit)
    except DeclarationRefError as exc:
        raise NarrativeRefusal("declaration_ref_invalid", str(exc)) from None
    if not declared:
        raise NarrativeRefusal(
            "narrative_declarations_required",
            "this narrative spell requires a declaration reference",
        )
    return declared


# -- material check ---------------------------------------------------------


def _item_definition(bundle: Any, item_ref: str) -> tuple[str, str]:
    bare = str(item_ref or "").removeprefix("item:")
    if not bare:
        return "", ""
    item = bundle.get("item", bare) if bundle is not None else None
    if isinstance(item, Mapping):
        name = str(item.get("name") or bare)
        kind = str(item.get("item_type") or item.get("type") or "")
        return name, kind
    return bare, ""


def _add_item_row(rows: list[dict[str, str]], bundle: Any, row: Any) -> None:
    if isinstance(row, str):
        name, kind = _item_definition(bundle, row)
        rows.append({"name": name, "item_ref": row, "type": kind})
        return
    if not isinstance(row, Mapping):
        return
    item_ref = str(row.get("item_ref") or row.get("base_item_ref") or row.get("id") or "")
    name = str(row.get("name") or "")
    kind = str(row.get("type") or row.get("item_type") or "")
    if item_ref:
        def_name, def_kind = _item_definition(bundle, item_ref)
        name = name or def_name
        kind = kind or def_kind
    if name or item_ref:
        rows.append({"name": name, "item_ref": item_ref, "type": kind})


def character_item_rows(
    bundle: Any, actor: Mapping[str, Any] | None,
    canonical: Mapping[str, Any] | None, instance: Any = None,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Equipped rows and carried inventory rows for the material check."""

    equipment: list[dict[str, str]] = []
    inventory: list[dict[str, str]] = []

    def collect(target: list[dict[str, str]], source: Any) -> None:
        if isinstance(source, (list, tuple)):
            for row in source:
                _add_item_row(target, bundle, row)

    if isinstance(canonical, Mapping):
        equip_block = canonical.get("equipment")
        if isinstance(equip_block, Mapping):
            collect(equipment, equip_block.get("items"))
            if not equipment:
                collect(equipment, equip_block.get("item_refs"))
        collect(inventory, canonical.get("inventory"))
    if isinstance(actor, Mapping):
        collect(equipment, actor.get("equipment_items"))
    if instance is not None and isinstance(actor, Mapping):
        actor_id = str(actor.get("actor_id") or "")
        kind, _, raw_id = actor_id.partition(":")
        if kind == "player" and raw_id:
            sheet = instance.get_character_sheet(raw_id)
            if isinstance(sheet, Mapping):
                collect(equipment, sheet.get("equipment"))
                collect(inventory, sheet.get("inventory"))
    return equipment, inventory


def material_check(
    bundle: Any, spell: Mapping[str, Any], actor: Mapping[str, Any] | None,
    canonical: Mapping[str, Any] | None, instance: Any = None,
) -> str:
    """``ok`` when the character demonstrably carries the material, else ``needs_gm``."""

    components = [str(item).upper() for item in (spell.get("components") or [])]
    if "M" not in components:
        return "ok"
    equipment, inventory = character_item_rows(bundle, actor, canonical, instance)
    rows = [*equipment, *inventory]
    if bool(spell.get("material_cost_specified")) or bool(spell.get("material_consumed")):
        text = str(spell.get("material_text") or "").lower()
        words = {
            word for word in re.findall(r"[a-z]{4,}", text)
            if word not in _STOP_WORDS
        } & _MATERIAL_WORDS
        for row in rows:
            haystack = f"{row.get('name', '')} {row.get('item_ref', '')}".lower()
            if words and any(word in haystack for word in words):
                return "ok"
        return "needs_gm"
    for row in rows:
        haystack = (
            f"{row.get('name', '')} {row.get('item_ref', '')} {row.get('type', '')}"
        ).lower()
        if row.get("type") == "focus" or "focus" in haystack or "component_pouch" in haystack:
            return "ok"
        if "component pouch" in haystack:
            return "ok"
    return "needs_gm"


# -- auto_facts snapshot ----------------------------------------------------


def auto_facts_snapshot(
    bundle: Any, entry: Mapping[str, Any], spell: Mapping[str, Any],
    *, actor: Mapping[str, Any], canonical: Mapping[str, Any], instance: Any,
    now_minute: int, slot_level: int, ritual: bool,
    declarations: list[dict[str, Any]],
) -> dict[str, Any]:
    equipment, inventory = character_item_rows(bundle, actor, canonical, instance)
    spell_ref = f"spell:{entry['id']}"
    prepared_refs = [str(item) for item in (actor.get("spell_refs") or [])]
    defaults = [
        {
            "slot": str(fact["slot"]), "target": str(fact["target"]),
            "id": str(fact["id"]), "value": deepcopy(fact["value"]),
            "source": "declaration",
        }
        for fact in (entry.get("auto_facts") or [])
    ]
    identity = canonical.get("identity") if isinstance(canonical, Mapping) else None
    name = ""
    if isinstance(identity, Mapping):
        name = str(identity.get("name") or "")
    scene = "current"
    if declarations:
        scene = str(declarations[0].get("scene") or "current")
    return {
        "catalog": {
            "spell_ref": spell_ref,
            "spell_id": str(entry["id"]),
            "level": int(spell.get("level") or 0),
            "school": str(spell.get("school") or ""),
            "casting_time": str(spell.get("casting_time") or ""),
            "range": str(spell.get("range") or ""),
            "components": [str(item) for item in (spell.get("components") or [])],
            "ritual": bool(spell.get("ritual")),
            "concentration": bool(spell.get("concentration")),
            "duration": str(spell.get("duration") or ""),
            "material_text": spell.get("material_text"),
            "material_cost_specified": bool(spell.get("material_cost_specified")),
            "material_consumed": bool(spell.get("material_consumed")),
        },
        "character": {
            "actor_id": str(actor.get("actor_id") or ""),
            "name": name,
            "slot_level": int(slot_level),
            "ritual": bool(ritual),
            "available_slots": {
                "slots": deepcopy(dict(actor.get("slots") or {})),
                "font_slots": deepcopy(dict(actor.get("font_slots") or {})),
            },
            "prepared": spell_ref in prepared_refs,
            "ritual_adept": bool(actor.get("ritual_adept")),
            "concentration": deepcopy(actor.get("concentration")),
            "equipment": equipment,
            "inventory": inventory,
        },
        "clock": {"minute": int(now_minute)},
        "declaration": {"targets": deepcopy(declarations), "scene": scene},
        "defaults": defaults,
        "sources": {
            "catalog": "srd_spells",
            "character": "ruleset_character",
            "clock": "world_clock",
            "declaration": "intent",
        },
    }


# -- confirm facts & deviations ---------------------------------------------


def _diff_value(
    index: int, default: Any, confirmed: Any, path: str, out: list[dict[str, Any]],
) -> None:
    prefix = f"{path}." if path else ""
    if isinstance(default, Mapping) and isinstance(confirmed, Mapping):
        keys = sorted(set(str(key) for key in default) | set(str(key) for key in confirmed))
        for key in keys:
            if key == "duration_from":
                continue
            old = default.get(key)
            new = confirmed.get(key)
            if isinstance(old, Mapping) and isinstance(new, Mapping):
                _diff_value(index, old, new, f"{prefix}{key}", out)
            elif old != new:
                out.append({
                    "path": f"defaults[{index}].value.{prefix}{key}",
                    "default": deepcopy(old), "confirmed": deepcopy(new),
                })
        return
    if default != confirmed:
        out.append({
            "path": f"defaults[{index}].value" if not path else f"defaults[{index}].value.{path}",
            "default": deepcopy(default), "confirmed": deepcopy(confirmed),
        })


def resolve_confirmed_facts(
    record: Mapping[str, Any], spell: Mapping[str, Any], spell_id: str,
    confirmed_facts: Any,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate ``confirmed_facts`` against the reservation's defaults."""

    raw_auto_facts = record.get("auto_facts")
    auto_facts: Mapping[str, Any] = raw_auto_facts if isinstance(raw_auto_facts, Mapping) else {}
    raw_defaults = auto_facts.get("defaults")
    defaults: list[dict[str, Any]] = (
        [dict(item) for item in raw_defaults if isinstance(item, Mapping)]
        if isinstance(raw_defaults, list) else []
    )
    if confirmed_facts is None:
        return deepcopy(defaults), []
    if not isinstance(confirmed_facts, list) or len(confirmed_facts) != len(defaults):
        raise NarrativeRefusal(
            "confirmed_fact_invalid",
            "confirmed_facts must list one fact per declared auto-facts default",
        )
    effective: list[dict[str, Any]] = []
    deviations: list[dict[str, Any]] = []
    for index, (default, confirmed) in enumerate(zip(defaults, confirmed_facts)):
        if not isinstance(confirmed, Mapping):
            raise NarrativeRefusal("confirmed_fact_invalid", f"confirmed_facts[{index}] must be an object")
        unknown = sorted(
            str(key) for key in confirmed if key not in {"slot", "target", "id", "value"}
        )
        if unknown:
            raise NarrativeRefusal(
                "confirmed_fact_invalid", f"confirmed_facts[{index}] has unknown field: {unknown[0]}",
            )
        for key in ("slot", "target", "id"):
            if str(confirmed.get(key) or "") != str(default.get(key) or ""):
                raise NarrativeRefusal(
                    "confirmed_fact_invalid",
                    f"confirmed_facts[{index}].{key} must match the reserved default",
                )
        try:
            validate_fact_value(str(default["slot"]), spell_id, confirmed.get("value"))
        except ValueError as exc:
            raise NarrativeRefusal(
                "confirmed_fact_invalid", f"confirmed_facts[{index}].value: {exc}",
            ) from None
        _diff_value(index, default.get("value") or {}, confirmed.get("value") or {}, "", deviations)
        effective.append({
            "slot": str(default["slot"]), "target": str(default["target"]),
            "id": str(default["id"]), "value": deepcopy(confirmed.get("value") or {}),
        })
    return effective, deviations


# -- events -----------------------------------------------------------------


def reserved_event(record: Mapping[str, Any]) -> dict[str, Any]:
    return {"type": "dnd2024.spell.narrative_reserved", **deepcopy(dict(record))}


def confirmed_event(
    record: Mapping[str, Any], *, deviations: list[dict[str, Any]],
    material_confirmed: bool, confirmed_at_minute: int,
    confirmed_facts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    event: dict[str, Any] = {
        "type": "dnd2024.spell.narrative_confirmed",
        "reservation_id": str(record["reservation_id"]),
        "actor_id": str(record["actor_id"]),
        "spell_ref": str(record["spell_ref"]),
        "slot_level": int(record.get("slot_level") or 0),
        "ritual": bool(record.get("ritual")),
        "deviations": deepcopy(deviations),
        "material_confirmed": bool(material_confirmed),
        "confirmed_at_minute": int(confirmed_at_minute),
    }
    if confirmed_facts is not None:
        event["confirmed_facts"] = deepcopy(confirmed_facts)
    return event


def rejected_event(
    record: Mapping[str, Any], *, reason: str = "", rejected_at_minute: int,
) -> dict[str, Any]:
    return {
        "type": "dnd2024.spell.narrative_rejected",
        "reservation_id": str(record["reservation_id"]),
        "actor_id": str(record["actor_id"]),
        "spell_ref": str(record["spell_ref"]),
        "reason": str(reason or ""),
        "rejected_at_minute": int(rejected_at_minute),
    }


def narrative_fact_events(
    facts: list[dict[str, Any]], *, spell_ref: str, spell: Mapping[str, Any],
    reservation_id: str, caster_id: str, target_ids: list[str],
    now_minute: int, clock_offset_minutes: int, scene_id: str,
) -> list[dict[str, Any]]:
    """Turn effective auto facts into scene-fact / long-effect events."""

    events: list[dict[str, Any]] = []
    minutes = minutes_for_narrative(dict(spell))
    permanent = narrative_is_permanent(dict(spell))
    for index, fact in enumerate(facts):
        slot = str(fact.get("slot") or "")
        value = deepcopy(dict(fact.get("value") or {}))
        duration_from = value.pop("duration_from", None)
        stamped: int | None = None
        is_permanent = False
        if duration_from == "catalog":
            if minutes is not None:
                stamped = int(now_minute) + int(clock_offset_minutes) + int(minutes)
            elif permanent:
                is_permanent = True
        if slot in {"scene.light_sources", "scene.ambient_light"}:
            kind = "light_sources" if slot == "scene.light_sources" else "ambient_light"
            fact_payload: dict[str, Any] = {"kind": kind, **value}
            if kind == "light_sources":
                fact_payload["id"] = str(fact.get("id") or "")
                if stamped is not None:
                    fact_payload["expires_at_minute"] = stamped
            try:
                action = normalize_scene_action(None, {
                    "type": "scene.fact.set", "fact": fact_payload,
                })
            except SceneFactError as exc:
                raise NarrativeRefusal("confirmed_fact_invalid", str(exc)) from None
            events.append({
                "type": "dnd2024.scene.fact_set",
                "scene_id": scene_id,
                "fact_kind": action["fact_kind"],
                "fact_id": action["fact_id"],
                "value": action["value"],
                "label": action["label"],
                "visibility": action["visibility"],
            })
            continue
        if slot in _EFFECT_SLOTS:
            if slot == "caster.long_effect":
                owner = caster_id
            else:
                if len(target_ids) != 1:
                    raise NarrativeRefusal(
                        "confirmed_fact_invalid",
                        "target.long_effect needs exactly one declared target actor",
                    )
                owner = target_ids[0]
            payload: dict[str, Any] = {
                "kind": "spell",
                "detail": deepcopy(dict(value.get("detail") or {})),
                "source": {
                    "type": "spell", "ref": spell_ref, "reservation_id": reservation_id,
                },
                "visibility": str(value.get("visibility") or "public"),
            }
            if is_permanent:
                payload["expires_at"] = None
                payload["duration"] = "until_dispelled"
            elif stamped is not None:
                payload["expires_at"] = stamped
            else:
                payload["expires_at"] = int(now_minute) + int(clock_offset_minutes)
            events.append({
                "type": "dnd2024.long_effect.applied",
                "actor_id": owner,
                "effect_id": f"{reservation_id}:{index}",
                "effect": payload,
            })
            continue
        raise NarrativeRefusal("confirmed_fact_invalid", f"unknown auto facts slot: {slot}")
    return events


# -- reducer ----------------------------------------------------------------

_RESERVED_KEYS = (
    "reservation_id", "actor_id", "spell_ref", "slot_level", "ritual",
    "declarations", "auto_facts", "material_check", "created_at_minute",
    "status",
)


def _trim_closed(reservations: dict[str, Any]) -> None:
    closed = [
        key for key, record in reservations.items()
        if isinstance(record, Mapping) and record.get("status") != "pending"
    ]
    for key in closed[:-MAX_CLOSED] if len(closed) > MAX_CLOSED else []:
        reservations.pop(key, None)


def reduce_narrative_event(snapshot: dict[str, Any], event: Mapping[str, Any]) -> bool:
    """Apply one ``dnd2024.spell.narrative_*`` event to the state snapshot."""

    event_type = str(event.get("type") or "")
    state = snapshot.get("ruleset_state")
    if not isinstance(state, dict):
        return False
    if event_type == "dnd2024.spell.narrative_reserved":
        reservations = state.get("reservations")
        if not isinstance(reservations, dict):
            reservations = {}
            state["reservations"] = reservations
        record = {
            key: deepcopy(event.get(key))
            for key in _RESERVED_KEYS
            if key in event
        }
        if not record.get("reservation_id"):
            raise ValueError("narrative reserved needs a reservation_id")
        reservations[str(record["reservation_id"])] = record
        _trim_closed(reservations)
        return True
    if event_type == "dnd2024.spell.narrative_confirmed":
        reservations = state.get("reservations")
        if not isinstance(reservations, dict):
            return True
        confirmed_record = reservations.get(str(event.get("reservation_id") or ""))
        if isinstance(confirmed_record, dict):
            confirmed_record["status"] = "confirmed"
            confirmed_record["confirmed_at_minute"] = event.get("confirmed_at_minute")
            confirmed_record["deviations"] = deepcopy(event.get("deviations") or [])
            confirmed_record["material_confirmed"] = bool(event.get("material_confirmed"))
            if "confirmed_facts" in event:
                confirmed_record["confirmed_facts"] = deepcopy(event.get("confirmed_facts"))
        return True
    if event_type == "dnd2024.spell.narrative_rejected":
        reservations = state.get("reservations")
        if not isinstance(reservations, dict):
            return True
        rejected_record = reservations.get(str(event.get("reservation_id") or ""))
        if isinstance(rejected_record, dict):
            rejected_record["status"] = "rejected"
            rejected_record["rejected_at_minute"] = event.get("rejected_at_minute")
            rejected_record["reason"] = str(event.get("reason") or "")
        return True
    return False


__all__ = [
    "MAX_CLOSED",
    "MAX_PENDING",
    "MAX_REASON",
    "NarrativeRefusal",
    "auto_facts_snapshot",
    "character_item_rows",
    "confirmed_event",
    "material_check",
    "narrative_fact_events",
    "pending_count",
    "reduce_narrative_event",
    "rejected_event",
    "reservation_id_for",
    "reservation_record",
    "reserved_event",
    "resolve_confirmed_facts",
    "validate_declarations",
]

"""Narrative spell declarations: contract reader and load-time validator.

A ``spell_narrative`` entity is the explicit declaration for an out-of-combat
utility spell that has no ``spell_effects`` entry.  The entity is data only:
the field engine reads it through :func:`narrative_entry` /
:func:`narrative_spell_ids`, and ``validate_spell_descriptions`` checks every
entity once when a bundle is loaded.

The shape is closed: unknown fields, reference-style keys (``*_ref`` /
``*_refs`` -- the bundle loader would treat them as entity references, and
spells are not entities), execution keys and out-of-contract auto-fact slots
are refused rather than ignored.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

NARRATIVE_KIND = "spell_narrative"
NARRATIVE_AUTOMATION_LEVEL = "guided"
MAX_SUMMARY = 2000
MAX_AUTO_FACTS = 8

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_]*$")
_SNAKE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")

_ENTRY_FIELDS = frozenset({
    "schema_version", "kind", "id", "source_ref", "automation_level", "spell",
    "summary", "summaries", "labels", "targets", "auto_facts", "content_pack",
})
_TARGET_KINDS = frozenset({"self", "object", "place", "creature", "other"})
_FACT_SLOTS = frozenset({
    "scene.light_sources", "scene.ambient_light",
    "caster.long_effect", "target.long_effect",
})
_FACT_TARGETS = frozenset({"caster", "declared", "scene"})
_SCENE_SLOTS = frozenset({"scene.light_sources", "scene.ambient_light"})
_EFFECT_SLOTS = frozenset({"caster.long_effect", "target.long_effect"})
_FORBIDDEN_KEYS = frozenset({
    "python", "javascript", "script", "code", "eval", "module", "callable",
})


class NarrativeConfigError(ValueError):
    """Raised when a bundled narrative-spell entity is malformed."""


def _fail(entity_id: str, message: str) -> NarrativeConfigError:
    return NarrativeConfigError(f"spell narrative {entity_id or '<unknown>'}: {message}")


def _has_forbidden_key(value: Any) -> str | None:
    """Return the first forbidden key in a nested JSON value, if any."""

    if isinstance(value, Mapping):
        for raw_key, item in value.items():
            key = str(raw_key)
            if key in _FORBIDDEN_KEYS or key.endswith("_ref") or key.endswith("_refs"):
                return key
            nested = _has_forbidden_key(item)
            if nested is not None:
                return nested
    elif isinstance(value, list):
        for item in value:
            nested = _has_forbidden_key(item)
            if nested is not None:
                return nested
    return None


def _check_text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where} must be a non-empty string")
    return value.strip()


def _validate_targets(targets: Any) -> dict[str, Any]:
    if not isinstance(targets, Mapping):
        raise ValueError("targets must be an object")
    unknown = sorted(str(key) for key in targets if key not in {"kind", "required", "max"})
    if unknown:
        raise ValueError(f"targets has unknown fields: {unknown[0]}")
    kind = targets.get("kind")
    if kind not in _TARGET_KINDS:
        raise ValueError("targets.kind must be one of self, object, place, creature, other")
    required = targets.get("required")
    if not isinstance(required, bool):
        raise ValueError("targets.required must be a boolean")
    maximum = targets.get("max")
    if not isinstance(maximum, int) or isinstance(maximum, bool) or not 1 <= maximum <= 8:
        raise ValueError("targets.max must be an integer from 1 to 8")
    if kind == "self":
        if required or maximum != 1:
            raise ValueError("self targets take no declarations (required false, max 1)")
    elif not required:
        raise ValueError("non-self targets require declarations (required true)")
    return {"kind": str(kind), "required": required, "max": int(maximum)}


def validate_fact_value(slot: str, spell_id: str, value: Any) -> dict[str, Any]:
    """Validate one auto-fact ``value`` for a slot; return it unchanged.

    A draft ``value`` keeps the ``duration_from: "catalog"`` marker; the
    engine resolves concrete deadlines only at GM confirmation.
    """

    if not isinstance(value, Mapping) or not value:
        raise ValueError("auto_facts[].value must be a non-empty object")
    forbidden = _has_forbidden_key(value)
    if forbidden is not None:
        raise ValueError(f"auto_facts[].value may not contain {forbidden!r}")
    if slot == "scene.light_sources":
        allowed = {"label", "radius_ft", "level", "ref", "visibility", "duration_from"}
        extra = sorted(str(key) for key in value if key not in allowed)
        if extra:
            raise ValueError(f"light_sources value has unknown field: {extra[0]}")
        if not isinstance(value.get("label"), str) or not str(value["label"]).strip():
            raise ValueError("light_sources value.label must be a non-empty string")
        if len(str(value["label"])) > 80:
            raise ValueError("light_sources value.label must be at most 80 characters")
        radius = value.get("radius_ft")
        if not isinstance(radius, int) or isinstance(radius, bool) or not 5 <= radius <= 120:
            raise ValueError("light_sources value.radius_ft must be an integer from 5 to 120")
        if value.get("level") not in {"bright", "dim"}:
            raise ValueError("light_sources value.level must be bright or dim")
        ref = value.get("ref")
        if not isinstance(ref, str) or ref != f"spell:{spell_id}":
            raise ValueError("light_sources value.ref must be spell:<spell>")
        if value.get("visibility") not in (None, "public", "gm"):
            raise ValueError("light_sources value.visibility must be public or gm")
        if value.get("duration_from") not in (None, "catalog"):
            raise ValueError("light_sources value.duration_from must be catalog")
    elif slot == "scene.ambient_light":
        allowed = {"level", "visibility", "duration_from"}
        extra = sorted(str(key) for key in value if key not in allowed)
        if extra:
            raise ValueError(f"ambient_light value has unknown field: {extra[0]}")
        if value.get("level") not in {"bright", "dim", "dark"}:
            raise ValueError("ambient_light value.level must be bright, dim or dark")
        if value.get("visibility") not in (None, "public", "gm"):
            raise ValueError("ambient_light value.visibility must be public or gm")
        if value.get("duration_from") not in (None, "catalog"):
            raise ValueError("ambient_light value.duration_from must be catalog")
    elif slot in _EFFECT_SLOTS:
        allowed = {"detail", "visibility", "duration_from"}
        extra = sorted(str(key) for key in value if key not in allowed)
        if extra:
            raise ValueError(f"{slot} value has unknown field: {extra[0]}")
        detail = value.get("detail")
        if detail is not None and not isinstance(detail, Mapping):
            raise ValueError(f"{slot} value.detail must be an object")
        if value.get("visibility") not in (None, "public", "gm"):
            raise ValueError(f"{slot} value.visibility must be public or gm")
        if value.get("duration_from") not in (None, "catalog"):
            raise ValueError(f"{slot} value.duration_from must be catalog")
    else:
        raise ValueError(f"unknown auto_facts slot: {slot}")
    return dict(value)


def _validate_auto_fact(fact: Any, spell_id: str) -> dict[str, Any]:
    if not isinstance(fact, Mapping):
        raise ValueError("auto_facts entries must be objects")
    unknown = sorted(str(key) for key in fact if key not in {"slot", "target", "id", "value"})
    if unknown:
        raise ValueError(f"auto_facts entry has unknown field: {unknown[0]}")
    slot = fact.get("slot")
    if slot not in _FACT_SLOTS:
        raise ValueError(f"unknown auto_facts slot: {slot!r}")
    target = fact.get("target")
    if target not in _FACT_TARGETS:
        raise ValueError("auto_facts entry target must be caster, declared or scene")
    fact_id = fact.get("id")
    if not isinstance(fact_id, str) or not _ID_RE.fullmatch(fact_id):
        raise ValueError("auto_facts entry id must match [a-z0-9][a-z0-9_]*")
    if slot == "scene.ambient_light" and target not in {"scene", "declared"}:
        raise ValueError("ambient_light must target the scene")
    if slot == "caster.long_effect" and target not in {"caster"}:
        raise ValueError("caster.long_effect must target caster")
    if slot == "target.long_effect" and target not in {"declared", "caster"}:
        raise ValueError("target.long_effect must target declared or caster")
    validate_fact_value(str(slot), spell_id, fact.get("value"))
    return {
        "slot": str(slot), "target": str(target),
        "id": fact_id, "value": dict(fact["value"]),
    }


def _validate_entry_shape(entry: Mapping[str, Any], spell_ids: frozenset[str]) -> None:
    entity_id = str(entry.get("id") or "")
    unknown = sorted(str(key) for key in entry if key not in _ENTRY_FIELDS)
    if unknown:
        raise _fail(entity_id, f"unknown field: {unknown[0]}")
    if entry.get("schema_version") != 1:
        raise _fail(entity_id, "schema_version must be 1")
    if entry.get("kind") != NARRATIVE_KIND:
        raise _fail(entity_id, f"kind must be {NARRATIVE_KIND}")
    if not isinstance(entity_id, str) or not _SNAKE.fullmatch(entity_id):
        raise _fail(entity_id, "id must be a bare snake_case spell id")
    if not _check_source_ref(entry.get("source_ref")):
        raise _fail(entity_id, "source_ref must start with srd-5.2.1:p")
    if entry.get("automation_level") != NARRATIVE_AUTOMATION_LEVEL:
        raise _fail(entity_id, f"automation_level must be {NARRATIVE_AUTOMATION_LEVEL}")
    if entry.get("spell") != entity_id:
        raise _fail(entity_id, "spell must equal id and be the bare spell id")
    if entity_id not in spell_ids:
        raise _fail(entity_id, "spell is not in the spell catalog")
    summary = entry.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise _fail(entity_id, "summary must be a non-empty string")
    if len(summary) > MAX_SUMMARY:
        raise _fail(entity_id, f"summary must be at most {MAX_SUMMARY} characters")
    for key in ("summaries", "labels"):
        raw = entry.get(key)
        if raw is None:
            continue
        if not isinstance(raw, Mapping) or not raw:
            raise _fail(entity_id, f"{key} must be a non-empty object")
        for locale, text in raw.items():
            if not isinstance(locale, str) or not locale.strip():
                raise _fail(entity_id, f"{key} has an empty locale key")
            if not isinstance(text, str) or not text.strip():
                raise _fail(entity_id, f"{key}.{locale} must be a non-empty string")
    try:
        _validate_targets(entry.get("targets"))
    except ValueError as exc:
        raise _fail(entity_id, str(exc)) from None
    facts = entry.get("auto_facts")
    if not isinstance(facts, list):
        raise _fail(entity_id, "auto_facts must be a list")
    if len(facts) > MAX_AUTO_FACTS:
        raise _fail(entity_id, f"auto_facts may contain at most {MAX_AUTO_FACTS} entries")
    seen_slots: set[tuple[str, str, str]] = set()
    for fact in facts:
        try:
            normalized = _validate_auto_fact(fact, entity_id)
        except ValueError as exc:
            raise _fail(entity_id, str(exc)) from None
        fact_key = (normalized["slot"], normalized["target"], normalized["id"])
        if fact_key in seen_slots:
            raise _fail(entity_id, f"duplicate auto_facts entry: {normalized['slot']}/{normalized['id']}")
        seen_slots.add(fact_key)


def _check_source_ref(raw: Any) -> bool:
    return isinstance(raw, str) and raw.startswith("srd-5.2.1:p")


def validate_narrative_entry(entry: Any, spell_ids: frozenset[str]) -> None:
    """Validate one ``spell_narrative`` entity; raise NarrativeConfigError."""

    if not isinstance(entry, Mapping):
        raise NarrativeConfigError("spell narrative entity must be an object")
    _validate_entry_shape(entry, spell_ids)


def _catalog_spell_ids(bundle: Any) -> frozenset[str]:
    raw = bundle.get("spell_catalog", "srd_spells")
    rows = raw.get("spells") if isinstance(raw, Mapping) else None
    ids: set[str] = set()
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, Mapping) and row.get("id"):
                ids.add(str(row["id"]))
    elif isinstance(rows, Mapping):
        ids.update(str(key) for key in rows)
    return frozenset(ids)


def validate_narrative_entities(bundle: Any) -> None:
    """Validate every narrative entry against the bundle's spell catalog."""

    entries = bundle.list(NARRATIVE_KIND)
    if not entries:
        return
    spell_ids = _catalog_spell_ids(bundle)
    for entry in entries:
        validate_narrative_entry(entry, spell_ids)


def narrative_entry(bundle: Any, spell_id: str) -> dict[str, Any] | None:
    """Return the narrative entity for a bare spell id, or ``None``."""

    bare = str(spell_id or "").strip().removeprefix("spell:")
    if not bare:
        return None
    raw = bundle.get(NARRATIVE_KIND, bare)
    if not isinstance(raw, Mapping):
        return None
    if str(raw.get("kind") or "") != NARRATIVE_KIND:
        return None
    if str(raw.get("spell") or "") != bare:
        return None
    return dict(raw)


def narrative_spell_ids(bundle: Any) -> frozenset[str]:
    """Bare spell ids declared as narrative spells in this bundle."""

    entries = bundle.list(NARRATIVE_KIND)
    return frozenset(
        str(entry.get("id"))
        for entry in entries
        if isinstance(entry, Mapping)
        and str(entry.get("kind") or "") == NARRATIVE_KIND
        and entry.get("id")
    )


__all__ = [
    "NARRATIVE_AUTOMATION_LEVEL",
    "NARRATIVE_KIND",
    "NarrativeConfigError",
    "narrative_entry",
    "narrative_spell_ids",
    "validate_fact_value",
    "validate_narrative_entities",
    "validate_narrative_entry",
]

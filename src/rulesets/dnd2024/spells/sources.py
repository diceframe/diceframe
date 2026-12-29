"""Canonical spell provenance helpers for source-pinned D&D 2024 spells.

A character may learn or prepare a third-party spell under one enabled-pack
order (for example, in the no-instance character builder) and later play inside
a game bound to another module that defines a different spell under the same
bare ``spell:<id>`` key. Recording the provider source label (such as
``module:aa-custom``) on non-SRD spell bindings keeps that character's spell
pinned to its original source across combat, rest, advancement, and save/load,
and fails closed if that source is later disabled rather than silently
substituting another pack's spell.

Pure-SRD characters record no ``spell_sources`` map at all, preserving exact
backwards compatibility with existing saves and fixtures.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

CORE_SPELL_SOURCE = "core:srd"


def _clean_source_map(raw: Any) -> dict[str, str]:
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, str] = {}
    for key, value in raw.items():
        if isinstance(key, str) and key and isinstance(value, str) and value:
            out[key] = value
    return out


def character_spell_sources(character: Mapping[str, Any] | None) -> dict[str, str]:
    """Return persisted ``{spell_ref: source_label}`` bindings for one character."""

    if not isinstance(character, Mapping):
        return {}
    merged: dict[str, str] = {}
    build = character.get("build")
    if isinstance(build, Mapping):
        choices = build.get("class_spell_choices")
        if isinstance(choices, Mapping):
            merged.update(_clean_source_map(choices.get("spell_sources")))
    spellcasting = character.get("spellcasting")
    if isinstance(spellcasting, Mapping):
        block = spellcasting.get("class")
        if isinstance(block, Mapping):
            merged.update(_clean_source_map(block.get("spell_sources")))
    return merged


def actor_spell_source(actor: Mapping[str, Any] | None, spell_ref: str) -> str:
    """Return the pinned provider source label for ``spell_ref`` on an actor view."""

    if not isinstance(actor, Mapping) or not spell_ref:
        return ""
    raw = actor.get("spell_sources")
    if not isinstance(raw, Mapping):
        return ""
    value = raw.get(spell_ref)
    return str(value) if isinstance(value, str) and value else ""


def parse_explicit_spell_sources(raw: Any) -> tuple[dict[str, str], list[str]]:
    """Validate optional ``spell_sources`` submitted inside ``class_spell_choices``."""

    if raw is None:
        return {}, []
    if not isinstance(raw, Mapping):
        return {}, ["spell_sources must be an object mapping spell refs to source labels"]
    parsed: dict[str, str] = {}
    errors: list[str] = []
    for key, value in raw.items():
        if not isinstance(key, str) or not key.startswith("spell:") or len(key) <= len("spell:"):
            errors.append(f"spell_sources contains invalid spell ref: {key!r}")
            continue
        if not isinstance(value, str) or not value.strip():
            errors.append(f"spell_sources[{key}] must be a non-empty source label")
            continue
        parsed[key] = value.strip()
    return parsed, errors


def all_class_spell_refs(block: Mapping[str, Any] | None) -> list[str]:
    """Collect every class-owned spell ref currently held by a spellcasting block."""

    if not isinstance(block, Mapping):
        return []
    refs: list[str] = []
    for key in ("cantrip_refs", "prepared_spell_refs", "spellbook_refs"):
        for item in block.get(key) or ():
            if isinstance(item, str) and item:
                refs.append(item)
    grants = block.get("spell_grant_choices")
    if isinstance(grants, Mapping):
        for entry in grants.values():
            if isinstance(entry, Mapping):
                for item in entry.get("spells") or ():
                    if isinstance(item, str) and item:
                        refs.append(item)
    free_slots = block.get("free_cast_slots")
    if isinstance(free_slots, Mapping):
        for entry in free_slots.values():
            if isinstance(entry, Mapping):
                ref = entry.get("spell_ref")
                if isinstance(ref, str) and ref:
                    refs.append(ref)
    return list(dict.fromkeys(refs))


def merge_spell_sources(
    catalog: Any,
    refs: Iterable[str],
    *,
    existing: Mapping[str, str] | None = None,
    explicit: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Bind each non-SRD spell ref to its canonical provider source label.

    Resolution priority per ref:
    1. Explicit source in the current submission (e.g., replay/rebuild).
    2. Existing binding already recorded on the character.
    3. Active catalog's winning provider for a newly picked spell.

    Core SRD spells (``core:srd``) are intentionally omitted so pure-SRD
    characters remain byte-for-byte unchanged.
    """

    explicit_map = explicit or {}
    existing_map = existing or {}
    result: dict[str, str] = {}
    for ref in refs:
        if not isinstance(ref, str) or not ref:
            continue
        source = str(explicit_map.get(ref) or existing_map.get(ref) or "")
        if not source:
            provider = getattr(catalog, "provider_source", None)
            if callable(provider):
                source = str(provider(ref) or "")
        if source and source != CORE_SPELL_SOURCE:
            result[ref] = source
    return result


__all__ = [
    "CORE_SPELL_SOURCE",
    "actor_spell_source",
    "all_class_spell_refs",
    "character_spell_sources",
    "merge_spell_sources",
    "parse_explicit_spell_sources",
]

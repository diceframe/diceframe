"""Traceable permanent corrections on ``ruleset_character``.

Every lasting change to a character's numbers carries its source: the SRD
manual you studied names the item instance it came from, and the ledger entry
keeps what it changed (``before``/``after``) next to the effect.  The numbers
themselves still live in ``canonical.abilities`` as before -- the ledger is the
audit trail and the character card's "where did this correction come from"
section, never a second ability store that readers would have to reconcile.

Authority is incremental like ability score improvements: applying a manual
adds its bonus to the current score (capped at the declared maximum), and the
recorded ledger is re-applied on the same terms when a saved character is
rebuilt from its creation choices (``normalize_character_submission``).
Otherwise a rest or a re-import would silently delete a permanent increase
that cannot be earned back.

The item that paid out is marked spent on its instance state
(``equipment.item_state[instance_id].permanent_effect_spent``) -- the SRD book
"loses its magic" rather than being consumed.  Reading is fail closed: a
malformed ledger grants nothing and a second application is refused.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from ..items.composition import item_definition_id
from ..items.errors import ItemActivationError
from ..items.permanent import (
    MAX_PERMANENT_BONUS,
    MAX_PERMANENT_MAXIMUM,
    validate_permanent_effect_declaration,
)
from .item_targets import owned_item_instances
from .primitives import ABILITY_IDS, ability_modifier

#: Canonical field holding the ledger (next to ``forms`` / ``conditions``).
PERMANENT_MODIFIERS_FIELD = "permanent_modifiers"

#: ``equipment.item_state[instance_id]`` flag: the item's magic is spent.
ITEM_EFFECT_SPENT_KEY = "permanent_effect_spent"

PERMANENT_MODIFIER_OPS = frozenset({"modify_ability"})
_SOURCE_KINDS = frozenset({"item"})

_ENTRY_KEYS = frozenset({"id", "source", "effects", "applied_revision"})
_SOURCE_KEYS = frozenset({"kind", "ref", "instance_id"})
_ABILITY_EFFECT_KEYS = frozenset({
    "op", "ability", "bonus", "maximum", "before", "after",
})


class PermanentModifierError(ValueError):
    """A permanent modifier operation is illegal; ``code`` is machine-readable."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_ability_effect(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping) or set(raw) != _ABILITY_EFFECT_KEYS:
        return None
    if raw.get("op") not in PERMANENT_MODIFIER_OPS:
        return None
    if raw.get("ability") not in ABILITY_IDS:
        return None
    if not all(
        _is_int(raw.get(field)) for field in ("bonus", "maximum", "before", "after")
    ):
        return None
    if not 1 <= int(raw["bonus"]) <= MAX_PERMANENT_BONUS:
        return None
    if not 1 <= int(raw["maximum"]) <= MAX_PERMANENT_MAXIMUM:
        return None
    if int(raw["before"]) < 0 or int(raw["after"]) < 0:
        return None
    return {field: raw[field] for field in (
        "op", "ability", "bonus", "maximum", "before", "after",
    )}


def _valid_ledger_entry(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping) or set(raw) != _ENTRY_KEYS:
        return None
    ident = raw.get("id")
    if not isinstance(ident, str) or not ident.strip():
        return None
    source = raw.get("source")
    if not isinstance(source, Mapping) or set(source) != _SOURCE_KEYS:
        return None
    kind = source.get("kind")
    ref = source.get("ref")
    instance_id = source.get("instance_id")
    if kind not in _SOURCE_KINDS or not isinstance(ref, str) or not ref.startswith("item:"):
        return None
    if "@" in ref or not isinstance(instance_id, str) or not instance_id:
        return None
    effects = raw.get("effects")
    if not isinstance(effects, list) or not effects:
        return None
    parsed_effects = [_valid_ability_effect(effect) for effect in effects]
    if any(effect is None for effect in parsed_effects):
        return None
    revision = raw.get("applied_revision")
    if not _is_int(revision) or int(revision) < 0:
        return None
    return {
        "id": ident,
        "source": {"kind": kind, "ref": ref, "instance_id": instance_id},
        "effects": parsed_effects,
        "applied_revision": int(revision),
    }


def validated_permanent_modifier_ledger(raw: Any) -> list[dict[str, Any]] | None:
    """Normalized ledger, ``[]`` when absent, ``None`` when the shape is invalid."""

    if raw is None:
        return []
    if not isinstance(raw, list):
        return None
    entries: list[dict[str, Any]] = []
    for item in raw:
        entry = _valid_ledger_entry(item)
        if entry is None:
            return None
        entries.append(entry)
    if len({entry["id"] for entry in entries}) != len(entries):
        return None
    return entries


def permanent_modifier_ledger(canonical: Any) -> list[dict[str, Any]]:
    """The canonical ledger, or ``[]`` when absent or malformed (fail closed)."""

    if not isinstance(canonical, Mapping):
        return []
    return validated_permanent_modifier_ledger(
        canonical.get(PERMANENT_MODIFIERS_FIELD),
    ) or []


def next_permanent_modifier_id(entries: list[dict[str, Any]]) -> str:
    """Smallest unused ``pm-<n>`` id; ids are never reused after tampering."""

    used = {str(entry.get("id") or "") for entry in entries}
    number = 1
    while f"pm-{number}" in used:
        number += 1
    return f"pm-{number}"


def _ability_name(bundle: Any, ability: str) -> str:
    entity = bundle.get("ability", ability) if bundle is not None else None
    if isinstance(entity, Mapping) and isinstance(entity.get("name"), str) and entity["name"]:
        return str(entity["name"])
    return ability


def permanent_modifier_rows(bundle: Any, canonical: Any) -> list[dict[str, Any]]:
    """Localized, presentation-ready rows for the character card.

    The effect text is structured (ability id, localized ability name, bonus,
    maximum, before/after) so the frontend renders it in the player's language
    from one template instead of the ruleset hardcoding prose.
    """

    entries = permanent_modifier_ledger(canonical)
    if not entries:
        return []
    rows: list[dict[str, Any]] = []
    for entry in entries:
        source = entry["source"]
        item_id = item_definition_id(source["ref"])
        item = bundle.get("item", item_id) if bundle is not None else None
        item = item if isinstance(item, Mapping) else {}
        name = item.get("name")
        if not isinstance(name, str) or not name:
            name = item_id.replace("_", " ").strip().title()
        effects = [
            {
                **effect,
                "ability_name": _ability_name(bundle, effect["ability"]),
            }
            for effect in entry["effects"]
        ]
        rows.append({
            "id": entry["id"],
            "kind": source["kind"],
            "source_ref": source["ref"],
            "name": str(name),
            "effects": effects,
            "applied_revision": entry["applied_revision"],
        })
    return rows


def permanent_modifier_projection(bundle: Any, canonical: Any) -> dict[str, Any]:
    """The legacy-sheet projection; omitted when there are no modifiers."""

    rows = permanent_modifier_rows(bundle, canonical)
    return {"permanent_modifiers": rows} if rows else {}


def _apply_modify_ability_effect(effect: Mapping[str, Any], abilities: dict[str, Any]) -> None:
    ability = str(effect["ability"])
    current = abilities.get(ability)
    if not _is_int(current):
        raise PermanentModifierError(
            "ABILITIES_INVALID", f"canonical ability {ability} is not an integer",
        )
    bonus = int(effect["bonus"])
    maximum = int(effect["maximum"])
    # ``max(current, maximum)``: a score already above the cap (epic boon) is
    # never lowered by re-applying a ledger whose cap is lower.
    abilities[ability] = min(max(int(current), maximum), int(current) + bonus)


def _apply_con_hit_point_change(
    canonical: dict[str, Any], before: int, after: int,
) -> None:
    """Raise max/current HP when a Con increase moves the modifier.

    SRD 5.2.1: a Constitution modifier change applies as though it had been
    the new modifier from level 1.  Same formula as level-up's retrospective
    Con adjustment, so a manual and an ASI can never disagree about the total.
    """

    delta = ability_modifier(after) - ability_modifier(before)
    if delta == 0:
        return
    build = canonical.get("build")
    level = build.get("level", 1) if isinstance(build, Mapping) else 1
    if not _is_int(level) or int(level) < 1:
        level = 1
    resources = canonical.get("resources")
    if not isinstance(resources, dict):
        return
    max_hp = resources.get("max_hp")
    hp = resources.get("hp")
    if not _is_int(max_hp) or not _is_int(hp):
        return
    gain = int(level) * delta
    new_max = int(max_hp) + gain
    resources["max_hp"] = new_max
    resources["hp"] = min(new_max, int(hp) + gain)


def _refresh_derived(bundle: Any, canonical: dict[str, Any]) -> None:
    # Dynamic import: ``progression.advancement`` imports ``character.builder``,
    # which imports this module for the projection, so a static edge here would
    # close an import cycle.  Same pattern as ``item_targets`` reaching the
    # generic command layer.
    import importlib

    advancement = importlib.import_module("src.rulesets.dnd2024.progression.advancement")
    advancement.Dnd2024AdvancementEngine(bundle).refresh_derived(canonical)


def _append_entry(
    canonical: dict[str, Any],
    ledger: list[dict[str, Any]],
    *,
    item_ref: str,
    instance_id: str,
    effect: dict[str, Any],
    applied_revision: int,
) -> None:
    ledger.append({
        "id": next_permanent_modifier_id(ledger),
        "source": {
            "kind": "item",
            "ref": item_ref,
            "instance_id": instance_id,
        },
        "effects": [effect],
        "applied_revision": applied_revision,
    })
    canonical[PERMANENT_MODIFIERS_FIELD] = ledger


def apply_item_permanent_effect(
    sheet: Mapping[str, Any], bundle: Any, request: Mapping[str, Any],
) -> dict[str, Any]:
    """Apply one held item's permanent effect; return a new canonical character.

    The caller's sheet and canonical are never mutated.  The explicit request
    names the held instance (``{"item_ref": "item:<id>", "instance_id":
    "inst-<n>"}``); studying is an out-of-combat authoritative operation, so
    the caller is asserting the declared study time has been completed.
    """

    if not isinstance(request, Mapping):
        raise PermanentModifierError("INVALID_REQUEST", "request must be an object")
    item_id = item_definition_id(request.get("item_ref"))
    instance_id = str(request.get("instance_id") or "").strip()
    if not item_id or not instance_id:
        raise PermanentModifierError(
            "INVALID_REQUEST", "item_ref and instance_id are required",
        )
    item_ref = f"item:{item_id}"
    source_canonical = sheet.get("ruleset_character") if isinstance(sheet, Mapping) else None
    if not isinstance(source_canonical, Mapping):
        raise PermanentModifierError(
            "CHARACTER_NOT_RULESET", "character has no ruleset_character state",
        )
    canonical = deepcopy(source_canonical)
    raw_ledger = canonical.get(PERMANENT_MODIFIERS_FIELD)
    ledger = validated_permanent_modifier_ledger(raw_ledger)
    if ledger is None:
        raise PermanentModifierError(
            "LEDGER_INVALID", "permanent_modifiers ledger has an invalid shape",
        )
    owned = owned_item_instances(sheet, canonical)
    matches = [
        entry for entry in owned if str(entry.get("instance_id") or "") == instance_id
    ]
    if not matches or str(matches[0].get("item_ref") or "") != item_ref:
        raise PermanentModifierError(
            "ITEM_NOT_HELD",
            f"character does not hold {item_ref} as instance {instance_id}",
        )
    if len(matches) > 1 or int(matches[0].get("qty", 1) or 1) != 1:
        raise PermanentModifierError(
            "ITEM_NOT_SINGLE", "the item instance must be a single owned copy",
        )
    if any(
        str(entry["source"].get("instance_id")) == instance_id for entry in ledger
    ):
        raise PermanentModifierError(
            "ITEM_PERMANENT_EFFECT_SPENT",
            f"instance {instance_id} has already granted a permanent effect",
        )
    equipment = canonical.get("equipment")
    if equipment is None:
        equipment = {}
        canonical["equipment"] = equipment
    if not isinstance(equipment, dict):
        raise PermanentModifierError(
            "ITEM_STATE_INVALID", "canonical equipment is not an object",
        )
    item_state = equipment.get("item_state")
    if item_state is not None and not isinstance(item_state, dict):
        raise PermanentModifierError(
            "ITEM_STATE_INVALID", "canonical item_state is not an object",
        )
    instance_state = item_state.get(instance_id) if isinstance(item_state, dict) else None
    if instance_state is not None and not isinstance(instance_state, dict):
        raise PermanentModifierError(
            "ITEM_STATE_INVALID",
            f"item_state for {instance_id} is not an object",
        )
    if isinstance(instance_state, Mapping) and instance_state.get(ITEM_EFFECT_SPENT_KEY) is True:
        raise PermanentModifierError(
            "ITEM_PERMANENT_EFFECT_SPENT",
            f"instance {instance_id} has already lost its magic",
        )
    item = bundle.get("item", item_id) if bundle is not None else None
    if not isinstance(item, Mapping):
        raise PermanentModifierError("ITEM_NOT_FOUND", f"unknown item: {item_ref}")
    try:
        declaration = validate_permanent_effect_declaration(item)
    except ItemActivationError as exc:
        raise PermanentModifierError("PERMANENT_EFFECT_INVALID", str(exc)) from exc
    if declaration is None:
        raise PermanentModifierError(
            "ITEM_HAS_NO_PERMANENT_EFFECT",
            f"{item_ref} declares no permanent_effect",
        )
    if declaration["mode"] != "ability_increase":
        raise PermanentModifierError(
            "UNSUPPORTED_PERMANENT_EFFECT",
            f"unsupported permanent_effect mode: {declaration['mode']}",
        )
    abilities = canonical.get("abilities")
    if not isinstance(abilities, dict):
        raise PermanentModifierError(
            "ABILITIES_INVALID", "canonical abilities are missing",
        )
    ability = str(declaration["ability"])
    bonus = int(declaration["bonus"])
    maximum = int(declaration["maximum"])
    before = abilities.get(ability)
    if not _is_int(before):
        raise PermanentModifierError(
            "ABILITIES_INVALID", f"canonical ability {ability} is not an integer",
        )
    before = int(before)
    if before >= maximum:
        raise PermanentModifierError(
            "ABILITY_AT_MAXIMUM",
            f"{ability} is already at the declared maximum {maximum}",
        )
    after = min(maximum, before + bonus)
    abilities[ability] = after
    if ability == "con":
        _apply_con_hit_point_change(canonical, before, after)
    raw_revision = sheet.get("ruleset_revision", 0) if isinstance(sheet, Mapping) else 0
    applied_revision = int(raw_revision or 0) + 1
    _append_entry(
        canonical,
        ledger,
        item_ref=item_ref,
        instance_id=instance_id,
        effect={
            "op": "modify_ability",
            "ability": ability,
            "bonus": bonus,
            "maximum": maximum,
            "before": before,
            "after": after,
        },
        applied_revision=applied_revision,
    )
    if not isinstance(equipment.get("item_state"), dict):
        equipment["item_state"] = {}
    state = equipment["item_state"].setdefault(instance_id, {})
    if not isinstance(state, dict):
        raise PermanentModifierError(
            "ITEM_STATE_INVALID", f"item_state for {instance_id} is not an object",
        )
    state[ITEM_EFFECT_SPENT_KEY] = True
    _refresh_derived(bundle, canonical)
    return canonical


def preserve_permanent_modifiers(
    bundle: Any, original: Any, rebuilt: dict[str, Any],
) -> dict[str, Any]:
    """Re-apply a saved ledger after a character was rebuilt from its choices.

    ``normalize_character_submission`` replays creation choices (and, above
    level 1, the whole advancement history) from base abilities -- an ability
    score raised by a manual is not part of those choices, so the rebuilt
    canonical would lose it.  The ledger is the only record of that increase:
    re-apply it after the replay (never before, or an ASI the player legally
    took before studying would be validated against already-boosted scores)
    and refresh the ability-dependent derived caches so saves, skills, passive
    Perception, initiative, AC and spell DC all see the boosted score.
    """

    if not isinstance(original, Mapping) or not isinstance(rebuilt, dict):
        return rebuilt
    raw = original.get(PERMANENT_MODIFIERS_FIELD)
    if raw is None:
        return rebuilt
    ledger = validated_permanent_modifier_ledger(raw)
    if ledger is None:
        raise PermanentModifierError(
            "LEDGER_INVALID", "permanent_modifiers ledger has an invalid shape",
        )
    if not ledger:
        rebuilt[PERMANENT_MODIFIERS_FIELD] = []
        return rebuilt
    abilities = rebuilt.get("abilities")
    if not isinstance(abilities, dict):
        raise PermanentModifierError(
            "ABILITIES_INVALID", "rebuilt canonical abilities are missing",
        )
    for entry in ledger:
        for effect in entry["effects"]:
            ability = str(effect["ability"])
            before = abilities.get(ability)
            if not _is_int(before):
                raise PermanentModifierError(
                    "ABILITIES_INVALID",
                    f"rebuilt canonical ability {ability} is not an integer",
                )
            _apply_modify_ability_effect(effect, abilities)
            if ability == "con":
                _apply_con_hit_point_change(
                    rebuilt, int(before), int(abilities[ability]),
                )
    rebuilt[PERMANENT_MODIFIERS_FIELD] = deepcopy(ledger)
    _refresh_derived(bundle, rebuilt)
    return rebuilt

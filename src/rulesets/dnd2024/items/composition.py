"""Generic enchantment layers resolved against a base item.

The SRD magic-item programme decision #2 ("true generic entries"): the entries
for ``Armor +1/+2/+3``, ``Armor of Resistance`` and ``Weapon +1/+2/+3`` declare
only the enchantment layer -- rarity, attunement, worn effects, AC bonus -- and
never restate the base item's stats.  Expanding every base item times every
enchantment would be hundreds of near-identical files whose copies drift.

An instance therefore names two definitions: the layer (``item_ref``) and the
base item (``base_item_ref``).  :func:`resolve_item` is the only place that
turns that pair into one item.  Every reader that needs something the layer
does not own -- the armor base and category, weapon properties, display name --
goes through it.  Readers that only ask a question the layer answers itself
(``requires_attunement``, activation, charges) keep reading the layer directly:
an enchantment layer is authoritative for its own fields, so resolving would
return the same answer.

A layer without a usable base resolves to ``None`` (fail closed).  Falling back
to the layer alone would silently turn "Chain Mail +1" into unarmored
10 + Dexterity while its rarity still claims to be magic armor.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

#: Item types a generic layer may attach to.  Shields have their own concrete
#: ``shield_plus_N`` entries and are not part of this axis.
BASE_KINDS = frozenset({"armor", "weapon"})

#: Display-name placeholder a localized layer name uses (``"{base} +1"``), so
#: one locale entry serves every base item in that locale.
BASE_NAME_PLACEHOLDER = "{base}"

#: Fields that describe the base item's own shape.  An enchantment layer must
#: not declare them: a second copy of ``ac_base`` or ``damage`` on the layer
#: would either silently override the base item or be ignored by the merge,
#: and both outcomes read as "the data said something it did not mean".
BASE_OWNED_FIELDS = frozenset({
    "category", "ac_base", "use_dex", "dex_cap", "strength_minimum",
    "stealth_disadvantage", "damage", "damage_dice", "weight_lb",
})

#: Structural keys of the layer definition itself: the composite keeps the
#: base item's identity and takes the layer's name through the template below.
_LAYER_KEY_FIELDS = frozenset({
    "schema_version", "kind", "id", "item_type", "base_kind", "name",
})


def item_definition_id(value: Any) -> str:
    """Bare item id behind ``item:<id>`` / ``item:<id>@inst-<n>`` (or bare id)."""

    raw = str(value or "").strip().split("@", 1)[0]
    return raw[len("item:"):] if raw.startswith("item:") else raw


def entry_item_refs(entry: Any) -> tuple[str, Any]:
    """``(item_ref, base_item_ref)`` from an equipped entry or a plain ref.

    Readers that historically took a list of ref strings accept either shape:
    a canonical equipment entry carries the layer/base pair on the instance,
    while a plain string names no base (and so can only resolve plain items).
    """

    if isinstance(entry, Mapping):
        return str(entry.get("item_ref") or ""), entry.get("base_item_ref")
    return str(entry or ""), None


def normalize_base_item_ref(value: Any) -> str:
    """Canonical ``item:<id>`` base reference, or ``""`` when malformed."""

    raw = str(value or "").strip()
    if not raw or "@" in raw:
        return ""
    item_id = item_definition_id(raw)
    if not item_id or ":" in item_id:
        return ""
    return f"item:{item_id}"


def is_enchantment_layer(item: Any) -> bool:
    """Whether an item definition is a generic enchantment layer."""

    return isinstance(item, Mapping) and "base_kind" in item


def resolve_item(
    bundle: Any, item_ref: Any, base_item_ref: Any = None,
) -> dict[str, Any] | None:
    """The one resolution entry: the item an instance's ref pair names.

    A plain item definition is returned unchanged (as a copy).  A generic
    layer is merged onto its base item: base fields supply everything the
    layer does not own, layer fields override what it does (rarity, attunement,
    ``ac_bonus``, ``worn``, activation, provenance).  The result carries
    ``base_item_ref`` so downstream readers can still name the base item.

    Returns ``None`` for an unknown item, a layer with a missing/unknown base,
    a base of the wrong item type, or a layer based on another layer: every one
    of those is a declaration the runtime must not guess past.
    """

    item_id = item_definition_id(item_ref)
    if not item_id:
        return None
    layer = bundle.get("item", item_id)
    if not isinstance(layer, Mapping):
        return None
    if not is_enchantment_layer(layer):
        return deepcopy(dict(layer))
    return _merge_layer(bundle, layer, base_item_ref)


def resolve_item_type(bundle: Any, item_ref: Any, base_item_ref: Any = None) -> str:
    """The resolved ``item_type`` an instance's ref pair names, or ``""``."""

    resolved = resolve_item(bundle, item_ref, base_item_ref)
    if resolved is None:
        return ""
    return str(resolved.get("item_type") or "")


def resolve_weapon_profile(
    bundle: Any, weapons: Mapping[str, Any], item_ref: Any,
    base_item_ref: Any = None,
) -> Mapping[str, Any] | None:
    """The combat weapon profile an equipped weapon ref names.

    A plain weapon keeps its own catalog profile.  An item with no catalog
    entry of its own may declare ``weapon_form`` naming the weapon it can be
    wielded as (a magic staff used as a Quarterstaff): the declared form must
    be a profile this bundle actually has, anything else resolves to ``None``
    rather than a guessed weapon.  A generic layer resolves to its base weapon
    first and borrows that base's profile; a layer whose base is missing or is
    not a weapon has none (never guessed).
    """

    item_id = item_definition_id(item_ref)
    definition = bundle.get("item", item_id) if bundle is not None else None
    if not is_enchantment_layer(definition):
        profile = weapons.get(item_id)
        if profile is None and isinstance(definition, Mapping):
            form = definition.get("weapon_form")
            if isinstance(form, str):
                profile = weapons.get(form)
        return profile if isinstance(profile, Mapping) else None
    if definition.get("base_kind") != "weapon":
        return None
    resolved = resolve_item(bundle, item_ref, base_item_ref)
    if resolved is None:
        return None
    base_id = item_definition_id(resolved.get("base_item_ref"))
    profile = weapons.get(base_id)
    return profile if isinstance(profile, Mapping) else None


def _merge_layer(
    bundle: Any, layer: Mapping[str, Any], base_item_ref: Any,
) -> dict[str, Any] | None:
    base_ref = normalize_base_item_ref(base_item_ref)
    if not base_ref:
        return None
    base = bundle.get("item", item_definition_id(base_ref))
    if not isinstance(base, Mapping) or is_enchantment_layer(base):
        return None
    base_kind = str(layer.get("base_kind") or "")
    if base_kind not in BASE_KINDS:
        return None
    if str(layer.get("item_type") or "") != base_kind:
        return None
    if str(base.get("item_type") or "") != base_kind:
        return None
    merged = deepcopy(dict(base))
    base_name = str(base.get("name") or base.get("id") or "")
    for key, value in layer.items():
        if key in _LAYER_KEY_FIELDS:
            continue
        if key == "worn" and isinstance(value, list):
            existing = merged.get("worn")
            merged["worn"] = [
                *(existing if isinstance(existing, list) else []),
                *deepcopy(value),
            ]
            continue
        merged[key] = deepcopy(value)
    merged["item_type"] = base_kind
    merged["base_item_ref"] = base_ref
    template = str(layer.get("name") or "")
    if BASE_NAME_PLACEHOLDER in template:
        merged["name"] = template.replace(BASE_NAME_PLACEHOLDER, base_name)
    elif template:
        # A layer with a fixed name (Armor of Resistance) is its own display
        # name regardless of the base item.
        merged["name"] = template
    # With no localized layer name the base's name remains: a blank name would
    # be worse, and the base name is the closest fact available.
    return merged

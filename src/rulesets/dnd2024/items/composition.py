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

import re
from collections.abc import Collection, Mapping
from copy import deepcopy
from typing import Any

from .errors import ItemActivationError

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

#: IT-29（秘银甲）：层自有键 ``armor_overrides`` 的可剥除基座字段闭集与基座类别词表。
#: 只允许剥除护甲训练惩罚字段，绝不放行 ``ac_base`` / ``category`` / ``dex_cap``
#: 等基础结构字段——那些字段一旦被剥除，``resolve_item`` 返回的就是一件假护甲。
ARMOR_PROPERTY_REMOVALS = frozenset({"strength_minimum", "stealth_disadvantage"})
ARMOR_FILTER_CATEGORIES = frozenset({"light", "medium", "heavy"})
ARMOR_OVERRIDE_KEYS = frozenset({
    "remove_properties", "base_categories", "exclude_bases",
})
_BASE_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")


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


def validate_armor_overrides_declaration(
    item: Mapping[str, Any], *, armor_ids: Collection[str] | None = None,
) -> None:
    """Validate optional ``item.armor_overrides`` on an armor enchantment layer.

    Layer fields never copy ``strength_minimum`` or ``stealth_disadvantage``
    directly (both belong to the base and sit in ``BASE_OWNED_FIELDS``): a
    layer names *which base properties to remove* and *which bases qualify*.
    The loader and the runtime merge predicate share this exact rule so a
    declaration rejected at load time can never half-merge at runtime.
    """

    if "armor_overrides" not in item:
        return
    if item.get("base_kind") != "armor":
        raise ItemActivationError("armor_overrides is only allowed on an armor layer")
    raw = item["armor_overrides"]
    if not isinstance(raw, Mapping):
        raise ItemActivationError("armor_overrides must be an object")
    unknown = sorted(set(raw) - ARMOR_OVERRIDE_KEYS)
    if unknown:
        raise ItemActivationError(f"unknown armor_overrides field: {unknown[0]}")
    if set(raw) != ARMOR_OVERRIDE_KEYS:
        raise ItemActivationError(
            "armor_overrides must declare remove_properties, base_categories "
            "and exclude_bases"
        )
    removals = raw["remove_properties"]
    if (
        not isinstance(removals, list) or not removals
        or any(not isinstance(p, str) or p not in ARMOR_PROPERTY_REMOVALS for p in removals)
        or len(set(removals)) != len(removals)
    ):
        raise ItemActivationError(
            "armor_overrides.remove_properties must be a non-empty list of "
            "strength_minimum or stealth_disadvantage without duplicates"
        )
    categories = raw["base_categories"]
    if (
        not isinstance(categories, list) or not categories
        or any(not isinstance(c, str) or c not in ARMOR_FILTER_CATEGORIES for c in categories)
        or len(set(categories)) != len(categories)
    ):
        raise ItemActivationError(
            "armor_overrides.base_categories must be a non-empty list of "
            "light, medium or heavy without duplicates"
        )
    excludes = raw["exclude_bases"]
    if (
        not isinstance(excludes, list)
        or any(not isinstance(b, str) or _BASE_ID_RE.fullmatch(b) is None for b in excludes)
        or len(set(excludes)) != len(excludes)
    ):
        raise ItemActivationError(
            "armor_overrides.exclude_bases must be a list of item ids without duplicates"
        )
    if armor_ids is not None:
        unknown_bases = [b for b in excludes if b not in armor_ids]
        if unknown_bases:
            raise ItemActivationError(
                f"armor_overrides.exclude_bases references unknown armor: {unknown_bases[0]}"
            )


def validate_enchantment_layer_declaration(
    item: Mapping[str, Any], *, armor_ids: Collection[str] | None = None,
) -> None:
    """A generic enchantment layer names its base kind and no base-item fields."""

    if "base_kind" not in item:
        validate_armor_overrides_declaration(item, armor_ids=armor_ids)
        return
    kind = item["base_kind"]
    if not isinstance(kind, str) or kind not in BASE_KINDS:
        raise ItemActivationError("base_kind must be armor or weapon")
    if str(item.get("item_type") or "") != kind:
        raise ItemActivationError("enchantment layer item_type must match base_kind")
    forbidden = sorted(set(item) & BASE_OWNED_FIELDS)
    if forbidden:
        raise ItemActivationError(
            f"enchantment layer must not declare base item field: {forbidden[0]}"
        )
    validate_armor_overrides_declaration(item, armor_ids=armor_ids)


def _armor_overrides_allow(
    layer: Mapping[str, Any], base: Mapping[str, Any], base_id: str,
) -> bool:
    """Runtime fail-closed counterpart of the loader validator (never raises)."""

    if "armor_overrides" not in layer:
        return True
    raw = layer.get("armor_overrides")
    if not isinstance(raw, Mapping):
        return False
    try:
        validate_armor_overrides_declaration(
            {"base_kind": layer.get("base_kind"), "armor_overrides": raw}
        )
    except ItemActivationError:
        return False
    return (
        str(base.get("category")) in raw["base_categories"]
        and base_id not in raw["exclude_bases"]
    )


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
    if not _armor_overrides_allow(layer, base, item_definition_id(base_ref)):
        return None
    merged = deepcopy(dict(base))
    base_name = str(base.get("name") or base.get("id") or "")
    for key, value in layer.items():
        if key in _LAYER_KEY_FIELDS or key == "armor_overrides":
            continue
        if key == "worn" and isinstance(value, list):
            existing = merged.get("worn")
            merged["worn"] = [
                *(existing if isinstance(existing, list) else []),
                *deepcopy(value),
            ]
            continue
        merged[key] = deepcopy(value)
    overrides = layer.get("armor_overrides")
    if isinstance(overrides, Mapping) and isinstance(overrides.get("remove_properties"), list):
        for prop in overrides["remove_properties"]:
            merged.pop(str(prop), None)
    merged.pop("armor_overrides", None)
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

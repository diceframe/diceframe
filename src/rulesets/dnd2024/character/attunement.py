"""D&D 2024 attunement: the one owning module for magic-item binding.

The 2024 rules put attunement in a short rest and cap a creature at three
attuned magic items (DMG 2024, chapter 7, "Attunement").  The cap is a
*derived* value: a class feature may add slots, so it can never be a literal
``3`` scattered through the codebase.

Two boundaries are deliberate:

* canonical state is keyed by **item instance target** (``item:<id>@inst-<n>``).
  Two copies of the same magic item are different instances and each occupies
  its own slot; binding and unbinding resolve to one concrete instance.
* every consumer asks :func:`attuned_refs` (definition-level checks) or
  :func:`attuned_instances` (instance-level checks) whether an item is bound.
  No other module re-implements those predicates.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Collection, Mapping
from typing import Any

from .item_targets import (
    ItemTargetError,
    ensure_live_item_ids,
    join_target,
    owned_item_instances,
    resolve_owned_item_target,
    split_target,
    target_for_instance,
)

logger = logging.getLogger("trpg")

BASE_ATTUNEMENT_SLOTS = 3
MAX_ATTUNEMENT_SLOTS = 10

# Short-rest payload keys.  Anything else is rejected: the rest entry point is
# a narrow, explicit contract.
REST_REQUEST_KEYS = frozenset({"attune", "unattune"})

#: 同调前置（"Requires Attunement by a Wizard"）的声明形状。顶层键闭集，条目
#: 按 ``kind`` 判别，语义是 OR（规则书用 "or" 连接）。限定只约束**新绑定**：
#: 解绑永不读它，旧档与职业变化都能收敛回合法状态。
ATTUNEMENT_REQUIREMENT_KEYS = frozenset({"any_of"})
ATTUNEMENT_REQUIREMENT_KINDS = frozenset({
    "class", "spellcaster", "species", "attuned_to",
})
_REQUIREMENT_ENTRY_KEYS: dict[str, frozenset[str]] = {
    "class": frozenset({"kind", "id"}),
    "spellcaster": frozenset({"kind"}),
    "species": frozenset({"kind", "id"}),
    "attuned_to": frozenset({"kind", "ref"}),
}
#: 职业/种族 id 的形状（与 bundle 的 ``_ID_RE`` 同一套小写 slug 口径）。
_REQUIREMENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


class AttunementError(ValueError):
    """An attunement declaration or transition is illegal: fail closed."""


def canonical_item_ref(value: Any) -> str:
    """Normalize one ``item:<id>`` reference; reject any other kind."""

    text = str(value or "").strip()
    if not text:
        raise AttunementError("item reference must not be empty")
    if ":" not in text:
        raise AttunementError(f"item reference must be explicit: {text!r}")
    kind, item_id = text.split(":", 1)
    if kind != "item" or not item_id or "@" in item_id:
        raise AttunementError(f"item reference must be item:<id>: {text!r}")
    return f"item:{item_id}"


def canonical_target_ref(value: Any) -> str:
    """Normalize one attunement target: base ref or addressed instance ref."""

    text = str(value or "").strip()
    if not text:
        raise AttunementError("item reference must not be empty")
    try:
        base, instance_id = split_target(text)
    except ItemTargetError as exc:
        raise AttunementError(str(exc)) from None
    if instance_id is None:
        # Validate the base ref shape with the historical rule as well.
        canonical_item_ref(base)
        return base
    return join_target(base, instance_id)


def normalise_attunement_requirement(
    item: Any, *,
    class_ids: Collection[str] | None = None,
    species_ids: Collection[str] | None = None,
    item_ids: Collection[str] | None = None,
) -> dict[str, Any] | None:
    """Validate ``item.attunement_requirement`` and return a normalised copy.

    ``None`` means the item declares no restriction (plain ``requires_attunement``
    stays the on/off switch).  Any malformed shape -- unknown kind or key, empty
    ``any_of``, duplicate entry, unknown class/species/item when the bundle's
    catalogs are supplied -- fails closed instead of silently granting access.
    """

    if not isinstance(item, Mapping):
        raise AttunementError("item definition must be an object")
    if "attunement_requirement" not in item:
        return None
    if item.get("requires_attunement") is not True:
        raise AttunementError(
            "attunement_requirement requires requires_attunement to be true"
        )
    raw = item["attunement_requirement"]
    if not isinstance(raw, Mapping):
        raise AttunementError("attunement_requirement must be an object")
    unknown = sorted(set(raw) - ATTUNEMENT_REQUIREMENT_KEYS)
    if unknown:
        raise AttunementError(f"unknown attunement_requirement field: {unknown[0]}")
    if "any_of" not in raw:
        raise AttunementError("attunement_requirement must declare any_of")
    rows = raw["any_of"]
    if not isinstance(rows, list) or not rows:
        raise AttunementError("attunement_requirement.any_of must be a non-empty array")
    class_set = frozenset(class_ids) if class_ids is not None else None
    species_set = frozenset(species_ids) if species_ids is not None else None
    item_set = frozenset(item_ids) if item_ids is not None else None
    entries: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for index, row in enumerate(rows):
        where = f"attunement_requirement.any_of[{index}]"
        if not isinstance(row, Mapping):
            raise AttunementError(f"{where} must be an object")
        kind = row.get("kind")
        if not isinstance(kind, str) or kind not in ATTUNEMENT_REQUIREMENT_KINDS:
            raise AttunementError(f"unknown attunement_requirement kind: {kind!r}")
        unknown = sorted(set(row) - _REQUIREMENT_ENTRY_KEYS[kind])
        if unknown:
            raise AttunementError(f"unknown {where} field: {unknown[0]}")
        missing = sorted(_REQUIREMENT_ENTRY_KEYS[kind] - set(row))
        if missing:
            raise AttunementError(f"{where} is missing field: {missing[0]}")
        if kind == "spellcaster":
            entries.append({"kind": kind})
            key = (kind, "")
        elif kind in {"class", "species"}:
            value = row.get("id")
            if not isinstance(value, str) or _REQUIREMENT_ID_RE.fullmatch(value) is None:
                raise AttunementError(f"{where}.id must be a lowercase id")
            if kind == "class" and class_set is not None and value not in class_set:
                raise AttunementError(f"{where} names an unknown class: {value!r}")
            if kind == "species" and species_set is not None and value not in species_set:
                raise AttunementError(f"{where} names an unknown species: {value!r}")
            entries.append({"kind": kind, "id": value})
            key = (kind, value)
        else:
            ref = canonical_item_ref(row.get("ref"))
            referenced = ref.removeprefix("item:")
            if item_set is not None and referenced not in item_set:
                raise AttunementError(f"{where} names an unknown item: {ref!r}")
            entries.append({"kind": kind, "ref": ref})
            key = (kind, ref)
        if key in seen:
            raise AttunementError(
                f"duplicate attunement_requirement entry: {kind} {key[1]}".rstrip()
            )
        seen.add(key)
    return {"any_of": entries}


def validate_item_declaration(
    item: Any, *,
    class_ids: Collection[str] | None = None,
    species_ids: Collection[str] | None = None,
    item_ids: Collection[str] | None = None,
) -> bool:
    """Validate the attunement fields an item definition may carry.

    ``requires_attunement`` is a boolean switch.  A missing field means false;
    any other type is a content error rather than a truthy guess.  The optional
    ``attunement_requirement`` refines the switch and is validated in the same
    place so the load boundary has exactly one owner.
    """

    if not isinstance(item, Mapping):
        raise AttunementError("item definition must be an object")
    value = False
    if "requires_attunement" in item:
        value = item["requires_attunement"]
        if not isinstance(value, bool):
            raise AttunementError("requires_attunement must be a boolean")
    normalise_attunement_requirement(
        item, class_ids=class_ids, species_ids=species_ids, item_ids=item_ids,
    )
    return value


def requires_attunement(item: Any) -> bool:
    """Read the declaration with fail-closed validation."""

    return validate_item_declaration(item)


def _character_class_ids(canonical: Any) -> frozenset[str]:
    """Class ids the character holds levels in (``class:<id>`` refs)."""

    if not isinstance(canonical, Mapping):
        return frozenset()
    build = canonical.get("build")
    rows = build.get("class_levels") if isinstance(build, Mapping) else None
    ids: set[str] = set()
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            kind, sep, class_id = str(row.get("class_ref") or "").partition(":")
            if sep and kind == "class" and class_id:
                ids.add(class_id)
    return frozenset(ids)


def _character_species_id(canonical: Any) -> str:
    """The character's species id, from ``identity`` (or legacy ``sources``)."""

    if not isinstance(canonical, Mapping):
        return ""
    for container_key in ("identity", "sources"):
        container = canonical.get(container_key)
        if not isinstance(container, Mapping):
            continue
        kind, sep, species_id = str(container.get("species_ref") or "").partition(":")
        if sep and kind == "species" and species_id:
            return species_id
    return ""


def _character_is_spellcaster(canonical: Any, bundle: Any, class_ids: Collection[str]) -> bool:
    """Whether any held class declares Spellcasting or Pact Magic.

    The class entity's ``spellcasting_ability`` is the data's own statement of
    the feature; feats and species that grant a spell do not make a character a
    Spellcaster for attunement (Magic Initiate is not Spellcasting).
    """

    for class_id in class_ids:
        entity = bundle.get("class", class_id) if bundle is not None else None
        if isinstance(entity, Mapping) and entity.get("spellcasting_ability"):
            return True
    return False


def _attuned_base_refs(canonical: Any) -> frozenset[str]:
    bases: set[str] = set()
    for target in attuned_targets(canonical):
        try:
            bases.add(split_target(target)[0])
        except ItemTargetError:
            continue
    return frozenset(bases)


def character_meets_attunement_requirement(
    canonical: Any, bundle: Any, requirement: Mapping[str, Any],
    *, attuned_bases: Collection[str] | None = None,
) -> bool:
    """Whether one character satisfies the OR-ed attunement requirement."""

    rows = requirement.get("any_of") if isinstance(requirement, Mapping) else None
    if not isinstance(rows, list):
        return False
    class_ids = _character_class_ids(canonical)
    species_id = _character_species_id(canonical)
    bases = (
        frozenset(attuned_bases) if attuned_bases is not None
        else _attuned_base_refs(canonical)
    )
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        kind = row.get("kind")
        if kind == "class" and row.get("id") in class_ids:
            return True
        if kind == "spellcaster" and _character_is_spellcaster(
            canonical, bundle, class_ids,
        ):
            return True
        if kind == "species" and row.get("id") == species_id:
            return True
        if kind == "attuned_to" and row.get("ref") in bases:
            return True
    return False


def attunement_requirement_error(base: str, requirement: Mapping[str, Any]) -> str:
    """Readable reason for a rejected binding (stable canonical terms)."""

    terms: list[str] = []
    for row in requirement.get("any_of") or []:
        if not isinstance(row, Mapping):
            continue
        kind = row.get("kind")
        if kind == "class":
            terms.append(f"a {row.get('id')} class")
        elif kind == "spellcaster":
            terms.append("a spellcaster")
        elif kind == "species":
            terms.append(f"a {row.get('id')}")
        elif kind == "attuned_to":
            terms.append(f"a creature attuned to {row.get('ref')}")
    return f"{base} requires attunement by " + " or ".join(terms or ["a matching creature"])


def _bundle_display_name(bundle: Any, kind: str, entity_id: str) -> str:
    entity = bundle.get(kind, entity_id) if bundle is not None else None
    name = entity.get("name") if isinstance(entity, Mapping) else None
    return str(name) if isinstance(name, str) and name else entity_id


def attunement_requirement_text(bundle: Any, requirement: Mapping[str, Any]) -> str:
    """Localized display text for the declaration (projection only, not mechanics)."""

    from src.localization.messages import t

    language = getattr(bundle, "locale", None)
    terms: list[str] = []
    for row in requirement.get("any_of") or []:
        if not isinstance(row, Mapping):
            continue
        kind = row.get("kind")
        if kind == "class":
            name = _bundle_display_name(bundle, "class", str(row.get("id") or ""))
            terms.append(
                t("rulesets.dnd2024.character.attunement.class_term", language, name=name)
            )
        elif kind == "spellcaster":
            terms.append(
                t("rulesets.dnd2024.character.attunement.spellcaster_term", language)
            )
        elif kind == "species":
            name = _bundle_display_name(bundle, "species", str(row.get("id") or ""))
            terms.append(
                t("rulesets.dnd2024.character.attunement.species_term", language, name=name)
            )
        elif kind == "attuned_to":
            ref = str(row.get("ref") or "")
            name = _bundle_display_name(bundle, "item", ref.removeprefix("item:"))
            terms.append(
                t(
                    "rulesets.dnd2024.character.attunement.attuned_to_term",
                    language, name=name,
                )
            )
    if len(terms) == 1:
        joined = terms[0]
    elif len(terms) == 2:
        joined = t(
            "rulesets.dnd2024.character.attunement.list_pair", language,
            first=terms[0], second=terms[1],
        )
    else:
        separator = t("rulesets.dnd2024.character.attunement.list_separator", language)
        joined = t(
            "rulesets.dnd2024.character.attunement.list_tail", language,
            head=separator.join(terms[:-1]), last=terms[-1],
        )
    return t(
        "rulesets.dnd2024.character.attunement.requires_prefix", language,
        terms=joined,
    )


def attuned_targets(canonical: Any) -> frozenset[str]:
    """Canonical ``attunement.refs`` as normalized targets.

    A missing or malformed segment is an old or damaged save, not evidence that
    everything is attuned: it degrades to the empty set with a warning.
    """

    if not isinstance(canonical, Mapping):
        logger.warning("D&D2024 同调告警: canonical character is not an object")
        return frozenset()
    state = canonical.get("attunement")
    if state is None:
        return frozenset()
    if not isinstance(state, Mapping):
        logger.warning("D&D2024 同调告警: attunement segment is malformed")
        return frozenset()
    raw_refs = state.get("refs")
    if not isinstance(raw_refs, list):
        logger.warning("D&D2024 同调告警: attunement.refs is malformed")
        return frozenset()
    targets: set[str] = set()
    for raw in raw_refs:
        try:
            targets.add(canonical_target_ref(raw))
        except AttunementError:
            logger.warning("D&D2024 同调告警: invalid attuned reference ignored: %r", raw)
    return frozenset(targets)


def attuned_refs(canonical: Any) -> frozenset[str]:
    """Base item refs of the attuned entries (definition-level checks)."""

    refs: set[str] = set()
    for target in attuned_targets(canonical):
        try:
            refs.add(split_target(target)[0])
        except ItemTargetError:
            continue
    return frozenset(refs)


def attuned_instances(canonical: Any) -> frozenset[str]:
    """Instance ids of the attuned entries (instance-level checks)."""

    instances: set[str] = set()
    for target in attuned_targets(canonical):
        try:
            _base, instance_id = split_target(target)
        except ItemTargetError:
            continue
        if instance_id is not None:
            instances.add(instance_id)
    return frozenset(instances)


def attunement_capacity(canonical: Any, resolver: Any) -> int:
    """Base 3 plus every owned ``attunement_slot_bonus`` feature parameter.

    The resolver owns ownership and table lookups, so this module never walks
    class tables itself.  Out-of-range declarations fail closed rather than
    producing a negative or unbounded capacity.
    """

    if resolver is None:
        return BASE_ATTUNEMENT_SLOTS
    bonus = 0
    for definition in resolver.features_for(canonical):
        value = resolver.feature_value(
            canonical, definition.id, "attunement_slot_bonus", 0,
        )
        if isinstance(value, bool) or not isinstance(value, int):
            raise AttunementError(
                f"attunement_slot_bonus for {definition.id!r} must be an integer"
            )
        bonus += value
    capacity = BASE_ATTUNEMENT_SLOTS + bonus
    if not 0 <= capacity <= MAX_ATTUNEMENT_SLOTS:
        raise AttunementError(
            f"attunement capacity {capacity} is outside 0..{MAX_ATTUNEMENT_SLOTS}"
        )
    return capacity


def attunement_state_for_projection(
    canonical: Any, capacity: int | None = None,
) -> dict[str, Any]:
    """Read-only projection for the live sheet and frontend text.

    ``capacity`` is supplied by reconciliation (which owns the resolver); when
    omitted only the bound refs are projected.
    """

    state: dict[str, Any] = {"refs": sorted(attuned_targets(canonical))}
    if capacity is not None:
        state["capacity"] = int(capacity)
    return state


def pending_attunement_refs(
    equipped_items: Collection[Any], bundle: Any, attuned: Collection[str],
) -> list[str]:
    """Worn instances that require attunement but are not currently bound."""

    bound_targets: set[str] = set()
    bound_bare_bases: set[str] = set()
    for raw in attuned:
        try:
            base, instance_id = split_target(raw)
        except ItemTargetError:
            try:
                base = canonical_item_ref(raw)
            except AttunementError:
                continue
            bound_bare_bases.add(base)
            bound_targets.add(base)
            continue
        if instance_id is not None:
            bound_targets.add(join_target(base, instance_id))
        else:
            bound_bare_bases.add(base)
            bound_targets.add(base)
    equipped_counts: dict[str, int] = {}
    equipped: list[tuple[str, str, str | None]] = []
    for entry in equipped_items:
        if isinstance(entry, Mapping):
            base_raw = entry.get("item_ref")
            instance_id = entry.get("instance_id") or None
            try:
                base = split_target(base_raw)[0]
            except ItemTargetError:
                continue
            target = target_for_instance(base, instance_id)
        else:
            try:
                base = split_target(entry)[0]
            except ItemTargetError:
                continue
            instance_id = None
            target = base
        equipped_counts[base] = equipped_counts.get(base, 0) + 1
        equipped.append((base, target, instance_id))
    pending: list[str] = []
    for base, target, instance_id in equipped:
        item = bundle.get("item", base.removeprefix("item:"))
        if item is None:
            continue
        if not requires_attunement(item):
            continue
        if target in bound_targets:
            continue
        if (
            base in bound_bare_bases
            and (instance_id is None or equipped_counts.get(base, 0) == 1)
        ):
            continue
        pending.append(target)
    return pending


def item_requires_attunement(bundle: Any, ref: str) -> bool:
    try:
        base, _instance = split_target(ref)
    except ItemTargetError:
        base = canonical_item_ref(ref)
    item = bundle.get("item", base.removeprefix("item:"))
    return item is not None and requires_attunement(item)


def _canonical_of(payload: Any) -> Any:
    if isinstance(payload, Mapping):
        nested = payload.get("ruleset_character")
        if isinstance(nested, Mapping):
            return nested
    return payload


def _row_ref(row: Any) -> str:
    if not isinstance(row, Mapping):
        return ""
    raw = row.get("item_ref")
    if raw:
        try:
            return canonical_item_ref(raw)
        except AttunementError:
            return ""
    item_key = str(row.get("item_key") or "").strip()
    return f"item:{item_key}" if item_key else ""


def _row_owned_copies(row: Any) -> int:
    """Copies represented by one live row; a missing quantity means one.

    ``qty`` is the live inventory/equipment quantity field (see
    ``commands.state_items``).  Counting rows instead of copies would let a
    single ``qty: 2`` stack bypass the duplicate guard.
    """

    if not isinstance(row, Mapping):
        return 0
    raw = row.get("qty", 1)
    if isinstance(raw, bool):
        return 1
    try:
        copies = int(raw)
    except (TypeError, ValueError):
        return 1
    return max(0, copies)


def owned_ref_counts(payload: Any) -> dict[str, int]:
    """How many copies of each canonical ref the character owns.

    Live equipment/inventory rows are the authority when they carry identity.
    A canonical ref with no live row still counts once (older saves project
    equipment without annotating rows yet); a live row for the same ref does
    not double count.
    """

    canonical = _canonical_of(payload)
    counts: dict[str, int] = {}
    for field in ("equipment", "inventory"):
        rows = payload.get(field) if isinstance(payload, Mapping) else None
        if not isinstance(rows, list):
            continue
        for row in rows:
            ref = _row_ref(row)
            if ref:
                counts[ref] = counts.get(ref, 0) + _row_owned_copies(row)
    canonical_refs = (
        (canonical.get("equipment") or {}).get("item_refs")
        if isinstance(canonical, Mapping) else None
    )
    if isinstance(canonical_refs, list):
        live = set(counts)
        for raw in canonical_refs:
            try:
                ref = canonical_item_ref(raw)
            except AttunementError:
                continue
            if ref not in live:
                live.add(ref)
                counts[ref] = counts.get(ref, 0) + 1
    return counts


def inventory_ref_counts(payload: Any) -> dict[str, int]:
    """Copies carried in the live inventory only.

    Consumables and ammunition are physically taken from the backpack by
    ``take_from_inventory``.  Equipment rows and canonical equipment refs are
    not a backpack path, so counting them here would let an activation pass
    validation and only fail after the roll, once the batch is applied.
    """

    counts: dict[str, int] = {}
    rows = payload.get("inventory") if isinstance(payload, Mapping) else None
    if not isinstance(rows, list):
        return counts
    for row in rows:
        ref = _row_ref(row)
        if ref:
            counts[ref] = counts.get(ref, 0) + _row_owned_copies(row)
    return counts


def count_requires_attunement_copies(
    payload: Any, ref: str, bundle: Any,
) -> int:
    """Owned copies of one attunable ref (0 when the ref is not attunable)."""

    ref = canonical_item_ref(ref)
    if not item_requires_attunement(bundle, ref):
        return 0
    return owned_ref_counts(payload).get(ref, 0)


def _refs_list(canonical: Mapping[str, Any]) -> list[str]:
    return sorted(attuned_targets(canonical))


def _write_refs(canonical: dict[str, Any], refs: Collection[str]) -> None:
    canonical["attunement"] = {"refs": sorted(refs)}


def _validate_request(request: Any) -> tuple[str, str]:
    if request is None:
        return "", ""
    if not isinstance(request, Mapping):
        raise AttunementError("attunement must be an object")
    unknown = sorted(set(request) - REST_REQUEST_KEYS)
    if unknown:
        raise AttunementError(f"unknown attunement field: {unknown[0]}")
    attune = ""
    unattune = ""
    if request.get("attune") is not None:
        attune = canonical_target_ref(request["attune"])
    if request.get("unattune") is not None:
        unattune = canonical_target_ref(request["unattune"])
    if not attune and not unattune:
        raise AttunementError("attunement must name an item to bind or unbind")
    return attune, unattune


def _resolve_bound_instance(
    payload: Any, canonical: Mapping[str, Any], ref: str,
) -> str:
    """Resolve a binding request to the one owned instance target."""

    if isinstance(payload, dict):
        ensure_live_item_ids(payload)
    base, embedded = split_target(ref)
    if embedded is None:
        copies = sum(
            int(entry.get("qty", 0) or 0)
            for entry in owned_item_instances(payload, canonical)
            if entry.get("item_ref") == base
        )
        if copies > 1:
            raise AttunementError(
                f"{base} has {copies} copies; declare {base}@inst-<n>"
            )
    try:
        instance_id, base = resolve_owned_item_target(payload, canonical, ref)
    except ItemTargetError as exc:
        message = str(exc)
        if message == "item is not carried":
            raise AttunementError(f"character does not own {ref}") from None
        raise AttunementError(message) from None
    return join_target(base, instance_id)


def _validate_binding(
    canonical: dict[str, Any], ref: str, payload: Any, bundle: Any,
    *, attuned_bases: Collection[str] | None = None,
) -> str:
    base, _instance = split_target(ref)
    if not item_requires_attunement(bundle, base):
        raise AttunementError(f"{base} does not require attunement")
    target = _resolve_bound_instance(payload, canonical, ref)
    base, instance_id = split_target(target)
    bound = attuned_targets(canonical)
    if instance_id in attuned_instances(canonical):
        raise AttunementError(f"{base} is already attuned")
    if target in bound or base in bound:
        raise AttunementError(f"{base} is already attuned")
    item = bundle.get("item", base.removeprefix("item:")) if bundle is not None else None
    requirement = (
        normalise_attunement_requirement(item) if isinstance(item, Mapping) else None
    )
    if requirement is not None and not character_meets_attunement_requirement(
        canonical, bundle, requirement, attuned_bases=attuned_bases,
    ):
        raise AttunementError(attunement_requirement_error(base, requirement))
    return target


def _validate_unbinding(
    canonical: dict[str, Any], ref: str, payload: Any, bundle: Any,
) -> str:
    """Unbinding frees a slot and never depends on the item still existing.

    An item may have been dropped, sold, stacked, or removed from content
    since it was bound.  Binding requires ownership; unbinding must not,
    otherwise the slot can never be released and an old save keeps an
    attunement it cannot clear.
    """

    del payload, bundle
    base, instance_id = split_target(ref)
    bound = attuned_targets(canonical)
    if instance_id is not None:
        target = join_target(base, instance_id)
        if target in bound:
            return target
        raise AttunementError(f"{base} is not attuned")
    matches = sorted(
        target for target in bound
        if (split_target(target)[0] == base)
    )
    if not matches:
        raise AttunementError(f"{base} is not attuned")
    if len(matches) > 1:
        raise AttunementError(
            f"{base} has {len(matches)} attuned instances; "
            f"declare {base}@inst-<n>"
        )
    return matches[0]


def _cascade_unmet_attunements(
    canonical: dict[str, Any], remaining: set[str], bundle: Any,
) -> list[str]:
    """Drop every binding in ``remaining`` whose prerequisite just stopped holding.

    Binding checks the requirement once, at bind time; nothing re-checked the
    bindings already on the sheet when the set changed.  That let a non-dwarf
    keep Dwarven Thrower after unbinding the Belt of Dwarvenkind that was the
    only reason the thrower was legal.  Re-check the whole remaining set after
    every change, to a fixed point: dropping one item can break the next link
    of an ``attuned_to`` chain.
    """

    dropped: list[str] = []
    changed = True
    while changed:
        changed = False
        bases: set[str] = set()
        for target in remaining:
            try:
                bases.add(split_target(target)[0])
            except ItemTargetError:
                continue
        for target in sorted(remaining):
            base, _instance = split_target(target)
            item = (
                bundle.get("item", base.removeprefix("item:"))
                if bundle is not None else None
            )
            if not isinstance(item, Mapping):
                continue
            try:
                requirement = normalise_attunement_requirement(item)
            except AttunementError:
                continue
            if requirement is None:
                continue
            # 与 ``_validate_binding`` 同一口径：前置判定看的是"除自己外"的
            # 同调集合，自己的 ref 不算满足 ``attuned_to`` 的凭据。
            if character_meets_attunement_requirement(
                canonical, bundle, requirement,
                attuned_bases=bases - {base},
            ):
                continue
            remaining.discard(target)
            bases.discard(base)
            dropped.append(target)
            changed = True
    return dropped


def apply_short_rest_attunement(
    canonical: dict[str, Any], payload: Any, request: Any,
    bundle: Any, resolver: Any,
) -> list[dict[str, Any]]:
    """Resolve one short-rest ``attunement`` payload atomically.

    Unbinding is validated first and applied before binding, so a swap fits in
    one short rest even at full capacity.  Nothing is written until every
    requested step is legal.  Raises :class:`AttunementError` for the caller to
    record as a rest event; the rest itself is never rolled back.
    """

    attune, unattune = _validate_request(request)
    if not attune and not unattune:
        return []
    capacity = attunement_capacity(canonical, resolver)
    bound_target = ""
    plain_target = ""
    if unattune:
        bound_target = _validate_unbinding(canonical, unattune, payload, bundle)
    if attune:
        # 同一短休里的换绑先解后绑：前置判定看的是解绑后的同调集合，
        # 否则"解掉矮人腰带换雷锤"会读到旧的腰带还挂在身上。
        prospective = set(attuned_targets(canonical))
        if bound_target:
            prospective.discard(bound_target)
        bases: set[str] = set()
        for target in prospective:
            try:
                bases.add(split_target(target)[0])
            except ItemTargetError:
                continue
        plain_target = _validate_binding(
            canonical, attune, payload, bundle, attuned_bases=bases,
        )

    remaining = set(attuned_targets(canonical))
    events: list[dict[str, Any]] = []
    if bound_target:
        remaining.discard(bound_target)
        unattuned_base = split_target(bound_target)[0]
        events.append({
            "type": "unattune_item",
            "item_ref": unattuned_base,
            "instance_id": split_target(bound_target)[1] or "",
            "reason": "swap" if attune else "manual",
        })
    if plain_target:
        remaining.add(plain_target)
        attuned_base, attuned_instance = split_target(plain_target)
        events.append({
            "type": "attune_item",
            "item_ref": attuned_base,
            "instance_id": attuned_instance or "",
        })
    # 解绑/换绑会改变同调集合：依赖该集合前置（attuned_to）的既有绑定必须
    # 跟着失效，否则"解腰带"之后飞锤仍然合法。
    for target in _cascade_unmet_attunements(canonical, remaining, bundle):
        base, instance_id = split_target(target)
        events.append({
            "type": "unattune_item",
            "item_ref": base,
            "instance_id": instance_id or "",
            "reason": "requirement_unmet",
        })
    # 解绑永远允许（即使旧档/特性变化已让现有数量超容量）；只有新增绑定
    # 才需要满足容量。这样失配的旧档可以逐步收敛回合法状态。
    if attune and len(remaining) > capacity:
        raise AttunementError(
            f"attunement capacity {capacity} would be exceeded"
        )
    _write_refs(canonical, remaining)
    return events


def clear_attunement_on_death(canonical: dict[str, Any]) -> list[str]:
    """Death ends every attunement; revival never restores it."""

    cleared = _refs_list(canonical)
    if cleared:
        _write_refs(canonical, ())
    return cleared

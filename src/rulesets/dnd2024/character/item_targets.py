"""D&D 2024 item-instance addressing, projection and legacy-state migration.

This is the single ruleset-side entry point that turns a submitted
``item:<id>`` / ``item:<id>@inst-<n>`` target into one owned or equipped item
instance.  The generic layer owns the id vocabulary and parsing primitives
(:mod:`src.commands.item_instances`); this module adds the ruleset semantics
that depend on it -- which items are instance-scoped, how live rows project
onto ``ruleset_character.equipment.items`` and how ref-keyed legacy state is
moved onto instance keys.

Nothing here decides whether an item is charged, attunable or a pact weapon:
those declarations are read from the bundle, and the owning modules keep their
own predicates.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from copy import deepcopy
from typing import Any

from ..items.composition import normalize_base_item_ref

logger = logging.getLogger("trpg")

#: Item types that always project onto canonical equipment state.
PROJECTED_ITEM_TYPES = frozenset({"weapon", "armor", "shield", "focus"})


class ItemTargetError(ValueError):
    """An item target cannot be parsed or does not resolve to one instance."""


class ItemInstanceMigrationError(ValueError):
    """A legacy ref-keyed state cannot be mapped onto one instance safely."""


def _generic_modules() -> tuple[Any, Any]:
    # Lazy import: ``src.commands.__init__`` pulls in the game handler, which
    # imports every ruleset.  Importing it at module load time from a ruleset
    # module would therefore close an import cycle.
    import importlib

    return (
        importlib.import_module("src.commands.item_instances"),
        importlib.import_module("src.commands.state_items"),
    )


def _identity_module() -> Any:
    import importlib

    return importlib.import_module("src.commands.item_instances")


def mint_canonical_instance(container: dict[str, Any]) -> str:
    """Mint the next instance id on a canonical-only record root."""

    identity = _identity_module()
    try:
        return identity.mint_item_instance_id(container)
    except identity.ItemIdentityError as exc:
        raise ItemTargetError(str(exc)) from None


def sync_item_instance_counter(target: Any, source: Any) -> bool:
    """Raise ``target``'s minted instance counter to at least ``source``'s.

    The live sheet mints real rows and the canonical root mints ruleset-created
    instances (a conjured pact weapon); both write ``inst-<n>`` ids into the
    same character, so a stale counter on either side would mint a colliding
    id.  Counters only ever move forward; an invalid value is left untouched
    for the owning validator to reject.
    """

    if not isinstance(target, dict) or not isinstance(source, Mapping):
        return False
    key = _identity_module().ITEM_INSTANCE_SEQUENCE
    raw = source.get(key, 0)
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        return False
    current = target.get(key, 0)
    if isinstance(current, bool) or not isinstance(current, int) or current < raw:
        target[key] = raw
        return True
    return False


def split_target(raw: Any) -> tuple[str, str | None]:
    """Parse a target using the generic layer's single parser."""

    identity = _identity_module()
    try:
        return identity.parse_item_target(raw)
    except identity.ItemIdentityError as exc:
        raise ItemTargetError(str(exc)) from None


def join_target(item_ref: Any, instance_id: str | None = None) -> str:
    """Format ``item:<id>`` or ``item:<id>@inst-<n>``."""

    base, embedded = split_target(item_ref)
    if embedded is not None:
        raise ItemTargetError(
            f"item reference must not already carry an instance: {item_ref!r}"
        )
    if not instance_id:
        return base
    identity = _identity_module()
    try:
        return identity.format_item_target(base, instance_id)
    except identity.ItemIdentityError as exc:
        raise ItemTargetError(str(exc)) from None


def item_definition_id(value: Any) -> str:
    """The bare bundle item id behind a ref or an addressed target.

    Non-item references (``unarmed_strike`` and other non-``item:`` ids) are
    returned unchanged so callers that already accepted them keep working.
    """

    raw = str(value or "").strip()
    if not raw.startswith("item:"):
        return raw
    base = raw.split("@", 1)[0]
    return base[len("item:"):]


def _row_ref(row: Mapping[str, Any]) -> str:
    raw = row.get("item_ref")
    if raw:
        try:
            return split_target(raw)[0]
        except ItemTargetError:
            return ""
    item_key = str(row.get("item_key") or "").strip()
    return f"item:{item_key}" if item_key else ""


def _row_base_ref(row: Mapping[str, Any]) -> str:
    """The canonical base item ref an enchantment instance names, or ``""``."""

    raw = str(row.get("base_item_ref") or "").strip()
    if not raw or "@" in raw:
        return ""
    if not raw.startswith("item:"):
        if ":" in raw:
            return ""
        raw = f"item:{raw}"
    try:
        base, _embedded = split_target(raw)
    except ItemTargetError:
        return ""
    return base


def _row_qty(row: Mapping[str, Any]) -> int:
    raw = row.get("qty", 1)
    if isinstance(raw, bool):
        return 1
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 1
    return max(0, value)


def owned_item_instances(
    payload: Any, canonical: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Every owned instance as ``{instance_id, item_ref, qty, container}``.

    Live inventory/equipment rows are the authority.  A canonical-only record
    (companions) has no live rows, so its ``equipment.items`` entries count as
    owned single instances.  Rows without a minted id are exposed with an empty
    ``instance_id`` -- callers that write or address state must have run
    :func:`ensure_item_instance_ids` first.
    """

    if canonical is None and isinstance(payload, Mapping):
        nested = payload.get("ruleset_character")
        canonical = nested if isinstance(nested, Mapping) else payload
    canonical_dict = canonical if isinstance(canonical, Mapping) else {}
    instances: list[dict[str, Any]] = []
    has_live_lists = isinstance(payload, Mapping) and (
        isinstance(payload.get("equipment"), list)
        or isinstance(payload.get("inventory"), list)
    )
    for container in ("inventory", "equipment"):
        rows = payload.get(container) if isinstance(payload, Mapping) else None
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            item_ref = _row_ref(row)
            if not item_ref:
                continue
            instances.append({
                "instance_id": str(row.get("instance_id") or ""),
                "item_ref": item_ref,
                "base_item_ref": _row_base_ref(row),
                "qty": _row_qty(row),
                "container": container,
            })
    if has_live_lists or instances:
        return instances
    items = (canonical_dict.get("equipment") or {}).get("items")
    if isinstance(items, list):
        for entry in items:
            if not isinstance(entry, Mapping):
                continue
            instance_id = str(entry.get("instance_id") or "")
            item_ref = str(entry.get("item_ref") or "")
            if not instance_id or not item_ref:
                continue
            instances.append({
                "instance_id": instance_id,
                "item_ref": item_ref,
                "base_item_ref": normalize_base_item_ref(entry.get("base_item_ref")),
                "qty": 1,
                "container": "canonical",
            })
    return instances


def worn_item_refs(items: Any) -> frozenset[str]:
    """Base item refs currently worn, from canonical / view equipped rows."""

    refs: set[str] = set()
    for entry in items or ():
        if not isinstance(entry, Mapping):
            continue
        for key in ("item_ref", "base_item_ref"):
            ref = str(entry.get(key) or "").split("@", 1)[0]
            if ref:
                refs.add(ref)
    return frozenset(refs)


def owned_instance_is_worn(
    payload: Any, canonical: Mapping[str, Any] | None,
    instance_id: str, item_ref: str,
) -> bool:
    """Whether the addressed instance currently sits in the equipped list."""

    for entry in owned_item_instances(payload, canonical):
        if entry.get("container") not in {"equipment", "canonical"}:
            continue
        if instance_id:
            if entry.get("instance_id") == instance_id:
                return True
        elif entry.get("item_ref") == item_ref:
            return True
    return False


def canonical_equipment_items(canonical: Any) -> list[dict[str, Any]]:
    """The canonical equipped instance rows, with a legacy fallback.

    New records always carry ``equipment.items``.  A hand-built or pre-migration
    canonical record only has derived ``item_refs``; returning ephemeral entries
    without an instance id keeps older callers working instead of projecting
    "wearing nothing".
    """

    if not isinstance(canonical, Mapping):
        return []
    equipment = canonical.get("equipment")
    if not isinstance(equipment, Mapping):
        return []
    raw_items = equipment.get("items")
    if isinstance(raw_items, list):
        items = [dict(entry) for entry in raw_items if isinstance(entry, Mapping)]
        if items:
            return items
    refs = equipment.get("item_refs")
    if not isinstance(refs, list):
        return []
    entries: list[dict[str, Any]] = []
    for raw in refs:
        try:
            base = split_target(raw)[0]
        except ItemTargetError:
            continue
        entries.append({"instance_id": None, "item_ref": base, "slot": "", "base_item_ref": ""})
    return entries


def equipped_item_refs(items: Sequence[Mapping[str, Any]]) -> list[str]:
    """Derived compatibility view: base refs, first-seen order, deduplicated."""

    refs: list[str] = []
    for entry in items:
        ref = str(entry.get("item_ref") or "")
        if ref and ref not in refs:
            refs.append(ref)
    return refs


def resolve_item_target_in(
    items: Sequence[Mapping[str, Any]], raw_target: Any,
) -> dict[str, Any] | None:
    """Resolve one target against an equipped/owned instance list.

    An addressed target must name an instance of the stated base ref.  A bare
    ref resolves only when exactly one listed instance matches it; zero returns
    ``None`` and several raise :class:`ItemTargetError` telling the caller to
    address the instance.
    """

    try:
        base, instance_id = split_target(raw_target)
    except ItemTargetError:
        raise
    matches: list[dict[str, Any]] = []
    for entry in items:
        item_ref = str(entry.get("item_ref") or "")
        if instance_id is not None:
            if str(entry.get("instance_id") or "") == instance_id:
                if item_ref != base:
                    raise ItemTargetError(
                        f"instance {instance_id} is {item_ref}, not {base}"
                    )
                return dict(entry)
            continue
        if item_ref == base:
            matches.append(dict(entry))
    if instance_id is not None:
        return None
    if not matches:
        return None
    if len(matches) > 1:
        raise ItemTargetError(
            f"{base} has {len(matches)} instances; declare {base}@inst-<n>"
        )
    return matches[0]


def owned_instances_of(
    payload: Any, canonical: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Owned instances with a positive copy count."""

    return [
        entry for entry in owned_item_instances(payload, canonical)
        if int(entry.get("qty", 0) or 0) > 0
    ]


def resolve_owned_item_target(
    payload: Any, canonical: Mapping[str, Any] | None, raw_target: Any,
    *, inventory_only: bool = False,
) -> tuple[str, str]:
    """Resolve a submitted target to ``(instance_id, base item_ref)``.

    Unresolvable targets raise :class:`ItemTargetError` with the existing
    "not carried" wording for a missing item; a bare ref matching several
    instances raises an error that requires an addressed target.
    """

    base, instance_id = split_target(raw_target)
    if isinstance(payload, dict):
        ensure_live_item_ids(payload)
    instances = owned_instances_of(payload, canonical)
    if inventory_only:
        instances = [
            entry for entry in instances if entry.get("container") == "inventory"
        ]
    for entry in instances:
        if instance_id is not None and entry["instance_id"] == instance_id:
            if entry["item_ref"] != base:
                raise ItemTargetError(
                    f"instance {instance_id} is {entry['item_ref']}, not {base}"
                )
            return entry["instance_id"], base
    if instance_id is not None:
        raise ItemTargetError("item is not carried")
    matches = [entry for entry in instances if entry["item_ref"] == base]
    if not matches:
        raise ItemTargetError("item is not carried")
    if len(matches) > 1:
        raise ItemTargetError(
            f"{base} has {len(matches)} instances; declare {base}@inst-<n>"
        )
    if not matches[0]["instance_id"]:
        raise ItemTargetError("item has no instance identity")
    return matches[0]["instance_id"], base


def first_owned_instance_id(payload: Any, item_ref: Any) -> str:
    """The first positive-quantity owned instance of ``item_ref``, if any.

    Used by the ammunition path, which must spend one carried copy from a
    deterministic stack order and carry that instance id in the event.
    """

    base, _ = split_target(item_ref)
    if isinstance(payload, dict):
        ensure_live_item_ids(payload)
    for entry in owned_instances_of(payload):
        if entry.get("item_ref") == base and entry.get("instance_id"):
            return str(entry["instance_id"])
    return ""


def instance_scoped_item(bundle: Any, item_ref: str) -> bool:
    """Whether an item definition is instance-scoped (never a plain stack)."""

    item_id = item_definition_id(item_ref)
    item = bundle.get("item", item_id) if bundle is not None else None
    if not isinstance(item, Mapping):
        return False
    if str(item.get("item_type") or "") in PROJECTED_ITEM_TYPES:
        return True
    if "charges" in item:
        return True
    # 手册/宝典类永久效果按实例记账（``item_state[instance_id]`` 标记失魔）：
    # 叠放的两本必须拆成两个实例，否则一次研读会把整叠标成已失魔。
    if item.get("permanent_effect") is not None:
        return True
    return bool(item.get("requires_attunement"))


def ensure_live_item_ids(sheet: dict[str, Any]) -> bool:
    """Ensure every live row has a stable instance id."""

    identity = _identity_module()
    try:
        return bool(identity.ensure_item_instance_ids(sheet))
    except identity.ItemIdentityError as exc:
        raise ItemTargetError(str(exc)) from None


def split_instance_scoped_stacks(
    sheet: dict[str, Any], bundle: Any,
) -> bool:
    """Split stacks of instance-scoped items into one row per copy."""

    identity = _identity_module()
    changed = False
    for field in ("inventory", "equipment"):
        rows = sheet.get(field)
        if not isinstance(rows, list):
            continue
        snapshot = list(rows)
        for row in snapshot:
            if not isinstance(row, dict):
                continue
            item_ref = _row_ref(row)
            if not item_ref or not instance_scoped_item(bundle, item_ref):
                continue
            qty = _row_qty(row)
            instance_id = str(row.get("instance_id") or "")
            if qty <= 1 or not instance_id:
                continue
            try:
                identity.split_instance_stack(
                    rows, instance_id, container=sheet, copies=qty - 1,
                )
            except identity.ItemIdentityError as exc:
                raise ItemTargetError(str(exc)) from None
            changed = True
    return changed


def _base_ref_of(key: str) -> tuple[str, str | None]:
    return split_target(key)


def _copy_count(entries: Sequence[Mapping[str, Any]], base: str) -> int:
    return sum(
        int(entry.get("qty", 0) or 0)
        for entry in entries if entry.get("item_ref") == base
    )


def _instance_count(entries: Sequence[Mapping[str, Any]], base: str) -> int:
    return sum(1 for entry in entries if entry.get("item_ref") == base)


def _resolve_legacy_ref(
    entries: Sequence[Mapping[str, Any]], ref: str, *, kind: str,
) -> tuple[str, str]:
    """Resolve one bare ref to a unique ``(instance_id, item_ref)``."""

    instances = _instance_count(entries, ref)
    copies = _copy_count(entries, ref)
    if instances > 1 or copies > 1:
        count = max(instances, copies)
        raise ItemInstanceMigrationError(
            f"cannot migrate {kind} for {ref}: {count} owned copies/instances; "
            f"declare {ref}@inst-<n> explicitly"
        )
    if instances == 1:
        entry = next(entry for entry in entries if entry.get("item_ref") == ref)
        instance_id = str(entry.get("instance_id") or "")
        if not instance_id:
            raise ItemInstanceMigrationError(
                f"cannot migrate {kind} for {ref}: instance has no id"
            )
        return instance_id, ref
    return "", ref


def _legacy_state_plan(
    canonical: Mapping[str, Any],
    owned: Sequence[Mapping[str, Any]],
    equipped: Sequence[Mapping[str, Any]],
    *,
    prune_unknown_instances: bool = False,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]:
    """Compute migrated item_state / attunement / pact_weapon without writing."""

    equipment = canonical.get("equipment")
    equipment = equipment if isinstance(equipment, Mapping) else {}
    new_item_state: dict[str, Any] | None = None
    item_state = equipment.get("item_state")
    if isinstance(item_state, Mapping):
        planned: dict[str, Any] = {}
        changed = False
        for key, value in item_state.items():
            text = str(key)
            if text.startswith("inst-"):
                matches = [e for e in owned if e.get("instance_id") == text]
                if not matches:
                    if prune_unknown_instances:
                        # Canonical-only records have no live removal event; a
                        # retired item is simply gone from ``item_refs``.
                        changed = True
                        continue
                    raise ItemInstanceMigrationError(
                        f"item_state refers to an unknown instance {text!r}"
                    )
                planned[key] = deepcopy(value)
                continue
            if "@" in text:
                try:
                    base, instance_id = _base_ref_of(text)
                except ItemTargetError as exc:
                    raise ItemInstanceMigrationError(str(exc)) from None
                matches = [
                    e for e in owned
                    if e.get("instance_id") == instance_id
                    and e.get("item_ref") == base
                ]
                if not matches:
                    if prune_unknown_instances:
                        changed = True
                        continue
                    raise ItemInstanceMigrationError(
                        f"item_state instance key {text!r} does not match "
                        f"an owned instance"
                    )
                planned[key] = deepcopy(value)
                continue
            # Legacy ref-keyed entry.
            try:
                base, embedded = _base_ref_of(text)
            except ItemTargetError as exc:
                raise ItemInstanceMigrationError(str(exc)) from None
            if embedded is not None or not text.startswith("item:"):
                raise ItemInstanceMigrationError(
                    f"item_state has an invalid key {text!r}"
                )
            instance_id, _ = _resolve_legacy_ref(owned, base, kind="item_state")
            if instance_id in planned:
                raise ItemInstanceMigrationError(
                    f"item_state has multiple entries mapping to {instance_id}"
                )
            planned[instance_id] = deepcopy(value)
            changed = True
        if changed:
            new_item_state = planned

    new_attunement: dict[str, Any] | None = None
    attunement = canonical.get("attunement")
    if isinstance(attunement, Mapping) and isinstance(attunement.get("refs"), list):
        new_refs: list[str] = []
        changed = False
        for raw in attunement.get("refs") or []:
            text = str(raw)
            try:
                base, instance_id = _base_ref_of(text)
            except ItemTargetError as exc:
                raise ItemInstanceMigrationError(str(exc)) from None
            if instance_id is not None:
                matches = [
                    e for e in owned
                    if e.get("instance_id") == instance_id
                    and e.get("item_ref") == base
                ]
                if not matches:
                    if prune_unknown_instances:
                        changed = True
                        continue
                    raise ItemInstanceMigrationError(
                        f"attunement entry {text!r} does not match an owned instance"
                    )
                new_refs.append(text)
                continue
            if not text.startswith("item:"):
                raise ItemInstanceMigrationError(
                    f"attunement has an invalid entry {text!r}"
                )
            instances = _instance_count(owned, base)
            copies = _copy_count(owned, base)
            if instances > 1 or copies > 1:
                count = max(instances, copies)
                raise ItemInstanceMigrationError(
                    f"cannot migrate attunement for {base}: {count} owned "
                    f"copies/instances; declare {base}@inst-<n> explicitly"
                )
            if instances == 1:
                entry = next(e for e in owned if e.get("item_ref") == base)
                instance_id = str(entry.get("instance_id") or "")
                if not instance_id:
                    raise ItemInstanceMigrationError(
                        f"cannot migrate attunement for {base}: instance has no id"
                    )
                new_refs.append(f"{base}@{instance_id}")
                changed = True
            else:
                # No owned instance: existing saves allowed an attunement to
                # outlive ownership.  Keep the entry (recorded in the report).
                logger.warning(
                    "attunement retains unowned legacy reference: %s", base,
                )
                new_refs.append(base)
        if changed:
            new_attunement = {"refs": sorted(new_refs)}

    new_pact: dict[str, Any] | None = None
    pact = canonical.get("pact_weapon")
    if isinstance(pact, Mapping) and not pact.get("instance_id"):
        raw_ref = str(pact.get("item_ref") or "")
        if pact.get("conjured"):
            # A conjured bond without a minted instance is unusable; never
            # migrate it onto an equipped weapon that happens to share the ref.
            return new_item_state, new_attunement, {}
        if raw_ref.startswith("item:") and "@" not in raw_ref:
            try:
                base, _ = _base_ref_of(raw_ref)
            except ItemTargetError as exc:
                raise ItemInstanceMigrationError(str(exc)) from None
            matches = [e for e in equipped if e.get("item_ref") == base]
            copies = sum(int(e.get("qty", 1) or 1) for e in matches)
            if len(matches) > 1 or copies > 1:
                count = max(len(matches), copies)
                raise ItemInstanceMigrationError(
                    f"cannot migrate pact_weapon for {base}: "
                    f"{count} equipped copies/instances; declare "
                    f"{base}@inst-<n> explicitly"
                )
            if len(matches) == 1:
                instance_id = str(matches[0].get("instance_id") or "")
                if not instance_id:
                    raise ItemInstanceMigrationError(
                        f"cannot migrate pact_weapon for {base}: instance has no id"
                    )
                new_pact = {"instance_id": instance_id, "item_ref": base}
            else:
                # The bonded weapon is no longer equipped: existing rule ends
                # the bond.  Signal deletion with an empty mapping.
                new_pact = {}
    return new_item_state, new_attunement, new_pact


def legacy_item_state_conflicts(
    canonical: Mapping[str, Any],
    owned: Sequence[Mapping[str, Any]],
    equipped: Sequence[Mapping[str, Any]],
) -> None:
    """Raise :class:`ItemInstanceMigrationError` if legacy state is ambiguous.

    Dangling records keyed by an explicit instance id are not ambiguity: the
    projection prunes them when the item is no longer owned, so they are
    ignored here and must not block equipment changes.
    """

    _legacy_state_plan(canonical, owned, equipped, prune_unknown_instances=True)


def migrate_legacy_item_state(
    canonical: dict[str, Any],
    owned: Sequence[Mapping[str, Any]],
    equipped: Sequence[Mapping[str, Any]],
    *,
    prune_unknown_instances: bool = False,
) -> bool:
    """Move ref-keyed canonical state onto instance keys; idempotent.

    All decisions are made before anything is written, so an ambiguity leaves
    the record untouched.
    """

    new_item_state, new_attunement, new_pact = _legacy_state_plan(
        canonical, owned, equipped,
        prune_unknown_instances=prune_unknown_instances,
    )
    changed = False
    if new_item_state is not None:
        canonical.setdefault("equipment", {})["item_state"] = new_item_state
        changed = True
    if new_attunement is not None:
        canonical["attunement"] = new_attunement
        changed = True
    if new_pact is not None:
        if new_pact:
            canonical["pact_weapon"] = new_pact
        else:
            canonical.pop("pact_weapon", None)
        changed = True
    return changed


def project_equipped_items(
    entries: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Validate equipped instance rows for canonical projection.

    Every entry must carry an instance id and the same instance id may not
    appear twice: that would be a corrupted live/target state, not something to
    deduplicate silently.
    """

    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in entries:
        instance_id = str(entry.get("instance_id") or "")
        item_ref = str(entry.get("item_ref") or "")
        if not instance_id or not item_ref:
            raise ItemTargetError(
                "equipped item projection requires instance_id and item_ref"
            )
        if instance_id in seen:
            raise ItemTargetError(f"duplicate equipped instance: {instance_id!r}")
        seen.add(instance_id)
        projected = {
            "instance_id": instance_id,
            "item_ref": item_ref,
            "slot": str(entry.get("slot") or ""),
        }
        # 通用附魔层的实例：基础物品身份是实例数据，不是定义字段，只在显式
        # 携带且合法时才投影（普通物品的规范条目形状保持不变）。
        base_item_ref = normalize_base_item_ref(entry.get("base_item_ref"))
        if base_item_ref:
            projected["base_item_ref"] = base_item_ref
        items.append(projected)
    return items


def target_for_instance(item_ref: str, instance_id: Any) -> str:
    """An addressed target for a known instance, or the base ref without one."""

    if not instance_id:
        return item_ref
    return join_target(item_ref, str(instance_id))


def resolve_item_event_target(
    canonical: Mapping[str, Any], raw_ref: Any, instance_id: Any = "",
) -> tuple[str, str]:
    """Resolve an item event's ref/instance against canonical equipment.

    New events name the instance.  A legacy event carrying only a bare ref is
    accepted only when exactly one equipped instance of that ref exists;
    several raise :class:`ItemTargetError` (never guess which one moved).
    """

    base, embedded = split_target(raw_ref)
    chosen = str(instance_id or embedded or "")
    if chosen:
        return base, chosen
    matches = [
        entry for entry in canonical_equipment_items(canonical)
        if str(entry.get("item_ref") or "") == base
    ]
    if len(matches) > 1:
        raise ItemTargetError(
            f"{base} has {len(matches)} instances; event must declare instance_id"
        )
    if len(matches) == 1 and matches[0].get("instance_id"):
        return base, str(matches[0]["instance_id"])
    return base, ""


def _same_item_target(raw: Any, base: str, instance_id: str) -> bool:
    text = str(raw or "")
    target_base, _, target_instance = text.partition("@")
    if target_base != base:
        return False
    if not instance_id:
        return True
    return target_instance == instance_id


def apply_live_item_events(
    sheet: dict[str, Any], events: Sequence[Mapping[str, Any]], actor_id: str,
) -> None:
    """Apply consumed/destroyed item events to one actor's live sheet rows.

    A legacy event without ``instance_id`` falls back to a unique bare-ref
    match inside ``state_items``; several matching rows fail the whole batch
    instead of guessing which copy was spent.
    """

    from src.commands.state_items import (
        remove_destroyed_item,
        take_from_inventory,
    )
    from src.rulesets.events import EventBatchError

    for event in events:
        if str(event.get("actor_id") or "") != actor_id:
            continue
        event_type = str(event.get("type") or "")
        instance_id = str(event.get("instance_id") or "")
        if event_type == "dnd2024.item.consumed":
            for _ in range(int(event.get("amount", 1) or 1)):
                taken = take_from_inventory(
                    sheet, "", str(event["item_ref"]), instance_id=instance_id,
                )
                if taken is None:
                    raise EventBatchError(
                        f"item is no longer carried: {event['item_ref']}"
                    )
        elif event_type == "dnd2024.item.destroyed":
            remove_destroyed_item(
                sheet, str(event["item_ref"]), instance_id=instance_id,
            )


def remove_destroyed_from_canonical(
    canonical: dict[str, Any], raw_ref: Any, instance_id: Any = "",
) -> None:
    """Drop one destroyed item's canonical state without touching siblings."""

    destroyed_ref, destroyed_instance = resolve_item_event_target(
        canonical, raw_ref, instance_id,
    )
    equipment = canonical.get("equipment")
    if isinstance(equipment, dict):
        items = equipment.get("items")
        if isinstance(items, list):
            equipment["items"] = [
                entry for entry in items
                if not (
                    isinstance(entry, dict)
                    and str(entry.get("item_ref") or "") == destroyed_ref
                    and (
                        not destroyed_instance
                        or str(entry.get("instance_id") or "") == destroyed_instance
                    )
                )
            ]
        refs = equipment.get("item_refs")
        if isinstance(refs, list):
            if isinstance(equipment.get("items"), list):
                equipment["item_refs"] = equipped_item_refs(equipment["items"])
            else:
                equipment["item_refs"] = [
                    ref for ref in refs if str(ref).split("@", 1)[0] != destroyed_ref
                ]
        item_state = equipment.get("item_state")
        if isinstance(item_state, dict):
            if destroyed_instance:
                item_state.pop(destroyed_instance, None)
            else:
                item_state.pop(destroyed_ref, None)
    attunement = canonical.get("attunement")
    if isinstance(attunement, dict) and isinstance(attunement.get("refs"), list):
        attunement["refs"] = [
            ref for ref in attunement["refs"]
            if not _same_item_target(ref, destroyed_ref, destroyed_instance)
        ]
    pact = canonical.get("pact_weapon")
    if isinstance(pact, dict):
        bound_instance = str(pact.get("instance_id") or "")
        bound_ref = str(pact.get("item_ref") or "")
        if not destroyed_instance or bound_instance == destroyed_instance or (
            not bound_instance and bound_ref == destroyed_ref
        ):
            canonical.pop("pact_weapon", None)

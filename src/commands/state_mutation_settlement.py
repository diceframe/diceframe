"""Server-validated settlement of planner-proposed ``state_mutations``.

The engine module :mod:`src.engine.state_mutation_legality` owns the policy
constants and the narration receipt renderer.  Settlement lives in the
commands layer because item mutations need the generic item identity/ownership
helpers (``commands.item_instances`` / ``commands.state_items``) and the
optional ruleset hooks in ``src.rulesets.contracts``.

When the active LLM supports tool calling, the check planner may propose
structured ``state_mutations`` (inventory consumption, item grants, or bounded
freeform resource deltas).  Every proposal is validated against authoritative
player sheets BEFORE narration:

- ``inventory_consume`` accepts an optional stable ``item_instance_id``
  (``inst-N``) resolved across both ``inventory`` and ``equipment``.  Without
  one, the exact case-folded name must match exactly one row across both
  lists; several matches are refused with candidate handles instead of
  guessing the first row.
- ``inventory_add`` accepts an optional canonical ``item_ref``
  (``item:<id>``) validated by the bound runtime through
  ``CharacterItemReferenceRuntime``; the granted row carries the ref and a
  freshly minted instance id.  ``broken: true`` grants the item already broken
  (always a fresh row, never merged into an intact stack).
- ``inventory_damage`` marks one owned instance broken (by handle or unique
  name); an equipped instance is unequipped back to the pack first.
  ``inventory_repair`` clears the mark.  Both go through the optional
  ``CharacterItemConditionRuntime`` hook so ruleset state stays canonical.
- Inventory additions respect ADR 0002: items matching a round purchase intent
  or economy offer are blocked here so paid goods still require explicit payer
  confirmation.
- Resource deltas clamp strictly to ``[min, max]`` and refuse to mutate
  authoritative ruleset sheets (sheets carrying ``ruleset_character``).
- After item mutations on a ruleset-authoritative character, the bound runtime
  is asked to reconcile its projection through
  ``CharacterStateReconciliationRuntime`` (the same contract the narrative
  state update path uses).
- When a model or proxy does not support tool calling (or emits no
  ``state_mutations``), this module is a no-op and the legacy ``protocol.py``
  line-tag path continues unchanged.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from src.commands.item_instances import (
    ItemIdentityError,
    ensure_item_instance_ids,
    is_item_instance_id,
    mint_item_instance_id,
)
from src.commands.state_items import take_from_inventory, unequip_item
from src.engine import module_hooks
from src.engine.character_utils import apply_hp_delta
from src.engine.difficulty import EASY as EASY_DIFFICULTY, HARD as HARD_DIFFICULTY
from src.engine.modules import game_config, progression_state
from src.engine.state_mutation_legality import (
    MAX_MUTATION_QTY,
    MAX_RESOURCE_DELTA,
    MAX_STATE_MUTATIONS,
    MUTATION_KINDS,
    WORLD_MUTATION_KINDS,
)
from src.rulesets.contracts import (
    CharacterItemConditionRuntime,
    CharacterItemReferenceRuntime,
    CharacterStateReconciliationRuntime,
)

logger = logging.getLogger("trpg")

_VALID_QUEST_STATUSES = frozenset({"active", "completed", "failed"})
_VALID_NPC_RELATIONS = frozenset({"friendly", "neutral", "hostile", "boss"})
_MAX_CANDIDATES = 10

_TOP_LEVEL_RESOURCES = {
    "mp": ("mp", "max_mp"),
    "san": ("san", "max_san"),
    "luck": ("luck", "max_luck"),
}


def _item_qty(entry: Mapping[str, Any]) -> int:
    raw = entry.get("qty", 1)
    if isinstance(raw, bool):
        return 1
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 1


def _find_inventory_entry(inventory: list[Any], item_name: str) -> tuple[int, dict[str, Any]] | None:
    needle = item_name.strip().casefold()
    if not needle:
        return None
    for idx, entry in enumerate(inventory):
        if isinstance(entry, dict):
            name = str(entry.get("name") or "").strip().casefold()
            if name == needle:
                return idx, entry
        elif isinstance(entry, str) and entry.strip().casefold() == needle:
            normalized = {"name": entry.strip(), "qty": 1}
            inventory[idx] = normalized
            return idx, normalized
    return None


def _matches_purchase_blocker(
    uid: str,
    item_name: str,
    blocked_targets: set[tuple[str, str]],
) -> bool:
    needle = item_name.strip().casefold()
    if not needle:
        return False
    for blocked_uid, blocked_target in blocked_targets:
        if blocked_uid != uid:
            continue
        if needle == blocked_target or needle in blocked_target or blocked_target in needle:
            return True
    return False


def _apply_resource_delta(
    sheet: dict[str, Any],
    resource: str,
    delta: int,
) -> dict[str, Any]:
    if sheet.get("ruleset_character"):
        return {"status": "rejected", "code": "AUTHORITATIVE_SHEET_PROTECTED"}

    key = resource.strip().lower()
    if key == "hp":
        before = int(sheet.get("hp", 0) or 0)
        after = apply_hp_delta(sheet, delta, bounded=True)
        return {"status": "applied", "before": before, "after": after, "delta": after - before}

    resources = sheet.get("resources")
    if isinstance(resources, dict):
        matched_key = next((k for k in resources if str(k).lower() == key), None)
        if matched_key is not None and isinstance(resources[matched_key], dict):
            pool = resources[matched_key]
            before = int(pool.get("current", 0) or 0)
            min_val = int(pool.get("min", 0) or 0)
            max_raw = pool.get("max")
            max_val = int(max_raw) if isinstance(max_raw, (int, float)) and not isinstance(max_raw, bool) else None
            after = before + delta
            if after < min_val:
                after = min_val
            if max_val is not None and after > max_val:
                after = max_val
            pool["current"] = after
            return {"status": "applied", "before": before, "after": after, "delta": after - before}

    if key in _TOP_LEVEL_RESOURCES:
        cur_k, max_k = _TOP_LEVEL_RESOURCES[key]
        if cur_k in sheet:
            before = int(sheet.get(cur_k, 0) or 0)
            max_raw = sheet.get(max_k)
            max_val = int(max_raw) if isinstance(max_raw, (int, float)) and not isinstance(max_raw, bool) else None
            after = max(0, before + delta)
            if max_val is not None and after > max_val:
                after = max_val
            sheet[cur_k] = after
            return {"status": "applied", "before": before, "after": after, "delta": after - before}

    return {"status": "rejected", "code": "RESOURCE_UNKNOWN"}


# ---------------------------------------------------------------------------
# item handles (inventory + equipment)
# ---------------------------------------------------------------------------


def _prepare_sheet_rows(sheet: dict[str, Any]) -> bool:
    """Ensure both item lists exist and every row carries its identity."""

    for key in ("inventory", "equipment"):
        if not isinstance(sheet.get(key), list):
            sheet[key] = []
    try:
        ensure_item_instance_ids(sheet)
        return True
    except (ItemIdentityError, ValueError):
        logger.warning("character sheet item identities are corrupt; refusing item mutation", exc_info=True)
        return False


def _locate_instance(sheet: Mapping[str, Any], instance_id: str) -> tuple[str, int, Any] | None:
    for bucket in ("inventory", "equipment"):
        rows = sheet.get(bucket)
        if not isinstance(rows, list):
            continue
        for index, row in enumerate(rows):
            if isinstance(row, dict) and str(row.get("instance_id") or "") == instance_id:
                return bucket, index, row
    return None


def _locate_by_name(sheet: Mapping[str, Any], needle: str) -> list[tuple[str, int, Any]]:
    matches: list[tuple[str, int, Any]] = []
    for bucket in ("inventory", "equipment"):
        rows = sheet.get(bucket)
        if not isinstance(rows, list):
            continue
        for index, row in enumerate(rows):
            if isinstance(row, dict):
                if str(row.get("name") or "").strip().casefold() == needle:
                    matches.append((bucket, index, row))
            elif isinstance(row, str) and row.strip().casefold() == needle:
                matches.append((bucket, index, row))
    return matches


def _candidate(row: Any, bucket: str = "") -> dict[str, Any]:
    if isinstance(row, dict):
        entry: dict[str, Any] = {
            "item_instance_id": str(row.get("instance_id") or ""),
            "name": str(row.get("name") or ""),
            "qty": _item_qty(row),
        }
        if bucket == "equipment":
            slot = str(row.get("slot") or "")
            if slot:
                entry["slot"] = slot
        if not entry["item_instance_id"]:
            entry.pop("item_instance_id")
        return entry
    return {"name": str(row or "").strip(), "qty": 1}


def _row_handle_fields(row: Any, bucket: str) -> dict[str, Any]:
    if not isinstance(row, dict):
        return {}
    fields: dict[str, Any] = {}
    instance_id = str(row.get("instance_id") or "")
    if instance_id:
        fields["item_instance_id"] = instance_id
    item_ref = str(row.get("item_ref") or "")
    if item_ref:
        fields["item_ref"] = item_ref
    if bucket == "equipment":
        slot = str(row.get("slot") or "")
        if slot:
            fields["slot"] = slot
    return fields


def _remove_inventory_row(sheet: dict[str, Any], row: dict[str, Any], qty: int) -> bool:
    instance_id = str(row.get("instance_id") or "")
    if not instance_id:
        return False
    for _ in range(qty):
        if take_from_inventory(sheet, "", "", instance_id=instance_id) is None:
            return False
    return True


def _resolve_item_reference_name(
    runtime: Any, item_ref: str, locale: str,
) -> str | None:
    if runtime is None or not isinstance(runtime, CharacterItemReferenceRuntime):
        return None
    try:
        resolved = runtime.resolve_item_reference(item_ref, locale)
    except Exception:
        logger.warning("item reference resolution failed: %s", item_ref, exc_info=True)
        return None
    if not isinstance(resolved, str) or not resolved.strip():
        return None
    return resolved.strip()


def _locate_mutation_target(
    sheet: Mapping[str, Any], item_name: str, raw_instance: str,
) -> tuple[tuple[str, int, Any] | None, str, list[dict[str, Any]] | None]:
    if raw_instance:
        if not is_item_instance_id(raw_instance):
            return None, "ITEM_TARGET_INVALID", None
        found = _locate_instance(sheet, raw_instance)
        if found is None:
            return None, "ITEM_NOT_OWNED", None
        return found, "", None
    matches = _locate_by_name(sheet, item_name.strip().casefold())
    if not matches:
        return None, "ITEM_NOT_OWNED", None
    if len(matches) > 1:
        return None, "ITEM_AMBIGUOUS", [
            _candidate(row, bucket)
            for bucket, _index, row in matches[:_MAX_CANDIDATES]
        ]
    return matches[0], "", None


def _write_live_row_broken(
    sheet: dict[str, Any], instance_id: str, broken: bool, reason: str = "",
) -> None:
    for bucket in ("inventory", "equipment"):
        rows = sheet.get(bucket)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict) or str(row.get("instance_id") or "") != instance_id:
                continue
            if broken:
                row["broken"] = True
                if reason:
                    row["broken_reason"] = reason
            else:
                row.pop("broken", None)
                row.pop("broken_reason", None)


def _set_item_broken(
    runtime: Any,
    sheet: dict[str, Any],
    instance_id: str,
    broken: bool,
    reason: str = "",
) -> bool:
    if isinstance(runtime, CharacterItemConditionRuntime):
        try:
            if broken:
                runtime.mark_item_broken(sheet, instance_id, reason)
            else:
                runtime.repair_item(sheet, instance_id)
        except Exception:
            logger.warning("item condition hook failed: %s", instance_id, exc_info=True)
            return False
    _write_live_row_broken(sheet, instance_id, broken, reason)
    return True


def apply_planned_state_mutations(
    instance: Any,
    mutations: Sequence[Mapping[str, Any]] | None,
    *,
    economy_offers: Sequence[Mapping[str, Any]] | None = None,
    unpriced_intents: Sequence[Mapping[str, Any]] | None = None,
    runtime: Any = None,
) -> list[dict[str, Any]]:
    """Validate and execute planner-proposed state mutations server-side.

    Returns structured receipts (both ``applied`` and ``rejected``) suitable for
    storage in ``module_hooks.STATE_MUTATIONS`` and prompt injection before
    narration. Never raises on malformed input.
    """
    if not isinstance(mutations, Sequence) or isinstance(mutations, (str, bytes)) or not mutations:
        return []

    players = getattr(instance, "players", None)
    players_map = players if isinstance(players, Mapping) else {}

    blocked_purchases: set[tuple[str, str]] = set()
    for group in (economy_offers or (), unpriced_intents or ()):
        for item in group:
            if not isinstance(item, Mapping):
                continue
            p_uid = str(item.get("payer_uid") or item.get("player") or "").strip()
            target = str(item.get("target") or "").strip().casefold()
            if p_uid and target:
                blocked_purchases.add((p_uid, target))

    receipts: list[dict[str, Any]] = []
    touched_uids: set[str] = set()
    for raw in list(mutations)[:MAX_STATE_MUTATIONS]:
        if not isinstance(raw, Mapping):
            continue
        kind = str(raw.get("kind") or "").strip()
        if kind not in MUTATION_KINDS:
            continue
        reason = str(raw.get("reason") or "").strip()[:160]

        if kind in WORLD_MUTATION_KINDS:
            if kind == "scene_change":
                scene = str(raw.get("scene") or "").strip()[:200]
                if not scene:
                    continue
                set_scene = getattr(instance, "set_scene", None)
                if callable(set_scene):
                    set_scene(scene)
                receipts.append({
                    "kind": kind,
                    "scene": scene,
                    "status": "applied",
                    "reason": reason,
                })
            elif kind == "quest_update":
                qname = str(raw.get("quest_name") or "").strip()[:120]
                qstatus = str(raw.get("quest_status") or "active").strip().lower()
                if not qname or qstatus not in _VALID_QUEST_STATUSES:
                    continue
                qdesc = str(raw.get("quest_description") or "").strip()[:240]
                tracker = getattr(instance, "plot_tracker", None)
                if tracker is None and hasattr(instance, "plot_tracker"):
                    from src.engine.plot_tracker import PlotTracker

                    tracker = PlotTracker()
                    instance.plot_tracker = tracker
                if tracker is not None and callable(getattr(tracker, "apply_update", None)):
                    quest_payload: dict[str, Any] = {
                        "id": qname,
                        "title": qname,
                        "status": qstatus,
                    }
                    if qdesc:
                        quest_payload["description"] = qdesc
                    tracker.apply_update(
                        {"quests": [quest_payload]},
                        progression_state.round_value(instance),
                    )
                receipts.append({
                    "kind": kind,
                    "quest_name": qname,
                    "quest_status": qstatus,
                    "quest_description": qdesc,
                    "status": "applied",
                    "reason": reason,
                })
            elif kind == "npc_upsert":
                npc_name = str(raw.get("npc_name") or "").strip()[:80]
                npc_rel = str(raw.get("npc_relation") or "neutral").strip().lower()
                if not npc_name or npc_rel not in _VALID_NPC_RELATIONS:
                    continue
                if not module_hooks.ask(module_hooks.NPC_ADMISSION, instance, npc_name, default=True):
                    receipts.append({
                        "kind": kind,
                        "npc_name": npc_name,
                        "npc_relation": npc_rel,
                        "status": "rejected",
                        "code": "NPC_ADMISSION_DENIED",
                        "reason": reason,
                    })
                    continue
                npc_desc = str(raw.get("npc_description") or "").strip()[:240]
                npcs = getattr(instance, "npcs", None)
                if isinstance(npcs, dict):
                    patch: dict[str, Any] = {"name": npc_name, "tier": npc_rel, "relation": npc_rel}
                    if npc_desc:
                        patch["description"] = npc_desc
                    if npc_name in npcs and isinstance(npcs[npc_name], dict):
                        npcs[npc_name].update(patch)
                    else:
                        diff = game_config.difficulty_code(instance)
                        base_hp = {"friendly": 15, "neutral": 20, "hostile": 30, "boss": 60}.get(npc_rel, 20)
                        if diff == HARD_DIFFICULTY:
                            base_hp = int(base_hp * 1.3)
                        elif diff == EASY_DIFFICULTY:
                            base_hp = int(base_hp * 0.7)
                        base_armor = {"friendly": 0, "neutral": 1, "hostile": 2, "boss": 5}.get(npc_rel, 1)
                        npcs[npc_name] = {
                            "name": npc_name,
                            "character_name": npc_name,
                            "first_seen_round": progression_state.round_value(instance),
                            "hp": base_hp,
                            "max_hp": base_hp,
                            "armor": base_armor,
                            **patch,
                        }
                receipts.append({
                    "kind": kind,
                    "npc_name": npc_name,
                    "npc_relation": npc_rel,
                    "status": "applied",
                    "reason": reason,
                })
            elif kind == "memory_note":
                content = str(raw.get("memory_content") or "").strip()[:240]
                if not content:
                    continue
                receipts.append({
                    "kind": kind,
                    "memory_content": content,
                    "status": "applied",
                    "reason": reason,
                })
            continue

        uid = str(raw.get("player") or "").strip()
        if uid not in players_map:
            continue
        player = players_map[uid]
        if not isinstance(player, Mapping):
            continue
        sheet = player.get("character_sheet")
        if not isinstance(sheet, dict):
            continue
        char_name = str(player.get("character_name") or uid)

        if kind == "inventory_consume":
            item_name = str(raw.get("item") or "").strip()[:120]
            raw_instance = str(raw.get("item_instance_id") or "").strip()[:64]
            qty = raw.get("quantity", 1)
            if (
                (not item_name and not raw_instance)
                or isinstance(qty, bool)
                or not isinstance(qty, int)
                or qty < 1
                or qty > MAX_MUTATION_QTY
            ):
                continue
            base_receipt: dict[str, Any] = {
                "player": uid,
                "character_name": char_name,
                "kind": kind,
                "item": item_name,
                "quantity": qty,
                "reason": reason,
            }
            if raw_instance and not is_item_instance_id(raw_instance):
                receipts.append({
                    **base_receipt, "status": "rejected", "code": "ITEM_TARGET_INVALID",
                })
                continue
            if not _prepare_sheet_rows(sheet):
                receipts.append({
                    **base_receipt,
                    "status": "rejected",
                    "code": "ITEM_TARGET_INVALID",
                })
                continue

            found: tuple[str, int, Any] | None = None
            if raw_instance:
                found = _locate_instance(sheet, raw_instance)
                if found is None:
                    receipts.append({
                        **base_receipt,
                        "status": "rejected",
                        "code": "ITEM_NOT_OWNED",
                        "available": 0,
                    })
                    continue
            else:
                matches = _locate_by_name(sheet, item_name.strip().casefold())
                if not matches:
                    receipts.append({
                        **base_receipt,
                        "status": "rejected",
                        "code": "ITEM_NOT_OWNED",
                        "available": 0,
                    })
                    continue
                if len(matches) > 1:
                    receipts.append({
                        **base_receipt,
                        "status": "rejected",
                        "code": "ITEM_AMBIGUOUS",
                        "candidates": [
                            _candidate(row, bucket)
                            for bucket, _index, row in matches[:_MAX_CANDIDATES]
                        ],
                    })
                    continue
                found = matches[0]

            bucket, index, row = found
            row_dict = row if isinstance(row, dict) else None
            handle_fields = _row_handle_fields(row_dict, bucket)
            subject = str((row_dict or {}).get("name") or (row if isinstance(row, str) else "") or item_name)
            available = _item_qty(row_dict) if row_dict is not None else 1
            if bucket == "equipment":
                # An equipped piece is one worn item; removing it empties the slot.
                available = 1
            if qty > available:
                receipts.append({
                    **base_receipt,
                    "item": subject,
                    **handle_fields,
                    "status": "rejected",
                    "code": "ITEM_INSUFFICIENT",
                    "available": available,
                })
                continue

            if bucket == "equipment":
                rows = sheet.get("equipment")
                if not isinstance(rows, list) or index >= len(rows) or rows[index] is not row:
                    receipts.append({
                        **base_receipt,
                        "item": subject,
                        **handle_fields,
                        "status": "rejected",
                        "code": "ITEM_NOT_OWNED",
                        "available": 0,
                    })
                    continue
                rows.pop(index)
            elif row_dict is not None:
                if not _remove_inventory_row(sheet, row_dict, qty):
                    receipts.append({
                        **base_receipt,
                        "item": subject,
                        **handle_fields,
                        "status": "rejected",
                        "code": "ITEM_NOT_OWNED",
                        "available": 0,
                    })
                    continue
            else:
                inv_rows = sheet.get("inventory")
                if isinstance(inv_rows, list) and index < len(inv_rows) and inv_rows[index] is row:
                    inv_rows.pop(index)

            remaining = 0 if bucket == "equipment" else available - qty
            touched_uids.add(uid)
            receipts.append({
                **base_receipt,
                "item": subject,
                **handle_fields,
                "status": "applied",
                "remaining": remaining,
            })

        elif kind == "inventory_add":
            item_name = str(raw.get("item") or "").strip()[:120]
            raw_ref = str(raw.get("item_ref") or "").strip()[:120]
            qty = raw.get("quantity", 1)
            raw_broken = raw.get("broken") is True
            if (
                (not item_name and not raw_ref)
                or isinstance(qty, bool)
                or not isinstance(qty, int)
                or qty < 1
                or qty > MAX_MUTATION_QTY
            ):
                continue
            base_receipt = {
                "player": uid,
                "character_name": char_name,
                "kind": kind,
                "item": item_name,
                "quantity": qty,
                "reason": reason,
            }
            if raw_ref:
                if not _prepare_sheet_rows(sheet):
                    receipts.append({
                        **base_receipt,
                        "item": raw_ref,
                        "item_ref": raw_ref,
                        "status": "rejected",
                        "code": "ITEM_REF_UNKNOWN",
                    })
                    continue
                canonical = sheet.get("ruleset_character")
                locale = str((canonical.get("locale") if isinstance(canonical, Mapping) else "") or getattr(instance, "language", "") or "")
                resolved = _resolve_item_reference_name(runtime, raw_ref, locale)
                if resolved is None:
                    receipts.append({
                        **base_receipt,
                        "item": item_name or raw_ref,
                        "item_ref": raw_ref,
                        "status": "rejected",
                        "code": "ITEM_REF_UNKNOWN",
                    })
                    continue
                if _matches_purchase_blocker(uid, resolved, blocked_purchases) or (
                    item_name and _matches_purchase_blocker(uid, item_name, blocked_purchases)
                ):
                    receipts.append({
                        **base_receipt,
                        "item": resolved,
                        "item_ref": raw_ref,
                        "status": "rejected",
                        "code": "PURCHASE_REQUIRES_CONFIRMATION",
                    })
                    continue
                inventory = sheet["inventory"]
                instance_id = mint_item_instance_id(sheet)
                new_row = {
                    "name": resolved,
                    "qty": qty,
                    "item_ref": raw_ref,
                    "instance_id": instance_id,
                }
                inventory.append(new_row)
                if raw_broken:
                    if not _set_item_broken(runtime, sheet, instance_id, True, reason):
                        if new_row in inventory:
                            inventory.remove(new_row)
                        receipts.append({
                            **base_receipt,
                            "item": resolved,
                            "item_ref": raw_ref,
                            "status": "rejected",
                            "code": "ITEM_TARGET_INVALID",
                        })
                        continue
                touched_uids.add(uid)
                extra: dict[str, Any] = {"broken": True} if raw_broken else {}
                receipts.append({
                    **base_receipt,
                    "item": resolved,
                    "item_ref": raw_ref,
                    "item_instance_id": instance_id,
                    "status": "applied",
                    "remaining": qty,
                    **extra,
                })
                continue

            if _matches_purchase_blocker(uid, item_name, blocked_purchases):
                receipts.append({
                    **base_receipt,
                    "status": "rejected",
                    "code": "PURCHASE_REQUIRES_CONFIRMATION",
                })
                continue
            if not _prepare_sheet_rows(sheet):
                receipts.append({
                    **base_receipt,
                    "status": "rejected",
                    "code": "ITEM_TARGET_INVALID",
                })
                continue
            inv = sheet["inventory"]
            # A broken grant never merges into an intact row: it is its own
            # instance so "cannot equip" and a later repair address exactly it.
            existing = None if raw_broken else _find_inventory_entry(inv, item_name)
            added_broken_id = ""
            if existing is not None:
                _, entry = existing
                new_qty = _item_qty(entry) + qty
                entry["qty"] = new_qty
                final_name = str(entry.get("name") or item_name)
            else:
                new_qty = qty
                final_name = item_name
                added_broken_id = mint_item_instance_id(sheet)
                new_row = {
                    "name": item_name,
                    "qty": qty,
                    "instance_id": added_broken_id,
                }
                inv.append(new_row)
                if raw_broken and not _set_item_broken(
                    runtime, sheet, added_broken_id, True, reason,
                ):
                    if new_row in inv:
                        inv.remove(new_row)
                    receipts.append({
                        **base_receipt,
                        "item": item_name,
                        "status": "rejected",
                        "code": "ITEM_TARGET_INVALID",
                    })
                    continue
            touched_uids.add(uid)
            extra = {"item_instance_id": added_broken_id, "broken": True} if raw_broken else {}
            receipts.append({
                **base_receipt,
                "item": final_name,
                "status": "applied",
                "remaining": new_qty,
                **extra,
            })

        elif kind in ("inventory_damage", "inventory_repair"):
            item_name = str(raw.get("item") or "").strip()[:120]
            raw_instance = str(raw.get("item_instance_id") or "").strip()[:64]
            if not item_name and not raw_instance:
                continue
            damage = kind == "inventory_damage"
            base_receipt = {
                "player": uid,
                "character_name": char_name,
                "kind": kind,
                "item": item_name,
                "reason": reason,
            }
            if not _prepare_sheet_rows(sheet):
                receipts.append({
                    **base_receipt, "status": "rejected", "code": "ITEM_TARGET_INVALID",
                })
                continue
            found, code, candidates = _locate_mutation_target(sheet, item_name, raw_instance)
            if found is None:
                rejected = {**base_receipt, "status": "rejected", "code": code}
                if candidates:
                    rejected["candidates"] = candidates
                receipts.append(rejected)
                continue
            bucket, _index, row = found
            row_dict = row if isinstance(row, dict) else None
            handle_fields = _row_handle_fields(row_dict, bucket)
            subject = str(
                (row_dict or {}).get("name")
                or (row if isinstance(row, str) else "")
                or item_name
            )
            instance_id = str((row_dict or {}).get("instance_id") or "") or raw_instance
            if not instance_id:
                receipts.append({
                    **base_receipt, "item": subject, **handle_fields,
                    "status": "rejected", "code": "ITEM_TARGET_INVALID",
                })
                continue
            if damage and bucket == "equipment":
                # Broken items cannot stay equipped: move it back to the pack
                # before marking, so the equipped projection drops it at once.
                if not unequip_item(sheet, subject, instance_id=instance_id):
                    receipts.append({
                        **base_receipt, "item": subject, **handle_fields,
                        "status": "rejected", "code": "ITEM_TARGET_INVALID",
                    })
                    continue
                handle_fields.pop("slot", None)
            if not _set_item_broken(runtime, sheet, instance_id, damage, reason):
                receipts.append({
                    **base_receipt, "item": subject, **handle_fields,
                    "status": "rejected", "code": "ITEM_TARGET_INVALID",
                })
                continue
            touched_uids.add(uid)
            receipts.append({
                **base_receipt,
                "item": subject,
                **handle_fields,
                "status": "applied",
                "broken": damage,
            })

        elif kind == "resource_delta":
            resource = str(raw.get("resource") or "").strip()[:64]
            delta = raw.get("delta")
            if (
                not resource
                or isinstance(delta, bool)
                or not isinstance(delta, int)
                or delta == 0
                or abs(delta) > MAX_RESOURCE_DELTA
            ):
                continue
            outcome = _apply_resource_delta(sheet, resource, delta)
            receipts.append({
                "player": uid,
                "character_name": char_name,
                "kind": kind,
                "resource": resource,
                "delta": delta,
                "reason": reason,
                **outcome,
            })

    reconciler = runtime if isinstance(runtime, CharacterStateReconciliationRuntime) else None
    if reconciler is not None:
        for uid in sorted(touched_uids):
            sheet = players_map.get(uid, {}).get("character_sheet")
            if not isinstance(sheet, dict) or not isinstance(sheet.get("ruleset_character"), dict):
                continue
            try:
                reconciler.reconcile_character_state(
                    instance, uid, frozenset({"equipment", "inventory"}),
                )
            except Exception:
                logger.warning(
                    "state mutation reconcile failed: uid=%s round=%d",
                    uid, progression_state.round_value(instance), exc_info=True,
                )

    return receipts


__all__ = [
    "apply_planned_state_mutations",
]

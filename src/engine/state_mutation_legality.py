"""Server-validated dual-track state mutations for freeform narration turns.

When the active LLM supports tool calling, the check planner may propose
structured ``state_mutations`` (inventory consumption, non-purchase item gains,
or bounded freeform resource deltas). This module validates every proposal
against authoritative player sheets BEFORE narration:

- Inventory consumption verifies exact ownership and quantity; missing or
  insufficient items are rejected with structured receipts so the narrator
  faithfully blocks the use instead of hallucinating supplies.
- Inventory additions respect ADR 0002: items matching a round purchase intent
  or economy offer are blocked here so paid goods still require explicit payer
  confirmation.
- Resource deltas clamp strictly to ``[min, max]`` and refuse to mutate
  authoritative ruleset sheets (sheets carrying ``ruleset_character``), keeping
  authoritative combat/rest mechanics isolated.
- When a model or proxy does not support tool calling (or emits no
  ``state_mutations``), this module is a no-op and the legacy ``protocol.py``
  line-tag path continues unchanged.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from src.engine import module_hooks
from src.engine.character_utils import apply_hp_delta

_STATE_MUTATIONS_MODULE = "state_mutations"
_ROUND_ATTR = "_round_state_mutations"


def _clear_round_mutations(instance: Any) -> None:
    try:
        setattr(instance, _ROUND_ATTR, [])
    except AttributeError:
        pass


def _record_round_mutations(instance: Any, kind: str, items: Any) -> None:
    if kind != module_hooks.STATE_MUTATIONS:
        return
    try:
        setattr(instance, _ROUND_ATTR, list(items) if isinstance(items, list) else [])
    except AttributeError:
        pass


def _read_round_mutations(instance: Any, kind: str) -> list[dict[str, Any]] | None:
    if kind != module_hooks.STATE_MUTATIONS:
        return None
    raw = getattr(instance, _ROUND_ATTR, None)
    return list(raw) if isinstance(raw, list) else []


module_hooks.register(module_hooks.ROUND_RESET, _STATE_MUTATIONS_MODULE, _clear_round_mutations)
module_hooks.register(module_hooks.STATE_RECORD, _STATE_MUTATIONS_MODULE, _record_round_mutations)
module_hooks.register(module_hooks.STATE_READ, _STATE_MUTATIONS_MODULE, _read_round_mutations)

MAX_STATE_MUTATIONS = 8
MAX_MUTATION_QTY = 20
MAX_RESOURCE_DELTA = 200
MUTATION_KINDS = ("inventory_consume", "inventory_add", "resource_delta")

_TOP_LEVEL_RESOURCES = {
    "mp": ("mp", "max_mp"),
    "san": ("san", "max_san"),
    "luck": ("luck", "max_luck"),
}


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


def _item_qty(entry: Mapping[str, Any]) -> int:
    raw = entry.get("qty", 1)
    if isinstance(raw, bool):
        return 1
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 1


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


def apply_planned_state_mutations(
    instance: Any,
    mutations: Sequence[Mapping[str, Any]] | None,
    *,
    economy_offers: Sequence[Mapping[str, Any]] | None = None,
    unpriced_intents: Sequence[Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Validate and execute planner-proposed state mutations server-side.

    Returns structured receipts (both ``applied`` and ``rejected``) suitable for
    storage in ``module_hooks.STATE_MUTATIONS`` and prompt injection before
    narration. Never raises on malformed input.
    """
    if not isinstance(mutations, Sequence) or isinstance(mutations, (str, bytes)) or not mutations:
        return []

    players = getattr(instance, "players", None)
    if not isinstance(players, Mapping):
        return []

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
    for raw in list(mutations)[:MAX_STATE_MUTATIONS]:
        if not isinstance(raw, Mapping):
            continue
        uid = str(raw.get("player") or "").strip()
        kind = str(raw.get("kind") or "").strip()
        if uid not in players or kind not in MUTATION_KINDS:
            continue
        player = players[uid]
        if not isinstance(player, Mapping):
            continue
        sheet = player.get("character_sheet")
        if not isinstance(sheet, dict):
            continue
        char_name = str(player.get("character_name") or uid)
        reason = str(raw.get("reason") or "").strip()[:160]

        if kind == "inventory_consume":
            item_name = str(raw.get("item") or "").strip()[:120]
            qty = raw.get("quantity", 1)
            if not item_name or isinstance(qty, bool) or not isinstance(qty, int) or qty < 1 or qty > MAX_MUTATION_QTY:
                continue
            inv = sheet.get("inventory")
            if not isinstance(inv, list):
                inv = []
                sheet["inventory"] = inv
            found = _find_inventory_entry(inv, item_name)
            if found is None:
                receipts.append({
                    "player": uid,
                    "character_name": char_name,
                    "kind": kind,
                    "item": item_name,
                    "quantity": qty,
                    "status": "rejected",
                    "code": "ITEM_NOT_OWNED",
                    "available": 0,
                    "reason": reason,
                })
                continue
            idx, entry = found
            available = _item_qty(entry)
            if available < qty:
                receipts.append({
                    "player": uid,
                    "character_name": char_name,
                    "kind": kind,
                    "item": str(entry.get("name") or item_name),
                    "quantity": qty,
                    "status": "rejected",
                    "code": "ITEM_INSUFFICIENT",
                    "available": available,
                    "reason": reason,
                })
                continue
            remaining = available - qty
            if remaining <= 0:
                inv.pop(idx)
            else:
                entry["qty"] = remaining
            receipts.append({
                "player": uid,
                "character_name": char_name,
                "kind": kind,
                "item": str(entry.get("name") or item_name),
                "quantity": qty,
                "status": "applied",
                "remaining": remaining,
                "reason": reason,
            })

        elif kind == "inventory_add":
            item_name = str(raw.get("item") or "").strip()[:120]
            qty = raw.get("quantity", 1)
            if not item_name or isinstance(qty, bool) or not isinstance(qty, int) or qty < 1 or qty > MAX_MUTATION_QTY:
                continue
            if _matches_purchase_blocker(uid, item_name, blocked_purchases):
                receipts.append({
                    "player": uid,
                    "character_name": char_name,
                    "kind": kind,
                    "item": item_name,
                    "quantity": qty,
                    "status": "rejected",
                    "code": "PURCHASE_REQUIRES_CONFIRMATION",
                    "reason": reason,
                })
                continue
            inv = sheet.get("inventory")
            if not isinstance(inv, list):
                inv = []
                sheet["inventory"] = inv
            found = _find_inventory_entry(inv, item_name)
            if found is not None:
                _, entry = found
                new_qty = _item_qty(entry) + qty
                entry["qty"] = new_qty
                final_name = str(entry.get("name") or item_name)
            else:
                new_qty = qty
                final_name = item_name
                inv.append({"name": item_name, "qty": qty})
            receipts.append({
                "player": uid,
                "character_name": char_name,
                "kind": kind,
                "item": final_name,
                "quantity": qty,
                "status": "applied",
                "remaining": new_qty,
                "reason": reason,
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

    return receipts


def format_state_mutations_block(instance: Any) -> str:
    """Format server-settled state mutation receipts for the GM narration prompt."""
    receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    if not isinstance(receipts, list) or not receipts:
        return ""

    lines = [
        "[SERVER-SETTLED STATE MUTATIONS (AUTHORITATIVE)]",
        "The server has already validated and applied or rejected the following character state changes for this round.",
        "Honor every line faithfully. Do NOT emit duplicate USE:/LOOT:/HP: protocol tags for items or resources already marked APPLIED below.",
    ]
    for r in receipts:
        if not isinstance(r, Mapping):
            continue
        actor = str(r.get("character_name") or r.get("player") or "")
        kind = str(r.get("kind") or "")
        status = str(r.get("status") or "")
        if status == "applied":
            if kind == "inventory_consume":
                lines.append(
                    f"- APPLIED: {actor} consumed {r.get('quantity', 1)}x {r.get('item')} (remaining: {r.get('remaining', 0)})."
                )
            elif kind == "inventory_add":
                lines.append(
                    f"- APPLIED: {actor} gained {r.get('quantity', 1)}x {r.get('item')} (now holds: {r.get('remaining', 1)})."
                )
            elif kind == "resource_delta":
                lines.append(
                    f"- APPLIED: {actor} {r.get('resource')} changed {r.get('before')} -> {r.get('after')}."
                )
        elif status == "rejected":
            code = str(r.get("code") or "REJECTED")
            subject = str(r.get("item") or r.get("resource") or "")
            extra = f" (available: {r.get('available')})" if "available" in r else ""
            lines.append(
                f"- REJECTED [{code}]: {actor} cannot apply {kind} on {subject}{extra}; narrate that the character lacks the required item/resource."
            )
    return "\n".join(lines) if len(lines) > 3 else ""


__all__ = [
    "MAX_MUTATION_QTY",
    "MAX_RESOURCE_DELTA",
    "MAX_STATE_MUTATIONS",
    "MUTATION_KINDS",
    "apply_planned_state_mutations",
    "format_state_mutations_block",
]

"""Item identity projection for the LLM state view.

Every player gets a bounded ``item_handles`` index (stable instance id, name,
qty, worn slot) that never depends on the token budget.  Ruleset-authoritative
characters hand item identity only through that index; full rows are injected
as ``item_details`` solely for items the current turn names or that a receipt
involved. Legacy rows are numbered on a detached sheet using the same
sequence and order that settlement uses.
"""

from __future__ import annotations

import logging
from copy import deepcopy
from typing import Any

from src.engine import module_hooks

logger = logging.getLogger("trpg")

ITEM_HANDLE_LIMIT = 80
_ITEM_DETAIL_LIMIT = 3


def _inv_qty(row: dict[str, Any]) -> int:
    raw = row.get("qty", 1)
    if isinstance(raw, bool):
        return 1
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 1


def _item_handle_entry(row: Any, bucket: str) -> dict[str, Any] | None:
    if isinstance(row, dict):
        name = str(row.get("name") or "").strip()
        if not name:
            return None
        entry: dict[str, Any] = {}
        instance_id = str(row.get("instance_id") or "")
        if instance_id:
            entry["instance_id"] = instance_id
        entry["name"] = name
        entry["qty"] = _inv_qty(row)
        if row.get("broken") is True:
            entry["broken"] = True
        if bucket == "equipment":
            slot = str(row.get("slot") or "")
            if slot:
                entry["slot"] = slot
        return entry
    text = str(row or "").strip()
    if not text:
        return None
    return {"name": text, "qty": 1}


def _item_receipt_ids(instance: Any) -> set[str]:
    try:
        receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    except Exception:
        return set()
    ids: set[str] = set()
    if isinstance(receipts, list):
        for receipt in receipts:
            if isinstance(receipt, dict):
                instance_id = str(receipt.get("item_instance_id") or "").strip()
                if instance_id:
                    ids.add(instance_id)
    return ids


def _related_item_details(
    sheet: dict[str, Any], needle: str, receipt_ids: set[str],
) -> list[dict[str, Any]]:
    """Full rows only for the items this turn is about (never the whole pack).

    Related means named in the player message, referenced by a receipt, or
    currently broken: a broken item's description carries its repair path for
    the GM, so it stays visible in details until repaired.
    """

    picked: list[dict[str, Any]] = []
    seen: set[str] = set()
    for bucket in ("equipment", "inventory"):
        rows = sheet.get(bucket)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            instance_id = str(row.get("instance_id") or "")
            key = instance_id or f"{bucket}:{id(row)}"
            if key in seen:
                continue
            name = str(row.get("name") or "").strip()
            named = bool(needle and name and name.casefold() in needle)
            broken = row.get("broken") is True
            if not (named or broken or (instance_id and instance_id in receipt_ids)):
                continue
            seen.add(key)
            picked.append(dict(row))
            if len(picked) >= _ITEM_DETAIL_LIMIT:
                return picked
    return picked


def prepare_item_views(instance: Any, state: dict, player_message: str) -> None:
    """Expose item identities cheaply and keep item detail demand-driven."""

    players_state = state.get("players") if isinstance(state, dict) else None
    if not isinstance(players_state, dict) or not players_state:
        return
    live_players = getattr(instance, "players", None)
    live_sheets: dict[str, dict[str, Any]] = {}
    if isinstance(live_players, dict):
        for uid, pdata in live_players.items():
            if isinstance(pdata, dict) and isinstance(pdata.get("character_sheet"), dict):
                live_sheets[str(uid)] = pdata["character_sheet"]
    from src.commands.item_instances import ITEM_INSTANCE_SEQUENCE, ItemIdentityError, ensure_item_instance_ids

    receipt_ids = _item_receipt_ids(instance)
    needle = str(player_message or "").casefold()
    for uid, pdata in players_state.items():
        if not isinstance(pdata, dict) or not isinstance(pdata.get("character_sheet"), dict):
            continue
        sheet = pdata["character_sheet"]
        live_sheet = live_sheets.get(str(uid), {})
        items = {key: deepcopy(sheet[key]) for key in ("inventory", "equipment") if key in sheet}
        items[ITEM_INSTANCE_SEQUENCE] = live_sheet.get(ITEM_INSTANCE_SEQUENCE, 0)
        try:
            ensure_item_instance_ids(items)
        except ItemIdentityError:
            logger.warning("Invalid item identity in the prompt projection", exc_info=True)
        items.pop(ITEM_INSTANCE_SEQUENCE, None)
        sheet.update(items)
        authoritative = isinstance(live_sheet.get("ruleset_character"), dict) or isinstance(
            sheet.get("ruleset_character"), dict,
        )
        handles: list[dict[str, Any]] = []
        for bucket in ("equipment", "inventory"):
            rows = sheet.get(bucket)
            if not isinstance(rows, list):
                continue
            ordered = rows if bucket == "equipment" else list(reversed(rows))
            for row in ordered:
                entry = _item_handle_entry(row, bucket)
                if entry is not None:
                    handles.append(entry)
        total = len(handles)
        shown = handles[:ITEM_HANDLE_LIMIT]
        pdata["item_handles"] = shown
        if total > len(shown):
            pdata["item_handles_note"] = (
                f"共 {total} 件，列出 {len(shown)} 件，另有 {total - len(shown)} 件未列出"
            )
        if authoritative:
            details = _related_item_details(sheet, needle, receipt_ids)
            if details:
                pdata["item_details"] = details
            sheet.pop("inventory", None)
            sheet.pop("equipment", None)


__all__ = ["ITEM_HANDLE_LIMIT", "prepare_item_views"]

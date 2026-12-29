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

from collections.abc import Mapping, Sequence, Set as AbstractSet
from functools import lru_cache
import json
from pathlib import Path
import re
from typing import Any

from src.engine import check_verdict, module_hooks
from src.engine.character_utils import apply_bounded_stat_delta, apply_hp_delta, get_resource
from src.engine.difficulty import EASY as EASY_DIFFICULTY, HARD as HARD_DIFFICULTY
from src.engine.module_state import read_module_state
from src.engine.modules import checks, game_config, progression_state

MAX_STATE_MUTATIONS = 8
MAX_MUTATION_QTY = 20
MAX_RESOURCE_DELTA = 200
PLAYER_MUTATION_KINDS = (
    "inventory_consume", "inventory_add", "inventory_damage",
    "inventory_repair", "resource_delta",
)
WORLD_MUTATION_KINDS = ("scene_change", "quest_update", "npc_upsert", "memory_note")
MUTATION_KINDS = (*PLAYER_MUTATION_KINDS, *WORLD_MUTATION_KINDS)
_VALID_QUEST_STATUSES = frozenset({"active", "completed", "failed"})
_VALID_NPC_RELATIONS = frozenset({"friendly", "neutral", "hostile", "boss"})

_TOP_LEVEL_RESOURCES = {
    "mp": ("mp", "max_mp"),
    "mana": ("mana", "max_mana"),
    "san": ("san", "max_san"),
    "sanity": ("sanity", "max_sanity"),
    "luck": ("luck", "max_luck"),
}
_RECOVERY_CONTROLLED_KEYS = frozenset({"sanity", "luck"})


def allowed_narrative_player_uids(
    instance: Any,
    *,
    actions: Sequence[Mapping[str, Any]] | None = None,
) -> set[str] | None:
    """Return the server-owned player authority boundary for one narrative round.

    Single-player runs return ``None`` (unrestricted). Multiplayer runs allow
    only players who submitted an action in the target round, plus alive
    participants while combat is active.
    """
    players = getattr(instance, "players", None)
    if not isinstance(players, Mapping) or len(players) <= 1:
        return None
    action_list = (
        actions
        if actions is not None
        else (getattr(instance, "action_queue", None) or ())
    )
    allowed = {
        str(action.get("user_id"))
        for action in action_list
        if isinstance(action, Mapping) and action.get("user_id") in players
    }
    combat_view = module_hooks.combat_view(instance)
    combat_state = combat_view.get("combat_state") if isinstance(combat_view, Mapping) else "none"
    if str(combat_state or "none") != "none":
        alive = getattr(instance, "alive_players", None) or ()
        allowed |= {str(uid) for uid in alive if uid in players}
    return allowed


def failed_check_player_uids(
    instance: Any,
    *,
    check_results: Sequence[Mapping[str, Any]] | None = None,
) -> set[str]:
    """Return player UIDs with at least one failed server check for the round."""
    source: Sequence[Any]
    if check_results is not None:
        source = check_results
    elif isinstance(getattr(instance, "modules", None), dict):
        source = read_module_state(instance, checks.MODULE_NAME).get("last_checks") or ()
    else:
        source = ()
    return {
        str(check.get("actor_uid") or "")
        for check in source
        if isinstance(check, Mapping)
        and check_verdict.is_failure(check_verdict.code_of(check))
    }


def _safe_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def has_rejected_unresolved_damage(
    instance: Any,
    *,
    allowed_player_uids: AbstractSet[str] | None = None,
    check_results: Sequence[Mapping[str, Any]] | None = None,
) -> bool:
    """Return True when planner rejected HP damage for a player still lacking a failed check."""
    receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    if not isinstance(receipts, list):
        return False
    failed_uids = failed_check_player_uids(instance, check_results=check_results)
    for receipt in receipts:
        if not isinstance(receipt, Mapping):
            continue
        if (
            receipt.get("status") != "rejected"
            or receipt.get("code") != "DAMAGE_REQUIRES_FAILED_CHECK"
        ):
            continue
        uid = str(receipt.get("player") or "").strip()
        if allowed_player_uids is not None and uid not in allowed_player_uids:
            continue
        if uid not in failed_uids:
            return True
    return False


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


def parse_item_qty(entry: Mapping[str, Any]) -> int:
    """Parse an inventory row's quantity consistently across engine/commands.

    Missing or ``None`` qty defaults to ``1`` (legacy single-item rows).
    Booleans, non-numeric strings, and non-positive numbers return ``0``.
    """
    raw = entry.get("qty", 1)
    if raw is None:
        return 1
    if isinstance(raw, bool):
        return 0
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 0


_item_qty = parse_item_qty


@lru_cache(maxsize=1)
def _consumable_hp_regexes() -> tuple[re.Pattern[str], tuple[re.Pattern[str], ...]]:
    data_path = Path(__file__).with_name("item_effect_patterns.json")
    spec = json.loads(data_path.read_text(encoding="utf-8"))
    neg_terms = [re.escape(term) for term in spec.get("damage_or_negation", []) if term]
    neg_words = [re.escape(word) for word in spec.get("damage_or_negation_words", []) if word]
    neg_parts = [
        *neg_terms,
        r"-\s*\d+\s*hp",
        r"hp\s*-\s*\d+",
    ]
    if neg_words:
        neg_parts.append(r"\b(?:" + "|".join(neg_words) + r")\b")
    neg_re = re.compile("|".join(neg_parts), re.IGNORECASE)

    prefix_verbs = "|".join(re.escape(v) for v in spec.get("heal_prefix_verbs", []) if v)
    suffix_verbs = "|".join(re.escape(v) for v in spec.get("heal_suffix_verbs", []) if v)
    unit_markers = "|".join(re.escape(u) for u in spec.get("unit_markers", []) if u)
    unit_opt = f"(?:(?:{unit_markers})\\s*)?" if unit_markers else ""

    heal_patterns: list[re.Pattern[str]] = [
        re.compile(rf"\+\s*(\d+)\s*{unit_opt}hp\b", re.IGNORECASE),
        re.compile(r"\bhp\s*\+\s*(\d+)\b", re.IGNORECASE),
    ]
    if prefix_verbs:
        heal_patterns.append(
            re.compile(
                rf"(?:{prefix_verbs})[^\d\n,;.!?:]{{0,12}}?(\d+)\s*{unit_opt}hp\b",
                re.IGNORECASE,
            )
        )
    if suffix_verbs:
        heal_patterns.append(
            re.compile(rf"\bhp\s*(\d+)\s*(?:{suffix_verbs})\b", re.IGNORECASE)
        )
        heal_patterns.append(
            re.compile(rf"(\d+)\s*{unit_opt}hp\s*(?:{suffix_verbs})\b", re.IGNORECASE)
        )
    return neg_re, tuple(heal_patterns)


def parse_consumable_hp_recovery(effect: str) -> int:
    """Return positive HP recovery declared by a consumable item's effect text.

    Fails closed (returns ``0``) for damage/cost/negation wording or ambiguous
    strings so poisons, curses, or MP-only items can never heal HP.
    """
    text = str(effect or "").strip()
    if not text or "hp" not in text.lower():
        return 0
    neg_re, heal_patterns = _consumable_hp_regexes()
    if neg_re.search(text):
        return 0
    for pattern in heal_patterns:
        match = pattern.search(text)
        if match:
            value = _safe_int(match.group(1), 0)
            if value > 0:
                return value
    return 0


def _positive_inventory_entries(
    inventory: list[Any], item_name: str,
) -> tuple[bool, list[tuple[int, dict[str, Any]]]]:
    """Return ``(any_name_match, [(idx, entry), ...])`` for positive-qty rows."""
    needle = item_name.strip().casefold()
    if not needle:
        return False, []
    any_match = False
    matches: list[tuple[int, dict[str, Any]]] = []
    for idx, entry in enumerate(inventory):
        if isinstance(entry, dict):
            name = str(entry.get("name") or "").strip().casefold()
            if name == needle:
                any_match = True
                if parse_item_qty(entry) > 0:
                    matches.append((idx, entry))
        elif isinstance(entry, str) and entry.strip().casefold() == needle:
            normalized = {"name": entry.strip(), "qty": 1}
            inventory[idx] = normalized
            any_match = True
            matches.append((idx, normalized))
    return any_match, matches


def _apply_consumable_hp_effect(sheet: dict[str, Any], effect: str, count: int) -> int:
    """Apply deterministic HP recovery encoded on a consumed item's effect string."""
    if count <= 0 or sheet.get("ruleset_character"):
        return 0
    heal_each = parse_consumable_hp_recovery(effect)
    if heal_each <= 0:
        return 0
    before = _safe_int(sheet.get("hp"), 0)
    after = apply_hp_delta(sheet, heal_each * count, bounded=False)
    return max(0, after - before)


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


def _canonical_resource_key(
    sheet: Mapping[str, Any],
    resource: str,
    managed_recovery_resources: AbstractSet[str],
    *,
    recovery_policy_active: bool = False,
) -> str:
    key = resource.strip().lower()
    if key != "san":
        return key
    # Under an active recovery policy that manages "sanity", always route the
    # legacy "san" alias to canonical "sanity" even if an older sheet still
    # carries a top-level "san" field.
    if recovery_policy_active and "sanity" in managed_recovery_resources:
        return "sanity"
    resources = sheet.get("resources")
    has_san = "san" in sheet or (
        isinstance(resources, Mapping)
        and any(str(k).lower() == "san" for k in resources)
    )
    if has_san:
        return key
    has_sanity = (
        "sanity" in sheet
        or (
            isinstance(resources, Mapping)
            and any(str(k).lower() == "sanity" for k in resources)
        )
        or "sanity" in managed_recovery_resources
    )
    return "sanity" if has_sanity else key


def _apply_resource_delta(
    sheet: dict[str, Any],
    resource: str,
    delta: int,
    *,
    uid: str = "",
    failed_check_uids: AbstractSet[str] | None = None,
    recovery_policy_active: bool = False,
    managed_recovery_resources: AbstractSet[str] = frozenset(),
) -> dict[str, Any]:
    if sheet.get("ruleset_character"):
        return {"status": "rejected", "code": "AUTHORITATIVE_SHEET_PROTECTED"}

    key = _canonical_resource_key(
        sheet,
        resource,
        managed_recovery_resources,
        recovery_policy_active=recovery_policy_active,
    )
    if key == "hp":
        if delta < 0 and failed_check_uids is not None and uid not in failed_check_uids:
            return {"status": "rejected", "resource": "hp", "code": "DAMAGE_REQUIRES_FAILED_CHECK"}
        before = _safe_int(sheet.get("hp"), 0)
        after = apply_hp_delta(sheet, delta, bounded=True)
        return {"status": "applied", "resource": "hp", "before": before, "after": after, "delta": after - before}

    if recovery_policy_active and key in _RECOVERY_CONTROLLED_KEYS:
        pool = get_resource(sheet, key)
        if key not in managed_recovery_resources or (key not in sheet and pool is None):
            return {"status": "rejected", "resource": key, "code": "RESOURCE_RECOVERY_UNMANAGED"}
        if delta > 0:
            return {"status": "rejected", "resource": key, "code": "RECOVERY_REQUIRES_AUTHORIZATION"}
        raw_top = sheet.get(key)
        if raw_top is not None and not isinstance(raw_top, bool):
            before = _safe_int(raw_top, _safe_int((pool or {}).get("current"), 0))
            if not isinstance(raw_top, int):
                sheet[key] = before
        else:
            before = _safe_int((pool or {}).get("current"), 0)
            if isinstance(raw_top, bool):
                sheet[key] = before
        pool_max = pool.get("max") if isinstance(pool, Mapping) else None
        default_max = (
            _safe_int(pool_max, 99)
            if isinstance(pool_max, (int, float)) and not isinstance(pool_max, bool)
            else 99
        )
        after = apply_bounded_stat_delta(
            sheet,
            key,
            delta,
            default_current=before,
            max_key=f"max_{key}",
            default_max=default_max,
        )
        return {"status": "applied", "resource": key, "before": before, "after": after, "delta": after - before}

    resources = sheet.get("resources")
    top_key = next((k for k in sheet if str(k).lower() == key), None)
    if isinstance(resources, dict):
        matched_key = next((k for k in resources if str(k).lower() == key), None)
        if matched_key is not None and isinstance(resources[matched_key], dict):
            pool = resources[matched_key]
            # Match PlayerStateApplier authority: prefer top-level numeric value
            # when present so a stale resources projection cannot overwrite it.
            if top_key is not None and isinstance(sheet.get(top_key), (int, float)) and not isinstance(sheet.get(top_key), bool):
                before = _safe_int(sheet.get(top_key), 0)
            else:
                before = _safe_int(pool.get("current"), 0)
            min_val = _safe_int(pool.get("min"), 0)
            max_raw = pool.get("max")
            max_val = _safe_int(max_raw) if isinstance(max_raw, (int, float)) and not isinstance(max_raw, bool) else None
            after = before + delta
            if after < min_val:
                after = min_val
            if max_val is not None and after > max_val:
                after = max_val
            pool["current"] = after
            if top_key is not None:
                sheet[top_key] = after
            return {"status": "applied", "resource": matched_key, "before": before, "after": after, "delta": after - before}

    if key in _TOP_LEVEL_RESOURCES:
        cur_k, max_k = _TOP_LEVEL_RESOURCES[key]
        resolved_top = top_key if top_key is not None else (cur_k if cur_k in sheet else None)
        if resolved_top is not None:
            before = _safe_int(sheet.get(resolved_top), 0)
            max_raw = sheet.get(max_k)
            max_val = _safe_int(max_raw) if isinstance(max_raw, (int, float)) and not isinstance(max_raw, bool) else None
            after = max(0, before + delta)
            if max_val is not None and after > max_val:
                after = max_val
            sheet[resolved_top] = after
            if isinstance(resources, dict):
                res_key = next((k for k in resources if str(k).lower() == key), None)
                if res_key is not None and isinstance(resources.get(res_key), dict):
                    resources[res_key]["current"] = after
            return {"status": "applied", "resource": cur_k, "before": before, "after": after, "delta": after - before}

    return {"status": "rejected", "code": "RESOURCE_UNKNOWN"}


def planned_item_consume_budget(instance: Any) -> dict[tuple[str, str], dict[str, Any]]:
    """Return mutable per-(uid, item) counts already consumed by the planner this round."""
    receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    budget: dict[tuple[str, str], dict[str, Any]] = {}
    if not isinstance(receipts, list):
        return budget
    for receipt in receipts:
        if not isinstance(receipt, Mapping):
            continue
        if receipt.get("kind") != "inventory_consume" or receipt.get("status") != "applied":
            continue
        uid = str(receipt.get("player") or "").strip()
        item = str(receipt.get("item") or "").strip().casefold()
        qty = _safe_int(receipt.get("quantity"), 0)
        if not uid or not item or qty <= 0:
            continue
        slot = budget.setdefault((uid, item), {"remaining": 0, "healed_hp": 0})
        slot["remaining"] += qty
        slot["healed_hp"] += max(0, _safe_int(receipt.get("healed_hp"), 0))
    return budget


def planned_hp_credit(instance: Any, uid: str, hp: int) -> int:
    """Only reconcile contiguous positive HP writes ending at this exact balance."""
    receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    credit = 0
    for row in reversed(receipts):
        if not isinstance(row, Mapping) or row.get("player") != uid or row.get("status") != "applied":
            continue
        if row.get("kind") != "resource_delta" or row.get("resource") != "hp":
            continue
        delta = _safe_int(row.get("delta"), 0)
        if delta <= 0 or row.get("after") != hp - credit:
            break
        credit += delta
    return min(credit, max(hp, 0))


def planned_item_heal_budget(instance: Any) -> dict[str, int]:
    """Return mutable per-uid HP already restored by planner inventory_consume this round."""
    receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    budget: dict[str, int] = {}
    if not isinstance(receipts, list):
        return budget
    for receipt in receipts:
        if not isinstance(receipt, Mapping):
            continue
        if receipt.get("kind") != "inventory_consume" or receipt.get("status") != "applied":
            continue
        uid = str(receipt.get("player") or "").strip()
        healed = max(0, _safe_int(receipt.get("healed_hp"), 0))
        if uid and healed > 0:
            budget[uid] = budget.get(uid, 0) + healed
    return budget


def applied_healing_consume_uids(instance: Any) -> set[str]:
    """Return player UIDs that received positive HP healing from planner inventory_consume."""
    return set(planned_item_heal_budget(instance))


def remove_bare_inventory_qty(sheet: dict[str, Any], item_name: str, qty: int) -> int:
    """Remove up to ``qty`` units from matching inventory rows (for bucket promotion)."""
    inv = sheet.get("inventory")
    if not isinstance(inv, list) or qty <= 0:
        return 0
    _, positive_rows = _positive_inventory_entries(inv, item_name)
    need = qty
    removed = 0
    remove_indexes: list[int] = []
    for idx, entry in positive_rows:
        if need <= 0:
            break
        row_qty = parse_item_qty(entry)
        take = min(row_qty, need)
        left = row_qty - take
        if left <= 0:
            remove_indexes.append(idx)
        else:
            entry["qty"] = left
        need -= take
        removed += take
    for idx in reversed(remove_indexes):
        inv.pop(idx)
    return removed


def planned_item_add_budget(instance: Any) -> dict[tuple[str, str], int]:
    """Return mutable per-(uid, item) counts already added by the planner this round."""
    receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    budget: dict[tuple[str, str], int] = {}
    if not isinstance(receipts, list):
        return budget
    for receipt in receipts:
        if not isinstance(receipt, Mapping):
            continue
        if receipt.get("kind") != "inventory_add" or receipt.get("status") != "applied":
            continue
        uid = str(receipt.get("player") or "").strip()
        item = str(receipt.get("item") or "").strip().casefold()
        qty = _safe_int(receipt.get("quantity"), 0)
        if not uid or not item or qty <= 0:
            continue
        budget[(uid, item)] = budget.get((uid, item), 0) + qty
    return budget


def rejected_item_consume_uids(instance: Any) -> set[str]:
    """Return player UIDs whose planner inventory_consume failed for lack of stock."""
    receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    if not isinstance(receipts, list):
        return set()
    return {
        str(receipt.get("player") or "").strip()
        for receipt in receipts
        if isinstance(receipt, Mapping)
        and receipt.get("kind") == "inventory_consume"
        and receipt.get("status") == "rejected"
        and receipt.get("code") in {"ITEM_NOT_OWNED", "ITEM_INSUFFICIENT"}
        and str(receipt.get("player") or "").strip()
    }


def applied_item_consume_uids(instance: Any) -> set[str]:
    """Return player UIDs that had at least one applied planner inventory_consume."""
    receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    if not isinstance(receipts, list):
        return set()
    return {
        str(receipt.get("player") or "").strip()
        for receipt in receipts
        if isinstance(receipt, Mapping)
        and receipt.get("kind") == "inventory_consume"
        and receipt.get("status") == "applied"
        and str(receipt.get("player") or "").strip()
    }


def applied_player_mutation_uids(instance: Any) -> set[str]:
    """Return player UIDs touched by any applied planner mutation this round."""
    receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    if not isinstance(receipts, list):
        return set()
    return {
        str(receipt.get("player") or "").strip()
        for receipt in receipts
        if isinstance(receipt, Mapping)
        and receipt.get("status") == "applied"
        and receipt.get("kind") in PLAYER_MUTATION_KINDS
        and str(receipt.get("player") or "").strip()
    }


def collect_planned_memory_notes(instance: Any) -> list[str]:
    """Return deduplicated memory_note entries settled in the planner phase for this round."""
    receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    if not isinstance(receipts, list):
        return []
    notes: list[str] = []
    seen: set[str] = set()
    for r in receipts:
        if not isinstance(r, Mapping):
            continue
        if r.get("kind") == "memory_note" and r.get("status") == "applied":
            content = str(r.get("memory_content") or "").strip()
            if content and content not in seen:
                seen.add(content)
                notes.append(content)
    return notes


def _handle_suffix(r: Mapping[str, Any]) -> str:
    instance_id = str(r.get("item_instance_id") or "")
    if not instance_id:
        return ""
    slot = str(r.get("slot") or "")
    return f" [{instance_id}, {slot}]" if slot else f" [{instance_id}]"


def _candidate_text(candidates: Any) -> str:
    if not isinstance(candidates, list):
        return ""
    parts: list[str] = []
    for entry in candidates[:10]:
        if not isinstance(entry, Mapping):
            continue
        name = str(entry.get("name") or "")
        instance_id = str(entry.get("item_instance_id") or "")
        slot = str(entry.get("slot") or "")
        label = f"{instance_id} {name}" if instance_id else name
        if slot:
            label += f"@{slot}"
        parts.append(f"{label}({entry.get('qty', 1)})")
    return "; candidates: " + ", ".join(parts) if parts else ""


def format_state_mutations_block(instance: Any) -> str:
    """Format server-settled state mutation receipts for the GM narration prompt."""
    receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    if not isinstance(receipts, list) or not receipts:
        return ""

    lines = [
        "[SERVER-SETTLED STATE MUTATIONS (AUTHORITATIVE)]",
        "The server has already validated and applied or rejected the following state changes for this round.",
        "Honor every line faithfully. Do NOT emit duplicate USE:/LOOT:/HP:/SCENE:/QUEST:/NPC:/MEMORY: protocol tags for items or world updates already marked APPLIED below.",
    ]
    for r in receipts:
        if not isinstance(r, Mapping):
            continue
        actor = str(r.get("character_name") or r.get("player") or "")
        kind = str(r.get("kind") or "")
        status = str(r.get("status") or "")
        if status == "applied":
            if kind == "inventory_consume":
                healed = max(0, _safe_int(r.get("healed_hp"), 0))
                heal_note = (
                    f"; already restored +{healed} HP (do NOT emit duplicate HP:+ tags)"
                    if healed > 0
                    else ""
                )
                lines.append(
                    f"- APPLIED: {actor} consumed {r.get('quantity', 1)}x {r.get('item')}{_handle_suffix(r)} (remaining: {r.get('remaining', 0)}{heal_note})."
                )
            elif kind == "inventory_add":
                broken = " [broken]" if r.get("broken") is True else ""
                lines.append(
                    f"- APPLIED: {actor} gained {r.get('quantity', 1)}x {r.get('item')}{_handle_suffix(r)}{broken} (now holds: {r.get('remaining', 1)})."
                )
            elif kind == "inventory_damage":
                note = str(r.get("reason") or "")
                detail = f" ({note})" if note else ""
                lines.append(
                    f"- APPLIED: {actor} broke {r.get('item')}{_handle_suffix(r)}{detail}; it cannot be equipped until repaired."
                )
            elif kind == "inventory_repair":
                lines.append(
                    f"- APPLIED: {actor} repaired {r.get('item')}{_handle_suffix(r)}; it can be equipped again."
                )
            elif kind == "resource_delta":
                lines.append(
                    f"- APPLIED: {actor} {r.get('resource')} changed {r.get('before')} -> {r.get('after')}."
                )
            elif kind == "scene_change":
                lines.append(f"- APPLIED: Current scene changed to '{r.get('scene')}'.")
            elif kind == "quest_update":
                lines.append(
                    f"- APPLIED: Quest '{r.get('quest_name')}' updated to status={r.get('quest_status')}."
                )
            elif kind == "npc_upsert":
                lines.append(
                    f"- APPLIED: NPC '{r.get('npc_name')}' registered/updated (relation={r.get('npc_relation')})."
                )
            elif kind == "memory_note":
                lines.append(f"- APPLIED: Long-term memory queued: '{r.get('memory_content')}'.")
        elif status == "rejected":
            code = str(r.get("code") or "REJECTED")
            subject = str(r.get("item") or r.get("resource") or r.get("npc_name") or "")
            extra = f" (available: {r.get('available')})" if "available" in r else ""
            lines.append(
                f"- REJECTED [{code}]: {actor or 'world'} cannot apply {kind} on {subject}{extra}{_candidate_text(r.get('candidates'))}; honor this refusal faithfully in narration."
            )
    return "\n".join(lines) if len(lines) > 3 else ""


__all__ = [
    "MAX_MUTATION_QTY",
    "MAX_RESOURCE_DELTA",
    "MAX_STATE_MUTATIONS",
    "MUTATION_KINDS",
    "PLAYER_MUTATION_KINDS",
    "WORLD_MUTATION_KINDS",
    "allowed_narrative_player_uids",
    "applied_healing_consume_uids",
    "applied_item_consume_uids",
    "applied_player_mutation_uids",
    "collect_planned_memory_notes",
    "failed_check_player_uids",
    "format_state_mutations_block",
    "has_rejected_unresolved_damage",
    "parse_consumable_hp_recovery",
    "parse_item_qty",
    "planned_hp_credit",
    "planned_item_add_budget",
    "planned_item_consume_budget",
    "planned_item_heal_budget",
    "rejected_item_consume_uids",
    "remove_bare_inventory_qty",
]

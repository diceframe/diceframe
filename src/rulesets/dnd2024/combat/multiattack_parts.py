"""Resolution helpers for Multiattack parts (S0-MM14 C2).

The declaration shapes (``repeat`` / ``combo`` / ``choice`` / ``pool``) expand
in one place so validation, projection and settlement agree on what each branch
means.  A part may name an attack, one of the creature's own ``save_action``s
(including area actions), or a fixed cast from a spellcasting action
(``action_id`` + ``spell_id`` + optional ``slot_level``).

The replacement part may carry its own targets and cast geometry through the
intent's scope keys (``target_ids`` / ``unaffected_ids`` / ...); ``target_id``
stays the attack target.  Those keys live on one leaf so no reader has to guess
which of the two "who does this hit" spellings applies.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from .primitives import (
    CombatIntentError,
    action_usage_available,
    resolve_attack_ref,
)
from .spellcasting_intent import SPELLCASTING_CAST_PAYLOAD_KEYS, spellcasting_entry

#: Intent keys that carry a replacement part's own targets and cast geometry.
MULTIATTACK_PART_SCOPE_KEYS = SPELLCASTING_CAST_PAYLOAD_KEYS


def multiattack_scope(payload: Mapping[str, Any]) -> dict[str, Any]:
    """The replacement-scope subset present on a Multiattack intent."""

    return {
        key: payload[key]
        for key in MULTIATTACK_PART_SCOPE_KEYS
        if key in payload
    }


def _scope_targets(
    scope: Mapping[str, Any], label: str,
) -> list[str] | None:
    raw = scope.get("target_ids")
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise CombatIntentError(f"multiattack {label} must be a list of actor ids")
    return [str(item) for item in raw]


def multiattack_action_targets(
    scope: Mapping[str, Any], default: str,
) -> list[str]:
    """Targets of a save-action part (falls back to the attack target)."""

    listed = _scope_targets(scope, "target_ids")
    if listed is not None:
        return listed
    return [default] if default else []


def multiattack_cast_targets(
    scope: Mapping[str, Any], default: str, entry: Mapping[str, Any],
) -> list[str]:
    """Targets of a cast part; a self-scoped or placed-area spell needs none."""

    listed = _scope_targets(scope, "target_ids")
    if listed is not None:
        return listed
    if multiattack_cast_placed(scope, entry):
        # 自施法或区域落点/朝向法术由自身几何选目标，不回落默认攻击目标。
        return []
    return [default] if default else []


def multiattack_cast_placed(
    scope: Mapping[str, Any], entry: Mapping[str, Any],
) -> bool:
    """Whether a cast part chooses its own placement instead of target ids.

    Such a part may legitimately carry no target ids: a self-scoped spell has
    only the caster, and a placed area is resolved from ``area_origin`` (with
    an optional direction / wall side) rather than from a list of creatures.
    """

    return (
        str(entry.get("target_scope") or "") == "self"
        or any(key in scope for key in ("area_origin", "direction_deg", "wall_side"))
    )


def multiattack_part_usage_keys(part: Mapping[str, Any]) -> tuple[str, ...]:
    """Usage-ledger keys one part spends (action id, plus per-spell key)."""

    action_id = str(part.get("action_id") or "")
    if not action_id:
        # GAP-104：攻击段也占使用账（Recharge / 每日限次的攻击档案）；
        # 原始声明里它用 ``attack_id`` 指攻击，展开后的载荷才用 ``id``。
        attack_id = str(part.get("attack_id") or "")
        return (attack_id,) if attack_id else ()
    spell_id = str(part.get("spell_id") or "")
    if spell_id:
        return (action_id, f"{action_id}:{spell_id}")
    return (action_id,)


def multiattack_usage_blocked(
    declaration: Mapping[str, Any], actor: Mapping[str, Any],
) -> bool:
    """Whether a spent action or attack leaves this Multiattack unusable.

    ``repeat`` / ``combo`` name fixed parts, so any spent part ends the whole
    action.  A ``pool`` only drops the spent attack from its pick list; it is
    unusable only when nothing is left or an ``at_least`` row still demands a
    spent attack.
    """

    parts: list[Mapping[str, Any]] = []
    repeat = declaration.get("repeat")
    if isinstance(repeat, Mapping):
        parts.append(repeat)
    combo = declaration.get("combo")
    if isinstance(combo, list):
        parts.extend(part for part in combo if isinstance(part, Mapping))
    if any(
        not action_usage_available(actor, key)
        for part in parts
        for key in multiattack_part_usage_keys(part)
    ):
        return True
    pool = declaration.get("pool")
    if not isinstance(pool, Mapping):
        return False
    usable = set(usable_pool_attack_ids(pool, actor))
    required = {
        str(row.get("attack_id") or "")
        for row in pool.get("at_least") or []
        if isinstance(row, Mapping)
    }
    return not usable or not required <= usable


def usable_pool_attack_ids(
    pool: Mapping[str, Any], actor: Mapping[str, Any],
) -> list[str]:
    """Pool attack ids whose usage ledger still allows them (GAP-104)."""

    return [
        str(attack_id) for attack_id in pool.get("attacks") or []
        if action_usage_available(actor, str(attack_id))
    ]


def _shared_damage_types(
    parts: object, spell_effects: Mapping[str, Mapping[str, Any]],
) -> list[str] | None:
    # All casts in this intent receive the same damage_type, so only options
    # accepted by every cast that requires it can be offered to the player.
    if not isinstance(parts, list):
        return None
    shared: list[str] | None = None
    for part in parts:
        if not isinstance(part, Mapping):
            continue
        effect = spell_effects.get(str(part.get("spell_id") or ""), {})
        choices = effect.get("damage_type_choice")
        if not choices:
            continue
        shared = list(choices) if shared is None else [kind for kind in shared if kind in choices]
    return shared


def multiattack_damage_type_rows(
    action: Mapping[str, Any], spell_effects: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Project required choices for a fixed combo or each selectable branch."""

    combo = action.get("combo")
    if isinstance(combo, list):
        choices = _shared_damage_types(combo, spell_effects)
        return {"damage_type_choice": choices} if choices is not None else {}
    branches = action.get("choice")
    if not isinstance(branches, list):
        return {}
    by_branch: dict[str, list[str]] = {}
    for branch in branches:
        if not isinstance(branch, Mapping) or not branch.get("label"):
            continue
        choices = _shared_damage_types(branch.get("parts"), spell_effects)
        if choices is not None:
            by_branch[str(branch["label"])] = choices
    return {"choice_damage_type_choices": by_branch} if by_branch else {}


def _cast_profile(
    declaration: Mapping[str, Any], part: Mapping[str, Any],
) -> dict[str, Any] | None:
    spell_id = str(part.get("spell_id") or "")
    listed = spellcasting_entry(declaration, spell_id)
    if listed is None:
        return None
    entry = dict(listed)
    if part.get("slot_level") is not None:
        entry["slot_level"] = int(part["slot_level"])
    return {"action": declaration, "entry": entry, "spell_id": spell_id}


def expand_multiattack_parts(
    actor: dict[str, Any], action: dict[str, Any], choice: Any,
    sequence: Any,
) -> list[tuple[str, dict[str, Any], int]]:
    """Expand a Multiattack action into ``(kind, payload, count)`` rows.

    Every reference is resolved **inside this creature's own lists** — a
    Multiattack that named another monster's attack would silently borrow its
    numbers.  ``kind`` is ``"attack"``, ``"action"`` (a save action) or
    ``"cast"`` (a fixed spell from a spellcasting action).
    """

    if sequence is not None and not isinstance(action.get("pool"), dict):
        # 只有池形状按顺序结算。别的形状带 sequence 说明客户端对形状理解
        # 错了，静默忽略会让它以为顺序生效了。
        raise CombatIntentError("only a pool multiattack takes a sequence")
    raw_parts: list[dict[str, Any]] = []
    repeat = action.get("repeat")
    if isinstance(repeat, dict):
        raw_parts = [repeat]
    elif isinstance(action.get("combo"), list):
        raw_parts = list(action["combo"])
    elif isinstance(action.get("pool"), dict):
        # S0-MM5：池由意图里的 `sequence` 决定顺序与次数。校验放在这里，
        # 因为校验与结算都从同一个展开点读它——两处各写一遍必然分叉。
        pool = action["pool"]
        allowed = [str(item) for item in pool.get("attacks") or []]
        if not isinstance(sequence, list) or not sequence:
            raise CombatIntentError("this multiattack needs a sequence of attacks")
        wanted = int(pool.get("count") or 0)
        if len(sequence) != wanted:
            raise CombatIntentError(
                f"this multiattack needs exactly {wanted} attacks in its sequence"
            )
        picked = [str(item) for item in sequence]
        for attack_id in picked:
            if attack_id not in allowed:
                raise CombatIntentError(
                    "this multiattack sequence names an attack outside the pool"
                )
        for row in pool.get("at_least") or []:
            need = int(row.get("count") or 0)
            if picked.count(str(row.get("attack_id"))) < need:
                raise CombatIntentError(
                    "this multiattack sequence does not meet the at_least rule"
                )
        for row in pool.get("at_most") or []:
            room = int(row.get("count") or 0)
            if picked.count(str(row.get("attack_id"))) > room:
                raise CombatIntentError(
                    "this multiattack sequence breaks the at_most rule"
                )
        # 相邻同名合并成 (attack, count)：下游只认识"打几次什么"。
        raw_parts = []
        for attack_id in picked:
            if raw_parts and raw_parts[-1]["attack_id"] == attack_id:
                raw_parts[-1]["count"] += 1
            else:
                raw_parts.append({"attack_id": attack_id, "count": 1})
    elif isinstance(action.get("choice"), list):
        wanted_label = str(choice or "")
        branch = next(
            (
                row for row in action["choice"]
                if isinstance(row, dict) and str(row.get("label") or "") == wanted_label
            ),
            None,
        )
        if branch is None:
            raise CombatIntentError("this multiattack has no such branch")
        raw_parts = list(branch.get("parts") or [])
    attacks = [item for item in actor.get("attacks") or [] if isinstance(item, dict)]
    declared = {
        str(row.get("id") or ""): row
        for row in actor.get("actions") or [] if isinstance(row, dict)
    }
    resolved: list[tuple[str, dict[str, Any], int]] = []
    for part in raw_parts:
        named_action = str(part.get("action_id") or "")
        if named_action and part.get("spell_id"):
            entry = declared.get(named_action)
            if entry is None or str(entry.get("kind") or "") != "spellcasting":
                raise CombatIntentError(
                    "multiattack names a spellcasting action this creature does "
                    f"not have: {named_action}"
                )
            profile = _cast_profile(entry, part)
            if profile is None:
                raise CombatIntentError(
                    "multiattack names a spell this spellcasting action does not "
                    f"list: {part.get('spell_id')}"
                )
            profile["action"] = deepcopy(entry)
            resolved.append(("cast", profile, 1))
            continue
        if named_action:
            entry = declared.get(named_action)
            if entry is None or str(entry.get("kind") or "") != "save_action":
                raise CombatIntentError(
                    "multiattack names a save action this creature does not have: "
                    f"{named_action}"
                )
            resolved.append(("action", deepcopy(entry), int(part.get("count") or 1)))
            continue
        attack = resolve_attack_ref(attacks, str(part.get("attack_id") or ""))
        if attack is None:
            raise CombatIntentError(
                "multiattack names an attack this creature does not have: "
                f"{part.get('attack_id')}"
            )
        resolved.append(("attack", deepcopy(attack), int(part.get("count") or 0)))
    return resolved

"""Shared context and snapshot helpers for D&D 2024 combat event reducers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from src.rulesets.events import EventBatchError

from .primitives import actor_kind, linked_grapple_condition_codes


@dataclass(frozen=True, slots=True)
class ReduceContext:
    """Explicit dependencies needed by combat event reducer handlers."""

    bundle: Any
    conditions_of: Callable[[dict[str, Any], dict[str, Any], str], dict[str, Any]]
    expire_conditions: Callable[[dict[str, Any], dict[str, Any], str, str], None]
    remove_concentration_conditions: Callable[[dict[str, Any], dict[str, Any], str], None]


EventHandler = Callable[[dict[str, Any], dict[str, Any], ReduceContext], None]


def companion_character(snapshot: dict[str, Any], companion_id: str) -> dict[str, Any]:
    """从 detached snapshot 读取 companion 的权威 canonical 角色。"""

    companions = (
        snapshot["ruleset_state"].setdefault("party", {}).setdefault("companions", {})
    )
    companion = companions.get(companion_id)
    if not isinstance(companion, dict) or not isinstance(
        companion.get("ruleset_character"), dict,
    ):
        raise EventBatchError("companion canonical character is missing")
    return companion["ruleset_character"]


def condition_registry(bundle: Any) -> dict[str, Any]:
    """The merged runtime condition registry, cached on the loaded bundle."""

    if bundle is None:
        return {}

    def build() -> dict[str, Any]:
        raw = bundle.get("combat_catalog", "srd_combat_core") or {}
        if not isinstance(raw, Mapping):
            return {}
        return {
            **dict(raw.get("conditions") or {}),
            **dict(raw.get("condition_effects") or {}),
        }

    derived = getattr(bundle, "derived", None)
    if callable(derived):
        return derived("dnd2024.reducer.conditions", build)
    return build()


def canonical_actor_character(
    snapshot: dict[str, Any], kind: str, raw_id: str,
) -> dict[str, Any]:
    """Read the canonical character dict for a player or companion actor."""

    if kind == "player":
        return snapshot["characters"][raw_id]
    return companion_character(snapshot, raw_id)


def conditions_for_actor(
    snapshot: dict[str, Any], combat: dict[str, Any], actor_id: str,
) -> dict[str, Any]:
    kind, raw_id = actor_kind(actor_id)
    if kind == "player":
        return snapshot["characters"][raw_id].setdefault("conditions", {})
    if kind == "companion":
        companions = snapshot["ruleset_state"].setdefault("party", {}).setdefault("companions", {})
        companion = companions[raw_id]["ruleset_character"]
        return companion.setdefault("conditions", {})
    if kind == "enemy":
        return combat["enemies"][raw_id].setdefault("conditions", {})
    if kind == "summon":
        summons = snapshot["ruleset_state"].setdefault("party", {}).setdefault("summons", {})
        return summons[raw_id].setdefault("conditions", {})
    raise EventBatchError("condition target actor is invalid")

def remove_concentration_conditions(
    snapshot: dict[str, Any], combat: dict[str, Any], owner: str,
) -> None:
    """Remove every condition a concentration instance applied for ``owner``.

    Shared by the ordinary ``concentration.ended`` reducer and by a
    concentrating enemy dying: death ends the spell just like a failed save,
    and both paths must clean the same conditions off every actor.
    """

    holders: list[dict[str, Any]] = []
    for character in (snapshot.get("characters") or {}).values():
        if not isinstance(character, dict):
            continue
        conditions = character.get("conditions")
        if isinstance(conditions, dict):
            holders.append(conditions)
    party = (snapshot.get("ruleset_state") or {}).get("party") or {}
    for companion in (party.get("companions") or {}).values():
        if not isinstance(companion, dict):
            continue
        character = companion.get("ruleset_character")
        if not isinstance(character, dict):
            continue
        conditions = character.get("conditions")
        if isinstance(conditions, dict):
            holders.append(conditions)
    for enemy in (combat.get("enemies") or {}).values():
        if not isinstance(enemy, dict):
            continue
        conditions = enemy.get("conditions")
        if isinstance(conditions, dict):
            holders.append(conditions)
    for conditions in holders:
        for condition_id in [
            key for key, value in conditions.items()
            if isinstance(value, dict)
            and value.get("concentration_owner") == owner
        ]:
            conditions.pop(condition_id, None)


def clear_enemy_concentration(
    snapshot: dict[str, Any], combat: dict[str, Any], actor_id: str, enemy_id: str,
) -> None:
    """End an enemy's concentration with the same state effects as the event.

    A dead caster stops concentrating: its zones go, its ``concentration_owner``
    conditions come off every affected actor, and the instance itself is
    cleared.  No ``concentration.ended`` event is emitted from inside the HP
    reducer; the death is the recorded fact and this is its state consequence.
    """

    zones = combat.get("zones") or {}
    for zone_id, zone in list(zones.items()):
        if str(zone.get("caster_id") or "") == actor_id and zone.get("concentration"):
            zones.pop(zone_id, None)
    enemy = (combat.get("enemies") or {}).get(enemy_id)
    if isinstance(enemy, dict):
        enemy["concentration"] = None
    remove_concentration_conditions(snapshot, combat, actor_id)


def release_grapples_of(
    snapshot: dict[str, Any],
    combat: dict[str, Any],
    grappler_id: str,
    conditions_of: Callable[[dict[str, Any], dict[str, Any], str], dict[str, Any]],
) -> None:
    """Drop every grapple held by an actor who just went down.

    Movable is "the grappler moves, and the creature comes along" -- with
    no grappler there is no rule, so the target loses ``grappled`` and the
    ledger entry with it.
    """

    ledger = combat.get("grapples") or {}
    for target_id, record in list(ledger.items()):
        if str((record or {}).get("by") or "") != grappler_id:
            continue
        ledger.pop(target_id, None)
        try:
            conditions = conditions_of(snapshot, combat, str(target_id))
        except (KeyError, EventBatchError):
            continue
        # 抓人者倒下后目标不再被擒抱：清掉所有 until_grapple_ends 依附条件，
        # 不能只按当前 anchor 的 source 匹配（换源后旧来源会对不上）。
        for code in linked_grapple_condition_codes(conditions, None):
            conditions.pop(code, None)
        conditions.pop("grappled", None)

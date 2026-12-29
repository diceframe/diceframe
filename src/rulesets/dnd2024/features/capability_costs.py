"""Cost vocabulary shared by capability and hit-trigger declarations.

``CapabilityCost`` answers three separate questions that cannot be derived
from one another: which action slot it occupies, what resources it spends,
and when it may be paid.  The hit-trigger contract (S0-HT1) reuses the same
grammar; its one addition is ``ChosenSpellSlotCost`` -- "expend one spell
slot of a level the player picks" -- which a capability never declares.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.rulesets.dnd2024.features.errors import ClassFeatureError

ACTION_COST_KINDS = ("action", "bonus_action")
#: 触发窗口语境额外允许反应槽；主动能力解析器（默认 trigger_context=False）
#: 仍拒绝它，所以 GAP-43 的主动动作门不会因为触发窗口而放宽。
TRIGGER_ACTION_COST_KINDS = (*ACTION_COST_KINDS, "reaction")
SLOT_COST_KEY = "slot"
#: 回合开始窗口的支付时机。与动作槽互斥：一个能力要么花动作，要么只在自己
#: 回合开始时花资源 —— 两者同时声明会让"这个能力到底占不占动作"没有唯一答案。
#: 旧写法是 ``turn_start: true``，新写法是 ``timing: "turn_start"``。
TURN_START_COST_KEY = "turn_start"
TURN_START_TIMING = "turn_start"
TIMING_COST_KEY = "timing"
COST_TIMINGS = frozenset({TURN_START_TIMING})
#: ``{"spell_slot": "choice"}`` 的标记值：玩家自选环阶（魔能斩的 Pact 法术位）。
CHOSEN_SLOT = "choice"
_COST_KEYS = frozenset({
    *ACTION_COST_KINDS, SLOT_COST_KEY, "resources",
    TURN_START_COST_KEY, TIMING_COST_KEY,
})


@dataclass(frozen=True, slots=True)
class ResourceCost:
    """One class-resource price of a capability."""

    resource_id: str
    amount: int


@dataclass(frozen=True, slots=True)
class SpellSlotCost:
    """Exchange one slot of an exact level from the class spell slot table."""

    level: int


@dataclass(frozen=True, slots=True)
class ChosenSpellSlotCost:
    """One spell slot of a level the player chooses when paying.

    Resource semantics mirror ``SpellSlotCost``: exactly one slot of the chosen
    level.  It is used by hit triggers whose slot level is the player's choice
    (Eldritch Smite: "expend a Pact Magic spell slot"), never by a capability.
    """


@dataclass(frozen=True, slots=True)
class CapabilityCost:
    """The action-slot, resource and timing price of one capability.

    The three fields answer three separate questions, so none of them can be
    derived from another:

    * ``slot`` -- which action-economy slot it occupies (``action`` or
      ``bonus_action``); empty means it occupies none.
    * ``resources`` -- what it spends: spell slots, Focus, uses, resource pools.
      ``ChosenSpellSlotCost`` asks the player to pick the slot level.
    * ``timing`` -- when it may be paid. ``turn_start`` is a timing
      restriction, not a cheaper action: Superior Defense is "at the start of
      your turn", so it consumes no slot and cannot be declared later in the
      turn.  Folding it into ``slot`` would make one field answer both
      "what does it cost" and "when can I pay".

    ``action`` and ``turn_start`` remain as read-only aliases for callers that
    predate the split; writes go through the fields above.
    """

    slot: str = ""
    resources: tuple[
        ResourceCost | SpellSlotCost | ChosenSpellSlotCost, ...
    ] = ()
    timing: str = ""

    @property
    def action(self) -> str:
        return self.slot

    @property
    def reaction(self) -> bool:
        return self.slot == "reaction"

    @property
    def turn_start(self) -> bool:
        return self.timing == TURN_START_TIMING


def _positive_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ClassFeatureError(f"{field_name} must be a positive integer")
    return value


def parse_capability_cost(
    raw_cost: Any, label: str, *, allow_chosen_slot: bool = False,
    trigger_context: bool = False,
) -> CapabilityCost:
    """Parse ``{"slot"|"action"|"bonus_action", "resources": [...], "timing"}``.

    Shared by capability declarations and the hit-trigger contract so both
    directions of the cost grammar (what a slot is, what a spell-slot resource
    is) have exactly one reader.  ``allow_chosen_slot`` admits
    ``{"spell_slot": "choice"}``; capabilities never declare it, so their
    reader refuses it instead of producing a resource their consumers would
    silently skip.
    """

    if not isinstance(raw_cost, dict):
        raise ClassFeatureError(f"{label} must be an object")
    slot_kinds = TRIGGER_ACTION_COST_KINDS if trigger_context else ACTION_COST_KINDS
    allowed_keys = _COST_KEYS | ({"reaction"} if trigger_context else set())
    unknown = sorted(set(raw_cost) - allowed_keys)
    if unknown:
        raise ClassFeatureError(f"{label} has an unknown cost key: {unknown[0]}")
    keyed_slot = ""
    for slot_kind in slot_kinds:
        if slot_kind not in raw_cost:
            continue
        if keyed_slot:
            raise ClassFeatureError(f"{label} declares more than one action cost")
        if _positive_int(raw_cost[slot_kind], f"{label}.{slot_kind}") != 1:
            raise ClassFeatureError(f"{label}.{slot_kind} must be 1")
        keyed_slot = slot_kind
    slot = keyed_slot
    if SLOT_COST_KEY in raw_cost:
        slot = str(raw_cost[SLOT_COST_KEY] or "")
        if slot not in slot_kinds:
            raise ClassFeatureError(
                f"{label}.{SLOT_COST_KEY} is not a known action slot: {slot!r}"
            )
        if keyed_slot:
            raise ClassFeatureError(
                f"{label} declares both {SLOT_COST_KEY} and an action cost"
            )
    raw_resources = raw_cost.get("resources") or []
    if not isinstance(raw_resources, list):
        raise ClassFeatureError(f"{label}.resources must be an array")
    resources: list[ResourceCost | SpellSlotCost | ChosenSpellSlotCost] = []
    spell_levels: set[int] = set()
    for raw_resource in raw_resources:
        if not isinstance(raw_resource, dict):
            raise ClassFeatureError(f"{label} contains an invalid resource cost")
        if "spell_slot" in raw_resource:
            if raw_resource.keys() != {"spell_slot"}:
                raise ClassFeatureError(
                    f"{label} spell slot cost must contain only spell_slot"
                )
            raw_level = raw_resource["spell_slot"]
            if raw_level == CHOSEN_SLOT:
                if not allow_chosen_slot:
                    raise ClassFeatureError(
                        f"{label}.resources.spell_slot must be a positive integer"
                    )
                resources.append(ChosenSpellSlotCost())
                continue
            level = _positive_int(raw_level, f"{label}.resources.spell_slot")
            if level > 9:
                raise ClassFeatureError(f"{label} spell slot level must be at most 9")
            if level in spell_levels:
                raise ClassFeatureError(f"{label} repeats a spell slot cost level")
            spell_levels.add(level)
            resources.append(SpellSlotCost(level))
            continue
        resources.append(ResourceCost(
            resource_id=_require_id(raw_resource.get("id"), f"{label} resource cost id"),
            amount=_positive_int(
                raw_resource.get("amount"), f"{label} resource cost amount",
            ),
        ))
    timing = ""
    if TURN_START_COST_KEY in raw_cost:
        if raw_cost[TURN_START_COST_KEY] is not True:
            raise ClassFeatureError(f"{label}.{TURN_START_COST_KEY} must be true")
        if TIMING_COST_KEY in raw_cost:
            raise ClassFeatureError(
                f"{label} declares both {TURN_START_COST_KEY} and {TIMING_COST_KEY}"
            )
        timing = TURN_START_TIMING
    if TIMING_COST_KEY in raw_cost:
        timing = str(raw_cost[TIMING_COST_KEY] or "")
        if timing not in COST_TIMINGS:
            raise ClassFeatureError(
                f"{label}.{TIMING_COST_KEY} is not a known timing: {timing!r}"
            )
    if timing:
        if slot:
            raise ClassFeatureError(
                f"{label} cannot cost an action and a turn-start window at once"
            )
        if not resources:
            # 既不要动作也不要资源，等于一个任意时刻可用的免费能力：
            # "只能在回合开始支付" 就失去意义，必须当成声明错误。
            raise ClassFeatureError(f"{label} turn-start capability must cost a resource")
    return CapabilityCost(slot=slot, resources=tuple(resources), timing=timing)


def _require_id(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ClassFeatureError(f"{field_name} must be a non-empty identifier")
    return value

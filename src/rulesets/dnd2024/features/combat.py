"""Combat capability projection for D&D 2024 class features.

The combat engine consumes a *capability id*, its action/resource cost, whether
it needs a hostile target, and the underlying canonical actions it performs.
Which class grants that capability, and from which level, is answered here --
never by the combat engine, and never by the frontend.
"""

from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import dataclass, field, replace
from typing import Any, Iterable, Mapping, Protocol

from src.rulesets.dnd2024.character.species_rules import (
    SPECIES_TELEPORT_RANGE_FT,
    SpeciesTraitResolver,
)

from .capability_costs import CapabilityCost, ResourceCost
from .capability_range import capability_range_ft
from .kinds import KIND_HANDLERS
from .models import (
    ACTIVE_LONG_EFFECT_REQUIREMENT,
    ATTACK_ACTION_REQUIREMENT,
    FIELD_ONLY_REQUIREMENT,
    ClassFeatureDefinition,
    CombatCapabilityView,
    Dnd2024ClassFeatureCatalog,
    CapabilityAction,
    CapabilityCostView,
    FeatureCapability,
    SpellSlotCost,
    TURN_START_TIMING,
)
from .resources import ResourceDefinition

#: Species trait effect kinds that run as active capability actions.  A new
#: kind joins the registry in ``features/kinds.py`` and this set together.
_SPECIES_ACTIVE_EFFECT_KINDS = frozenset({
    "dash", "temp_hp", "grant_flight", "large_form", "teleport",
    "tremorsense",
})
#: 替换一次 Attack action 攻击的物种效果（吐息武器）。
_SPECIES_ATTACK_REPLACE_EFFECT_KINDS = frozenset({"breath_weapon"})
#: 物种效果 kind -> ``trigger: "activity"`` 对应的能力动作 kind（脱战 10 分钟造物）。
_SPECIES_ACTIVITY_ACTION_KINDS: dict[str, str] = {
    "clockwork_device": "clockwork_device_create",
}
#: Active kinds that create a timed long effect and can therefore be ended
#: early through an ``end_long_effect`` capability.
_SPECIES_TIMED_EFFECT_KINDS = frozenset({
    "grant_flight", "large_form", "tremorsense",
})
_SPECIES_RECOVERY_POLICIES: dict[str, dict[str, str]] = {
    "long_rest": {"long_rest": "all"},
    "short_or_long_rest": {"short_rest": "all", "long_rest": "all"},
}


@dataclass(frozen=True, slots=True)
class SpeciesCapabilityOwner:
    """One active species rule presented as a capability owner."""

    id: str
    parameters: Mapping[str, Any]
    capabilities: tuple[FeatureCapability, ...]


def _species_rule_label(
    trait_labels: Mapping[str, str], rule_id: str, trait_id: str,
) -> str:
    """Localized label for one species rule, preferring its own rule id.

    Option rules (Goliath's six Giant Ancestry gifts) carry their own label
    keyed by ``rule_id``; when a rule has no dedicated label the trait's
    localized label is used.  If neither exists the canonical id is returned
    -- never an English title-cased guess.
    """

    for key in (rule_id, trait_id):
        value = trait_labels.get(str(key))
        if isinstance(value, str) and value:
            return value
    return str(rule_id or trait_id)


def species_capability_projection(
    bundle: Any, character: Mapping[str, Any] | None,
) -> tuple[tuple[SpeciesCapabilityOwner, ...], dict[str, str], dict[str, ResourceDefinition]]:
    """Resolve active species trait rules into the shared capability vocabulary.

    A rule with trigger ``bonus_action`` becomes one capability (bonus action,
    plus its ``uses.resource_id`` cost); ``attack_replace`` rules project a
    shape-payload capability that replaces one Attack action attack; timed
    effects add an ``*_end`` capability gated on the live long effect, the
    same shape class features use.  Species resources become
    ``ResourceDefinition`` rows reading the canonical ``resources.species``
    state.
    """

    resolver = SpeciesTraitResolver(bundle)
    trait_labels = resolver.trait_labels(character)
    owners: list[SpeciesCapabilityOwner] = []
    labels: dict[str, str] = {}
    minimum_levels: dict[str, int] = {}
    for rule in resolver.active_rules(character):
        rule_id = str(rule.get("rule_id") or "")
        source_ref = str(rule.get("source_ref") or "")
        if not rule_id or not source_ref:
            continue
        minimum_levels[rule_id] = int(rule.get("minimum_level", 1) or 1)
        trigger = str(rule.get("trigger") or "")
        if trigger not in {"bonus_action", "attack_replace", "activity"}:
            continue
        effects = rule.get("effects")
        uses = rule.get("uses")
        resource_id = (
            str(uses.get("resource_id") or "") if isinstance(uses, Mapping) else ""
        )
        resource_costs = (ResourceCost(resource_id, 1),) if resource_id else ()
        if trigger == "activity":
            activity_kinds: list[str] = []
            for effect in effects if isinstance(effects, list) else ():
                if not isinstance(effect, Mapping):
                    continue
                mapped = _SPECIES_ACTIVITY_ACTION_KINDS.get(
                    str(effect.get("kind") or ""),
                )
                if mapped and mapped not in activity_kinds:
                    activity_kinds.append(mapped)
            if not activity_kinds:
                continue
            capabilities: list[FeatureCapability] = [FeatureCapability(
                id=rule_id,
                feature_id=source_ref,
                cost=CapabilityCost(),
                requires_hostile_target=False,
                actions=tuple(CapabilityAction(kind=kind) for kind in activity_kinds),
                effect_source="species",
                target_kind="none",
                payload_kind="device_function",
                payload_field="device_function",
                requires=(FIELD_ONLY_REQUIREMENT,),
            )]
        else:
            active_kinds = (
                _SPECIES_ATTACK_REPLACE_EFFECT_KINDS
                if trigger == "attack_replace"
                else _SPECIES_ACTIVE_EFFECT_KINDS
            )
            kinds: list[str] = []
            for effect in effects if isinstance(effects, list) else ():
                if not isinstance(effect, Mapping):
                    continue
                kind = str(effect.get("kind") or "")
                if kind in active_kinds and kind not in kinds:
                    kinds.append(kind)
            if not kinds:
                continue
            if trigger == "attack_replace":
                capabilities = [FeatureCapability(
                    id=rule_id,
                    feature_id=source_ref,
                    cost=CapabilityCost(resources=resource_costs),
                    requires_hostile_target=False,
                    actions=tuple(CapabilityAction(kind=kind) for kind in kinds),
                    effect_source="species",
                    target_kind="none",
                    payload_kind="shape",
                    payload_field="shape",
                    requires=(ATTACK_ACTION_REQUIREMENT,),
                )]
            else:
                capabilities = [FeatureCapability(
                    id=rule_id,
                    feature_id=source_ref,
                    cost=CapabilityCost(slot="bonus_action", resources=resource_costs),
                    requires_hostile_target=False,
                    actions=tuple(CapabilityAction(kind=kind) for kind in kinds),
                    effect_source="species",
                    target_kind="teleport" if "teleport" in kinds else "none",
                    origin_limit_ft=(
                        SPECIES_TELEPORT_RANGE_FT if "teleport" in kinds else 0
                    ),
                )]
                if any(kind in _SPECIES_TIMED_EFFECT_KINDS for kind in kinds):
                    capabilities.append(FeatureCapability(
                        id=f"{rule_id}_end",
                        feature_id=source_ref,
                        cost=CapabilityCost(),
                        requires_hostile_target=False,
                        actions=(CapabilityAction(
                            kind="end_long_effect", effect_id=source_ref,
                        ),),
                        requires=(ACTIVE_LONG_EFFECT_REQUIREMENT + source_ref,),
                    ))
        trait_id = str(rule.get("trait_id") or "")
        label = _species_rule_label(trait_labels, rule_id, trait_id)
        labels[rule_id] = label
        labels[f"{rule_id}_end"] = label
        if resource_id:
            # 共享池的名字属于特性而不是某一个选项（六个巨人先祖共用一个池）。
            labels.setdefault(
                resource_id,
                trait_labels.get(trait_id) or trait_id or resource_id,
            )
        owners.append(SpeciesCapabilityOwner(source_ref, {}, tuple(capabilities)))

    resources_state: Any = None
    if isinstance(character, Mapping):
        resources = character.get("resources")
        if isinstance(resources, Mapping):
            resources_state = resources.get("species")
    resources_state = resources_state if isinstance(resources_state, Mapping) else {}
    definitions: dict[str, ResourceDefinition] = {}
    for row in resolver.resources(character):
        resource_id = str(row.get("resource_id") or "")
        if not resource_id:
            continue
        entry = resources_state.get(resource_id)
        entry = entry if isinstance(entry, Mapping) else None
        resolved_max = row.get("maximum")
        resolved_max = (
            int(resolved_max)
            if isinstance(resolved_max, int) and not isinstance(resolved_max, bool)
            else 0
        )
        if entry is not None:
            raw_max = entry.get("maximum")
            maximum = (
                int(raw_max)
                if isinstance(raw_max, int) and not isinstance(raw_max, bool)
                else resolved_max
            )
            raw_current = entry.get("current")
            current = (
                int(raw_current)
                if isinstance(raw_current, int) and not isinstance(raw_current, bool)
                else 0
            )
            current = max(0, min(maximum, current)) if maximum >= 0 else 0
        else:
            # 状态真正缺失时 fail closed：声明的上限仍然可知，但当前可用
            # 次数为 0，能力投影为不可用，绝不假装池是满的。
            maximum = resolved_max
            current = 0
        trait_id = str(row.get("trait_id") or "")
        name = trait_labels.get(trait_id) or trait_id or resource_id
        labels.setdefault(resource_id, name)
        definitions[resource_id] = ResourceDefinition(
            id=resource_id,
            name=name,
            current=current,
            maximum=maximum,
            minimum_level=minimum_levels.get(str(row.get("rule_id") or ""), 1),
            source_ref=str(row.get("source_ref") or ""),
            recovery=dict(_SPECIES_RECOVERY_POLICIES.get(str(row.get("recovery") or ""), {})),
        )
    return tuple(owners), labels, definitions


_DICE_FORMULA_RE = re.compile(r"^(\d+)d(\d+)(?:\+(\d+))?$")
_FLAT_FORMULA_RE = re.compile(r"^(\d+)$")


def damage_mean(formula: str) -> float | None:
    """Expected value of a canonical damage formula, or ``None`` if unparsed."""

    text = str(formula or "").strip()
    match = _DICE_FORMULA_RE.fullmatch(text)
    if match is not None:
        count, sides = int(match.group(1)), int(match.group(2))
        return count * (sides + 1) / 2 + int(match.group(3) or 0)
    match = _FLAT_FORMULA_RE.fullmatch(text)
    if match is not None:
        return float(match.group(1))
    return None


def martial_arts_die_is_better(candidate: str, current: str) -> bool:
    """Whether the feature die improves on the profile's own damage formula.

    V1 deterministic automation must never *downgrade* a weapon: when the
    profile's own dice are at least as good, or cannot be compared at all, the
    weapon keeps its own damage formula and only the ability choice applies.
    """

    candidate_mean = damage_mean(candidate)
    current_mean = damage_mean(current)
    if candidate_mean is None or current_mean is None:
        return False
    return candidate_mean > current_mean


def spell_slot_count(slots: Mapping[str, Any], level: int) -> int:
    return int(slots.get(str(level), 0) or 0)


@dataclass(frozen=True, slots=True)
class CombatContext:
    """Turn and spell-slot budgets plus active effects from the actor snapshot."""

    action: int = 0
    bonus_action: int = 0
    reaction: int = 0
    # 当前回合开始时开启的窗口是否属于正在评估的角色。窗口不花经济，所以
    # 它是一个独立布尔而不是第四种"剩余次数"：跳过之后它由 combat 层关闭，
    # 而不是被某种动作消耗。
    turn_start: bool = False
    # Fleet Step：一个非 Step 的附赠动作结算后，本回合还剩一次免费的 Step。
    fleet_step: bool = False
    # S5：当前是否还有 Attack action 的一次攻击可以支付（新动作或剩余攻击数）。
    attack_action_available: bool = False
    spell_slots: Mapping[str, Any] = field(default_factory=dict)
    spell_slot_maxima: Mapping[str, Any] = field(default_factory=dict)
    active_effects: frozenset[str] = frozenset()
    # Out-of-combat field calls carry this marker in their pseudo economy so
    # field-only activities (10-minute creations) may be offered there and
    # blocked in combat without a second projection.
    field_mode: bool = False

    @classmethod
    def from_economy(
        cls, economy: Mapping[str, Any] | None, actor_id: str = "",
        *, class_magic: Mapping[str, Any] | None = None,
        active_effects: frozenset[str] = frozenset(),
    ) -> CombatContext:
        source: Mapping[str, Any] = economy if isinstance(economy, Mapping) else {}

        def budget(key: str) -> int:
            value = source.get(key, 0)
            if isinstance(value, bool) or not isinstance(value, int):
                return 0
            return max(0, value)

        window = source.get("turn_start_window")
        window = window if isinstance(window, Mapping) else {}
        slots = (class_magic or {}).get("slots_current")
        maxima = (class_magic or {}).get("slots_max")
        attack_verbs = {
            str(item) for item in source.get("extra_action_verbs") or ()
        }
        if budget("extra_action") >= 1 and "attack" in attack_verbs:
            attack_action_available = True
        elif budget("surge_action") >= 1:
            attack_action_available = True
        else:
            # 与 attack_budget / reducer 同一口径：剩有攻击额度时只能花掉
            # 其中的非契约份额；没有额度才看普通 action 能否开新额度。
            remaining = budget("attacks_remaining")
            pact_only = min(budget("pact_attacks_remaining"), remaining)
            attack_action_available = (
                remaining > pact_only if remaining > 0 else budget("action") >= 1
            )
        return cls(
            action=budget("action"),
            bonus_action=budget("bonus_action"),
            reaction=budget("reaction"),
            turn_start=bool(actor_id) and str(window.get("actor_id") or "") == actor_id,
            fleet_step=bool(source.get("fleet_step_available")),
            attack_action_available=attack_action_available,
            spell_slots=slots if isinstance(slots, Mapping) else {},
            spell_slot_maxima=maxima if isinstance(maxima, Mapping) else {},
            active_effects=active_effects,
            field_mode=bool(source.get("field_mode")),
        )

    def remaining(self, action: str) -> int:
        if action == "bonus_action":
            return self.bonus_action
        if action == "action":
            return self.action
        return 0


def _label(
    catalog: Dnd2024ClassFeatureCatalog,
    labels: Mapping[str, str] | None,
    key: str,
) -> str:
    declared = (labels or {}).get(str(key))
    if isinstance(declared, str) and declared:
        return declared
    return catalog.label(key, key)


def _cost_views(
    catalog: Dnd2024ClassFeatureCatalog,
    capability: FeatureCapability,
    context: CombatContext,
    definitions: Mapping[str, ResourceDefinition],
    labels: Mapping[str, str] | None = None,
) -> tuple[CapabilityCostView, ...]:
    views: list[CapabilityCostView] = []
    if capability.cost.timing == TURN_START_TIMING:
        # 窗口本身就是这份成本的"剩余":1 表示还没被跳过也没被别的动作关掉。
        views.append(CapabilityCostView(
            kind="turn_start",
            name=catalog.label("turn_start", "turn start"),
            amount=1,
            current=1 if context.turn_start else 0,
            maximum=1,
        ))
    if capability.cost.slot:
        views.append(CapabilityCostView(
            kind=capability.cost.slot,
            name=catalog.label(capability.cost.slot, capability.cost.slot),
            amount=1,
            current=context.remaining(capability.cost.slot),
            maximum=1,
        ))
    for resource_cost in capability.cost.resources:
        if isinstance(resource_cost, SpellSlotCost):
            level = resource_cost.level
            views.append(CapabilityCostView(
                kind="spell_slot",
                name=catalog.label("spell_slot_cost", "Level {level} spell slot").replace(
                    "{level}", str(level),
                ),
                amount=1,
                current=spell_slot_count(context.spell_slots, level),
                maximum=spell_slot_count(context.spell_slot_maxima, level),
            ))
            continue
        definition = definitions.get(resource_cost.resource_id)
        views.append(CapabilityCostView(
            kind="resource",
            name=_label(catalog, labels, resource_cost.resource_id),
            amount=resource_cost.amount,
            current=int(definition.current) if definition is not None else 0,
            maximum=int(definition.maximum) if definition is not None else 0,
        ))
    return tuple(views)


def relaxed_bonus_action_targets(
    owned: Iterable[Any],
) -> dict[str, str]:
    """Feature id -> the feature that lets it be used after its slot is spent.

    Fleet Step's rule is "when you take a Bonus Action other than Step of the
    Wind, you can also use Step of the Wind".  The relaxation belongs to the
    *granting* feature, so it is declared there
    (``free_step_after_bonus_action_for``) and read here; the relaxed feature
    does not know Fleet Step exists, which is why the field is not on it.
    """

    relaxed: dict[str, str] = {}
    for definition in owned:
        target = str(
            definition.parameters.get("free_step_after_bonus_action_for") or ""
        )
        if target:
            relaxed[target] = str(definition.id)
    return relaxed


def _blocked_reason(
    catalog: Dnd2024ClassFeatureCatalog,
    capability: FeatureCapability,
    context: CombatContext,
    definitions: Mapping[str, ResourceDefinition],
    owned_ids: frozenset[str] = frozenset(),
    relaxed_slots: Mapping[str, str] | None = None,
    labels: Mapping[str, str] | None = None,
) -> str:
    if (
        capability.requires_feature_id
        and capability.requires_feature_id not in owned_ids
    ):
        # 第二条价格通常挂在更高的等级上：能力本身属于低等级特性，所以门禁
        # 必须能指到另一条特性，而不是把"7 级才有"写进引擎。
        return (
            "requires "
            f"{catalog.label(capability.requires_feature_id, capability.requires_feature_id)}"
        )
    for resource_cost in capability.cost.resources:
        if isinstance(resource_cost, SpellSlotCost):
            if spell_slot_count(context.spell_slots, resource_cost.level) < 1:
                return f"no level {resource_cost.level} spell slot is available"
            continue
        definition = definitions.get(resource_cost.resource_id)
        name = _label(catalog, labels, resource_cost.resource_id)
        if definition is None:
            return f"{name} is not available to this character"
        if int(definition.current) < resource_cost.amount:
            return (
                f"not enough {name}: this capability needs {resource_cost.amount}, "
                f"the character has {int(definition.current)}"
            )
    pool_id = capability.pool_resource_id
    if pool_id:
        # 池的支出额由意图决定，所以这里只回答"池里还有没有至少一点"：
        # 空池的能力照样要被列出来带着原因，而不是变成一个可点的按钮。
        pool = definitions.get(pool_id)
        name = _label(catalog, labels, pool_id)
        if pool is None:
            return f"{name} is not available to this character"
        if int(pool.current) < 1:
            return f"{name} is empty"
    exhausted_id = capability.exhausted_resource_id
    if exhausted_id:
        # 与池相反的前置：还有余额时这条价格根本不成立。
        pool = definitions.get(exhausted_id)
        name = _label(catalog, labels, exhausted_id)
        if pool is None:
            return f"{name} is not available to this character"
        if int(pool.current) > 0:
            return f"{name} is not exhausted yet"
    action = capability.cost.slot
    if action and context.remaining(action) < 1:
        relaxed_for = relaxed_slots or {}
        if not (action == "bonus_action" and context.fleet_step
                and capability.feature_id in relaxed_for):
            return f"the {action.replace('_', ' ')} has already been spent"
    if capability.cost.timing == TURN_START_TIMING and not context.turn_start:
        # 窗口一旦被动作或跳过关掉，就不能回头再激活：这就是"at the start of
        # your turn"的可执行含义。
        return "the start of your turn has already passed"
    for prerequisite in capability.requires:
        if prerequisite == ATTACK_ACTION_REQUIREMENT:
            if not context.attack_action_available:
                return "the Attack action is no longer available"
            continue
        if prerequisite == FIELD_ONLY_REQUIREMENT:
            if not context.field_mode:
                return "this activity requires out-of-combat time"
            continue
        if prerequisite.startswith(ACTIVE_LONG_EFFECT_REQUIREMENT):
            effect_id = prerequisite.removeprefix(ACTIVE_LONG_EFFECT_REQUIREMENT)
            if effect_id not in context.active_effects:
                return "no effect to dismiss"
        else:
            return "unsupported capability prerequisite"
    return ""


class CapabilityOwner(Protocol):
    """What the projection needs from whoever grants a capability.

    Structural rather than a base class: class features and feats both grant
    capabilities, and neither should have to inherit from the other.  Only these
    three attributes are read -- ``class_id``, ``option_of`` and
    ``equipment_requirement`` are deliberately absent, which is what makes a
    feat usable here without pretending to be a class feature.
    """

    # 只读属性而不是可变字段：两个实现都是 frozen dataclass，把 Protocol 的
    # 属性声明成可写会让它们结构上不兼容（mypy 对可变属性的要求是不变型）。
    @property
    def id(self) -> str: ...

    @property
    def parameters(self) -> Mapping[str, Any]: ...

    @property
    def capabilities(self) -> tuple[FeatureCapability, ...]: ...


def combat_capabilities(
    catalog: Dnd2024ClassFeatureCatalog,
    owned: Iterable[CapabilityOwner],
    context: CombatContext,
    definitions: Mapping[str, ResourceDefinition],
    *,
    include_unavailable: bool = False,
    extra_labels: Mapping[str, str] | None = None,
    feature_owner_ids: frozenset[str] | None = None,
) -> tuple[CombatCapabilityView, ...]:
    """Project the capabilities the character may declare right now.

    Only capabilities the character actually owns are considered; a capability
    whose action or resource cost cannot be paid is returned with a reason when
    ``include_unavailable`` is set, and omitted otherwise.  The combat layer
    therefore never has to re-derive class level, feature ownership, or
    resource maxima.
    """

    result: list[CombatCapabilityView] = []
    owners = tuple(owned)
    labels = extra_labels or {}
    # ``requires_feature_id`` 问的是"角色拥不拥有那条**特性**"。专长也是授予者，
    # 但把专长 id 混进这个集合，会让一条声明了 ``requires_feature_id`` 的能力
    # 被同名的专长意外满足——两个命名空间不能共用一个集合。
    owned_ids = (
        feature_owner_ids if feature_owner_ids is not None
        else frozenset(definition.id for definition in owners)
    )
    relaxed_slots = relaxed_bonus_action_targets(owners)
    for definition in owners:
        for capability in definition.capabilities:
            blocked = _blocked_reason(
                catalog, capability, context, definitions, owned_ids, relaxed_slots,
                labels,
            )
            if blocked and not include_unavailable:
                continue
            range_ft = (
                int(capability.origin_limit_ft or 0)
                if capability.target_kind in {"position", "teleport"}
                else capability_range_ft(capability.id, definition.parameters)
            )
            range_kind = (
                "feet" if range_ft > 0
                else "self" if (
                    capability.target_kind == "none"
                    and not capability.requires_hostile_target
                ) else ""
            )
            view = CombatCapabilityView(
                id=capability.id,
                feature_id=definition.id,
                # 子职的 capability 名在 class feature labels 里；专长的在它自己的
                # 实体 labels 里，由调用方经 ``extra_labels`` 递进来。
                name=catalog.label(capability.id, labels.get(capability.id, "")),
                available=not blocked,
                blocked_reason=blocked,
                requires_hostile_target=capability.requires_hostile_target,
                requires_target=capability.target_kind == "creature",
                costs=_cost_views(catalog, capability, context, definitions, labels),
                target_kind=capability.target_kind,
                range_ft=range_ft,
                range_kind=range_kind,
            )
            details: dict[str, dict[str, Any]] = {}
            for action in capability.actions:
                project = KIND_HANDLERS[action.kind].project
                if project is not None:
                    detail = project(capability, action, context, view)
                    if detail:
                        details.setdefault(action.kind, {}).update(detail)
            result.append(replace(view, kind_details=details) if details else view)
    return tuple(result)


def martial_arts_profile(
    base: Mapping[str, Any],
    *,
    damage_die: str,
    ability_choice: Iterable[str] = (),
) -> dict[str, Any]:
    """Return the actor-specific effective profile of a canonical attack.

    Used for the canonical Unarmed Strike and for a wielded Monk Weapon: the
    canonical identity, damage type, properties, range and proficiency still
    come from the combat catalog, and only the *effective* base damage and
    attack-ability choice are feature-derived.  No new attack identity is ever
    created here.

    V1 自动化是确定性的：属性取投影给出的选择中修正值更高者，伤害骰只在
    Martial Arts Die 更优时才替换，绝不把武器自己的伤害骰降级。
    """

    profile = deepcopy(dict(base))
    applied = False
    if damage_die and martial_arts_die_is_better(damage_die, str(base.get("damage") or "")):
        profile["damage"] = damage_die
        applied = True
    choice = [str(item) for item in ability_choice if str(item)]
    if choice:
        profile["ability_choice"] = choice
        applied = True
    if applied:
        profile["martial_arts"] = True
    return profile

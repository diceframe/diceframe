"""D&D attack-mode authority shared by pre-roll projection and resolution."""
from __future__ import annotations
import re
from src.engine.modules import ruleset_runtime

from collections.abc import Iterable, Mapping
from typing import Any

from src.engine.modules.check_modes import scoped

from ..character.species_rules import SpeciesTraitResolver
from ..features.feat_parameters import grapple_attack_advantage
from ..items.worn import (
    worn_disadvantage_sources, worn_flag, worn_speed_grants,
)
from .flanking import _positions_known, flanking_source
from .obscurement import SENSE_KINDS
from .primitives import CombatIntentError, weapon_attack_is_ranged
from src.rulesets.dnd2024.options import option_values_from_state


def context_id(engine: Any, instance: Any) -> str:
    combat = ruleset_runtime.read_state(instance).get("combat", {})
    order = combat.get("initiative", [])
    index = combat.get("turn_index", -1)
    current = order[index] if type(index) is int and 0 <= index < len(order) else ""
    return f"combat:{int(ruleset_runtime.read_state(instance).get('version', 0))}:{current}"


def check_mode_sources(
    registry: dict[str, dict[str, Any]], conditions: dict[str, Any],
    *, surface: str, mode: str, ability: str = "",
) -> list[str]:
    """Conditions that impose Advantage or Disadvantage on one kind of check.

    `attack_modes` covers attacks; this covers the three check surfaces.  An
    entry with no ``abilities`` applies to all of them, matching how a condition
    like Enfeebled works: "Strength-based D20 Tests" narrows it, a plain
    "ability checks" would not.

    Returns the condition ids, so an event can say *why* the roll had
    Advantage/Disadvantage rather than just that it did.
    """

    found: list[str] = []
    for condition_id, entry in registry.items():
        if condition_id not in conditions:
            continue
        for row in entry.get("check_modes") or []:
            if str(row.get("surface") or "") != surface:
                continue
            if str(row.get("mode") or "") != mode:
                continue
            scoped = row.get("abilities")
            # 查询没给属性**不等于**"任意属性"：声明里 abilities 缺省才是
            # 全部，查询缺属性只能算不知道——按不匹配处理，宁可漏也不误伤。
            if scoped and (not ability or ability not in scoped):
                continue
            if condition_id not in found:
                found.append(condition_id)
    return found


def check_disadvantage_sources(
    registry: dict[str, dict[str, Any]], conditions: dict[str, Any],
    *, surface: str, ability: str = "",
) -> list[str]:
    """Conditions that impose Disadvantage on one kind of check (S0-SP2 API)."""

    return check_mode_sources(
        registry, conditions, surface=surface, mode="disadvantage", ability=ability,
    )


def condition_saving_throw_bonus(
    registry: dict[str, dict[str, Any]], conditions: dict[str, Any], ability: str,
) -> list[dict[str, Any]]:
    """Signed flat saving-throw modifiers carried by active conditions.

    Slow's "-2 penalty to Dexterity saving throws" is a number, not Advantage.
    Each matching row stays separate so the check event can show where the
    modifier came from; an entry without ``abilities`` applies to every save.
    """

    rows: list[dict[str, Any]] = []
    for condition_id, entry in registry.items():
        if condition_id not in conditions:
            continue
        for declaration in entry.get("saving_throw_bonus") or []:
            if not isinstance(declaration, dict):
                continue
            abilities = declaration.get("abilities")
            if abilities and (not ability or ability not in abilities):
                continue
            bonus = declaration.get("bonus")
            if isinstance(bonus, bool) or not isinstance(bonus, int) or bonus == 0:
                continue
            rows.append({"condition": str(condition_id), "bonus": bonus})
    return rows


def attack_action_limit(
    registry: Mapping[str, dict[str, Any]], conditions: Mapping[str, Any],
) -> int:
    """The tightest declared cap on attacks per Attack action, or ``0``.

    Slow is the first user ("it can make only one attack if it takes the
    Attack action").  Several sources take the lowest cap: two limits are
    restrictions, not grants, so they never add up.
    """

    limit = 0
    for condition_id, entry in registry.items():
        if condition_id not in conditions:
            continue
        declared = entry.get("attack_action_limit")
        if isinstance(declared, bool) or not isinstance(declared, int) or declared < 1:
            continue
        limit = declared if not limit else min(limit, declared)
    return limit


def capped_attacks(
    registry: Mapping[str, dict[str, Any]], conditions: Mapping[str, Any],
    attacks: int,
) -> int:
    """Class attacks after any active Attack action cap."""

    limit = attack_action_limit(registry, conditions)
    return min(int(attacks), limit) if limit else int(attacks)


def extra_action_economy_fields(
    registry: Mapping[str, dict[str, Any]], conditions: Mapping[str, Any],
) -> dict[str, Any]:
    """The restricted extra-action pool a turn snapshot starts with.

    The pool is opened at the holder's turn start from the active condition
    declarations (Haste: one extra action usable for Attack, Dash, Disengage,
    Hide).  Empty when no state grants one, so an unhasted economy keeps its
    historical shape bit for bit.
    """

    declarations: list[dict[str, Any]] = []
    for condition_id, entry in registry.items():
        if condition_id not in conditions:
            continue
        declared = entry.get("extra_action")
        if isinstance(declared, dict):
            declarations.append(declared)
    if not declarations:
        return {}
    verbs: list[str] = []
    attacks = 0
    for declared in declarations:
        for verb in declared.get("verbs") or []:
            if str(verb) not in verbs:
                verbs.append(str(verb))
        value = declared.get("attacks")
        value = int(value) if isinstance(value, int) and not isinstance(value, bool) else 1
        attacks = min(attacks, value) if attacks else value
    return {
        "extra_action": 1,
        "extra_action_verbs": verbs,
        "extra_action_attacks": max(1, attacks),
    }


def action_pool_available(
    economy: Mapping[str, Any], required: str, verb: str = "",
) -> bool:
    """Whether a pool that may pay for ``verb`` still has a use left."""

    if required == "bonus_action":
        return int(economy.get("bonus_action", 0) or 0) > 0
    if int(economy.get("action", 0) or 0) > 0:
        return True
    if int(economy.get("surge_action", 0) or 0) > 0:
        return True
    if int(economy.get("extra_action", 0) or 0) > 0 and verb:
        return str(verb) in {
            str(item) for item in economy.get("extra_action_verbs") or ()
        }
    return False


def extra_action_can_pay(economy: Mapping[str, Any], verb: str) -> bool:
    """Whether the restricted extra-action pool exists and covers ``verb``."""

    return (
        int(economy.get("extra_action", 0) or 0) > 0
        and str(verb) in {str(item) for item in economy.get("extra_action_verbs") or ()}
    )


def cap_attack_budget(
    registry: Mapping[str, dict[str, Any]], conditions: Mapping[str, Any],
    resource: str, total: int, pact_only: int, economy: Mapping[str, Any],
    *, attack_action: bool = True,
) -> tuple[int, int]:
    """Clamp an Attack action's budget by condition caps and the paying pool.

    Slow caps every Attack action at one attack; Haste's extra action pays
    for an Attack that is one attack only even when the class table grants
    more.  When the total shrinks the bonded-only share is clamped so the
    remaining attack is not locked behind the pact weapon.

    ``attack_action`` is False for a stat block's Multiattack: it spends an
    action but is not the Attack action, so Slow's "only one attack if it
    takes the Attack action" must not clamp its printed number of attacks.
    """

    limit = attack_action_limit(registry, conditions) if attack_action else 0
    if resource == "extra_action":
        extra = int(economy.get("extra_action_attacks", 0) or 0)
        if extra > 0:
            limit = extra if not limit else min(limit, extra)
    if limit and total > limit:
        total = limit
        pact_only = min(pact_only, max(total - 1, 0))
    return total, pact_only


def damage_roll_penalty(
    registry: Mapping[str, dict[str, Any]], conditions: Mapping[str, Any],
) -> list[tuple[str, str]]:
    """Every active condition that subtracts dice from damage rolls.

    Returns ``(condition_id, dice)`` pairs sorted by condition id: conditions
    stack additively, and sorting keeps the aggregate independent of catalog
    key order.  Each ``dice`` keeps its sign, because "subtract 1d8" and "add
    1d8" are different rules and both may exist one day.
    """

    penalties: list[tuple[str, str]] = []
    for condition_id in sorted(registry):
        if condition_id not in conditions:
            continue
        entry = registry[condition_id]
        modifier = entry.get("damage_roll_modifier") if isinstance(entry, Mapping) else None
        if isinstance(modifier, Mapping) and modifier.get("dice"):
            penalties.append((str(condition_id), str(modifier["dice"])))
    return penalties


def damage_penalty_terms(
    evidence: Mapping[str, Any] | None,
) -> list[tuple[str, str]]:
    """Recover the ``(condition_id, dice)`` terms recorded on a damage event.

    Later damage instances of the same hit (extra parts, riders, marks) re-roll
    the same terms; reading them off the recorded evidence keeps the condition
    attribution instead of parsing the combined expression back into ids.
    """

    if not isinstance(evidence, Mapping):
        return []
    sources = evidence.get("sources")
    if isinstance(sources, Iterable):
        terms = [
            (str(source.get("condition_id") or ""), str(source.get("dice") or ""))
            for source in sources
            if isinstance(source, Mapping) and source.get("dice")
        ]
        if terms:
            return terms
    dice = str(evidence.get("dice") or "")
    return [("", dice)] if dice else []


def damage_penalty_amount(evidence: Mapping[str, Any] | None) -> int:
    """The signed total already rolled for a damage event's penalty (or 0).

    Used when a window (Savage Attacker) recomputes the damage total without
    rerolling the penalty dice: the subtraction was rolled with the first set
    and stays frozen across the reroll.
    """

    if not isinstance(evidence, Mapping):
        return 0
    total = evidence.get("total")
    if not isinstance(total, int):
        return 0
    if "sources" in evidence:
        return total
    # Older events stored ``total`` as the positive roll sum and carried the
    # direction only in the dice string.
    dice = str(evidence.get("dice") or "")
    return -total if dice.startswith("-") else total


_DAMAGE_ROLL_DICE_RE = re.compile(r"(?P<sign>[+-]?)(?P<count>\d*)d(?P<sides>\d+)")


def _damage_roll_penalty_terms(
    penalty: str | Iterable[tuple[str, str]],
) -> list[tuple[str, str]]:
    """Normalise a dice expression or penalty pairs into single terms."""

    if isinstance(penalty, str):
        expression = penalty.strip()
        if not expression:
            return []
        terms: list[tuple[str, str]] = []
        position = 0
        while position < len(expression):
            match = _DAMAGE_ROLL_DICE_RE.match(expression, position)
            if match is None or match.end() == position:
                raise CombatIntentError(
                    f"damage roll modifier dice is invalid: {penalty}"
                )
            if position > 0 and not match.group("sign"):
                raise CombatIntentError(
                    f"damage roll modifier dice is invalid: {penalty}"
                )
            terms.append(("", match.group(0)))
            position = match.end()
        return terms
    return [
        (str(condition_id), str(dice))
        for condition_id, dice in penalty
        if str(dice).strip()
    ]


def roll_damage_roll_penalty(
    penalty: str | Iterable[tuple[str, str]], rng: Any,
) -> tuple[int, dict[str, Any] | None]:
    """Roll a damage-roll subtraction expression or a list of condition terms.

    ``penalty`` is either a signed dice expression such as ``"-1d6"`` (or the
    combined ``"-1d6-1d4"``) or the ``(condition_id, dice)`` pairs returned by
    ``damage_roll_penalty``.  Every term is rolled independently and summed in
    order.  Returns the signed amount to add to the damage total and the
    evidence the damage event records.  Empty input rolls nothing and consumes
    no RNG.  Count and sides are re-checked here so a caller that forgot the
    catalog gate still refuses a malformed expression instead of crashing.
    """

    terms = _damage_roll_penalty_terms(penalty)
    if not terms:
        return 0, None
    signed_total = 0
    rolls: list[int] = []
    sources: list[dict[str, Any]] = []
    dice_parts: list[str] = []
    for condition_id, raw in terms:
        text = raw.strip()
        match = _DAMAGE_ROLL_DICE_RE.fullmatch(text)
        if match is None:
            raise CombatIntentError(
                f"damage roll modifier dice is invalid: {raw}"
            )
        sign = -1 if match.group("sign") == "-" else 1
        count = int(match.group("count") or 1)
        sides = int(match.group("sides"))
        if count < 1 or sides < 1:
            raise CombatIntentError(
                f"damage roll modifier dice is invalid: {raw}"
            )
        term_rolls = [int(rng.randint(1, sides)) for _ in range(count)]
        term_total = sign * sum(term_rolls)
        signed_total += term_total
        rolls.extend(term_rolls)
        dice_parts.append(text)
        sources.append({
            "condition_id": condition_id,
            "dice": text,
            "rolls": term_rolls,
            "total": term_total,
        })
    return signed_total, {
        "dice": "".join(dice_parts),
        "rolls": rolls,
        "total": signed_total,
        "sources": sources,
    }


def apply_damage_roll_penalty(
    registry: Mapping[str, dict[str, Any]], conditions: Mapping[str, Any],
    amount: int, rng: Any,
) -> tuple[int, dict[str, Any] | None]:
    """Subtract every active condition's damage-roll dice from one damage roll.

    The floor is zero: a roll that cannot pay the subtraction deals no damage,
    it never turns into healing.
    """

    signed, evidence = roll_damage_roll_penalty(
        damage_roll_penalty(registry, conditions), rng,
    )
    if evidence is None:
        return int(amount), None
    return max(0, int(amount) + signed), evidence


def condition_flags(
    registry: Mapping[str, dict[str, Any]], conditions: Mapping[str, Any],
) -> dict[str, Any]:
    """Aggregate the registry-declared mechanical flags a condition set carries.

    Incapacitation and speed-zero gate intents, the auto-fail list feeds saving
    throws, and ``crit_on_hit_within_5`` upgrades an already-hit attack. Any
    single source turns a boolean on; the save list is the union of every
    source. The whole incapacitated family (paralyzed, stunned, unconscious,
    and sleep's plain ``incapacitated``) therefore works without engine
    branches naming each condition.
    """

    incapacitated = False
    speed_zero = False
    speed_halved = False
    speed_doubled = False
    difficult_terrain_immune = False
    speed_reduction_immune = False
    cannot_take_reactions = False
    auto_fail_saves: set[str] = set()
    crit_on_hit_within_5 = False
    blocks_spellcasting = False
    for condition_id, entry in registry.items():
        if condition_id not in conditions:
            continue
        incapacitated = incapacitated or bool(entry.get("implies_incapacitated"))
        speed_zero = speed_zero or bool(entry.get("speed_zero"))
        speed_halved = speed_halved or bool(entry.get("speed_halved"))
        speed_doubled = speed_doubled or bool(entry.get("speed_doubled"))
        difficult_terrain_immune = difficult_terrain_immune or bool(
            entry.get("difficult_terrain_immune")
        )
        speed_reduction_immune = speed_reduction_immune or bool(
            entry.get("speed_reduction_immune")
        )
        cannot_take_reactions = cannot_take_reactions or bool(
            entry.get("cannot_take_reactions")
        )
        crit_on_hit_within_5 = crit_on_hit_within_5 or bool(
            entry.get("crit_on_hit_within_5")
        )
        blocks_spellcasting = blocks_spellcasting or bool(
            entry.get("blocks_spellcasting")
        )
        auto_fail_saves.update(
            str(ability) for ability in entry.get("auto_fail_saves") or []
        )
    return {
        "incapacitated": incapacitated,
        "speed_zero": speed_zero,
        "speed_halved": speed_halved,
        "speed_doubled": speed_doubled,
        "auto_fail_saves": auto_fail_saves,
        "crit_on_hit_within_5": crit_on_hit_within_5,
        "difficult_terrain_immune": difficult_terrain_immune,
        "speed_reduction_immune": speed_reduction_immune,
        "cannot_take_reactions": cannot_take_reactions,
        "blocks_spellcasting": blocks_spellcasting,
    }


def effective_speed(
    registry: Mapping[str, dict[str, Any]], conditions: Mapping[str, Any],
    base_speed: int, *, zone_halved: bool = False,
    worn: Mapping[str, Any] | None = None,
) -> int:
    """回合开始的速度上限。

    ``speed_zero`` 压倒一切；否则先叠加全部 ``speed_modifier``（加法修正），
    再应用乘数：``speed_doubled`` 翻倍、``speed_halved``（条件的或区域内
    ``speed_halved`` 的）折半。乘数遵循 D&D 的乘数规则：每种乘数只作用一次，
    彼此抵消而不是相乘——既翻倍又减半回到加值后的原值，多个减半来源仍只折半
    一次。顺序固定：先加值再乘，否则"被减速 10 尺又减半"会算出两个不同答案。

    ``speed_reduction_immune``（Freedom of Movement）让持有者的速度不被削减：
    负的 ``speed_modifier`` 与 ``speed_halved``（含区域内）都不生效，正加值与
    ``speed_doubled`` 照算；``speed_zero`` 仍在最前面——擒抱/麻痹的"速度为 0"
    不是削减，Freedom of Movement 也不解除擒抱，只允许花移动自动挣脱。
    穿戴物（如自由行动戒指）携带同一个标志：它和条件走同一条判定，不另开
    "物品减免"的旁路。
    """

    flags = condition_flags(registry, conditions)
    if flags["speed_zero"]:
        return 0
    immune = flags["speed_reduction_immune"] or worn_flag(worn, "speed_reduction_immune")
    total = 0
    for condition_id, entry in registry.items():
        if condition_id in conditions:
            modifier = int(entry.get("speed_modifier", 0) or 0)
            if immune and modifier < 0:
                continue
            total += modifier
    speed = max(0, int(base_speed) + total)
    halved = (flags["speed_halved"] or zone_halved) and not immune
    if flags["speed_doubled"] and halved:
        return speed
    if flags["speed_doubled"]:
        return speed * 2
    if halved:
        return speed // 2
    return speed


def condition_speed_grants(
    registry: Mapping[str, dict[str, Any]], conditions: Mapping[str, Any],
    *, speed: int,
) -> dict[str, int]:
    """Speed types carried conditions grant, with ``equal_to: "speed"`` resolved.

    Each mode answers with its highest grant: speed types do not stack, and a
    grant saying "a Fly Speed of 60 feet" next to a slower one must not be
    lowered.  ``speed`` is the holder's effective walking speed at the moment
    of asking -- "a Swim Speed equal to its Speed" reads that number.  What the
    holder has on its own is not answered here; this reports only what the
    conditions add.
    """

    granted: dict[str, int] = {}
    for condition_id, entry in registry.items():
        if condition_id not in conditions:
            continue
        for row in entry.get("speed_grants") or []:
            if not isinstance(row, Mapping):
                continue
            mode = str(row.get("mode") or "")
            feet = int(row["feet"]) if "feet" in row else int(speed)
            granted[mode] = max(granted.get(mode, 0), feet)
    return granted


def _positive_feet(raw: Any) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        return 0
    return max(0, raw)


def economy_base_speed(
    registry: Mapping[str, dict[str, Any]], conditions: Mapping[str, Any],
    actor: Mapping[str, Any],
) -> int:
    """The base speed a turn's movement budget starts from: ``max(walk, fly)``.

    The stat block rule (``statblock.movement_budget``) treats flight as
    another kind of walking: a creature with a Fly Speed spends the faster of
    the two.  A player and a companion answer the same way now that the view
    carries ``fly_speed`` (long effects and condition grants merged), and an
    enemy with a carried grant answers from the same snapshot field.  Climb and
    swim stay out of the budget for the reason ``movement_budget`` gives.

    Modifiers and multipliers are applied once to this number by the caller,
    so ``speed_halved`` halves the funded speed rather than only the walking
    half.  ``equal_to: "speed"`` resolves against the walking speed, not the
    budget: a spell saying "Swim Speed equal to its Speed" means the walking
    number.
    """

    walk = _positive_feet(actor.get("speed"))
    raw_speeds = actor.get("speeds")
    speeds: Mapping[str, Any] = raw_speeds if isinstance(raw_speeds, Mapping) else {}
    fly = max(_positive_feet(actor.get("fly_speed")), _positive_feet(speeds.get("fly")))
    grants = condition_speed_grants(registry, conditions, speed=walk)
    worn_grants = worn_speed_grants(actor.get("worn"), speed=walk)
    return max(walk, fly, grants.get("fly", 0), worn_grants.get("fly", 0))


def economy_speed_fields(
    registry: Mapping[str, dict[str, Any]], conditions: Mapping[str, Any],
    *, speed: int, actor: Mapping[str, Any],
) -> dict[str, Any]:
    """The turn snapshot's speed-type fields, read the same way for every kind.

    ``swim_speed`` stays an economy key because that is where terrain already
    looks for a player's legs; ``fly_speed`` joins it so ``terrain`` can price
    a player's flight the way it prices a monster's.  A snapshot written before
    ``fly_speed`` existed answers 0 ("still walking"), which old saves rely on.

    The baseline of each type comes from the actor view: players carry
    ``swim_speed`` / ``fly_speed`` for the legs they always have, enemies carry
    their stat block's ``speeds`` map.  ``speed`` is the holder's effective
    walking speed: ``equal_to: "speed"`` resolves against it.  A carried
    condition's grant wins when higher, because "Fly Speed 60" must not be
    lowered by slower wings printed earlier.  ``difficult_terrain_immune``
    rides the same snapshot: it is a fact about this turn's mover, and terrain
    reads the mover's economy anyway.
    """

    raw_speeds = actor.get("speeds")
    speeds: Mapping[str, Any] = raw_speeds if isinstance(raw_speeds, Mapping) else {}
    base_swim = max(_positive_feet(actor.get("swim_speed")), _positive_feet(speeds.get("swim")))
    base_fly = max(_positive_feet(actor.get("fly_speed")), _positive_feet(speeds.get("fly")))
    grants = condition_speed_grants(registry, conditions, speed=speed)
    worn = actor.get("worn")
    worn_grants = worn_speed_grants(worn, speed=speed)
    flags = condition_flags(registry, conditions)
    return {
        "swim_speed": max(base_swim, grants.get("swim", 0), worn_grants.get("swim", 0)),
        "fly_speed": max(base_fly, grants.get("fly", 0), worn_grants.get("fly", 0)),
        "difficult_terrain_immune": bool(
            flags["difficult_terrain_immune"]
            or worn_flag(worn, "difficult_terrain_immune")
        ),
    }


def condition_granted_speed(
    registry: Mapping[str, dict[str, Any]], conditions: Mapping[str, Any],
    base_speed: int, mode: str,
) -> int:
    """One speed type carried conditions grant, for the actor view.

    ``equal_to: "speed"`` resolves against this holder's effective speed; a
    fixed grant (Fly's 60 feet) is copied as printed.  The caller combines it
    with the baseline it already has -- this answers only what conditions add.
    """

    speed = effective_speed(registry, conditions, max(0, int(base_speed)))
    return condition_speed_grants(registry, conditions, speed=speed).get(str(mode), 0)


def condition_check_bonus_rolls(
    registry: dict[str, dict[str, Any]], conditions: dict[str, Any],
    kind: str, rng: Any,
) -> list[dict[str, Any]]:
    """Roll the registry-declared per-check bonus dice for this check kind.

    ``kind`` is the rule-language semantic value (``attack`` covers every
    attack roll including spell attacks, ``saving_throw`` covers every save
    including repeat and concentration saves), never an event ``kind`` value.
    Each matching condition contributes one die per declared bonus, so the
    caller only sums the rolls and never names a condition. Catalog order is
    roll order, which keeps the dice trail reproducible.
    """

    rolls: list[dict[str, Any]] = []
    for condition_id, entry in registry.items():
        if condition_id not in conditions:
            continue
        for declaration in entry.get("check_bonus_dice") or []:
            if kind not in (declaration.get("kinds") or []):
                continue
            die = int(declaration["die"])
            rolls.append({
                "condition": str(condition_id), "die": die,
                "roll": int(rng.randint(1, die)),
            })
    return rolls


def condition_check_penalty_rolls(
    registry: dict[str, dict[str, Any]], conditions: dict[str, Any],
    kind: str, rng: Any,
) -> list[dict[str, Any]]:
    """Roll the registry-declared per-check penalty dice for this check kind.

    Giggling Magic: the target rolls 1d6/1d8 whenever it makes an ability
    check or attack roll and subtracts the number rolled from the D20 Test.
    Rows mirror ``condition_check_bonus_rolls`` so the caller subtracts the
    sum and keeps the dice trail reproducible; ``kind`` is the rule-language
    value (``ability_check`` covers skill checks too, ``attack`` covers spell
    attacks).
    """

    rolls: list[dict[str, Any]] = []
    for condition_id, entry in registry.items():
        if condition_id not in conditions:
            continue
        for declaration in entry.get("check_penalty_dice") or []:
            if kind not in (declaration.get("kinds") or []):
                continue
            die = int(declaration["die"])
            rolls.append({
                "condition": str(condition_id), "die": die,
                "roll": int(rng.randint(1, die)),
            })
    return rolls


def condition_check_penalty_fields(
    registry: dict[str, dict[str, Any]], conditions: dict[str, Any],
    kind: str, rng: Any,
) -> tuple[int, dict[str, Any]]:
    """Roll penalty dice and return ``(total_penalty, event_fields)``."""

    rolls = condition_check_penalty_rolls(registry, conditions, kind, rng)
    penalty = sum(row["roll"] for row in rolls)
    fields = {"check_penalty": penalty, "check_penalty_rolls": rolls} if penalty else {}
    return penalty, fields


def attack_sources(
    registry: dict[str, dict], actor: dict, target: dict, range_disadvantage: bool,
    *, actor_senses: frozenset[str] = frozenset(),
    target_senses: frozenset[str] = frozenset(),
    distance: int | None = None,
    ability: str = "",
) -> list[dict]:
    """Collect the registry-declared attack modifiers for this attack roll.

    A condition declares whether it matters when it sits on the attacker
    (``side == "actor"``) or on the target (``side == "target"``). ``negated_by``
    is checked against the *observer* -- the attacker for target-side
    declarations, the target for actor-side ones -- so a creature that can see
    through the trick does not grant/benefit from it.

    ``actor_senses`` / ``target_senses`` are the *derived* sense codes the two
    sides bring to this roll (Blindsight today).  A sense is not a condition:
    it depends on the distance between the two creatures, so it cannot be
    written onto either one of them.  It answers the same question the
    ``negated_by`` list asks, which is what keeps the registry the single place
    that says *what* cancels a condition while this function answers *whether
    the observer has it right now*.

    ``long_range`` stays code-generated: it is a positional fact of the attack,
    not a condition.

    ``within_ft`` / ``beyond_ft`` are the same kind of fact: Prone grants
    Advantage only to an attacker within 5 feet and Disadvantage beyond it, and
    writing that onto either creature would make it true at every distance.
    When the distance is unknown those declarations are skipped (fail closed: no
    Advantage from an unprovable claim).
    """

    sources = []
    for condition_id, entry in registry.items():
        for declaration in entry.get("attack_modes") or []:
            on_actor = declaration["side"] == "actor"
            holder = actor if on_actor else target
            observer = target if on_actor else actor
            senses = target_senses if on_actor else actor_senses
            if condition_id not in holder["conditions"]:
                continue
            # "Strength-based D20 Test"（Weakening Breath）按本次攻击所用属性
            # 收窄；查询没给属性时按不匹配处理（与 check_modes 的口径一致）：
            # 宁可漏掉来源也不把劣势错加到敏捷/施法属性攻击上。
            scoped = declaration.get("abilities")
            if scoped and (not ability or ability not in scoped):
                continue
            within = declaration.get("within_ft")
            beyond = declaration.get("beyond_ft")
            if within is not None or beyond is not None:
                if distance is None:
                    continue
                if within is not None and distance > int(within):
                    continue
                if beyond is not None and distance <= int(beyond):
                    continue
            if any(
                code in observer["conditions"] or code in senses
                for code in declaration.get("negated_by") or []
            ):
                continue
            if declaration.get("unless_target_grappler"):
                # Grappled 的劣势只对"抓我的人以外"的目标成立；抓人者是
                # 谁写在条件实例上（source_actor_id），不必查账本。
                grappler = str(
                    (holder["conditions"].get(condition_id) or {}).get(
                        "source_actor_id",
                    ) or ""
                )
                if grappler and grappler == str(target.get("actor_id") or ""):
                    continue
            sources.append({"code": condition_id, "mode": declaration["mode"]})
    if range_disadvantage:
        sources.append({"code": "long_range", "mode": "disadvantage"})
    return sources


def mode_from_sources(sources: list[dict]) -> str:
    modes = {row["mode"] for row in sources}
    return next(iter(modes)) if len(modes) == 1 else ""


def d20_check_roll(sources: list[dict], rng: Any) -> tuple[list[int], int, str]:
    """Roll one d20 check under the aggregated mode and return its dice."""

    mode = mode_from_sources(sources)
    first = int(rng.randint(1, 20))
    rolls = [first] if not mode else [first, int(rng.randint(1, 20))]
    if mode == "advantage":
        natural = max(rolls)
    elif mode == "disadvantage":
        natural = min(rolls)
    else:
        natural = first
    return rolls, natural, mode


#: The only spell whose instance carries a ``mark_target_id`` today.  Foe Slayer,
#: Precise Hunter and the extra damage all read this one instance, so the ref
#: lives here instead of being spelled out at each reader.
HUNTERS_MARK_REF = "spell:hunter_s_mark"


def owned_mark(actor: dict) -> dict:
    """The Hunter's Mark instance this actor owns, or ``{}``.

    A mark is caster-bound state, never a condition on the target: two Rangers
    marking the same creature must not share a die, and a second caster must
    not inherit the first one's Advantage.  Reading the *attacker's* own
    concentration is what makes that true by construction.
    """

    concentration = actor.get("concentration")
    if not isinstance(concentration, dict):
        return {}
    if str(concentration.get("spell_ref") or "") != HUNTERS_MARK_REF:
        return {}
    return concentration


def marked_target_id(actor: dict) -> str:
    return str(owned_mark(actor).get("mark_target_id") or "")


def species_senses(
    engine: Any, character: Any, *, now_minutes: int | None = None,
) -> list[dict[str, Any]]:
    """The senses this character's species grants, as declaration rows.

    The number lives on the species entity, not on the sheet: the sheet records
    *which* species (`sources.species_ref`) and keeps its trait refs as bare
    references, so reading the range from the entity is what makes a corrected
    entry reach every character grown from it.  S2 adds active ``sense_override``
    rows (Drow Darkvision 120): the effective row per sense code is the highest
    range, and ``source`` names the declaration that won.  Timed non-visual
    senses (Stonecunning's Tremorsense) come from live ``long_effects`` while
    they are unexpired at ``now_minutes``.
    """

    return SpeciesTraitResolver(engine.bundle).effective_sense_rows(
        character, now_minutes=now_minutes,
    )


def sense_declarations(
    engine: Any, observer: dict, *, declared: Iterable[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    """Every sense this creature owns, with the range it owns it at.

    This half is distance-independent on purpose: Blindsight 30 is a property
    of the creature and is shown as such, while *applying* it to a specific
    attack needs the distance between the two.  Splitting the two is what lets
    the same declaration answer both without a second copy of "30".

    Three sources, one row shape: species (passed in by the caller that holds
    the character sheet), a monster's stat block, and feature parameters.
    A view that already carries rows is its own answer — recomputing there
    would drop whatever species granted, because no feature declares it.
    """

    statblock = observer.get("senses")
    if isinstance(statblock, (list, tuple)):
        return [dict(row) for row in statblock if isinstance(row, Mapping)]
    rows: list[dict[str, Any]] = [dict(row) for row in declared]
    if isinstance(statblock, dict):
        # 怪物的感官来自 stat block，不来自特性声明；两者同一条链、同一条
        # 距离边界，谁先谁后都只影响来源标注，不影响结论。
        for code in ("blindsight", "truesight"):
            range_ft = int(statblock.get(code, 0) or 0)
            if range_ft > 0:
                rows.append({
                    "code": code, "range_ft": range_ft, "source": "statblock",
                })
    character = engine._feature_character(observer)
    # 特性给的感官按参数名认：``<code>_range_ft``。这样加一条感官（Witch Sight
    # 之后还会有）只改数据，不用在 combat 里写下这条特性的名字——GAP-43 的
    # 耦合守卫盯的就是这件事。
    for definition in engine.features.features_for(character):
        for code in SENSE_KINDS:
            range_ft = definition.parameters.get(f"{code}_range_ft")
            if isinstance(range_ft, bool) or not isinstance(range_ft, int):
                continue
            if range_ft > 0:
                rows.append({
                    "code": code, "range_ft": range_ft, "source": definition.id,
                })
    return rows


def observer_senses(
    engine: Any, observer: dict, *, distance: int | None,
) -> list[dict[str, Any]]:
    """Sourced sense codes this observer can apply at ``distance``.

    Blindsight is a range, not a flag: Feral Senses grants 30 feet, so the same
    creature cancels a Blur at 30 and does not at 31.  ``distance`` is ``None``
    only when no combat exists yet, which is the one case where nothing is
    within range of anything.

    Truesight is deliberately absent: the SRD's Blindsight sees through
    Invisibility and Blur, but it does not see through illusions, shapechangers
    or the Ethereal Plane, so it must never answer the ``truesight`` code.
    """

    if distance is None:
        return []
    return [
        row for row in sense_declarations(engine, observer)
        if distance <= int(row["range_ft"])
    ]


def vision_codes(engine: Any, observer: dict, *, distance: int | None) -> frozenset[str]:
    """Every negation code the observer brings to a sight question.

    Conditions and derived senses answer the same question -- "does this
    creature see through that?" -- so they are merged once here and matched
    against the registry's ``negated_by`` list by the caller.  Keeping the
    merge in one place is what stops "can I see it" from drifting away from
    "does its Blur still impose Disadvantage".
    """

    codes = {str(code) for code in (observer.get("conditions") or {})}
    codes.update(row["code"] for row in observer_senses(engine, observer, distance=distance))
    return frozenset(codes)


def mark_attack_sources(engine: Any, actor: dict, target: dict) -> list[dict[str, str]]:
    """Precise Hunter: Advantage against the creature your own mark names."""

    wanted = marked_target_id(actor)
    if not wanted or wanted != str(target.get("actor_id") or ""):
        return []
    # 声明自己说"给不给优势"，这里不替它决定：只判 has_feature 会让内容把
    # ``marked_target_attack_advantage`` 写成 false 时照样给优势（S0-F18 §4.2.3）。
    if not engine.features.feature_value(
        engine._feature_character(actor), "precise_hunter",
        "marked_target_attack_advantage", False,
    ):
        return []
    return [{"code": "precise_hunter", "mode": "advantage"}]


def mark_find_sources(
    engine: Any, actor: dict, skill_id: str, target_id: str,
) -> list[dict[str, str]]:
    """Advantage on the Wisdom checks made to find your marked quarry.

    The skill list and the spell's own identity both come from the catalog
    effect, so "Perception and Survival, and only while it is your current
    mark" is one declaration instead of three code paths.  Other abilities,
    other skills and other creatures answer with an empty list.
    """

    effect = engine.catalog.spell_effects.get(
        HUNTERS_MARK_REF.removeprefix("spell:")
    ) or {}
    allowed = {str(item) for item in effect.get("mark_find_skills") or ()}
    if str(skill_id) not in allowed:
        return []
    # 没有标记时 `marked_target_id` 与空串相等：不拦，"随便掷个察觉"就会拿到
    # 一条 hunter_s_mark 优势来源（S0-F18 §4.1.6）。与 mark_attack_sources
    # 的 `not wanted` 守卫保持同一写法。
    wanted = marked_target_id(actor)
    if not wanted or wanted != str(target_id):
        return []
    return [{"code": "hunter_s_mark", "mode": "advantage"}]


CLOSE_COMBAT_FEET = 5


def spell_attack_is_ranged(effect: Mapping[str, Any]) -> bool:
    """Whether this spell attack uses a ranged attack roll rather than a melee one.

    The catalog has no explicit attack kind, so the base range decides: a
    5-foot touch attack (Shocking Grasp, Inflict Wounds) stays melee, while
    every longer or self-ranged hurled spell (Produce Flame) is ranged.
    """

    kind = str(effect.get("range_kind") or "")
    if effect.get("construct_cost"):
        # A construct strike is always a melee spell attack (Spiritual Weapon,
        # Arcane Sword): the cast range is how far the construct may be placed,
        # not the reach of the blow, so it must not read as a ranged attack.
        return False
    if kind == "touch":
        return False
    if kind == "feet":
        return True
    return int(effect.get("range") or 0) > CLOSE_COMBAT_FEET


def ranged_in_close_combat(
    engine: Any, instance: Any, combat: dict[str, Any],
    actor: Mapping[str, Any], *, space: Mapping[str, Any] | None = None,
) -> bool:
    """Whether an able enemy that can see the attacker stands within 5 feet.

    A positional fact like flanking: a missing position is not zero feet, so a
    candidate without a recorded position is skipped rather than treated as
    adjacent.  "Enemy" is answered by side, so the target itself counts when it
    stands next to the attacker -- and so does any other hostile creature.
    ``space`` is where the attack originates (Gaze of Two Minds); conditions
    such as Invisible stay on the caster (``actor``).
    """

    if combat.get("status") != "active":
        return False
    space_actor = space or actor
    space_id = str(space_actor.get("actor_id") or "")
    if not space_id:
        return False
    actor_conditions = actor.get("conditions") or {}
    for row in engine._hostile_targets(instance, combat, space_id):
        enemy_id = str(row.get("actor_id") or "")
        if not enemy_id or enemy_id == space_id:
            continue
        if bool(row.get("is_dead")) or int(row.get("hp", 0) or 0) <= 0:
            continue
        if not _positions_known(combat, space_id, enemy_id):
            continue
        try:
            distance = engine._distance(combat, space_id, enemy_id)
        except CombatIntentError:
            continue
        if distance > CLOSE_COMBAT_FEET:
            continue
        enemy = engine._actor_view(instance, combat, enemy_id)
        conditions = engine._effective_conditions(instance, combat, enemy)
        if "blinded" in conditions:
            continue
        if condition_flags(engine.catalog.conditions, conditions)["incapacitated"]:
            continue
        if engine.effective_obscurement(instance, combat, enemy_id, space_id)["blocks_sight"]:
            continue
        if "invisible" in actor_conditions:
            negations: set[str] = set()
            for declaration in (
                (engine.catalog.conditions.get("invisible") or {}).get("attack_modes") or []
            ):
                negations.update(
                    str(code) for code in declaration.get("negated_by") or []
                )
            if not negations & vision_codes(engine, enemy, distance=distance):
                continue
        return True
    return False


def attack_mode(engine: Any, instance: Any, actor: dict, target: dict,
                range_disadvantage: bool, *, use_grant: bool = True,
                extra_sources: tuple[dict, ...] = (),
                combat: dict[str, Any] | None = None,
                ranged: bool = False,
                space: dict[str, Any] | None = None,
                observer: dict[str, Any] | None = None,
                ability: str = "", spell_attack: bool = False) -> dict:
    """Both sides of the roll, with suppressed conditions already removed.

    ``combat`` is optional so the pure pre-roll callers can keep passing just
    views, but every caller that has it passes it: an aura that makes
    Frightened inert must change the attack mode, and a condition the engine
    suppresses in one place and not in another is worse than not suppressing it
    at all.

    ``ranged`` says this roll is a ranged attack (ranged weapon or ranged
    spell attack).  Only then does an enemy within 5 feet that can see the
    attacker and is not Incapacitated add Disadvantage; melee attacks and
    touch spells keep the default and pay nothing.

    ``space`` is where the attack geometrically originates and ``observer`` is
    who perceives it (Gaze of Two Minds).  Conditions stay on ``actor``; only
    distance, senses and obscurement move to the chosen space/observer.
    """

    if combat is not None:
        actor = engine._effective_target(instance, combat, actor)
        target = engine._effective_target(instance, combat, target)
    if combat is None:
        combat = ruleset_runtime.read_state(instance).get("combat") or {}
    geometry = space or actor
    senses_holder = observer or geometry
    geometry_id = str(geometry.get("actor_id") or "")
    observer_id = str(senses_holder.get("actor_id") or geometry_id)
    target_id_ = str(target.get("actor_id") or "")
    # 感官依赖两只生物之间的距离，所以在这里按本次攻击求值；写进任一方身上
    # 都会变成"隔着 60 尺也看得见"。
    distance: int | None = None
    sight_distance: int | None = None
    if combat.get("positions") is not None:
        distance = engine._distance(combat, geometry_id, target_id_)
        sight_distance = (
            distance if observer_id == geometry_id
            else engine._distance(combat, observer_id, target_id_)
        )
    actor_senses = frozenset(
        row["code"] for row in observer_senses(engine, senses_holder, distance=sight_distance)
    )
    target_senses = frozenset(
        row["code"] for row in observer_senses(engine, target, distance=distance)
    )
    sources = attack_sources(
        engine.catalog.conditions, actor, target, range_disadvantage,
        actor_senses=actor_senses, target_senses=target_senses, distance=distance,
        ability=ability,
    )
    if ranged and ranged_in_close_combat(engine, instance, combat, actor, space=geometry):
        sources.append({"code": "ranged_in_close_combat", "mode": "disadvantage"})
    # 遮蔽只在"看不见"这一层影响攻击：轻度遮蔽只改感知检定，不改攻击。
    # 两个方向都要算——看不见目标给劣势，自己不被看见给优势，而"看不看得见"
    # 是成对事实（还要过感官），所以读 effective_obscurement 而不是原始等级。
    if combat.get("status") == "active":
        if observer_id and target_id_:
            if engine.effective_obscurement(instance, combat, observer_id, target_id_)["blocks_sight"]:
                sources.append({"code": "obscured_target", "mode": "disadvantage"})
            if engine.effective_obscurement(instance, combat, target_id_, geometry_id)["blocks_sight"]:
                sources.append({"code": "unseen_attacker", "mode": "advantage"})
    # 意图声明的来源（如 Lucky）只在本次掷骰生效，不写进持续条件注册表：
    # 追加到来源列表后由同一个归一函数处理优劣势抵消。
    sources.extend(extra_sources)
    # Precise Hunter 也走这里：它回答的是"这一掷对谁有优势"，定义在攻击方
    # 自己持有的法术实例上，所以对武器攻击和法术攻击都成立。
    sources.extend(mark_attack_sources(engine, actor, target))
    # Grappler 的 Attack Advantage：优势来自"这个目标被我抓着"，而这是我
    # 与目标之间的事实，不是某一边身上的条件——所以读账本，不挂条件。
    target_id_held = str(target.get("actor_id") or "")
    held_by = str(
        (combat.get("grapples") or {}).get(target_id_held, {}).get("by") or ""
    )
    if (
        held_by
        and held_by == str(actor.get("actor_id") or "")
        and grapple_attack_advantage(
            engine.features.feat_definitions, engine._feature_character(actor),
        )
    ):
        sources.append({"code": "grappler", "mode": "advantage"})
    if use_grant and actor["kind"] == "player":
        grant = scoped(instance, actor["actor_id"].removeprefix("player:"), context_id(engine, instance)).get("grant")
        if grant:
            sources.append({"code": "gm_grant", "mode": grant["mode"], "reason": grant["reason"]})
    if spell_attack:
        # 守方穿戴轴（法术守卫之盾）：只对法术攻击生效，武器攻击不传该标志。
        sources.extend(worn_disadvantage_sources(target.get("worn"), "spell_attack"))
    return {"mode": mode_from_sources(sources), "sources": sources}


def policy(engine: Any, instance: Any, uid: str) -> dict:
    state = ruleset_runtime.read_state(instance)
    combat = state.get("combat", {})
    # 预览循环是"每种武器 × 每个目标"一条，逐个读选项会把整份状态拷贝同样多次。
    options = option_values_from_state(state)
    scope = context_id(engine, instance)
    # 显式注解：让 ``previews`` 保持 list 语义。不注解时 mypy 会从
    # ``[]`` 与其它 str 值联合推断出 ``Sequence[str]``，append 就报错。
    result: dict[str, Any] = {
        "kind": "d20_keep_high_low", "scope": "combat_attack", "context_id": scope,
        "blocked_reason": "", "previews": [],
    }
    if combat.get("status") != "active":
        result["blocked_reason"] = "combat_required"
        return result
    actor_id = f"player:{uid}"
    order = combat.get("initiative", [])
    index = combat.get("turn_index", -1)
    if type(index) is not int or not 0 <= index < len(order) or order[index] != actor_id:
        result["blocked_reason"] = "not_this_seat"
        return result
    actor = engine._actor_view(instance, combat, actor_id)
    state_version = int(ruleset_runtime.read_state(instance).get("version", 0) or 0)
    for available in engine.available_intents(instance, uid):
        if available["type"] == "cast_spell":
            for spell in available.get("spells", []):
                if spell.get("mode") != "spell_attack":
                    continue
                effect = engine.catalog.spell_effects.get(
                    str(spell.get("spell_ref") or "").removeprefix("spell:"),
                ) or {"range": spell.get("range")}
                spell_ranged = spell_attack_is_ranged(effect)
                for target in available.get("targets", []):
                    intent = {"intent_id": "check-mode-spell-preview", "submitted_by": instance.gm_uid,
                              "type": "cast_spell", "actor_id": actor_id, "target_ids": [target["actor_id"]],
                              "spell_ref": spell["spell_ref"], "slot_level": spell["available_slot_levels"][0],
                              "expected_version": state_version}
                    if engine.validate_intent(instance, intent).get("ok"):
                        result["previews"].append({"spell_ref": spell["spell_ref"], "target_id": target["actor_id"],
                            "label": f"{spell['name']} → {target.get('name') or target['actor_id']}",
                            **attack_mode(engine, instance, actor, engine._actor_view(instance, combat, target["actor_id"]), False, combat=combat, ranged=spell_ranged, ability=str(actor.get("spell_ability") or ""), spell_attack=True)})
        if available["type"] != "attack":
            continue
        for weapon in available.get("weapons", []):
            for target in available.get("targets", []):
                intent = {"intent_id": "check-mode-preview", "submitted_by": instance.gm_uid,
                          "type": "attack", "actor_id": actor_id, "target_id": target["actor_id"],
                          "weapon_ref": weapon["weapon_ref"], "expected_version": state_version}
                if not engine.validate_intent(instance, intent).get("ok"):
                    continue
                profile = engine._declared_attack(actor, intent)
                distance = engine._distance(combat, actor_id, target["actor_id"])
                target_view = engine._actor_view(instance, combat, target["actor_id"])
                melee = not weapon_attack_is_ranged(profile, distance)
                # 预览与结算必须问同一个函数：夹击在这里算出来，结算走
                # ``_attack_check_mode``，两处都调 ``flanking_source``。
                flanking = flanking_source(
                    engine, instance, combat, actor, target_view,
                    melee=melee, options=options,
                )
                result["previews"].append({"weapon_ref": weapon["weapon_ref"], "target_id": target["actor_id"],
                    "label": f"{weapon.get('name') or weapon['weapon_ref']} → {target.get('name') or target['actor_id']}",
                    **attack_mode(engine, instance, actor, target_view,
                                  engine.attack_range_disadvantage(profile, distance),
                                  extra_sources=tuple(flanking), combat=combat,
                                  ranged=not melee,
                                  ability=engine.attack_ability(actor, profile))})
    return result


def check_window_total(check: dict[str, Any], natural: int) -> int:
    """The total a check would have with ``natural`` as its d20 face.

    Every component stays separate so the audit trail can still be read
    piece by piece: modifier, per-check bonus dice, aura, a window's bonus
    die and a window's penalty each remain their own field.
    """

    return (
        int(natural)
        + int(check.get("modifier", 0) or 0)
        + int(check.get("check_bonus", 0) or 0)
        + int(check.get("saving_throw_bonus", 0) or 0)
        + int(check.get("aura_bonus", 0) or 0)
        + int(check.get("window_bonus", 0) or 0)
        - int(check.get("check_penalty", 0) or 0)
        - int(check.get("revive_penalty", 0) or 0)
        + int(check.get("reroll_bonus", 0) or 0)
        # 破甲一击的 +5 不是 modifier 的一部分（事件里单独成项），所以重掷
        # 或改骰重算总额时必须自己把它加回来；漏掉会让同一份事件前后差 5。
        + int(check.get("sundering_bonus", 0) or 0)
        # 穿戴物品的属性/技能检定加值同样独立于 modifier，重掷须加回。
        + int(check.get("ability_check_bonus", 0) or 0)
    )

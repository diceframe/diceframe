"""Hit points, temporary HP, death saves, revival, and relentless-rage reducers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from typing import Any

from src.rulesets.dnd2024.character.attunement import clear_attunement_on_death
from src.rulesets.dnd2024.character.book_of_shadows import clear_book_of_shadows
from src.rulesets.dnd2024.character.pact_weapon import clear_pact_weapon
from src.rulesets.dnd2024.character.species_rules import (
    SPECIES_RETALIATE_RANGE_FT,
    SpeciesTraitResolver,
)
from src.rulesets.events import EventBatchError

from .attachments import release_attachments
from .swallows import mark_swallows_down, record_swallow_damage
from .spatial import SpatialError, distance_between, is_grid
from .check_modes import condition_flags
from .effect_items import CAST_OR_ALLIES
from .primitives import (
    NDM_DICE_RE,
    RELENTLESS_RAGE_DECISION,
    SPECIES_DAMAGE_REACTION_DECISION,
    SPECIES_REACTION_HANDLED_KEY,
    SPECIES_REACTION_RESOLVED_KEY,
    trait_ids,
)
from .primitives import actor_kind as _actor_kind
from .primitives import actor_side as _actor_side
from .reducer_common import (
    EventHandler,
    ReduceContext,
    canonical_actor_character,
    clear_enemy_concentration,
    condition_registry,
    release_grapples_of,
)
from .reducer_scene_objects import (
    record_remains_on_death,
    remove_remains_on_revive,
)
from .revive_window import death_condition
from .reducer_summons import dismiss_owned, dismiss_summon


def damage_ends_condition(meta: dict[str, Any], event: dict[str, Any]) -> bool:
    """Does *this* damage end the state whose instance carries ``meta``?

    ``ends_on_damage`` has two readings, and the instance (not this sweep)
    decides which applies:

    * ``True`` -- any damage ends it (Turn Undead, Hold Person, Sleep);
    * ``"caster_or_allies"`` -- only damage dealt by the state's caster or
      someone on the caster's side ends it.  That is the 2024 wording of the
      charm spells: "until you or your allies damage it".  A charmed creature
      beaten by its own allies, or caught in a hazard nobody on the caster's
      side caused, stays charmed.

    Attribution comes from the damage event's ``source_actor_id`` (every
    producer that can deal damage names its dealer) compared by *side*
    (``actor_side``), not by kind: a companion's hit is the party's hit.  When
    either end is unknown the answer is "yes" -- the narrower reading must
    never hide a party's own hit behind a missing field; an unattributed
    damage ending the state is the safe direction, the reverse is an exploit.
    """

    rule = meta.get("ends_on_damage")
    if not rule:
        return False
    if rule != CAST_OR_ALLIES:
        return True
    dealer = str(event.get("source_actor_id") or "")
    caster = str(meta.get("source_actor_id") or "")
    if not dealer or not caster:
        return True
    dealer_kind, _ = _actor_kind(dealer)
    caster_kind, _ = _actor_kind(caster)
    dealer_side = _actor_side(dealer_kind)
    caster_side = _actor_side(caster_kind)
    if not dealer_side or not caster_side:
        return True
    return dealer_side == caster_side


def end_damage_conditions(
    conditions: dict[str, Any],
    before_hp: int,
    after_hp: int,
    event: dict[str, Any],
) -> None:
    """Remove the conditions whose own text says damage ends them.

    Turn Undead is the first such effect: "this effect ends early on the
    creature if it takes any damage".  The flag lives on the condition, so
    a later effect with the same wording needs no branch here.

    ``turn_effect_preserved`` is how one *specific* damage source opts out:
    Sear Undead damages the turned Undead without ending the turn, and that
    sentence belongs to the damage event, not to this sweep.  Protection
    from Pose is not required either -- only a *reduction in Hit Points*
    ends an effect, so a fully resisted hit leaves it in place.

    *Whose* damage counts is the condition's own business; see
    ``damage_ends_condition``.
    """

    if after_hp >= before_hp or event.get("turn_effect_preserved"):
        return
    for condition_id, meta in list(conditions.items()):
        if isinstance(meta, dict) and damage_ends_condition(meta, event):
            conditions.pop(condition_id, None)


def open_relentless_rage(
    snapshot: dict[str, Any],
    target_id: str,
    before: int,
    event: dict[str, Any],
    marker: dict[str, Any],
) -> None:
    """Hold the damage and offer the zero-HP survival save.

    ``decision_id`` is derived from round/turn/HP so a replay that reaches
    the same damage produces the same window instead of a second one.
    """

    combat = snapshot["ruleset_state"]["combat"]
    decision_id = (
        f"relentless-rage:{target_id}:{combat.get('round', 0)}:"
        f"{combat.get('turn_index', 0)}:{before}"
    )
    pending = combat.setdefault("pending_decisions", [])
    if any(item.get("decision_id") == decision_id for item in pending):
        return
    decision = {
        "decision_id": decision_id,
        "kind": RELENTLESS_RAGE_DECISION,
        "actor_id": target_id,
        "assigned_to": str(marker.get("assigned_to") or ""),
        "options": ["use", "decline"],
        "dc": int(marker["dc"]),
        "dc_step": int(marker.get("dc_step", 5) or 5),
        "hp_amount": int(marker.get("hp_amount", 0) or 0),
        "save_ability": str(marker.get("save_ability") or "con"),
        "damage_event": {**deepcopy(event), "relentless_deferred": True},
    }
    pending.append(decision)
    snapshot.setdefault("emitted_events", []).append({
        "type": "dnd2024.decision.pending", **deepcopy(decision),
    })


def apply_temp_hp_change(snapshot: dict[str, Any], event: dict[str, Any]) -> None:
    """授予临时生命值：同类目标走 keep-max，其它目标 fail closed.

    临时生命值既不是治疗也不是生命值本身：不碰 unconscious / stable /
    death_saves / hp，也不受 max_hp clamp。规则书的“保留原值或新值”简化为
    保留较高者（确定性引擎下较低值永远是非理性选择）。敌人与召唤物的
    temp HP 分别存在各自的记录上，与玩家资源同一套 keep-max 口径。
    """

    target_id = str(event["target_id"])
    kind, raw_id = _actor_kind(target_id)
    amount = int(event["amount"])
    if kind in {"player", "companion"}:
        character = canonical_actor_character(snapshot, kind, raw_id)
        resources = character["resources"]
        resources["temp_hp"] = max(
            int(resources.get("temp_hp", 0) or 0), amount
        )
        return
    if kind == "enemy":
        enemy = snapshot["ruleset_state"]["combat"]["enemies"].get(raw_id)
        if not isinstance(enemy, dict):
            raise EventBatchError("temp HP target actor is invalid")
        enemy["temp_hp"] = max(int(enemy.get("temp_hp", 0) or 0), amount)
        return
    if kind == "summon":
        party = snapshot["ruleset_state"].get("party") or {}
        record = (party.get("summons") or {}).get(raw_id)
        if not isinstance(record, dict):
            raise EventBatchError("temp HP target actor is invalid")
        record["temp_hp"] = max(int(record.get("temp_hp", 0) or 0), amount)
        return
    raise EventBatchError("temp HP target actor is invalid")


def _declares_swarm(enemy: dict[str, Any]) -> bool:
    return "swarm" in trait_ids(enemy.get("traits"))


def _combat_distance(
    combat: Mapping[str, Any], first: str, second: str,
) -> int | None:
    if is_grid(dict(combat)):
        try:
            return int(distance_between(dict(combat), first, second))
        except SpatialError:
            return None
    positions = combat.get("positions") or {}
    if not isinstance(positions, Mapping):
        return None
    try:
        return abs(int(positions.get(first, 0) or 0) - int(positions.get(second, 0) or 0))
    except (TypeError, ValueError):
        return None


def _combat_actor_exists(
    snapshot: dict[str, Any], combat: Mapping[str, Any], actor_id: str,
) -> bool:
    kind, raw_id = _actor_kind(actor_id)
    if kind == "enemy":
        enemy = (combat.get("enemies") or {}).get(raw_id)
        return isinstance(enemy, dict) and int(enemy.get("hp", 0) or 0) > 0
    if kind == "player":
        return raw_id in (snapshot.get("characters") or {})
    party = (snapshot.get("ruleset_state") or {}).get("party") or {}
    if kind == "companion":
        companion = (party.get("companions") or {}).get(raw_id)
        return isinstance(companion, dict) and isinstance(
            companion.get("ruleset_character"), dict,
        )
    if kind == "summon":
        return isinstance((party.get("summons") or {}).get(raw_id), dict)
    return False


def _species_reaction_label(
    labels: Mapping[str, str], rule_id: str, trait_id: str,
) -> str:
    for key in (rule_id, trait_id):
        value = labels.get(str(key))
        if isinstance(value, str) and value:
            return value
    return str(rule_id or trait_id)


def _species_damage_reaction_choice(
    snapshot: dict[str, Any], target_id: str, character: dict[str, Any],
    event: dict[str, Any], bundle: Any,
) -> dict[str, Any] | None:
    """The first eligible species ``on_damaged_reaction`` choice, or ``None``.

    Evaluated at the reducer's unified damage landing point, so saving-throw,
    automatic, area and ongoing-tick damage all offer the same reaction the
    attack-hit path already offers.  Attack-hit damage is marked handled by
    the hit-reaction window and never reaches a second offer here.
    """

    if bundle is None:
        return None
    combat = snapshot["ruleset_state"]["combat"]
    if str(combat.get("status") or "") != "active":
        return None
    if event.get("healing") or int(event.get("delta", 0) or 0) >= 0:
        return None
    if event.get(SPECIES_REACTION_HANDLED_KEY) or event.get(SPECIES_REACTION_RESOLVED_KEY):
        return None
    resources = character.get("resources") or {}
    if int(resources.get("hp", 0) or 0) <= 0:
        return None
    reactions = combat.get("reactions") or {}
    if int(reactions.get(target_id, 0) or 0) < 1:
        return None
    conditions = character.get("conditions") or {}
    if "dead" in conditions or "reaction_blocked" in conditions:
        return None
    flags = condition_flags(condition_registry(bundle), conditions)
    if flags["incapacitated"] or flags["cannot_take_reactions"]:
        return None
    pending = combat.get("pending_decisions") or []
    if any(
        isinstance(row, Mapping)
        and row.get("kind") == SPECIES_DAMAGE_REACTION_DECISION
        and row.get("actor_id") == target_id
        for row in pending
    ):
        return None
    resolver = SpeciesTraitResolver(bundle)
    labels = resolver.trait_labels(character)
    species_state = resources.get("species")
    species_state = species_state if isinstance(species_state, Mapping) else {}
    source_actor_id = str(event.get("source_actor_id") or "")
    for rule in resolver.active_rules(character):
        if str(rule.get("trigger") or "") != "on_damaged_reaction":
            continue
        uses = rule.get("uses")
        resource_id = (
            str(uses.get("resource_id") or "") if isinstance(uses, Mapping) else ""
        )
        if resource_id:
            pool = species_state.get(resource_id)
            if not isinstance(pool, Mapping) or int(pool.get("current", 0) or 0) < 1:
                continue
        rule_id = str(rule.get("rule_id") or "")
        trait_id = str(rule.get("trait_id") or "")
        source_ref = str(rule.get("source_ref") or "")
        name = _species_reaction_label(labels, rule_id, trait_id)
        for effect in rule.get("effects") or []:
            if not isinstance(effect, Mapping):
                continue
            kind = str(effect.get("kind") or "")
            if kind == "damage_reduction_reaction":
                dice = str(effect.get("dice") or "")
                if NDM_DICE_RE.match(dice) is None:
                    continue
                return {
                    "feature_id": source_ref,
                    "rule_id": rule_id,
                    "trait_id": trait_id,
                    "name": name,
                    "mode": "reaction_defense",
                    "effect_kind": "damage_reduction",
                    "reduction_dice": dice,
                    "reduction_ability": str(effect.get("ability") or "con"),
                    "reduction_level_scale": 0,
                    "class_level": 0,
                    "redirect": {},
                    "resource_id": resource_id,
                    "resource_amount": 1,
                    "source_kind": "species",
                }
            if kind == "retaliate_damage":
                dice = str(effect.get("dice") or "")
                if NDM_DICE_RE.match(dice) is None:
                    continue
                damage_type = str(effect.get("damage_type") or "")
                if not damage_type:
                    continue
                if (
                    not source_actor_id
                    or source_actor_id == target_id
                    or not _combat_actor_exists(snapshot, combat, source_actor_id)
                ):
                    continue
                distance = _combat_distance(combat, target_id, source_actor_id)
                if distance is None or distance > SPECIES_RETALIATE_RANGE_FT:
                    continue
                return {
                    "feature_id": source_ref,
                    "rule_id": rule_id,
                    "trait_id": trait_id,
                    "name": name,
                    "mode": "reaction_defense",
                    "effect_kind": "retaliate_damage",
                    "retaliate_dice": dice,
                    "retaliate_damage_type": damage_type,
                    "retaliate_range_ft": SPECIES_RETALIATE_RANGE_FT,
                    "resource_id": resource_id,
                    "resource_amount": 1,
                    "source_kind": "species",
                }
    return None


def _maybe_open_species_damage_reaction(
    snapshot: dict[str, Any], target_id: str, character: dict[str, Any],
    event: dict[str, Any], bundle: Any,
) -> bool:
    """Hold a would-be damage event and open the reaction decision."""

    choice = _species_damage_reaction_choice(
        snapshot, target_id, character, event, bundle,
    )
    if choice is None:
        return False
    combat = snapshot["ruleset_state"]["combat"]
    kind, raw_id = _actor_kind(target_id)
    before_hp = int((character.get("resources") or {}).get("hp", 0) or 0)
    pending = combat.setdefault("pending_decisions", [])
    sequence = len(pending)
    decision = {
        "decision_id": (
            f"species-damage-reaction:{target_id}:"
            f"{int(combat.get('round', 0) or 0)}:"
            f"{int(combat.get('turn_index', 0) or 0)}:{before_hp}:{sequence}"
        ),
        "kind": SPECIES_DAMAGE_REACTION_DECISION,
        "actor_id": target_id,
        "attacker_id": str(event.get("source_actor_id") or ""),
        "assigned_to": raw_id if kind == "player" else "",
        "options": ["use", "decline"],
        "damage_event": deepcopy(event),
        "features": [deepcopy(choice)],
    }
    pending.append(decision)
    snapshot.setdefault("emitted_events", []).append({
        "type": "dnd2024.decision.pending", **deepcopy(decision),
    })
    return True


def apply_hp_change(
    snapshot: dict[str, Any], event: dict[str, Any], bundle: Any,
    conditions_of: Callable[[dict[str, Any], dict[str, Any], str], dict[str, Any]] | None = None,
) -> None:
    target_id = str(event["target_id"])
    kind, raw_id = _actor_kind(target_id)
    delta = int(event["delta"])
    # 临时 HP 会在下面被吸收，从而把 delta 改成 0；死亡豁免必须依据
    # “0 HP 角色是否真的受到伤害”的原始事实，而不是吸收后的剩余伤害。
    raw_damage = delta
    if kind in {"player", "companion"}:
        character = canonical_actor_character(snapshot, kind, raw_id)
        resources = character["resources"]
        before = int(resources.get("hp", 0) or 0)
        maximum = int(resources.get("max_hp", 0) or 0)
        if (
            delta < 0
            and not event.get("healing")
            and _maybe_open_species_damage_reaction(
                snapshot, target_id, character, event, bundle,
            )
        ):
            # 物种受击反应开窗前，HP/临时 HP 都不动：伤害事件已被挂起，
            # 结算决策时再按最终伤害落地。
            snapshot["_held_event"] = True
            return
        # 优先失去临时生命值：伤害先吸收，余下的才扣 hp；事件的 amount
        # 仍是打出的伤害，吸收只反映在资源状态上。
        temp = int(resources.get("temp_hp", 0) or 0)
        if delta < 0 and temp > 0 and not event.get("healing"):
            absorbed = min(temp, -delta)
            resources["temp_hp"] = temp - absorbed
            delta += absorbed
        next_hp = max(0, min(maximum, before + delta))
        relentless = event.get("relentless")
        if (
            isinstance(relentless, dict)
            and next_hp <= 0
            and before > 0
            and not event.get("relentless_deferred")
        ):
            # 归零前拦截：临时 HP 已经吸收，但 HP 本身不动、昏迷与结束
            # 狂暴都还没发生。伤害随决策挂起，等本人决定是否用这次特性。
            open_relentless_rage(snapshot, target_id, before, event, relentless)
            snapshot["_held_event"] = True
            return
        conditions = character.get("conditions")
        if (
            next_hp <= 0
            and before > 0
            and bundle is not None
            and not (isinstance(conditions, dict) and "dead" in conditions)
        ):
            drop_id = SpeciesTraitResolver(bundle).drop_to_one_resource(character)
            species_state = (
                (resources.get("species") or {}).get(drop_id) if drop_id else None
            )
            # 立即死亡（溢出伤害 >= 生命值上限）先判，不触发“改为 1 HP”。
            overflow_death = maximum > 0 and max(0, -delta) - before >= maximum
            if (
                not overflow_death
                and drop_id
                and isinstance(species_state, dict)
                and int(species_state.get("current", 0) or 0) >= 1
            ):
                # Route the spend through the same reducer event as every
                # other resource cost, then record it on the batch/ledger so
                # replay and audit see why the pool dropped.  Mutating the
                # dict directly left no trace and could not be reconciled.
                spend_event = {
                    "type": "dnd2024.class_resource.spent",
                    "actor_id": target_id,
                    "resource_id": drop_id,
                    "amount": 1,
                }
                from .reducer_resources import _reduce_class_resource_spent

                _reduce_class_resource_spent(snapshot, spend_event, None, bundle=bundle)
                snapshot.setdefault("emitted_events", []).append(spend_event)
                next_hp = 1
        resources["hp"] = next_hp
        conditions = character.setdefault("conditions", {})
        end_damage_conditions(conditions, before, next_hp, event)
        if resources["hp"] <= 0:
            conditions["unconscious"] = {"source": "zero_hp"}
            # 昏迷即失能：狂暴立即结束。
            conditions.pop("rage", None)
            death = conditions.setdefault("death_saves", {"successes": 0, "failures": 0})
            if before == 0 and raw_damage < 0:
                death["failures"] = min(
                    3, int(death.get("failures", 0)) + (2 if event.get("critical") else 1)
                )
                if death["failures"] >= 3:
                    conditions["dead"] = death_condition(
                        snapshot, "damage_at_zero_hp",
                    )
                    conditions.pop("unconscious", None)
                    clear_attunement_on_death(character)
                    clear_pact_weapon(character)
                    clear_book_of_shadows(character)
                    dismiss_owned(
                        snapshot, snapshot["ruleset_state"].get("combat"),
                        target_id, "caster_death",
                    )
                    release_attachments(
                        snapshot["ruleset_state"].get("combat") or {}, target_id,
                    )
                    if conditions_of is not None:
                        mark_swallows_down(
                            snapshot, snapshot["ruleset_state"].get("combat") or {},
                            target_id, conditions_of,
                        )
            combat_state = snapshot["ruleset_state"].get("combat")
            if conditions_of is not None and isinstance(combat_state, dict):
                # S0-MM18：0 HP 即昏迷（失能）；抓人者失能就松手，账本与受擒者
                # 的依附条件一起清掉——不能等字面的 Incapacitated 事件。
                release_grapples_of(snapshot, combat_state, target_id, conditions_of)
        elif delta > 0:
            conditions.pop("unconscious", None)
            conditions.pop("stable", None)
            conditions["death_saves"] = {"successes": 0, "failures": 0}
        if "dead" in (character.get("conditions") or {}):
            record_remains_on_death(
                snapshot, snapshot["ruleset_state"]["combat"], bundle, target_id,
            )
    elif kind == "enemy":
        combat = snapshot["ruleset_state"]["combat"]
        enemy = combat["enemies"][raw_id]
        before_hp = int(enemy["hp"])
        # S0-MM10C：群体"不能恢复生命值"。这条路**是可达的**——圣疗与 Preserve
        # Life 都不限制阵营，群体是合法目标。所以不能抛错：一次多目标治疗会连同
        # 队友的那份一起被打回。按既有的 `cannot_regain_hp` 约定落零，并把原因
        # 写在事件上，事件流里能看出"治疗生效了，只是它不能回血"。
        if delta > 0 and _declares_swarm(enemy):
            delta = 0
            event["blocked_by"] = "cannot_regain_hp"
        # 临时生命值先吸收伤害：吸收的部分不扣 hp，也不结束"受伤才结束"的状态。
        temp = int(enemy.get("temp_hp", 0) or 0)
        if delta < 0 and temp > 0 and not event.get("healing"):
            absorbed = min(temp, -delta)
            enemy["temp_hp"] = temp - absorbed
            delta += absorbed
        next_hp = max(0, min(int(enemy["max_hp"]), before_hp + delta))
        floor = event.get("hp_floor")
        if (
            isinstance(floor, int) and not isinstance(floor, bool)
            and before_hp > 0 and next_hp < floor
        ):
            next_hp = floor
        enemy["hp"] = next_hp
        end_damage_conditions(
            enemy.setdefault("conditions", {}), before_hp, int(enemy["hp"]), event,
        )
        if enemy["hp"] <= 0:
            enemy.setdefault("conditions", {})["defeated"] = {"source": "zero_hp"}
            # 死亡终止专注：与 concentration.ended 同一份状态清理（区域、
            # 条件、专注实例），否则倒下怪物的区域与定身会留在场上。
            clear_enemy_concentration(snapshot, combat, target_id, raw_id)
            # S0-MM17：倒下的怪物脱落/被宿主脱落（尸体不是宿主）。
            release_attachments(combat, target_id)
            if conditions_of is not None:
                # S0-MM18：倒下的怪物也松手——死尸不能继续擒抱。
                release_grapples_of(snapshot, combat, target_id, conditions_of)
                # S0-MM19：吞人者倒下后猎物可花移动从尸体里脱出。
                mark_swallows_down(snapshot, combat, target_id, conditions_of)
        if "defeated" in (enemy.get("conditions") or {}):
            record_remains_on_death(snapshot, combat, bundle, target_id)
    elif kind == "summon":
        party = snapshot["ruleset_state"].setdefault("party", {})
        record = (party.setdefault("summons", {}) or {}).get(raw_id)
        if not isinstance(record, dict):
            raise EventBatchError("HP target actor is invalid")
        before_hp = int(record.get("hp", 0) or 0)
        temp = int(record.get("temp_hp", 0) or 0)
        if delta < 0 and temp > 0 and not event.get("healing"):
            absorbed = min(temp, -delta)
            record["temp_hp"] = temp - absorbed
            delta += absorbed
        next_hp = max(0, min(int(record.get("max_hp", 0) or 0), before_hp + delta))
        floor = event.get("hp_floor")
        if (
            isinstance(floor, int) and not isinstance(floor, bool)
            and before_hp > 0 and next_hp < floor
        ):
            next_hp = floor
        record["hp"] = next_hp
        end_damage_conditions(
            record.setdefault("conditions", {}), before_hp, int(record["hp"]), event,
        )
        if int(record["hp"]) <= 0:
            dismiss_summon(snapshot, snapshot["ruleset_state"].get("combat"), raw_id)
    else:
        raise EventBatchError("HP target actor is invalid")


def _reduce_resource_changed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    # S0-MM19：记录被吞者对吞人者的本回合伤害，供回合末阈值豁免使用。
    record_swallow_damage(combat, event)
    if (
        event.get("resource") == "hp"
        and int(event.get("delta", 0) or 0) < 0
        and event.get("feature_id") == "hunter_s_mark"
        and event.get("source_actor_id")
    ):
        # 标记伤害真的落地了：Superior Hunter's Prey 的前提是"你本回合对
        # 标记目标造成过伤害"，记在账本上比让调用方自己声明更可靠。
        history = combat.setdefault("mark_damage_history", [])
        history.append({
            "actor_id": str(event.get("source_actor_id") or ""),
            "target_id": str(event.get("target_id") or ""),
            "round": int(combat.get("round", 0) or 0),
            "turn_index": int(combat.get("turn_index", 0) or 0),
        })
        return
    if str(event.get("resource") or "hp") == "temp_hp":
        apply_temp_hp_change(snapshot, event)
    else:
        apply_hp_change(
            snapshot, event, _ctx.bundle, conditions_of=_ctx.conditions_of,
        )


def _reduce_character_revived(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    hp = max(1, int(event.get("hp", 1) or 1))
    if kind == "enemy":
        combat = snapshot["ruleset_state"].get("combat") or {}
        enemy = (combat.get("enemies") or {}).get(raw_id)
        if not isinstance(enemy, dict):
            raise EventBatchError("revived actor must be an existing player")
        enemy["hp"] = hp
        (enemy.get("conditions") or {}).pop("defeated", None)
        remove_remains_on_revive(snapshot, str(event["actor_id"]))
        return
    if kind == "summon":
        party = snapshot["ruleset_state"].get("party") or {}
        record = (party.get("summons") or {}).get(raw_id)
        if not isinstance(record, dict):
            raise EventBatchError("revived actor must be an existing player")
        record["hp"] = hp
        (record.get("conditions") or {}).pop("defeated", None)
        return
    if kind != "player" or raw_id not in snapshot["characters"]:
        raise EventBatchError("revived actor must be an existing player")
    character = snapshot["characters"][raw_id]
    resources = character.setdefault("resources", {})
    max_hp = int(resources.get("max_hp", 0) or 0)
    if max_hp > 0:
        hp = min(max_hp, hp)
    resources["hp"] = hp
    conditions = character.setdefault("conditions", {})
    for condition in ("dead", "unconscious", "stable", "death_saves"):
        conditions.pop(condition, None)
    remove_remains_on_revive(snapshot, str(event["actor_id"]))


def _reduce_death_save_resolved(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    _kind, raw_id = _actor_kind(str(event["actor_id"]))
    character = snapshot["characters"][raw_id]
    character.setdefault("conditions", {})["death_saves"] = {
        "successes": int(event["successes"]), "failures": int(event["failures"]),
    }
    if event.get("hp"):
        character["resources"]["hp"] = int(event["hp"])
        character["conditions"].pop("unconscious", None)
    if event.get("stable"):
        stable: dict[str, Any] = {"duration": "until_healed"}
        wakes_at = event.get("wakes_at")
        if wakes_at is not None:
            # 1d4 的骰面与到期时刻一起存。骰面是玩家在日志里看到的那一面，
            # 到期时刻是结算器唯一要读的数；旧事件没有这两个键，保持旧形状。
            stable["wakes_at"] = int(wakes_at)
            stable["wake_roll"] = int(event["wake_roll"])
        character["conditions"]["stable"] = stable
    if event.get("dead"):
        character["conditions"]["dead"] = death_condition(snapshot, "death_saves")
        character["conditions"].pop("unconscious", None)
        release_attachments(
            snapshot["ruleset_state"].get("combat") or {}, str(event["actor_id"]),
        )
        mark_swallows_down(
            snapshot, snapshot["ruleset_state"].get("combat") or {},
            str(event["actor_id"]), _ctx.conditions_of,
        )
        # 死亡终止全部同调与契约刃绑定；复活不会把它们还回来。
        clear_attunement_on_death(character)
        clear_pact_weapon(character)
        clear_book_of_shadows(character)
        dismiss_owned(
            snapshot, snapshot["ruleset_state"].get("combat"),
            str(event["actor_id"]), "caster_death",
        )
        record_remains_on_death(
            snapshot, snapshot["ruleset_state"]["combat"], _ctx.bundle,
            str(event["actor_id"]),
        )


HEALTH_HANDLERS: dict[str, EventHandler] = {
    "resource.changed": _reduce_resource_changed,
    "dnd2024.character.revived": _reduce_character_revived,
    "dnd2024.death_save.resolved": _reduce_death_save_resolved,
}

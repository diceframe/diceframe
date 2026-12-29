"""Character/enemy resources, spell slots, feature usage, and item reducers."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.rulesets.dnd2024.character.item_targets import (
    ItemTargetError,
    item_definition_id,
    mint_canonical_instance,
    remove_destroyed_from_canonical,
    resolve_item_event_target,
)
from src.rulesets.dnd2024.character.pact_weapon import (
    clear_pact_weapon,
    record_conjured_pact_weapon,
    record_pact_weapon_bond,
)
from src.rulesets.dnd2024.character.species_rules import SpeciesTraitResolver
from src.rulesets.dnd2024.features.models import ClassFeatureError
from src.rulesets.dnd2024.features.resources import (
    feature_usage_count,
    set_feature_usage_count,
)
from src.rulesets.dnd2024.spells.casting import apply_free_cast_cost
from src.rulesets.events import EventBatchError

from ..items.charges import (
    ChargesError,
    spend_charges,
    validate_charges_declaration,
)
from .pact_conjure import validate_conjure_event_ref
from .primitives import FEATURE_STATE_KEYS
from .primitives import actor_kind as _actor_kind
from .reducer_common import (
    EventHandler,
    ReduceContext,
    canonical_actor_character,
)

#: 临时法术位的全局上限：法术位本身最高 9 环，具体能力能造到几环由各自的
#: planner 决定（F6 = 5，Archdruid Nature Magician = 8）。
MAX_TEMPORARY_SLOT_LEVEL = 9

_ITEM_EVENT_FIELDS = {
    "dnd2024.item.consumed": frozenset({
        "type", "actor_id", "item_ref", "instance_id", "amount",
    }),
    "dnd2024.item.activated": frozenset({
        "type", "actor_id", "item_ref", "instance_id", "target_id", "cost",
    }),
    "dnd2024.item.charge_spent": frozenset({
        "type", "actor_id", "item_ref", "instance_id", "amount",
    }),
    "dnd2024.item.charge_roll": frozenset({
        "type", "actor_id", "item_ref", "instance_id", "declared", "roll",
        "threshold", "waived", "roll_id", "rerolled_from", "rerolled_rolls",
        "rerolled_die_index", "rerolled_window_id",
    }),
    "dnd2024.item.destroy_check": frozenset({
        "type", "actor_id", "item_ref", "instance_id", "roll", "threshold", "destroyed",
    }),
    "dnd2024.item.destroyed": frozenset({"type", "actor_id", "item_ref", "instance_id"}),
}


_HEROIC_INSPIRATION_GRANT_FIELDS = frozenset({
    "type", "actor_id", "granted", "feature_id", "from_actor_id",
})
_HEROIC_INSPIRATION_SPEND_FIELDS = frozenset({
    "type", "actor_id", "source", "window_id",
})


def _reduce_heroic_inspiration_changed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # Heroic Inspiration 是角色级布尔状态：任何时刻至多一份。持有中收到重复
    # 授予保持幂等：不叠层，也不覆盖原来的来源。未知字段 fail closed。
    unknown = sorted(set(event) - _HEROIC_INSPIRATION_GRANT_FIELDS)
    if unknown:
        raise EventBatchError(f"unknown heroic inspiration field: {unknown[0]}")
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind != "player" or raw_id not in snapshot["characters"]:
        raise EventBatchError("only an existing player can hold Heroic Inspiration")
    if event.get("granted") is not True:
        raise EventBatchError("heroic inspiration events only grant")
    current = snapshot["characters"][raw_id].get("heroic_inspiration")
    if isinstance(current, dict) and current.get("granted") is True:
        return
    snapshot["characters"][raw_id]["heroic_inspiration"] = {
        "granted": True, "source": str(event.get("feature_id") or ""),
    }


def _reduce_heroic_inspiration_spent(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 消耗是权威核销：必须当前确实持有且该窗口未被核销过，未持有就核销
    # 直接失败，绝不幂等吞掉；成功置为未持有，投影形状保持一致。
    unknown = sorted(set(event) - _HEROIC_INSPIRATION_SPEND_FIELDS)
    if unknown:
        raise EventBatchError(f"unknown heroic inspiration field: {unknown[0]}")
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind != "player" or raw_id not in snapshot["characters"]:
        raise EventBatchError("only an existing player can spend Heroic Inspiration")
    character = snapshot["characters"][raw_id]
    current = character.get("heroic_inspiration")
    if not (isinstance(current, dict) and current.get("granted") is True):
        raise EventBatchError("heroic inspiration is not held")
    window_id = str(event.get("window_id") or "")
    if not window_id:
        raise EventBatchError("heroic inspiration spend needs a window id")
    state = snapshot["ruleset_state"]
    spent = state.setdefault("heroic_inspiration_spent_windows", [])
    if not isinstance(spent, list):
        raise EventBatchError("heroic inspiration window ledger is invalid")
    if window_id in spent:
        raise EventBatchError("heroic inspiration window is already spent")
    spent.append(window_id)
    character["heroic_inspiration"] = {"granted": False, "source": ""}


def _reduce_item_event(
    snapshot: dict[str, Any], event: dict[str, Any], ctx: ReduceContext,
) -> None:
    event_type = str(event["type"])
    unknown = sorted(set(event) - _ITEM_EVENT_FIELDS[event_type])
    if unknown:
        raise EventBatchError(f"unknown {event_type} field: {unknown[0]}")
    if event_type == "dnd2024.item.destroyed":
        kind, raw_id = _actor_kind(str(event["actor_id"]))
        if kind not in {"player", "companion"}:
            raise EventBatchError("only player/companion items can be destroyed")
        character = canonical_actor_character(snapshot, kind, raw_id)
        try:
            # 只移除目标实例：同款但身份不同的另一件物品不受影响。
            remove_destroyed_from_canonical(
                character, event.get("item_ref"), event.get("instance_id"),
            )
        except ItemTargetError as exc:
            raise EventBatchError(str(exc)) from None
        return
    if event_type != "dnd2024.item.charge_spent":
        # 数量扣减由 apply_batch 通过 live backpack 权威接口落账；
        # reduced canonical 只记录事件事实。
        return
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        raise EventBatchError("only player/companion items hold charges")
    character = canonical_actor_character(snapshot, kind, raw_id)
    try:
        item_ref, instance_id = resolve_item_event_target(
            character, event.get("item_ref"), event.get("instance_id"),
        )
        item = ctx.bundle.get("item", item_definition_id(item_ref))
        maximum = validate_charges_declaration(item)
    except (ItemTargetError, ChargesError) as exc:
        raise EventBatchError(str(exc)) from None
    if maximum is None:
        raise EventBatchError("item has no charges")
    state_key = instance_id or item_ref
    item_state = (character.get("equipment") or {}).get("item_state")
    charges = item_state.get(state_key) if isinstance(item_state, dict) else None
    entry = charges.get("charges") if isinstance(charges, dict) else None
    current = entry.get("current") if isinstance(entry, dict) else None
    amount = event["amount"]
    try:
        new_current = spend_charges(current, amount, maximum)
    except ChargesError as exc:
        raise EventBatchError(str(exc)) from None
    entry["current"] = new_current


def _reduce_enemy_action_used(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # S0-MM3c：stat block 动作的使用账。recharge 动作被用掉即不可用，
    # 直到持有者回合开始时掷回；per_day 动作扣次数，用尽即不可用。
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    kind, enemy_id = _actor_kind(actor_id)
    if kind == "summon":
        # 召唤物的 stat block 动作（如 Multiattack 里的 Breath Weapon）同样
        # 记账；账挂在 `party.summons` 记录的 `usage` 上，不建敌人条目。
        party = snapshot["ruleset_state"].get("party") or {}
        holder = (party.get("summons") or {}).get(enemy_id)
        if not isinstance(holder, dict):
            raise EventBatchError("action usage needs a summon record")
    else:
        holder = combat.get("enemies", {}).get(enemy_id)
        if not isinstance(holder, dict):
            raise EventBatchError("action usage needs an enemy actor")
    action_id = str(event["action_id"])
    limits = event.get("usage_limits")
    limits = limits if isinstance(limits, dict) else {}
    row = holder.setdefault("usage", {}).setdefault(
        action_id, {"used": 0, "available": True},
    )
    row["used"] = int(row.get("used", 0) or 0) + 1
    if "recharge" in limits:
        row["available"] = False
    elif "per_day" in limits:
        row["available"] = row["used"] < int(limits["per_day"])
    else:
        # 无限制的动作：记次数只为审计，可用性不变。
        row["available"] = True


def _reduce_legendary_resistance_spent(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # S0-MM3d：传奇抗性的次数与 recharge 动作共用一本 usage 账，
    # 键名带 `trait:` 前缀，避免和同名动作 id 撞车。
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    _kind, enemy_id = _actor_kind(actor_id)
    enemy = combat.get("enemies", {}).get(enemy_id)
    if not isinstance(enemy, dict):
        raise EventBatchError("legendary resistance needs an enemy actor")
    per_day = int(event["per_day"])
    row = enemy.setdefault("usage", {}).setdefault(
        "trait:legendary_resistance", {"used": 0, "available": True},
    )
    row["used"] = int(row.get("used", 0) or 0) + 1
    row["available"] = row["used"] < per_day


def _reduce_action_recharge_rolled(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    _kind, enemy_id = _actor_kind(actor_id)
    enemy = combat.get("enemies", {}).get(enemy_id)
    if not isinstance(enemy, dict):
        raise EventBatchError("recharge needs an enemy actor")
    action_id = str(event["action_id"])
    roll = int(event["roll"])
    row = enemy.setdefault("usage", {}).setdefault(
        action_id, {"used": 0, "available": True},
    )
    row["available"] = int(event["from"]) <= roll <= int(event["to"])


def _ability_rule_ledger_row(
    snapshot: dict[str, Any], event: dict[str, Any],
) -> dict[str, Any]:
    """The ``usage["ability_rules"][rule_id]`` row of one stat-block actor."""

    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    kind, raw_id = _actor_kind(actor_id)
    if kind == "summon":
        party = snapshot["ruleset_state"].get("party") or {}
        holder = (party.get("summons") or {}).get(raw_id)
    elif kind == "enemy":
        holder = combat.get("enemies", {}).get(raw_id)
    else:
        holder = None
    if not isinstance(holder, dict):
        raise EventBatchError("ability rule ledger needs an enemy or summon actor")
    rule_id = str(event["rule_id"])
    usage = holder.setdefault("usage", {})
    ledger = usage.setdefault("ability_rules", {})
    if not isinstance(ledger, dict):
        raise EventBatchError("ability rule ledger is invalid")
    row = ledger.setdefault(rule_id, {"ready": True, "used_turn": None})
    if not isinstance(row, dict):
        raise EventBatchError("ability rule ledger row is invalid")
    return row


def _reduce_ability_rule_used(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    row = _ability_rule_ledger_row(snapshot, event)
    scope = str(event.get("scope") or "")
    if scope == "per_turn":
        row["used_turn"] = int(event["turn_index"])
    elif scope == "recharge":
        row["ready"] = False
    else:
        raise EventBatchError("ability rule use has an unknown scope")


def _reduce_ability_rule_reset(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    _ability_rule_ledger_row(snapshot, event)["used_turn"] = None


def _reduce_ability_rule_recharge_rolled(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    row = _ability_rule_ledger_row(snapshot, event)
    row["ready"] = int(event["from"]) <= int(event["roll"]) <= int(event["to"])


def _reduce_feature_used(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 「每回合一次」按真实攻击者 + 具体回合（round + turn_index）记账。
    # 借机攻击发生在别人的回合，因此不能读当前行动者的 economy。
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    round_index = int(event["round"])
    turn_index = int(event["turn_index"])
    feature_id = str(event["feature_id"])
    usage = combat.setdefault("feature_usage", {})
    if not isinstance(usage, dict):
        raise EventBatchError("feature usage ledger is invalid")
    record = usage.get(actor_id)
    if (
        not isinstance(record, dict)
        or int(record.get("round", -1)) != round_index
        or int(record.get("turn_index", -1)) != turn_index
    ):
        usage[actor_id] = {
            "round": round_index, "turn_index": turn_index,
            "feature_ids": [feature_id],
        }
        return
    feature_ids = record.setdefault("feature_ids", [])
    if feature_id in feature_ids:
        raise EventBatchError(f"feature is already used this turn: {feature_id}")
    feature_ids.append(feature_id)


def _reduce_feature_usage_changed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 长休作用域计数器：before_count 是批次生成时的权威快照，不匹配
    # 说明批次过期或重复消费，宁可炸掉也不覆盖合法计数。
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        raise EventBatchError("only player/companion feature usage is canonical")
    character = canonical_actor_character(snapshot, kind, raw_id)
    owner = str(event["owner"])
    feature_id = str(event["feature_id"])
    scope = str(event["scope"])
    before = int(event["before_count"])
    after = int(event["after_count"])
    try:
        current = feature_usage_count(character, owner, feature_id, scope)
        if current != before:
            raise EventBatchError(
                f"feature usage for {owner}.{feature_id} moved: "
                f"expected {before}, found {current}"
            )
        if after != current + 1:
            raise EventBatchError("feature usage must advance by exactly one")
        set_feature_usage_count(character, owner, feature_id, scope, after)
    except ClassFeatureError as exc:
        raise EventBatchError(str(exc)) from exc


def _reduce_feature_usage_restored(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 恢复走独立事件：``feature_usage.changed`` 只允许 +1（它描述的是
    # "又用了一次"），把减少塞进去会让两条语义共用一个校验。
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        raise EventBatchError(
            "only player/companion feature usage is canonical"
        )
    character = canonical_actor_character(snapshot, kind, raw_id)
    owner = str(event["owner"])
    feature_id = str(event["feature_id"])
    scope = str(event["scope"])
    before = int(event["before_count"])
    try:
        current = feature_usage_count(character, owner, feature_id, scope)
        if current != before:
            raise EventBatchError(
                f"feature usage for {owner}.{feature_id} moved: "
                f"expected {before}, found {current}"
            )
        if before < 1:
            raise EventBatchError("feature usage has nothing to restore")
        set_feature_usage_count(
            character, owner, feature_id, scope, before - 1,
        )
    except ClassFeatureError as exc:
        raise EventBatchError(str(exc)) from exc


def _reduce_feature_state_set(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 角色特性状态（Relentless Rage 的下一 DC）不是资源计数器，也不
    # 属于任何条件：它写在既有 ``features`` 结构里，键集合是闭集，
    # 未知字段一律拒绝，避免变成通用 character 写入口。
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        raise EventBatchError("only player/companion feature state is canonical")
    character = canonical_actor_character(snapshot, kind, raw_id)
    feature_id = str(event["feature_id"])
    allowed = FEATURE_STATE_KEYS.get(feature_id)
    values = event.get("values")
    if allowed is None or not isinstance(values, dict) or not values:
        raise EventBatchError("feature state is not writable")
    unknown = sorted(set(values) - allowed)
    if unknown:
        raise EventBatchError(f"feature state field is not writable: {unknown[0]}")
    block = character.get("features")
    if not isinstance(block, dict):
        raise EventBatchError("character feature state is missing")
    current = block.get(feature_id)
    current = current if isinstance(current, dict) else {}
    block[feature_id] = {**deepcopy(current), **deepcopy(values)}


def _reduce_class_resource_restored(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 恢复与消耗走同一本账：加回去必须被 maximum 夹住，否则
    # "掷先攻恢复一次"能在一场战斗里被反复触发成无限次数。
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        raise EventBatchError("only player/companion class resources are canonical")
    character = canonical_actor_character(snapshot, kind, raw_id)
    resource_state = (character.get("resources") or {}).get("class", {}).get(
        str(event["resource_id"])
    )
    if not isinstance(resource_state, dict):
        raise EventBatchError(
            f"class resource is not initialized: {event['resource_id']}"
        )
    maximum = int(resource_state.get("maximum", 0) or 0)
    current = int(resource_state.get("current", 0) or 0)
    amount = int(event.get("amount", 1) or 1)
    if amount < 1:
        raise EventBatchError("restored amount must be positive")
    resource_state["current"] = min(maximum, current + amount)


def _reduce_class_resource_spent(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext | None,
    *, bundle: Any = None,
) -> None:
    # 职业资源永远写在既有的 canonical resources.class 结构里，
    # 不新增第二套资源表，也不允许扣成负数。
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        raise EventBatchError("only player/companion class resources are canonical")
    character = canonical_actor_character(snapshot, kind, raw_id)
    resource_id = str(event.get("resource_id") or "")
    species_state = (character.get("resources") or {}).get("species")
    resolved_bundle = bundle if bundle is not None else getattr(_ctx, "bundle", None)
    species_rows = (
        SpeciesTraitResolver(resolved_bundle).resources(character)
        if resolved_bundle is not None else []
    )
    declared_species = {
        str(row.get("resource_id") or "")
        for row in species_rows
    }
    if resource_id in declared_species:
        # 物种池必须已经由创建/升级/休息或协调初始化：缺失时 fail closed，
        # 绝不落到自由施放/职业资源分支去猜另一套账本。
        entry = (
            species_state.get(resource_id)
            if isinstance(species_state, dict) else None
        )
        if not isinstance(entry, dict):
            raise EventBatchError(
                f"species resource is not initialized: {resource_id}"
            )
        amount = int(event.get("amount", 1) or 1)
        if amount < 1:
            raise EventBatchError("spent amount must be positive")
        current = int(entry.get("current", 0) or 0)
        if current < amount:
            raise EventBatchError(f"not enough species resource: {resource_id}")
        entry["current"] = current - amount
        return
    if isinstance(species_state, dict) and resource_id in species_state:
        entry = species_state.get(resource_id)
        if not isinstance(entry, dict):
            raise EventBatchError(f"species resource is not initialized: {resource_id}")
        amount = int(event.get("amount", 1) or 1)
        if amount < 1:
            raise EventBatchError("spent amount must be positive")
        current = int(entry.get("current", 0) or 0)
        if current < amount:
            raise EventBatchError(f"not enough species resource: {resource_id}")
        entry["current"] = current - amount
        return
    try:
        apply_free_cast_cost(character, event)
    except ValueError as exc:
        raise EventBatchError(str(exc)) from exc


def _reduce_bardic_granted(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 激励骰实例是唯一的状态记录：授予时间与到期分钟由 resolution
    # 从权威世界时钟算出写进事件，reducer 不读时钟。同一持有者的
    # 有效骰至多一个，重复授予 fail closed；过期实例在这里顺带清理
    # （读取/视图按同一谓词隐藏，无需后台任务）。
    combat = snapshot["ruleset_state"]["combat"]
    granted_at = int(event["granted_at_minute"])
    instances = [
        item for item in combat.get("bardic_instances") or []
        if isinstance(item, dict)
        and int(item.get("expires_at_minute", 0) or 0) > granted_at
        and str(item.get("status") or "") == "active"
    ]
    holder_id = str(event["holder_id"])
    if any(str(item.get("holder_id") or "") == holder_id for item in instances):
        raise EventBatchError("the holder already has a Bardic Inspiration die")
    instances.append({
        "die_instance_id": str(event["die_instance_id"]),
        "holder_id": holder_id,
        "source_actor_id": str(event["actor_id"]),
        "die_sides": int(event["die_sides"]),
        "granted_at_minute": granted_at,
        "expires_at_minute": int(event["expires_at_minute"]),
        "status": "active",
    })
    combat["bardic_instances"] = instances


def _reduce_bardic_consumed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 掷过的骰实例留在列表里留痕（status "rolled"），但读取谓词只认
    # "active"，所以它立即不可再用，也不会阻止新的授予。
    combat = snapshot["ruleset_state"]["combat"]
    holder_id = str(event["holder_id"])
    combat["bardic_instances"] = [
        item if not (
            isinstance(item, dict)
            and str(item.get("holder_id") or "") == holder_id
            and str(item.get("status") or "") == "active"
        ) else {**item, "status": "rolled"}
        for item in combat.get("bardic_instances") or []
    ]


def _reduce_class_resource_refunded(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 失败退款（Peerless Skill）：同一批次先扣后退，上限仍是目录
    # 声明的最大值，不会退成超过上限。
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        raise EventBatchError("only player/companion class resources are canonical")
    character = canonical_actor_character(snapshot, kind, raw_id)
    class_state = character.setdefault("resources", {}).setdefault("class", {})
    resource_state = class_state.get(str(event["resource_id"]))
    if not isinstance(resource_state, dict):
        raise EventBatchError("class resource is not initialized")
    amount = int(event.get("amount", 1) or 1)
    resource_state["current"] = min(
        int(resource_state.get("maximum", 0) or 0),
        int(resource_state.get("current", 0) or 0) + amount,
    )


def _reduce_class_resource_refilled(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # Superior Inspiration: "regain expended uses until you have two".
    # The target is a floor, not a gift: never raise above the
    # catalogue maximum (a +1 Charisma bard still caps at one use).
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        raise EventBatchError("only player/companion class resources are canonical")
    character = canonical_actor_character(snapshot, kind, raw_id)
    class_state = character.setdefault("resources", {}).setdefault("class", {})
    resource_state = class_state.get(str(event["resource_id"]))
    if not isinstance(resource_state, dict):
        raise EventBatchError("class resource is not initialized")
    maximum = int(resource_state.get("maximum", 0) or 0)
    target = min(int(event["target"]), maximum)
    resource_state["current"] = max(int(resource_state.get("current", 0) or 0), target)


def _reduce_spell_slot_spent(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        raise EventBatchError("only player/companion spell slots are canonical")
    slots = canonical_actor_character(snapshot, kind, raw_id)[
        "spellcasting"
    ]["class"]["slots_current"]
    level = str(event["slot_level"])
    if int(slots.get(level, 0) or 0) < 1:
        raise EventBatchError("spell slot is already spent")
    slots[level] -= 1
    if not event.get("exchange") and combat["economy"].get("actor_id") == event["actor_id"]:
        # Font 的"槽换次数"不是施法：不占用本回合的施法标记。
        combat["economy"]["slot_spell_cast"] = True


def _reduce_hit_die_spent(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    """Spend one Hit Point Die (S0-HT1; e.g. Lifedrinker's hit-trigger heal).

    Canonical, not a combat-local counter: Hit Dice outlive the encounter and
    are restored by rests.  The event carries the before/after counts so the
    ledger itself refuses a replay or a forged jump.
    """

    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        raise EventBatchError("only player/companion hit dice are canonical")
    character = canonical_actor_character(snapshot, kind, raw_id)
    resources = character.setdefault("resources", {})
    hit_dice = resources.get("hit_dice")
    if not isinstance(hit_dice, dict):
        raise EventBatchError("hit dice are not initialized")
    die = str(event.get("die") or "")
    sides = int(die[1:]) if die.startswith("d") and die[1:].isdigit() else 0
    if sides <= 0:
        raise EventBatchError("hit die is invalid")
    current = int(hit_dice.get(die, 0) or 0)
    before = event.get("before_count")
    if (
        current < 1
        or isinstance(before, bool) or not isinstance(before, int)
        or before != current
    ):
        raise EventBatchError("hit die is already spent")
    after = event.get("after_count")
    if (
        isinstance(after, bool) or not isinstance(after, int)
        or after != current - 1
    ):
        raise EventBatchError("hit die spend must decrement by one")
    roll = event.get("roll")
    if isinstance(roll, bool) or not isinstance(roll, int) or not 1 <= roll <= sides:
        raise EventBatchError("hit die roll is out of range")
    hit_dice[die] = after


def _reduce_font_slot_spent(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 临时槽是普通槽表之外的一栏，所以它有自己的事件：一个槽位
    # 事件只能扣一处，否则同一笔施法会同时吃临时槽和普通槽。
    combat = snapshot["ruleset_state"]["combat"]
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        raise EventBatchError("only player/companion spell slots are canonical")
    character = canonical_actor_character(snapshot, kind, raw_id)
    block = character["spellcasting"]["class"]
    stored = block.get("font_slots")
    if not isinstance(stored, dict):
        raise EventBatchError("font slots are not initialized")
    level = str(event["slot_level"])
    remaining = stored.get(level)
    if not isinstance(remaining, int) or isinstance(remaining, bool) or remaining < 1:
        raise EventBatchError("temporary spell slot is already spent")
    if remaining == 1:
        # 用完即删：留下的 0 会被读成"还有一个空槽"，也再没人需要它。
        stored.pop(level)
    else:
        stored[level] = remaining - 1
    if not event.get("exchange") and combat["economy"].get("actor_id") == event["actor_id"]:
        combat["economy"]["slot_spell_cast"] = True


def _reduce_font_slot_created(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        raise EventBatchError("only player/companion spell slots are canonical")
    character = canonical_actor_character(snapshot, kind, raw_id)
    block = character["spellcasting"]["class"]
    level = int(event["slot_level"])
    # 这里只守"全局合理上限"（法术位最高 9 环）。各能力自己的上限由
    # 各自的 planner 守：F6 只到 5 环，Nature Magician 到 8 环（2N）。
    # 用 F6 的 5 环常量卡这里，会把德鲁伊 20 级的 6/8 环临时槽拒掉。
    if not 1 <= level <= MAX_TEMPORARY_SLOT_LEVEL:
        # 伪造的高环临时槽在这里就死掉，不等它去骗过施法校验。
        raise EventBatchError("temporary spell slot level is illegal")
    stored = block.get("font_slots")
    if not isinstance(stored, dict):
        stored = {}
        block["font_slots"] = stored
    key = str(level)
    stored[key] = int(stored.get(key, 0) or 0) + 1


def _reduce_feat_spell_free_cast_spent(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        raise EventBatchError("only player/companion feat spells are canonical")
    try:
        apply_free_cast_cost(canonical_actor_character(snapshot, kind, raw_id), event)
    except ValueError as exc:
        raise EventBatchError(str(exc)) from exc


def _reduce_free_cast_spent(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        raise EventBatchError("only player/companion free casts are canonical")
    try:
        apply_free_cast_cost(canonical_actor_character(snapshot, kind, raw_id), event)
    except ValueError as exc:
        raise EventBatchError(str(exc)) from exc


def _reduce_hit_die_spent(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    """Spend one canonical Hit Point Die in combat (S0-F34d hit-choice heal).

    The count check makes a replay or a forged event fail closed: the batch's
    ``before_count`` must be the live count, and one event spends exactly one
    die.  Anything else raises and ``apply_batch`` rolls the whole batch back.
    """

    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        raise EventBatchError("only player/companion Hit Point Dice are canonical")
    resources = canonical_actor_character(snapshot, kind, raw_id)["resources"]
    hit_dice = resources.get("hit_dice")
    if not isinstance(hit_dice, dict):
        raise EventBatchError("character hit dice are missing")
    die = str(event.get("die") or "")
    if die not in hit_dice:
        raise EventBatchError(f"character has no {die} Hit Point Die")
    current = int(hit_dice[die] or 0)
    before = event.get("before_count")
    after = event.get("after_count")
    if isinstance(before, bool) or not isinstance(before, int) or before != current:
        raise EventBatchError("Hit Point Die count does not match the spend")
    if isinstance(after, bool) or not isinstance(after, int) or after != before - 1 or after < 0:
        raise EventBatchError("a Hit Point Die spend must consume exactly one die")
    roll = event.get("roll")
    sides = int(die[1:]) if die[:1] == "d" and die[1:].isdigit() else 0
    if (
        isinstance(roll, bool)
        or not isinstance(roll, int)
        or sides <= 0
        or not 1 <= roll <= sides
    ):
        raise EventBatchError("Hit Point Die roll is invalid")
    hit_dice[die] = after


def _reduce_pact_weapon_bound(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    """Write the bond onto the canonical character.

    Canonical, not the live sheet: the bond outlives a rest and a level up, and
    the combat reducer is already writing canonical actors.  The ref is checked
    here as well as at intent time because a replayed ledger is a second way in.
    """

    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind != "player":
        raise EventBatchError("only a player can bond a pact weapon")
    try:
        ref, instance_id = resolve_item_event_target(
            canonical_actor_character(snapshot, kind, raw_id),
            event.get("item_ref"), event.get("instance_id"),
        )
    except ItemTargetError as exc:
        raise EventBatchError(str(exc)) from None
    if not ref.startswith("item:"):
        raise EventBatchError("a pact weapon bond needs a canonical item ref")
    record_pact_weapon_bond(
        canonical_actor_character(snapshot, kind, raw_id), instance_id, ref,
    )


def _reduce_pact_weapon_conjured(
    snapshot: dict[str, Any], event: dict[str, Any], ctx: ReduceContext,
) -> None:
    """Mint the conjured weapon's identity and record its bond (S0-F34e).

    The ref is re-checked against the bundle's weapon table because a replayed
    ledger is a second way in; the instance id comes from the canonical counter
    so replaying the same persisted state produces the same id.
    """

    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind != "player":
        raise EventBatchError("only a player can conjure a pact weapon")
    ref, error = validate_conjure_event_ref(ctx.bundle, event.get("item_ref"))
    if error:
        raise EventBatchError(error)
    character = canonical_actor_character(snapshot, kind, raw_id)
    try:
        instance_id = mint_canonical_instance(character)
    except ItemTargetError as exc:
        raise EventBatchError(str(exc)) from None
    record_conjured_pact_weapon(character, instance_id, ref)


def _reduce_pact_weapon_ended(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    """Drop the bond.  Idempotent: an audit event for an already-clear bond is a no-op."""

    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        return
    clear_pact_weapon(canonical_actor_character(snapshot, kind, raw_id))


RESOURCE_HANDLERS: dict[str, EventHandler] = {
    "dnd2024.pact_weapon.bound": _reduce_pact_weapon_bound,
    "dnd2024.pact_weapon.conjured": _reduce_pact_weapon_conjured,
    "dnd2024.pact_weapon.ended": _reduce_pact_weapon_ended,
    "dnd2024.heroic_inspiration.changed": _reduce_heroic_inspiration_changed,
    "dnd2024.heroic_inspiration.spent": _reduce_heroic_inspiration_spent,
    **{event_type: _reduce_item_event for event_type in _ITEM_EVENT_FIELDS},
    "dnd2024.action.used": _reduce_enemy_action_used,
    "dnd2024.legendary_resistance.spent": _reduce_legendary_resistance_spent,
    "dnd2024.action.recharge_rolled": _reduce_action_recharge_rolled,
    "dnd2024.ability_rule.used": _reduce_ability_rule_used,
    "dnd2024.ability_rule.reset": _reduce_ability_rule_reset,
    "dnd2024.ability_rule.recharge_rolled": _reduce_ability_rule_recharge_rolled,
    "dnd2024.feature.used": _reduce_feature_used,
    "dnd2024.feature_usage.changed": _reduce_feature_usage_changed,
    "dnd2024.feature_usage.restored": _reduce_feature_usage_restored,
    "dnd2024.feature_state.set": _reduce_feature_state_set,
    "dnd2024.class_resource.restored": _reduce_class_resource_restored,
    "dnd2024.class_resource.spent": _reduce_class_resource_spent,
    "dnd2024.bardic.granted": _reduce_bardic_granted,
    "dnd2024.bardic.consumed": _reduce_bardic_consumed,
    "dnd2024.class_resource.refunded": _reduce_class_resource_refunded,
    "dnd2024.class_resource.refilled": _reduce_class_resource_refilled,
    "dnd2024.hit_die.spent": _reduce_hit_die_spent,
    "dnd2024.spell.slot_spent": _reduce_spell_slot_spent,
    "dnd2024.spell.font_slot_spent": _reduce_font_slot_spent,
    "dnd2024.spell.font_slot_created": _reduce_font_slot_created,
    "dnd2024.feat_spell.free_cast_spent": _reduce_feat_spell_free_cast_spent,
    "dnd2024.free_cast.spent": _reduce_free_cast_spent,
    "dnd2024.hit_die.spent": _reduce_hit_die_spent,
}

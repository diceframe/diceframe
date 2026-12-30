"""Turn action economy, weapon grip, attack ledgers, and turn-flag reducers."""

from __future__ import annotations

from typing import Any

from src.rulesets.events import EventBatchError

from .attack_budget import (
    open_attack_budget,
    spend_attack_budget,
    starts_new_attack_budget,
)
from .reducer_common import EventHandler, ReduceContext

# 只有行动经济池可以被特性追加；其余 economy 字段（actor_id/speed/...）不是资源。
_GRANTABLE_ECONOMY = frozenset({
    "action", "bonus_action", "reaction", "movement", "surge_action",
})
# economy.granted 的 flags 是引擎内部记账（如 action_surge_used 的「每回合
# 一次」），不是向 economy 任意写字段的通道；未知 flag fail closed。
_GRANTABLE_FLAGS = frozenset({"action_surge_used", "fleet_step_available"})


def _reduce_weapon_swapped(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 拔/收一次武器：事件携带换手后的完整握持，归约只负责落地。
    # 它随这场战斗生灭，绝不写回角色卡的 equipment。
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    hands = combat.setdefault("hands", {})
    hands[actor_id] = {
        "left": event.get("left"), "right": event.get("right"),
    }


def _reduce_action_spent(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    resource = str(event["resource"])
    current = int(combat["economy"].get(resource, 0) or 0)
    amount = int(event.get("amount", 1) or 1)
    if current < amount:
        raise EventBatchError(f"combat resource is already spent: {resource}")
    combat["economy"][resource] = current - amount


def _reduce_economy_granted(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    economy = combat["economy"]
    if str(event["actor_id"]) != str(economy.get("actor_id") or ""):
        raise EventBatchError("economy grants belong to the current actor")
    grants = event.get("grants") or {}
    flags = event.get("flags") or {}
    if not isinstance(grants, dict) or not isinstance(flags, dict):
        raise EventBatchError("economy grant payload is invalid")
    for key, amount in grants.items():
        if str(key) not in _GRANTABLE_ECONOMY:
            raise EventBatchError(f"economy grant key is unknown: {key}")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
            raise EventBatchError("economy grant amount is invalid")
        economy[str(key)] = int(economy.get(str(key), 0) or 0) + amount
    for key, value in flags.items():
        if str(key) not in _GRANTABLE_FLAGS:
            raise EventBatchError(f"economy grant flag is unknown: {key}")
        economy[str(key)] = value


def _reduce_turn_window_closed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 窗口是"此刻允许支付"的记号，关掉它是幂等的：重复关闭、或在
    # 已经换了行动者的经济上关闭，都不能顺手改别的字段。
    combat = snapshot["ruleset_state"]["combat"]
    economy = combat.get("economy") or {}
    window = economy.get("turn_start_window")
    if isinstance(window, dict) and str(window.get("actor_id") or "") == str(
        event.get("actor_id") or ""
    ):
        economy.pop("turn_start_window", None)


def _reduce_metamagic_applied(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 记录发生在哪一次施法上：审计需要"这个法术被改了哪几处"，
    # 而不是只有一条扣点流水。
    combat = snapshot["ruleset_state"]["combat"]
    if "quickened_spell" in (event.get("options") or []):
        combat.setdefault("economy", {})["quickened_cast"] = True
    combat.setdefault("metamagic_log", []).append({
        "actor_id": str(event["actor_id"]),
        "options": [str(item) for item in event.get("options") or []],
        "cost": int(event.get("cost", 0) or 0),
    })


def _reduce_metamagic_free_used(
    snapshot: dict[str, Any], _event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # Apotheosis 的免费额度每回合一次：标记跟着当前回合清。
    snapshot["ruleset_state"]["combat"]["economy"]["free_metamagic_used"] = True


def _reduce_capability_used(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 声明了 once_per_turn 的能力记一笔"本回合已用"。存在 economy 里：
    # 换回合时整份 economy 被新的替换，标记随之消失，不需要额外清理。
    combat = snapshot["ruleset_state"]["combat"]
    used = combat["economy"].setdefault("capabilities_used", [])
    capability_id = str(event["capability_id"])
    if capability_id not in used:
        used.append(capability_id)


def _reduce_attack_spent(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    economy = combat["economy"]
    # Nick：这次追加攻击由 Attack action 承担，两个额度都不扣。
    # 用显式标记而不是空 resource —— 空串在成本事件里的含义是
    # "让引擎决定扣哪个"，两者不能共用一个值。额度不扣，但账本照记：
    # "本回合用过哪把 Light 武器"与"Nick 额度用掉了"都要从这一条得出。
    free = bool(event.get("free"))
    resource = str(event.get("resource") or "action")
    # Bonus Action 的攻击（Light 追加攻击、附赠攻击能力）不走
    # ``attacks_remaining``：那份额度只属于 Attack action，借给它等于
    # 白送一次行动。
    if event.get("weapon_ref") or event.get("cleave_extra"):
        # 下一次 check.resolved{kind: attack} 会把它并进 attack_history。
        combat["pending_attack_weapon"] = {
            "actor_id": str(event["actor_id"]),
            "weapon_ref": str(event.get("weapon_ref") or ""),
            "round": int(combat.get("round", 0) or 0),
            "turn_index": int(combat.get("turn_index", 0) or 0),
        }
    if event.get("cleave_extra"):
        granted = combat.setdefault("granted_attacks", {})
        actor_key = str(event["actor_id"])
        this_round = int(combat.get("round", 0) or 0)
        this_turn = int(combat.get("turn_index", 0) or 0)
        entry = granted.get(actor_key)
        if (
            not isinstance(entry, dict)
            or int(entry.get("round", -1)) != this_round
            or int(entry.get("turn_index", -1)) != this_turn
        ):
            entry = {"round": this_round, "turn_index": this_turn}
            granted[actor_key] = entry
        entry["cleave"] = True
    if free:
        pass
    elif resource == "bonus_action" or starts_new_attack_budget(economy, resource):
        if int(economy.get(resource, 0) or 0) < 1:
            raise EventBatchError(
                "Bonus Action is already spent"
                if resource == "bonus_action"
                else "Attack action is already spent"
            )
        economy[resource] -= 1
        if resource != "bonus_action":
            # 支付选择由 resolution 的单一入口决定：Action Surge 的
            # surge_action 优先，普通 action 才轮到。一笔不是 ``action``
            # 的付款（即 surge_action）开的是**新的** Attack action 额度，
            # 不能接着花上一个 action 剩下的次数——否则 surge_action 不扣、
            # 新额度不开，契约武器还会少打一下。
            # 开额度同时回答"其中多少只能用契约武器花"（Thirsting/Devouring）：
            # 两个计数一起落下，否则第一击之后那份额度就再也认不出来。
            spent_from = open_attack_budget(
                int(event["attacks_per_action"]),
                int(event.get("pact_attacks_per_action") or 0),
                pact_weapon=bool(event.get("pact_weapon")),
            )
            economy["attacks_remaining"], economy["pact_attacks_remaining"] = spent_from
    else:
        spent = spend_attack_budget(economy, pact_weapon=bool(event.get("pact_weapon")))
        if spent is None:
            # 校验层应当先拒；走到这里说明两个读点对同一份额度给出了不同答案。
            raise EventBatchError(
                "the attacks left in this action are for the pact weapon only"
            )
        economy["attacks_remaining"], economy["pact_attacks_remaining"] = spent
    if event.get("light_weapon"):
        # Light 追加攻击的准入要回答的是"本回合有没有用**另一把** Light
        # 武器攻击过"，参照点是触发它的那一次攻击，不是"另一只手拿了
        # 什么"。所以账本记武器引用，并按回合标识重建；列表保留重复项
        # （同一把武器打两次仍是同一个参照点，不会变出第二个）。
        actor_key = str(event["actor_id"])
        ledger = combat.setdefault("light_attacks", {})
        record = ledger.get(actor_key)
        this_round = int(combat.get("round", 0) or 0)
        this_turn = int(combat.get("turn_index", 0) or 0)
        if (
            not isinstance(record, dict)
            or int(record.get("round", -1)) != this_round
            or int(record.get("turn_index", -1)) != this_turn
        ):
            record = {
                "round": this_round,
                "turn_index": this_turn,
                "weapon_refs": [],
            }
            ledger[actor_key] = record
        weapon_ref = str(event.get("weapon_ref") or "")
        if weapon_ref:
            record.setdefault("weapon_refs", []).append(weapon_ref)
        if event.get("nick_extra"):
            # Nick 的额度记在同一个回合账本里：记录本就按
            # (round, turn_index) 重建，所以下个回合自动复位。
            record["nick_used"] = True
    if event.get("loading_weapon"):
        # "每次 action/Bonus/Reaction 只能射一发"：窗口用支付它的经济
        # 池标识，所以同一窗口里的第二发会被校验拒绝，换一个窗口
        # （Bonus Action / Action Surge）仍然合法。
        combat.setdefault("loading_shots", {})[
            str(event["actor_id"])
        ] = {
            "round": int(combat.get("round", 0) or 0),
            "turn_index": int(combat.get("turn_index", 0) or 0),
            "window": resource,
        }


def _reduce_attack_roll_recorded(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # Reckless Attack 的窗口是"本回合第一次攻击检定"，所以要按
    # actor + round + turn_index 记一个计数。跨回合不做显式清零：
    # 回合标识变了就等于归零，和 feature_usage 的记账方式一致。
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    round_index = int(event["round"])
    turn_index = int(event["turn_index"])
    ledger = combat.setdefault("attack_rolls", {})
    if not isinstance(ledger, dict):
        raise EventBatchError("attack roll ledger is invalid")
    record = ledger.get(actor_id)
    if (
        not isinstance(record, dict)
        or int(record.get("round", -1)) != round_index
        or int(record.get("turn_index", -1)) != turn_index
    ):
        ledger[actor_id] = {
            "round": round_index, "turn_index": turn_index, "count": 1,
        }
        return
    record["count"] = int(record.get("count", 0) or 0) + 1


def _reduce_attack_mark_set(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 目标绑定的攻击状态（Studied Attacks）：按 actor -> kind -> target
    # 存放，同一 actor 对同一目标只有一份，重复建立就地覆盖而不是叠加。
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    kind = str(event["kind"])
    target_id = str(event["target_id"])
    marks = combat.setdefault("attack_marks", {})
    if not isinstance(marks, dict):
        raise EventBatchError("attack marks are invalid")
    per_kind = marks.setdefault(kind, {})
    if not isinstance(per_kind, dict):
        raise EventBatchError("attack marks are invalid")
    per_actor = per_kind.setdefault(actor_id, {})
    if not isinstance(per_actor, dict):
        raise EventBatchError("attack marks are invalid")
    per_actor[target_id] = {
        "turns_remaining": int(event.get("turns_remaining", 1) or 0),
        "expiry": str(event.get("expiry") or ""),
        "round": int(combat.get("round", 0)),
        "turn_index": int(combat.get("turn_index", 0)),
    }


def _reduce_attack_mark_cleared(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    kind = str(event["kind"])
    target_id = str(event["target_id"])
    marks = combat.get("attack_marks")
    per_kind = marks.get(kind) if isinstance(marks, dict) else None
    per_actor = per_kind.get(actor_id) if isinstance(per_kind, dict) else None
    if isinstance(per_actor, dict):
        per_actor.pop(target_id, None)


def _current_granted_entry(combat: dict[str, Any], actor_id: str) -> dict[str, Any]:
    granted = combat.setdefault("granted_attacks", {})
    round_index = int(combat.get("round", 0) or 0)
    turn_index = int(combat.get("turn_index", 0) or 0)
    entry = granted.get(actor_id)
    if (
        not isinstance(entry, dict)
        or int(entry.get("round", -1)) != round_index
        or int(entry.get("turn_index", -1)) != turn_index
    ):
        entry = {"round": round_index, "turn_index": turn_index}
        granted[actor_id] = entry
    return entry


def _reduce_trigger_armed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    trigger = str(event["trigger"])
    triggers = combat.setdefault("armed_triggers", {}).setdefault(actor_id, {})
    triggers[trigger] = {
        "round": int(combat.get("round", 0) or 0),
        "turn_index": int(combat.get("turn_index", 0) or 0),
    }


def _reduce_trigger_consumed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    trigger = str(event["trigger"])
    armed = combat.get("armed_triggers") or {}
    triggers = armed.get(actor_id)
    if not isinstance(triggers, dict) or trigger not in triggers:
        raise EventBatchError("trigger is not armed")
    triggers.pop(trigger, None)
    if not triggers:
        armed.pop(actor_id, None)


def _reduce_attack_granted(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    entry = _current_granted_entry(combat, str(event["actor_id"]))
    free = entry.get("free")
    if not isinstance(free, list):
        free = []
        entry["free"] = free
    grant: dict[str, Any] = {
        "attack_id": str(event.get("attack_id") or ""),
        "source": str(event.get("source") or ""),
    }
    if event.get("target_id"):
        grant["target_id"] = str(event["target_id"])
    free.append(grant)


def _reduce_attack_grant_used(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event.get("actor_id") or "")
    entry = (combat.get("granted_attacks") or {}).get(actor_id)
    if (
        not isinstance(entry, dict)
        or int(entry.get("round", -1)) != int(combat.get("round", 0) or 0)
        or int(entry.get("turn_index", -1)) != int(combat.get("turn_index", 0) or 0)
    ):
        raise EventBatchError("no granted attack is available")
    free = entry.get("free")
    if not isinstance(free, list):
        raise EventBatchError("no granted attack is available")
    attack_id = str(event.get("attack_id") or "")
    target_id = str(event.get("target_id") or "")
    for index, grant in enumerate(free):
        if not isinstance(grant, dict):
            continue
        if str(grant.get("attack_id") or "") != attack_id:
            continue
        locked = str(grant.get("target_id") or "")
        if locked and locked != target_id:
            continue
        free.pop(index)
        break
    else:
        raise EventBatchError("no granted attack is available")
    if not free:
        entry.pop("free", None)


ECONOMY_HANDLERS: dict[str, EventHandler] = {
    "dnd2024.weapon.swapped": _reduce_weapon_swapped,
    "dnd2024.action.spent": _reduce_action_spent,
    "dnd2024.economy.granted": _reduce_economy_granted,
    "dnd2024.turn_window.closed": _reduce_turn_window_closed,
    "dnd2024.metamagic.applied": _reduce_metamagic_applied,
    "dnd2024.metamagic.free_used": _reduce_metamagic_free_used,
    "dnd2024.capability.used": _reduce_capability_used,
    "dnd2024.attack.spent": _reduce_attack_spent,
    "dnd2024.attack_roll.recorded": _reduce_attack_roll_recorded,
    "dnd2024.attack_mark.set": _reduce_attack_mark_set,
    "dnd2024.attack_mark.cleared": _reduce_attack_mark_cleared,
    "dnd2024.attack.granted": _reduce_attack_granted,
    "dnd2024.attack.grant_used": _reduce_attack_grant_used,
    "dnd2024.trigger.armed": _reduce_trigger_armed,
    "dnd2024.trigger.consumed": _reduce_trigger_consumed,
}

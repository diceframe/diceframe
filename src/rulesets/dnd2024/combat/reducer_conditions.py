"""Conditions, concentration, long-lived effects, and shape-shift reducers."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.rulesets.dnd2024.spells.feat_spells import concentration_holder
from src.rulesets.events import EventBatchError

from .primitives import (
    actor_kind as _actor_kind,
    linked_grapple_condition_codes,
    prefer_condition_meta,
)
from src.rulesets.dnd2024.features.resources import effective_character_size
from .footprints import space_available
from .spatial import fits_board, footprint_for_size, is_grid
from .attachments import release_attachments
from .swallows import mark_swallows_down
from .check_modes import condition_flags
from .reducer_common import (
    EventHandler,
    ReduceContext,
    canonical_actor_character,
    condition_registry,
    release_grapples_of,
)
from .reducer_scene_objects import record_remains_on_death
from .revive_window import death_condition
from .reducer_summons import dismiss_owned


def _reduce_long_effect(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 与形态同层：角色级状态，跨战斗、跨存档。战斗结束会清掉按回合
    # 计时的条件，所以"10 分钟""1 小时"这类事实必须住在这里。
    event_type = str(event["type"])
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind != "player" or raw_id not in snapshot["characters"]:
        raise EventBatchError(
            "only an existing player can hold a long-lived effect"
        )
    character = snapshot["characters"][raw_id]
    effect_id = str(event.get("effect_id") or "")
    if not effect_id:
        raise EventBatchError(f"{event_type} needs an effect id")
    effects = character.setdefault("long_effects", {})
    if event_type == "dnd2024.long_effect.ended":
        removed = effects.pop(effect_id, None)
        if not effects:
            character.pop("long_effects", None)
        detail = removed.get("detail") if isinstance(removed, dict) else None
        if isinstance(detail, dict) and detail.get("size"):
            _sync_size_footprint(
                snapshot, str(event["actor_id"]),
                effective_character_size(character),
            )
        return
    payload = event.get("effect") or {}
    if not isinstance(payload, dict) or not payload:
        raise EventBatchError(
            "long_effect.applied needs an effect payload"
        )
    if "expires_at" not in payload:
        raise EventBatchError(
            "long_effect.applied needs an expires_at (int or null)"
        )
    expires = payload.get("expires_at")
    if expires is None:
        # 永久效果必须自带显式的时长标记：单写 null 会让一份漏填时长的
        # 载荷悄悄变成永不结束的效果。
        if payload.get("duration") not in {"until_dispelled", "permanent"}:
            raise EventBatchError(
                "a permanent long_effect needs duration until_dispelled or permanent"
            )
    elif isinstance(expires, bool) or not isinstance(expires, int):
        # 非整数的到期时间会让 _expired 永远判"未过期"，
        # 效果就此永生。宁可拒绝一个形状不对的载荷。
        raise EventBatchError(
            "long_effect.applied needs an integer expires_at or null"
        )
    if "visibility" in payload and payload.get("visibility") not in {"public", "gm"}:
        raise EventBatchError("long_effect.applied visibility must be public or gm")
    if "kind" in payload and not isinstance(payload.get("kind"), str):
        raise EventBatchError("long_effect.applied kind must be a string")
    if "source" in payload and not isinstance(payload.get("source"), dict):
        raise EventBatchError("long_effect.applied source must be an object")
    if not isinstance(effects, dict):
        raise EventBatchError("long_effects is not an object")
    existing = effects.get(effect_id)
    if isinstance(existing, dict):
        # 重放同一条 applied 不能续期：到期时间只能由新的、更晚的
        # 施加推进，否则回放历史事件就能让效果原地续命。永久条目也不能
        # 被任何 applied 覆盖——只有有限到期可以显式推进为永久。
        if "expires_at" in existing:
            previous = existing.get("expires_at")
            if previous is None:
                return
            if (
                isinstance(previous, int)
                and not isinstance(previous, bool)
                and expires is not None
                and expires <= previous
            ):
                return
    effects[effect_id] = dict(payload)
    detail = payload.get("detail")
    if isinstance(detail, dict) and detail.get("size"):
        _sync_size_footprint(snapshot, str(event["actor_id"]), str(detail["size"]))


def _sync_size_footprint(
    snapshot: dict[str, Any], actor_id: str, size: str,
) -> None:
    """Keep a player's grid footprint in step with an active size effect."""

    combat = snapshot["ruleset_state"]["combat"]
    if not is_grid(combat):
        return
    positions = combat.get("spatial_position")
    position = positions.get(actor_id) if isinstance(positions, dict) else None
    if not isinstance(position, dict):
        return
    updated = {**position, "footprint": footprint_for_size(size)}
    if not space_available(combat, actor_id, updated):
        raise EventBatchError("the new form does not fit on the board")
    positions[actor_id] = updated


def _reduce_form_change(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 变形是**角色级**状态而不是战斗状态：Wild Shape 持续等级/2 小时，
    # 跨遭遇、跨存档。写进 combat 会在下一场战斗里凭空变回原形。
    event_type = str(event["type"])
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind == "player":
        if raw_id not in snapshot["characters"]:
            raise EventBatchError("only an existing player can change shape")
    elif kind != "companion":
        raise EventBatchError("only an existing player can change shape")
    # 形态落在 party 角色（player 与 companion）的 canonical 上：Polymorph 可
    # 以对伙伴施放，不能因为容器只认玩家就把它写成"没人变形"。
    character = canonical_actor_character(snapshot, kind, raw_id)
    forms = character.get("forms")
    if not isinstance(forms, dict):
        forms = {}
    if event_type == "dnd2024.form.reverted":
        # 只清 active：known 是角色级选择，清掉它等于让德鲁伊变回原形
        # 之后就"忘了"自己会变成哪些野兽，而长休才不会重新教他。
        forms.pop("active", None)
        if forms:
            character["forms"] = forms
        else:
            character.pop("forms", None)
        return
    payload = event.get("form") or {}
    if not isinstance(payload, dict) or not payload.get("form_ref"):
        raise EventBatchError("form.assumed needs a form payload")
    forms["active"] = dict(payload)
    character["forms"] = forms


def _reduce_enemy_form_change(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    """S0-MM9B：敌人的形态是**战斗内**状态。

    与 ``_reduce_form_change``（Wild Shape）形成对照：那条写角色卡、跨存档；
    这条写 ``combat["enemies"][id]["form"]``，下一次 ``combat.start`` 重建时消失。
    两者形状相同、容器不同——容器跟着所有者走，不是两套机制。
    """

    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    kind, raw_id = _actor_kind(actor_id)
    if kind != "enemy":
        raise EventBatchError("only an enemy can change form this way")
    enemy = (combat.get("enemies") or {}).get(raw_id)
    if not isinstance(enemy, dict):
        raise EventBatchError("enemy actor does not exist")
    payload = event.get("form")
    if payload is None:
        enemy.pop("form", None)
    else:
        if not isinstance(payload, dict) or not payload.get("form_id"):
            raise EventBatchError("form.changed needs a form payload")
        enemy["form"] = dict(payload)
    # 网格里体型决定占据格数。位置数据与区域投影是两条独立的事实，这里只改
    # 位置那一侧的 footprint；变回真身时也要恢复 stat block 的原始体型，
    # 越界要整批拒绝，不能把 token 夹到棋盘边上。
    if is_grid(combat):
        positions = combat.get("spatial_position")
        position = positions.get(actor_id) if isinstance(positions, dict) else None
        if isinstance(position, dict):
            target_size = (
                str(payload.get("size") or "")
                if payload is not None
                else str(enemy.get("size") or "")
            )
            updated = {**position, "footprint": footprint_for_size(target_size)}
            if not fits_board(combat["board"], updated):
                raise EventBatchError("the new form does not fit on the board")
            positions[actor_id] = updated


def _ends_grapple(condition_id: str, bundle: Any) -> bool:
    """S0-MM18：抓人者失去行动能力就松手——不止字面的 Incapacitated。

    ``implies_incapacitated`` 才是"这条状态让持有者失能"的定义（Stunned /
    Paralyzed / Unconscious / Petrified 都在注册表上），所以按注册表判，
    不逐个写条件名；死亡与击败是注册表之外的终局状态，显式认。
    """

    if condition_id in {"incapacitated", "dead", "defeated"}:
        return True
    flags = condition_flags(condition_registry(bundle), {condition_id: {}})
    return bool(flags.get("incapacitated"))


def _reduce_condition_applied(
    snapshot: dict[str, Any], event: dict[str, Any], ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    conditions = ctx.conditions_of(snapshot, combat, str(event["target_id"]))
    code = str(event["condition"])
    incoming = {
        key: deepcopy(value) for key, value in event.items()
        if key not in {"type", "target_id", "condition"}
    }
    # 条件表按状态码键控：多个来源（药剂/斗篷/戒指/躲藏）给同一条状态时，
    # 取更耐久的那份 meta，避免较弱来源覆盖掉仍在维持的结束条件。
    if code == "dead":
        # S0-SP revive：死亡时刻记在 dead 条件本身上，随复活一起清掉。再次
        # 施加同一条件不能把已有时间冲掉（prefer_condition_meta 会选较短的
        # 那份），也不能给旧存档里没有时间的死亡倒填一个当前时刻。
        previous = conditions.get("dead")
        previous_at = previous.get("died_at") if isinstance(previous, dict) else None
        if isinstance(previous_at, int) and not isinstance(previous_at, bool):
            incoming["died_at"] = previous_at
            previous_source = (
                previous.get("died_at_source") if isinstance(previous, dict) else None
            )
            if isinstance(previous_source, str) and previous_source:
                incoming["died_at_source"] = previous_source
        elif "dead" not in conditions:
            stamp = death_condition(snapshot, str(incoming.get("source") or ""))
            if "died_at" in stamp:
                incoming["died_at"] = stamp["died_at"]
    previous_grappled = conditions.get("grappled") if code == "grappled" else None
    conditions[code] = prefer_condition_meta(conditions.get(code), incoming)
    if code == "grappled" and isinstance(previous_grappled, Mapping):
        kept = conditions.get(code)
        kept_source = (
            str(kept.get("source_actor_id") or "") if isinstance(kept, Mapping) else ""
        )
        old_source = str(previous_grappled.get("source_actor_id") or "")
        if kept_source != old_source:
            # 单槽 grappled 被另一名抓人者接管：旧来源的 until_grapple_ends
            # 依附条件不能再挂着（否则挣脱新擒抱时按 source 匹配会漏掉它）。
            for dependent in linked_grapple_condition_codes(conditions, previous_grappled):
                conditions.pop(dependent, None)
    if _ends_grapple(code, ctx.bundle):
        # 抓人者失去行动能力就等于松手：Movable 是"抓人者带着它走"，
        # 没有抓人者就没有这条规则。受擒者的条件与账本一起清掉，
        # 否则它会永远挂着一个没人抓的 grappled。
        release_grapples_of(
            snapshot, combat, str(event["target_id"]), ctx.conditions_of,
        )
    if event["condition"] == "stable":
        kind, raw = _actor_kind(str(event["target_id"]))
        if kind == "player":
            snapshot["characters"][raw].setdefault("conditions", {})[
                "death_saves"
            ] = {"successes": 3, "failures": 0}
    if code in {"dead", "defeated"}:
        # S0-MM17：倒下的生物不再是附着者，也不再是宿主。
        release_attachments(combat, str(event["target_id"]))
        # S0-MM19：吞人者倒下后腹中猎物进入尸体脱出态（不再 Restrained），
        # 被吞者死亡则直接清掉它在别人腹中的记录。
        mark_swallows_down(
            snapshot, combat, str(event["target_id"]), ctx.conditions_of,
        )
        record_remains_on_death(
            snapshot, combat, ctx.bundle, str(event["target_id"]),
        )


def _reduce_condition_realigned(
    snapshot: dict[str, Any], event: dict[str, Any], ctx: ReduceContext,
) -> None:
    """Clamp an active condition's turn counter to the remaining world clock.

    Emitted by combat start: the condition survived the previous fight and the
    world clock moved on, so its printed counter overstates the time left.
    """

    combat = snapshot["ruleset_state"]["combat"]
    conditions = ctx.conditions_of(snapshot, combat, str(event["target_id"]))
    condition_id = str(event.get("condition") or "")
    meta = conditions.get(condition_id)
    if not isinstance(meta, dict):
        raise EventBatchError("a realigned condition must be active")
    turns = event.get("turns_remaining")
    if isinstance(turns, bool) or not isinstance(turns, int) or turns <= 0:
        raise EventBatchError(
            "a realigned condition needs a positive turns_remaining"
        )
    meta["turns_remaining"] = turns


def _reduce_condition_removed(
    snapshot: dict[str, Any], event: dict[str, Any], ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    condition_id = str(event.get("condition") or "")
    conditions = ctx.conditions_of(snapshot, combat, str(event["target_id"]))
    if condition_id == "grappled":
        # 复合状态：挂在这次擒抱上的条件与擒抱同生共死。事件流里通常已经
        # 带了它们的 condition.removed；这里再兜一层，旧事件/缺事件的回放
        # 也不会留下一条无主的 Restrained。
        # 目标失去 grappled 就没有可依附的擒抱了：清掉全部 until_grapple_ends
        # （不按 source 过滤——单槽可能被换过源，非擒抱来源不会用这个时长）。
        for code in linked_grapple_condition_codes(conditions, None):
            conditions.pop(code, None)
        (combat.get("grapples") or {}).pop(str(event["target_id"]), None)
    conditions.pop(str(event["condition"]), None)


def _reduce_condition_sustained(
    snapshot: dict[str, Any], event: dict[str, Any], ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    conditions = ctx.conditions_of(snapshot, combat, str(event["target_id"]))
    condition_id = str(event["condition"])
    if condition_id not in conditions:
        raise EventBatchError("sustained condition is not active")
    conditions[condition_id]["sustained_this_turn"] = True


def _reduce_concentration_started(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind == "enemy":
        combat = snapshot["ruleset_state"]["combat"]
        enemy = (combat.get("enemies") or {}).get(raw_id)
        if not isinstance(enemy, dict):
            raise EventBatchError("concentration needs an enemy actor")
        enemy["concentration"] = {
            "spell_ref": event["spell_ref"],
            "target_ids": deepcopy(event["target_ids"]),
        }
        return
    if kind in {"player", "companion"}:
        instance: dict[str, Any] = {
            "spell_ref": event["spell_ref"],
            "target_ids": deepcopy(event["target_ids"]),
        }
        # 只有把"唯一当前目标"写进实例，同一施法者"同时只有一个标记"
        # 才是数据形状：任何第二个标记都必须先覆盖这一条。
        if event.get("mark_target_id"):
            instance["mark_target_id"] = str(event["mark_target_id"])
        if event.get("mark_expires_hours") is not None:
            instance["mark_expires_hours"] = int(event["mark_expires_hours"])
        if event.get("extended"):
            instance["extended"] = True
        if event.get("adjudication_id"):
            instance["adjudication_id"] = str(event["adjudication_id"])
        concentration_holder(canonical_actor_character(snapshot, kind, raw_id))[
            "concentration"
        ] = instance


def _end_adjudication_long_effects(
    character: dict[str, Any], adjudication_id: str,
) -> None:
    """Drop long effects an adjudication cast applied under concentration."""

    effects = character.get("long_effects")
    if not isinstance(effects, dict):
        return
    for effect_id, effect in list(effects.items()):
        source = effect.get("source") if isinstance(effect, dict) else None
        if (
            isinstance(source, dict)
            and str(source.get("adjudication_id") or "") == adjudication_id
        ):
            effects.pop(effect_id, None)
    if not effects:
        character.pop("long_effects", None)


def _reduce_concentration_retargeted(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 转移只改目标：spell_ref 与剩余时长都留在原实例上，所以它不是
    # 一次新的专注，也不会被写成第二个实例。
    kind, raw_id = _actor_kind(str(event["actor_id"]))
    if kind not in {"player", "companion"}:
        return
    holder = concentration_holder(canonical_actor_character(snapshot, kind, raw_id))
    instance = holder.get("concentration")
    if not isinstance(instance, dict):
        raise EventBatchError("no concentration instance to retarget")
    if str(instance.get("spell_ref") or "") != str(event["spell_ref"]):
        raise EventBatchError("the concentration instance holds another spell")
    if not instance.get("mark_target_id"):
        raise EventBatchError("the concentration instance is not a mark")
    instance["mark_target_id"] = str(event["target_id"])
    # 标记法术的 target_ids 与 mark_target_id 是同一件事的两种写法；
    # 一个写入点同时更新两者，才不会出现"标已转移、目标列表还停在
    # 上一只生物"的实例。
    instance["target_ids"] = [str(event["target_id"])]


def _reduce_concentration_ended(
    snapshot: dict[str, Any], event: dict[str, Any], ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    owner = str(event["actor_id"])
    zones = combat.get("zones") or {}
    # 专注断裂删区域是状态事实（这条事件已经进了流，重放一致）；不发
    # `zone.removed`，也不记账到只写不读的 `expired_zones`。
    for zone_id, zone in list(zones.items()):
        if str(zone.get("caster_id") or "") == owner and zone.get("concentration"):
            zones.pop(zone_id, None)
    # 造物与专注区域同生共死：造物记录带 `concentration` 时也随专注结束消失。
    constructs = combat.get("constructs") or {}
    if isinstance(constructs, dict):
        for construct_id, construct in list(constructs.items()):
            if (
                isinstance(construct, dict)
                and str(construct.get("caster_id") or "") == owner
                and construct.get("concentration")
            ):
                constructs.pop(construct_id, None)
    kind, raw_id = _actor_kind(owner)
    if kind == "enemy":
        enemy = (combat.get("enemies") or {}).get(raw_id)
        if isinstance(enemy, dict):
            enemy["concentration"] = None
    elif kind in {"player", "companion"}:
        character = canonical_actor_character(snapshot, kind, raw_id)
        holder = concentration_holder(character)
        active = holder.get("concentration")
        if isinstance(active, dict) and active.get("adjudication_id"):
            from ..field.facts import end_adjudication_scene_facts
            from ..field.world_effects import end_adjudication_world_effects

            adjudication_id = str(active["adjudication_id"])
            _end_adjudication_long_effects(character, adjudication_id)
            end_adjudication_scene_facts(snapshot, adjudication_id)
            end_adjudication_world_effects(
                snapshot, adjudication_id, reason="concentration_ended",
                expired=str(event.get("reason") or "") in {"duration expired", "expired"},
            )
        holder["concentration"] = None
    ctx.remove_concentration_conditions(snapshot, combat, owner)
    # 专注结束即回原形：形态的来源（`source_actor_id`）记在 active 上，所以
    # 回滚也在这里按来源扫一遍，而不是靠事件流再补一条（旧存档 / 多来源同批
    # 结束都能覆盖）。只清 active，保留 known 等角色级选择。
    party_characters = list((snapshot.get("characters") or {}).values())
    companions = (
        ((snapshot.get("ruleset_state") or {}).get("party") or {}).get("companions") or {}
    )
    party_characters.extend(
        companion.get("ruleset_character")
        for companion in companions.values()
        if isinstance(companion, dict)
        and isinstance(companion.get("ruleset_character"), dict)
    )
    for character in party_characters:
        forms = character.get("forms")
        active = forms.get("active") if isinstance(forms, dict) else None
        if not isinstance(active, dict):
            continue
        if str(active.get("source_actor_id") or "") != owner:
            continue
        forms.pop("active", None)
        if not forms:
            character.pop("forms", None)
    dismiss_owned(snapshot, combat, owner, "spell_end")


def _reduce_character_death_time_set(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    """GM ruling: stamp an unknown death time onto an already-dead player."""

    kind, raw_id = _actor_kind(str(event.get("target_id") or ""))
    if kind != "player" or raw_id not in snapshot["characters"]:
        raise EventBatchError("death time target must be an existing player")
    character = snapshot["characters"][raw_id]
    conditions = character.get("conditions")
    dead = conditions.get("dead") if isinstance(conditions, dict) else None
    if not isinstance(dead, dict):
        raise EventBatchError("death time target must be dead")
    died_at = event.get("died_at")
    if isinstance(died_at, bool) or not isinstance(died_at, int):
        raise EventBatchError("death time event needs an integer died_at")
    existing = dead.get("died_at")
    if isinstance(existing, int) and not isinstance(existing, bool):
        raise EventBatchError("the target's death time is already recorded")
    dead["died_at"] = died_at
    dead["died_at_source"] = "gm"


CONDITION_HANDLERS: dict[str, EventHandler] = {
    "dnd2024.long_effect.applied": _reduce_long_effect,
    "dnd2024.long_effect.ended": _reduce_long_effect,
    "dnd2024.form.assumed": _reduce_form_change,
    "dnd2024.form.changed": _reduce_enemy_form_change,
    "dnd2024.form.reverted": _reduce_form_change,
    "condition.applied": _reduce_condition_applied,
    "dnd2024.character.death_time_set": _reduce_character_death_time_set,
    "dnd2024.condition.realigned": _reduce_condition_realigned,
    "condition.removed": _reduce_condition_removed,
    "dnd2024.condition.sustained": _reduce_condition_sustained,
    "dnd2024.concentration.started": _reduce_concentration_started,
    "dnd2024.concentration.retargeted": _reduce_concentration_retargeted,
    "dnd2024.concentration.ended": _reduce_concentration_ended,
}

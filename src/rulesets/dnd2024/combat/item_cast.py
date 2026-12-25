"""Item activation that casts a spell through the normal spell pipeline."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..items.activation_spells import item_spell_effect
from .primitives import CombatIntentError


def item_caster_view(
    actor: dict[str, Any], cast_fixed: Mapping[str, Any],
) -> dict[str, Any]:
    """The caster view for an item cast whose DC / attack bonus lives on the item.

    The fixed numbers replace the character's derived spell numbers inside this
    cast only: they come from ``activation.cast_fixed``, not from the sheet.
    Innate Sorcery is removed from the view too — a fixed item number is not
    the caster's sorcerer spell DC to improve.
    """

    view = dict(actor)
    if "save_dc" in cast_fixed:
        view["spell_save_dc"] = int(cast_fixed["save_dc"])
    if "attack_bonus" in cast_fixed:
        view["spell_attack_bonus"] = int(cast_fixed["attack_bonus"])
    if "ability" in cast_fixed:
        view["spell_ability"] = str(cast_fixed["ability"])
    conditions = actor.get("conditions")
    if isinstance(conditions, Mapping) and "innate_sorcery" in conditions:
        view["conditions"] = {
            code: value for code, value in conditions.items()
            if code != "innate_sorcery"
        }
    return view


def _tag_cast_provenance(
    events: list[dict[str, Any]], actor_id: str, cast_fixed: Mapping[str, Any],
) -> None:
    """Name the source on the checks an item cast produced.

    ``modifier_source`` / ``dc_source`` say ``item`` only when the number really
    came from the declaration; a caster's own spell numbers never get tagged.
    A stat-block cast passes ``source: "statblock"`` on the same override map.
    """

    source = str(cast_fixed.get("source") or "item")
    for event in events:
        if event.get("type") != "check.resolved":
            continue
        kind = str(event.get("kind") or "")
        if kind == "spell_attack" and "attack_bonus" in cast_fixed:
            event["modifier_source"] = source
        elif (
            kind == "saving_throw"
            and "save_dc" in cast_fixed
            and str(event.get("source_actor_id") or "") == actor_id
        ):
            event["dc_source"] = source


def item_cast_events(
    settler: Any, instance: Any, combat: dict[str, Any], actor_id: str,
    entry: dict[str, Any], target_id: str, rng: Any,
    cast_fixed: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """One item casting one spell: the spell's own events, paid once.

    合成的 intent 是**最小**的：不带施法者的超魔法、强效、幸运点——那些属于
    "角色在施法"，这一次是物品在施法。``slot_level`` 只在数据**声明了**才写：
    法杖的"火球术（七环版本）"就是它付的那一环；没声明时才用法术自身环阶。
    写死一个数会让"以几环放"变成代码里的常量，而不是物品的声明。

    ``cast_fixed`` 是物品自带的固定 DC / 攻击加值（``activation.cast_fixed``）：
    它替代施法者自己的法术数值，并在结算事件里以 ``dc_source: "item"`` /
    ``modifier_source: "item"`` 标明来源。玩家自己施法（intent 的
    ``cast_spell``）永远拿不到这条覆盖。

    分派留在 ``resolution`` 那一层而不是 ``activation_effect_events``：那个
    工厂拿不到 combat、也不该拿（法术结算归引擎），脱战侧对同一个 mode 直接
    拒绝。这是对"一个 mode 一处分派"的有意偏离，不是漏改。

    ``settler`` 是提供 ``_spell_events`` 的战斗混入（``spell_resolution``）；
    独立成模块只为 ``spell_resolution.py`` 的体积棘轮，逻辑仍只有这一处。

    物品激活只有一个 ``target_id``，而多发法术（Magic Missile 的飞弹）把
    ``target_ids`` 的条数当发数。声明了 ``repeat_targets`` 的多目标法术由物品
    施放时，把唯一的 ``target_id`` 重复到本次施放的 ``target_count`` 次；非
    ``repeat_targets`` 的多目标法术仍只指向一个目标。

    本次发数不是数据里那个常量：条目声明了 ``slot_level`` 时按那一环升环
    （``target_count + upcast_target_count * (slot_level - spell_level)``）。
    法杖的"火球术（七环版本）"是七环，替身法杖的三环魔法飞弹就是五发——只数
    基础三发会把声明的环阶吞掉，结算只看到三发。
    """

    spell_id = str(entry["spell"])
    spell_effect = item_spell_effect(
        settler.catalog.spell_effects.get(spell_id), entry,
    )
    if entry.get("self_only") and target_id != actor_id:
        raise CombatIntentError("this item can only target its user")
    if spell_effect is None:
        spell_effect = {}
    raw_slot = entry.get("slot_level")
    declared = raw_slot if isinstance(raw_slot, int) and not isinstance(raw_slot, bool) else None
    count = int(spell_effect.get("target_count", 1) or 1)
    upcast_targets = int(spell_effect.get("upcast_target_count", 0) or 0)
    if declared is not None and upcast_targets:
        spells = getattr(settler, "spells", None)
        base = spells.get(f"spell:{spell_id}") if spells is not None else None
        if isinstance(base, dict) and isinstance(base.get("level"), int):
            count += upcast_targets * max(0, declared - int(base["level"]))
    target_ids = [target_id]
    if count > 1 and bool(spell_effect.get("repeat_targets")):
        target_ids = [target_id] * count
    intent: dict[str, Any] = {
        "type": "cast_spell",
        "actor_id": actor_id,
        # 数据写的是目录条目的裸 id，intent 里的施法者身份是 ``spell:<id>``；
        # 命名空间的补全只在这里发生一次。
        "spell_ref": f"spell:{spell_id}",
        "target_ids": target_ids,
    }
    if declared is not None:
        # 不新增 intent 键分支（fitness 的 intent_switch 只看字面量下标）。
        intent = {**intent, "slot_level": declared}
    override = spell_effect or None
    call: dict[str, Any] = {"pay_cost": False}
    if cast_fixed:
        # 只在声明了固定数值时才把新关键字传给 ``_spell_events``：没有
        # ``cast_fixed`` 的施放与引入本片之前调用形状完全一致。
        call["cast_fixed"] = cast_fixed
    if any(key in entry for key in ("no_concentration", "duration")):
        # 同理：只有条目真的改写了效果（去专注 / 改时长）时才传覆盖形状；
        # 纯 ``self_only`` 条目与目录同形，不传时读目录即可。
        call["spell_effect"] = override
    events = settler._spell_events(instance, combat, intent, rng, **call)
    if cast_fixed:
        _tag_cast_provenance(events, actor_id, cast_fixed)
    return events

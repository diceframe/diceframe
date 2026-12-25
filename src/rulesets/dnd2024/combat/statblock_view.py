"""One stat-block actor view shared by enemies and summons.

An enemy's stat block lives in ``combat.enemies``; a summon's lives in its
record's derived block with live HP, conditions and usage overlaid.  The two
project to the same view shape, so attack / action / save / resistance readers
never need to ask which kind of stat-block actor they are looking at.

MONSTER-ABILITIES S0: passive ``ability_rules`` facts are merged into the view
on every call (never written back onto the base stat-block fields) so existing
readers inherit them without a second stored copy.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from ..abilities.resolver import RuleLocalizer, passive_facts, rule_display_rows
from .primitives import actor_kind
from .statblock import movement_budget


def _merge_feet(target: dict[str, Any], extra: dict[str, int]) -> None:
    for mode, feet in extra.items():
        current = target.get(mode)
        current = current if isinstance(current, int) and not isinstance(current, bool) else 0
        target[mode] = max(current, int(feet))


def statblock_actor_view(
    actor_id: str, *, kind: str, side: str, entry: dict[str, Any],
    localize_rule: RuleLocalizer | None = None,
) -> dict[str, Any]:
    """Build the actor view for one stat-block entry.

    ``entry`` is the normalized stat block: the enemy record for kind
    ``enemy`` or ``record["derived"]`` with ``hp`` / ``max_hp`` /
    ``conditions`` / ``usage`` for kind ``summon``.

    Custom trait display rows use the content ``name`` / ``text`` as the
    fallback; callers with a locale layer may inject ``localize_rule``.  No
    monster ability-rule locale overlay ships yet, so the fallback is what is
    projected today.
    """

    _, raw_id = actor_kind(actor_id)
    form = entry.get("form")
    form = form if isinstance(form, dict) else {}
    facts = passive_facts(entry)

    speeds = deepcopy(
        {**(entry.get("speeds") or {"walk": int(entry.get("speed", 30) or 30)}),
         **(form.get("speeds") or {})}
    )
    _merge_feet(speeds, facts["speeds"])
    senses = deepcopy(entry.get("senses") or {})
    _merge_feet(senses, facts["senses"])
    resist = list(entry.get("resist_damage_types") or [])
    for damage_type in facts["resist_damage_types"]:
        if damage_type not in resist:
            resist.append(damage_type)
    condition_immunities = list(entry.get("condition_immunities") or [])
    for code in facts["condition_immunities"]:
        if code not in condition_immunities:
            condition_immunities.append(code)


    conditions = deepcopy(entry.get("conditions") or {})
    spellcasting = [
        row for row in entry.get("actions") or []
        if isinstance(row, dict) and str(row.get("kind") or "") == "spellcasting"
    ]

    def shared_number(key: str) -> int | None:
        """An aggregate casting number only when every profile agrees on it.

        One stat block can carry several spellcasting actions with different
        printed DCs / attack bonuses.  Picking the first would silently lend it
        to the others, so an absent or conflicting value is projected as
        ``None`` and consumers fail closed; per-action rows stay in ``actions``.
        """

        if not spellcasting:
            return None
        values: list[int] = []
        for row in spellcasting:
            value = row.get(key)
            if isinstance(value, bool) or not isinstance(value, int):
                return None
            values.append(value)
        return values[0] if len(set(values)) == 1 else None

    abilities = {str(row.get("ability") or "") for row in spellcasting}
    spell_ability = (
        next(iter(abilities))
        if spellcasting and len(abilities) == 1 and "" not in abilities
        else ""
    )
    dead = (
        int(entry.get("hp", 0) or 0) <= 0
        or "defeated" in conditions or "dead" in conditions
    )
    view = {
        "actor_id": actor_id, "kind": kind, "id": raw_id, "side": side,
        "hp": int(entry.get("hp", 0) or 0),
        "max_hp": int(entry.get("max_hp", 0) or 0),
        "temp_hp": int(entry.get("temp_hp", 0) or 0),
        "armor_class": int(entry.get("armor_class", 10) or 10)
        + int(facts["armor_class_bonus"]),
        "speed": int(entry.get("speed", 30) or 30),
        "abilities": deepcopy(entry.get("abilities") or {}),
        "saving_throws": deepcopy(entry.get("saving_throws") or {}),
        "attacks": deepcopy(entry.get("attacks") or []),
        # S0-MM3b：动作容器随 stat block 一起投影——Multiattack 不是
        # 攻击，但它的每一下都引用上面的攻击表。
        "actions": deepcopy(entry.get("actions") or []),
        # S0-MM3c：动作的使用账要能读回——recharge 与 per_day 的可用性
        # 不是可以现算的事实，它由 reducer 记账。
        "usage": deepcopy(entry.get("usage") or {}),
        # S0-MM3d：特质随 stat block 投影，消费者（豁免优势、集群
        # 战术、传奇抗性、飞行经过）都从这一份读，不各自解析文本。
        "traits": deepcopy(entry.get("traits") or []),
        # MONSTER-ABILITIES S0：自定义能力规则与其展示行；`traits[]` 保持闭集。
        "ability_rules": deepcopy(entry.get("ability_rules") or []),
        "custom_traits": rule_display_rows(entry, localize=localize_rule),
        **({"reactions": deepcopy(entry["reactions"])}
           if entry.get("reactions") else {}),
        "conditions": conditions,
        "death_saves": {}, "equipment_refs": [], "spell_refs": [], "slots": {},
        "weapon_category_refs": [],
        "proficiency_bonus": int(entry.get("proficiency_bonus") or 0),
        "creature_type": str(entry.get("creature_type") or ""),
        "counterspell_dc": int(entry.get("counterspell_dc", 0) or 0),
        # S0-MM1：stat block 的事实必须能被读回。缺省一律"未知/空"，
        # 消费方对未知 fail closed。
        "size": str(form.get("size") or entry.get("size") or ""),
        "speeds": speeds,
        "senses": senses,
        "resist_damage_types": resist,
        "resist_all_except": list(facts["resist_all_except"]),
        "immune_damage_types": list(entry.get("immune_damage_types") or []),
        "vulnerable_damage_types": list(entry.get("vulnerable_damage_types") or []),
        "condition_immunities": condition_immunities,
        "cr": str(entry.get("cr") or ""),
        "xp": int(entry.get("xp", 0) or 0),
        # S0-MM2：技能的生效值来自 stat block（声明即覆盖），六个
        # 非特质字段一并投影，避免"校验过了、视图读不到"。
        "skill_values": deepcopy(entry.get("skills") or {}),
        "skill_refs": [],
        "concentration": None if dead else deepcopy(entry.get("concentration")),
        "spell_save_dc": shared_number("save_dc"),
        "spell_attack_bonus": shared_number("attack_bonus"),
        "spell_ability": spell_ability,
        "languages": list(entry.get("languages") or []),
        "subtype": str(entry.get("subtype") or ""),
        "hit_dice": str(entry.get("hit_dice") or ""),
        "passive_perception": int(entry.get("passive_perception") or 0),
        **(
            {
                "legendary_action_uses": int(entry.get("legendary_action_uses") or 0),
                "legendary_actions": deepcopy(entry.get("legendary_actions") or []),
            }
            if entry.get("legendary_actions") else {}
        ),
        **({"form": deepcopy(form)} if form else {}),
    }
    if form.get("speeds") or facts["speeds"]:
        # `speed` 是移动结算读的那一个值；形态或被动规则改了速度就得同步，
        # 否则视图说 20 尺、回合预算还是 30 尺。口径与敌人生成一致：步行
        # 与飞行取高者，攀爬/游泳不参与（见 statblock.movement_budget）。
        view["speed"] = movement_budget(speeds) or view["speed"]
    return view

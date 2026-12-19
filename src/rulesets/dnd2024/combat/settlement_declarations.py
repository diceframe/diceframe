"""区域结算**声明的词汇**：触发词、保留词、主体，以及"这块地会不会留下"。

单独一文件是为了让"目录装载"只依赖词汇、不依赖结算引擎：`catalog` 校验一条
区域声明时问的是"这个触发词认得吗"，而认得的集合不该由 `area_settlement`
（它会 import `spatial` / `effect_items` / `spell_damage`）来回答。那种依赖会把
目录的小循环并进战斗主循环，架构审计的"导入循环白名单"当场就会红。

语义仍归 `area_settlement`：这里只放"名字"和"从声明本身就能读出的事实"，不放
"什么时候执行"。
"""

from __future__ import annotations

from typing import Any, Mapping

#: Triggers that have a call site today.  ``enter`` and the caster-turn
#: triggers are declared in the spec but rejected at load time until they have
#: one -- a trigger nobody evaluates is damage that silently never lands.
SETTLEMENT_TRIGGERS = frozenset({
    "enter", "holder_turn_start", "holder_turn_end", "on_create",
})
RESERVED_TRIGGERS = frozenset({"caster_turn_start"})
SUBJECTS = frozenset({"all", "others", "designated", "chosen"})

#: 结算声明里的"没有豁免"。`wall_of_fire` 的回合末伤害与"进墙首次"都是直接
#: 吃骰，原文没有 d20。写成"豁免但必定失败"不是同一个意思：那一颗骰会消耗
#: 熵、在事件流里留下一条从未发生的豁免，并让 Evasion / 幸运去改写一次根本
#: 没有做的判定。所以这是一个独立的词，不是 `dex` 的一个退化用法。
NO_SAVE = "none"


def forms_a_zone(effect: Mapping[str, Any]) -> bool:
    """Whether an area declaration leaves a zone behind instead of settling once.

    ``on_create`` on its own is the instantaneous shape (``fireball``): it
    happens once and stores nothing.  A lasting area says so in one of two ways
    -- it settles on some later trigger, or it declares a duration.  Wall of Fire
    is both at once: it burns whoever is inside the moment it appears *and* stays
    for a minute, so "has an ``on_create``" cannot be the test for "is
    instantaneous".  That equivalence held only because no shipped spell had both
    until now.

    Lives here rather than next to either caller: the loader needs it to refuse
    ``difficult_terrain`` on a zone that never lands, and the cast path needs it
    to decide what to emit.  Two answers to "does this leave a zone" is how the
    two would drift apart.
    """

    rules = effect.get("settlements") or []
    if any(
        str(rule.get("at") or "") != "on_create"
        for rule in rules if isinstance(rule, dict)
    ):
        return True
    return bool(effect.get("duration_rounds") or effect.get("duration"))


#: 区域原点的锚定/移动策略（S0-GEO1 §2.5 的词表）。**只收有消费者的词**：
#: ``fixed``（缺省，原点不动）、``self_driven``（施法者回合开始时按
#: ``self_driven_ft`` 远离施法者移动）与 ``follows_caster``（施法者移动时
#: 原点跟到施法者的新位置，``spirit_guardians`` 的 15 尺 Emanation）。
#: ``move_action`` 还没有任何一条法术与读取者，写进数据只会装载通过而什么都
#: 不发生——和 `RESERVED_TRIGGERS` 同一条纪律：等消费者，不先收词。
ZONE_ANCHORS = frozenset({"fixed", "self_driven", "follows_caster"})


def declared_subjects(
    zone: Mapping[str, Any], candidates: list[str], rule: Mapping[str, Any],
    chosen: Any = None,
) -> list[str]:
    """The candidates the rule's ``subject`` filter keeps.

    Also the single place ``max_targets`` ("up to six creatures of your
    choice") is applied, so validation and settlement cannot disagree about
    how many creatures a chosen-area spell may affect.
    """

    subject = str(rule.get("subject") or "all")
    if subject == "others":
        caster = str(zone.get("caster_id") or "")
        kept = [actor for actor in candidates if actor != caster]
    elif subject == "chosen":
        picked = {str(item) for item in chosen or []}
        kept = [actor for actor in candidates if actor in picked]
    elif subject == "designated":
        target = str(zone.get("target_id") or "")
        kept = [actor for actor in candidates if actor == target]
    else:
        kept = list(candidates)
    excluded = {str(item) for item in zone.get("unaffected") or []}
    if excluded:
        kept = [actor for actor in kept if actor not in excluded]
    cap = rule.get("max_targets")
    if isinstance(cap, int) and not isinstance(cap, bool) and cap > 0:
        kept = kept[:cap]
    return kept

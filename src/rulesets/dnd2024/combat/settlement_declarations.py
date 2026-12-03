"""区域结算**声明的词汇**：触发词、保留词、主体。

单独一文件是为了让"目录装载"只依赖词汇、不依赖结算引擎：`catalog` 校验一条
区域声明时问的是"这个触发词认得吗"，而认得的集合不该由 `area_settlement`
（它会 import `spatial` / `effect_items` / `spell_damage`）来回答。那种依赖会把
目录的小循环并进战斗主循环，架构审计的"导入循环白名单"当场就会红。

语义仍归 `area_settlement`：这里只放"名字"，不放"什么时候执行"。
"""

from __future__ import annotations

#: Triggers that have a call site today.  ``enter`` and the caster-turn
#: triggers are declared in the spec but rejected at load time until they have
#: one -- a trigger nobody evaluates is damage that silently never lands.
SETTLEMENT_TRIGGERS = frozenset({
    "enter", "holder_turn_start", "holder_turn_end", "on_create",
})
RESERVED_TRIGGERS = frozenset({"caster_turn_start"})
SUBJECTS = frozenset({"all", "others", "designated", "chosen"})

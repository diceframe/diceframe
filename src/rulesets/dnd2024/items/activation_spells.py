"""The spell list an item carries: the item prices it, the spell keeps its reach.

为什么单独一个模块：``activation.py`` 已经五百多行，而"法术清单"有自己的一套
形状——每条一个充能价、可选施法等级、不许重复、不许与 ``effect`` 同给。放进
``activation`` 会让"一瓶药水怎么用"和"一根法杖能放哪几条法术"挤在同一段判断里。
两者唯一的交点是 ``activation`` 把 ``spells`` 交给这里归一化。

这一层**只判形状与目录**，不判"这条法术现在有没有机制"：后者属于运行期，由
动作坞与战斗校验拿完整 ``spell_effects`` 表判。这条分工是 IT-5 的回填结论
（加载期拿部分表判机制，会把包里合法物品判死）。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .errors import ItemActivationError

#: 每条法术条目的键闭集。``slot_level`` 可省：省了就是"按法术自己的环阶放"。
SPELL_ENTRY_KEYS = frozenset({"spell", "charge_cost", "slot_level"})
#: 需要**放置**的法术：区域与遮蔽区要一个原点，触发伤害要一次"打中了"的上游。
#: 物品合成的 intent 两样都没有，照放只会把区域落在施法者脚下——不是崩，是
#: 静默错。它们照样可以出现在数据里，只是在动作坞里算"暂不可用"。
ITEM_UNPLACEABLE_SPELL_MODES = frozenset({"area", "obscuring_zone", "triggered_damage"})
MAX_SPELL_LEVEL = 9


def normalise_spell_entries(
    rows: Any, *, spell_ids: Iterable[str] | None = None,
    spell_levels: Mapping[str, int] | None = None,
) -> list[dict[str, Any]]:
    """Validate ``activation.spells`` and return a normalised list.

    ``spell_ids`` is the bundle's spell catalog: a name the catalog does not list
    is a typo and fails at load.  ``spell_levels`` is the same catalog's
    ``id -> level`` map, used only to reject a ``slot_level`` below the spell's
    own level (a staff cannot cast a 3rd-level spell in a 2nd-level slot).
    """

    if not isinstance(rows, list) or not rows:
        raise ItemActivationError("activation.spells must be a non-empty array")
    seen: set[str] = set()
    entries: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ItemActivationError(f"activation.spells[{index}] must be an object")
        unknown = sorted(set(row) - SPELL_ENTRY_KEYS)
        if unknown:
            raise ItemActivationError(f"unknown activation.spells field: {unknown[0]}")
        spell = row.get("spell")
        if not isinstance(spell, str) or not spell or ":" in spell:
            raise ItemActivationError(
                f"activation.spells[{index}].spell must name a spell id"
            )
        if spell_ids is not None and spell not in spell_ids:
            raise ItemActivationError(
                f"activation.spells[{index}].spell is not in the bundle"
            )
        if spell in seen:
            # 同一法术两条不同价格 = 读的一方必须挑一个，而"哪条赢"没有依据。
            raise ItemActivationError(f"activation.spells lists {spell} twice")
        seen.add(spell)
        charge = row.get("charge_cost")
        if isinstance(charge, bool) or not isinstance(charge, int) or charge < 0:
            raise ItemActivationError(
                f"activation.spells[{index}].charge_cost must be a non-negative integer"
            )
        entry: dict[str, Any] = {"spell": spell, "charge_cost": charge}
        level = row.get("slot_level")
        if level is not None:
            if (
                isinstance(level, bool)
                or not isinstance(level, int)
                or not 0 <= level <= MAX_SPELL_LEVEL
            ):
                raise ItemActivationError(
                    f"activation.spells[{index}].slot_level must be between 0 and 9"
                )
            if spell_levels is not None and spell in spell_levels:
                own = int(spell_levels[spell])
                if own == 0 and level != 0:
                    raise ItemActivationError(
                        f"activation.spells[{index}].slot_level casts a cantrip from a slot"
                    )
                if level < own:
                    raise ItemActivationError(
                        f"activation.spells[{index}].slot_level is below the spell's own level"
                    )
            entry["slot_level"] = level
        entries.append(entry)
    return entries


def select_spell_entry(
    entries: Iterable[Mapping[str, Any]], spell_id: str,
) -> dict[str, Any]:
    """Return the declared entry for ``spell_id``; refuse anything else.

    "任意法术都能放"是这一片最容易出的错：拒的是**没有声明过**的法术，而不是
    "施法者不会"——物品的能力边界就在数据里。
    """

    for entry in entries:
        if str(entry["spell"]) == spell_id:
            return dict(entry)
    raise ItemActivationError("that spell is not on this item's list")


def entry_slot_level(
    entry: Mapping[str, Any], spell: Mapping[str, Any] | None,
) -> int:
    """The level this entry casts at: declared, else the spell's own level."""

    declared = entry.get("slot_level")
    if isinstance(declared, int) and not isinstance(declared, bool):
        return declared
    if isinstance(spell, Mapping):
        return int(spell.get("level") or 0)
    return 0


def resolve_item_activation(
    declaration: Mapping[str, Any], intent: Mapping[str, Any],
    spell_effects: Mapping[str, Any],
) -> tuple[dict[str, Any] | None, int | None]:
    """Which spell this activation casts, and what it costs.

    Returns ``(None, declaration["charge_cost"])`` for the single-effect shape,
    so callers keep one branch.  Three refusals live here because they are the
    same question asked from two entries (动作坞与战斗校验必须问同一个函数，否则
    会出现"界面上点不到、构造请求却能放"的第二条路):

    * 单效果物品收到 ``spell`` —— 客户端以为自己在选法术；
    * 清单物品没带 ``spell`` —— 没有默认值，点一下放错法术是静默的；
    * 选中的法术没有自动化/物品放不了 —— 结算按下标读表，到这里才炸太晚。
    """

    spells = declaration.get("spells")
    if not isinstance(spells, list):
        if intent.get("spell"):
            raise ItemActivationError("this item does not cast spells")
        return None, declaration.get("charge_cost")
    spell_id = str(intent.get("spell") or "")
    if not spell_id:
        raise ItemActivationError("this item casts spells; name one")
    entry = select_spell_entry(spells, spell_id)
    if not spell_is_offered(spell_effects.get(spell_id)):
        raise ItemActivationError("that spell is not automated for item activation")
    return entry, int(entry["charge_cost"])


def spell_is_offered(automation: Any) -> bool:
    """Whether an item may place this spell **right now**.

    Two independent facts, one predicate: the catalog has automation for it
    (``spell_effects`` entry), and that automation does not need a placed
    origin.  Both are runtime knowledge -- adding the missing effect or the
    origin support makes the item able to cast it without touching item data.
    """

    if not isinstance(automation, Mapping):
        return False
    return str(automation.get("mode") or "") not in ITEM_UNPLACEABLE_SPELL_MODES


def spell_reach(automation: Any) -> int | None:
    """The spell's own range in feet, or ``None`` when the data declares none.

    The caller decides what ``None`` means (refuse, or fall back to touch); this
    helper deliberately does not invent a number.
    """

    if not isinstance(automation, Mapping):
        return None
    value = automation.get("range")
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value

"""One dock row for an item that carries a spell list.

从 ``availability`` 里抽出来的原因只有体积（那个文件在 main 上已经贴着上限，
见任务书 C6），但抽出来之后有一个好处：这条投影的**两个事实**——"现在能点哪
几条"与"还有几条没自动化"——写在同一个函数里，读的人不用在两处拼。

口径（IT-5b §3 D3/D6）：

* ``spells`` 只含**现在能点**的：法术有自动化效应、不需要物品放不了的原点、
  充能够；
* ``spells_pending`` 是"声明了、暂时用不了"的条数。不投影它，一根十九条法术
  的法杖在界面上会变成"只有两条法术"，与实物不符；逐条给理由要等真正渲染那
  份清单时再加键，现在造了也没人读；
* 充能不够**不算** pending：那是"我现在没充能"，不是"这条法术还没实现"。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..items.activation_spells import spell_is_offered
from .apex import needs_direction
from .item_cast import item_wish_row_projection


def build_item_spell_row(
    *, item: Mapping[str, Any], item_ref: str, instance_id: str,
    item_target: str, cost: str, target: str,
    spells: list[Mapping[str, Any]], spell_effects: Mapping[str, Any],
    spell_catalog: Mapping[str, Any], maximum: int | None,
    current: int | None, count: int,
    cast_fixed: Mapping[str, Any] | None = None,
    branch_spells: frozenset[str] = frozenset(), bundle: Any = None,
) -> dict[str, Any] | None:
    """Project one activatable item, or ``None`` when nothing is castable."""

    offered: list[dict[str, Any]] = []
    pending = 0
    for entry in spells:
        spell_id = str(entry["spell"])
        is_branch = spell_id in branch_spells
        if not spell_is_offered(spell_effects.get(spell_id)) and not is_branch:
            pending += 1
            continue
        charge = int(entry["charge_cost"])
        if charge and (
            maximum is None or count > 1 or current is None or current < charge
        ):
            continue
        spell = spell_catalog.get(f"spell:{spell_id}")
        row: dict[str, Any] = {
            "spell": spell_id,
            "name": str((spell or {}).get("name") or spell_id),
            "charge_cost": charge,
        }
        # 只透出**数据声明的**环阶：它是玩家要选的那一档（治愈法杖的疗伤术
        # 按环卖四个价）。没声明就不给键——前端发回一个"法术自己的环阶"会被
        # 选择函数当成挑档，而数据里并没有那一档。
        declared = entry.get("slot_level")
        if isinstance(declared, int) and not isinstance(declared, bool):
            row["slot_level"] = declared
        if entry.get("self_only") is True:
            # 这条法术只作用于使用者：前端不该为它要求选目标，直接不带
            # target_id（结算侧默认取使用者本人）。
            row["self_only"] = True
        item_effect = spell_effects.get(spell_id)
        if isinstance(item_effect, dict) and item_effect.get("remove_condition_choices"):
            row["remove_condition_choices"] = list(item_effect["remove_condition_choices"])
        if cast_fixed:
            # 这一条法术的 DC / 攻击加值来自物品本身，不是施法者：透给动作坞，
            # 让界面和日志能标明"来源=物品"（与结算事件同一份声明）。
            row["cast_fixed"] = dict(cast_fixed)
        if is_branch and bundle is not None:
            row.update(item_wish_row_projection(bundle, spell_id, spell_effects, spell_catalog))
        offered.append(row)
    if not offered:
        return None
    return {
        "item_ref": item_ref,
        "instance_id": instance_id,
        "item_target": item_target,
        "name": str(item.get("name") or item_ref),
        "cost": cost,
        "target": target,
        "spells": offered,
        "spells_pending": pending,
    }


def build_item_row(
    *, item: Mapping[str, Any], item_ref: str, instance_id: str,
    item_target: str, cost: str,
    declaration: Mapping[str, Any], maximum: int | None,
    current: int | None, count: int,
    spell_effects: Mapping[str, Any], spell_catalog: Mapping[str, Any],
    deactivating: bool = False, branch_spells: frozenset[str] = frozenset(),
    bundle: Any = None,
) -> dict[str, Any] | None:
    """Project one carried item for the dock: spell list or single activation.

    ``deactivating`` swaps the row to the declared end-effect action: it pays
    the deactivation cost (not the activation cost) and never needs charges
    -- ending an effect is not a second use of the item.
    """

    spells = declaration.get("spells")
    if isinstance(spells, list) and not deactivating:
        return build_item_spell_row(
            item=item, item_ref=item_ref, instance_id=instance_id,
            item_target=item_target, cost=cost,
            target=str(declaration["target"]), spells=spells,
            spell_effects=spell_effects, spell_catalog=spell_catalog,
            maximum=maximum,             current=current, count=count,
            cast_fixed=declaration.get("cast_fixed"),
            branch_spells=branch_spells, bundle=bundle,
        )
    if not deactivating:
        charge_cost = declaration.get("charge_cost")
        if maximum is not None:
            if charge_cost is None or count > 1:
                return None
            if current is None or current < int(charge_cost):
                return None
        elif charge_cost is not None:
            return None
    row: dict[str, Any] = {
        "item_ref": item_ref,
        "instance_id": instance_id,
        "item_target": item_target,
        "name": str(item.get("name") or item_ref),
        "cost": cost,
        "target": declaration["target"],
    }
    effect = declaration.get("effect") or {}
    if declaration["target"] == "area" and isinstance(effect, Mapping) and needs_direction(effect):
        row["area_aim"] = "angle"
    range_ft = effect.get("range_ft") if isinstance(effect, Mapping) else None
    if isinstance(range_ft, int) and not isinstance(range_ft, bool):
        row["range_ft"] = range_ft
    if deactivating:
        row["action"] = "deactivate"
    return row

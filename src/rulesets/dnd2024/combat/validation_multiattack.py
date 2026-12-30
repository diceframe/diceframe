"""Stat-block action declarations: Multiattack parts and save actions.

Extracted from :mod:`validation` so that the generic intent-validation module
does not keep growing with the stat-block grammar.  These helpers validate the
``actions`` container of one enemy profile; they read no intent and name no
concrete feature, so they stay outside the combat -> feature coupling baseline.

The two rules a Multiattack part must honour live here: a part may name one of
the creature's own ``save_action``s (S0-MM8f), and a save action's outcome rows
are either damage instances or effect items, never both in one row.
"""

from __future__ import annotations

import re
from typing import Any

from .action_adapter import validate_damage_formula
from .afflictions import validate_condition_affliction
from .effect_items import SAVE_ACTION_ROW_FIELDS, validate_effect_item
from .primitives import (
    SIZE_CODES,
    UNTIL_GRAPPLE_ENDS_DURATION,
    validate_statblock_text,
    ACTION_COSTS,
    MAX_ATTACK_DAMAGE_PARTS,
    MULTIATTACK_MAX_ATTACKS,
    SAVE_ACTION_AREA_SHAPES,
    CombatIntentError,
    validate_multiattack_pool,
)


def validate_multiattack_action(
    action: dict[str, Any], label: str, attack_ids: set[str],
    save_actions: dict[str, dict[str, Any]] | None = None,
    spellcasters: dict[str, dict[str, Any]] | None = None,
) -> None:
    """S0-MM3b: repeat / combo / choice, and nothing else.

    S0-MM8f: a part may name one of the creature's own ``save_action``s
    (``{"action_id": ..., "count": 1}``).  That is how "makes two Pincer
    attacks and uses Paralyzing Tentacles" and "replace one attack with a use
    of Shield Bash" are expressed.  ``save_actions`` holds only the save
    actions -- pointing at another Multiattack would nest actions.

    S0-MM14 C2: an area save action may be a part (the intent carries its
    ``target_ids``), and a cast part names the creature's spellcasting action
    plus one spell it lists (``{"action_id", "spell_id", "slot_level"?}``).
    """

    shapes = [key for key in ("repeat", "combo", "choice", "pool") if key in action]
    if len(shapes) != 1:
        raise CombatIntentError(
            f"{label} multiattack needs exactly one of repeat, combo, choice or pool"
        )
    shape = shapes[0]
    allowed = {"id", "name", "kind", "description", shape}
    for field in ("name", "description"):
        if field in action:
            validate_statblock_text(action[field], f"{label} {field}")
    if set(action) - allowed:
        raise CombatIntentError(f"{label} multiattack has unknown field(s)")

    def parts_of(entry: Any, where: str) -> list[dict[str, Any]]:
        if not isinstance(entry, list) or not 1 <= len(entry) <= 4:
            raise CombatIntentError(f"{label} {where} must list 1 to 4 parts")
        total = 0
        action_uses: dict[str, int] = {}
        # A8：动作 part 施加的条件要"立即"影响同批后续攻击，而结算时后续攻击读的
        # 是批前的角色快照。当前没有把它回灌进 working view 的通道，所以一旦出现
        # "先施加条件、后打攻击"的顺序就拒绝，而不是让它悄悄少一次优势。
        pending_effects = False
        for part in entry:
            if not isinstance(part, dict) or set(part) - {
                "attack_id", "action_id", "count", "spell_id", "slot_level",
            }:
                raise CombatIntentError(f"{label} {where} part is invalid")
            attack_id = part.get("attack_id")
            named_action = part.get("action_id")
            if (attack_id is None) == (named_action is None):
                # 一个 part 只能指一件事：两个都给或都不给，"打什么"没有答案。
                raise CombatIntentError(
                    f"{label} {where} part needs exactly one of attack_id or action_id"
                )
            count = part.get("count")
            if attack_id is not None and (
                "spell_id" in part or "slot_level" in part
            ):
                raise CombatIntentError(
                    f"{label} {where} attack part cannot carry spell fields"
                )
            if named_action is not None and "spell_id" in part:
                if not isinstance(named_action, str) or not re.fullmatch(
                    r"[a-z0-9][a-z0-9_.-]{0,63}", named_action
                ):
                    raise CombatIntentError(f"{label} {where} action id is invalid")
                declaration = (spellcasters or {}).get(named_action.lower())
                if declaration is None:
                    raise CombatIntentError(
                        f"{label} {where} names a spellcasting action this creature "
                        "does not have"
                    )
                spell_id = part.get("spell_id")
                if not isinstance(spell_id, str) or not re.fullmatch(
                    r"[a-z][a-z0-9_]{0,63}", spell_id
                ):
                    raise CombatIntentError(f"{label} {where} spell id is invalid")
                listed = {
                    str(row.get("spell") or "")
                    for row in declaration.get("spells") or []
                    if isinstance(row, dict)
                }
                if spell_id not in listed:
                    raise CombatIntentError(
                        f"{label} {where} names a spell this spellcasting action "
                        "does not list"
                    )
                slot_level = part.get("slot_level")
                if slot_level is not None and (
                    isinstance(slot_level, bool)
                    or not isinstance(slot_level, int)
                    or not 1 <= slot_level <= 9
                ):
                    raise CombatIntentError(f"{label} {where} slot level is invalid")
                if isinstance(count, bool) or count != 1:
                    raise CombatIntentError(f"{label} {where} cast count is invalid")
                # 施法可能改变目标状态；放在攻击之后是唯一的合法顺序。
                pending_effects = True
                continue
            if named_action is not None:
                if "slot_level" in part:
                    raise CombatIntentError(
                        f"{label} {where} slot level needs a spell id"
                    )
                if not isinstance(named_action, str) or not re.fullmatch(
                    r"[a-z0-9][a-z0-9_.-]{0,63}", named_action
                ):
                    raise CombatIntentError(f"{label} {where} action id is invalid")
                declaration = (save_actions or {}).get(named_action.lower())
                if declaration is None:
                    raise CombatIntentError(
                        f"{label} {where} names a save action this creature does not have"
                    )
                if any(
                    "condition" in row or "push" in row
                    for row in
                    [*(declaration.get("on_fail") or []), *(declaration.get("on_success") or [])]
                    if isinstance(row, dict)
                ):
                    pending_effects = True
                # 一次连击里同一个动作最多做两次（Antennae twice 是唯一一例），
                # 跨 part 累计也同样受限。
                if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 2:
                    raise CombatIntentError(f"{label} {where} action count is invalid")
                uses = action_uses.get(named_action, 0) + count
                if uses > 2:
                    raise CombatIntentError(
                        f"{label} {where} uses {named_action} more than twice"
                    )
                action_uses[named_action] = uses
                continue
            if not isinstance(attack_id, str) or not re.fullmatch(
                r"[a-z0-9][a-z0-9_.-]{0,63}", attack_id
            ):
                raise CombatIntentError(f"{label} {where} attack id is invalid")
            if attack_id.lower() not in attack_ids:
                raise CombatIntentError(
                    f"{label} {where} names an attack this creature does not have"
                )
            if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 6:
                raise CombatIntentError(f"{label} {where} attack count is invalid")
            if pending_effects:
                raise CombatIntentError(
                    f"{label} {where} attacks after an action that changes the target"
                )
            total += count
        if total > MULTIATTACK_MAX_ATTACKS:
            raise CombatIntentError(f"{label} multiattack makes too many attacks")
        if total < 1:
            # 一次攻击都没有的 Multiattack 不是 Multiattack：动作的经济由第一击
            # 的 ``attack.spent`` 买断，纯动作形状会让那次动作免费。
            raise CombatIntentError(f"{label} {where} needs at least one attack part")
        return entry

    if shape == "repeat":
        repeat = action.get("repeat")
        if not isinstance(repeat, dict) or set(repeat) - {"attack_id", "count"}:
            raise CombatIntentError(f"{label} multiattack repeat is invalid")
        parts_of([repeat], "repeat")
        return
    if shape == "combo":
        parts_of(action.get("combo"), "combo")
        return
    if shape == "pool":
        validate_multiattack_pool(action.get("pool"), attack_ids, label)
        return
    branches = action.get("choice")
    if not isinstance(branches, list) or not 2 <= len(branches) <= 4:
        raise CombatIntentError(f"{label} multiattack choice needs 2 to 4 branches")
    seen: set[str] = set()
    for branch in branches:
        if not isinstance(branch, dict) or set(branch) - {"label", "parts"}:
            raise CombatIntentError(f"{label} multiattack choice branch is invalid")
        branch_label = str(branch.get("label") or "")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,31}", branch_label):
            raise CombatIntentError(f"{label} multiattack choice label is invalid")
        if branch_label in seen:
            raise CombatIntentError(f"{label} multiattack choice label is duplicated")
        seen.add(branch_label)
        parts_of(branch.get("parts"), f"choice {branch_label}")


#: S0-MM14：`save_action` 结果行的 v2 形状只认带这些维度的行；旧行方言
#: （平铺 condition 字符串、push 整数）没有这些键。
_V2_OUTCOME_KEYS = frozenset({"lifetime", "upkeep", "scope", "face", "gate"})


def _is_v2_outcome_row(row: dict[str, Any]) -> bool:
    """Whether one outcome row is written in the v2 effect-item dialect."""

    return isinstance(row.get("condition"), dict) or bool(
        set(row) & _V2_OUTCOME_KEYS
    )


def _validate_grapple_linked_outcome(row: dict[str, Any], label: str) -> None:
    """``until_grapple_ends`` may only hang off a grappled target, not a
    ``grappled`` or ``push`` row itself."""

    condition = row.get("condition")
    if isinstance(condition, dict):
        lifetime = row.get("lifetime")
        duration = (
            str(lifetime.get("duration") or "")
            if isinstance(lifetime, dict) else ""
        )
        code = str(condition.get("code") or "")
        is_push = "push" in row
    else:
        duration = str(row.get("duration") or "")
        code = str(condition or "")
        is_push = "push" in row or "distance" in row
    if duration != UNTIL_GRAPPLE_ENDS_DURATION:
        return
    if is_push or not code or code == "grappled":
        raise CombatIntentError(
            f"{label} outcome cannot tie until_grapple_ends to a grappled or push row"
        )


def validate_save_action(action: dict[str, Any], label: str) -> None:
    """S0-MM3c: "one save, then one of two outcomes".

    The save is rolled by the server, so the client only ever names the action.
    Both outcome lists may carry damage and nothing else: an action that also
    applies a condition or moves a target is a different primitive, and letting
    a half-implemented one through would silently drop half its text.
    """

    from .catalog import SAVE_ABILITIES

    allowed = {
        "id", "name", "kind", "description", "ability", "dc",
        "on_fail", "on_success", "usage_limits",
        # S0-MM8e：区域声明。只是事实，不参与几何判定（见 GAP-40）。
        "area",
        # S0-MM9A：这个动作花哪个池。SRD 里一批 stat block 动作印在附赠动作位
        # （Petrifying Gaze、Trample），成本是数据事实，不该由引擎按名字猜。
        "cost",
        # S0-MM10B：目标体型上限（"one Medium or smaller creature"）。它约束的是
        # **选谁**，与结果行里的同名键（约束"谁吃到这个效果"）不是一回事，
        # 所以两个位置都要能声明。
        "max_target_size",
        # 同一句里印着的距离与可见性前提（"the snake can see within 5 feet"）。
        # 只有明确声明时才校验；旧数据不补字段。
        "range_ft", "requires_sight",
        # S0-MM14 Weakening：已被同一龙息影响的目标不在本次豁免范围内
        # （"each creature that isn't currently affected by this breath"）。
        "exclude_conditions",
    }
    if set(action) - allowed:
        raise CombatIntentError(f"{label} save action has unknown field(s)")
    if "description" in action:
        validate_statblock_text(action["description"], f"{label} description")
    if "name" in action:
        validate_statblock_text(action["name"], f"{label} name")
    cost = action.get("cost")
    if cost is not None and cost not in ACTION_COSTS:
        raise CombatIntentError(f"{label} save action cost is invalid")
    ability = action.get("ability")
    if not isinstance(ability, str) or ability not in SAVE_ABILITIES:
        raise CombatIntentError(f"{label} save action ability is invalid")
    dc = action.get("dc")
    if isinstance(dc, bool) or not isinstance(dc, int) or not 1 <= dc <= 30:
        raise CombatIntentError(f"{label} save action DC is invalid")
    area = action.get("area")
    if area is not None:
        _validate_save_action_area(area, f"{label} save action")
    max_size = action.get("max_target_size")
    if max_size is not None:
        # 大小写不做宽容：运行时比较用的是闭集里的小写码，接受 "Medium" 只会让
        # 契约通过、每次判定都失败，把数据错误变成一条永远不生效的动作。
        if not isinstance(max_size, str) or max_size not in SIZE_CODES:
            raise CombatIntentError(f"{label} save action max_target_size is invalid")
    range_ft = action.get("range_ft")
    if range_ft is not None and (
        isinstance(range_ft, bool) or not isinstance(range_ft, int) or not 0 <= range_ft <= 600
    ):
        raise CombatIntentError(f"{label} save action range_ft is invalid")
    requires_sight = action.get("requires_sight")
    if requires_sight is not None and not isinstance(requires_sight, bool):
        raise CombatIntentError(f"{label} save action requires_sight is invalid")
    exclude_conditions = action.get("exclude_conditions")
    if exclude_conditions is not None:
        if (
            not isinstance(exclude_conditions, list) or not exclude_conditions
            or any(
                not isinstance(code, str) or not code.isidentifier()
                for code in exclude_conditions
            )
            or len(set(exclude_conditions)) != len(exclude_conditions)
        ):
            raise CombatIntentError(
                f"{label} save action exclude_conditions is invalid"
            )
    for key in ("on_fail", "on_success"):
        if key not in action:
            continue
        rows = action[key]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 3:
            # 复合擒抱结果行占三行：伤害 + Grappled + 挂在擒抱上的
            # Restrained；最多两行放不下第三个条件。
            raise CombatIntentError(f"{label} save action {key} must list 1 to 3 outcomes")
        for row in rows:
            # S0-EFFECT1 P3：结果行可以是效果项（条件 / 推挤），不只是伤害。
            if not isinstance(row, dict):
                raise CombatIntentError(f"{label} save action {key} outcome is invalid")
            _validate_grapple_linked_outcome(row, f"{label} save action {key}")
            # S0-MM14：龙息这类结果行直接写成 v2 效果项（带 lifetime / upkeep
            # 的两阶段链）；旧行方言原样保留，两种形状不混写。
            if _is_v2_outcome_row(row):
                if "gate" in row:
                    raise CombatIntentError(
                        f"{label} save action {key} outcome cannot add a second gate"
                    )
                validate_effect_item(row, f"{label} save action {key} outcome")
                condition = row.get("condition")
                if isinstance(condition, dict):
                    validate_condition_affliction(
                        condition.get("meta"), f"{label} save action {key} outcome",
                    )
                continue
            if set(row) - SAVE_ACTION_ROW_FIELDS:
                raise CombatIntentError(f"{label} save action {key} outcome is invalid")
            parts = row.get("damage")
            if isinstance(parts, list):
                # 旧形状（一到两段伤害）不能顺带别的字段：混写会让归一只能二选一，
                # 丢掉的那一半没人知道。
                if set(row) != {"damage"}:
                    raise CombatIntentError(
                        f"{label} save action {key} cannot mix damage parts with an effect item"
                    )
            if parts is None:
                # 纯效果项（条件 / 推挤）：没有伤害段，交给效果项闭集管。
                continue
            if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_ATTACK_DAMAGE_PARTS:
                raise CombatIntentError(
                    f"{label} save action {key} needs 1 or 2 damage parts"
                )
            for part in parts:
                if not isinstance(part, dict) or set(part) - {"dice", "type", "half"}:
                    raise CombatIntentError(f"{label} save action damage part is invalid")
                validate_damage_formula(part.get("dice"))
                from .catalog import DAMAGE_TYPES
                damage_type = part.get("type")
                if not isinstance(damage_type, str) or damage_type not in DAMAGE_TYPES:
                    raise CombatIntentError(
                        f"{label} save action damage type is invalid"
                    )
                half = part.get("half")
                if half is not None and not isinstance(half, bool):
                    raise CombatIntentError(f"{label} save action half flag is invalid")
    if "on_fail" not in action:
        raise CombatIntentError(f"{label} save action needs an on_fail outcome")
    validate_usage_limits(action.get("usage_limits"), f"{label} save action")


def _validate_save_action_area(area: Any, label: str) -> None:
    """S0-MM8e：区域声明是一条描述，不是几何判定。

    校验它只是一份良构的事实：形状在闭集里、尺寸是合理的正数。引擎**不**据它
    判断"谁在锥形里"——位置模型是一维整数，算不出来；把声明当判定会让一次吐息
    打到它其实够不着的人。
    """

    if not isinstance(area, dict) or set(area) - {
        "shape", "size_ft", "width_ft", "height_ft",
    }:
        raise CombatIntentError(f"{label} area is invalid")
    shape = area.get("shape")
    if shape not in SAVE_ACTION_AREA_SHAPES:
        raise CombatIntentError(f"{label} area shape is unknown")
    size = area.get("size_ft")
    if isinstance(size, bool) or not isinstance(size, int) or not 5 <= size <= 600:
        raise CombatIntentError(f"{label} area size is invalid")
    width = area.get("width_ft")
    if width is not None and (
        isinstance(width, bool) or not isinstance(width, int) or not 5 <= width <= 60
    ):
        raise CombatIntentError(f"{label} area width is invalid")
    height = area.get("height_ft")
    if height is not None and (
        isinstance(height, bool) or not isinstance(height, int) or not 5 <= height <= 200
    ):
        raise CombatIntentError(f"{label} area height is invalid")


def validate_usage_limits(limits: Any, label: str) -> None:
    """S0-MM3c / MC-S0: ``recharge`` or ``per_day`` — the two the engine can answer."""

    if limits is None:
        return
    if not isinstance(limits, dict) or len(limits) != 1:
        raise CombatIntentError(f"{label} usage_limits must name one limit")
    if "recharge" in limits:
        window = limits["recharge"]
        if not isinstance(window, dict) or set(window) - {"from", "to"}:
            raise CombatIntentError(f"{label} recharge window is invalid")
        start = window.get("from")
        end = window.get("to", 6)
        if (
            isinstance(start, bool) or not isinstance(start, int) or not 2 <= start <= 6
            or isinstance(end, bool) or not isinstance(end, int) or not start <= end <= 6
        ):
            raise CombatIntentError(f"{label} recharge window is invalid")
        return
    if "per_day" in limits:
        count = limits["per_day"]
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 10:
            raise CombatIntentError(f"{label} per_day limit is invalid")
        return
    raise CombatIntentError(f"{label} usage_limits must name recharge or per_day")
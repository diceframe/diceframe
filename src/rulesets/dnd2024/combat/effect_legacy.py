"""Legacy flat effect/rider shapes → v2 effect items.

The legacy keys and the conversion live here, in a leaf module, so
``effect_items`` stays under the size ratchet while the v2 closed sets stay
there as the single source of truth.  The caller passes ``known_fields`` (the
v2 closed set) so this module never imports the catalogue it validates
against.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .primitives import CombatIntentError

#: `ends_on_damage` 的值域。`True` 是"任何伤害都结束"（Turn Undead、Hold
#: Person、睡眠术）；`"caster_or_allies"` 是"只有施法者或其盟友造成的伤害才
#: 结束"——2024 魅惑类法术的原文是 "until you or your allies damage it"，
#: 别人（比如目标自己的同伙、或一场与施法者无关的意外）打的伤害不结束它。
#: 判据的唯一落点是 `reducer_health.end_damage_conditions`：它把伤害事件上的
#: `source_actor_id` 与条件实例上的施法者按阵营比较（`actor_side`）。
CAST_OR_ALLIES = "caster_or_allies"
ENDS_ON_DAMAGE_VALUES = frozenset({CAST_OR_ALLIES})


def valid_ends_on_damage(value: Any) -> bool:
    """`ends_on_damage` 的合法值：布尔（任何伤害 / 不结束）或点名的那一格。"""

    return isinstance(value, bool) or (
        isinstance(value, str) and value in ENDS_ON_DAMAGE_VALUES
    )


#: 旧 rider 的四种 kind。读的一方要一直认识它们。
LEGACY_RIDER_KINDS = frozenset({"condition", "prone", "grapple", "push"})

#: 旧 rider / 旧平铺 item 才有的键。出现即走归一路径，不当作 v2 直接收。
LEGACY_ONLY_FIELDS = frozenset({
    "kind", "distance", "duration", "escape_dc", "max_target_size",
    "save", "half_on_success", "save_repeat",
    # S0-MM20：攻击 rider 的失败链 / 疾病元数据。攻击子树不在
    # manifest 的 delegated_subtrees 里，bundle 扫描禁止 `code` 键，所以
    # 目录里沿用旧 rider 方言，由这里翻成 v2 的 upkeep / condition.meta。
    "repeat_save", "repeat_fail", "meta",
    # S0-MM25：rider 的移动前提（GAP-28）。它不改变"落什么状态"，只决定
    # "这次命中落不落"，由唯一应用点 apply_statblock_riders 在归一之前消费；
    # 这里只负责不被当成未知字段拒绝。
    "requires_move",
})


def looks_like_v2(raw: dict[str, Any]) -> bool:
    if set(raw) & LEGACY_ONLY_FIELDS:
        return False
    condition = raw.get("condition")
    if condition is not None and not isinstance(condition, dict):
        return False
    push = raw.get("push")
    return not (push is not None and not isinstance(push, dict))


def legacy_to_v2(
    raw: dict[str, Any], known_fields: frozenset[str],
) -> dict[str, Any] | None:
    """旧 flat item / 旧 rider → v2。认不出就返回 None。"""

    unknown = sorted(set(raw) - known_fields - LEGACY_ONLY_FIELDS)
    if unknown:
        # 静默丢弃未知字段等于把数据错误藏起来：调用方以为施加了，其实没有。
        raise CombatIntentError(f"effect item has unknown field(s): {unknown[0]}")
    kind = raw.get("kind")
    if kind is not None and kind not in LEGACY_RIDER_KINDS:
        return None

    item: dict[str, Any] = {}
    damage = raw.get("damage")
    if isinstance(damage, dict) and str(damage.get("dice") or ""):
        part: dict[str, Any] = {
            "dice": str(damage["dice"]),
            "type": str(damage.get("type") or ""),
        }
        if damage.get("half") or raw.get("half_on_success"):
            part["half_on_success"] = True
        item["damage"] = part

    push = raw.get("push", raw.get("distance"))
    if kind == "push" or push is not None:
        if not isinstance(push, int) or isinstance(push, bool) or push == 0:
            return None
        item["push"] = {"feet": push}

    code = raw.get("condition")
    if code is None and kind == "prone":
        code = "prone"
    elif code is None and kind == "grapple":
        code = "grappled"
    if code is not None:
        if not str(code or ""):
            return None
        condition: dict[str, Any] = {"code": str(code)}
        if raw.get("escape_dc") is not None:
            condition["escape_dc"] = int(raw["escape_dc"])
        meta = raw.get("meta")
        if isinstance(meta, dict) and meta:
            condition["meta"] = deepcopy(meta)
        item["condition"] = condition

    gate: dict[str, Any] = {}
    save = raw.get("save")
    if isinstance(save, dict) and save.get("ability"):
        gate["save"] = {
            "ability": str(save["ability"]),
            **({"dc": int(save["dc"])} if save.get("dc") is not None else {}),
        }
    if str(raw.get("max_target_size") or ""):
        gate["size_at_most"] = str(raw["max_target_size"])
    if gate:
        item["gate"] = gate

    lifetime: dict[str, Any] = {}
    if raw.get("duration") not in (None, ""):
        lifetime["duration"] = str(raw["duration"])
    if lifetime:
        item["lifetime"] = lifetime

    if raw.get("save_repeat") not in (None, "", {}):
        item["upkeep"] = {"repeat_save": raw["save_repeat"]}
    # S0-MM20：旧 rider 方言里的失败链（First/Second Failure）。每一项的
    # 升级后条件也走同一套归一，嵌套未知字段照旧拒绝。
    if raw.get("repeat_save") is not None or raw.get("repeat_fail") is not None:
        repeat_ability = str(raw.get("repeat_save") or "").strip()
        repeat_fail = raw.get("repeat_fail")
        if not repeat_ability or not isinstance(repeat_fail, list) or not repeat_fail:
            raise CombatIntentError(
                "legacy rider repeat_fail needs repeat_save",
            )
        upgraded: list[dict[str, Any]] = []
        for row in repeat_fail:
            if not isinstance(row, dict):
                raise CombatIntentError("legacy rider repeat_fail entry is invalid")
            converted = legacy_to_v2(row, known_fields)
            if converted is None:
                raise CombatIntentError("legacy rider repeat_fail entry is invalid")
            upgraded.append(converted)
        item["upkeep"] = {"repeat_save": repeat_ability, "repeat_fail": upgraded}

    if not item:
        return None
    return item


__all__ = [
    "LEGACY_ONLY_FIELDS", "LEGACY_RIDER_KINDS", "legacy_to_v2", "looks_like_v2",
]

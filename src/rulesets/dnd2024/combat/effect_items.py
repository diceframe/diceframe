"""S0-EFFECT1：载荷的唯一形状（v2）。

本模块回答一件事：**"对某个目标造成什么"**。它不回答"什么时候""对谁""花什么"
——那三件事属于来源（casting-shape）与窗口层。

形状分两层：

* **原子载荷**（14 个）：``damage`` ``heal`` ``temp_hp`` ``extra_damage``
  ``condition`` ``remove_condition`` ``push`` ``teleport`` ``modifier`` ``mark``
  ``grant`` ``zone`` ``dispel`` ``revive``。每个自带闭集。
* **维度**（5 个）：``scope`` ``gate`` ``lifetime`` ``upkeep`` ``face``。
  ``gate`` 回答"落不落地"，``lifetime`` 回答"活多久"，``upkeep`` 回答"谁回来
  问它"，``face`` 回答"属于攻击的哪一面"。

一个 item 至少有一个原子载荷；纯维度 item 是空效果，拒绝。

**事件形状不属于这里**：``render_effect`` 把 item 渲染成既有的线上事件
（``condition.applied`` / ``dnd2024.position.changed`` / ``resource.changed``），
``source`` 由生产方声明，不从条件名反推。这是存档兼容的唯一手段。

**收纳口径**（本片边界）：只收「主动选择目标并造成效应」的效应那一半。
改结算的（``dash`` / ``action_surge`` / 受击面的伤害倍率与减伤）不进 item——
它们不产生新状态，只改一次正在结算的数值。
"""

from __future__ import annotations

from collections.abc import Container
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from .primitives import CombatIntentError

# ---------------------------------------------------------------------------
# 闭集
# ---------------------------------------------------------------------------

DAMAGE_FIELDS = frozenset({"dice", "type", "type_choice", "half_on_success", "parts"})
HEAL_FIELDS = frozenset({"dice", "add_ability"})
TEMP_HP_FIELDS = frozenset({"dice", "flat"})
EXTRA_DAMAGE_FIELDS = frozenset({"dice", "type", "vs_creature_types"})
CONDITION_FIELDS = frozenset({"code", "escape_dc", "meta"})
PUSH_FIELDS = frozenset({"feet", "size_at_most"})
TELEPORT_FIELDS = frozenset({"feet"})
MODIFIER_FIELDS = frozenset({
    "armor_class", "resistance", "resistance_choice", "resistance_except",
    "obscurement", "speed", "roll", "sense", "light", "attack_bonus",
    "immune_conditions",
})
MARK_FIELDS = frozenset({
    "damage", "type", "kind", "duration_hours", "hours_by_slot",
    "retarget_ft", "grants_skills",
})
GRANT_FIELDS = frozenset({"resource", "amount"})
ZONE_FIELDS = frozenset({"obscurement", "radius_ft", "magical"})
DISPEL_FIELDS = frozenset({"max_level", "check_ability"})
REVIVE_FIELDS = frozenset({"hp", "stabilized_only"})

#: 每个原子载荷的字段闭集。值是 ``None`` 的载荷取列表或标量（见 ``_check``）。
PAYLOAD_FIELDS: dict[str, frozenset[str] | None] = {
    "damage": DAMAGE_FIELDS,
    "heal": HEAL_FIELDS,
    "temp_hp": TEMP_HP_FIELDS,
    "extra_damage": EXTRA_DAMAGE_FIELDS,
    "condition": CONDITION_FIELDS,
    "remove_condition": None,
    "push": PUSH_FIELDS,
    "teleport": TELEPORT_FIELDS,
    "modifier": MODIFIER_FIELDS,
    "mark": MARK_FIELDS,
    "grant": GRANT_FIELDS,
    "zone": ZONE_FIELDS,
    "dispel": DISPEL_FIELDS,
    "revive": REVIVE_FIELDS,
}

EFFECT_PAYLOADS = frozenset(PAYLOAD_FIELDS)

#: 没有参数的载荷：``{"dispel": {}}`` 的"空"不是缺字段，而是这类效应的全部信息
#: 就是"它发生了"。`dispel` 的环阶上限与 `revive` 的 1 点生命都由施放时的上下文
#: 决定，不在目录数据里——硬塞一个默认值才是编数据。校验器必须能区分
#: "载荷本身没有必填字段"与"写了载荷却什么也没说"。
PARAMETERLESS_PAYLOADS = frozenset({"dispel", "revive"})

GATE_FIELDS = frozenset({"save", "size_at_most", "creature_types"})
LIFETIME_FIELDS = frozenset({"tier", "duration", "ends_on", "rounds"})
UPKEEP_FIELDS = frozenset({"concentration", "repeat_save", "retarget_ft"})
SAVE_FIELDS = frozenset({"ability", "dc"})

SCOPE_VALUES = frozenset({"target", "self", "area", "multi"})
FACE_VALUES = frozenset({"hit", "miss"})
LIFETIME_TIERS = frozenset({"instant", "expiring", "maintained"})

EFFECT_DIMENSIONS = frozenset({"scope", "gate", "lifetime", "upkeep", "face"})

#: 效果项顶层字段闭集。少一个意味着某条规则表达不了；多一个意味着有数据
#: 会静默失效——所以未知字段一律拒绝，不做"尽力而为"。
EFFECT_FIELDS_V2 = EFFECT_PAYLOADS | EFFECT_DIMENSIONS

#: 旧 rider 的四种 kind。读的一方要一直认识它们。
LEGACY_RIDER_KINDS = frozenset({"condition", "prone", "grapple", "push"})

#: 旧 rider / 旧平铺 item 才有的键。出现即走归一路径，不当作 v2 直接收。
LEGACY_ONLY_FIELDS = frozenset({
    "kind", "distance", "duration", "escape_dc", "max_target_size",
    "save", "half_on_success", "save_repeat",
})

#: `save_action` 结果行**输入方言**允许的平铺字段。这是客户端提交的形状，
#: 不是 v2 item——归一器负责把它翻成 v2，两个闭集因此可以各自演进。
SAVE_ACTION_ROW_FIELDS = frozenset({
    "damage", "condition", "push", "duration", "escape_dc",
    "max_target_size", "save", "half_on_success", "save_repeat",
})

LIFETIME_INSTANT = "instant"
LIFETIME_EXPIRING = "expiring"
LIFETIME_MAINTAINED = "maintained"


@dataclass(frozen=True)
class SpellSource:
    """一次施放的来源事实。

    效果项回答"目标身上落什么"；这里回答同一句话的另一半——**以谁的名义落地、
    多久、凭什么抵抗**。这五个值都由施放时算（环阶、超魔法、施法属性），
    目录数据里没有，所以不能塞进 item：`duration_rounds` 是 3 轮，
    而"3 轮"在玩家日志里写成什么、被 Extended Spell 翻倍后是多少，
    只有施放那一刻知道。
    """

    ref: str
    level: int
    duration_text: str
    save_dc: int | None = None
    resist_types: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_payload(key: str, value: Any, label: str) -> None:
    fields = PAYLOAD_FIELDS[key]
    if fields is None:
        # `remove_condition`：条件码列表。
        if not isinstance(value, list) or not value:
            raise CombatIntentError(f"{label} effect item {key} must be a non-empty list")
        if any(not isinstance(code, str) or not code for code in value):
            raise CombatIntentError(f"{label} effect item {key} has an empty code")
        return
    if not isinstance(value, dict):
        raise CombatIntentError(f"{label} effect item {key} must be an object")
    if not value and key not in PARAMETERLESS_PAYLOADS:
        raise CombatIntentError(f"{label} effect item {key} is empty")
    unknown = sorted(set(value) - fields)
    if unknown:
        raise CombatIntentError(f"{label} effect item {key} has unknown field(s): {unknown[0]}")
    if key in {"damage", "extra_damage"}:
        if not str(value.get("dice") or ""):
            raise CombatIntentError(f"{label} effect item {key} needs dice")
        choice = value.get("type_choice")
        if choice is not None and (
            not isinstance(choice, list) or not choice or "type" in value
        ):
            # 类型要么已知、要么由施放时选，两者只能有一个：同时给会让读的一方
            # 悄悄丢掉"选择"这层语义，把"火焰或寒冷"变成"火焰"。
            raise CombatIntentError(
                f"{label} effect item {key} takes type or type_choice, not both",
            )
    if key == "heal" and not str(value.get("dice") or ""):
        raise CombatIntentError(f"{label} effect item heal needs dice")
    if key == "temp_hp" and ("dice" in value) == ("flat" in value):
        # 二选一：同时给两种来源，读的一方只能挑一个，另一个静默失效。
        raise CombatIntentError(f"{label} effect item temp_hp takes dice or flat, not both")
    if key == "condition":
        if not str(value.get("code") or ""):
            raise CombatIntentError(f"{label} effect item condition needs a code")
        meta = value.get("meta")
        if meta is not None and not isinstance(meta, dict):
            raise CombatIntentError(f"{label} effect item condition meta must be an object")
    if key == "push":
        feet = value.get("feet")
        if not _is_int(feet) or feet == 0:
            raise CombatIntentError(f"{label} effect item push needs a non-zero feet")
    if key == "teleport" and not _is_int(value.get("feet")):
        raise CombatIntentError(f"{label} effect item teleport needs a distance")
    if key == "zone":
        # 区域是"留下的一个事实"：几何（半径）与"是否魔法"都是这个事实的属性，
        # 不是施放程序的一部分——同样一个 20 尺球，是雾还是火墙，差别在效应里。
        if not str(value.get("obscurement") or "") and not _is_int(value.get("radius_ft")):
            raise CombatIntentError(f"{label} effect item zone needs obscurement or radius")
    if key == "grant" and not str(value.get("resource") or ""):
        raise CombatIntentError(f"{label} effect item grant needs a resource")


def _check_dimension(key: str, value: Any, label: str) -> None:
    if key in {"scope", "face"}:
        allowed = SCOPE_VALUES if key == "scope" else FACE_VALUES
        if value not in allowed:
            raise CombatIntentError(f"{label} effect item {key} is invalid")
        return
    if not isinstance(value, dict) or not value:
        raise CombatIntentError(f"{label} effect item {key} must be a non-empty object")
    fields = {"gate": GATE_FIELDS, "lifetime": LIFETIME_FIELDS, "upkeep": UPKEEP_FIELDS}[key]
    unknown = sorted(set(value) - fields)
    if unknown:
        raise CombatIntentError(f"{label} effect item {key} has unknown field(s): {unknown[0]}")
    if key == "gate":
        save = value.get("save")
        if save is not None:
            if not isinstance(save, dict):
                raise CombatIntentError(f"{label} effect item gate.save must be an object")
            unknown = sorted(set(save) - SAVE_FIELDS)
            if unknown:
                raise CombatIntentError(
                    f"{label} effect item gate.save has unknown field(s): {unknown[0]}",
                )
            if not str(save.get("ability") or ""):
                raise CombatIntentError(f"{label} effect item gate.save needs an ability")
    if key == "lifetime":
        tier = value.get("tier")
        if tier is not None and tier not in LIFETIME_TIERS:
            raise CombatIntentError(f"{label} effect item lifetime.tier is invalid")


def validate_effect_item(item: Any, label: str) -> None:
    """一个 v2 效果项。未知字段、空效果、载荷/维度形状错误都拒绝。"""

    if not isinstance(item, dict):
        raise CombatIntentError(f"{label} effect item must be an object")
    unknown = sorted(set(item) - EFFECT_FIELDS_V2)
    if unknown:
        raise CombatIntentError(f"{label} effect item has unknown field(s): {unknown[0]}")
    if not set(item) & EFFECT_PAYLOADS:
        raise CombatIntentError(f"{label} effect item has no payload")
    for key, value in item.items():
        if key in EFFECT_PAYLOADS:
            _check_payload(key, value, label)
        else:
            _check_dimension(key, value, label)


# ---------------------------------------------------------------------------
# 读
# ---------------------------------------------------------------------------


def lifetime_of(item: dict[str, Any]) -> str:
    """三档寿命。显式 ``lifetime.tier`` 优先，否则按维护者 / 到期点推断。"""

    lifetime = item.get("lifetime")
    if isinstance(lifetime, dict) and lifetime.get("tier"):
        return str(lifetime["tier"])
    if (item.get("upkeep") or {}).get("repeat_save"):
        return LIFETIME_MAINTAINED
    if isinstance(lifetime, dict) and (lifetime.get("duration") or lifetime.get("ends_on")):
        return LIFETIME_EXPIRING
    return LIFETIME_INSTANT


def duration_of(item: dict[str, Any], default: str = "combat") -> str:
    lifetime = item.get("lifetime")
    if isinstance(lifetime, dict) and lifetime.get("duration"):
        return str(lifetime["duration"])
    return default


def gate_of(item: dict[str, Any]) -> dict[str, Any]:
    gate = item.get("gate")
    return gate if isinstance(gate, dict) else {}


def _sub_object(item: dict[str, Any], key: str) -> dict[str, Any]:
    """维度子对象；缺失或类型不对一律当空。"""

    value = item.get(key)
    return value if isinstance(value, dict) else {}


def damage_item(items: list[dict[str, Any]], label: str) -> dict[str, Any]:
    """挑出带伤害的那一个 item。

    不写 ``items[0]``：顺序是实现细节，哪天归一器先产条件再产伤害，
    ``items[0]`` 就会把条件当伤害用。
    """

    for item in items:
        payload = item.get("damage")
        if isinstance(payload, dict) and payload.get("dice"):
            return item
    raise CombatIntentError(f"{label} effect has no damage item")


# ---------------------------------------------------------------------------
# 归一：旧形状 → v2
# ---------------------------------------------------------------------------


def _looks_like_v2(raw: dict[str, Any]) -> bool:
    if set(raw) & LEGACY_ONLY_FIELDS:
        return False
    condition = raw.get("condition")
    if condition is not None and not isinstance(condition, dict):
        return False
    push = raw.get("push")
    return not (push is not None and not isinstance(push, dict))


def _legacy_to_v2(raw: dict[str, Any]) -> dict[str, Any] | None:
    """旧 flat item / 旧 rider → v2。认不出就返回 None。"""

    unknown = sorted(set(raw) - EFFECT_FIELDS_V2 - LEGACY_ONLY_FIELDS)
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

    if not item:
        return None
    return item


def normalize_effect_item(raw: Any) -> dict[str, Any] | None:
    """任意一种旧形状 → v2。认不出来返回 None；形状错则拒绝。

    幂等：已是 v2 的 item 原样校验后返回。
    """

    if not isinstance(raw, dict):
        return None
    if _looks_like_v2(raw):
        if not raw:
            return None
        validate_effect_item(raw, "normalized")
        return dict(raw)
    return _legacy_to_v2(raw)


def normalize_effect_items(raw_items: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_items, list):
        return []
    items: list[dict[str, Any]] = []
    for raw in raw_items:
        item = normalize_effect_item(raw)
        if item is not None:
            items.append(item)
    return items


def normalize_rider(raw: Any) -> tuple[str, dict[str, Any]] | None:
    """一条旧 rider → ``(source, item)``。

    `source` 是**生产方声明的**种类，不是从条件名反推的——反推会把
    ``{"kind":"condition","condition":"prone"}`` 写成 ``"prone"``，而旧事件写的是
    ``"condition"``。事件的 ``source_rider`` 保留它，replay 才不变。
    """

    item = normalize_effect_item(raw)
    if item is None:
        return None
    source = str((raw or {}).get("kind") or "")
    if not source:
        source = "push" if "push" in item else "condition"
    return source, item


def normalize_rider_items(raw_items: Any) -> list[tuple[str, dict[str, Any]]]:
    if not isinstance(raw_items, list):
        return []
    pairs: list[tuple[str, dict[str, Any]]] = []
    for raw in raw_items:
        pair = normalize_rider(raw)
        if pair is not None:
            pairs.append(pair)
    return pairs


#: 武器精通里真正回答"造成什么"的三种 kind。其余五种（`miss_damage` /
#: `light_extra_as_action` / `granted_attack`）改的是结算面或授予资格，
#: 不产生目标状态，按 §2 判据不进 item。
MASTERY_PAYLOAD_KINDS = frozenset({"apply_condition", "save_condition", "push"})


def normalize_mastery_row(raw: Any) -> tuple[str, dict[str, Any]] | None:
    """一条武器精通效果 → ``(source, item)``。不是载荷的 kind 返回 None。

    精通没有 rider 种类：``source`` 是空串，``condition.applied`` 因此不带
    ``source_rider``（与迁移前一致）。``on`` / ``requires_damage`` /
    ``once_per_turn`` 回答的是"这次命中的哪一面触发"，不是"目标身上落什么"，
    它们留在注册表里、由命中流程判断；只有载荷进 item。

    声明里没写 ``kind`` 的条目按"施加条件"读——命中侧早就在没有 kind 时这么
    默认了，数据里也确有这种条目（`sap` / `vex` / `slow` 的 entry 只带条件）。
    """

    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind") or ("apply_condition" if raw.get("condition") else ""))
    if kind not in MASTERY_PAYLOAD_KINDS:
        return None
    item: dict[str, Any] = {}
    gate: dict[str, Any] = {}
    if kind == "push":
        feet = int(raw.get("feet") or 0)
        if feet <= 0:
            return None
        item["push"] = {"feet": feet}
    else:
        code = str(raw.get("condition") or "")
        if not code:
            return None
        item["condition"] = {"code": code}
        # 倒下类没有写 duration 时是"直到站起来"；其余没写就是没有期限可言。
        duration = str(raw.get("duration") or ("until_stand" if kind == "save_condition" else ""))
        if duration:
            item["lifetime"] = {"duration": duration}
        if kind == "save_condition":
            dc = int(raw.get("dc") or 0)
            if dc <= 0:
                # DC 由命中方算好写进来；缺失说明声明有误，fail closed：
                # 不掷骰、也不施加条件，避免"必然失败"的豁免。
                return None
            gate["save"] = {"ability": str(raw.get("ability") or "con"), "dc": dc}
    size_at_most = str(raw.get("size_at_most") or "")
    if size_at_most:
        gate["size_at_most"] = size_at_most
    if gate:
        item["gate"] = gate
    return "", item


def normalize_outcome_row(row: dict[str, Any]) -> list[dict[str, Any]]:
    """一条 `save_action` 结果行 → 效果项列表。

    旧行是 ``{"damage": [{"dice","type"}, ...]}``（一到两段、各自独立抗性），
    新行直接是效果项。两种都收：旧数据零迁移是承诺。
    """

    damage = row.get("damage")
    if isinstance(damage, list):
        items: list[dict[str, Any]] = []
        for part in damage:
            if not isinstance(part, dict) or not part.get("dice"):
                continue
            payload: dict[str, Any] = {
                "dice": str(part["dice"]),
                "type": str(part.get("type") or ""),
            }
            if part.get("half") or row.get("half_on_success"):
                payload["half_on_success"] = True
            items.append({"damage": payload})
        return items
    item = normalize_effect_item(row)
    return [item] if item is not None else []


# ---------------------------------------------------------------------------
# 归一：spell_effects → (casting, items)
# ---------------------------------------------------------------------------

#: 施放程序：回答"什么时候能用、对谁、升环变什么"。它们不是效应，但也不是被丢弃
#: 的东西——它们按分区各有闭集，与效应项一起构成同一条法术的完整描述。
#: **按分区而不是一个大集合**：一个大集合就是垃圾桶，"剩下什么就进 casting"
#: 正是 #905 丢键的机制。
SPELL_CASTING_SECTIONS: dict[str, frozenset[str]] = {
    "procedure": frozenset({"mode", "trigger"}),
    "targeting": frozenset({"range", "target_count", "repeat_targets"}),
    "upcast": frozenset({
        "upcast_damage", "upcast_target_count", "upcast_healing",
        "upcast_flat", "mark_duration_hours_by_slot",
    }),
}
SPELL_CASTING_FIELDS = frozenset().union(*SPELL_CASTING_SECTIONS.values())

#: 回答"活多久"的字段。`duration_rounds` 在这里，不在 casting：几轮就是寿命，
#: 把它放进程只是因为"换算成 duration 词"的代码在那儿——那是换算的位置，
#: 不是语义的位置。换算仍由 `_duration_for` 负责，item 只带事实。
SPELL_LIFETIME_FIELDS = frozenset({"save_repeat", "concentration", "duration_rounds"})

#: 回答"凭什么抵抗"的字段：进 `gate` 维度，不进 casting。
SPELL_GATE_FIELDS = frozenset({"save", "target_creature_types"})

#: 回答"造成什么"的字段：进原子载荷（`target_scope` 进 `scope` 维度）。
SPELL_PAYLOAD_FIELDS = frozenset({
    "damage", "damage_type", "damage_type_choice", "half_on_success",
    "healing", "add_spell_ability",
    "temp_hp",
    "condition", "condition_duration",
    "ends_on",
    "removes_conditions",
    "push",
    "armor_class_bonus",
    "resist_choice",
    "extra_damage", "extra_damage_creature_types",
    "marks_target", "mark_damage", "mark_damage_type", "mark_duration_hours",
    "mark_retarget_range", "mark_find_skills",
    "target_scope",
    "level", "radius_ft", "magical",
})

#: `spell_effects` 的全部已知键（41）。不属于任何一组的键必须被拒绝，
#: 而不是像 #905 那样默认丢弃——那一次丢了 30 个键还没人发现。
SPELL_EFFECT_KEYS = (
    SPELL_CASTING_FIELDS | SPELL_LIFETIME_FIELDS | SPELL_GATE_FIELDS | SPELL_PAYLOAD_FIELDS
)


def normalize_spell_effect(effect: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """一条 `spell_effects` → ``(casting_shape, items)``。全键分派，未知键拒绝。

    ``casting_shape`` 是按 `SPELL_CASTING_SECTIONS` 分区的字典，不是"剩下什么"。
    这条函数只做分派，不做换算：`duration_rounds` 原样进 ``lifetime.rounds``，
    由 `_duration_for` 在施放时换成 duration 词。
    """

    unknown = sorted(set(effect) - SPELL_EFFECT_KEYS)
    if unknown:
        raise CombatIntentError(f"spell effect has unknown field(s): {unknown[0]}")

    mode = str(effect.get("mode") or "")

    casting: dict[str, dict[str, Any]] = {}
    for section, fields in SPELL_CASTING_SECTIONS.items():
        picked = {key: value for key, value in effect.items() if key in fields}
        if picked:
            casting[section] = picked

    gate: dict[str, Any] = {}
    if effect.get("save"):
        gate["save"] = {"ability": str(effect["save"])}
    if effect.get("target_creature_types"):
        gate["creature_types"] = list(effect["target_creature_types"])

    lifetime: dict[str, Any] = {}
    if effect.get("condition_duration"):
        lifetime["duration"] = str(effect["condition_duration"])
    if effect.get("duration_rounds"):
        lifetime["rounds"] = int(effect["duration_rounds"])
    if effect.get("ends_on"):
        lifetime["ends_on"] = effect["ends_on"]

    upkeep: dict[str, Any] = {}
    if effect.get("save_repeat"):
        upkeep["repeat_save"] = effect["save_repeat"]
    if effect.get("concentration"):
        upkeep["concentration"] = True

    items: list[dict[str, Any]] = []

    def _stamp(item: dict[str, Any], *, duration: str | None = None) -> dict[str, Any]:
        if gate:
            item["gate"] = dict(gate)
        life = dict(lifetime)
        if duration:
            life["duration"] = duration
        if life:
            item["lifetime"] = life
        if upkeep:
            item["upkeep"] = dict(upkeep)
        if effect.get("target_scope"):
            item["scope"] = str(effect["target_scope"])
        return item

    if effect.get("damage"):
        damage: dict[str, Any] = {"dice": str(effect["damage"])}
        if effect.get("damage_type_choice"):
            # 类型由施放时选。写一个空 `type` 会让下游把"火焰或寒冷"当成
            # "无类型"——那是把选择权丢在归一这一步。
            damage["type_choice"] = list(effect["damage_type_choice"])
        elif effect.get("damage_type"):
            damage["type"] = str(effect["damage_type"])
        if effect.get("half_on_success"):
            damage["half_on_success"] = True
        items.append(_stamp({"damage": damage}))
    if effect.get("healing"):
        heal: dict[str, Any] = {"dice": str(effect["healing"])}
        if effect.get("add_spell_ability"):
            heal["add_ability"] = True
        items.append(_stamp({"heal": heal}))
    if effect.get("temp_hp"):
        items.append(_stamp({"temp_hp": {"dice": str(effect["temp_hp"])}}))
    if effect.get("removes_conditions"):
        # 撤销排在施加之前：同一次施放里"解除旧的、挂上新的"就是读它的顺序。
        items.append(_stamp({"remove_condition": list(effect["removes_conditions"])}))
    if effect.get("condition"):
        condition: dict[str, Any] = {"code": str(effect["condition"])}
        items.append(_stamp({"condition": condition}))
    if mode == "stabilize":
        # `spare_the_dying` 的全部内容就是"目标获得 stable"；数据里没有 condition
        # 键，所以早先这条法术在 v2 里一个效应都没有。
        items.append(_stamp({"condition": {"code": "stable"}}, duration="until_healed"))
    if effect.get("push"):
        items.append(_stamp({"push": {"feet": int(effect["push"])}}))
    if effect.get("armor_class_bonus"):
        items.append(_stamp({"modifier": {"armor_class": int(effect["armor_class_bonus"])}}))
    if effect.get("resist_choice"):
        # 抗性从列表里**选一个**，不是全给。写成 `resistance: [...五个]` 会把
        # "选择"升级成"全部"，是比丢键更糟的失真。
        items.append(_stamp({"modifier": {"resistance_choice": list(effect["resist_choice"])}}))
    if effect.get("extra_damage"):
        extra: dict[str, Any] = {
            "dice": str(effect["extra_damage"]),
            "type": str(effect.get("damage_type") or ""),
        }
        if effect.get("extra_damage_creature_types"):
            extra["vs_creature_types"] = list(effect["extra_damage_creature_types"])
        items.append(_stamp({"extra_damage": extra}))
    if effect.get("marks_target"):
        mark: dict[str, Any] = {}
        if effect.get("mark_damage"):
            mark["damage"] = str(effect["mark_damage"])
        if effect.get("mark_damage_type"):
            mark["type"] = str(effect["mark_damage_type"])
        if effect.get("mark_duration_hours"):
            mark["duration_hours"] = int(effect["mark_duration_hours"])
        if effect.get("mark_retarget_range"):
            mark["retarget_ft"] = int(effect["mark_retarget_range"])
        if effect.get("mark_find_skills"):
            mark["grants_skills"] = list(effect["mark_find_skills"])
        items.append(_stamp({"mark": mark or {"kind": "marked"}}))
    if mode == "obscuring_zone":
        # `level` 在本表里只表示遮蔽等级（`fog_cloud` / `darkness` 各一次），
        # 与法术环级无关。半径与"是否魔法"同属这个区域事实，一并收进来。
        zone: dict[str, Any] = {}
        if effect.get("level"):
            zone["obscurement"] = str(effect["level"])
        if effect.get("radius_ft"):
            zone["radius_ft"] = int(effect["radius_ft"])
        if "magical" in effect:
            zone["magical"] = bool(effect["magical"])
        items.append(_stamp({"zone": zone}))
    if mode == "dispel":
        # 环阶上限由施放时的 slot 决定，目录里没有这个数——无线索就是无线索，
        # 不编一个默认值。
        items.append(_stamp({"dispel": {}}))
    if mode == "revive":
        items.append(_stamp({"revive": {}}))
    if mode == "teleport" and effect.get("range"):
        # `misty_step` 只有 `{mode, range, target_count, target_scope}`：位移距离
        # 就是射程。不为它造 item 的话，这条法术在 v2 里根本没有效应。
        items.append(_stamp({"teleport": {"feet": int(effect["range"])}}))
    return casting, items


# ---------------------------------------------------------------------------
# 渲染：item → 既有线上事件
# ---------------------------------------------------------------------------


def render_effect(
    item: dict[str, Any],
    source: str = "",
    *,
    target_id: str,
    source_actor_id: str,
    direction: int = 1,
    expires_after: int | None = None,
    spell_source: SpellSource | None = None,
    present_conditions: Container[str] = (),
) -> list[dict[str, Any]]:
    """把一个效果项渲染成事件列表。事件形状与迁移前逐字一致。

    ``direction`` 是推挤方向（+1 远离攻击者 / -1 靠近），由调用方按位置算；
    ``expires_after`` 是同回合的双倍撑时长补偿，也由调用方按回合经济算——
    这两件事都需要战场状态，不属于纯形状。

    ``source`` 是生产方声明的种类，进 ``source_rider``；法术没有 rider 种类，
    传空串，事件里就不出现这个键（迁移前法术事件本来也没有它）。

    ``spell_source`` 非空表示"这条效应是某次施放挂上的"。它只补施放侧的五个
    快照（来源法术 / 环阶 / 时长文本 / 重复豁免 DC / 选定的抗性类型），
    不改变载荷本身——载荷在设计上就不知道自己是法术还是怪物动作。

    ``present_conditions`` 用于 ``remove_condition``：只撤销目标身上真的有的
    条件。不存在的条件也发一条 ``condition.removed``，会让日志里出现一次
    没有发生过的移除。
    """

    events: list[dict[str, Any]] = []
    removed = item.get("remove_condition")
    if isinstance(removed, list):
        # 先撤销、后施加：`protection_from_poison` 同一刻解除 poisoned 并挂上
        # poison_resistant，先后顺序是它读起来的样子。
        for code in removed:
            if str(code) in present_conditions:
                events.append({
                    "type": "condition.removed", "target_id": target_id,
                    "condition": str(code),
                })
    push = item.get("push")
    if isinstance(push, dict):
        events.append({
            "type": "dnd2024.position.changed", "actor_id": target_id,
            # 双写：`feet` + `away_from` 是几何输入（reducer 优先读它们），
            # `distance` 是有符号的旧字段，供迁移前的重放与旧消费者读。
            "feet": int(push["feet"]),
            **({"away_from": source_actor_id} if source_actor_id else {}),
            "distance": direction * int(push["feet"]),
            "forced": True,
            "source_rider": "push",
        })
    condition = item.get("condition")
    if isinstance(condition, dict) and condition.get("code"):
        events.append(_condition_applied(
            item, condition, source,
            target_id=target_id, source_actor_id=source_actor_id,
            expires_after=expires_after, spell_source=spell_source,
        ))
    return events


def _condition_applied(
    item: dict[str, Any],
    condition: dict[str, Any],
    source: str,
    *,
    target_id: str,
    source_actor_id: str,
    expires_after: int | None,
    spell_source: SpellSource | None,
) -> dict[str, Any]:
    """``condition.applied`` 的两种来源各按自己的键序拼装。

    键序不是无所谓的：施放侧的事件是存档与日志里已有的那一串，换个顺序不会
    改变语义，却会让"逐字一致"这句话失去可验证性。
    """

    lifetime = _sub_object(item, "lifetime")
    upkeep = _sub_object(item, "upkeep")
    code = str(condition["code"])
    if spell_source is None:
        applied: dict[str, Any] = {
            "type": "condition.applied", "target_id": target_id,
            "condition": code,
            "source_actor_id": source_actor_id,
            **({"source_rider": source} if source else {}),
            "duration": duration_of(item),
        }
    else:
        applied = {
            "type": "condition.applied", "target_id": target_id,
            "condition": code,
            "duration": spell_source.duration_text,
            "source_actor_id": source_actor_id,
            "concentration_owner": source_actor_id if upkeep.get("concentration") else "",
            # 服务端来源快照：解除魔法只认这两个键，客户端不可声明。
            "source_spell_ref": spell_source.ref,
            "source_spell_level": int(spell_source.level),
        }
        if "ends_on" in lifetime:
            applied["ends_on"] = deepcopy(lifetime["ends_on"])
        if spell_source.resist_types:
            applied["resist_damage_types"] = list(spell_source.resist_types)
        if spell_source.save_dc is not None and upkeep.get("repeat_save"):
            applied["save_repeat"] = {
                "ability": str(upkeep["repeat_save"]),
                "dc": int(spell_source.save_dc),
            }
    if expires_after:
        applied["expires_after"] = int(expires_after)
    if condition.get("escape_dc"):
        applied["escape_dc"] = int(condition["escape_dc"])
    for key, value in (condition.get("meta") or {}).items():
        applied.setdefault(str(key), value)
    return applied

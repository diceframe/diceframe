"""角色物品、装备、关键物品写入辅助。"""

from __future__ import annotations

import copy
import logging
import math
import re
from typing import Any, Iterable

from .item_instances import (
    ItemIdentityError,
    ensure_item_instance_ids,
    find_instance_row,
    mint_item_instance_id,
    parse_item_target,
)

logger = logging.getLogger("trpg")

# GM 常把数量直接写进物品串（"回复药水x5"、"地图×2"）。识别并剥离这个后缀，
# 让数量进入 qty 字段而不是污染物品名。只认结尾的 x/X/× + 数字，避免误伤
# 名字里本就含 x 的条目。
_ITEM_QTY_SUFFIX = re.compile(r"^(.+?)\s*[xX×]\s*(\d{1,2})$")

_MAX_GRANT_QTY = 99

# narrative 装备操作允许显式指定的槽位。LLM 不是装备规则 authority：不在表内
# 的 slot 会被丢弃，由服务端按物品信息推断。
EQUIPMENT_SLOTS = frozenset({
    "main_hand", "off_hand", "body", "armor", "head", "hands",
    "waist", "feet", "back", "accessory", "pack",
})


def split_item_quantity(item_name: str) -> tuple[str, int]:
    """Split a trailing 'xN' quantity suffix from a loot item string."""
    name = str(item_name or "").strip()
    match = _ITEM_QTY_SUFFIX.match(name)
    if match:
        base = match.group(1).strip()
        quantity = int(match.group(2))
        if base and 1 <= quantity <= _MAX_GRANT_QTY:
            return base, quantity
    return name, 1


def normalized_reward_entries(
    item_names: Iterable[str],
    categories: dict[str, list[str]],
) -> list[dict[str, str]]:
    """Normalize offer item names into classified proposal rewards.

    Every transport that converts a persisted offer into a proposal must go
    through this helper so the delivery destination never depends on how the
    offer was confirmed.
    """

    rewards: list[dict[str, str]] = []
    for item_name in item_names:
        name = str(item_name or "").strip()[:120]
        if not name:
            continue
        rewards.append({"name": name, "category": classify_item(name, categories)})
    return rewards[:8]


def classify_item(item_name: str, categories: dict[str, list[str]]) -> str:
    """战利品归类：规则声明的 keywords 优先，其次是语言中立的兜底表。

    兜底表来自 `src/engine/item_categories.json`（五种语言）。以前是散在这个
    函数里的中文词表，德语/俄语的凭证、地图一律归不到 `key_item`（ADR-0015 §2）。
    """

    from src.engine.item_categories import key_item_keywords, misc_items

    name = str(item_name or "").strip()
    if not name:
        return ""
    folded = name.casefold()
    if folded in misc_items():
        return "misc"
    if any(keyword in folded for keyword in key_item_keywords()):
        return "key_item"
    for category, keywords in categories.items():
        for keyword in keywords:
            if keyword.casefold() in folded:
                return category.removesuffix("_keywords")
    return ""

def equipment_entry(item_name: str, declared_damage: int = 0) -> dict:
    """条目骨架：identity 优先，其次是调用方已经声明的数值。

    武器判定不再看显示名里的「剑/刀/弓/弩/杖…」：那让德语/俄语武器名一律
    落到 armor 分支（ADR-0015 §2/§3）。只有两种情况算武器 —— canonical
    表认得它，或者调用方为它提供了权威伤害（自定义武器）。
    """

    from src.engine.constants import weapon_damage as resolve_weapon_damage

    damage = resolve_weapon_damage(item_name) or int(declared_damage or 0)
    is_weapon = damage > 0
    return {
        "name": item_name,
        "type": "weapon" if is_weapon else "armor",
        "damage": damage if is_weapon else 0,
        "slot": "main_hand" if is_weapon else "body",
        "quality": "common",
    }


def append_unique_equipment(character_sheet: dict, item_name: str) -> None:
    ensure_item_instance_ids(character_sheet)
    equipment = character_sheet.setdefault("equipment", [])
    if any(item.get("name") == item_name for item in equipment):
        return
    entry = equipment_entry(item_name)
    entry["instance_id"] = mint_item_instance_id(character_sheet)
    equipment.append(entry)


def _validated_unit_value(value: Any) -> int | float | None:
    """Validate optional rule-neutral per-unit value metadata on a backpack row."""

    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError("unit_value must be a non-negative finite number")
    return value


def append_inventory_item(
    character_sheet: dict,
    item_name: str,
    effect: str = "",
    quality: str = "common",
    category: str = "",
    qty: int = 1,
    item_ref: str = "",
    base_item_ref: str = "",
    unit_value: int | float | None = None,
) -> None:
    """Append a new inventory row carrying its own instance identity.

    Rows are never merged across grants: the generic layer cannot know which
    item definitions carry per-instance ruleset state, and merging two grants
    would collapse two state slots into one.  A single grant of ``qty=N`` is
    one stack instance that keeps ``qty``; display-level aggregation by name
    (``item_counts``) is unaffected.  ``unit_value`` is opaque metadata (omitted
    from the row when not provided); this layer does not interpret its unit.
    """

    qty = max(1, int(qty or 1))
    item_ref = str(item_ref or "")
    base_item_ref = str(base_item_ref or "")
    clean_value = _validated_unit_value(unit_value)
    ensure_item_instance_ids(character_sheet)
    inventory = character_sheet.setdefault("inventory", [])
    new_item = {
        "name": item_name,
        "qty": qty,
        "effect": effect,
        "quality": quality,
        "instance_id": mint_item_instance_id(character_sheet),
    }
    if category:
        new_item["category"] = category
    if item_ref:
        new_item["item_ref"] = item_ref
    if base_item_ref:
        new_item["base_item_ref"] = base_item_ref
    if clean_value is not None:
        new_item["unit_value"] = clean_value
    inventory.append(new_item)


def add_owned_equipment_to_inventory(
    character_sheet: dict,
    item_name: str,
    *,
    quality: str = "common",
    qty: int = 1,
    item_ref: str = "",
    base_item_ref: str = "",
    unit_value: int | float | None = None,
) -> None:
    """Record an equipment item as owned but not currently equipped.

    Loot and purchases must not silently replace the character's active
    weapon.  Keeping the category on the inventory row lets an explicit
    equip action move it to the equipment list later.
    """

    append_inventory_item(
        character_sheet,
        item_name,
        quality=quality,
        category="equipment",
        qty=qty,
        item_ref=item_ref,
        base_item_ref=base_item_ref,
        unit_value=unit_value,
    )


def append_key_item(
    character_sheet: dict,
    item_name: str,
    note: str = "",
    category: str = "key_item",
    *,
    qty: int | None = None,
    item_ref: str = "",
    base_item_ref: str = "",
    unit_value: int | float | None = None,
) -> None:
    """Keep legacy notes unique while preserving metadata on counted grants."""
    value = _validated_unit_value(unit_value)
    count = max(1, int(qty)) if qty is not None else None
    key_items = character_sheet.setdefault("key_items", [])
    for item in key_items:
        if count is None:
            same_item = item.get("name") == item_name
        else:
            same_identity = (
                item.get("item_ref") == item_ref if item_ref
                else not item.get("item_ref") and item.get("name") == item_name
            )
            same_item = (
                same_identity and item.get("category") == category
                and (item.get("base_item_ref") or "") == base_item_ref
                and item.get("unit_value") == value
            )
        if not same_item:
            continue
        if count is not None:
            stored_count = item.get("qty")
            item["qty"] = (stored_count if type(stored_count) is int and stored_count > 0 else 1) + count
        if note and not item.get("note"):
            item["note"] = note
        if category and not item.get("category"):
            item["category"] = category
        return
    new_item: dict[str, Any] = {"name": item_name, "category": category}
    if note:
        new_item["note"] = note
    if count is not None:
        new_item["qty"] = count
    if item_ref:
        new_item["item_ref"] = item_ref
    if base_item_ref:
        new_item["base_item_ref"] = base_item_ref
    if value is not None:
        new_item["unit_value"] = value
    key_items.append(new_item)


def grant_classified_item(
    character_sheet: dict,
    item_name: str,
    category: str = "",
    qty: int = 1,
    item_ref: str = "",
    base_item_ref: str = "",
    unit_value: int | float | None = None,
) -> None:
    """Grant one already-classified item to a character sheet."""
    item_name = str(item_name or "").strip()
    if not item_name:
        return
    item_ref = str(item_ref or "")
    base_item_ref = str(base_item_ref or "")
    if category == "equipment":
        # Obtaining equipment is not the same action as equipping it.  Keep
        # the item owned in the backpack; only an explicit WEAPON/equip action
        # may move it into an active slot.  This prevents a new loot/purchase
        # from silently replacing the weapon currently in hand.
        add_owned_equipment_to_inventory(
            character_sheet, item_name, qty=qty, item_ref=item_ref,
            base_item_ref=base_item_ref, unit_value=unit_value,
        )
    elif category in ("key_item", "quest", "clue", "credential", "artifact"):
        counted = qty != 1 or item_ref or base_item_ref or unit_value is not None
        append_key_item(
            character_sheet, item_name, category=category, qty=qty if counted else None,
            item_ref=item_ref, base_item_ref=base_item_ref, unit_value=unit_value,
        )
    elif category == "cyberware":
        cyberware = character_sheet.setdefault("cyberware", [])
        if not any(item.get("name") == item_name for item in cyberware):
            cyberware.append({"name": item_name, "effect": ""})
    elif category == "pills":
        append_inventory_item(
            character_sheet, item_name, category="丹药", qty=qty, item_ref=item_ref,
            base_item_ref=base_item_ref, unit_value=unit_value,
        )
    else:
        append_inventory_item(
            character_sheet, item_name, qty=qty, item_ref=item_ref,
            base_item_ref=base_item_ref, unit_value=unit_value,
        )


def canonical_equipment_entry(item_name: str, rule=None) -> dict | None:
    """规则集 template.items 定义了该物品时，按 canonical 定义构造装备条目。

    规则集 canonical 定义是装备数值的 authority（damage/ac_bonus/item_key 等）；
    没有定义时返回 None，由调用方回退到名称推断。
    """

    if rule is None:
        return None
    template = getattr(rule, "template", None)
    item_defs = template.get("items") if isinstance(template, dict) else None
    if not isinstance(item_defs, dict) or not item_defs:
        return None
    from src.compat.item_names import canonical_item_key

    display_key = str(item_name or "").strip().casefold()
    if not display_key:
        return None
    item_key = canonical_item_key(item_name) or ""
    item_def = item_defs.get(item_key) if item_key else None
    if not isinstance(item_def, dict):
        item_def = None
        for candidate_key, candidate in item_defs.items():
            if (
                isinstance(candidate, dict)
                and str(candidate.get("name") or "").strip().casefold() == display_key
            ):
                item_key, item_def = str(candidate_key), candidate
                break
    if not isinstance(item_def, dict):
        return None
    item_type = str(item_def.get("type") or "").strip().casefold()
    entry: dict = {
        "name": str(item_def.get("name") or item_name),
        "quality": "common",
        "slot": "",
    }
    if item_key:
        entry["item_key"] = item_key
    if item_type == "weapon":
        entry.update({
            "type": "weapon",
            "damage": int(item_def.get("damage", 0) or 0),
            "slot": "main_hand",
        })
        if item_def.get("damage_dice"):
            entry["damage_dice"] = item_def["damage_dice"]
    elif item_type == "shield":
        entry.update({
            "type": "shield",
            "slot": "off_hand",
            "ac_bonus": int(item_def.get("ac_bonus", 0) or 0),
        })
    elif item_type == "armor":
        entry.update({
            "type": "armor",
            "slot": "armor",
            "armor_category": str(item_def.get("armor_category") or ""),
            "ac_base": int(item_def.get("ac_base", 0) or 0),
        })
        if "armor" in item_def:
            entry["armor"] = int(item_def["armor"] or 0)
        if "dex_cap" in item_def:
            entry["dex_cap"] = item_def["dex_cap"]
    elif item_type == "focus":
        entry["type"] = "focus"
    else:
        return None
    return entry


def _anonymous_row_ref(row: Any) -> str:
    """The ``item:<item_key>`` ref an identity-less row is counted under.

    Rows that carry an explicit ``item_ref`` return ``""``: their own ref is
    authoritative and is never replaced by a derived one.
    """

    if not isinstance(row, dict) or row.get("item_ref"):
        return ""
    item_key = str(row.get("item_key") or "").strip()
    return f"item:{item_key}" if item_key else ""


def _row_carries_ref(row: Any, item_ref: str) -> bool:
    """Whether a live row is the item ``item_ref`` names (explicit or derived)."""

    if not isinstance(row, dict) or not item_ref:
        return False
    explicit = str(row.get("item_ref") or "")
    if explicit:
        return explicit == item_ref
    return _anonymous_row_ref(row) == item_ref


def _find_inventory_row(
    inventory: list, item_name: str, item_ref: str = "", instance_id: str = "",
) -> tuple[int | None, dict | None]:
    """按实例 id、canonical item_key 或名称找一行 qty>0 的库存。

    指定 ``instance_id`` 时按实例精确定位；否则按 ``item_ref`` 或名称查找，
    但只在唯一匹配时成功：同名或同 ref 多行 = 无法唯一定位，一律 fail
    closed 而不是取第一行。
    """

    from src.compat.item_names import canonical_item_key

    if instance_id:
        found = find_instance_row(inventory, instance_id)
        if found is None:
            return None, None
        index, row = found
        if int(row.get("qty", 0) or 0) <= 0:
            return None, None
        if item_ref and not _row_carries_ref(row, item_ref):
            return None, None
        return index, row

    wanted_ref = str(item_ref or "")
    if wanted_ref:
        matches = [
            (index, row)
            for index, row in enumerate(inventory)
            if isinstance(row, dict)
            and int(row.get("qty", 0) or 0) > 0
            and _row_carries_ref(row, wanted_ref)
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            logger.warning(
                "背包存在多行同身份物品，需要指定实例，拒绝取件: %s", wanted_ref,
            )
        return None, None

    wanted_key = canonical_item_key(item_name) or ""
    wanted_name = str(item_name or "").strip().casefold()
    matches: list[tuple[int, dict]] = []
    for index, row in enumerate(inventory):
        if not isinstance(row, dict) or int(row.get("qty", 0) or 0) <= 0:
            continue
        row_key = str(row.get("item_key") or "")
        if (
            (wanted_key and row_key and row_key == wanted_key)
            or str(row.get("name") or "").strip().casefold() == wanted_name
        ):
            matches.append((index, row))
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        logger.warning(
            "背包存在同名多行，需要指定身份，拒绝取件: %s", item_name,
        )
    return None, None


def _split_target(item_ref: str, instance_id: str) -> tuple[str, str]:
    """Accept ``item:<id>@inst-<n>`` in ``item_ref`` as an instance target."""

    raw = str(item_ref or "")
    if "@" in raw:
        base, embedded = parse_item_target(raw)
        return base, instance_id or (embedded or "")
    return raw, instance_id


def take_from_inventory(
    character_sheet: dict, item_name: str, item_ref: str = "",
    *, instance_id: str = "",
) -> dict | None:
    """从背包取走 1 件物品，返回携带完整 metadata 的条目副本。

    qty 永远不会变成负数；数量减到 0 时移除该行。找不到返回 None。
    ``qty > 1`` 时拆出的一件获得新 instance id，原堆保留原 id 与剩余
    数量；``qty == 1`` 时整行移出并保留原 id。``item_ref`` 可为寻址串
    ``item:<id>@inst-<n>``，等价于同时传入 ``item_ref`` 与 ``instance_id``。
    """

    item_ref, instance_id = _split_target(item_ref, instance_id)
    ensure_item_instance_ids(character_sheet)
    inventory = character_sheet.setdefault("inventory", [])
    index, row = _find_inventory_row(
        inventory, item_name, item_ref, instance_id=instance_id,
    )
    if index is None or row is None:
        return None
    entry = copy.deepcopy(row)
    qty = int(row.get("qty", 1) or 1)
    if qty > 1:
        row["qty"] = qty - 1
        entry["qty"] = 1
        entry["instance_id"] = mint_item_instance_id(character_sheet)
    else:
        inventory.pop(index)
        entry["qty"] = 1
        if not entry.get("instance_id"):
            entry["instance_id"] = mint_item_instance_id(character_sheet)
    return entry


def return_equipment_to_inventory(character_sheet: dict, entry: dict) -> None:
    """把装备条目放回背包：整条 metadata 与实例身份随行，不与其他行合并。"""

    name = str(entry.get("name") or "").strip()
    if not name:
        return
    ensure_item_instance_ids(character_sheet)
    inventory = character_sheet.setdefault("inventory", [])
    entry = copy.deepcopy(entry)
    entry["qty"] = 1
    instance_id = entry.get("instance_id")
    if not instance_id:
        instance_id = mint_item_instance_id(character_sheet)
        entry["instance_id"] = instance_id
    if any(
        isinstance(row, dict) and row.get("instance_id") == instance_id
        for row in inventory
    ):
        raise ItemIdentityError(f"duplicate item instance id: {instance_id!r}")
    inventory.append(entry)


def _resolve_weapon_damage(
    entry: dict,
    requested_name: str,
    custom_damage: int | None,
    canonical_damage: int | None,
) -> int:
    """武器伤害 authority 顺序：规则集定义 > 物品自带 > 全局武器表 > legacy 值。"""

    if canonical_damage is not None:
        return max(0, int(canonical_damage))
    existing = int(entry.get("damage", 0) or 0)
    if existing > 0:
        return existing
    from src.engine.constants import weapon_damage

    name = str(entry.get("name") or requested_name)
    table_damage = weapon_damage(name) or weapon_damage(requested_name)
    if table_damage > 0:
        return int(table_damage)
    if isinstance(custom_damage, int) and custom_damage > 0:
        return custom_damage
    return 0


def _finalize_equipment_entry(
    entry: dict,
    requested_name: str,
    slot: str,
    custom_damage: int | None,
    rule=None,
) -> dict:
    """补全 type/slot/damage，使条目成为合法的装备槽条目。

    规则集 canonical 定义存在时整体采用它（item 自带杂项 metadata 保留）；
    slot authority：canonical 自带槽位 > 显式指定 > 物品自带 > 按类型推断。
    canonical 槽位为空（focus 等）时保持空，不强制占用部位。
    """

    canonical = canonical_equipment_entry(requested_name, rule)
    canonical_damage: int | None = None
    canonical_slot = ""
    if canonical is not None:
        if canonical.get("type") == "weapon":
            canonical_damage = int(canonical.get("damage", 0) or 0)
        canonical_slot = str(canonical.get("slot") or "")
        for key, value in entry.items():
            # canonical 定义的数值字段优先；物品自带的其它 metadata（effect 等）保留。
            if key not in canonical and key not in {"qty", "slot"}:
                canonical[key] = value
        entry = canonical
    else:
        inferred = equipment_entry(requested_name, int(custom_damage or 0))
        entry.setdefault("type", inferred.get("type", "armor"))
        entry.setdefault("quality", inferred.get("quality", "common"))
        if int(entry.get("damage", 0) or 0) == 0:
            entry.setdefault("damage", int(inferred.get("damage", 0) or 0))
    if canonical_slot:
        # 规则集 canonical 已绑定槽位：slot authority 在 canonical，LLM 显式
        # slot（即使在白名单内）也不得覆盖 —— 否则"板甲→main_hand"会把
        # 主手旧装备真的挤回背包，不只是显示问题。
        entry["slot"] = canonical_slot
    elif slot:
        # canonical 没有槽位定义（focus 等空 slot）或没有 canonical 时，
        # 才接受白名单内的显式 slot。
        entry["slot"] = slot
    if not str(entry.get("slot") or "") and canonical is None:
        entry["slot"] = "main_hand" if entry.get("type") == "weapon" else "body"
    # canonical 存在且槽位为空（focus）：保持空，不强制落到 body。
    if entry.get("type") == "weapon":
        damage = _resolve_weapon_damage(entry, requested_name, custom_damage, canonical_damage)
        if isinstance(custom_damage, int) and custom_damage > 0 and damage != custom_damage:
            logger.info(
                "武器 %s 伤害采用权威值 %d，忽略标签提供的 %d",
                requested_name, damage, custom_damage,
            )
        entry["damage"] = damage
    return entry


def equip_owned_item(
    character_sheet: dict,
    item_name: str,
    *,
    slot: str = "",
    custom_damage: int | None = None,
    legacy_gain: bool = False,
    rule=None,
    item_ref: str = "",
    instance_id: str = "",
) -> bool:
    """装备一件背包里的物品：inventory -1，目标槽旧装备返回背包。

    - 未拥有时默认 warning 并忽略，绝不凭空装备；
    - ``legacy_gain=True`` 是 legacy WEAPON 标签的兼容路径：旧 Prompt 把"获得
      武器"与"装备武器"混在同一标签里，未拥有时先获得 1 件再立即装备；
    - 装备条目携带物品自身 metadata 往返（equipment -> inventory -> equipment
      不丢 item_key/damage/slot 等），不从 display name 重猜。
    """

    name = str(item_name or "").strip()
    if not name:
        return False
    ensure_item_instance_ids(character_sheet)
    target_ref, target_instance = _split_target(item_ref, instance_id)
    inventory_rows = character_sheet.get("inventory")
    _index, candidate = _find_inventory_row(
        inventory_rows if isinstance(inventory_rows, list) else [],
        name, target_ref, instance_id=target_instance,
    )
    if isinstance(candidate, dict) and candidate.get("broken") is True:
        logger.warning("忽略装备已损坏物品: %s", name)
        return False
    entry = take_from_inventory(
        character_sheet, name, item_ref, instance_id=instance_id,
    )
    if entry is None:
        if not legacy_gain:
            logger.warning("忽略装备未拥有物品: %s", name)
            return False
        logger.info(
            "legacy WEAPON acquisition compatibility: %s 不在背包，先获得再装备", name,
        )
        entry = canonical_equipment_entry(name, rule) or equipment_entry(
            name, int(custom_damage or 0),
        )
        entry["qty"] = 1
        entry["instance_id"] = mint_item_instance_id(character_sheet)
    slot = str(slot or "").strip().lower()
    if slot and slot not in EQUIPMENT_SLOTS:
        logger.warning("未知装备槽位 %s，已丢弃（由服务端推断）: %s", slot, name)
        slot = ""
    entry = _finalize_equipment_entry(entry, name, slot, custom_damage, rule)
    target_slot = str(entry.get("slot") or "")
    equipment = character_sheet.setdefault("equipment", [])
    # ``accessory`` 是通用饰物槽（戒指 / 奇物 / 法器都落在这里），
    # 5e 允许同时佩戴多枚戒指与多件奇物，所以它不像武器/护甲槽那样"同槽
    # 顶掉旧件"。其他槽仍然一件。
    if target_slot and target_slot != "accessory":
        previous = next(
            (
                item for item in equipment
                if isinstance(item, dict) and str(item.get("slot") or "") == target_slot
            ),
            None,
        )
        if previous is not None:
            equipment.remove(previous)
            return_equipment_to_inventory(character_sheet, previous)
    equipment.append(entry)
    return True


def unequip_item(
    character_sheet: dict, item_name: str, *, instance_id: str = "",
) -> bool:
    """卸下当前装备中的一件并放回背包；未装备时 warning + no-op。"""

    from src.compat.item_names import canonical_item_key

    name = str(item_name or "").strip()
    if not name and not instance_id:
        return False
    ensure_item_instance_ids(character_sheet)
    equipment = character_sheet.setdefault("equipment", [])
    if instance_id:
        found = find_instance_row(equipment, instance_id)
        entry = found[1] if found is not None else None
    else:
        wanted_key = canonical_item_key(name) or ""
        wanted_name = name.casefold()
        matches = [
            item for item in equipment
            if isinstance(item, dict)
            and (
                (wanted_key and str(item.get("item_key") or "") == wanted_key)
                or str(item.get("name") or "").strip().casefold() == wanted_name
            )
        ]
        entry = matches[0] if len(matches) == 1 else None
    if entry is None:
        logger.warning("忽略卸下未装备的物品: %s", name or instance_id)
        return False
    equipment.remove(entry)
    return_equipment_to_inventory(character_sheet, entry)
    return True


def remove_destroyed_item(
    character_sheet: dict, item_ref: str, *, instance_id: str = "",
) -> bool:
    """Drop one destroyed row (by instance) or the unique row carrying a ref.

    A legacy event without ``instance_id`` is only replayed when exactly one
    live row matches its ref; multiple copies are ambiguous and fail closed
    instead of guessing which one was destroyed.  A missing row is a replay
    no-op, not an error.
    """

    target = str(item_ref or "")
    if "@" in target:
        target, embedded = parse_item_target(target)
        instance_id = instance_id or (embedded or "")
    if not target and not instance_id:
        return False
    ensure_item_instance_ids(character_sheet)
    removed = False
    for key in ("inventory", "equipment"):
        rows = character_sheet.get(key)
        if not isinstance(rows, list):
            continue
        if instance_id:
            matches = [
                index for index, row in enumerate(rows)
                if isinstance(row, dict) and row.get("instance_id") == instance_id
            ]
            if not matches:
                continue
            index = matches[0]
            if target and not _row_carries_ref(rows[index], target):
                raise ItemIdentityError(
                    f"item instance {instance_id!r} does not carry {target!r}"
                )
            rows.pop(index)
            removed = True
            continue
        matches = [
            index for index, row in enumerate(rows)
            if _row_carries_ref(row, target)
        ]
        if len(matches) > 1:
            raise ItemIdentityError(
                f"cannot destroy {target!r} without an instance_id: "
                f"{len(matches)} live rows match"
            )
        if matches:
            rows.pop(matches[0])
            removed = True
    return removed

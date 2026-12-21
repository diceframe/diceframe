"""Legacy flat effect/rider shapes → v2 effect items.

The legacy keys and the conversion live here, in a leaf module, so
``effect_items`` stays under the size ratchet while the v2 closed sets stay
there as the single source of truth.  The caller passes ``known_fields`` (the
v2 closed set) so this module never imports the catalogue it validates
against.
"""

from __future__ import annotations

from typing import Any

from .primitives import CombatIntentError

#: 旧 rider 的四种 kind。读的一方要一直认识它们。
LEGACY_RIDER_KINDS = frozenset({"condition", "prone", "grapple", "push"})

#: 旧 rider / 旧平铺 item 才有的键。出现即走归一路径，不当作 v2 直接收。
LEGACY_ONLY_FIELDS = frozenset({
    "kind", "distance", "duration", "escape_dc", "max_target_size",
    "save", "half_on_success", "save_repeat",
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


__all__ = [
    "LEGACY_ONLY_FIELDS", "LEGACY_RIDER_KINDS", "legacy_to_v2", "looks_like_v2",
]

"""引擎全局机械默认值与 canonical 查表 —— 单一数据源。

两条纪律（ADR-0015 §2/§3）：

- **这里只放与语言无关的 identity**。战斗/谜题等「语言触发模式」在
  `src/engine/intent/locales/<lang>/intents.json`（稳定 ID）；物品/护甲的
  **显示名 → identity 映射**在 `src/compat/item_names.py`。
- **查表以 canonical key 为键**，不以显示名为键。以前 `WEAPON_DAMAGE` 用
  「中文 + 英文 + 日文」三份显示名当键，德语/俄语局的武器查不到就回退默认伤害 ——
  那是 locale 改变机制，不是文案缺口。

消费方用 `weapon_damage()` / `weapon_damage_dice()` / `armor_spec()`：它们先按
canonical key 直查，再走 compat 别名解析，旧存档里的显示名因此继续可用。
"""

from __future__ import annotations

from typing import Any

DEFAULT_HP_FORMULA = "5 + con * 3"

#: Canonical item key → fixed damage (legacy fallback; dice damage wins when the
#: rule declares it). Values are language-independent.
WEAPON_DAMAGE: dict[str, int] = {
    "unarmed": 2,
    "dagger": 4,
    "knife": 5,
    "shortsword": 5,
    "iron_sword": 6,
    "longsword": 7,
    "scimitar": 7,
    "rapier": 5,
    "greatsword": 10,
    "battleaxe": 9,
    "greataxe": 11,
    "mace": 7,
    "warhammer": 8,
    "club": 4,
    "quarterstaff": 3,
    "staff": 3,
    "wand": 3,
    "arcane_focus": 3,
    "spear": 7,
    "pike": 8,
    "halberd": 9,
    "longbow": 6,
    "shortbow": 5,
    "crossbow": 7,
    "dart": 4,
    "revolver": 8,
    "pistol": 7,
    "shotgun": 12,
    "hunting_rifle": 10,
    "smg": 9,
    "rifle": 10,
    "flashlight": 1,
    "machete": 5,
    "leather_armor": 2,
    "chain_mail": 4,
    "plate_armor": 6,
    "shield": 2,
}

#: Canonical item key → damage dice. Consumed only when the rule declares
#: `critical_damage=double_damage_dice`; the fixed value above stays the default.
WEAPON_DAMAGE_DICE: dict[str, str] = {
    "dagger": "1d4",
    "knife": "1d4",
    "shortsword": "1d6",
    "iron_sword": "1d8",
    "longsword": "1d8",
    "scimitar": "1d6",
    "rapier": "1d8",
    "greatsword": "2d6",
    "battleaxe": "1d8",
    "greataxe": "1d12",
    "mace": "1d6",
    "warhammer": "1d8",
    "quarterstaff": "1d6",
    "staff": "1d6",
    "spear": "1d6",
    "pike": "1d10",
    "halberd": "1d10",
    "longbow": "1d8",
    "shortbow": "1d6",
    "crossbow": "1d8",
    "dart": "1d4",
}

#: Canonical armour key → lite AC model. light: full DEX; medium: capped DEX;
#: heavy: fixed AC; shield: bonus. Unlisted armour keeps the legacy summation.
ARMOR_LITE: dict[str, dict[str, Any]] = {
    "leather_armor": {"category": "light", "ac_base": 11, "dex_cap": None},
    "chain_mail": {"category": "heavy", "ac_base": 16, "dex_cap": 0},
    "scale_mail": {"category": "medium", "ac_base": 14, "dex_cap": 2},
    "breastplate": {"category": "medium", "ac_base": 14, "dex_cap": 2},
    "plate_armor": {"category": "heavy", "ac_base": 18, "dex_cap": 0},
    "shield": {"category": "shield", "ac_bonus": 2},
    "wooden_shield": {"category": "shield", "ac_bonus": 2},
}


def _resolve(name: object) -> str:
    """Canonical key for a name or key, in either spelling."""

    from src.compat.item_names import canonical_item_key

    text = str(name or "").strip().casefold()
    if not text:
        return ""
    if text in WEAPON_DAMAGE or text in ARMOR_LITE or text in WEAPON_DAMAGE_DICE:
        return text
    return canonical_item_key(text)


def weapon_damage(name: object) -> int:
    """Fixed weapon damage for a canonical key or any display spelling."""

    return int(WEAPON_DAMAGE.get(_resolve(name), 0) or 0)


def weapon_damage_dice(name: object) -> str:
    """Damage dice for a canonical key or any display spelling."""

    return WEAPON_DAMAGE_DICE.get(_resolve(name), "")


def armor_spec(name: object) -> dict[str, Any] | None:
    """Lite armour spec for a canonical key or any display spelling."""

    return ARMOR_LITE.get(_resolve(name))
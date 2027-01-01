"""IT-7：物品完整性强制（rarity 必填 / 机制通道 / guided_choice）。

断言落在加载边界 ``validate_item_declarations``：内置包（``core:`` 前缀）
缺声明是红，外部包缺声明只是 warning，形状写错对任何包都是红。
"""

from __future__ import annotations

import copy
import json
import logging

import pytest

from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    SRD_SCOPE_RE,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.worn import ITEM_RARITIES
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


@pytest.fixture(scope="module")
def bundle():
    return Dnd2024Runtime().load_bundle("en")


class _PatchedBundle:
    """Patch item rows of the real bundle while keeping its manifest."""

    def __init__(self, bundle, patches: dict[str, dict]) -> None:
        self._bundle = bundle
        self._patches = patches

    def get(self, kind: str, entity_id: str = ""):
        patched = self._patches.get(entity_id) if kind == "item" else None
        if patched is not None:
            return patched
        return self._bundle.get(kind, entity_id)

    def list(self, kind: str):
        rows = self._bundle.list(kind)
        if kind != "item":
            return rows
        return [self._patches.get(str(row.get("id") or ""), row) for row in rows]

    def __getattr__(self, name: str):
        return getattr(self._bundle, name)


def _patched(bundle, item_id: str, mutate) -> _PatchedBundle:
    item = json.loads(json.dumps(bundle.get("item", item_id)))
    mutate(item)
    return _PatchedBundle(bundle, {item_id: item})


class _Manifest:
    def __init__(self, bundle_id: str) -> None:
        self.bundle_id = bundle_id


class _StubBundle:
    """Minimal bundle double; ``bundle_id=None`` means "no manifest at all"."""

    def __init__(self, items: list[dict], *, bundle_id: str | None = "test:pack") -> None:
        self._items = [copy.deepcopy(item) for item in items]
        if bundle_id is not None:
            self.manifest = _Manifest(bundle_id)

    def get(self, kind: str, entity_id: str = ""):
        return None

    def list(self, kind: str):
        return list(self._items) if kind == "item" else []


def _magic_items(bundle) -> list[dict]:
    return [
        item for item in bundle.list("item")
        if item.get("rarity") != "none"
    ]


# --------------------------------------------------------------------------
# 真实内容包：声明齐不齐
# --------------------------------------------------------------------------

def test_every_bundled_item_declares_a_known_rarity(bundle) -> None:
    items = list(bundle.list("item"))
    assert items
    for item in items:
        assert item.get("rarity") in ITEM_RARITIES, item.get("id")
    validate_item_declarations(bundle)


def test_every_magic_item_declares_a_mechanism_channel(bundle) -> None:
    magic = _magic_items(bundle)
    assert magic
    ac_only: list[str] = []
    for item in magic:
        channels = {
            "worn": bool(item.get("worn")),
            "activation": item.get("activation") is not None,
            "ac_bonus": "ac_bonus" in item,
            "permanent_effect": item.get("permanent_effect") is not None,
            "weapon_riders": bool(item.get("weapon_riders")),
            "armor_overrides": item.get("armor_overrides") is not None,
            "reference": item.get("automation_level") == "reference",
        }
        assert any(channels.values()), item["id"]
        if channels["ac_bonus"] and not channels["worn"] and not channels["activation"]:
            ac_only.append(str(item["id"]))
    # 两件 +1 护甲/盾牌只有 ac_bonus 一条通道；漏认它会把真实载体判死。
    assert {"chain_mail_plus_1", "shield_plus_1"} <= set(ac_only)


def test_only_guided_items_carry_a_guided_choice(bundle) -> None:
    guided = [
        item for item in bundle.list("item")
        if item.get("automation_level") == "guided"
    ]
    assert guided
    for item in guided:
        choice = item.get("guided_choice")
        assert isinstance(choice, str) and choice.strip(), item["id"]
    for item in bundle.list("item"):
        if item.get("automation_level") != "guided":
            assert "guided_choice" not in item, item["id"]


# --------------------------------------------------------------------------
# 内置包：缺声明在加载边界拒绝
# --------------------------------------------------------------------------

def test_builtin_item_without_rarity_fails_at_load(bundle) -> None:
    patched = _patched(bundle, "longsword_plus_1", lambda item: item.pop("rarity"))

    with pytest.raises(ItemActivationError) as error:
        validate_item_declarations(patched)

    message = str(error.value)
    assert "longsword_plus_1" in message
    assert "rarity" in message


def test_magic_item_without_any_channel_fails_at_load(bundle) -> None:
    def mutate(item: dict) -> None:
        item.pop("worn", None)
        item["automation_level"] = "deterministic"

    patched = _patched(bundle, "longsword_plus_1", mutate)

    with pytest.raises(ItemActivationError) as error:
        validate_item_declarations(patched)

    message = str(error.value)
    assert "longsword_plus_1" in message
    assert "worn" in message


def test_ac_bonus_is_a_mechanism_channel(bundle) -> None:
    for item_id in ("chain_mail_plus_1", "shield_plus_1"):
        item = bundle.get("item", item_id)
        assert "worn" not in item and "activation" not in item
        assert "ac_bonus" in item
        validate_item_declarations(_PatchedBundle(bundle, {item_id: item}))


def test_reference_magic_item_needs_no_channel(bundle) -> None:
    def mutate(item: dict) -> None:
        item.pop("worn", None)
        item["automation_level"] = "reference"

    validate_item_declarations(_patched(bundle, "longsword_plus_1", mutate))


# --------------------------------------------------------------------------
# guided_choice
# --------------------------------------------------------------------------

def test_guided_item_without_guided_choice_fails_at_load(bundle) -> None:
    patched = _patched(
        bundle, "brooch_of_shielding", lambda item: item.pop("guided_choice"),
    )

    with pytest.raises(ItemActivationError, match="guided_choice"):
        validate_item_declarations(patched)


def test_non_guided_item_with_guided_choice_fails_at_load(bundle) -> None:
    def mutate(item: dict) -> None:
        item["guided_choice"] = "player: do it by hand"

    patched = _patched(bundle, "longsword_plus_1", mutate)

    with pytest.raises(ItemActivationError, match="without automation_level guided"):
        validate_item_declarations(patched)


@pytest.mark.parametrize("choice", ["", "   ", 7, None])
def test_guided_choice_must_be_a_non_empty_string(bundle, choice) -> None:
    def mutate(item: dict) -> None:
        item["guided_choice"] = choice

    patched = _patched(bundle, "brooch_of_shielding", mutate)

    with pytest.raises(ItemActivationError, match="non-empty string"):
        validate_item_declarations(patched)


def test_every_packaged_guided_item_localizes_its_guided_choice() -> None:
    """英文 fallback 住在物品 JSON；中文文案住在 zh-CN locale 的字段覆盖。"""

    runtime = Dnd2024Runtime()
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    guided_ids = [
        item["id"] for item in en.list("item")
        if item.get("automation_level") == "guided"
    ]
    # 4 件黄金集 + I0-B 余下 93 件 guided 物品（IT-20 转过 2 件，IT-22 转过
    # potion_of_speed，IT-25 转过 dagger_of_venom，IT-27a 转过 5 件，
    # IT-31 转过 periapt_of_health，IT-33 转过 robe_of_the_archmagi）+ IT-21 的 2 件矮人魔法物品
    assert len(guided_ids) == 94
    for item_id in guided_ids:
        en_item = en.get("item", item_id)
        zh_item = zh.get("item", item_id)
        assert en_item["guided_choice"].startswith("player: "), item_id
        assert zh_item["guided_choice"].startswith("玩家："), item_id
        assert zh_item["guided_choice"] != en_item["guided_choice"], item_id
        # 语言层只覆盖展示文案，机制字段原样保留。
        assert zh_item["automation_level"] == "guided", item_id
        assert en_item["rarity"] == zh_item["rarity"], item_id


# --------------------------------------------------------------------------
# srd_scope：来源书（source_ref）与 SRD 范围（srd_scope）双语义
# --------------------------------------------------------------------------

_BOOK_PREFIXES = ("dmg-2024:", "phb-2024:")


def test_every_srd_book_sourced_magic_item_declares_srd_scope(bundle) -> None:
    scoped = [
        item for item in bundle.list("item")
        if str(item.get("content_pack") or "") == "srd-5.2.1"
        and str(item.get("source_ref") or "").startswith(_BOOK_PREFIXES)
    ]
    # 14 件黄金集 + I0-A 的 32 件 deterministic SRD 魔法物品
    # + IT-9 的 16 个通用附魔层（护甲 +1/+2/+3、抗性护甲 ×10、武器 +1/+2/+3）
    # + IT-10 的 6 本手册/宝典（永久属性修正）+ I0-B 的 97 件 guided 物品
    # + I0-C 的 3 件带 cast_fixed 的 deterministic 物品
    # + IT-12 的 4 件 worn advantage 物品
    # + IT-13 的 4 件限时状态物品
    # + IT-14 的 6 件限时属性设定物品
    # + IT-16 的 1 件武器作用域加值/熟练物品（射手护腕）
    # + IT-19 的 54 件 D 类 reference 魔法物品（纯叙事物品，无机制通道）
    # + IT-20 的 2 件附伤魔法武器（vicious_weapon / sword_of_life_stealing）
    # + IT-21 的 2 件矮人魔法物品（belt_of_dwarvenkind / dwarven_thrower）
    # + IT-26 的 1 件状态附伤魔法武器（flame_tongue）
    assert len(scoped) == 258
    for item in scoped:
        scope = item.get("srd_scope")
        assert isinstance(scope, str) and SRD_SCOPE_RE.fullmatch(scope), item["id"]
        assert scope.startswith("srd-5.2.1:p"), item["id"]


def test_srd_scoped_item_without_srd_scope_fails_at_load(bundle) -> None:
    patched = _patched(bundle, "staff_of_healing", lambda item: item.pop("srd_scope"))

    with pytest.raises(ItemActivationError, match="missing srd_scope"):
        validate_item_declarations(patched)


@pytest.mark.parametrize(
    "scope",
    [
        "dmg-2024:treasure:staff-of-healing",
        "srd-5.2.1",
        "srd-5.2.1:p0:magic-item:1",
        "srd-5.2.1:p210:",
        "",
        None,
        17,
    ],
)
def test_srd_scope_shape_errors_always_raise(scope) -> None:
    item = {
        **_PACK_MAGIC, "content_pack": "srd-5.2.1",
        "source_ref": "dmg-2024:treasure:pack-magic", "srd_scope": scope,
    }

    with pytest.raises(ItemActivationError, match="srd_scope must be"):
        validate_item_declarations(_StubBundle([item]))


def test_external_bundle_missing_srd_scope_only_warns(caplog) -> None:
    missing = {
        **_PACK_MAGIC, "id": "pack_missing_scope",
        "content_pack": "srd-5.2.1",
        "source_ref": "dmg-2024:treasure:pack-magic",
    }
    not_srd_scoped = [
        # SRD 自身来源的条目不需要再给 SRD 引用。
        {
            **_PACK_MAGIC, "id": "pack_srd_source",
            "content_pack": "srd-5.2.1", "source_ref": "srd-5.2.1:p91:equipment",
        },
        # 属于别的来源包：内容包不是 SRD 主包，不要求 srd_scope。
        {
            **_PACK_MAGIC, "id": "pack_phb_pack",
            "content_pack": "phb-2024", "source_ref": "phb-2024:feat:pack-magic",
        },
    ]

    with caplog.at_level(
        logging.WARNING, logger="src.rulesets.dnd2024.items.activation",
    ):
        validate_item_declarations(_StubBundle([missing, *not_srd_scoped]))

    messages = [record.getMessage() for record in caplog.records]
    assert any("pack_missing_scope" in m and "srd_scope" in m for m in messages)
    # 另外两条仍会因缺穿戴通道告警，但绝不能因 srd_scope 告警。
    assert not any("pack_srd_source" in m and "srd_scope" in m for m in messages)
    assert not any("pack_phb_pack" in m and "srd_scope" in m for m in messages)


# --------------------------------------------------------------------------
# 外部包：缺声明只是 warning，形状错仍然拒绝
# --------------------------------------------------------------------------

_PACK_POTION = {
    "schema_version": 1, "kind": "item", "id": "pack_potion",
    "automation_level": "deterministic", "item_type": "potion",
    "activation": {
        "cost": "action", "target": "self",
        "effect": {"mode": "healing", "healing": "1d4"},
    },
}
_PACK_MAGIC = {
    "schema_version": 1, "kind": "item", "id": "pack_magic",
    "automation_level": "deterministic", "item_type": "ring", "rarity": "rare",
}
_PACK_GUIDED = {
    "schema_version": 1, "kind": "item", "id": "pack_guided",
    "automation_level": "guided", "item_type": "potion", "rarity": "rare",
    "activation": {
        "cost": "action", "target": "self",
        "effect": {"mode": "healing", "healing": "1d4"},
    },
}


@pytest.mark.parametrize("bundle_id", ["test:pack", None])
def test_external_bundle_missing_completeness_warns(
    caplog, bundle_id: str | None,
) -> None:
    pack = _StubBundle(
        [_PACK_POTION, _PACK_MAGIC, _PACK_GUIDED], bundle_id=bundle_id,
    )

    with caplog.at_level(
        logging.WARNING, logger="src.rulesets.dnd2024.items.activation",
    ):
        validate_item_declarations(pack)

    messages = [record.getMessage() for record in caplog.records]
    assert any("pack_potion" in m and "rarity" in m for m in messages)
    assert any("pack_magic" in m and "no worn" in m for m in messages)
    assert any("pack_guided" in m and "guided_choice" in m for m in messages)


def test_external_bundle_shape_errors_still_raise() -> None:
    bad_rarity = {**_PACK_POTION, "rarity": "mythic"}
    with pytest.raises(ItemActivationError, match="unknown item rarity"):
        validate_item_declarations(_StubBundle([bad_rarity]))

    bad_choice = {**_PACK_GUIDED, "guided_choice": 7}
    with pytest.raises(ItemActivationError, match="non-empty string"):
        validate_item_declarations(_StubBundle([bad_choice]))

    stray_choice = {**_PACK_POTION, "rarity": "none", "guided_choice": "player: x"}
    with pytest.raises(ItemActivationError, match="without automation_level guided"):
        validate_item_declarations(_StubBundle([stray_choice]))

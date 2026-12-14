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
        bundle, "potion_of_heroism", lambda item: item.pop("guided_choice"),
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

    patched = _patched(bundle, "potion_of_heroism", mutate)

    with pytest.raises(ItemActivationError, match="non-empty string"):
        validate_item_declarations(patched)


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

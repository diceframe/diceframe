"""SRD 5.2.1 item weights: content coverage, load validation and totals.

``weight_lb`` is the weight of one unit.  Every ordinary item with a printed
SRD weight carries it; the generic "Varies" placeholders stay unknown rather
than inventing a number, and the pure carrying helpers never turn an unknown
weight into zero.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from src.rulesets.dnd2024.character.carrying import (
    carried_weight_lb,
    carrying_state,
)
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_item_declarations,
    validate_weight_declaration,
)
from src.rulesets.dnd2024.items.composition import resolve_item
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

ROOT = Path(__file__).resolve().parents[2]
BUNDLE_ROOT = ROOT / "templates" / "rulesets" / "dnd2024_srd"
PACKAGES_DIR = BUNDLE_ROOT / "content" / "equipment_packages"

#: Ordinary items whose SRD entry says "Varies" with no single form chosen
#: (generic artisan's tools / musical instrument / holy symbol).  They stay
#: weightless-unknown on purpose: enough data would mean picking a form, and
#: that choice belongs to the table, not to this pack.
VARYING_PLACEHOLDERS = frozenset({
    "artisans_tools",
    "holy_symbol",
    "musical_instrument",
})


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


class _StubBundle:
    """Minimal third-party bundle double (no manifest -> non-strict)."""

    def __init__(self, items: list[dict]) -> None:
        self._items = items

    def get(self, kind: str, entity_id: str = ""):
        return None

    def list(self, kind: str):
        return list(self._items) if kind == "item" else []


def _patched(bundle, item_id: str, mutate) -> _PatchedBundle:
    item = json.loads(json.dumps(bundle.get("item", item_id)))
    mutate(item)
    return _PatchedBundle(bundle, {item_id: item})


def _package_refs() -> set[str]:
    refs: set[str] = set()
    for path in sorted(PACKAGES_DIR.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        for grant in payload.get("item_grants") or []:
            refs.add(str(grant.get("item_ref") or ""))
    return refs


def test_every_ordinary_item_is_weighted_except_the_three_varies_placeholders(
    bundle,
) -> None:
    items = bundle.list("item")
    ordinary = [item for item in items if item.get("rarity") == "none"]
    assert len(items) == 358
    assert len(ordinary) == 115
    missing = {item["id"] for item in ordinary if "weight_lb" not in item}
    assert missing == VARYING_PLACEHOLDERS
    for item in ordinary:
        if item["id"] in VARYING_PLACEHOLDERS:
            continue
        validate_weight_declaration(item)
        assert item["weight_lb"] >= 0


def test_starting_equipment_refs_are_all_accounted_for(bundle) -> None:
    refs = _package_refs()
    assert len(refs) == 50
    unweighted = {
        ref for ref in refs
        if ref.removeprefix("item:") in VARYING_PLACEHOLDERS
    }
    assert unweighted == {
        "item:artisans_tools", "item:holy_symbol", "item:musical_instrument",
    }
    for ref in sorted(refs - unweighted):
        item = bundle.get("item", ref.removeprefix("item:"))
        assert "weight_lb" in item, ref
        validate_weight_declaration(item)
    # The real "Varies" generics surface through the unknown list instead of
    # silently weighing zero.
    total, unknown = carried_weight_lb(
        bundle, [{"item_ref": "item:holy_symbol", "qty": 1}],
    )
    assert total == Decimal(0)
    assert unknown == ["item:holy_symbol"]


def test_unit_weights_for_ammunition_packs_and_fractional_items(bundle) -> None:
    assert bundle.get("item", "arrows")["weight_lb"] == 0.05
    assert bundle.get("item", "bolts")["weight_lb"] == 0.075
    assert bundle.get("item", "dart")["weight_lb"] == 0.25
    assert bundle.get("item", "entertainer_pack")["weight_lb"] == 58.5
    assert bundle.get("item", "potion_of_healing")["weight_lb"] == 0.5
    assert bundle.get("item", "viol")["weight_lb"] == 1
    # 20 arrows weigh 1 lb, 20 bolts 1 1/2 lb; qty multiplies unit weight.
    assert carried_weight_lb(
        bundle, [{"item_ref": "item:arrows", "qty": 20}],
    ) == (Decimal("1.0"), [])
    assert carried_weight_lb(
        bundle, [{"item_ref": "item:bolts", "qty": 20}],
    ) == (Decimal("1.5"), [])
    assert carried_weight_lb(
        bundle, [{"item_ref": "item:javelin", "qty": 8}],
    ) == (Decimal("16"), [])


def test_explicit_zero_is_known_weightless_not_unknown(bundle) -> None:
    for item_id in (
        "sling", "parchment", "dice", "gaming_set", "druidic_focus_mistletoe",
    ):
        assert bundle.get("item", item_id)["weight_lb"] == 0
        total, unknown = carried_weight_lb(
            bundle, [{"item_ref": f"item:{item_id}", "qty": 1}],
        )
        assert total == 0
        assert unknown == []


@pytest.mark.parametrize(
    "value",
    [0, 0.05, 0.000001, 55, 58.5, None],
)
def test_legal_weight_values_load(value) -> None:
    item = {"id": "thing", "weight_lb": value}
    validate_weight_declaration(item)


@pytest.mark.parametrize(
    "value",
    [
        True, False, "5", -1, -0.5, float("nan"), float("inf"), float("-inf"),
        0.1234567, [1], {"lb": 1},
    ],
)
def test_malformed_weight_values_are_rejected(value) -> None:
    with pytest.raises(ItemActivationError, match="weight_lb"):
        validate_weight_declaration({"id": "thing", "weight_lb": value})


def test_invalid_weight_fails_the_bundle_load_boundary_for_any_pack(bundle) -> None:
    patched = _patched(bundle, "longsword", lambda item: item.update(weight_lb=True))
    with pytest.raises(ItemActivationError, match="weight_lb"):
        validate_item_declarations(patched)

    stub_item = {
        "schema_version": 1,
        "kind": "item",
        "id": "test_blade",
        "source_ref": "test:blade",
        "automation_level": "deterministic",
        "rarity": "none",
        "item_type": "weapon",
        "weight_lb": "heavy",
    }
    with pytest.raises(ItemActivationError, match="weight_lb"):
        validate_item_declarations(_StubBundle([stub_item]))


def test_enchantment_layer_cannot_declare_weight_and_inherits_the_base(bundle) -> None:
    patched = _patched(
        bundle, "armor_plus_1", lambda item: item.update(weight_lb=55),
    )
    with pytest.raises(ItemActivationError, match="weight_lb"):
        validate_item_declarations(patched)

    resolved = resolve_item(bundle, "item:armor_plus_1", "item:chain_mail")
    assert resolved is not None
    assert resolved["weight_lb"] == 55
    total, unknown = carried_weight_lb(
        bundle,
        [{"item_ref": "item:armor_plus_1", "base_item_ref": "item:chain_mail", "qty": 1}],
    )
    assert total == Decimal("55")
    assert unknown == []


def test_base_without_weight_is_reported_for_both_layer_and_base(bundle) -> None:
    def drop(item: dict) -> None:
        item.pop("weight_lb", None)

    bare_base = _patched(bundle, "chain_mail", drop)
    assert resolve_item(bare_base, "item:armor_plus_1", "item:chain_mail") is not None
    total, unknown = carried_weight_lb(
        bare_base,
        [{"item_ref": "item:armor_plus_1", "base_item_ref": "item:chain_mail", "qty": 1}],
    )
    assert total == Decimal(0)
    assert unknown == ["item:armor_plus_1", "item:chain_mail"]

    # A layer whose base is missing resolves to None and is reported, not crashed.
    total, unknown = carried_weight_lb(
        bundle,
        [{"item_ref": "item:armor_plus_1", "base_item_ref": "item:not_an_armor", "qty": 1}],
    )
    assert total == Decimal(0)
    assert unknown == ["item:armor_plus_1"]


def test_unknown_magic_item_weight_is_listed_not_counted(bundle) -> None:
    assert "weight_lb" not in bundle.get("item", "ring_of_protection")
    total, unknown = carried_weight_lb(
        bundle,
        [
            {"item_ref": "item:longsword", "qty": 2},
            {"item_ref": "item:ring_of_protection", "qty": 1},
        ],
    )
    assert total == Decimal("6")
    assert unknown == ["item:ring_of_protection"]
    state = carrying_state(
        bundle,
        strength=16,
        size="medium",
        rows=[
            {"item_ref": "item:longsword", "qty": 2},
            {"item_ref": "item:ring_of_protection", "qty": 1},
        ],
    )
    assert state["carried_weight_lb"] == 6
    assert state["unknown_weight_item_refs"] == ["item:ring_of_protection"]


def test_gold_counts_fifty_coins_to_a_pound_once(bundle) -> None:
    total, unknown = carried_weight_lb(
        bundle, [{"item_ref": "item:longsword", "qty": 1}], coins_gp=50,
    )
    assert total == Decimal("4")
    assert unknown == []
    assert carried_weight_lb(bundle, [], coins_gp=0)[0] == 0
    assert carried_weight_lb(bundle, [], coins_gp=25)[0] == Decimal("0.5")
    for illegal in (-5, True, "50", float("nan")):
        assert carried_weight_lb(bundle, [], coins_gp=illegal)[0] == 0


def test_qty_zero_and_invalid_rows_are_ignored(bundle) -> None:
    total, unknown = carried_weight_lb(
        bundle,
        [
            {"item_ref": "item:longsword", "qty": 0},
            {"item_ref": "item:longsword", "qty": True},
            {"item_ref": "item:longsword"},
        ],
    )
    assert total == Decimal("3")
    assert unknown == []

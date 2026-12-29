"""IT-24：耗充能附伤接入统一命中触发窗口（Staff of Striking #216）。

``weapon_riders`` 行可以声明 ``charge_cost``：带它的行不在被动命中通道自动
触发，而是作为统一 ``hit_trigger`` 窗口的第四个提供者（``source: "item"``）
供玩家选择充能数；结算走与物品激活同一份 ``charge_spend_events``（Use Magic
Device 免收骰迹 + ``item.charge_spent``），再按充能数缩放骰式并入既有
``hit_riders`` 伤害实例。首件落地 #216 Staff of Striking；耗尽最后充能后的
「掷 1d20 变回非魔法短棍」无机制，物品保持 guided 并收窄 ``guided_choice``。
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.engine.player_control import set_control
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.hit_trigger_candidates import effective_state
from src.rulesets.dnd2024.combat.hit_triggers import _normalize_hit_trigger_pick
from src.rulesets.dnd2024.combat.item_triggers import (
    ITEM_TRIGGER_PREFIX,
    item_charge_eligible,
    item_charge_remaining,
    item_hit_trigger_rows,
    item_trigger_pick_settlement,
)
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.visibility import public_pending_decisions
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.charges import (
    charge_spend_events,
    charges_of,
    validate_charges_declaration,
)
from src.rulesets.dnd2024.items.weapon_riders import (
    RIDER_CHARGE_DICE_RE,
    WEAPON_RIDER_CHARGE_COST_KEYS,
    WEAPON_RIDER_KEYS,
    charge_rider_dice,
    rider_charge_cost,
    validate_weapon_riders_declaration,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_magic_items_it20 import (  # noqa: E402
    GOBLIN,
    PLAYER,
    SequenceRng,
    _attack_events,
    _combat_with,
    _patched_item,
)

STAFF = "item:staff_of_striking"
STAFF_ID = "staff_of_striking"
INSTANCE_ID = "inst-1"
TRIGGER_ID = "item:staff_of_striking@inst-1"

_ITEMS_DIR = (
    Path(__file__).resolve().parents[2]
    / "templates" / "rulesets" / "dnd2024_srd" / "content" / "items"
)
_LOCALES_DIR = (
    Path(__file__).resolve().parents[2]
    / "templates" / "rulesets" / "dnd2024_srd" / "locales"
)

EXPECTED_ROW = {
    "on": "hit",
    "dice": "1d6",
    "damage_type": "force",
    "attack_kinds": ["melee_weapon"],
    "charge_cost": {"min": 1, "max": 3},
}
EN_GUIDED = (
    "player: when expending the last charge, roll 1d20; "
    "on a 1, the staff becomes a nonmagical Quarterstaff"
)
ZH_GUIDED = "玩家：消耗最后一点充能时掷 1d20，掷出 1 则法杖变为非魔法短棍"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


def _raw_item(item_id: str) -> dict[str, Any]:
    return json.loads(
        (_ITEMS_DIR / f"{item_id}.json").read_text(encoding="utf-8"),
    )


def _raw_locale(locale: str, item_id: str) -> dict[str, Any]:
    return json.loads(
        (_LOCALES_DIR / locale / "items" / f"{item_id}.json").read_text(
            encoding="utf-8",
        ),
    )


def _window(instance) -> dict[str, Any] | None:
    pending = ruleset_runtime.state(instance)["combat"].get("pending_decisions")
    return next(
        (row for row in pending or [] if row.get("kind") == "hit_trigger"),
        None,
    )


def _row(instance) -> dict[str, Any] | None:
    window = _window(instance)
    if window is None:
        return None
    return next(
        (
            row for row in window.get("triggers") or []
            if row.get("source") == "item"
        ),
        None,
    )


def _state(instance) -> dict[str, Any]:
    return instance.get_character_sheet("gm")["ruleset_character"]


def _charge_entry(instance) -> dict[str, Any]:
    state = _state(instance)["equipment"]["item_state"][INSTANCE_ID]
    return state["charges"]


def _charges(instance) -> int:
    return int(_charge_entry(instance)["current"])


def _set_charges(instance, value: int) -> None:
    _charge_entry(instance)["current"] = value


def _refusal(resolved: dict[str, Any]) -> str:
    if resolved.get("error"):
        return str(resolved["error"])
    return " ".join(str(item) for item in resolved.get("errors") or [])


def _attack(engine, instance, *, rolls=(15,), weapon_ref: str = STAFF) -> dict[str, Any]:
    resolved = _attack_events(engine, instance, weapon_ref, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved


def _resolve_decision(
    engine, instance, *, option: str, trigger: dict[str, Any] | None = None,
    rolls=(), submitted_by: str = "gm",
) -> dict[str, Any]:
    window = _window(instance)
    assert window is not None
    version = ruleset_runtime.state(instance)["version"]
    body: dict[str, Any] = {
        "intent_id": f"it24-decision-{version}",
        "type": "decision.resolve",
        "expected_version": version,
        "submitted_by": submitted_by,
        "decision_id": window["decision_id"],
        "option": option,
    }
    if trigger is not None:
        body["trigger"] = trigger
    return engine.resolve_intent(instance, body, SequenceRng(list(rolls)))


def _choose(engine, instance, trigger: dict[str, Any], rolls=()) -> list[dict]:
    resolved = _resolve_decision(
        engine, instance, option="choice", trigger=trigger, rolls=rolls,
    )
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _done(engine, instance, rolls=()) -> list[dict]:
    resolved = _resolve_decision(engine, instance, option="done", rolls=rolls)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _force_riders(events: list[dict]) -> list[dict]:
    return [
        event for event in events
        if event.get("type") == "resource.changed"
        and event.get("resource") == "hp"
        and event.get("feature_id") == "weapon_rider"
    ]


def _of_type(events: list[dict], event_type: str) -> list[dict]:
    return [event for event in events if event.get("type") == event_type]


# ---------------------------------------------------------------------------
# 1. 数据、文案与计数
# ---------------------------------------------------------------------------


def test_staff_raw_item_declares_charges_and_charge_rider() -> None:
    raw = _raw_item(STAFF_ID)
    assert raw["automation_level"] == "guided"
    assert raw["guided_choice"] == EN_GUIDED
    assert raw["charges"] == {"max": 10}
    assert raw["recharge"] == {"on": "dawn", "amount": "1d6+4"}
    assert raw["weapon_riders"] == [EXPECTED_ROW]
    assert raw["worn"] == [
        {"mode": "attack_bonus", "value": 3, "applies_to": "this_weapon"},
        {"mode": "damage_bonus", "value": 3, "applies_to": "this_weapon"},
    ]
    assert validate_charges_declaration(raw) == 10


def test_staff_locales_narrow_guided_choice_and_describe_automation() -> None:
    en = _raw_locale("en", STAFF_ID)["fields"]
    zh = _raw_locale("zh-CN", STAFF_ID)["fields"]
    assert en["name"] == "Staff of Striking"
    assert zh["name"] == "打击法杖"
    assert en["guided_choice"] == EN_GUIDED
    assert en["guided_choice"].startswith("player: ")
    assert zh["guided_choice"] == ZH_GUIDED
    assert zh["guided_choice"].startswith("玩家：")
    assert en["guided_choice"] != zh["guided_choice"]
    assert "tracked by hand" not in en["guided_choice"]
    assert "10 点充能" not in en["guided_choice"]
    assert "10 charges" in en["description"]
    assert "per charge" in en["description"]
    assert "tracked by hand" not in en["description"]
    assert "1d6+4" in zh["description"]
    assert "手工记录" not in zh["description"]
    assert "非魔法短棍" in zh["description"]


def test_staff_stays_guided_and_layers_do_not_move(runtime, bundle) -> None:
    validate_item_declarations(runtime.load_bundle("en"))
    validate_item_declarations(runtime.load_bundle("zh-CN"))
    items = list(bundle.list("item"))
    magic = [item for item in items if item["rarity"] != "none"]
    scoped = [
        item for item in items
        if str(item.get("source_ref") or "").startswith(("dmg-2024:", "phb-2024:"))
    ]
    tiers: dict[str, int] = {}
    for item in items:
        tier = str(item.get("automation_level") or "")
        tiers[tier] = tiers.get(tier, 0) + 1
    assert len(items) == 362
    assert len(magic) == 247
    assert len(scoped) == 247
    assert tiers == {"deterministic": 156, "guided": 102, "reference": 104}
    staff = bundle.get("item", STAFF_ID)
    assert staff["automation_level"] == "guided"
    assert staff["guided_choice"] == EN_GUIDED
    assert staff["name"] == "Staff of Striking"


# ---------------------------------------------------------------------------
# 2. 声明校验与 helper
# ---------------------------------------------------------------------------


def test_charge_cost_vocabulary_and_helpers(bundle) -> None:
    assert "charge_cost" in WEAPON_RIDER_KEYS
    assert WEAPON_RIDER_CHARGE_COST_KEYS == {"min", "max"}
    assert RIDER_CHARGE_DICE_RE.pattern == r"^[1-9]\d*d(?:4|6|8|10|12|20)$"
    assert rider_charge_cost(EXPECTED_ROW) == {"min": 1, "max": 3}
    assert rider_charge_cost({"on": "hit", "dice": "1d6"}) is None
    assert rider_charge_cost({"charge_cost": {"min": True, "max": 2}}) is None
    assert charge_rider_dice("1d6", 2) == "2d6"
    assert charge_rider_dice("2d6", 3) == "6d6"
    with pytest.raises(ItemActivationError):
        charge_rider_dice("1d6+2", 2)
    with pytest.raises(ItemActivationError):
        charge_rider_dice("1d6", 0)
    # Real packaged row validates.
    item = deepcopy(bundle.get("item", STAFF_ID))
    validate_weapon_riders_declaration(item)
    # Ranged form + weapon damage type are allowed shapes on a charge row.
    item["weapon_riders"][0]["attack_kinds"] = ["ranged_weapon"]
    item["weapon_riders"][0]["damage_type"] = "weapon"
    validate_weapon_riders_declaration(item)
    assert item["charges"]["max"] == 10


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda item: item.pop("charges"), "requires the item to declare charges"),
        (
            lambda item: item["charges"].__setitem__("max", 2),
            "exceeds the item's charges.max",
        ),
        (
            lambda item: item["weapon_riders"][0]["charge_cost"].__setitem__("min", 0),
            "positive integer",
        ),
        (
            lambda item: item["weapon_riders"][0]["charge_cost"].__setitem__("max", 0),
            "positive integer",
        ),
        (
            lambda item: item["weapon_riders"][0]["charge_cost"].update({"min": 3, "max": 2}),
            "at least charge_cost.min",
        ),
        (
            lambda item: item["weapon_riders"][0].__setitem__("charge_cost", 1),
            "must be an object",
        ),
        (
            lambda item: item["weapon_riders"][0]["charge_cost"].__setitem__("per", 1),
            "unknown field",
        ),
        (
            lambda item: item["weapon_riders"][0]["charge_cost"].__setitem__("max", True),
            "positive integer",
        ),
        (
            lambda item: item["weapon_riders"][0].__setitem__("on", "crit"),
            "only allowed on a hit rider",
        ),
        (
            lambda item: item["weapon_riders"][0].__setitem__("dice", "1d6+2"),
            "plain dice formula",
        ),
        (
            lambda item: item["weapon_riders"][0].__setitem__("dice", "3"),
            "plain dice formula",
        ),
        (
            lambda item: item["weapon_riders"][0].__setitem__(
                "save", {"ability": "con", "dc": 15, "condition": "prone"},
            ),
            "cannot be combined with save",
        ),
        (
            lambda item: item["weapon_riders"][0].__setitem__("gain_temp_hp", True),
            "only allowed on a crit rider",
        ),
        (
            lambda item: item["weapon_riders"].append(deepcopy(item["weapon_riders"][0])),
            "may declare only one charge_cost row",
        ),
    ],
)
def test_charge_cost_rejects_bad_declarations(bundle, mutate, message) -> None:
    item = deepcopy(bundle.get("item", STAFF_ID))
    mutate(item)
    with pytest.raises(ItemActivationError, match=message):
        validate_weapon_riders_declaration(item)


def test_load_boundary_reports_charge_rider_errors(bundle) -> None:
    missing = _patched_item(
        bundle, STAFF_ID, lambda item: item.pop("charges"),
    )
    with pytest.raises(ItemActivationError, match="requires the item to declare charges"):
        validate_item_declarations(missing)
    too_high = _patched_item(
        bundle, STAFF_ID,
        lambda item: item["charges"].__setitem__("max", 2),
    )
    with pytest.raises(ItemActivationError, match="exceeds the item's charges.max"):
        validate_item_declarations(too_high)


# ---------------------------------------------------------------------------
# 3. 被动通道排除：带 charge_cost 的行绝不自动触发
# ---------------------------------------------------------------------------


def test_charge_rider_is_not_applied_by_the_passive_hit_path(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _attack(engine, instance)
    assert _row(instance) is not None
    events = _done(engine, instance, rolls=[1, 1, 1, 1])
    assert _force_riders(events) == []
    assert _of_type(events, "dnd2024.item.charge_spent") == []
    assert _of_type(events, "dnd2024.item.charge_roll") == []
    assert _charges(instance) == 10
    hp = [
        event for event in _of_type(events, "resource.changed")
        if event.get("resource") == "hp"
    ]
    assert hp and hp[0]["damage_type"] == "bludgeoning"


# ---------------------------------------------------------------------------
# 4. 候选行与过滤
# ---------------------------------------------------------------------------


def test_staff_hit_opens_hit_trigger_with_item_charge_row(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _attack(engine, instance)
    window = _window(instance)
    assert window is not None
    assert window["options"] == ["choice", "done"]
    assert [row["source"] for row in window["triggers"]] == ["item"]
    row = _row(instance)
    assert row is not None
    assert row["trigger_id"] == TRIGGER_ID
    assert row["source"] == "item"
    assert row["name"] == "Staff of Striking"
    assert row["damage_dice"] == "1d6"
    assert row["damage_types"] == ["force"]
    assert row["charge_cost"] == {"min": 1, "max": 3, "available": 10}
    assert row["cost"] == {"slot": "", "resources": [], "timing": ""}
    assert row["once_per_turn"] is False
    # Internal ledger fields travel in the authoritative decision only.
    assert row["owner"] == STAFF
    assert row["item_ref"] == STAFF
    assert row["instance_id"] == INSTANCE_ID


def test_zero_charges_offers_no_window_and_no_rider(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _set_charges(instance, 0)
    resolved = _attack(engine, instance)
    assert _window(instance) is None
    assert _row(instance) is None
    events = resolved["event_batch"]["events"]
    assert _of_type(events, "dnd2024.decision.pending") == []
    assert _force_riders(events) == []
    assert _charges(instance) == 0


def test_unattuned_staff_offers_no_charge_rider(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF, attuned=False)
    _attack(engine, instance)
    assert _window(instance) is None
    assert _row(instance) is None


class _StubEngine:
    """Narrow engine face used to exercise candidate filters without combat."""

    def __init__(
        self, bundle, *, distance: int = 5, creature_type: str = "humanoid",
        canonical: dict[str, Any] | None = None, payload: dict[str, Any] | None = None,
        charges: int = 10, attuned: bool = True, qty: int = 1, worn: bool = True,
    ) -> None:
        self.bundle = bundle
        self.distance = distance
        self.creature_type = creature_type
        self.payload = payload or {
            "equipment": (
                [{
                    "item_ref": STAFF, "instance_id": INSTANCE_ID, "qty": qty,
                }] if worn else []
            ),
            "inventory": [],
        }
        self.canonical = canonical or {
            "equipment": {
                "items": (
                    [{"instance_id": INSTANCE_ID, "item_ref": STAFF}]
                    if worn else []
                ),
                "item_state": {
                    INSTANCE_ID: {"charges": {"current": charges}},
                },
            },
            "attunement": {
                "refs": [f"{STAFF}@{INSTANCE_ID}"] if attuned else [],
            },
        }

    def _distance(self, combat, first, second) -> int:
        return self.distance

    def _actor_view(self, instance, combat, actor_id) -> dict[str, Any]:
        return {"creature_type": self.creature_type, "actor_id": actor_id}

    def _canonical_for_actor(self, instance, actor_id) -> dict[str, Any]:
        return self.canonical

    def _activation_payload(self, instance, actor) -> dict[str, Any]:
        return self.payload


def _row_bucket(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "kind": "player", "actor_id": PLAYER, "worn": {"weapon_riders": {STAFF: rows}},
    }


def _stub_weapon(**overrides) -> dict[str, Any]:
    weapon = {
        "weapon_ref": f"{STAFF}@{INSTANCE_ID}",
        "item_ref": STAFF,
        "instance_id": INSTANCE_ID,
        "damage_type": "bludgeoning",
        "range": 5,
    }
    weapon.update(overrides)
    return weapon


def test_item_rows_filter_attack_kind_creature_type_and_budget(bundle) -> None:
    base = deepcopy(bundle.get("item", STAFF_ID)["weapon_riders"][0])
    state = SimpleNamespace(picked=set(), item_charges={})
    melee = _StubEngine(bundle)
    offered = item_hit_trigger_rows(
        melee, None, {}, _row_bucket([base]), state,
        weapon=_stub_weapon(), target_id=GOBLIN,
    )
    assert [row["trigger_id"] for row in offered] == [TRIGGER_ID]
    # Ranged form (thrown at distance): melee_weapon row does not fire.
    ranged = _StubEngine(bundle, distance=15)
    thrown = _stub_weapon(thrown_range=20)
    assert item_hit_trigger_rows(
        ranged, None, {}, _row_bucket([base]), state,
        weapon=thrown, target_id=GOBLIN,
    ) == []
    ranged_row = {**base, "attack_kinds": ["ranged_weapon"]}
    assert item_hit_trigger_rows(
        ranged, None, {}, _row_bucket([ranged_row]), state,
        weapon=thrown, target_id=GOBLIN,
    )[0]["charge_cost"]["available"] == 10
    # Creature type filter.
    dragon_row = {**base, "vs_creature_types": ["dragon"]}
    assert item_hit_trigger_rows(
        melee, None, {}, _row_bucket([dragon_row]), state,
        weapon=_stub_weapon(), target_id=GOBLIN,
    ) == []
    # Picked row is not offered again; budget preview hides rows below min.
    picked_state = SimpleNamespace(picked={TRIGGER_ID}, item_charges={})
    assert item_hit_trigger_rows(
        melee, None, {}, _row_bucket([base]), picked_state,
        weapon=_stub_weapon(), target_id=GOBLIN,
    ) == []
    empty = _StubEngine(bundle, charges=0)
    assert item_hit_trigger_rows(
        empty, None, {}, _row_bucket([base]), state,
        weapon=_stub_weapon(), target_id=GOBLIN,
    ) == []
    # Instance-level gates: unattuned copy, stacked row, unequipped instance.
    for blocked in (
        _StubEngine(bundle, attuned=False),
        _StubEngine(bundle, qty=2),
        _StubEngine(bundle, worn=False),
    ):
        assert item_hit_trigger_rows(
            blocked, None, {}, _row_bucket([base]), state,
            weapon=_stub_weapon(), target_id=GOBLIN,
        ) == []
    preview = SimpleNamespace(picked=set(), item_charges={INSTANCE_ID: 2})
    reduced = item_hit_trigger_rows(
        melee, None, {}, _row_bucket([base]), preview,
        weapon=_stub_weapon(), target_id=GOBLIN,
    )[0]
    assert reduced["charge_cost"]["available"] == 2
    # The "weapon" sentinel resolves through the attacking weapon's type.
    sentinel_row = {**base, "damage_type": "weapon"}
    resolved = item_hit_trigger_rows(
        melee, None, {}, _row_bucket([sentinel_row]), state,
        weapon=_stub_weapon(damage_type="slashing"), target_id=GOBLIN,
    )[0]
    assert resolved["damage_types"] == ["slashing"]


# ---------------------------------------------------------------------------
# 5. pick 校验与预览预算
# ---------------------------------------------------------------------------


def _assert_refused(engine, instance, trigger: dict[str, Any], message: str) -> None:
    window_before = _window(instance)
    resolved = _resolve_decision(engine, instance, option="choice", trigger=trigger)
    assert resolved["ok"] is False
    assert message in _refusal(resolved)
    assert _window(instance)["decision_id"] == window_before["decision_id"]


@pytest.mark.parametrize(
    ("charges", "message"),
    [
        (0, "selected charge count is not available"),
        (4, "selected charge count is not available"),
        (True, "selected charge count is not available"),
        ("2", "selected charge count is not available"),
        (None, "selected charge count is not available"),
    ],
)
def test_charge_pick_rejects_out_of_range_values(
    runtime, charges, message,
) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _attack(engine, instance)
    _assert_refused(
        engine, instance, {"trigger_id": TRIGGER_ID, "charges": charges}, message,
    )


def test_charge_pick_is_bounded_by_available_pool(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _set_charges(instance, 2)
    _attack(engine, instance)
    assert _row(instance)["charge_cost"]["available"] == 2
    _assert_refused(
        engine, instance, {"trigger_id": TRIGGER_ID, "charges": 3},
        "selected charge count is not available",
    )
    assert _charges(instance) == 2
    events = _choose(engine, instance, {"trigger_id": TRIGGER_ID, "charges": 2})
    spent = _of_type(events, "dnd2024.item.charge_spent")
    assert [event["amount"] for event in spent] == [2]
    assert _charges(instance) == 0


def test_pick_normalization_rejects_charges_on_non_item_rows(bundle) -> None:
    feature_row = {
        "trigger_id": "feature:divine_strike",
        "source": "feature",
        "damage_types": ["radiant"],
        "damage_dice": "1d8",
        "cost": {"slot": "", "resources": [], "timing": ""},
    }
    with pytest.raises(CombatIntentError, match="no charge cost"):
        _normalize_hit_trigger_pick(
            feature_row, {"trigger_id": "feature:divine_strike", "charges": 1},
        )
    item_without_cost = {
        "trigger_id": TRIGGER_ID,
        "source": "item",
        "damage_types": ["force"],
    }
    with pytest.raises(CombatIntentError, match="no charge cost"):
        _normalize_hit_trigger_pick(item_without_cost, {"trigger_id": TRIGGER_ID})
    row = {
        "trigger_id": TRIGGER_ID,
        "source": "item",
        "damage_types": ["force"],
        "damage_dice": "1d6",
        "charge_cost": {"min": 1, "max": 3, "available": 2},
    }
    assert _normalize_hit_trigger_pick(row, {"trigger_id": TRIGGER_ID}) == {
        "trigger_id": TRIGGER_ID, "damage_type": "force", "charges": 1,
    }
    assert _normalize_hit_trigger_pick(
        row, {"trigger_id": TRIGGER_ID, "charges": 2},
    )["charges"] == 2
    with pytest.raises(CombatIntentError, match="selected charge count"):
        _normalize_hit_trigger_pick(
            row, {"trigger_id": TRIGGER_ID, "charges": 3},
        )


def test_effective_state_deducts_item_charges_and_hides_picked_row(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _attack(engine, instance)
    window = _window(instance)
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, PLAYER)
    state = effective_state(
        engine, instance, combat, actor,
        [{"trigger_id": TRIGGER_ID, "charges": 2}],
    )
    assert state.item_charges == {INSTANCE_ID: 8}
    assert TRIGGER_ID in state.picked
    rows = item_hit_trigger_rows(
        engine, instance, combat, actor, state,
        weapon=deepcopy(window["attack"]["weapon"]), target_id=GOBLIN,
    )
    assert rows == []
    # Without a pick the canonical pool is read through the same helper.
    fresh = effective_state(engine, instance, combat, actor, [])
    assert item_charge_remaining(engine, instance, actor, fresh, INSTANCE_ID) == 10
    assert _charges(instance) == 10


# ---------------------------------------------------------------------------
# 6. 结算：扣费事件、独立伤害实例、重击与抗性
# ---------------------------------------------------------------------------


def test_spending_two_charges_emits_charge_event_and_2d6_rider(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _attack(engine, instance)
    events = _choose(
        engine, instance,
        {"trigger_id": TRIGGER_ID, "charges": 2},
        rolls=[3, 4, 5, 6],
    )
    spent = _of_type(events, "dnd2024.item.charge_spent")
    assert len(spent) == 1
    assert spent[0]["item_ref"] == STAFF
    assert spent[0]["instance_id"] == INSTANCE_ID
    assert spent[0]["amount"] == 2
    assert _of_type(events, "dnd2024.item.charge_roll") == []
    riders = _force_riders(events)
    assert len(riders) == 1
    rider = riders[0]
    assert rider["damage_type"] == "force"
    assert rider["owner_ref"] == STAFF
    assert rider["source_actor_id"] == PLAYER
    assert rider["critical"] is False
    assert len(rider["rolls"]) == 2
    assert rider["amount"] == sum(rider["rolls"])
    assert rider["delta"] == -rider["amount"]
    # Charge spending is a cost: it lands before any damage in the batch.
    spent_index = events.index(spent[0])
    rider_index = events.index(rider)
    assert spent_index < rider_index
    bludgeoning = [
        event for event in _of_type(events, "resource.changed")
        if event.get("resource") == "hp" and event.get("damage_type") == "bludgeoning"
    ]
    assert bludgeoning and events.index(bludgeoning[0]) > spent_index
    assert _charges(instance) == 8


def test_omitting_charges_defaults_to_the_declared_minimum(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _attack(engine, instance)
    events = _choose(engine, instance, {"trigger_id": TRIGGER_ID}, rolls=[2, 5])
    spent = _of_type(events, "dnd2024.item.charge_spent")
    assert [event["amount"] for event in spent] == [1]
    rider = _force_riders(events)[0]
    assert rider["rolls"] == [5]
    assert rider["amount"] == 5
    assert _charges(instance) == 9


def test_critical_hit_doubles_the_charge_rider_dice(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    resolved = _attack(engine, instance, rolls=[20])
    critical_check = next(
        event for event in _of_type(resolved["event_batch"]["events"], "check.resolved")
        if event.get("kind") == "attack"
    )
    assert critical_check["natural"] == 20 and critical_check["critical"] is True
    events = _choose(
        engine, instance, {"trigger_id": TRIGGER_ID, "charges": 2}, rolls=[4] * 8,
    )
    rider = _force_riders(events)[0]
    assert len(rider["rolls"]) == 4
    assert rider["critical"] is True
    assert rider["amount"] == 16


def test_force_resistance_applies_only_to_the_rider_instance(runtime) -> None:
    engine, instance = _combat_with(
        runtime, STAFF, resist_damage_types=["force"],
    )
    _attack(engine, instance)
    events = _choose(
        engine, instance, {"trigger_id": TRIGGER_ID, "charges": 2},
        rolls=[3, 5, 5],
    )
    rider = _force_riders(events)[0]
    assert rider["rolls"] == [5, 5]
    assert rider["amount"] == 5
    bludgeoning = [
        event for event in _of_type(events, "resource.changed")
        if event.get("resource") == "hp" and event.get("damage_type") == "bludgeoning"
    ]
    assert bludgeoning and bludgeoning[0]["amount"] > 0


def test_last_charge_spends_to_zero_without_a_destroy_roll(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _set_charges(instance, 1)
    _attack(engine, instance)
    events = _choose(engine, instance, {"trigger_id": TRIGGER_ID})
    assert [event["amount"] for event in
            _of_type(events, "dnd2024.item.charge_spent")] == [1]
    assert _of_type(events, "dnd2024.item.destroy_check") == []
    assert _charges(instance) == 0


# ---------------------------------------------------------------------------
# 7. Use Magic Device 共享免收骰
# ---------------------------------------------------------------------------


def _thief_combat(runtime):
    from test_dnd2024_spellbook_items import _thief_sheet

    sheet = deepcopy(_thief_sheet(runtime, 13))
    sheet["equipment"] = [{
        "name": STAFF, "type": "weapon", "slot": "main_hand", "item_ref": STAFF,
    }]
    sheet["inventory"] = []
    sheet["ruleset_character"]["attunement"] = {"refs": [STAFF]}
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    Dnd2024CharacterStateReconciler(runtime.load_bundle("en")).reconcile(
        sheet, frozenset({"equipment"}),
    )
    instance = GameInstance(
        game_key=("test", "dnd2024-it24-umd", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Vex", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    enemy = {
        "id": "goblin-1", "name": "Target", "hp": 100, "armor_class": 5,
        "speed": 30, "position": 5, "initiative_modifier": 2,
        "creature_type": "humanoid",
        "abilities": {
            "str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8,
        },
        "saving_throws": {"str": -1, "dex": 2, "wis": -1, "con": 0},
        "attacks": [{
            "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
            "damage": "1d6+2", "damage_type": "slashing", "range": 5,
        }],
    }
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def test_use_magic_device_waives_the_charge_rider_cost(runtime) -> None:
    engine, instance = _thief_combat(runtime)
    _attack(engine, instance)
    events = _choose(
        engine, instance, {"trigger_id": TRIGGER_ID, "charges": 2}, rolls=[6],
    )
    rolled = _of_type(events, "dnd2024.item.charge_roll")
    assert len(rolled) == 1
    assert rolled[0]["declared"] == 2
    assert rolled[0]["roll"] == 6
    assert rolled[0]["threshold"] == 6
    assert rolled[0]["waived"] is True
    assert _of_type(events, "dnd2024.item.charge_spent") == []
    rider = _force_riders(events)[0]
    assert len(rider["rolls"]) == 2
    assert _charges(instance) == 10


def test_use_magic_device_low_roll_still_spends_the_rider_cost(runtime) -> None:
    engine, instance = _thief_combat(runtime)
    _attack(engine, instance)
    events = _choose(
        engine, instance, {"trigger_id": TRIGGER_ID, "charges": 2}, rolls=[1],
    )
    rolled = _of_type(events, "dnd2024.item.charge_roll")
    assert rolled and rolled[0]["roll"] == 1 and rolled[0]["waived"] is False
    spent = _of_type(events, "dnd2024.item.charge_spent")
    assert [event["amount"] for event in spent] == [2]
    assert _force_riders(events) and _charges(instance) == 8


# ---------------------------------------------------------------------------
# 8. AI 自动结算、公开投影与共享 helper
# ---------------------------------------------------------------------------


def test_ai_auto_resolution_skips_the_charge_row(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _attack(engine, instance)
    assert engine.next_automatic_intent(instance) is None
    set_control(instance, "gm", "ai")
    auto = engine.next_automatic_intent(instance)
    assert auto is not None
    assert auto["type"] == "decision.resolve"
    assert auto["option"] == "done"
    assert "trigger" not in auto
    applied = engine.apply_batch(instance, engine.resolve_intent(
        instance, auto, SequenceRng([]),
    )["event_batch"])
    assert applied["applied"] is True
    assert _window(instance) is None
    assert _charges(instance) == 10


def test_public_projection_exposes_charge_cost_only(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _attack(engine, instance)
    combat = ruleset_runtime.state(instance)["combat"]
    projected = public_pending_decisions(
        combat["pending_decisions"], viewer_id="gm", viewer_is_gm=False,
    )
    assert len(projected) == 1
    row = projected[0]["triggers"][0]
    assert row["trigger_id"] == TRIGGER_ID
    assert row["source"] == "item"
    assert row["name"] == "Staff of Striking"
    assert row["charge_cost"] == {"min": 1, "max": 3, "available": 10}
    assert row["damage_dice"] == "1d6"
    assert row["damage_types"] == ["force"]
    assert "owner" not in row
    assert "item_ref" not in row
    assert "instance_id" not in row


class _NoRoll:
    def randint(self, minimum: int, maximum: int) -> int:
        raise AssertionError("RNG must not be consumed")


class _MagicDevice:
    def __init__(self, *, threshold: int = 6) -> None:
        self.threshold = threshold

    def has_feature(self, character, feature_id: str) -> bool:
        return feature_id == "use_magic_device"

    def feature_value(self, character, feature_id: str, key: str, default: Any = None) -> Any:
        if feature_id == "use_magic_device" and key == "charge_waive_on_d6":
            return self.threshold
        return default


def test_charge_spend_events_handles_zero_declared_without_rolling() -> None:
    spent, events = charge_spend_events(
        character={}, features=_MagicDevice(), actor_id=PLAYER,
        item_ref=STAFF, instance_id=INSTANCE_ID, declared=0, rng=_NoRoll(),
    )
    assert spent == 0
    assert events == []


def test_charge_spend_events_without_the_feature_spends_declared() -> None:
    spent, events = charge_spend_events(
        character={}, features=None, actor_id=PLAYER,
        item_ref=STAFF, instance_id=INSTANCE_ID, declared=2,
        rng=_NoRoll(),
    )
    assert spent == 2
    assert [event["type"] for event in events] == ["dnd2024.item.charge_spent"]
    assert list(events[0]) == [
        "type", "actor_id", "item_ref", "instance_id", "amount",
    ]
    assert events[0]["amount"] == 2


def test_charge_spend_events_waiver_keeps_the_dice_trail() -> None:
    spent, events = charge_spend_events(
        character={}, features=_MagicDevice(), actor_id=PLAYER,
        item_ref=STAFF, instance_id=INSTANCE_ID, declared=3,
        rng=SequenceRng([6]),
    )
    assert spent == 0
    assert [event["type"] for event in events] == ["dnd2024.item.charge_roll"]
    assert list(events[0]) == [
        "type", "actor_id", "item_ref", "instance_id",
        "declared", "roll", "threshold", "waived",
    ]
    assert events[0]["declared"] == 3
    assert events[0]["roll"] == 6
    assert events[0]["threshold"] == 6
    assert events[0]["waived"] is True
    spent, events = charge_spend_events(
        character={}, features=_MagicDevice(), actor_id=PLAYER,
        item_ref=STAFF, instance_id=INSTANCE_ID, declared=3,
        rng=SequenceRng([2]),
    )
    assert spent == 3
    assert [event["type"] for event in events] == [
        "dnd2024.item.charge_roll", "dnd2024.item.charge_spent",
    ]
    assert events[0]["waived"] is False
    assert events[1]["amount"] == 3


def test_charge_events_land_in_the_shared_item_state(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    assert charges_of(_state(instance), INSTANCE_ID) == 10
    _attack(engine, instance)
    _choose(engine, instance, {"trigger_id": TRIGGER_ID, "charges": 3})
    assert charges_of(_state(instance), INSTANCE_ID) == 7
    assert ITEM_TRIGGER_PREFIX == "item:"


# ---------------------------------------------------------------------------
# 10. Review regressions: instance gate, stack gate, commit ledger, ordering
# ---------------------------------------------------------------------------


def _add_second_staff(instance) -> None:
    sheet = instance.get_character_sheet("gm")
    second = deepcopy(sheet["equipment"][0])
    second["instance_id"] = "inst-2"
    sheet["equipment"].append(second)
    canonical = sheet["ruleset_character"]
    canonical["equipment"]["items"].append({
        "instance_id": "inst-2", "item_ref": STAFF, "slot": "main_hand",
    })
    state = deepcopy(canonical["equipment"]["item_state"][INSTANCE_ID])
    state["charges"]["current"] = 10
    canonical["equipment"]["item_state"]["inst-2"] = state


def test_unattuned_second_copy_cannot_borrow_attunement_or_charges(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _add_second_staff(instance)
    _attack(engine, instance, weapon_ref=f"{STAFF}@inst-2")
    assert _window(instance) is None
    assert _row(instance) is None
    assert _state(instance)["equipment"]["item_state"]["inst-2"]["charges"]["current"] == 10

    # The attuned instance still offers its own row in a fresh window.
    engine2, instance2 = _combat_with(runtime, STAFF)
    _add_second_staff(instance2)
    _attack(engine2, instance2, weapon_ref=f"{STAFF}@{INSTANCE_ID}")
    row = _row(instance2)
    assert row is not None and row["trigger_id"] == TRIGGER_ID
    assert row["charge_cost"]["available"] == 10


def test_stacked_staff_row_offers_no_charge_row(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    instance.get_character_sheet("gm")["equipment"][0]["qty"] = 2
    _state(instance)["equipment"]["items"][0]["qty"] = 2
    _attack(engine, instance)
    assert _window(instance) is None
    assert _row(instance) is None


def test_out_of_band_unequip_invalidates_open_item_window(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _attack(engine, instance)
    window = _window(instance)
    weapon = deepcopy(window["attack"]["weapon"])
    sheet = instance.get_character_sheet("gm")
    sheet["equipment"] = []
    sheet["ruleset_character"]["equipment"]["items"] = []
    _assert_refused(
        engine, instance, {"trigger_id": TRIGGER_ID, "charges": 1},
        "this hit trigger is not available",
    )
    assert _charges(instance) == 10
    # A frozen snapshot is not enough: settlement re-checks the instance.
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, PLAYER)
    assert item_charge_eligible(
        engine, instance, actor, item_ref=STAFF, instance_id=INSTANCE_ID,
    ) is False
    with pytest.raises(CombatIntentError, match="no longer wielded"):
        item_trigger_pick_settlement(
            engine, instance, actor, weapon,
            {"trigger_id": TRIGGER_ID, "charges": 1}, rng=SequenceRng([]),
        )
    assert _charges(instance) == 10


def test_charges_removed_after_window_bound_the_charge_pick(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _attack(engine, instance)
    _set_charges(instance, 1)
    _assert_refused(
        engine, instance, {"trigger_id": TRIGGER_ID, "charges": 3},
        "selected charge count is not available",
    )
    assert _charges(instance) == 1
    events = _choose(engine, instance, {"trigger_id": TRIGGER_ID, "charges": 1})
    assert [event["amount"] for event in
            _of_type(events, "dnd2024.item.charge_spent")] == [1]
    assert _charges(instance) == 0


def test_non_owner_cannot_resolve_the_item_hit_trigger_window(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _attack(engine, instance)
    window = _window(instance)
    resolved = _resolve_decision(
        engine, instance, option="choice",
        trigger={"trigger_id": TRIGGER_ID, "charges": 2}, submitted_by="ally",
    )
    assert resolved["ok"] is False
    assert "only the assigned actor" in _refusal(resolved)
    assert _window(instance)["decision_id"] == window["decision_id"]
    assert _charges(instance) == 10


def test_settlement_respects_the_commit_charge_budget(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _attack(engine, instance)
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, PLAYER)
    weapon = deepcopy(_window(instance)["attack"]["weapon"])
    with pytest.raises(CombatIntentError, match="selected charge count is not available"):
        item_trigger_pick_settlement(
            engine, instance, actor, weapon,
            {"trigger_id": TRIGGER_ID, "charges": 2},
            rng=SequenceRng([]), budget=1,
        )
    events, rider, pending, remaining = item_trigger_pick_settlement(
        engine, instance, actor, weapon,
        {"trigger_id": TRIGGER_ID, "charges": 2},
        rng=SequenceRng([]), budget=8,
    )
    assert remaining == 6
    assert rider["dice"] == "2d6"
    assert pending is not None and pending["remaining"] == 6
    assert [event["amount"] for event in
            _of_type(events, "dnd2024.item.charge_spent")] == [2]
    assert _charges(instance) == 10


def test_commit_hit_trigger_ledger_prevents_overdraw_across_picks(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    _attack(engine, instance)
    combat = ruleset_runtime.state(instance)["combat"]
    window = _window(instance)
    pick = {"trigger_id": TRIGGER_ID, "charges": 3}
    with pytest.raises(CombatIntentError, match="selected charge count is not available"):
        engine._commit_hit_trigger(
            instance, combat, window, [dict(pick) for _ in range(4)],
            SequenceRng([1] * 20),
        )
    assert _charges(instance) == 10


def test_destroy_check_precedes_victory_event_on_lethal_last_charge(
    runtime, bundle,
) -> None:
    engine, instance = _combat_with(runtime, STAFF, hp=2)

    def mutate(item: dict[str, Any]) -> None:
        item["destroy_on_empty"] = {"die": "1d20", "threshold": 1}

    engine.bundle = _patched_item(bundle, STAFF_ID, mutate)
    _set_charges(instance, 1)
    _attack(engine, instance)
    events = _choose(
        engine, instance, {"trigger_id": TRIGGER_ID}, rolls=[1, 1, 1, 1],
    )
    types = [event["type"] for event in events]
    assert "dnd2024.combat.ended" in types
    assert "dnd2024.item.destroy_check" in types
    assert types.index("dnd2024.item.destroy_check") < types.index(
        "dnd2024.combat.ended",
    )
    destroyed = _of_type(events, "dnd2024.item.destroyed")
    assert destroyed and destroyed[0]["instance_id"] == INSTANCE_ID



def test_unarmed_strike_and_catalog_weapons_offer_no_item_rows(runtime) -> None:
    engine, instance = _combat_with(runtime, STAFF)
    # An unarmed strike carries the bare ``unarmed_strike`` weapon ref: no
    # item definition, no charge state, and no AttunementError from the
    # eligibility gate.
    _attack(engine, instance, weapon_ref="unarmed_strike")
    assert _row(instance) is None

    stub = _StubEngine(runtime.load_bundle("en"))
    state = SimpleNamespace(picked=set(), item_charges={})
    actor = {"kind": "player", "actor_id": PLAYER, "worn": {}}
    for weapon_ref in ("unarmed_strike", "longsword", "", "item:"):
        assert item_hit_trigger_rows(
            stub, None, {}, actor, state,
            weapon={"weapon_ref": weapon_ref, "damage_type": "slashing"},
            target_id=GOBLIN,
        ) == []

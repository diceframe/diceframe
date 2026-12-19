"""IT-10：可溯源永久修正（裁决 #8）——手册/宝典的 48 小时研读。

覆盖三层：
1. 加载期：6 本手册/宝典的 ``permanent_effect`` 声明、来源双语义与本地化名，
   声明形状错误在加载边界拒绝，``permanent_effect`` 是一条合法的机制通道；
2. 应用期：显式权威操作（``runtime.apply_permanent_modifier``）只改一份新
   canonical、按声明的上限增量累积、记入 ``permanent_modifiers`` 账本（带
   来源实例与 before/after）、把物品实例标成失魔；Con 变化按其修正值差回溯
   生命上限；Dex/Int 变化同步先攻与法术 DC/攻击加值；
3. 重放期：``normalize_character_submission`` 的 1 级与 >1 级两条重建路径都
   保留账本并重新贴回属性加成（升级 ASI 仍按未加成属性校验），派生缓存一致。
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.rulesets.dnd2024.character.permanent_modifiers import (
    ITEM_EFFECT_SPENT_KEY,
    PERMANENT_MODIFIERS_FIELD,
    PermanentModifierError,
    apply_item_permanent_effect,
    next_permanent_modifier_id,
    permanent_modifier_projection,
    validated_permanent_modifier_ledger,
)
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    SRD_SCOPE_RE,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.permanent import validate_permanent_effect_declaration
from src.rulesets.dnd2024.items.worn import ITEM_RARITIES
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

#: id -> (ability, page, triage row)
MANUALS = {
    "manual_of_bodily_health": ("con", 229, 118),
    "manual_of_gainful_exercise": ("str", 229, 119),
    "manual_of_quickness_of_action": ("dex", 230, 121),
    "tome_of_clear_thought": ("int", 249, 233),
    "tome_of_leadership_and_influence": ("cha", 249, 234),
    "tome_of_understanding": ("wis", 250, 235),
}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


def _sheet(runtime: Dnd2024Runtime, preset_id: str = "stalwart_guardian") -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Student"},
    )


def _hold(sheet: dict, item_ref: str, instance_id: str = "inst-90") -> dict:
    name = item_ref.removeprefix("item:").replace("_", " ").title()
    sheet["inventory"].append({
        "name": name, "type": "wondrous", "qty": 1, "rarity": "very_rare",
        "item_ref": item_ref, "instance_id": instance_id,
    })
    return sheet


def _advance(
    runtime: Dnd2024Runtime, sheet: dict, target_level: int,
    *, ability_increases: dict[str, int] | None = None,
) -> dict:
    """Advance to ``target_level``, answering every required slot legally."""

    while int(sheet["ruleset_character"]["build"]["level"]) < target_level:
        preview = runtime.preview_advancement(None, sheet, {})
        choices: dict = {}
        for requirement in preview.get("requirements") or []:
            rid = str(requirement["id"])
            if rid == "subclass_ref":
                choices["subclass_ref"] = str(requirement["options"][0]["value"])
            elif rid in {"feat_ref", "epic_boon_ref"}:
                available = [
                    option for option in requirement["options"] if option.get("available")
                ]
                if available:
                    choices[rid] = str(available[0]["value"])
            elif requirement.get("kind") == "feature_choice":
                count = requirement.get("count", 1)
                count = 1 if count is None else int(count)
                picked = [
                    str(option["value"]) for option in requirement["options"]
                    if option.get("available")
                ][:count]
                choices.setdefault("feature_choices", []).append({
                    "owner": str(requirement["owner"]),
                    "feature_id": str(requirement["feature_id"]),
                    "choice_id": str(requirement["choice_id"]),
                    "selected_refs": picked,
                })
        for requirement in preview.get("requirements") or []:
            if requirement["id"] != "ability_score_increases":
                continue
            total = int(requirement.get("total", 2))
            scores = sheet["ruleset_character"].get("abilities") or {}
            if ability_increases:
                ability = next(iter(ability_increases))
                total = int(ability_increases[ability])
            else:
                allowed = requirement.get("allowed", "any")
                pool = (
                    ["str", "dex", "con", "int", "wis", "cha"]
                    if allowed == "any" else [str(item) for item in allowed]
                )
                ability = min(pool, key=lambda key: int(scores.get(key, 0) or 0))
            choices["ability_score_increases"] = {ability: total}
        if choices:
            preview = runtime.preview_advancement(None, sheet, choices)
        assert preview["ok"] is True, preview["errors"]
        sheet = runtime.apply_advancement(None, sheet, choices)
    return sheet


# --------------------------------------------------------------------------
# 1. 加载期：声明、来源与本地化
# --------------------------------------------------------------------------

def test_six_manuals_are_declared_with_srd_provenance(bundle) -> None:
    assert len(MANUALS) == 6
    validate_item_declarations(bundle)
    for item_id, (ability, page, row) in MANUALS.items():
        item = bundle.get("item", item_id)
        assert item is not None, item_id
        assert item["rarity"] == "very_rare", item_id
        assert item["rarity"] in ITEM_RARITIES
        assert item["requires_attunement"] is False, item_id
        assert item["item_type"] == "wondrous", item_id
        assert item["automation_level"] == "deterministic", item_id
        assert str(item["source_ref"]).startswith("dmg-2024:treasure:"), item_id
        assert item["srd_scope"] == f"srd-5.2.1:p{page}:magic-item:{row}", item_id
        assert SRD_SCOPE_RE.fullmatch(item["srd_scope"]), item_id
        assert item["permanent_effect"] == {
            "mode": "ability_increase",
            "ability": ability,
            "bonus": 2,
            "maximum": 30,
            "study_hours": 48,
        }, item_id


def test_every_manual_has_a_name_in_both_packaged_locales(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    for item_id in MANUALS:
        en_name = en.get("item", item_id).get("name")
        zh_name = zh.get("item", item_id).get("name")
        assert isinstance(en_name, str) and en_name.strip(), item_id
        assert isinstance(zh_name, str) and zh_name.strip(), item_id
        assert any("\u4e00" <= char <= "\u9fff" for char in zh_name), item_id
        assert zh_name != en_name, item_id


class _Manifest:
    def __init__(self, bundle_id: str) -> None:
        self.bundle_id = bundle_id


class _StubBundle:
    def __init__(self, items: list[dict], bundle_id: str = "test:pack") -> None:
        self._items = [deepcopy(item) for item in items]
        self.manifest = _Manifest(bundle_id)

    def get(self, kind: str, entity_id: str = ""):
        return None

    def list(self, kind: str):
        return list(self._items) if kind == "item" else []


def _magic_item(**overrides) -> dict:
    item = {
        "schema_version": 1, "kind": "item", "id": "pack_manual",
        "automation_level": "deterministic", "item_type": "wondrous",
        "rarity": "very_rare",
        "permanent_effect": {
            "mode": "ability_increase", "ability": "con", "bonus": 2,
            "maximum": 30, "study_hours": 48,
        },
    }
    item.update(overrides)
    return item


def test_permanent_effect_is_a_completeness_channel() -> None:
    # 内置包：只有 permanent_effect 一条通道的魔法物品合法。
    validate_item_declarations(_StubBundle([_magic_item()], bundle_id="core:test"))
    # 内置包：把它删掉之后没有别的通道 → 拒绝。
    without = _magic_item()
    without.pop("permanent_effect")
    with pytest.raises(ItemActivationError, match="no worn"):
        validate_item_declarations(_StubBundle([without], bundle_id="core:test"))
    # 外部包：缺通道仍只是 warning，但声明形状写错照样拒绝。
    validate_item_declarations(_StubBundle([without], bundle_id="test:pack"))
    bad = _magic_item(permanent_effect={"mode": "teleport"})
    with pytest.raises(ItemActivationError, match="unknown permanent_effect mode"):
        validate_item_declarations(_StubBundle([bad]))


@pytest.mark.parametrize(
    "declaration",
    [
        {"mode": "ability_increase", "ability": "con", "bonus": 2, "maximum": 30},
        {**_magic_item()["permanent_effect"], "extra": 1},
        {"mode": "ability_increase", "ability": "luck", "bonus": 2, "maximum": 30, "study_hours": 48},
        {"mode": "ability_increase", "ability": "con", "bonus": 0, "maximum": 30, "study_hours": 48},
        {"mode": "ability_increase", "ability": "con", "bonus": True, "maximum": 30, "study_hours": 48},
        {"mode": "ability_increase", "ability": "con", "bonus": 11, "maximum": 30, "study_hours": 48},
        {"mode": "ability_increase", "ability": "con", "bonus": 2, "maximum": 31, "study_hours": 48},
        {"mode": "ability_increase", "ability": "con", "bonus": 2, "maximum": 30, "study_hours": 0},
        {"mode": "ability_increase", "ability": "con", "bonus": 2, "maximum": 30, "study_hours": "48"},
        "ability_increase",
    ],
)
def test_permanent_effect_declaration_shape_errors_raise(declaration) -> None:
    item = _magic_item(permanent_effect=declaration)
    with pytest.raises(ItemActivationError):
        validate_permanent_effect_declaration(item)
    with pytest.raises(ItemActivationError):
        validate_item_declarations(_StubBundle([item]))


def test_permanent_effect_absent_reads_as_none(bundle) -> None:
    assert validate_permanent_effect_declaration(bundle.get("item", "longsword")) is None


# --------------------------------------------------------------------------
# 2. 账本读取 / 形状失败关闭
# --------------------------------------------------------------------------

_GOOD_ENTRY = {
    "id": "pm-1",
    "source": {"kind": "item", "ref": "item:manual_of_bodily_health", "instance_id": "inst-90"},
    "effects": [{"op": "modify_ability", "ability": "con", "bonus": 2, "maximum": 30, "before": 14, "after": 16}],
    "applied_revision": 3,
}


def test_ledger_reader_normalizes_and_rejects_malformed_shapes() -> None:
    assert validated_permanent_modifier_ledger(None) == []
    assert validated_permanent_modifier_ledger([]) == []
    assert validated_permanent_modifier_ledger([deepcopy(_GOOD_ENTRY)]) == [_GOOD_ENTRY]
    broken: list = [
        "not-a-list",
        [{}],
        [{**_GOOD_ENTRY, "extra": 1}],
        [{**_GOOD_ENTRY, "id": ""}],
        [{**_GOOD_ENTRY, "source": {**_GOOD_ENTRY["source"], "ref": "manual"}}],
        [{**_GOOD_ENTRY, "source": {**_GOOD_ENTRY["source"], "instance_id": ""}}],
        [{**_GOOD_ENTRY, "effects": []}],
        [{**_GOOD_ENTRY, "effects": [{**_GOOD_ENTRY["effects"][0], "op": "set_ability"}]}],
        [{**_GOOD_ENTRY, "effects": [{**_GOOD_ENTRY["effects"][0], "ability": "luck"}]}],
        [{**_GOOD_ENTRY, "effects": [{**_GOOD_ENTRY["effects"][0], "bonus": 0}]}],
        [{**_GOOD_ENTRY, "effects": [{**_GOOD_ENTRY["effects"][0], "after": True}]}],
        [{**_GOOD_ENTRY, "applied_revision": -1}],
        [deepcopy(_GOOD_ENTRY), deepcopy(_GOOD_ENTRY)],
    ]
    for raw in broken:
        assert validated_permanent_modifier_ledger(raw) is None, raw


def test_next_entry_id_never_reuses_existing_ids() -> None:
    assert next_permanent_modifier_id([]) == "pm-1"
    assert next_permanent_modifier_id([{"id": "pm-1"}]) == "pm-2"
    assert next_permanent_modifier_id([{"id": "pm-2"}]) == "pm-1"
    assert next_permanent_modifier_id([{"id": "pm-1"}, {"id": "pm-2"}, {"id": "custom"}]) == "pm-3"


# --------------------------------------------------------------------------
# 3. 应用：属性、HP、派生缓存、账本、失魔标记
# --------------------------------------------------------------------------

def test_applying_manual_of_bodily_health_writes_traceable_ledger(runtime, bundle) -> None:
    sheet = _hold(_sheet(runtime), "item:manual_of_bodily_health")
    before = deepcopy(sheet)
    before_canonical = sheet["ruleset_character"]
    con_before = before_canonical["abilities"]["con"]
    hp_before = before_canonical["resources"]["max_hp"]
    con_save_before = before_canonical["derived"]["saving_throws"]["con"]

    updated = runtime.apply_permanent_modifier(None, sheet, {
        "item_ref": "item:manual_of_bodily_health", "instance_id": "inst-90",
    })

    # 输入未被改写（失败关闭时调用方可以保留原表）。
    assert sheet == before
    canonical = updated["ruleset_character"]
    assert canonical["abilities"]["con"] == con_before + 2
    assert updated["attributes"]["con"] == con_before + 2

    # Con 修正值 +1 → 生命上限与当前 HP 各 +1（1 级角色）。
    assert canonical["resources"]["max_hp"] == hp_before + 1
    assert canonical["resources"]["hp"] == before_canonical["resources"]["hp"] + 1
    assert updated["max_hp"] == hp_before + 1
    # 豁免缓存跟着属性走。
    assert canonical["derived"]["saving_throws"]["con"] == con_save_before + 1

    assert canonical[PERMANENT_MODIFIERS_FIELD] == [{
        "id": "pm-1",
        "source": {
            "kind": "item",
            "ref": "item:manual_of_bodily_health",
            "instance_id": "inst-90",
        },
        "effects": [{
            "op": "modify_ability", "ability": "con", "bonus": 2, "maximum": 30,
            "before": con_before, "after": con_before + 2,
        }],
        "applied_revision": int(before.get("ruleset_revision", 0) or 0) + 1,
    }]
    assert canonical["equipment"]["item_state"]["inst-90"] == {
        ITEM_EFFECT_SPENT_KEY: True,
    }
    # 投影带本地化来源名与结构化效果。
    rows = updated["permanent_modifiers"]
    assert len(rows) == 1
    assert rows[0]["name"] == "Manual of Bodily Health"
    assert rows[0]["source_ref"] == "item:manual_of_bodily_health"
    assert rows[0]["effects"][0]["ability"] == "con"
    assert rows[0]["effects"][0]["ability_name"] == "Constitution"
    assert rows[0]["effects"][0]["before"] == con_before
    assert rows[0]["effects"][0]["after"] == con_before + 2


def test_dex_manual_and_int_tome_update_initiative_and_spell_caches(runtime) -> None:
    fighter = _hold(_sheet(runtime), "item:manual_of_quickness_of_action")
    before_init = fighter["ruleset_character"]["derived"]["initiative"]
    after = runtime.apply_permanent_modifier(None, fighter, {
        "item_ref": "item:manual_of_quickness_of_action", "instance_id": "inst-90",
    })
    assert after["ruleset_character"]["abilities"]["dex"] == (
        fighter["ruleset_character"]["abilities"]["dex"] + 2
    )
    assert after["ruleset_character"]["derived"]["initiative"] == before_init + 1

    wizard = _hold(_sheet(runtime, "curious_arcanist"), "item:tome_of_clear_thought")
    before_dc = wizard["ruleset_character"]["derived"]["spell_save_dc"]
    before_attack = wizard["ruleset_character"]["derived"]["spell_attack_bonus"]
    after_wizard = runtime.apply_permanent_modifier(None, wizard, {
        "item_ref": "item:tome_of_clear_thought", "instance_id": "inst-90",
    })
    derived = after_wizard["ruleset_character"]["derived"]
    assert derived["spell_save_dc"] == before_dc + 1
    assert derived["spell_attack_bonus"] == before_attack + 1


def test_increase_caps_at_declared_maximum_and_refuses_when_already_there(runtime) -> None:
    sheet = _hold(_sheet(runtime), "item:manual_of_bodily_health", "inst-90")
    sheet["ruleset_character"]["abilities"]["con"] = 29
    capped = runtime.apply_permanent_modifier(None, sheet, {
        "item_ref": "item:manual_of_bodily_health", "instance_id": "inst-90",
    })
    assert capped["ruleset_character"]["abilities"]["con"] == 30
    assert capped["ruleset_character"]["permanent_modifiers"][0]["effects"][0]["after"] == 30

    at_max = _hold(
        _sheet(runtime), "item:manual_of_bodily_health", "inst-9",
    )
    at_max["ruleset_character"]["abilities"]["con"] = 30
    snapshot = deepcopy(at_max)
    with pytest.raises(PermanentModifierError) as error:
        runtime.apply_permanent_modifier(None, at_max, {
            "item_ref": "item:manual_of_bodily_health", "instance_id": "inst-9",
        })
    assert error.value.code == "ABILITY_AT_MAXIMUM"
    assert at_max == snapshot


def test_spent_instance_cannot_pay_out_twice_but_a_second_copy_can(runtime) -> None:
    sheet = _hold(_sheet(runtime), "item:manual_of_bodily_health", "inst-90")
    first = runtime.apply_permanent_modifier(None, sheet, {
        "item_ref": "item:manual_of_bodily_health", "instance_id": "inst-90",
    })
    con_after_first = first["ruleset_character"]["abilities"]["con"]
    with pytest.raises(PermanentModifierError) as error:
        runtime.apply_permanent_modifier(None, first, {
            "item_ref": "item:manual_of_bodily_health", "instance_id": "inst-90",
        })
    assert error.value.code == "ITEM_PERMANENT_EFFECT_SPENT"
    assert first["ruleset_character"]["abilities"]["con"] == con_after_first

    # 第二本（另一个实例）是另一件物品，可以再研读一次 → pm-2。
    second = deepcopy(first)
    _hold(second, "item:manual_of_bodily_health", "inst-2")
    twice = runtime.apply_permanent_modifier(None, second, {
        "item_ref": "item:manual_of_bodily_health", "instance_id": "inst-2",
    })
    ledger = twice["ruleset_character"]["permanent_modifiers"]
    assert [entry["id"] for entry in ledger] == ["pm-1", "pm-2"]
    assert ledger[1]["source"]["instance_id"] == "inst-2"
    assert twice["ruleset_character"]["abilities"]["con"] == con_after_first + 2
    assert len(twice["permanent_modifiers"]) == 2


def test_other_items_and_unheld_instances_are_refused(runtime) -> None:
    sheet = _hold(_sheet(runtime), "item:potion_of_healing", "inst-90")
    with pytest.raises(PermanentModifierError) as error:
        runtime.apply_permanent_modifier(None, sheet, {
            "item_ref": "item:potion_of_healing", "instance_id": "inst-90",
        })
    assert error.value.code == "ITEM_HAS_NO_PERMANENT_EFFECT"

    manual = _hold(_sheet(runtime), "item:manual_of_bodily_health", "inst-90")
    with pytest.raises(PermanentModifierError) as error:
        runtime.apply_permanent_modifier(None, manual, {
            "item_ref": "item:manual_of_bodily_health", "instance_id": "inst-404",
        })
    assert error.value.code == "ITEM_NOT_HELD"
    with pytest.raises(PermanentModifierError) as error:
        runtime.apply_permanent_modifier(None, manual, {
            "item_ref": "item:tome_of_understanding", "instance_id": "inst-90",
        })
    assert error.value.code == "ITEM_NOT_HELD"
    with pytest.raises(PermanentModifierError) as error:
        runtime.apply_permanent_modifier(None, manual, {"item_ref": "", "instance_id": ""})
    assert error.value.code == "INVALID_REQUEST"

    bad = deepcopy(manual)
    bad["ruleset_character"][PERMANENT_MODIFIERS_FIELD] = [{"id": "pm-1"}]
    snapshot = deepcopy(bad)
    with pytest.raises(PermanentModifierError) as error:
        runtime.apply_permanent_modifier(None, bad, {
            "item_ref": "item:manual_of_bodily_health", "instance_id": "inst-90",
        })
    assert error.value.code == "LEDGER_INVALID"
    assert bad == snapshot


def test_spent_mark_and_ledger_survive_reconciliation_and_normalization(runtime, bundle) -> None:
    from src.rulesets.dnd2024.character.reconciliation import Dnd2024CharacterStateReconciler

    sheet = _hold(_sheet(runtime), "item:manual_of_bodily_health", "inst-90")
    applied = runtime.apply_permanent_modifier(None, sheet, {
        "item_ref": "item:manual_of_bodily_health", "instance_id": "inst-90",
    })
    reconciled = deepcopy(applied)
    # 没有（或过期的）投影，且有一项派生缓存过期：reconcile 走写路径时，必须从
    # canonical 账本重新投影出来，而不是靠输入表上残留的那一份蒙混过关。
    reconciled.pop("permanent_modifiers", None)
    reconciled["ruleset_character"]["derived"]["armor_class"] = -999
    Dnd2024CharacterStateReconciler(bundle).reconcile(reconciled, frozenset())
    canonical = reconciled["ruleset_character"]
    assert reconciled["ruleset_revision"] == int(applied.get("ruleset_revision", 0) or 0) + 1
    assert canonical["equipment"]["item_state"]["inst-90"][ITEM_EFFECT_SPENT_KEY] is True
    assert canonical["permanent_modifiers"] == applied["ruleset_character"]["permanent_modifiers"]
    assert reconciled["permanent_modifiers"] == applied["permanent_modifiers"]
    assert canonical["abilities"] == applied["ruleset_character"]["abilities"]
    # 标记还在，第二次应用仍被拒绝（reconcile 没有把失魔状态洗掉）。
    with pytest.raises(PermanentModifierError) as error:
        runtime.apply_permanent_modifier(None, reconciled, {
            "item_ref": "item:manual_of_bodily_health", "instance_id": "inst-90",
        })
    assert error.value.code == "ITEM_PERMANENT_EFFECT_SPENT"

    normalize_input = deepcopy(applied)
    normalize_input.pop("permanent_modifiers", None)
    normalized = runtime.normalize_character_submission(None, normalize_input)
    rebuilt = normalized["ruleset_character"]
    assert rebuilt["abilities"] == applied["ruleset_character"]["abilities"]
    assert rebuilt["permanent_modifiers"] == applied["ruleset_character"]["permanent_modifiers"]
    assert rebuilt["resources"]["max_hp"] == applied["ruleset_character"]["resources"]["max_hp"]
    assert rebuilt["resources"]["hp"] == applied["ruleset_character"]["resources"]["hp"]
    assert rebuilt["derived"]["saving_throws"] == applied["ruleset_character"]["derived"]["saving_throws"]
    assert rebuilt["derived"]["initiative"] == applied["ruleset_character"]["derived"]["initiative"]
    assert normalized["permanent_modifiers"] == applied["permanent_modifiers"]


def test_normalize_rejects_a_malformed_ledger(runtime) -> None:
    sheet = _sheet(runtime)
    sheet["ruleset_character"][PERMANENT_MODIFIERS_FIELD] = [{"id": "pm-1"}]
    with pytest.raises(PermanentModifierError) as error:
        runtime.normalize_character_submission(None, deepcopy(sheet))
    assert error.value.code == "LEDGER_INVALID"


# --------------------------------------------------------------------------
# 4. 升级路径与 >1 级重放
# --------------------------------------------------------------------------

def test_manual_before_asi_keeps_both_through_replay(runtime) -> None:
    sheet = _hold(_sheet(runtime), "item:manual_of_bodily_health", "inst-90")
    con_base = sheet["ruleset_character"]["abilities"]["con"]
    sheet = runtime.apply_permanent_modifier(None, sheet, {
        "item_ref": "item:manual_of_bodily_health", "instance_id": "inst-90",
    })
    assert sheet["ruleset_character"]["abilities"]["con"] == con_base + 2
    # 研读后再升级并把 ASI 加在 Con 上（未加成的 Con 仍 ≤ 18，ASI 合法）。
    advanced = _advance(runtime, sheet, 4, ability_increases={"con": 2})
    canonical = advanced["ruleset_character"]
    assert canonical["abilities"]["con"] == con_base + 4
    assert canonical["permanent_modifiers"][0]["source"]["instance_id"] == "inst-90"

    normalized = runtime.normalize_character_submission(None, deepcopy(advanced))
    rebuilt = normalized["ruleset_character"]
    assert rebuilt["abilities"] == canonical["abilities"]
    assert rebuilt["permanent_modifiers"] == canonical["permanent_modifiers"]
    assert rebuilt["resources"]["max_hp"] == canonical["resources"]["max_hp"]
    assert rebuilt["resources"]["hp"] == canonical["resources"]["hp"]
    assert rebuilt["derived"]["saving_throws"] == canonical["derived"]["saving_throws"]
    assert rebuilt["proficiencies"]["skill_values"] == canonical["proficiencies"]["skill_values"]
    assert normalized["permanent_modifiers"] == advanced["permanent_modifiers"]
    # 重放之后既不能把手册加成丢掉，也不能把它算两遍。
    assert rebuilt["abilities"]["con"] == con_base + 4


def test_asi_then_manual_at_level_four_replays_to_the_same_sheet(runtime) -> None:
    sheet = _sheet(runtime)
    con_base = sheet["ruleset_character"]["abilities"]["con"]
    advanced = _advance(runtime, sheet, 4, ability_increases={"con": 2})
    assert advanced["ruleset_character"]["abilities"]["con"] == con_base + 2
    advanced = _hold(advanced, "item:manual_of_bodily_health", "inst-90")
    applied = runtime.apply_permanent_modifier(None, advanced, {
        "item_ref": "item:manual_of_bodily_health", "instance_id": "inst-90",
    })
    canonical = applied["ruleset_character"]
    assert canonical["abilities"]["con"] == con_base + 4

    normalized = runtime.normalize_character_submission(None, deepcopy(applied))
    rebuilt = normalized["ruleset_character"]
    assert rebuilt["abilities"] == canonical["abilities"]
    assert rebuilt["permanent_modifiers"] == canonical["permanent_modifiers"]
    assert rebuilt["resources"]["max_hp"] == canonical["resources"]["max_hp"]
    assert rebuilt["resources"]["hp"] == canonical["resources"]["hp"]
    assert rebuilt["derived"]["saving_throws"] == canonical["derived"]["saving_throws"]
    assert rebuilt["proficiencies"]["skill_values"] == canonical["proficiencies"]["skill_values"]


# --------------------------------------------------------------------------
# 5. 投影：中英文本地化名与结构化效果
# --------------------------------------------------------------------------

def test_projection_localizes_item_and_ability_names(runtime) -> None:
    sheet = _hold(_sheet(runtime), "item:manual_of_bodily_health", "inst-90")
    applied = runtime.apply_permanent_modifier(None, sheet, {
        "item_ref": "item:manual_of_bodily_health", "instance_id": "inst-90",
    })
    canonical = applied["ruleset_character"]
    zh = runtime.load_bundle("zh-CN")
    rows = permanent_modifier_projection(zh, canonical)["permanent_modifiers"]
    assert rows[0]["name"] == "强身手册（体质）"
    assert rows[0]["effects"][0]["ability_name"] == "体质"
    # 没有账本的普通角色不投射这个键。
    assert permanent_modifier_projection(zh, _sheet(runtime)["ruleset_character"]) == {}


def test_apply_item_permanent_effect_does_not_share_canonical_with_input(runtime, bundle) -> None:
    sheet = _hold(_sheet(runtime), "item:manual_of_bodily_health", "inst-90")
    canonical = apply_item_permanent_effect(
        sheet, bundle,
        {"item_ref": "item:manual_of_bodily_health", "instance_id": "inst-90"},
    )
    assert canonical is not sheet["ruleset_character"]
    assert PERMANENT_MODIFIERS_FIELD not in sheet["ruleset_character"]

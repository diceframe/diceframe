"""IT-3a：属性设定（``set_ability``）——食人魔力量护手。

本片证明的不是"多加一个 mode"，而是"装备经由属性间接影响的派生也必须是
装备的函数"。因此断言分三层：

1. 加载期（``validate_item_declarations``）拒绝写错的声明；
2. 聚合（``worn_effects`` / ``effective_abilities``）取高而不是覆盖；
3. 派生与视图（``reconcile`` 之后读 ``derived``、``_actor_view`` 读 ``abilities``）。

端到端用例一律从 ``Dnd2024CharacterStateReconciler.reconcile`` 起步：护手是
``wondrous``，能进 ``equipment_refs`` 靠的是 IT-2 补进 ``_PROJECTED_ITEM_TYPES``
的那两类；直接拼 ``equipment_refs`` 会让"玩家真的戴上了吗"这一层不被覆盖。

命中/伤害没有跑真攻击 intent：玩家武器投影走 ``availability`` 的 loadout 层，
构造成本高于本片收益。``attack_resolution.py:904`` 的输入就是
``actor["abilities"][ability]``，所以视图断言（第 6 组）已经覆盖那一条通道。
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.rulesets.dnd2024.character.derivation import (
    derive_skill_check,
    rederive_skill_values,
)
from src.rulesets.dnd2024.character.primitives import ABILITY_IDS, ability_modifier
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_item_declarations,
    validate_worn_declaration,
)
from src.rulesets.dnd2024.items.worn import (
    WORN_ABILITIES,
    WornEffects,
    effective_abilities,
    worn_effects,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

# 复用 IT-2 已经验证过的战斗装配：本片只需要"视图能拿到"，不需要重造一场战斗。
from test_dnd2024_worn_defense import (  # noqa: E402
    _combat_instance,
    _equip,
    _view,
)


GAUNT = "item:gauntlets_of_ogre_power"
MAIL = "item:chain_mail"
ATHLETICS = "athletics"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


class _PatchedItems:
    """只替换 ``get``/``list`` 的物品补丁包，其余委托给真 bundle。

    用来造"第二件属性设定物品"（山丘巨人之力腰带 21）与"不同属性并存"
    （敏捷护手），这两条在真实内容批次进线前没有载体。
    """

    def __init__(self, bundle: Any, patches: dict[str, dict]) -> None:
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


def _set_ability_item(item_id: str, ability: str, score: int) -> dict:
    return {
        "schema_version": 1,
        "kind": "item",
        "id": item_id,
        "automation_level": "deterministic",
        "item_type": "wondrous",
        "rarity": "rare",
        "requires_attunement": True,
        "worn": [{"mode": "set_ability", "ability": ability, "score": score}],
    }


def _gauntlets(bundle, *, score: int = 19) -> dict:
    item = json.loads(json.dumps(bundle.get("item", "gauntlets_of_ogre_power")))
    item["worn"] = [{"mode": "set_ability", "ability": "str", "score": score}]
    return item


def _empty() -> dict[str, Any]:
    """Nine keys, always — 消费点靠 ``.get()`` 读，不判存在。"""

    return {
        "attack_bonus": {}, "damage_bonus": {}, "save_bonus": 0,
        "resistance": {}, "immunity": {}, "condition_immunity": {},
        "set_ability": {},
        "ability_bonus": {},
        "spell_bonus": {"attack": 0, "dc": 0},
        "advantage": {},
        "weapon_attack_bonus": {}, "weapon_damage_bonus": {},
        "weapon_proficiency": {},
        "ability_check_bonus": 0, "ignore_cover": {}, "disadvantage": {},
        "skill_bonus": {}, "darkvision": [],
        "critical_defense": False,
        "speed_grants": [], "difficult_terrain_immune": False,
        "speed_reduction_immune": False, "weapon_riders": {},
    }


# --------------------------------------------------------------------------
# 1. 词表所有权：属性名直接复用叶子模块，不是副本
# --------------------------------------------------------------------------

def test_ability_whitelist_is_the_character_primitives_set() -> None:
    """``items/worn.py`` 直接 import ``character.primitives``，没有第二份拷贝。

    与伤害类型不同：那条是 ``combat/catalog`` 反向依赖的规避，需要副本 + 一致性
    测试；属性名住在叶子模块里，直接引用比"拷贝 + 钉住"少一条会漂的事实。
    """

    assert WORN_ABILITIES == frozenset(ABILITY_IDS)
    assert len(WORN_ABILITIES) == 6


# --------------------------------------------------------------------------
# 2. 加载期：score 是属性值，不是加值
# --------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("row", "needle"),
    [
        ({"mode": "set_ability", "ability": "str", "score": 0}, "score"),
        ({"mode": "set_ability", "ability": "str", "score": 31}, "score"),
        ({"mode": "set_ability", "ability": "str", "score": True}, "score"),
        ({"mode": "set_ability", "ability": "str", "score": "19"}, "score"),
        ({"mode": "set_ability", "ability": "str"}, "score"),
        ({"mode": "set_ability", "ability": "luck", "score": 19}, "ability"),
        ({"mode": "set_ability", "score": 19}, "ability"),
        ({"mode": "set_ability", "ability": "str", "score": 19, "value": 1}, "field"),
    ],
)
def test_bad_set_ability_declarations_fail_at_load(row, needle) -> None:
    item = _set_ability_item("bad_gauntlets", "str", 19)
    item["worn"] = [row]

    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration(item)

    assert needle in str(excinfo.value)


def test_two_abilities_on_one_item_are_legal_but_one_ability_twice_is_not() -> None:
    both = _set_ability_item("both_gauntlets", "str", 19)
    both["worn"] = [
        {"mode": "set_ability", "ability": "str", "score": 19},
        {"mode": "set_ability", "ability": "dex", "score": 19},
    ]
    validate_worn_declaration(both)

    twice = _set_ability_item("twice_gauntlets", "str", 19)
    twice["worn"] = [
        {"mode": "set_ability", "ability": "str", "score": 19},
        {"mode": "set_ability", "ability": "str", "score": 21},
    ]
    with pytest.raises(ItemActivationError) as excinfo:
        validate_worn_declaration(twice)
    assert "duplicate" in str(excinfo.value)


def test_the_carrier_passes_the_whole_load_boundary(bundle) -> None:
    """整条加载边界（不只是 worn 一段）对载体必须放行。"""

    validate_item_declarations(bundle)


# --------------------------------------------------------------------------
# 3. 聚合：max 语义
# --------------------------------------------------------------------------

def test_a_worn_attuned_gauntlet_declares_nineteen(bundle) -> None:
    effects = worn_effects(
        {"equipment_refs": [GAUNT], "attuned_refs": [GAUNT]}, bundle,
    )

    assert effects.set_ability == {"str": 19}
    assert effects.as_payload()["set_ability"] == {"str": 19}
    assert set(effects.as_payload()) == set(_empty())


def test_unattuned_or_unworn_gauntlets_grant_nothing(bundle) -> None:
    assert worn_effects({"equipment_refs": [GAUNT]}, bundle).set_ability == {}
    assert worn_effects(
        {"equipment_refs": [], "attuned_refs": [GAUNT]}, bundle,
    ).set_ability == {}


def test_higher_declaration_wins_across_items(bundle) -> None:
    """两件同属性物品同时穿戴：最高的那个生效，不是先到先得，也不是相加。

    顺序刻意让**低值在前**：如果聚合写成"后到覆盖"，结果会是 19 而不是 21。
    反过来写的话，覆盖与取高给出同一个答案，用例就抓不到实现错误。
    """

    patched = _PatchedItems(bundle, {
        "belt_of_hill_giant_strength": _set_ability_item(
            "belt_of_hill_giant_strength", "str", 21,
        ),
    })
    effects = worn_effects(
        {
            "equipment_refs": ["item:belt_of_hill_giant_strength", GAUNT],
            "attuned_refs": ["item:belt_of_hill_giant_strength", GAUNT],
        },
        patched,
    )

    assert effects.set_ability == {"str": 21}


def test_two_different_abilities_coexist(bundle) -> None:
    patched = _PatchedItems(bundle, {
        "gloves_of_dexterity": _set_ability_item("gloves_of_dexterity", "dex", 19),
    })
    effects = worn_effects(
        {
            "equipment_refs": [GAUNT, "item:gloves_of_dexterity"],
            "attuned_refs": [GAUNT, "item:gloves_of_dexterity"],
        },
        patched,
    )

    assert effects.set_ability == {"str": 19, "dex": 19}


def test_a_malformed_row_is_skipped_at_runtime(bundle) -> None:
    """加载期已拒；运行期遇到坏数据只是不生效，绝不猜一个值。"""

    patched = _PatchedItems(bundle, {"bad_gauntlets": {
        **_set_ability_item("bad_gauntlets", "str", 19),
        "worn": [{"mode": "set_ability", "ability": "str", "score": 99}],
    }})
    effects = worn_effects(
        {
            "equipment_refs": ["item:bad_gauntlets"],
            "attuned_refs": ["item:bad_gauntlets"],
        },
        patched,
    )

    assert effects.set_ability == {}


# --------------------------------------------------------------------------
# 4. effective_abilities：max，不是覆盖
# --------------------------------------------------------------------------

def test_effective_abilities_takes_the_higher_score() -> None:
    assert effective_abilities({"str": 8}, {"str": 19})["str"] == 19
    assert effective_abilities({"str": 20}, {"str": 19})["str"] == 20


def test_effective_abilities_replaces_a_missing_score_outright() -> None:
    """没有原值就没有可比较的对象；写入声明值比凭空造一个 10 更接近规则。"""

    assert effective_abilities({}, {"str": 19})["str"] == 19


def test_effective_abilities_ignores_unknown_abilities() -> None:
    merged = effective_abilities({"str": 10}, {"luck": 19})

    assert merged == {"str": 10}


@pytest.mark.parametrize(
    ("proficient", "expertise", "half"),
    [
        (False, False, False),
        (True, False, False),
        (True, True, False),
        (False, False, True),
    ],
)
def test_rederive_matches_a_full_recompute(proficient, expertise, half) -> None:
    """重基的等价性：``skill_parts`` 的建法必须让"换属性"与"全量重算"同答案。

    四条分支各一次（无熟练 / 熟练 / 专精 / 半熟练），因为 ``contribution``
    的取值恰好在这四种情况下互不相同——只在"无熟练"上验证的话，任何实现都过。
    """

    bonus = 3
    before = derive_skill_check(
        8,
        proficiency_bonus=bonus,
        proficient=proficient,
        expertise=expertise,
        half_proficiency=half,
    )
    parts = {
        "athletics": {
            "ability": "str",
            "ability_modifier": before["ability_modifier"],
            "contribution": before["contribution"],
        },
    }

    rebased = rederive_skill_values(parts, {"str": 19})

    after = derive_skill_check(
        19,
        proficiency_bonus=bonus,
        proficient=proficient,
        expertise=expertise,
        half_proficiency=half,
    )
    assert rebased == {"athletics": after["total"]}


# --------------------------------------------------------------------------
# 5. 派生：reconcile 之后的能力值必须是装备的函数
# --------------------------------------------------------------------------

def _sheet(
    runtime, *, equipment=(), attuned=(), str_override: int | None = None,
):
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Strong Hero"},
    )
    character = sheet["ruleset_character"]
    if str_override is not None:
        character["abilities"]["str"] = str_override
    # 重掷窗口会把伤害挂起；本文件不测伤害重掷。
    feats = character["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    sheet["equipment"] = [dict(row) for row in equipment]
    sheet["inventory"] = []
    # 同调状态必须在 reconcile 之前写入：缺失会被当成旧档并初始化为空。
    character["attunement"] = {"refs": list(attuned)}
    return sheet, character


def _reconcile(sheet, bundle):
    return Dnd2024CharacterStateReconciler(bundle).reconcile(
        sheet, frozenset({"equipment"}),
    )


def _delta(bare_str: int) -> int:
    return ability_modifier(max(bare_str, 19)) - ability_modifier(bare_str)


#: 属性设定牵连的派生键。``attuned_refs`` 不在此列：脱下装备不会取消同调
#: （RAW 同调与穿戴是两件事），所以整份 ``derived`` 比较会在那一项上假红。
_ABILITY_DERIVED = (
    "armor_class", "armor_training", "speed", "saving_throws",
    "skill_values", "passive_perception", "long_jump_ft", "high_jump_ft",
)


def _ability_derived(derived: dict) -> dict:
    return {key: derived.get(key) for key in _ABILITY_DERIVED}


def test_gauntlets_lift_every_ability_derived_number(runtime, bundle) -> None:
    bare, bare_character = _sheet(runtime)
    _reconcile(bare, bundle)
    worn, character = _sheet(
        runtime, equipment=[_equip(GAUNT)], attuned=(GAUNT,),
    )
    _reconcile(worn, bundle)

    before = bare_character["derived"]
    after = character["derived"]
    delta = _delta(int(bare_character["abilities"]["str"]))
    assert delta > 0, "预置角色的力量必须低于 19，否则本用例没有可观察的增量"

    # canonical 属性永不被改写（不变量 4 的限定语）。
    assert character["abilities"]["str"] == bare_character["abilities"]["str"]
    assert after["saving_throws"]["str"] == before["saving_throws"]["str"] + delta
    assert (
        after["skill_values"][ATHLETICS]
        == before["skill_values"][ATHLETICS] + delta
    )
    assert after["long_jump_ft"] == 19
    assert after["high_jump_ft"] == 3 + ability_modifier(19)
    # 力量不参与被动察觉：这条防的是"重算技能时把无关项也重算了"。
    assert after["passive_perception"] == before["passive_perception"]


def test_proficiency_still_applies_after_the_lift(runtime, bundle) -> None:
    """收口后的 ``derived_save`` 必须仍然加上熟练：重算不是"重写公式"。

    上面那条用增量比较（``before + delta``），它在"两边都漏掉熟练"时同样成立；
    这一条钉绝对值，专门抓"重算时把熟练项丢了"。
    """

    sheet, character = _sheet(runtime, equipment=[_equip(GAUNT)], attuned=(GAUNT,))
    _reconcile(sheet, bundle)

    assert "ability:str" in character["proficiencies"]["saving_throw_refs"]
    assert character["derived"]["saving_throws"]["str"] == (
        ability_modifier(19) + character["derived"]["proficiency_bonus"]
    )


def test_a_stronger_character_is_not_lowered(runtime, bundle) -> None:
    bare, bare_character = _sheet(runtime, str_override=20)
    _reconcile(bare, bundle)
    worn, character = _sheet(
        runtime, equipment=[_equip(GAUNT)], attuned=(GAUNT,), str_override=20,
    )
    _reconcile(worn, bundle)

    assert character["abilities"]["str"] == 20
    assert (
        character["derived"]["saving_throws"]["str"]
        == bare_character["derived"]["saving_throws"]["str"]
    )
    assert character["derived"]["long_jump_ft"] == 20


def test_unattuned_gauntlets_change_nothing(runtime, bundle) -> None:
    bare, bare_character = _sheet(runtime)
    _reconcile(bare, bundle)
    worn, character = _sheet(runtime, equipment=[_equip(GAUNT)], attuned=())
    _reconcile(worn, bundle)

    assert _ability_derived(character["derived"]) == _ability_derived(
        bare_character["derived"]
    )


def test_removing_the_gauntlets_restores_every_number(runtime, bundle) -> None:
    """幂等短路的钉子：只改这三项时，短路条件漏比就会让它永不恢复。"""

    bare, bare_character = _sheet(runtime)
    _reconcile(bare, bundle)
    sheet, character = _sheet(runtime, equipment=[_equip(GAUNT)], attuned=(GAUNT,))
    _reconcile(sheet, bundle)

    sheet["equipment"] = []
    summary = _reconcile(sheet, bundle)

    assert summary is not None, "脱下必须真正触发一次重算，而不是被判为已是最新"
    assert _ability_derived(character["derived"]) == _ability_derived(
        bare_character["derived"]
    )


def test_a_second_reconcile_is_a_no_op(runtime, bundle) -> None:
    sheet, _ = _sheet(runtime, equipment=[_equip(GAUNT)], attuned=(GAUNT,))
    _reconcile(sheet, bundle)

    assert _reconcile(sheet, bundle) is None


def test_the_companion_path_recomputes_ability_derived(runtime, bundle) -> None:
    """``reconcile_canonical`` 没有 ``item_refs`` 比较，它的短路只比 derived。

    护手不改 AC，所以"戴上它"在同伴路径上会让 ``previous_ac == armor_class``
    成立。若幂等短路漏比 ``saving_throws``，这里会返回 ``None`` 并留下旧豁免
    ——玩家路径被 ``previous_refs`` 兜住，同伴路径没有，这是两条路径真正的差异。
    """

    sheet, character = _sheet(runtime, attuned=(GAUNT,))
    _reconcile(sheet, bundle)
    before = character["derived"]["saving_throws"]["str"]

    # 同调已经在位，这里只把物品"穿上"：``attuned_refs`` 不变、护手不改 AC，
    # 于是唯一会变的就是三项属性派生——正是短路比较要覆盖的那一段。
    character["equipment"]["item_refs"] = [GAUNT]
    summary = Dnd2024CharacterStateReconciler(bundle).reconcile_canonical(character)

    assert summary is not None
    assert character["derived"]["saving_throws"]["str"] == before + _delta(
        int(character["abilities"]["str"])
    )
    # 第二次不该再写：同伴路径的短路现在也要覆盖这三项。
    assert Dnd2024CharacterStateReconciler(bundle).reconcile_canonical(character) is None


def test_the_canonical_skill_cache_follows_the_gauntlets(runtime, bundle) -> None:
    """技能消费方读 ``proficiencies.skill_values``，不是 ``derived`` 那份快照。

    两条协调路径都要写这份 canonical 缓存，也要把它纳入幂等短路：只看
    ``derived`` 会让"摘下护手"被判成已是最新，力量技能永远停在 19 的值。
    """

    bare, bare_character = _sheet(runtime)
    _reconcile(bare, bundle)
    base = bare_character["proficiencies"]["skill_values"][ATHLETICS]

    sheet, character = _sheet(runtime, equipment=[_equip(GAUNT)], attuned=(GAUNT,))
    _reconcile(sheet, bundle)
    lifted = base + _delta(int(character["abilities"]["str"]))
    assert character["proficiencies"]["skill_values"][ATHLETICS] == lifted

    sheet["equipment"] = []
    assert _reconcile(sheet, bundle) is not None
    assert character["proficiencies"]["skill_values"][ATHLETICS] == base

    # 同伴路径（``reconcile_canonical``）独立走一遍同样的写回。
    companion, companion_character = _sheet(runtime, attuned=(GAUNT,))
    _reconcile(companion, bundle)
    companion_character["equipment"]["item_refs"] = [GAUNT]
    reconciler = Dnd2024CharacterStateReconciler(bundle)
    assert reconciler.reconcile_canonical(companion_character) is not None
    assert companion_character["proficiencies"]["skill_values"][ATHLETICS] == (
        base + _delta(int(companion_character["abilities"]["str"]))
    )
    assert reconciler.reconcile_canonical(companion_character) is None
    assert companion_character["proficiencies"]["skill_values"][ATHLETICS] == (
        base + _delta(int(companion_character["abilities"]["str"]))
    )


def test_strength_nineteen_removes_a_heavy_armor_speed_penalty(runtime, bundle) -> None:
    """连带效应：``derive_armor_training_state`` 也读 ``str``。

    链条顺序必须是"先算穿戴后属性，再判力量需求，再算速度"。顺序反了，速度
    惩罚会留在 19 力量的角色身上——这是本片最容易只对了一半的地方。
    """

    heavy, heavy_character = _sheet(
        runtime, equipment=[_equip(MAIL)], str_override=8,
    )
    _reconcile(heavy, bundle)
    assert heavy_character["derived"]["armor_training"]["speed_penalty"] == 10

    lifted, lifted_character = _sheet(
        runtime,
        equipment=[_equip(MAIL), _equip(GAUNT)],
        attuned=(GAUNT,),
        str_override=8,
    )
    _reconcile(lifted, bundle)

    assert lifted_character["derived"]["armor_training"]["speed_penalty"] == 0
    assert (
        lifted_character["derived"]["speed"]
        == heavy_character["derived"]["speed"] + 10
    )


def test_max_hp_is_not_touched(runtime, bundle) -> None:
    """D5 的钉子：本片的通道不管 HP。体质设定类载体要另开裁决。"""

    bare, bare_character = _sheet(runtime)
    _reconcile(bare, bundle)
    worn, character = _sheet(runtime, equipment=[_equip(GAUNT)], attuned=(GAUNT,))
    _reconcile(worn, bundle)

    assert character["resources"]["max_hp"] == bare_character["resources"]["max_hp"]
    assert character["resources"]["hp"] == bare_character["resources"]["hp"]


# --------------------------------------------------------------------------
# 6. 视图：战斗读的 abilities 是穿戴后的值
# --------------------------------------------------------------------------

def test_the_combat_view_reads_the_lifted_strength(runtime) -> None:
    engine, instance = _combat_instance(
        runtime, [_equip(GAUNT)], attuned=(GAUNT,),
    )
    view = _view(engine, instance)

    assert view["abilities"]["str"] == 19
    assert view["worn"]["set_ability"] == {"str": 19}
    assert ability_modifier(view["abilities"]["str"]) == 4


def test_the_view_without_attunement_keeps_the_sheet_score(runtime) -> None:
    engine, instance = _combat_instance(runtime, [_equip(GAUNT)], attuned=())
    view = _view(engine, instance)

    assert view["worn"]["set_ability"] == {}
    assert view["abilities"]["str"] < 19


def test_the_worn_payload_carries_all_keys(bundle) -> None:
    effects = worn_effects(
        {"equipment_refs": [GAUNT], "attuned_refs": [GAUNT]}, bundle,
    )

    assert isinstance(effects, WornEffects)
    assert list(effects.as_payload()) == [
        "attack_bonus", "damage_bonus", "save_bonus", "resistance", "immunity",
        "condition_immunity", "set_ability", "ability_bonus", "spell_bonus",
        "advantage",
        "weapon_attack_bonus", "weapon_damage_bonus", "weapon_proficiency",
        "speed_grants", "difficult_terrain_immune", "speed_reduction_immune",
        "weapon_riders", "ability_check_bonus", "ignore_cover", "disadvantage",
        "skill_bonus", "darkvision",
        "critical_defense",
    ]

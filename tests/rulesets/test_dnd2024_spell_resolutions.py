"""S0-SP-ACC5 step 2: four resolutions, and consumers ask the table.

Step 1 (`test_dnd2024_spell_mode_shapes.py`) pinned *what a mode may be made
of*.  This step pins *how a cast decides its result* — the thing the spec calls
the watershed: fifteen modes collapsing into "4 resolutions × modifier fields".

The modifier fields are step 1's keys, and they are orthogonal on purpose:
``damage`` is legal on attack, save, automatic and zone, so a payload is not a
sub-resolution.  What is left over — the question every consumer actually asks,
"is this an attack?", "does it need a save?", "is it a zone?" — is a four-value
axis, and that is what ``ModeShape.resolution`` declares.

These tests pin the axis against the mode-name comparisons it replaced.  Each
one is written as "the old predicate, restated": if someone moves a mode from
one resolution to another, the mode-set assertion fails and names the mode,
instead of the change landing silently in whichever branch happens to be
evaluated first.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

from src.rulesets.dnd2024.combat.catalog import SPELL_MODES, Dnd2024CombatCatalog
from src.rulesets.dnd2024.combat.spell_shapes import (
    SPELL_MODE_SHAPES,
    Resolution,
    Side,
    Window,
    ZoneKind,
    shape_of,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

RUNTIME = Dnd2024Runtime()

#: 旧代码里按 mode 名写成的集合，逐格搬到这里：`resolution` 换上去了，
#: 但"哪些 mode 落哪一格"必须与旧写法逐字相同，否则这不是收口而是改语义。
LEGACY_SPLIT = {
    Resolution.ATTACK: {"spell_attack"},
    Resolution.SAVE: {"saving_throw", "form", "damage_reaction"},
    Resolution.AUTOMATIC: {
        "automatic_damage", "healing", "temp_hp", "buff", "debuff",
        "triggered_damage", "reaction_defense", "dispel", "revive",
        "stabilize", "teleport", "summon", "construct", "preserve",
    },
    Resolution.ZONE: {"area", "obscuring_zone"},
}

#: `validation_spells` 里那段内联集合，与 `view.BENEFICIAL_MODES` 是同一份。
LEGACY_BENEFICIAL = {
    "healing", "buff", "stabilize", "temp_hp", "teleport", "revive", "summon",
    "construct", "preserve",
}


def _modes_at(resolution: Resolution) -> set[str]:
    return {
        mode for mode, shape in SPELL_MODE_SHAPES.items()
        if shape.resolution is resolution
    }


def test_every_mode_declares_one_of_the_four_resolutions() -> None:
    """15 个 mode 全部分完，四格都用上，且没有第五种。

    `ModeShape.resolution` 没有默认值，所以"新加一个 mode 忘了归类"在构造
    期就是 TypeError——这条用例守的是另一半：四格真的都被用到了，没有一格
    是留着以后再说。
    """

    assert set(Resolution) == set(LEGACY_SPLIT)
    assert _modes_at(Resolution.ZONE), "no mode settles as a zone"
    assert _modes_at(Resolution.ATTACK), "no mode resolves by attack roll"
    assert _modes_at(Resolution.SAVE), "no mode resolves by saving throw"


def test_the_resolution_split_says_exactly_what_the_mode_comparisons_said() -> None:
    """逐格与旧写法对账——这是"收口"与"改语义"之间唯一的分界线。"""

    for resolution, expected in LEGACY_SPLIT.items():
        assert _modes_at(resolution) == expected, resolution


def test_only_triggered_modes_are_offered_outside_the_cast_window() -> None:
    """窗口是一格修饰，不是新的分辨率：反应/触发法术的结算仍按 resolution 分派。

    消费者此前逐个比 `mode == "reaction_defense"` / `"triggered_damage"`；
    现在读 `window`，非施放窗口只允许注册的这三个触发模式。
    """

    off_cast = {
        mode for mode, shape in SPELL_MODE_SHAPES.items()
        if shape.window is not Window.CAST
    }
    assert off_cast == {"triggered_damage", "reaction_defense", "damage_reaction"}
    assert SPELL_MODE_SHAPES["triggered_damage"].window is Window.ON_HIT
    assert SPELL_MODE_SHAPES["reaction_defense"].window is Window.ON_BEING_HIT
    assert SPELL_MODE_SHAPES["damage_reaction"].window is Window.AFTER_DAMAGE


def test_the_target_side_split_replaces_the_two_copies_of_the_beneficial_set() -> None:
    """`Side` 就是原来那两份集合：`view.BENEFICIAL_MODES` 与校验里的内联副本。

    两份都对，但没有人保证同时改；搬进表里之后两份都读它，这条用例说明
    "搬过来"而不是"另起一份"。
    """

    ally = {
        mode for mode, shape in SPELL_MODE_SHAPES.items()
        if shape.side is Side.ALLY
    }
    anyone = {
        mode for mode, shape in SPELL_MODE_SHAPES.items()
        if shape.side is Side.ANY
    }
    assert ally == LEGACY_BENEFICIAL
    assert anyone == {"dispel", "form"}
    # 其余全是敌方：表里没有第四种说法，也就不存在"忘了归类"的中间态。
    assert ally | anyone | {
        mode for mode, shape in SPELL_MODE_SHAPES.items()
        if shape.side is Side.ENEMY
    } == set(SPELL_MODE_SHAPES)


def test_the_view_answers_target_side_from_the_same_row() -> None:
    """投影里的 `target_side` 必须就是表里那一格。

    单看表是绿的吗？如果 `view._target_side` 被改回硬编码（或改成常量），
    上面那条只读表的用例照样绿——所以这里对**投影函数本身**断言一遍。这是
    "两份合成一份"的验收：改一处，另一处跟着变。
    """

    from src.rulesets.dnd2024.combat.view import _target_side

    for mode, shape in SPELL_MODE_SHAPES.items():
        assert _target_side(mode) == shape.side.value, mode


def test_the_zone_kind_tells_the_two_zone_modes_apart() -> None:
    """两族都"不即时结算"，但施放路径完全不同——一个是落事实，一个是落事实
    再加逐次结算。合成一格会让 `cast_area_events` 被遮蔽区走一遍。
    """

    settling = {
        mode for mode, shape in SPELL_MODE_SHAPES.items()
        if shape.zone is ZoneKind.SETTLED
    }
    obscuring = {
        mode for mode, shape in SPELL_MODE_SHAPES.items()
        if shape.zone is ZoneKind.OBSCURING
    }
    assert settling == {"area"}
    assert obscuring == {"obscuring_zone"}


def test_only_the_zone_resolutions_declare_a_zone_kind() -> None:
    """`zone` 是 `resolution is ZONE` 的细分，不是一条独立的旁路。"""

    for mode, shape in SPELL_MODE_SHAPES.items():
        if shape.resolution is not Resolution.ZONE:
            assert shape.zone is None, mode
        else:
            assert shape.zone is not None, mode


def test_damage_only_lives_in_the_shapes_that_roll_it() -> None:
    """`damage` 只出现在四种形状里——这条是"用载荷当判据"的许可证。

    `catalog` 里原先用 `mode == "temp_hp"` 判"这一行有没有临时血公式"，
    现在改判 `"temp_hp" in effect`：只有这条键被关在 `temp_hp` 那一格里，
    这个替换才成立。哪天有人把 `damage` 放进 `healing` 的形状，这条用例会
    先红，`catalog` 那句替换也就不再是等价的。

    注意 `area` **不在**这一格里：区域的伤害写在 `settlements` 的逐条规则里
    （同一块地每次触发都要重掷），所以它没有一个静态的 `damage` 键。这正是
    "载荷与分辨率正交"的具体样子——同是 ZONE，遮蔽区连伤害都没有。
    """

    with_damage = {
        mode for mode, shape in SPELL_MODE_SHAPES.items() if "damage" in shape.keys
    }
    assert with_damage == {
        "spell_attack", "saving_throw", "automatic_damage", "triggered_damage",
        # A construct cast is automatic (it places an object), yet its optional
        # strike rolls damage on an attack roll: presence of `damage` is what
        # says the shape rolls it.
        "construct",
        # 受伤后反应（Hellish Rebuke）走豁免伤害，只经 after_damage 窗口施放。
        "damage_reaction",
    }


def test_only_the_settling_zone_declares_settlements() -> None:
    """区域的伤害与效果住在这条键里，而且只属于那一格。

    `settlement_damage(effect)` 读的是它，`validation_spells` 的"这条法术造成
    伤害吗"也读它。除 `area` 之外谁声明 `settlements`，就说明有人在别处也
    开始逐次结算了——那需要一条新的 resolution，不是加一个键。
    """

    with_settlements = {
        mode for mode, shape in SPELL_MODE_SHAPES.items() if "settlements" in shape.keys
    }
    assert with_settlements == {"area"}


def test_healing_and_temp_hp_name_their_own_payload() -> None:
    """两个载荷键各自只属于一个 mode：`"healing" in effect` 才等价于旧判断。"""

    assert {m for m, s in SPELL_MODE_SHAPES.items() if "healing" in s.keys} == {"healing"}
    assert {m for m, s in SPELL_MODE_SHAPES.items() if "temp_hp" in s.keys} == {"temp_hp"}


def test_shape_of_has_no_default_for_an_unknown_mode() -> None:
    """兜底会让"表里少了某个 mode"变成"它按别的形状结算"。

    装载期已经拒绝表外 mode，所以真走到这里说明有人绕过了装载期——宁可当场
    炸，不要给一个看起来像答案的默认值。
    """

    with pytest.raises(KeyError):
        shape_of({"mode": "summoning"})


def test_every_shipped_spell_gets_a_shape_from_the_loaded_catalog() -> None:
    """每条已装载的法术都能问到形状，且四格都不是空的。

    数量不写死：它属于覆盖率棘轮（`spell_coverage.BASELINE_EFFECTS`），而这
    条链上的基座还停在 62（ACC-1 在另一个 PR 里把它对齐到 71）。在这里再钉
    一个数字，等于让本片依赖那个 PR 先合入——而这条用例要证明的是"装载器认
    的每一条都问得到形状"，不需要一个数字来证明。
    """

    bundle = RUNTIME.load_bundle("en")
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    assert catalog.spell_effects
    resolutions = {shape_of(effect).resolution for effect in catalog.spell_effects.values()}
    assert resolutions == set(Resolution)


#: 区域法术点名表。任务书写"settlements 13 条"，main 的 S0-GEO6 把墙带进了
#: 第 14 条（`wall_of_fire`）；S0-SP fill 的 `insect_plague` 是第 15 条；
#: S0-SP zone_cells S2 的 `sleet_storm` 是第 16 条、S3 的 `cloudkill` 是第
#: 17 条、S4 的 `entangle` / `web` / `black_tentacles` 是第 18-20 条、S5 的
#: `spirit_guardians` 是第 21 条；S0-MV S2 的 `slow` 是第 22 条。点名而不是数数：
#: 换掉其中一条也是回归。
SETTLING_ZONES = {
    "black_tentacles", "circle_of_death", "cloudkill", "cone_of_cold",
    "entangle", "faerie_fire", "fireball", "flame_strike", "freezing_sphere",
    "grease", "insect_plague", "lightning_bolt", "shatter", "sleet_storm",
    "sleep", "slow", "spirit_guardians", "stinking_cloud", "sunburst",
    "thunderwave", "wall_of_fire", "web",
}


def test_the_settling_zones_are_still_the_settling_zones() -> None:
    """收口不得让一条区域法术换路（§5.4 停止条件 1 的数据侧）。

    行为本身由 `test_dnd2024_geo_area.py` / `test_dnd2024_aoe_damage_spells.py`
    逐条守着；这条守的是**分类**——`zone_created_event` 现在按
    `shape.zone is SETTLED` 决定写不写 `save_dc` 与 `spell_level`，分类挪了
    一步，数值就会跟着变而事件形状不变。
    """

    bundle = RUNTIME.load_bundle("en")
    effects = bundle.get("combat_catalog", "srd_combat_core")["spell_effects"]
    settling = {
        spell_id for spell_id, effect in effects.items()
        if shape_of(effect).zone is ZoneKind.SETTLED
    }
    assert settling == SETTLING_ZONES


#: 还没迁到形状读取的分派点，**按相对路径钉住**，只许减。
#:
#: 作用域是 `src/rulesets/dnd2024/**`，不是只 `combat/*.py`。ACC-5 迁走的 45 处
#: 大多在 `combat/`，可同一个问题在 `spells/metamagic.py`、`features/option_pool.py`、
#: `exploration/engine.py`、`items/activation.py` 里也还在问。只守 `combat/` 的话，
#: "只许减"对它们不成立：下一个人在 `option_pool.py` 里再写一句
#: `mode == "spell_attack"` 不会让任何东西变红。所以建表时一并钉上。
#:
#: 留下的都是"载荷族"而不是"分辨率"：`healing` / `temp_hp` / `dispel` /
#: `revive` / `stabilize` / `teleport` 各有自己的载荷键（或干脆住在施放上下文
#: 里），所以它们既不是四种分辨率之一，也无法从数据上认出来——只能按名字
#: 分派。`effect_items.py` 那 6 处正是这一类：`normalize_spell_effect` 问的是
#: "这一族要生成哪种 item"，而 `stabilize` / `dispel` / `revive` / `teleport`
#: 四族的 resolution 全是 `automatic`，拿四格判它们等于没判。（那里也不能直接
#: 读表——`spell_shapes` 反向 import 了它的 `AREA_ORDER`，会成环；但这是次要
#: 理由，主因是四格本来就回答不了这个问题。）
#:
#: `catalog.py` 的唯一一处是 main 的 `cast_dash` 校验（S0-SP10）：它要求
#: "只挂在 `buff` 上、且是单个自我目标"。`buff` 在 `AUTOMATIC` 那一格里与
#: `healing` / `dispel` 同格，四格判不出来，所以它和上面几族是同一类。
#:
#: `availability` / `reaction_spells` / `triggered_spells` / `check_modes`
#: 在 ACC-5 的白名单之外，本片没动，所以按现值钉住而不是记成 0。
#:
#: `combat/` 之外的四份同样是按现值钉住，理由各不相同：
#:
#: * `spells/metamagic.py` 那两处问的是"这次施法有没有豁免 / 攻击检定"
#:   （`_saves` / `_attack_roll`），与已钉的 `availability.py` 是同一个问题；
#:   该迁的正是它们，但同样在白名单之外。
#: * `features/option_pool.py` 的 `!= "spell_attack"` 同上：戏法筛选里的攻击判定。
#: * `exploration/engine.py` 的两处（`healing` / `buff`）是探索施法的载荷分派，
#:   与 `spell_resolution.py` 那十处同族——四格回答不了"该生成哪种载荷"。
#: * `items/activation.py` 是道具激活的**装载期校验**（`mode must be healing`），
#:   问的不是法术分派，只是恰好用了同一个词。
PINNED_MODE_LITERALS = {
    "combat/spell_resolution.py": 10,
    "combat/effect_items.py": 6,
    "combat/validation_spells.py": 6,
    "combat/availability.py": 5,
    "combat/reaction_spells.py": 2,
    "combat/triggered_spells.py": 2,
    "combat/catalog.py": 1,
    "combat/check_modes.py": 1,
    "spells/metamagic.py": 2,
    "exploration/engine.py": 2,
    "features/option_pool.py": 1,
    "items/activation.py": 1,
}

RULESET_ROOT = pathlib.Path("src/rulesets/dnd2024")


def _pin_key(path: pathlib.Path) -> str:
    """钉子按相对路径命名：ruleset 里叫 `engine.py` 的文件不止一个。"""

    return path.relative_to(RULESET_ROOT).as_posix()


def _mode_literal_sites(path: pathlib.Path) -> int:
    """这个文件里有几处比较的字符串常量落在 `SPELL_MODES` 里。

    只数"比较"和"成员测试"，不数 `set(effect)` 之类的集合逻辑：判据是
    "这句话在问这个 mode 是不是 X"，而不是"这个文件里出现过 mode 这两个字"。
    """

    tree = ast.parse(path.read_text(encoding="utf-8"))
    count = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        text = ast.unparse(node)
        if "mode" not in text:
            continue
        literals = {
            sub.value for sub in ast.walk(node)
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str)
        }
        if literals & SPELL_MODES:
            count += 1
    return count


def test_no_ruleset_module_grows_a_new_mode_name_comparison() -> None:
    """收缩型棘轮：分派点只许减，不许加。

    加一处意味着"新行为绕开了表"——那正是 ACC-5 要消灭的形态。要加就先改
    `spell_shapes`，把它变成一格；确实是"载荷族"的，在
    `PINNED_MODE_LITERALS` 里上调并写清理由，但那意味着本片的前提变了。
    """

    grown = {}
    for path in sorted(RULESET_ROOT.rglob("*.py")):
        key = _pin_key(path)
        pinned = PINNED_MODE_LITERALS.get(key, 0)
        actual = _mode_literal_sites(path)
        if actual > pinned:
            grown[key] = (pinned, actual)
    assert not grown, f"mode-name comparisons grew: {grown}"


def test_the_pinned_files_still_exist_and_still_have_what_was_pinned() -> None:
    """钉子要么指着一个还在的文件，要么就说明它已经被迁走了。

    少了这条，删掉一个文件会让它的钉子永远成立（`rglob` 找不到 → 不增长 →
    绿），而那正是"棘轮看起来还在、其实已经空了"。
    """

    present = {_pin_key(path) for path in RULESET_ROOT.rglob("*.py")}
    missing = set(PINNED_MODE_LITERALS) - present
    assert not missing, f"pinned files are gone: {missing}"
    for name, pinned in PINNED_MODE_LITERALS.items():
        actual = _mode_literal_sites(RULESET_ROOT / name)
        assert actual <= pinned

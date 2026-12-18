"""S0-SP-ACC5: one table says what each spell mode may be made of.

The vocabulary (`effect_items.SPELL_EFFECT_KEYS`) already rejects keys nobody
knows.  What it could not reject is a key that *another* mode knows: a
``healing`` spell declaring ``damage`` loads fine, normalizes into an item the
healing path never reads, and the table sees a spell that does something it
does not do.  That is the #905 failure turned inside out — there the key was
dropped, here it is kept and ignored.

``SPELL_MODE_SHAPES`` closes that in one place instead of one ``if`` per key per
mode.  These tests pin the three things a table like this gets wrong:

* drifting from the loader's own mode set (a new mode with no shape is a
  ``KeyError`` at load time, and a shape for a dead mode is dead weight);
* drifting from the key vocabulary (a shape naming a key the loader would
  reject makes the table a wish list, not a contract);
* being written from the data instead of from the resolvers — every shape must
  admit every shipped spell, and the one vocabulary key no mode accepts has to
  be named here so it cannot be forgotten silently.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

import pytest

from src.rulesets.dnd2024.combat.catalog import (
    SPELL_MODES,
    CombatCatalogError,
    Dnd2024CombatCatalog,
    _check_mode_shape,
)
from src.rulesets.dnd2024.combat.effect_items import SPELL_EFFECT_KEYS
from src.rulesets.dnd2024.combat.spell_shapes import SPELL_MODE_SHAPES
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

RUNTIME = Dnd2024Runtime()


def _shipped_effects() -> dict[str, dict]:
    bundle = RUNTIME.load_bundle("en")
    raw = bundle.get("combat_catalog", "srd_combat_core")
    return raw["spell_effects"]


def test_the_table_names_exactly_the_modes_the_loader_accepts() -> None:
    """表与 `SPELL_MODES` 是同一个集合，两个方向都查。

    少一个 mode：装载期 `SPELL_MODE_SHAPES[mode]` 直接 `KeyError`，那不是
    "拒绝了一条坏数据"，是"整包装不上"。多一个 mode：这张表开始描述一个
    不存在的东西，下一个人会照着它写数据。
    """

    assert set(SPELL_MODE_SHAPES) == SPELL_MODES


def test_no_shape_names_a_key_outside_the_spell_vocabulary() -> None:
    """表里的键必须先是词汇表里的键，否则它是愿望，不是契约。"""

    for mode, shape in SPELL_MODE_SHAPES.items():
        stray = sorted(shape.keys - SPELL_EFFECT_KEYS)
        assert not stray, f"{mode} names unknown key(s): {stray}"


def test_required_keys_are_always_allowed_keys() -> None:
    """必填必须是允许的子集；写错一边就是"要求一个不许出现的键"。"""

    for mode, shape in SPELL_MODE_SHAPES.items():
        assert shape.required <= shape.keys, mode


def test_every_vocabulary_key_is_part_of_at_least_one_mode() -> None:
    """词汇表里的键要么属于某个 mode，要么在这里被点名。

    ``push`` 是唯一的例外，而且它是**已知的缺口**而不是设计：施法侧
    （`normalize_spell_effect` → `render_effect` 的 ``position.changed``）
    已经会处理它，但目录里没有任何一条法术声明过推力，所以还没有哪个 mode
    的形状包含它。把它塞进某张表等于凭想象决定"哪个 mode 会推人"；把它写成
    这里的点名，则保证"哪天有人加了推力，这条断言会红，必须回来解释"。
    """

    covered = set().union(*(shape.keys for shape in SPELL_MODE_SHAPES.values()))
    # `end_concentration` is the same kind of gap for a different reason: it is
    # authored only inside an area settlement's `effect_items` (Sleet Storm),
    # never as a top-level spell field, so no mode shape claims it. Naming it
    # here keeps the guard honest: a top-level use would have to come back and
    # explain which mode owns it.
    assert SPELL_EFFECT_KEYS - covered == {"push", "end_concentration"}


def test_every_shipped_spell_fits_the_shape_of_its_own_mode() -> None:
    """表要收得下仓库里已有的每一条法术。

    独立于装载路径再走一遍：`from_bundle` 只要有一条不过就整包失败，所以
    "装载成功"已经隐含这件事；但那条隐含关系会在有人把这段校验挪到
    `from_bundle` 之外时悄悄消失。这里直接对原始数据断言，不依赖调用顺序。
    """

    effects = _shipped_effects()
    assert effects, "the shipped catalog has no spell effects to check"
    for spell_id, effect in effects.items():
        _check_mode_shape(effect, spell_id)


def test_the_loader_itself_refuses_a_spell_outside_its_mode_shape() -> None:
    """端到端：不是"这个函数会拒绝"，而是"这包装不上"。

    少了这一条，把 `from_bundle` 里那句 `_check_mode_shape` 删掉、函数留着，
    上面所有 helper 级用例照样全绿——这正是"改报告字段而不改数据源"那种
    假绿在测试侧的等价物。

    ``dataclasses.replace`` 是 `LoadedRulesetBundle` 自己指定的改名方式
    （见 ``derived`` 的说明）：直接改 ``entities`` 会污染已经缓存下来的
    catalog，别的用例会看到这条坏法术。
    """

    bundle = RUNTIME.load_bundle("en")
    entities = deepcopy(bundle.entities)
    effects = entities["combat_catalog"]["srd_combat_core"]["spell_effects"]
    effects["cure_wounds"] = {**effects["cure_wounds"], "damage": "1d8"}

    with pytest.raises(CombatCatalogError, match="cure_wounds"):
        Dnd2024CombatCatalog.from_bundle(replace(bundle, entities=entities))


@pytest.mark.parametrize(
    ("effect", "message"),
    [
        # 另一族法术的写法抄了过来：键本身合法，这个 mode 从不读它。
        ({"mode": "healing", "range": 5, "healing": "1d8", "damage": "1d8"},
         "damage is not part of the healing shape"),
        # 豁免法术的"半"与攻击法术的"半"是两件事，抄错就会变成命中减半。
        ({"mode": "saving_throw", "range": 60, "save": "dex", "half_on_miss": True},
         "half_on_miss is not part of the saving_throw shape"),
        # 参数全在施放上下文里的 mode，不该带任何载荷键。
        ({"mode": "dispel", "range": 60, "condition": "poisoned"},
         "condition is not part of the dispel shape"),
        # 缺了定义性字段：装着合法样子，什么也不做。
        ({"mode": "saving_throw", "range": 60, "damage": "8d6"},
         "saving_throw needs save"),
        ({"mode": "triggered_damage", "range": 5, "damage": "2d6"},
         "triggered_damage needs trigger"),
        ({"mode": "healing", "range": 5}, "healing needs healing"),
    ],
)
def test_a_spell_outside_its_mode_shape_is_refused(
    effect: dict, message: str,
) -> None:
    with pytest.raises(CombatCatalogError, match=message):
        _check_mode_shape(effect, "probe")


def test_the_refusal_names_the_spell_not_just_the_key() -> None:
    """报错要能定位到哪条法术：内容作者手里只有 id，没有行号。"""

    with pytest.raises(CombatCatalogError, match="fireball"):
        _check_mode_shape(
            {"mode": "healing", "range": 5, "healing": "1d8", "damage": "1d8"},
            "fireball",
        )

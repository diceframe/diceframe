"""锥与线的声明能力（S0-GEO5 §3 D2）。

装载期拒绝不是风格问题：一条被声明过、引擎却结算不了的区域，读起来像支持，
到了桌上什么也不发生（#905 的形态）。所以这张表用"能不能装进来"来测，而不是
测某个函数返回了什么。
"""

from __future__ import annotations

from typing import Any

import pytest

from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)


def _area(shape: str, **extra: Any) -> dict[str, Any]:
    return {
        "mode": "area",
        "shape": shape,
        "range": 30,
        "settlements": [{
            "at": "on_create",
            "subject": "all",
            "save": "dex",
            "effect_items": [{"damage": {"dice": "2d6", "type": "fire"}}],
        }],
        **extra,
    }


def test_a_cone_declares_its_length_as_size_ft() -> None:
    """锥没有第二个尺寸：2024 的锥在任意距离的宽度等于该距离，所以只有长度。"""

    Dnd2024CombatCatalog._validate_area_effect(_area("cone", size_ft=15), "burning_hands")


def test_a_line_declares_length_and_width_instead_of_a_size() -> None:
    Dnd2024CombatCatalog._validate_area_effect(
        _area("line", length_ft=30, width_ft=5), "lightning_bolt",
    )


@pytest.mark.parametrize("missing", ["length_ft", "width_ft"])
def test_a_line_without_one_of_its_two_sizes_is_refused(missing: str) -> None:
    """几何只在这一对都给全时才画得出一条线，所以缺一个就该装载期报错。"""

    effect = _area("line", length_ft=30, width_ft=5)
    effect.pop(missing)
    with pytest.raises(CombatCatalogError, match=missing):
        Dnd2024CombatCatalog._validate_area_effect(effect, "lightning_bolt")


def test_a_line_may_not_substitute_size_for_length() -> None:
    """`size_ft` 不是线的字段：几何读 length/width，给了 size 也画不出来。"""

    with pytest.raises(CombatCatalogError, match="length_ft"):
        Dnd2024CombatCatalog._validate_area_effect(_area("line", size_ft=30), "lightning_bolt")


def test_a_cone_without_a_size_is_refused() -> None:
    with pytest.raises(CombatCatalogError, match="size is invalid"):
        Dnd2024CombatCatalog._validate_area_effect(_area("cone"), "burning_hands")


def test_the_declaration_may_carry_a_direction() -> None:
    """朝向可以写在数据里（作为默认值），所以它必须是已登记的键。

    `area_settlement` 在意图没给角度时读它；一个未登记的键会在这里被
    "未知字段"守卫拒掉，而那条守卫存在的理由正是"拼错的键别静默生效"。
    """

    Dnd2024CombatCatalog._validate_area_effect(
        _area("cone", size_ft=15, direction_deg=0), "burning_hands",
    )


@pytest.mark.parametrize("declared", ["north", "90", True, float("inf"), float("nan")])
def test_a_declared_direction_must_be_a_finite_number(declared: object) -> None:
    """声明里的朝向是几何层要 ``float()`` 的数据：不是数就在装载期拒掉。

    棋盘上意图必须自带角度，这个声明值不会被读到；正因如此，一个 ``"north"``
    能一路活到一维结算才抛 ``ValueError``——那不是被拒的意图，是 500。
    """

    with pytest.raises(CombatCatalogError, match="direction_deg"):
        Dnd2024CombatCatalog._validate_area_effect(
            _area("cone", size_ft=15, direction_deg=declared), "burning_hands",
        )


@pytest.mark.parametrize("declared", [90, 90.0, 0, -45, 450])
def test_a_declared_direction_that_is_a_number_loads(declared: object) -> None:
    Dnd2024CombatCatalog._validate_area_effect(
        _area("cone", size_ft=15, direction_deg=declared), "burning_hands",
    )

"""The eight invocations whose spell body does not exist yet.

Wiring and refusal are two different decisions, and both are made here.  The
free-slot row, the level and the "on yourself" restriction are written now, so
a spell body landing later is a one-field change (``not_automated`` ->
``complete``) instead of a redesign.  Until then the pool refuses the pick and
names what is missing, because a selectable invocation that does nothing is
worse than one that says it is not implemented.

The last test is a tripwire: it fails the moment one of these spells gains a
``spell_effects`` entry, so the status flip cannot be forgotten.
"""

from __future__ import annotations

import pytest

from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.features.resolver import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.catalog import Dnd2024SpellCatalog

import test_dnd2024_invocation_core as invocation_core

LOCALE = "en"
WARLOCK = "class:warlock"
POOL = "eldritch_invocations"

#: ``id`` -> (最低等级, 免槽施放的环阶, 法术 ref, 是否只能对自己, 缺什么)
STUBS: dict[str, tuple[int, int, str, bool, str]] = {
    "ascendant_step": (5, 2, "spell:levitate", True, "vertical_axis"),
    "mask_of_many_faces": (2, 1, "spell:disguise_self", False, "appearance_layer"),
    "master_of_myriad_forms": (5, 2, "spell:alter_self", False, "form_override"),
    "misty_visions": (2, 1, "spell:silent_image", False, "illusion_layer"),
    "one_with_shadows": (5, 2, "spell:invisibility", True, "light_model"),
    "otherworldly_leap": (2, 1, "spell:jump", True, "movement_pricing"),
    "visions_of_distant_realms": (9, 4, "spell:arcane_eye", False, "sensor_entity"),
    "whispers_of_the_grave": (7, 3, "spell:speak_with_dead", False, "corpse_dialogue"),
}

#: 原文写了 "on yourself" 的三条。其余五条的法术本身就是 Range: Self，或者
#: 原文没有把目标限死——多写一个 flag 会把那条规则改成它没有的规则。
SELF_LIMITED = {"ascendant_step", "one_with_shadows", "otherworldly_leap"}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def resolver(runtime: Dnd2024Runtime) -> Dnd2024ClassFeatureResolver:
    return Dnd2024ClassFeatureResolver(runtime.load_bundle(LOCALE))


@pytest.fixture(scope="module")
def spells(runtime: Dnd2024Runtime) -> Dnd2024SpellCatalog:
    return Dnd2024SpellCatalog.from_bundle(runtime.load_bundle(LOCALE))


def test_each_stub_already_carries_the_cast_it_will_need(
    resolver: Dnd2024ClassFeatureResolver, spells: Dnd2024SpellCatalog,
) -> None:
    pool = resolver.catalog.features_by_key[(WARLOCK, POOL)]
    for feature_id, (level, cast_level, spell_ref, self_only, reason) in STUBS.items():
        declared = resolver.catalog.features_by_key[(WARLOCK, feature_id)]
        assert declared.owner == WARLOCK
        assert declared.option_of == POOL
        assert declared.minimum_level == level, feature_id
        # 声明了却不在白名单里，玩家永远看不到（F-2 的反向校验）。
        assert f"feature:{feature_id}" in pool.choice.enabled_options
        assert declared.parameters["invocation_effect_status"] == "not_automated"
        assert declared.parameters["invocation_unautomated_reason"] == reason
        # 接线就在这里：法术一落地，这条行就能用，不需要改形状。
        assert declared.parameters["free_cast_slots"] == [
            f"{feature_id}:{cast_level}:unlimited:0:{spell_ref}",
        ]
        assert declared.parameters.get("invocation_free_cast_self_only", False) is self_only
        # 行里的环阶必须是这条法术的环阶：写成别的数字，免费施法会按错误环阶
        # 结算上环效果（或直接匹配不上）。
        spell = spells.get(spell_ref)
        assert spell is not None, spell_ref
        assert int(spell["level"]) == cast_level, spell_ref


def test_the_pool_offers_a_stub_and_says_what_is_missing() -> None:
    runtime, sheet = invocation_core._sheet(1)
    preview, _ = invocation_core._plan(runtime, sheet, picks=[])
    requirement = invocation_core._pool_requirement(preview)
    for feature_id in ("mask_of_many_faces", "misty_visions", "otherworldly_leap"):
        option = invocation_core._option(requirement, f"feature:{feature_id}")
        assert option["available"] is False
        # 面板只认第一类是"未实现"，声明里写的具体缺什么跟在后面给审计看。
        assert option["unavailable_reasons"] == [
            "effect_not_implemented", STUBS[feature_id][4],
        ], feature_id


def test_at_the_level_it_becomes_legal_the_only_blocker_is_the_effect() -> None:
    """等级到了还不给选，理由必须只剩"没实现"——否则玩家会以为是等级问题。"""

    runtime, sheet = invocation_core._sheet(4)
    preview, _ = invocation_core._plan(runtime, sheet, picks=[])
    requirement = invocation_core._pool_requirement(preview)
    for feature_id in ("ascendant_step", "master_of_myriad_forms", "one_with_shadows"):
        option = invocation_core._option(requirement, f"feature:{feature_id}")
        assert option["available"] is False
        assert option["unavailable_reasons"] == [
            "effect_not_implemented", STUBS[feature_id][4],
        ], feature_id


def test_a_stub_cannot_be_submitted() -> None:
    runtime, sheet = invocation_core._sheet(1)
    picks = ["feature:mask_of_many_faces"]
    preview, _ = invocation_core._plan(runtime, sheet, picks=picks)
    assert preview["ok"] is False
    assert any("effect_not_implemented" in error for error in preview["errors"])


def test_the_self_restriction_only_follows_the_words_on_yourself(
    resolver: Dnd2024ClassFeatureResolver, spells: Dnd2024SpellCatalog,
) -> None:
    flagged = {
        feature_id for feature_id, (_, _, _, self_only, _) in STUBS.items() if self_only
    }
    assert flagged == SELF_LIMITED
    for feature_id in SELF_LIMITED:
        # 原文说 "on yourself"，而法术本身允许选别人：限制必须挂在免槽行上。
        assert spells.get(STUBS[feature_id][2])["range"] != "Self", feature_id
    for feature_id in ("mask_of_many_faces", "master_of_myriad_forms"):
        # 这两条的法术本身就是 Range: Self，再挂一遍等于把"用槽施放"也限死。
        assert spells.get(STUBS[feature_id][2])["range"] == "Self", feature_id


def test_armor_of_shadows_is_not_dragged_down_by_the_stubs() -> None:
    runtime, sheet = invocation_core._sheet(1)
    preview, _ = invocation_core._plan(runtime, sheet, picks=[])
    requirement = invocation_core._pool_requirement(preview)
    option = invocation_core._option(requirement, "feature:armor_of_shadows")
    assert option["available"] is True, option["unavailable_reasons"]


def test_one_with_shadows_waits_for_light_not_for_the_spell(
    runtime: Dnd2024Runtime, resolver: Dnd2024ClassFeatureResolver,
) -> None:
    """Invisibility 早有可结算效果；这条卡的是光照，不是法术本体。"""

    effects = Dnd2024CombatCatalog.from_bundle(runtime.load_bundle(LOCALE)).spell_effects
    assert "invisibility" in effects
    declared = resolver.catalog.features_by_key[(WARLOCK, "one_with_shadows")]
    assert declared.parameters["invocation_unautomated_reason"] == "light_model"


def test_a_landed_spell_body_forces_the_status_flip(
    runtime: Dnd2024Runtime,
) -> None:
    """法术本体一落地，这条就红：把 ``not_automated`` 改成 ``complete`` 再删它。

    这是"无缝接上"的另一半——接线已经在了，唯一会漏的是那个状态位。只查
    "等法术本体"的那几条：One with Shadows 的法术本来就在，它等的是光照。
    """

    effects = Dnd2024CombatCatalog.from_bundle(runtime.load_bundle(LOCALE)).spell_effects
    landed = sorted(
        feature_id
        for feature_id, (_, _, spell_ref, _, reason) in STUBS.items()
        if reason != "light_model" and spell_ref.removeprefix("spell:") in effects
    )
    assert landed == [], (
        "these spells now have spell effects: "
        f"{landed}. Flip the matching feature's invocation_effect_status to "
        "'complete' (S0SP_INVOCATION_FREECAST_SPELL_REQUIREMENTS_2026-12-14.md §3), "
        "then remove them from STUBS here."
    )

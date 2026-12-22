"""Load-time cross-check: a condition a spell names must exist somewhere.

``spell_effects.heroism`` named ``condition: "heroism"`` for as long as the
spell has existed, and nothing in the registry answered to that code: the cast
emitted a ``condition.applied`` for a state with no declaration, so the spell
was a no-op that looked loaded.  Every producer-side check passed -- the
reference is shape-valid; only the merged registry can say whether anything
backs it.

This lives beside the catalog (not in it) because the check needs only the
two tables: the catalog crosses the size ratchet line whenever validation
grows in place, and this rule has no reason to share its file.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: 法术效果点名的条件码，但只有引擎代码按字面读、目录里没有条目。它们是
#: `condition_effects` 框架（S0-SP5）之前就有的形状：`shield` 的 +5 AC、
#: `cannot_regain_hp` 的"不能恢复生命值"、`see_invisibility` 的"看破隐形"……
#: 机制散在读它的地方（`reaction_spells`、各治疗路径、`invisible` 的
#: `negated_by`），搬进目录要先把这些读法收成声明，不在这次翻修里。
#: S0-MV S1 把 `shield_of_faith` 搬了出去：`condition_effects` 有了
#: `armor_class_bonus` 这一格，它的 +2 由声明盖章进实例，不再靠状态名。
#: 除这 7 个以外，`spell_effects` 点名的条件必须在目录里有定义——`heroism`
#: 悬空引用了很久却零效果，就是因为装载期没人查这件事。往这张表加名字之前
#: 先问：引擎真的在读这个码吗？读，就该给它一条 `condition_effects` 条目。
LEGACY_CODE_ONLY_CONDITIONS = frozenset({
    "cannot_regain_hp",
    "energy_resistant",
    "fire_shield_resistant",
    "hexed",
    "opportunity_attack_blocked",
    "see_invisibility",
    "shield",
})


def first_undeclared_spell_condition(
    effects: dict[str, Any], conditions: dict[str, Any],
) -> str:
    """The first ``"spell -> code"`` reference the registry cannot back, or ``""``.

    The exceptions are the legacy codes the engine reads by literal string
    (``LEGACY_CODE_ONLY_CONDITIONS``).  They are not a licence for new data: a
    new spell naming a code must declare its state.

    A catalog that ships **no** condition registry is tolerated as-is (the
    degenerate shape ``test_catalog_accepts_missing_conditions...`` pins):
    there is no table to call a reference dangling against.  The check is
    about a *declared* vocabulary missing a code, not about the absence of
    the vocabulary itself.
    """

    if not conditions:
        return ""
    for spell_id, effect in effects.items():
        if not isinstance(effect, dict):
            continue
        codes: list[str] = []
        condition = effect.get("condition")
        if isinstance(condition, str):
            codes.append(condition)
        elif isinstance(condition, dict):
            codes.extend(str(code) for code in condition.get("choices") or ())
        success = effect.get("condition_on_success")
        if isinstance(success, dict) and success.get("condition"):
            codes.append(str(success["condition"]))
        for code in codes:
            if code in conditions or code in LEGACY_CODE_ONLY_CONDITIONS:
                continue
            return f"{spell_id} -> {code}"
    return ""


def first_undeclared_template_condition(
    templates: Mapping[str, Any], conditions: Mapping[str, Any],
) -> str:
    """The first ``template/entry -> code`` a summon template names, or ``""``.

    An attack rider or a condition-only save action applies a condition by
    code; if no entry in the merged registry answers to that code the summon
    would emit a ``condition.applied`` for a state nothing defines.  Like
    :func:`first_undeclared_spell_condition`, a catalog that ships no
    condition table at all is tolerated as-is.
    """

    if not conditions:
        return ""
    for template_id in sorted(templates):
        template = templates[template_id]
        if not isinstance(template, Mapping):
            continue
        for attack in template.get("attacks") or []:
            if not isinstance(attack, Mapping):
                continue
            for rider in attack.get("riders") or []:
                if not isinstance(rider, Mapping):
                    continue
                code = str(rider.get("condition") or "")
                if code and code not in conditions:
                    return f"{template_id}/{attack.get('id')} -> {code}"
        for action in template.get("actions") or []:
            if not isinstance(action, Mapping):
                continue
            condition = action.get("condition")
            if not isinstance(condition, Mapping):
                continue
            code = str(condition.get("condition") or "")
            if code and code not in conditions:
                return f"{template_id}/{action.get('id')} -> {code}"
    return ""

"""Stat block derivation helpers split out of ``combat/resolution.py``.

A stat block prints only the numbers that differ from the bare ability
modifier; these two pure functions fill the rest in.  The main resolution
module re-exports them so existing callers and ``_start_combat_event`` keep
their import path, and the module stays under the size ratchet.
"""

from __future__ import annotations

from typing import Any

from ..character.primitives import derived_save, derived_skill


def _proficiency_bonus_for_cr(cr: str) -> int:
    """The PB a stat block of this CR carries (SRD table, CR 0-30)."""

    text = str(cr or "0")
    if "/" in text:
        numerator, denominator = text.split("/")[:2]
        value = float(int(numerator) / int(denominator))
    else:
        value = float(text or 0)
    for ceiling, bonus in ((4, 2), (8, 3), (12, 4), (16, 5), (20, 6), (24, 7), (28, 8)):
        if value <= ceiling:
            return bonus
    return 9


def _statblock_derived_checks(
    raw: dict[str, Any], skill_abilities: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Effective saves and skills for a stat block.

    A stat block prints only the numbers that differ from the bare ability
    modifier.  Everything it does not print is still derivable, and the engine
    derives it: a monster's saving throw is computed like a player's, not read
    from whatever happened to be written down.

    Declared values win, but the derived ones stay beside them so an audit can
    tell a stat block typo from a rules difference.
    """

    abilities = {
        str(key): int(value) for key, value in (raw.get("abilities") or {}).items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }
    declared_bonus = raw.get("proficiency_bonus")
    bonus = int(
        declared_bonus
        if isinstance(declared_bonus, int) and not isinstance(declared_bonus, bool)
        else _proficiency_bonus_for_cr(str(raw.get("cr") or ""))
    )
    declared_saves = {
        str(key): int(value) for key, value in (raw.get("saving_throws") or {}).items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }
    derived_saves = {
        ability: derived_save(score, proficiency_bonus=bonus, proficient=False)
        for ability, score in abilities.items()
    }
    saves = {**derived_saves, **declared_saves}
    declared_skills = {
        str(key): int(value) for key, value in (raw.get("skills") or {}).items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }
    # 决策 D-1：默认按六维算，面板印出的值优先覆盖。stat block 只印熟练项，
    # 所以派生侧**永不加 PB**——没印就是没熟练，加了会让所有怪物技能凭空变高。
    skills: dict[str, int] = {}
    for skill_id, ability in (skill_abilities or {}).items():
        if skill_id in declared_skills:
            skills[skill_id] = declared_skills[skill_id]
            continue
        score = abilities.get(ability)
        if score is not None:
            skills[skill_id] = derived_skill(
                score, proficiency_bonus=bonus, proficient=False,
            )
    # 未登记在技能目录里的声明值也要保留（目录可能落后于内容）。
    for skill_id, value in declared_skills.items():
        skills.setdefault(skill_id, value)
    peak = int(raw.get("passive_perception") or 0)
    if not peak:
        # 与 skill_values.perception 自洽：10 + 生效技能值，而不是只看声明值。
        peak = 10 + int(skills.get("perception", 0) or 0)
    return {
        "saving_throws": saves,
        "saving_throws_declared": declared_saves,
        "saving_throws_derived": derived_saves,
        "skills": skills,
        "skills_declared": declared_skills,
        "passive_perception": peak,
    }

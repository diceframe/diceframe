"""Turn spell prose into *proposals*, never into facts.

`S0SP_ACCELERATION_TASK_SPEC` §5 定下的形状：这份工具只读散文、只写
``spell_effect_proposals.json``，**从不碰** ``srd_combat_core.json``。一条法术
从"散文里读到 8d6 Fire damage"到"``spell_effects`` 里多了一行"之间，永远隔着
一次人的判断——因为散文到机制是判断题，不是换算。猜错比缺着更贵：缺着只是
``reference``，猜错会让同一条法术在两个会话里给出不同结算。

## 它解析什么，为什么只有这些

只解析**能用一句话钉死**的字段，每一条都能在原文里指出是哪几个字：

| 字段 | 原文形状 |
|---|---|
| ``damage`` / ``damage_type`` | ``8d6 Fire damage`` |
| ``healing`` | ``regains a number of Hit Points equal to 2d8`` |
| ``save`` | ``Dexterity saving throw`` |
| ``half_on_success`` | ``half as much damage on a successful one`` |
| ``upcast_damage`` / ``upcast_healing`` | ``increases by 1d6 for each spell slot level above`` |
| ``condition`` | ``has the Charmed condition`` |
| ``target_count`` | ``up to six creatures`` |
| ``add_spell_ability`` | ``plus your spellcasting ability modifier`` |

射程、环阶、持续时间、专注**不在这里解析**：它们在 ``srd_spells.json`` 里已经是
结构化字段，从散文再猜一遍只会多一份可能说错的来源。

判定"怎么定结果"（ACC-5 的那四格 ``Resolution``）是可以从散文直接读出来的：
有豁免 → ``save``、有 "spell attack" → ``attack``、有伤害/治疗/条件但没有前两者
→ ``automatic``。这也**不是**在猜 ``mode``——``resolution`` 是"怎么定结果"，
``mode`` 是"哪个载荷族"；同是 ``save`` 的两个 mode（``saving_throw`` 与 ``area``）
差别在伤害写在哪一级，那是人审要决定的事。

``modes`` 一栏是**机械推导**：在同一个 ``resolution`` 下，键集能装下这些字段的
mode 有哪些。人审时从这一列里挑一个，而不是从 15 个里凭记忆挑。一个都装不下
（``unexpressible``）说明散文的机制当前形状表还表达不了——那是发现，不是错误。

## 它不做什么

- 不写 ``srd_combat_core.json``；
- 不猜缺失的字段（解析不出就不出现，不写默认值）；
- 不判断"这条该不该做"（那是账本的事）；
- 不覆盖正则没读到的机制。散文里多了一句"also blinded"，只要没有
  ``<类型> condition`` 的字样，这里就看不见——所以 ``--check`` 只能证明
  "已解析的字段没漂移"，不能证明"机制全在"。这句话也写在 ``--help`` 里。

## 用法

::

    python scripts/propose_spell_effects.py              # 摘要
    python scripts/propose_spell_effects.py --spell fireball
    python scripts/propose_spell_effects.py --write      # 写提案文件（人审对象）
    python scripts/propose_spell_effects.py --check      # 与仓库里的提案比，漂移即失败
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.rulesets.dnd2024.combat.catalog import DAMAGE_TYPES  # noqa: E402
from src.rulesets.dnd2024.combat.primitives import CONDITION_CODES  # noqa: E402
from src.rulesets.dnd2024.combat.spell_shapes import (  # noqa: E402
    SPELL_MODE_SHAPES,
    Window,
)

CATALOG_DIR = ROOT / "templates/rulesets/dnd2024_srd/content/spell_catalogs"
SPELL_CATALOG = CATALOG_DIR / "srd_spells.json"
DESCRIPTIONS = CATALOG_DIR / "srd_spell_descriptions.json"
COMBAT_CATALOG = (
    ROOT / "templates/rulesets/dnd2024_srd/content/combat_catalogs/srd_combat_core.json"
)
PROPOSALS = CATALOG_DIR / "spell_effect_proposals.json"

#: 提案里字段的固定顺序。文件是人审对象，顺序稳定比排序算法更省心。
FIELD_ORDER = (
    "damage",
    "damage_type",
    "healing",
    "save",
    "half_on_success",
    "upcast_damage",
    "upcast_healing",
    "condition",
    "target_count",
    "add_spell_ability",
)

_DICE = r"\d+d\d+(?:\s*\+\s*\d+)?"
_ABILITY_WORDS = {
    "strength": "str",
    "dexterity": "dex",
    "constitution": "con",
    "intelligence": "int",
    "wisdom": "wis",
    "charisma": "cha",
}
_COUNT_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}

_DAMAGE = re.compile(rf"(?P<dice>{_DICE})\s+(?P<kind>[A-Za-z]+)\s+damage")
_HEALING = re.compile(
    rf"regains?\s+(?:a number of Hit Points equal to\s+)?(?P<dice>{_DICE})",
    re.IGNORECASE,
)
_SAVE = re.compile(
    r"\b(?P<ability>" + "|".join(_ABILITY_WORDS) + r")\s+saving throw",
    re.IGNORECASE,
)
#: SRD 印了两种半伤措辞：`half as much damage on a successful one`（fireball）
#: 与 `On a successful save, … takes half as much damage`（sunbeam/moonbeam/harm）。
#: 只认第一种时后者全漏；`simulacrum` 的 "Hit Point maximum is half as much" 不带
#: damage，两种都不匹配。
_HALF_ON_SUCCESS = re.compile(
    r"half as much damage on a successful"
    r"|on a successful \w+, [^.]{0,40}?half as much damage",
    re.IGNORECASE,
)
#: 棱镜射线(prismatic_spray)/棱镜墙(prismatic_wall) 把半伤写成
#: `Failed Save: 12d6 Acid damage. Successful Save: Half as much damage.`（表格里
#: 每色一行，用冒号），这是半伤的真实措辞。`Successful Save: Half as much`
#: 只在这两张彩表出现。
_HALF_ON_SUCCESS_TABLE = re.compile(
    r"Successful Save:\s*Half as much damage", re.IGNORECASE,
)
_UPCAST_DAMAGE = re.compile(
    rf"damage increases by (?P<dice>{_DICE}) for each (?:spell )?slot level above",
    re.IGNORECASE,
)
_UPCAST_HEALING = re.compile(
    rf"healing increases by (?P<dice>{_DICE}) for each (?:spell )?slot level above",
    re.IGNORECASE,
)
_CONDITION = re.compile(
    r"\b(?P<code>" + "|".join(sorted(CONDITION_CODES)) + r")\s+condition\b",
    re.IGNORECASE,
)
#: 目标数只认"施法时明说能选几个"的措辞：`up to N (X )?creatures`、`Choose up to
#: N … creatures`、`N creatures of your choice`。"同时打几个"的措辞只能是这些；
#: 单独一个 `one creature` 是动词宾语（`turn one creature`、`attack against
#: one creature`），不能提案。
_TARGET_NOUN = r"(?:[A-Za-z-]+ ){0,3}creatures?\b"
_TARGET_COUNT = re.compile(
    r"\bup to (?P<count1>" + "|".join(_COUNT_WORDS) + r"|\d+)\s+" + _TARGET_NOUN
    + r"|\bchoose up to (?P<count2>" + "|".join(_COUNT_WORDS) + r"|\d+)\s+" + _TARGET_NOUN
    + r"|\b(?P<count3>" + "|".join(_COUNT_WORDS) + r"|\d+)\s+creatures?\s+of your choice\b",
    re.IGNORECASE,
)
#: 数量后面若是这些词，数的是"你之前已经做出来的东西"，不是这条法术现在
#: 生效的目标：`reasserts your control over up to four creatures you have
#: animated`（animate_dead）。
_TARGET_COUNT_AFTER = re.compile(
    r"\s+(?:you have animated|you conjure|you summon)",
    re.IGNORECASE,
)
_ABILITY_MODIFIER = re.compile(
    r"plus your spellcasting ability modifier", re.IGNORECASE,
)
#: 召唤/造物类：正文里嵌着被唤出生物的机制或 stat block（find_steed 的整张
#: Otherworldly Steed 表、conjure_animals 的 pack、animate_dead 的 "see Monsters"）。
#: 读它们等于把怪物的机制写成这条法术的机制，所以整条不提案。
_SUMMON_STAT_BLOCK = re.compile(
    r"uses the [^.]{0,60}stat block"
    r"|see \"Monsters[^\"]*\" for (?:its|the) stat block"
    r"|game statistics of the original creature"
    r"|^You conjure\b",
    re.IGNORECASE,
)
#: 表格式后果：`teleport` 的 "Mishap. ... Each teleporting creature ... takes
#: 3d10 Force damage" 是随机表的某个分支，不是这条法术对目标做什么。
_TABLE_FALLOUT = re.compile(r"\bMishap\b|\bpercentile\b", re.IGNORECASE)


def _read_json(path: Path) -> Any:
    if not path.is_file():
        raise SystemExit(f"missing content file: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"{path} is not valid JSON: {exc}") from exc


def _spell_levels() -> dict[str, int]:
    data = _read_json(SPELL_CATALOG)
    levels: dict[str, int] = {}
    for entry in data.get("spells") or []:
        spell_id = str(entry.get("id") or "")
        if spell_id:
            levels[spell_id] = int(entry.get("level") or 0)
    if not levels:
        raise SystemExit(f"{SPELL_CATALOG} declares no spells")
    return levels


def _descriptions() -> dict[str, str]:
    data = _read_json(DESCRIPTIONS)
    spells = data.get("spells")
    if not isinstance(spells, dict):
        raise SystemExit(f"{DESCRIPTIONS} has no spells map")
    texts: dict[str, str] = {}
    for spell_id, entry in spells.items():
        if not isinstance(entry, dict):
            continue
        parts: list[str] = []
        paragraphs = entry.get("desc")
        if isinstance(paragraphs, list):
            parts.extend(str(part) for part in paragraphs)
        else:
            parts.append(str(paragraphs or ""))
        # 升环说明有时独立成 `higher_level`（fireball），有时混在 `desc` 末尾
        # （cure_wounds）。两处都读，否则 `upcast_*` 会是一条永远解析不到的规则。
        higher = entry.get("higher_level")
        if isinstance(higher, list):
            parts.extend(str(part) for part in higher)
        elif higher:
            parts.append(str(higher))
        text = " ".join(parts)
        # 段落之间原本有换行，压成单空格：正则跨句匹配时不必处理缩进。
        texts[str(spell_id)] = re.sub(r"\s+", " ", text).strip()
    return texts


def _settled_effects() -> set[str]:
    data = _read_json(COMBAT_CATALOG)
    return set(data.get("spell_effects") or {})


def _condition_from_save(
    text: str, save: re.Match[str] | None,
) -> str | None:
    """The condition a failed save *directly* causes, or nothing.

    A spell's prose lists conditions it does not grant. `command` is the
    example that forced this rule: its four options include "Grovel. The target
    ... has the Prone condition", which is one branch of a menu, not the spell's
    effect. Reading the first ``<X> condition`` in the whole text proposes
    ``condition: prone`` for a spell that grants no condition at all.

    So the window is the sentence that follows the saving throw: a condition is
    only proposed when it is what the failed save does. Everything else — a
    menu, a second-stage condition, a condition on the caster — is left out.
    Missing one is cheap; inventing one is not.
    """

    if save is None:
        return None
    tail = text[save.end():]
    stop = tail.find(". ")
    sentence = tail if stop < 0 else tail[:stop]
    match = _CONDITION.search(sentence)
    return match.group("code").lower() if match is not None else None


def _first(pattern: re.Pattern[str], text: str) -> re.Match[str] | None:
    return pattern.search(text)


#: 攻击型法术的正文里常另带一个豁免从句（`ice_knife` 飞刀命中后碎片爆开才
#: 要豁免、`ray_of_frost` 类法术偶尔写落点附带效果）：`spell attack` 才是定
#: 结果的那一次，`_SAVE` 不能把它改判成豁免法术。
_SPELL_ATTACK = re.compile(r"\bspell attack\b", re.IGNORECASE)


def _spell_attacks_first(text: str) -> bool:
    return _SPELL_ATTACK.search(text) is not None


def _target_count(text: str) -> int | None:
    for match in _TARGET_COUNT.finditer(text):
        if _TARGET_COUNT_AFTER.match(text, match.end()) is not None:
            # "creatures you have animated" is a clause about the caster's
            # existing selection, not a target.
            continue
        word = next(
            (match.group(name) for name in ("count1", "count2", "count3")
             if match.group(name) is not None),
            None,
        )
        if word is None:
            continue
        word = word.lower()
        return _COUNT_WORDS.get(word) or int(word)
    return None


def _damage_from_prose(text: str) -> tuple[str, str] | None:
    """The first damage the *target* takes, not the damage the caster risks.

    "you take 4d6 Force damage" is a clause about arriving in an occupied
    space (`dimension_door`), a mishap table lookup (`teleport`), or the stress
    of casting (`wish`). Reading it as the spell's damage proposes that
    Dimension Door deals 4d6 to its target — a wrong number is worse than a
    missing one, because a wrong one ships.

    So a damage clause whose sentence is about the caster is skipped, and the
    next candidate is tried. A spell that only ever says "you take" proposes no
    damage at all, which is the correct answer for all of those.
    """

    if _HALF_ON_SUCCESS_TABLE.search(text) is not None:
        # 一张彩表列出多种伤害类型（prismatic_spray / prismatic_wall）：
        # 第一条命中只是表格第一行，不能当成整条法术唯一的 damage_type。
        return "", ""

    for match in _DAMAGE.finditer(text):
        kind = match.group("kind").lower()
        if kind not in DAMAGE_TYPES:
            continue
        start = text.rfind(". ", 0, match.start())
        sentence = text[start + 2 if start >= 0 else 0:match.start()]
        if re.search(r"\byou\b|\byour\b", sentence, re.IGNORECASE) is not None:
            continue
        if _PAIRED_DAMAGE.search(text, match.end()) is not None:
            # 同一句紧接着第二种伤害（ice_storm "2d10 Bludgeoning damage and
            # 4d6 Cold damage"、meteor_swarm "20d6 Fire damage and 20d6
            # Bludgeoning damage"）：一条 `damage` 装不下两条，宁缺勿错。
            # 返回空串而不是 None：不偷偷取第二种伤害当唯一结果（会改错数值）。
            return "", ""
        return match.group("dice").strip(), kind
    return None


#: 一句里并排两种伤害：`ice_storm` 的 "2d10 Bludgeoning damage and 4d6 Cold
#: damage"、`meteor_swarm` 的 "20d6 Fire damage and 20d6 Bludgeoning damage"。
#: 一条 `damage` 字段装不下两条，提案宁缺勿错（`or` 是分支/自选，不是同时吃）。
_PAIRED_DAMAGE = re.compile(
    r"\s+and\s+\d+d\d+ [A-Za-z]+ damage", re.IGNORECASE,
)


def propose(text: str, level: int) -> dict[str, Any] | None:
    """One spell's proposal, or ``None`` when the prose yields no field at all."""

    if _SUMMON_STAT_BLOCK.search(text) is not None:
        # 召唤法术的散文里内嵌了被召唤生物的 stat block（`find_steed` 连着
        # 整张 Otherworldly Steed 表印在 desc 里）。统计 block 的动作有豁免、
        # 有 1d8、有 "one creature"，读它们等于把怪物的机制写成法术的机制。
        # 召唤类本来就在「不要排进任何一片」，不提案是正确结果。
        return None

    fields: dict[str, Any] = {}

    damage = None if _TABLE_FALLOUT.search(text) is not None else _damage_from_prose(text)
    if damage is not None and damage[0]:
        fields["damage"], fields["damage_type"] = damage

    healing = _first(_HEALING, text)
    if healing is not None:
        fields["healing"] = healing.group("dice").strip()

    save = _first(_SAVE, text)
    if save is not None and not _spell_attacks_first(text):
        fields["save"] = _ABILITY_WORDS[save.group("ability").lower()]

    if (
        _first(_HALF_ON_SUCCESS, text) is not None
        or _first(_HALF_ON_SUCCESS_TABLE, text) is not None
    ):
        fields["half_on_success"] = True

    upcast_damage = _first(_UPCAST_DAMAGE, text)
    if upcast_damage is not None:
        fields["upcast_damage"] = upcast_damage.group("dice").strip()

    upcast_healing = _first(_UPCAST_HEALING, text)
    if upcast_healing is not None:
        fields["upcast_healing"] = upcast_healing.group("dice").strip()

    condition = _condition_from_save(text, save)
    if condition is not None:
        fields["condition"] = condition

    target = _target_count(text)
    if target is not None:
        fields["target_count"] = target

    if "healing" in fields and _first(_ABILITY_MODIFIER, text) is not None:
        fields["add_spell_ability"] = True

    if not fields:
        return None

    ordered = {key: fields[key] for key in FIELD_ORDER if key in fields}
    resolution = _resolution(text, ordered)
    if resolution == "attack" and "target_count" in ordered:
        # 攻击型法术的 "one creature within 5 feet" 是攻击的落点（`spiritual_
        # weapon` 的 "make one melee spell attack against one creature"），不是
        # "同时打几个"；豁免型法术上的同形措辞才是目标数。
        ordered.pop("target_count", None)
        if not ordered:
            # 只剩一个攻击落点、没有任何可提字段：整条不提案。
            return None
    return {
        "level": int(level),
        "resolution": resolution,
        "fields": ordered,
        "modes": _modes(resolution, ordered),
    }


def _resolution(text: str, fields: dict[str, Any]) -> str:
    """How the spell decides its own outcome — read off the prose, not guessed.

    ``save`` / ``attack`` / ``automatic`` are the three the prose can prove.
    A spell whose only sentence is "a creature you touch regains ..." is
    ``automatic`` in the same sense ACC-5 uses the word: nothing is rolled to
    decide whether it happens.
    """

    if "save" in fields:
        return "save"
    if _spell_attacks_first(text):
        return "attack"
    return "automatic"


def _modes(resolution: str, fields: dict[str, Any]) -> list[str]:
    """Modes that could carry exactly these keys, mechanically derived.

    Only direct-cast shapes are candidates: ``on_hit`` / ``on_being_hit`` /
    ``after_damage`` windows are decided by the structured ``casting_time``
    and the trigger design, not by prose fields.  Listing them here would add
    ``damage_reaction`` to every saving-throw damage spell.
    """

    if not fields:
        return []
    keys = set(fields)
    return sorted(
        mode
        for mode, shape in SPELL_MODE_SHAPES.items()
        if shape.resolution.value == resolution
        and shape.window is Window.CAST
        and keys <= shape.keys
    )


def build_proposals() -> dict[str, dict[str, Any]]:
    levels = _spell_levels()
    texts = _descriptions()
    done = _settled_effects()

    proposals: dict[str, dict[str, Any]] = {}
    for spell_id in sorted(levels):
        if spell_id in done:
            # 已经落地的条目由 ACC-5 的形状表守，提案不该替它说话。
            continue
        text = texts.get(spell_id)
        if not text:
            continue
        proposal = propose(text, levels[spell_id])
        if proposal is not None:
            proposals[spell_id] = proposal
    return proposals


def _payload(proposals: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "kind": "spell_effect_proposals",
        "id": "srd_spell_effect_proposals",
        "source_ref": "srd-5.2.1",
        "automation_level": "reference",
        "proposals": proposals,
    }


def _stored_proposals() -> dict[str, dict[str, Any]]:
    if not PROPOSALS.is_file():
        raise SystemExit(
            f"no proposal file at {PROPOSALS}; run "
            "`python scripts/propose_spell_effects.py --write` once and commit it",
        )
    data = _read_json(PROPOSALS)
    stored = data.get("proposals")
    if not isinstance(stored, dict):
        raise SystemExit(f"{PROPOSALS} has no proposals map")
    return stored


def _diff(
    current: dict[str, dict[str, Any]], stored: dict[str, dict[str, Any]],
) -> list[str]:
    """Every way the committed proposals disagree with what the prose says now."""

    problems: list[str] = []
    for spell_id in sorted(set(current) | set(stored)):
        now = current.get(spell_id)
        was = stored.get(spell_id)
        if was is None:
            problems.append(f"+ {spell_id}: 现在是提案，仓库里没有")
            continue
        if now is None:
            problems.append(f"- {spell_id}: 仓库里有，散文不再解析出任何字段")
            continue
        if now == was:
            continue
        changed = sorted(
            key
            for key in set(now.get("fields") or {}) | set((was.get("fields") or {}))
            if (now.get("fields") or {}).get(key) != (was.get("fields") or {}).get(key)
        )
        if changed:
            problems.append(
                f"~ {spell_id}: " + ", ".join(
                    f"{key} {((was.get('fields') or {}).get(key))!r} → "
                    f"{((now.get('fields') or {}).get(key))!r}"
                    for key in changed
                ),
            )
        else:
            problems.append(
                f"~ {spell_id}: resolution/modes 变了 "
                f"({was.get('resolution')} {was.get('modes')} → "
                f"{now.get('resolution')} {now.get('modes')})",
            )
    return problems


def _summary(proposals: dict[str, dict[str, Any]]) -> str:
    by_resolution: dict[str, int] = {}
    unexpressible: list[str] = []
    for spell_id, proposal in proposals.items():
        resolution = str(proposal.get("resolution") or "?")
        by_resolution[resolution] = by_resolution.get(resolution, 0) + 1
        if not proposal.get("modes"):
            unexpressible.append(spell_id)

    lines = [
        f"提案 {len(proposals)} 条（已落地的法术不在这里）",
        "  按分辨率：" + "，".join(
            f"{resolution} {count}"
            for resolution, count in sorted(by_resolution.items())
        ),
    ]
    if unexpressible:
        lines.append(
            f"  形状表装不下 {len(unexpressible)} 条（散文的机制当前没有 mode 能承载）："
        )
        lines.append("    " + ", ".join(unexpressible))
    return "\n".join(lines)


def _explain(spell_id: str) -> int:
    levels = _spell_levels()
    if spell_id not in levels:
        raise SystemExit(f"unknown spell: {spell_id}")
    texts = _descriptions()
    text = texts.get(spell_id) or ""
    proposal = propose(text, levels[spell_id])
    print(f"== {spell_id}（{levels[spell_id]} 环）")
    print(f"   原文：{text}")
    if proposal is None:
        print("   提案：无（散文里没有可解析的字段）")
        return 0
    print(f"   分辨率：{proposal['resolution']}")
    print("   字段：")
    for key, value in proposal["fields"].items():
        print(f"     {key:<20} {json.dumps(value, ensure_ascii=False)}")
    print(f"   可承载的 mode：{proposal['modes'] or '（没有）'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write", action="store_true", help=f"写 {PROPOSALS.name}",
    )
    parser.add_argument(
        "--check", action="store_true",
        help="与仓库里的提案文件比对，任何差异都算漂移",
    )
    parser.add_argument("--spell", metavar="ID", help="打印单条提案与原文")
    parser.add_argument("--json", action="store_true", help="机器可读输出")
    args = parser.parse_args(argv)

    if args.spell:
        return _explain(args.spell)

    proposals = build_proposals()

    if args.check:
        problems = _diff(proposals, _stored_proposals())
        if problems:
            print(
                "spell effect proposals are stale: 散文与仓库里的提案不一致",
                file=sys.stderr,
            )
            for problem in problems:
                print(f"  {problem}", file=sys.stderr)
            print(
                "确认改动是散文带来的机制变化之后，"
                "`--write` 重生成并人审 diff",
                file=sys.stderr,
            )
            return 1
        print(f"spell effect proposals are current: {len(proposals)} 条")
        return 0

    if args.write:
        PROPOSALS.write_text(
            json.dumps(_payload(proposals), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"wrote {PROPOSALS.relative_to(ROOT)}: {len(proposals)} 条")
        return 0

    if args.json:
        print(json.dumps(_payload(proposals), ensure_ascii=False, indent=2))
        return 0

    print(_summary(proposals))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

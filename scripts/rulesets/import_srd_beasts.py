"""Generate ``srd_monsters.json`` (CR 0-1, every creature type) from open5e v2.

S0-MM2 needs stat blocks as *content*, not as fixtures: Wild Shape's known forms,
Polymorph's target forms and an encounter builder all read the same entries, and
the catalog must be reproducible from a named source rather than typed from
memory.  The slice ships CR 0-1 across **all** creature types, not only beasts.

Source: ``https://api.open5e.com/v2/creatures/?document__key=srd-2024`` filtered
to ``cr__lte=1`` before the client-side filter (the server-side one is ignored).  The feed publishes the same numbers the PDF
prints (ability scores, saving throws, skills, senses, hit dice, attacks), so the
only transformation here is *shape*: long ability names to short keys, prose
attack lines to the structured form the combat contract already accepts.

What it maps, and what it deliberately leaves out:

* attacks: one or two damage instances plus the four rider kinds (S0-MM3a), and
  the Recharge / per-day limit carried by the attack-producing action (GAP-104);
* actions: Multiattack (``repeat`` / ``combo`` / ``pool`` / ``choice``),
  save-based actions with their ``recharge`` / ``per_day`` limits, and the
  primary ``Spellcasting`` action (MC-S0);
* traits: closed ids (S0-MM3d, S0-MM10C);
* not mapped: replacement attacks, "any combination", named bonus-action
  spellcasting, movement-precondition riders, tiered failures, disease
  paragraphs, attach/swallow — each needs a primitive the engine does not have
  yet, and each is registered as a gap instead of being approximated;
* page numbers — the feed carries no page index, so ``source_ref`` names the
  creature key instead of a page.  Recorded as a deviation in the report.

Run:

    python scripts/rulesets/import_srd_beasts.py
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

BASE = "https://api.open5e.com/v2/creatures/"
#: 收进来的最高 CR（S0-MM4；MC-S0 提到 5；S0-MM14 C2 提到 30，全量入账）。
DEFAULT_CR_MAX = 30.0
CR_MAX = DEFAULT_CR_MAX
#: 已经交付过的那一档：这一档的条目即使有缺口也留在 ``entries`` 里
#: （删既有内容是独立决定），缺口记进 ``incomplete``。
DELIVERED_CR = 1.0
QUERY = "?document__key=srd-2024&limit=100"
OUTPUT = Path(
    "templates/rulesets/dnd2024_srd/content/monster_catalogs/srd_monsters.json"
)
SPELLS_PATH = (
    Path(__file__).resolve().parents[2]
    / "templates/rulesets/dnd2024_srd/content/spell_catalogs/srd_spells.json"
)
# validate_save_action lives in src/; make the repo root importable when this
# script is executed directly (python scripts/rulesets/import_srd_beasts.py).
_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.append(_REPO_ROOT)

ABILITIES = {
    "strength": "str", "dexterity": "dex", "constitution": "con",
    "intelligence": "int", "wisdom": "wis", "charisma": "cha",
}
CR_LABELS = {0: "0", 0.125: "1/8", 0.25: "1/4", 0.5: "1/2", 1: "1"}
SENSE_RANGES = {
    "darkvision_range": "darkvision",
    "blindsight_range": "blindsight",
    "tremorsense_range": "tremorsense",
    "truesight_range": "truesight",
}


def ability_modifier(score: int) -> int:
    return (int(score) - 10) // 2


def cr_label(value: float) -> str:
    return CR_LABELS.get(float(value), str(int(value)))


def fetch_all(opener: urllib.request.OpenerDirector) -> list[dict]:
    records: list[dict] = []
    url: str | None = BASE + QUERY
    while url:
        with opener.open(url, timeout=60) as response:
            payload = json.loads(response.read().decode())
        records.extend(payload["results"])
        url = payload.get("next")
    # API 的 ``cr__lte`` 没有生效（实测返回 CR 0–8），所以过滤放在本地，
    # 与 equipment 导入踩到的"查询参数不生效"是同一类问题。
    # 收的是 **CR 上限以内的全部生物**，不只是 Beast：目录按类型可筛，不必靠
    # 上限是 ``CR_MAX``（S0-MM4 引入；S0-MM14 C2 提到 30，全 CR 入账）。
    return [
        record for record in records
        if float(record.get("challenge_rating") or 0) <= CR_MAX
    ]


_DESC_ATTACK_RE = re.compile(
    r"(?P<kind>Melee or Ranged|Melee|Ranged) Attack Roll:\s*\+(?P<bonus>\d+)"
    r"(?:\s*\([^)]*\))?(?:\s+to hit)?,\s*"
    r"(?:reach\s*(?P<reach>\d+)|range\s*(?P<range>\d+)(?:/(?P<long>\d+))?)"
    r"\s*(?:ft\.|feet)",
    re.IGNORECASE,
)
# 骰式优先于固定值：prose 写成 "4 (1d4 + 2) Slashing"，前面的 4 是平均值，
# 先匹固定值会把每一击都读成常数。
#: 规则的 15 个标准条件码（与 ``combat/primitives.CONDITION_CODES`` 同集）。
CONDITION_CODES_PATTERN = frozenset({
    "blinded", "charmed", "deafened", "exhaustion", "frightened", "grappled",
    "incapacitated", "invisible", "paralyzed", "petrified", "poisoned", "prone",
    "restrained", "stunned", "unconscious",
})
#: 三条 rider 正则共用一个条件名清单。手写清单一定会漏——上一版漏了
#: ``Stunned``，Otyugh 的 Tentacle Slam 因此永远解析不出来。
_CONDITION_ALT = "|".join(sorted(code.capitalize() for code in CONDITION_CODES_PATTERN))

_DESC_DICE_RE = re.compile(r"(?P<count>\d+)d(?P<sides>\d+)(?:\s*\+\s*(?P<bonus>\d+))?")
_DESC_FLAT_RE = re.compile(r"(?<![\d(])(?P<flat>\d+)\s+(?:[A-Z][a-z]+)\s+damage")
# S0-MM3a："5 (1d6 + 2) Piercing damage plus 5 (2d4) Poison damage" 是两段
# 伤害，不是一段。第二段只在明确写了 "plus" 时才存在。
# "reach 10 ft. or range 20/60 ft."：投掷武器的近战触及与射程同时印着，
# 主正则只会吃掉靠前的那一个，第二个要单独找。
_DESC_ALT_RANGE_RE = re.compile(
    r"\bor range\s*(?P<range>\d+)(?:/(?P<long>\d+))?\s*(?:ft\.|feet)",
    re.IGNORECASE,
)
_DESC_SECOND_PART_RE = re.compile(
    r"plus\s+\d+\s*\((?P<count>\d+)d(?P<sides>\d+)(?:\s*\+\s*(?P<bonus>\d+))?\)\s*"
    r"(?P<type>Bludgeoning|Piercing|Slashing|Fire|Cold|Acid|Poison|Necrotic|"
    r"Radiant|Lightning|Thunder|Psychic|Force)\s+damage",
    re.IGNORECASE,
)
#: S0-MM26：条件替代伤害——"9 (2d6 + 2) Bludgeoning damage, or 11 (2d8 + 2)
#: Bludgeoning damage if the seahorse moved 20+ feet straight toward the target
#: immediately before the hit." 前提成立时用后面那组骰替换主伤害（不是加骰）。
#: 只认「moved N+ feet straight toward」这个前提；Bloodied / Advantage 的
#: ``or … if`` 是别的谓词，不匹配也不半解析。
_MOVED_REPLACE_DAMAGE_RE = re.compile(
    r",?\s*(?:\u2014|-)?\s*or\s+\d+\s*\((?P<count>\d+)d(?P<sides>\d+)"
    r"(?:\s*\+\s*(?P<bonus>\d+))?\)\s*(?P<type>[A-Z][a-z]+)\s+damage\s+"
    r"if the \w+ moved (?P<moved_feet>\d+)\+ feet straight toward the target\s+"
    r"immediately before the hit\.",
)
# 附带效果的三种可解析句式。不做"读完整段散文"的自然语言解析：只认这三条
# 明确的形状，其余一律不猜（未解析的部分在执行报告里按数量登记）。
#: 体型门。中间允许一段移动前提（"and the elk moved 20+ feet straight toward it
#: immediately before the hit"）与一次额外伤害（"takes an extra 3 (1d6) ...
#: damage and"）。S0-MM25（GAP-28）：移动前提不再跨过就扔——捕获其中的 N，
#: 落成本句每个 rider 的 ``requires_move``（"这次有没有生效"由运行期事实
#: economy.move_run 判定）。S0-MM26：冠词可省（Triceratops 印的是 "If the
#: target is Huge or smaller"），额外伤害也捕获并落成 ``extra_damage`` rider
#: （与 prone 同门：体型门 + 移动门）。
_RIDER_SIZE_GATE_RE = re.compile(
    r"If (?:the target is|target is) (?:an? )?(?P<size>Tiny|Small|Medium|Large|Huge) or smaller(?: creature)?"
    r"(?:(?:\s+and the \w+ moved (?P<moved_feet>\d+)\+ feet straight toward it[^,]*)?,?\s*"
    r"(?:the target takes an extra (?P<extra_value>\d+) \((?P<extra_count>\d+)d(?P<extra_sides>\d+)"
    r"(?:\s*\+\s*(?P<extra_bonus>\d+))?\) (?P<extra_type>[A-Z][a-z]+) damage and\s*)?)?"
    # 带额外伤害的那句省掉主语："...damage and has the Prone condition."
    # GAP-105：另有 "...before the hit, the target has the Prone condition."
    # 这种补回主语的写法（elephant / gorgon / mammoth / warhorse-skeleton）。
    r"(?:it |the target )?has the (?P<condition>" + _CONDITION_ALT + r") condition"
    r"(?: \(escape DC (?P<escape>\d+)\))?",
)
#: S0-MM23：命中后可再做一次的尾随免费攻击（Allosaurus Claws -> Bite）。
_FREE_ATTACK_RE = re.compile(
    r"\band (?:the [a-z' -]+? )?can make (?:one|1) "
    r"(?P<attack>[A-Z][A-Za-z' -]*?) attack against it\b",
)
_RIDER_ON_HIT_RE = re.compile(
    # 主语可有可无："..., and the target has the Prone condition."（多数）
    # 与 "...elemental and has the Prone condition."（Air Elemental 的 Whirlwind）
    # 是同一件事，后者只是省了主语。
    r",?\s*and (?:the target )?has the (?P<condition>" + _CONDITION_ALT + r") condition"
    # S0-MM10B：挣脱难度写在括号里（Constrictor 的 "Grappled condition (escape DC 12)"）。
    # 少了这一段，整条 rider 匹配失败，条件行就静默变空。
    r"(?: \(escape DC (?P<escape>\d+)\))?"
    # 期限只认"到它的/它的行动者的下个回合"这一段；分句到此为止。
    # Otyugh 的 Bite 是 "Poisoned condition. Whenever the Poisoned target
    # finishes a Long Rest, …"：不截断的话 `(?P<when>…)` 一路扫到后面那句
    # 独立豁免，把疾病段当成"Poisoned 的真正期限"，于是骑乘项"读成功"，
    # 而那条疾病（每次长休 DC 15，HP 上限 −5）被静默丢掉。
    r"(?: until the (?P<when>start|end) of (?:its|the (?P<owner>[A-Za-z' -]+?)'s)"
    r" next turn)?"
    r"(?=[.;:]|$)",
)
_RIDER_SAVE_RE = re.compile(
    r"(?P<ability>Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma) "
    r"Saving Throw: DC (?P<dc>\d+)[^.]*\.\s*(?:First )?Failure: The target has the "
    r"(?P<condition>" + _CONDITION_ALT + r") condition"
    # S0-MM21：挣脱难度紧跟在条件括号里（Bugbear Stalker 的 Quick Grapple）。
    r"(?: \(escape DC (?P<escape>\d+)\))?"
    r"(?: until the (?P<when>start|end) of (?:its|the (?P<owner>[A-Za-z' -]+?)'s) next turn)?",
)
#: 复合状态：目标的 Grappled 子句以 "The target has the Grappled condition" 起句
#: （前面已有伤害/豁免句，而不是 ", and ..." 连写）。Kraken 的 Tentacle 与
#: 存档动作的 Constrict 都靠它；允许 escape DC 后跟一句"来自几条触手/锁链"的
#: 来源短语，但不把整句吃光。
_RIDER_GRAPPLE_START_RE = re.compile(
    r"(?:^|[.;]\s*)(?:The target|the target)\s+has the Grappled condition"
    r"(?: \(escape DC (?P<escape>\d+)\))?"
    r"(?:\s+from one of [a-z ]+)?"
    r"(?=[.,;:]|\s|$)",
    re.IGNORECASE,
)
#: 挂在擒抱上的条件（复合状态）。只认三种句式，且整条尾巴必须停在句号：
#:   ", and it has the Restrained condition until the grapple ends."
#:   ". While Grappled, the target has the Restrained condition."
#:   ". Until the grapple ends, the target has the Restrained condition."
#: 两个条件（"Blinded and Restrained conditions"）可以一次收取。条件后如果
#: 还有 "and can't be teleported"、"is suffocating" 等未建模从句，整条不收取，
#: 由 ``_claimed_rider_gap`` 记成缺口——不静默丢掉半句原文。
_GRAPPLE_LINK_RE = re.compile(
    r"(?:"
    r"\.\s*(?:While\s+Grappled,\s*(?:the\s+target|it)\s+has|"
    r"Until\s+the\s+grapple\s+ends,\s*(?:the\s+target|it)\s+has)"
    r"|,\s*and\s+(?:it|the\s+target)\s+has"
    r")\s+the\s+(?P<first>" + _CONDITION_ALT + r")"
    r"(?:\s+and\s+(?P<second>" + _CONDITION_ALT + r"))?"
    r"\s+conditions?"
    r"(?:\s+until\s+the\s+grapple\s+ends)?",
    re.IGNORECASE,
)
_GRAPPLE_ANCHOR_RE = re.compile(
    r"\b(?:has|give it) the Grappled condition\b", re.IGNORECASE,
)
#: 复合状态的尾巴是否仍声称了未建模的依附效果（用于让账本诚实，而不是把
#: 已解析出的主 rider 当成"整条都兑现了"）。
_CLAIMS_GRAPPLE_DEPENDENT = re.compile(
    r"\bWhile\s+Grappled\b|\bUntil\s+the\s+grapple\s+ends\b|"
    r"\bcondition\s+until\s+the\s+grapple\s+ends\b",
    re.IGNORECASE,
)
_CLAIMS_STATE_DEPENDENT = re.compile(
    r"\bWhile\s+(?:Blinded|Charmed|Deafened|Frightened|Incapacitated|"
    r"Paralyzed|Petrified|Poisoned|Prone|Restrained|Stunned|Unconscious)\b",
    re.IGNORECASE,
)

#: S0-MM20：怪物失败链与疾病段（GAP-118 / GAP-120）。
#: open5e 的正文在 "First Failure"/"Second Failure" 后可以没有冒号。
_FAILURE_SAVE_HEAD_RE = re.compile(
    r"(?P<ability>Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma) "
    r"Saving Throw: DC (?P<dc>\d+)",
)
_FIRST_FAILURE_COND_RE = re.compile(
    r"First Failure:?\s+The target has the (?P<condition>"
    + _CONDITION_ALT + r") condition",
)
_REPEAT_TURN_END_RE = re.compile(
    r"repeats the save at the end of its next turn if it is still (?P<still>"
    + _CONDITION_ALT + r")",
    re.IGNORECASE,
)
_SECOND_FAILURE_COND_RE = re.compile(
    r"(?:Second Failure|Subsequent Failures):?\s+The target has the (?P<condition>"
    + _CONDITION_ALT + r") condition"
    r"(?:,?\s+instead of the (?P<instead>" + _CONDITION_ALT + r") condition)?"
    r"(?:,?\s+for (?P<duration>\d+\s+(?:hour|minute|day)s?))?",
    re.IGNORECASE,
)
_HP_MAX_CLAUSE_RE = re.compile(
    r"Hit Point maximum decreases by \d+ \((?P<dice>\d+d\d+)\)", re.IGNORECASE,
)
_NO_MAX_HP_RECOVERY_RE = re.compile(
    r"(?:doesn't return to normal when finishing a Long Rest|"
    r"doesn't return to normal until the Poisoned condition ends)",
    re.IGNORECASE,
)
_SAVE_ENDS_POISONED_RE = re.compile(
    r"(?:ending the effect on itself on a success|"
    r"Success: The Poisoned condition ends)",
    re.IGNORECASE,
)
_DAILY_REPEAT_RE = re.compile(
    r"(?:repeats the save every 24 hours that elapse|"
    r"Whenever the Poisoned target finishes a Long Rest)",
    re.IGNORECASE,
)
_LONG_REST_DISEASE_RE = re.compile(
    r"Whenever the (?P<cond>Poisoned) target finishes a Long Rest.*?"
    r"Saving Throw: DC (?P<dc>\d+).*?"
    r"Hit Point maximum decreases by \d+ \((?P<dice>\d+d\d+)\)",
    re.IGNORECASE | re.DOTALL,
)


def _parse_failure_chain_item(desc: str) -> tuple[dict, dict] | None:
    """S0-MM20：First/Second/Subsequent Failure 或疾病段的 v2 条件项。

    返回值是 ``(item, save)``；``item`` 是可直接作存活动作结果行 / 攻击
    rider 的 v2 条件项（调用方决定是否加 `gate`），``save`` 是原文的豁免
    能力与 DC。认不出完整形状返回 ``None``——宁留缺口，不半解析。
    """

    head = _FAILURE_SAVE_HEAD_RE.search(desc)
    if head is None:
        return None
    ability = _ABILITIES[head.group("ability").lower()]
    dc = int(head.group("dc"))
    save = {"ability": ability, "dc": dc}
    first = _FIRST_FAILURE_COND_RE.search(desc)
    second = _SECOND_FAILURE_COND_RE.search(desc)
    if first is not None and second is not None:
        first_code = first.group("condition").lower()
        if str(second.group("instead") or "").lower() != first_code:
            return None
        if _REPEAT_TURN_END_RE.search(desc) is None:
            return None
        written = str(second.group("duration") or "").strip().lower()
        upgraded_duration = written.replace(" ", "_") if written else "until_removed"
        item = {
            "condition": {"code": first_code},
            "lifetime": {"duration": "until_removed"},
            "upkeep": {
                "repeat_save": ability,
                "repeat_fail": [{
                    "condition": {"code": second.group("condition").lower()},
                    "lifetime": {"duration": upgraded_duration},
                }],
            },
        }
        return item, save
    if first is not None and first.group("condition").lower() == "poisoned":
        if _DAILY_REPEAT_RE.search(desc) is not None:
            drain = _HP_MAX_CLAUSE_RE.search(desc)
            if drain is None:
                return None
            affliction: dict = {"save": save, "hp_max_drain": drain.group("dice")}
            if _SAVE_ENDS_POISONED_RE.search(desc) is not None:
                affliction["on_success"] = "remove_condition"
            if _NO_MAX_HP_RECOVERY_RE.search(desc) is not None:
                affliction["blocks_max_hp_recovery"] = True
            return {
                "condition": {
                    "code": "poisoned",
                    "meta": {"affliction": affliction},
                },
                "lifetime": {"duration": "until_removed"},
            }, save
    disease = _LONG_REST_DISEASE_RE.search(desc)
    if disease is not None:
        rest_dc = int(disease.group("dc"))
        affliction = {
            "save": {"ability": ability, "dc": rest_dc},
            "hp_max_drain": disease.group("dice"),
            "on_success": "remove_condition",
        }
        if _NO_MAX_HP_RECOVERY_RE.search(desc) is not None:
            affliction["blocks_max_hp_recovery"] = True
        return {
            "condition": {"code": "poisoned", "meta": {"affliction": affliction}},
            "lifetime": {"duration": "until_removed"},
        }, {"ability": ability, "dc": rest_dc}
    return None


def _affliction_covers_state_clause(riders: list[dict]) -> bool:
    """S0-MM20：疾病 meta 已落地时，`While Poisoned …` 不是未认领从句。"""

    for rider in riders:
        meta = rider.get("meta")
        if isinstance(meta, dict) and isinstance(meta.get("affliction"), dict):
            return True
        condition = rider.get("condition")
        if not isinstance(condition, dict):
            continue
        meta = condition.get("meta")
        if isinstance(meta, dict) and isinstance(meta.get("affliction"), dict):
            return True
    return False


def _condition_item_to_rider(item: dict, save: dict, *, initial_save: bool) -> dict:
    """S0-MM20：把失败链的 v2 条件项压回攻击 rider 方言。

    攻击子树不在 manifest 的 ``delegated_subtrees`` 里，bundle 装载器会拒绝
    ``code`` 键；目录因此沿用旧 rider 形状，由 ``effect_legacy`` 在消费端
    翻回 v2（``repeat_save`` / ``repeat_fail`` / ``meta``）。
    """

    condition = item["condition"]
    rider: dict = {"kind": "condition", "condition": condition["code"]}
    meta = condition.get("meta")
    if isinstance(meta, dict) and meta:
        rider["meta"] = meta
    if initial_save:
        rider["save"] = dict(save)
    lifetime = item.get("lifetime")
    if isinstance(lifetime, dict) and lifetime.get("duration"):
        rider["duration"] = str(lifetime["duration"])
    upkeep = item.get("upkeep")
    if isinstance(upkeep, dict):
        if upkeep.get("repeat_save"):
            rider["repeat_save"] = upkeep["repeat_save"]
        upgraded: list[dict] = []
        for row in upkeep.get("repeat_fail") or []:
            if not isinstance(row, dict) or not isinstance(row.get("condition"), dict):
                continue
            entry: dict = {"condition": row["condition"]["code"]}
            row_lifetime = row.get("lifetime")
            if isinstance(row_lifetime, dict) and row_lifetime.get("duration"):
                entry["duration"] = row_lifetime["duration"]
            upgraded.append(entry)
        if upgraded:
            rider["repeat_fail"] = upgraded
    return rider


def _grapple_link_riders(desc: str) -> list[dict]:
    """The conditions that ride a grapple clause, when the whole sentence is ours."""

    anchor = _GRAPPLE_ANCHOR_RE.search(desc)
    if anchor is None:
        return []
    match = _GRAPPLE_LINK_RE.search(desc, anchor.end())
    if match is None:
        return []
    if desc[match.end():].strip() not in {"", "."}:
        return []
    codes = [
        str(match.group(name)).lower()
        for name in ("first", "second")
        if match.group(name)
    ]
    return [
        {"kind": "condition", "condition": code, "duration": "until_grapple_ends"}
        for code in dict.fromkeys(codes)
    ]


def _with_grapple_links(riders: list[dict], desc: str) -> list[dict]:
    """Append linked conditions after a grapple rider (inheriting its size gate)."""

    grapple = next(
        (rider for rider in riders if str(rider.get("kind") or "") == "grapple"),
        None,
    )
    if grapple is None or "save" in grapple:
        return riders
    linked = _grapple_link_riders(desc)
    if not linked:
        return riders
    size = grapple.get("max_target_size")
    for row in linked:
        if size:
            row["max_target_size"] = size
    return [*riders, *linked]


#: S0-MM17：附着骑乘项的完整句式。Stirge 的四句恰好覆盖引擎支持的每件事；
#: 任何一句缺失、多出未建模从句、或主语对不上，整条都不解析（留下缺口）。
_ATTACH_START_RE = re.compile(
    r"\band the (?P<creature>[A-Za-z][A-Za-z' -]{0,40}?) attaches to the target\.",
    re.IGNORECASE,
)
_ATTACH_TICK_RE = re.compile(
    r"While attached, the (?P<actor>[A-Za-z][A-Za-z' -]{0,40}?) can't make "
    r"(?P<attack>[A-Za-z][A-Za-z' -]{0,40}?) attacks, and the target takes "
    r"\d+ \((?P<dice>\d+d\d+)\) (?P<type>[A-Za-z]+) damage at the start of "
    r"each of the (?P<owner>[A-Za-z][A-Za-z' -]{0,40}?)'s turns\.",
    re.IGNORECASE,
)
_ATTACH_SELF_DETACH_RE = re.compile(
    r"The (?P<actor>[A-Za-z][A-Za-z' -]{0,40}?) can detach itself by spending "
    r"(?P<feet>\d+) feet of its movement\.",
    re.IGNORECASE,
)
_ATTACH_HOST_DETACH_RE = re.compile(
    r"The target or a creature within 5 feet of it can detach the "
    r"(?P<actor>[A-Za-z][A-Za-z' -]{0,40}?) as an action\.",
    re.IGNORECASE,
)


def _parse_attach_rider(desc: str) -> dict | None:
    """S0-MM17: "and the stirge attaches to the target" 及其四句承诺。

    只有整段都是引擎能兑现的句子才产出一条 ``attach`` rider：主语必须同一个
    生物，四句（附着、每回合伤害、自己花移动脱身、宿主或 5 尺内生物花动作
    拉开）都在，且句号之后没有剩下任何未建模文字。Darkmantle / Cloaker 的
    附着带额外从句（覆盖、减伤转移、灌死等），整条留作缺口而不是半解析。
    """

    start = _ATTACH_START_RE.search(desc)
    if start is None:
        return None
    creature = start.group("creature").strip().lower()
    tail = " ".join(desc[start.end():].split())
    tick = _ATTACH_TICK_RE.match(tail)
    if tick is None or tick.group("actor").strip().lower() != creature:
        return None
    if tick.group("owner").strip().lower() != creature:
        return None
    rest = tail[tick.end():].strip()
    own = _ATTACH_SELF_DETACH_RE.match(rest)
    if own is None or own.group("actor").strip().lower() != creature:
        return None
    rest = rest[own.end():].strip()
    host = _ATTACH_HOST_DETACH_RE.match(rest)
    if host is None or host.group("actor").strip().lower() != creature:
        return None
    if rest[host.end():].strip():
        return None
    return {
        "kind": "attach",
        "tick": [{
            "dice": tick.group("dice").lower(),
            "type": tick.group("type").lower(),
        }],
        "tick_at": "attacker_turn_start",
        "detach_movement_ft": int(own.group("feet")),
        "detach_action": True,
    }


#: 引擎会兑现的 rider 时长（与 ``combat/primitives.RIDER_DURATIONS`` 同一闭集）。
#: 导入器不 import 引擎（它是离线生成器），所以在这里复述一次；两处若分叉，
#: `tests/rulesets/test_dnd2024_srd_importer.py` 会红。
RIDER_DURATIONS = frozenset({
    "combat", "target_turn_start", "target_turn_end",
    "attacker_next_turn_start", "attacker_next_turn_end", "until_stand",
    "until_removed", "until_grapple_ends",
})
_ABILITIES = {
    "strength": "str", "dexterity": "dex", "constitution": "con",
    "intelligence": "int", "wisdom": "wis", "charisma": "cha",
}

#: S0-MM19：整段吞下动作的模板。原文有豁免版（behir / purple-worm /
#: remorhaz / tarrasque / kraken）与无豁免版（giant-frog / giant-toad）两族；
#: 解析只收完整句子，任何一句缺失或出现未建模从句（例如 tarrasque 的
#: can't teleport 以外的新句子）都整条不解析，让账本保留真实缺口。
_SWALLOW_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
}
_SWALLOW_DAMAGE_PART_RE = re.compile(
    r"\d+ \((?P<dice>\d+d\d+(?: \+ \d+)?)\) (?P<type>[A-Za-z]+) damage",
)
_SWALLOW_FROG_RE = re.compile(
    r"^The (?P<owner>frog) swallows a (?P<size>Small|Medium) or smaller target "
    r"it is grappling\. While swallowed, the target isn't Grappled but has the "
    r"Blinded and Restrained conditions, and it has Total Cover against attacks "
    r"and other effects outside the (?P=owner)\. While swallowing the target, "
    r"the (?P=owner) can't use Bite, and if the (?P=owner) dies, the swallowed "
    r"target is no longer Restrained and can escape from the corpse using "
    r"(?P<escape>\d+) feet of movement, exiting with the Prone condition\. "
    r"At the end of the (?P=owner)'s next turn, the swallowed target takes "
    r"\d+ \((?P<dice>\d+d\d+)\) (?P<dtype>[A-Za-z]+) damage\. If that damage "
    r"doesn't kill it, the (?P=owner) disgorges it, causing it to exit Prone\.$"
)
_SWALLOW_TOAD_RE = re.compile(
    r"^The (?P<owner>toad) swallows a (?P<size>Small|Medium) or smaller target "
    r"it is grappling\. While swallowed, the target isn't Grappled but has the "
    r"Blinded and Restrained conditions, and it has Total Cover against attacks "
    r"and other effects outside the (?P=owner)\. In addition, the target takes "
    r"\d+ \((?P<dice>\d+d\d+)\) (?P<dtype>[A-Za-z]+) damage at the end of each "
    r"of the (?P=owner)'s turns\. The (?P=owner) can have only one target "
    r"swallowed at a time, and it can't use Bite while it has a swallowed "
    r"target\. If the (?P=owner) dies, a swallowed creature is no longer "
    r"Restrained and can escape from the corpse using (?P<escape>\d+) feet of "
    r"movement, exiting with the Prone condition\.$"
)
_SWALLOW_SAVE_HEAD_RE = re.compile(
    r"^(?P<ability>Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma) "
    r"Saving Throw: DC (?P<dc>\d+), "
    r"(?:one (?P<size>Small|Medium|Large|Huge) or smaller creature|one creature) "
    r"Grappled by the (?P<owner>[a-z]+) "
    r"\((?:the (?P=owner) can have only one creature swallowed at a time|"
    r"it can have up to (?P<capword>one|two|three|four|five|six) creatures "
    r"swallowed at a time)\)\. Failure: "
)
_SWALLOW_FAIL_DAMAGE_RE = re.compile(
    r"^\d+ \((?P<dice>\d+d\d+(?: \+ \d+)?)\) (?P<type>[A-Za-z]+) damage\. "
)
_SWALLOW_LEAD_RES = (
    re.compile(
        r"^The (?P<who>[a-z]+) swallows the target, which is no longer "
        r"Grappled\. ",
    ),
    re.compile(
        r"^The target is swallowed by the (?P<who>[a-z]+), and the Grappled "
        r"condition ends\. ",
    ),
    re.compile(r"^The target is swallowed, and the Grappled condition ends\. "),
    re.compile(
        r"^If the target is (?P<ssize>Small|Medium|Large) or smaller, it is "
        r"swallowed and no longer Grappled\. ",
    ),
)
_SWALLOW_COND_RE = re.compile(
    r"^(?:While swallowed, a creature|A swallowed creature) has the "
    r"(?P<conds>Blinded and Restrained|Restrained) conditions?"
    r"(?P<cant> and can't teleport)?, "
    r"(?:(?:it|the [a-z]+) )?has Total Cover against attacks and other effects "
    r"outside the (?P<owner2>[a-z]+), and (?:(?:it|the [a-z]+) )?takes "
    r"(?P<tick>.+?) at the start of each of "
    r"(?:the (?P<owner3>[a-z]+)'s|its) turns\. "
)
_SWALLOW_THRESHOLD_RE = re.compile(
    r"^If the (?P<who>[a-z]+) takes (?P<threshold>\d+) damage or more on a "
    r"single turn from (?:the swallowed creature|a creature inside it), the "
    r"(?P=who) must succeed on a DC (?P<save_dc>\d+) Constitution saving "
    r"throw at the end of that turn or regurgitate "
    r"(?:the creature, which falls|all swallowed creatures, each of which "
    r"falls) in a space within (?P<distance>\d+) feet of the (?P=who) "
    r"(?:and has|with) the Prone condition\. "
)
_SWALLOW_DEATH_RE = re.compile(
    r"^If the (?P<who>[a-z]+) dies, "
    r"(?:a swallowed creature is|any swallowed creature) no longer "
    r"(?:has the Restrained condition|Restrained) and can escape from the "
    r"corpse (?:by using |using )(?P<escape>\d+) feet of movement, "
    r"exiting(?: with the Prone condition| Prone)\.$"
)


def _swallow_damage_parts(text: str) -> list[dict]:
    return [
        {
            "dice": match.group("dice").replace(" + ", "+").lower(),
            "type": match.group("type").lower(),
        }
        for match in _SWALLOW_DAMAGE_PART_RE.finditer(text)
    ]


def _swallow_bite_id(attacks: list[dict] | None) -> str:
    for attack in attacks or []:
        if isinstance(attack, dict) and (
            str(attack.get("name") or "").strip().lower() == "bite"
        ):
            return str(attack.get("id") or "")
    return ""


def _swallow_base_fields(
    *, conditions: list[str], tick: list[dict], tick_at: str, tick_once: bool,
    disgorge: bool, escape: int, max_size: str | None, swallow_size: str,
    capacity: int, blocks_attack: str | None, cant_teleport: bool,
) -> dict:
    return {
        "kind": "swallow",
        "max_target_size": max_size,
        "swallow_max_size": swallow_size,
        "capacity": capacity,
        "conditions": conditions,
        "tick": tick,
        "tick_at": tick_at,
        "tick_once": tick_once,
        "disgorge_after_tick": disgorge,
        "damage_threshold": None,
        "regurgitate_save": None,
        "regurgitate_distance_ft": None,
        "corpse_escape_movement_ft": escape,
        "blocks_attack": blocks_attack,
        "cant_teleport": cant_teleport,
    }


def _parse_plain_swallow(text: str, attacks: list[dict] | None) -> dict | None:
    for pattern, tick_at, tick_once, disgorge in (
        (_SWALLOW_FROG_RE, "swallower_next_turn_end", True, True),
        (_SWALLOW_TOAD_RE, "swallower_turn_end", False, False),
    ):
        match = pattern.fullmatch(text)
        if match is None:
            continue
        bite_id = _swallow_bite_id(attacks)
        if not bite_id:
            return None
        size = match.group("size").lower()
        return _swallow_base_fields(
            conditions=["blinded", "restrained"],
            tick=[{
                "dice": match.group("dice").lower(),
                "type": match.group("dtype").lower(),
            }],
            tick_at=tick_at, tick_once=tick_once, disgorge=disgorge,
            escape=int(match.group("escape")),
            max_size=size, swallow_size=size, capacity=1,
            blocks_attack=bite_id, cant_teleport=False,
        )
    return None


def _parse_save_swallow(text: str) -> dict | None:
    head = _SWALLOW_SAVE_HEAD_RE.match(text)
    if head is None:
        return None
    owner = head.group("owner")
    rest = text[head.end():]
    on_fail: list[dict] = []
    fail = _SWALLOW_FAIL_DAMAGE_RE.match(rest)
    if fail is not None:
        on_fail = _swallow_damage_parts(fail.group(0))
        rest = rest[fail.end():]
    swallow_size = head.group("size")
    max_size = head.group("size")
    matched_lead = False
    for pattern in _SWALLOW_LEAD_RES:
        lead = pattern.match(rest)
        if lead is None:
            continue
        who = lead.groupdict().get("who")
        if who is not None and who != owner:
            return None
        ssize = lead.groupdict().get("ssize")
        if ssize is not None:
            swallow_size = ssize
        if swallow_size is None:
            return None
        rest = rest[lead.end():]
        matched_lead = True
        break
    if not matched_lead:
        return None
    cond = _SWALLOW_COND_RE.match(rest)
    if cond is None:
        return None
    if cond.group("owner2") != owner:
        return None
    owner3 = cond.group("owner3")
    if owner3 is not None and owner3 != owner:
        return None
    tick_parts = _swallow_damage_parts(cond.group("tick"))
    if not tick_parts or "damage" not in cond.group("tick"):
        return None
    tick_at = (
        "swallower_turn_start" if owner3 is not None else "swallowed_turn_start"
    )
    rest = rest[cond.end():]
    base = _swallow_base_fields(
        conditions=(
            ["blinded", "restrained"]
            if cond.group("conds") == "Blinded and Restrained"
            else ["restrained"]
        ),
        tick=tick_parts, tick_at=tick_at, tick_once=False, disgorge=False,
        escape=0,
        max_size=max_size.lower() if max_size else None,
        swallow_size=swallow_size.lower(),
        capacity=(
            _SWALLOW_NUMBER_WORDS[head.group("capword")]
            if head.group("capword") else 1
        ),
        blocks_attack=None,
        cant_teleport=bool(cond.group("cant")),
    )
    if on_fail:
        base["on_fail"] = on_fail
    threshold = _SWALLOW_THRESHOLD_RE.match(rest)
    if threshold is not None:
        if threshold.group("who") != owner:
            return None
        base["damage_threshold"] = int(threshold.group("threshold"))
        base["regurgitate_save"] = {
            "ability": _ABILITIES["constitution"],
            "dc": int(threshold.group("save_dc")),
        }
        base["regurgitate_distance_ft"] = int(threshold.group("distance"))
        rest = rest[threshold.end():]
    death = _SWALLOW_DEATH_RE.match(rest)
    if death is None or death.group("who") != owner:
        return None
    base["corpse_escape_movement_ft"] = int(death.group("escape"))
    base["ability"] = _ABILITIES[head.group("ability").lower()]
    base["dc"] = int(head.group("dc"))
    return base


def parse_swallow_action(action: dict, attacks: list[dict] | None = None) -> dict | None:
    """S0-MM19: one full Swallow action sentence-block, or ``None``."""

    if str(action.get("name") or "").strip().lower() != "swallow":
        return None
    text = str(action.get("desc") or "")
    text = re.sub(r"Cover\|XPHB\|Total Cover", "Total Cover", text)
    text = " ".join(text.split())
    parsed = _parse_plain_swallow(text, attacks)
    if parsed is None:
        parsed = _parse_save_swallow(text)
    return parsed


def _default_stand_up_duration(rider: dict) -> None:
    """A knockdown with no stated deadline is ended by standing up.

    SRD 里成篇的 "the target has the Prone condition." 不是漏写期限：规则只给
    Prone 一种结束方式——花一半速度站起来（S0-MM3e 的 ``stand_up`` 动作）。
    引擎里那个时长码叫 ``until_stand``，与武器精通的 Topple 同一个。
    """

    if rider.get("kind") != "prone" or "duration" in rider:
        return
    rider["duration"] = "until_stand"


def rider_duration(when: str, owner: str) -> str | None:
    """Map "until … next turn" prose to a duration the engine expires.

    ``owner`` is the creature the sentence names: its own turn is the target's
    turn ("its"), otherwise it is the attacker's.  Anything else (a third
    party, "1 minute", "while grappled") is not expressible and returns None so
    the rider is left without a duration instead of getting a wrong one.
    """

    if not when:
        return ""
    text = owner.strip().lower()
    if not text:
        return "target_turn_end" if when == "end" else "target_turn_start"
    # 有主语就是"来源的回合边界"：start 与 end 各是一个锚点，不是两种机制。
    return "attacker_next_turn_start" if when == "start" else "attacker_next_turn_end"


def parse_riders(desc: str) -> list[dict]:
    """The riders this prose states, in the order it states them."""

    riders: list[dict] = []
    attach = _parse_attach_rider(desc)
    if attach is not None:
        return [attach]
    if _ATTACH_START_RE.search(desc):
        # 附着措辞认得但不完整：不半解析，由 `_claimed_rider_gap` 记缺口。
        return riders
    if re.search(r"that isn't an? (?:Undead|elf|Construct)", desc):
        # "isn't an Undead or elf" 是"对谁生效"的生物类型前提，本片没有这个
        # 谓词；不解析比默默对所有目标生效安全。
        return riders
    if "Failure by 5 or More" in desc:
        # 差 5 点以上的分档需要“差多少”这个事实，当前没有；整条不解析。
        return riders
    chain = _parse_failure_chain_item(desc)
    if chain is not None:
        item, save = chain
        return [_condition_item_to_rider(
            item, save,
            initial_save=_FIRST_FAILURE_COND_RE.search(desc) is not None,
        )]
    gated = _RIDER_SIZE_GATE_RE.search(desc)
    if gated is not None:
        condition = gated.group("condition").lower()
        escape = gated.group("escape")
        before = len(riders)
        # S0-MM26：同句的「takes an extra X (dice) Type damage」与 prone 共享
        # 体型门 + 移动门，按原文顺序放在 rider 列表最前（拼骰时判门加骰）。
        extra_type = gated.group("extra_type")
        if extra_type:
            extra_dice = (
                f"{int(gated.group('extra_count'))}d{int(gated.group('extra_sides'))}"
            )
            if gated.group("extra_bonus"):
                extra_dice += f"+{int(gated.group('extra_bonus'))}"
            riders.append({
                "kind": "extra_damage",
                "damage": [{"dice": extra_dice, "type": extra_type.lower()}],
                "max_target_size": gated.group("size").lower(),
            })
        if condition == "grappled" and escape:
            riders.append({
                "kind": "grapple", "escape_dc": int(escape),
                "max_target_size": gated.group("size").lower(),
            })
        else:
            rider = {
                "kind": "prone" if condition == "prone" else "condition",
                **({"condition": condition} if condition != "prone" else {}),
                "max_target_size": gated.group("size").lower(),
            }
            _default_stand_up_duration(rider)
            riders.append(rider)
        free_attack = _FREE_ATTACK_RE.search(desc)
        if free_attack is not None:
            riders.append({
                "kind": "free_attack",
                "attack": free_attack.group("attack").strip(),
                "max_target_size": gated.group("size").lower(),
            })
        moved_feet = gated.group("moved_feet")
        if moved_feet:
            # S0-MM25（GAP-28）：移动前提是本句所有 rider 共同的，不是某一个的。
            for rider in riders[before:]:
                rider["requires_move"] = {
                    "kind": "straight_toward", "min_feet": int(moved_feet),
                }
        return _with_grapple_links(riders, desc)
    saved = _RIDER_SAVE_RE.search(desc)
    if saved is not None:
        escape = saved.group("escape")
        condition = saved.group("condition").lower()
        rider: dict = {"kind": "condition", "condition": condition,
                       "save": {"ability": _ABILITIES[saved.group("ability").lower()],
                                "dc": int(saved.group("dc"))}}
        if condition == "grappled" and escape:
            # 引擎只允许 `kind:"grapple"` 携带 escape_dc（见 `_validate_rider`）。
            rider["kind"] = "grapple"
            rider.pop("condition")
            rider["escape_dc"] = int(escape)
        duration = rider_duration(saved.group("when") or "", saved.group("owner") or "")
        if duration is None:
            return riders
        if duration:
            rider["duration"] = duration
        _default_stand_up_duration(rider)
        riders.append(rider)
        return _with_grapple_links(riders, desc)
    plain = _RIDER_ON_HIT_RE.search(desc)
    grapple_start = _RIDER_GRAPPLE_START_RE.search(desc)
    if grapple_start is not None and (
        plain is None or grapple_start.start() < plain.start()
    ):
        # "The target has the Grappled condition (escape DC …)" 起句的写法
        # （存档动作的 Constrict、Kraken 的 Tentacle）。只认 Grappled 本身：
        # 依附在后面的 "While Grappled, the target has Restrained" 不能被
        # 当成另一条独立 rider；若它比 "and ..." 匹配更靠前，以它为主。
        plain = grapple_start
    if plain is not None:
        condition = (
            plain.group("condition").lower()
            if "condition" in plain.groupdict()
            else "grappled"
        )
        escape = plain.group("escape")
        # 引擎只允许 `kind:"grapple"` 携带 escape_dc（见 `_validate_rider`）。
        # 带逃脱难度的 grappled 必须写成擒抱，否则产出的是一条契约非法数据。
        kind = "grapple" if condition == "grappled" and escape else (
            "prone" if condition == "prone" else "condition"
        )
        rider: dict = {"kind": kind}
        if condition not in {"prone"} and kind != "grapple":
            rider["condition"] = condition
        if escape:
            rider["escape_dc"] = int(escape)
        groups = plain.groupdict()
        duration = rider_duration(
            str(groups.get("when") or ""), str(groups.get("owner") or ""),
        )
        if duration is None:
            return riders
        if duration:
            rider["duration"] = duration
        elif kind not in {"prone", "grapple"}:
            # GAP-105：原文只写 "has the X condition."，没有任何期限词。
            # 规则上它不自动到期——只能被移除（disease/condition.removed）。
            # 用 until_removed 表达；再也不会落回引擎的 "combat" 兜底。
            rider["duration"] = "until_removed"
        _default_stand_up_duration(rider)
        riders.append(rider)
    return _with_grapple_links(riders, desc)


def moved_replace_damage_rider(desc: str) -> dict | None:
    """S0-MM26：条件替代伤害（"or 11 (2d8 + 2) … damage if … moved 20+ feet"）。

    产出 ``replace_damage`` rider；前提成立时替换主伤害骰，不成立仍用基础伤害。
    """

    match = _MOVED_REPLACE_DAMAGE_RE.search(desc)
    if match is None:
        return None
    dice = f"{int(match.group('count'))}d{int(match.group('sides'))}"
    if match.group("bonus"):
        dice += f"+{int(match.group('bonus'))}"
    return {
        "kind": "replace_damage",
        "damage": [{"dice": dice, "type": match.group("type").lower()}],
        "requires_move": {
            "kind": "straight_toward", "min_feet": int(match.group("moved_feet")),
        },
    }


def _attack_riders_from_prose(desc: str) -> list[dict]:
    """S0-MM26：攻击 rider 列表 = 原有句式 + 条件替代伤害（replace_damage）。"""

    riders = parse_riders(desc)
    replacement = moved_replace_damage_rider(desc)
    if replacement is not None:
        riders.append(replacement)
    return riders


def second_damage_part(desc: str) -> dict | None:
    """The "plus 1d6 Fire" half of an attack, when the prose states one.

    "plus 2 (1d4) Slashing damage **if the attack roll had Advantage**" is not
    this: the instance only exists conditionally, and importing it as
    unconditional damage would make every goblin hit harder than the stat block
    says.  Anything the sentence qualifies after the dice is left out.
    """

    match = _DESC_SECOND_PART_RE.search(desc)
    if match is None:
        return None
    rest = desc[match.end():].lstrip()
    if rest.startswith("if "):
        return None
    formula = f"{int(match.group('count'))}d{int(match.group('sides'))}"
    if match.group("bonus"):
        formula += f"+{int(match.group('bonus'))}"
    return {"dice": formula, "type": match.group("type").lower()}


def parse_prose_attack(action: dict, index: int) -> dict | None:
    """Fallback for the Tiny animals: the feed leaves ``attacks`` empty.

    Their whole line lives in the prose ("Melee Attack Roll: +2, reach 5 ft.
    1 Piercing damage."), which is exactly a flat-damage attack the formula layer
    already supports.
    """

    description = str(action.get("desc") or "")
    head = _DESC_ATTACK_RE.search(description)
    if head is None:
        return None
    tail = description[head.end():]
    # 主伤害只读 " plus " 之前那一段：蝎子/蜘蛛的整条是
    # "1 Piercing damage plus 3 (1d6) Poison damage"，从整条里找骰式会把第二段
    # 的骰子当主伤害——那不是"少读一段"，是把 1 点读成了 1d6。
    primary_text = tail.split(" plus ")[0]
    moved_replace = _MOVED_REPLACE_DAMAGE_RE.search(description)
    if moved_replace is not None:
        # S0-MM26：条件替代骰不是基础伤害（goat 印的是 flat 1，条件 1d4）——
        # 主伤害只读「or … if」之前那一段，否则会把条件骰当主骰。
        primary_text = description[head.end():moved_replace.start()]
    dice = _DESC_DICE_RE.search(primary_text)
    if dice is not None:
        formula = f"{int(dice.group('count'))}d{int(dice.group('sides'))}"
        if dice.group("bonus"):
            formula += f"+{int(dice.group('bonus'))}"
    else:
        flat = _DESC_FLAT_RE.search(primary_text)
        if flat is None:
            return None
        formula = flat.group("flat")
    kind_match = re.search(
        r"(Bludgeoning|Piercing|Slashing|Fire|Cold|Acid|Poison|Necrotic|Radiant|"
        r"Lightning|Thunder|Psychic|Force)", primary_text, re.IGNORECASE,
    )
    slug = str(action.get("name") or "attack").lower().replace(" ", "-")
    reach = int(head.group("reach") or 0)
    ranged = head.group("range")
    long_side = head.group("long")
    if ranged is None:
        alternate = _DESC_ALT_RANGE_RE.search(description[head.end():head.end() + 40])
        if alternate is not None:
            ranged = alternate.group("range")
            long_side = alternate.group("long")
    extra_ranged: dict | None = None
    if ranged is not None:
        # "reach 5 ft. or range 20/60 ft." 是两档：``range`` 记贴身触及，
        # ``ranged`` 记投掷/远程那一档。只留一档会丢掉另一档（S0-MM8j）。
        far_short = int(ranged)
        far_long = int(long_side or ranged)
        if reach and reach < far_short:
            extra_ranged = {"range": far_short, "long_range": far_long}
            range_ft = reach
            long_range = max(reach, far_long)
        else:
            range_ft = far_short
            long_range = far_long
    else:
        range_ft = reach or 5
        long_range = range_ft
    parts = [{
        "dice": formula,
        "type": (kind_match.group(1).lower() if kind_match else "bludgeoning"),
    }]
    second = second_damage_part(description)
    if second is not None:
        parts.append(second)
    profile = {
        "id": f"{slug[:40]}-{index}",
        "name": str(action.get("name") or "Attack"),
        "attack_bonus": int(head.group("bonus")),
        "damage": parts,
        "range": range_ft,
        "long_range": long_range,
    }
    _put_text(profile, "description", description)
    if extra_ranged is not None:
        profile["ranged"] = extra_ranged
    riders = _attack_riders_from_prose(description)
    if riders:
        profile["riders"] = riders
    limits = _attack_usage_limits(action)
    if limits is not None:
        profile["usage_limits"] = limits
    return profile


def _attack_usage_limits(action: dict) -> dict | None:
    """GAP-104: usage limits belong to the attack-producing action.

    "Rock (Recharge 6)" / "Gore (Recharge 5-6)" are attack-roll actions; the
    Recharge marker was previously dropped because attack profiles had no
    usage field.  Structured ``usage_limits`` is authoritative (same source as
    save actions); an inline "(Recharge N–M)" is the fallback.  Every attack
    profile produced by this action carries the limit so the engine can spend
    and roll it through the shared usage ledger.
    """

    structured = action.get("usage_limits")
    if isinstance(structured, dict) and structured.get("type"):
        kind = str(structured["type"]).upper()
        param = int(structured.get("param") or 0)
        if kind in {"RECHARGE_ON_ROLL", "RECHARGE"} and param:
            return {"recharge": {"from": param, "to": 6}}
        if kind == "PER_DAY" and param:
            return {"per_day": param}
    text = f"{action.get('name') or ''} {action.get('desc') or ''}"
    usage = _USAGE_RE.search(text)
    if usage is not None:
        start = int(usage.group("from"))
        end = int(usage.group("to") or 6)
        return {"recharge": {"from": start, "to": max(start, end)}}
    per_day = _USAGE_PER_DAY_RE.search(text)
    if per_day is not None:
        return {"per_day": int(per_day.group("count"))}
    return None


def _resolve_free_attack_riders(attacks: list[dict]) -> None:
    """Resolve a ``free_attack`` rider's printed attack name to a profile id."""

    for attack in attacks:
        riders = attack.get("riders")
        if not isinstance(riders, list):
            continue
        resolved: list[dict] = []
        for rider in riders:
            if not isinstance(rider, dict) or str(rider.get("kind") or "") != "free_attack":
                resolved.append(rider)
                continue
            attack_id = _resolve_attack_id(attacks, str(rider.get("attack") or ""))
            if attack_id is None:
                continue
            rider = {key: value for key, value in rider.items() if key != "attack"}
            rider["attack_id"] = attack_id
            resolved.append(rider)
        attack["riders"] = resolved


def map_attacks(actions: list[dict]) -> list[dict]:
    """Only the plain single-target weapon attacks survive.

    ``attacks[]`` carries the damage instances and the riders a hit applies; a
    Multiattack or a save-based action still cannot be expressed here — those
    belong to the actions slate, not to this catalog.
    """

    attacks: list[dict] = []
    for action in actions:
        if str(action.get("action_type") or "ACTION") != "ACTION":
            continue
        description = str(action.get("desc") or "")
        produced = 0
        for index, raw in enumerate(action.get("attacks") or []):
            damage = raw.get("damage_die_type")
            if not damage or not raw.get("damage_die_count"):
                # 固定伤害（"Hit: 1 Bludgeoning damage"）没有骰面字段，
                # 交给下面的散文回退，别在这里静默丢一条攻击。
                continue
            count = int(raw["damage_die_count"])
            sides = int(str(damage).lstrip("Dd"))
            bonus = int(raw.get("damage_bonus") or 0)
            formula = f"{count}d{sides}" + (f"{bonus:+d}" if bonus else "")
            kind = (raw.get("damage_type") or raw.get("extra_damage_type") or {})
            slug = str(action.get("name") or "attack").lower().replace(" ", "-")
            reach = int(raw.get("reach") or raw.get("range") or 5)
            # feed 对投掷武器给出三个数（Spear: reach 5 / range 20 / long 60），
            # 只取 reach 会丢掉 20 尺常规射程。
            raw_range = raw.get("range")
            raw_long = raw.get("long_range")
            feed_ranged = None
            if raw_range and int(raw_range) > reach:
                feed_ranged = {
                    "range": int(raw_range),
                    "long_range": int(raw_long or raw_range),
                }
            parts = [{"dice": formula, "type": str(kind.get("key") or "bludgeoning")}]
            second = second_damage_part(description)
            if second is not None:
                parts.append(second)
            profile = {
                "id": f"{slug[:40]}-{index}",
                "name": str(action.get("name") or "Attack"),
                "attack_bonus": int(raw.get("to_hit_mod") or 0),
                "damage": parts,
                "range": reach,
                # 纯远程攻击没有 reach，feed 的 long_range 就是它的长射程；
                # 只有两档并存时才取两者的最大值。
                "long_range": (
                    max(reach, feed_ranged["long_range"]) if feed_ranged is not None
                    else int(raw_long or reach)
                ),
            }
            _put_text(profile, "description", description)
            if feed_ranged is not None:
                profile["ranged"] = feed_ranged
            riders = _attack_riders_from_prose(description)
            if riders:
                profile["riders"] = riders
            limits = _attack_usage_limits(action)
            if limits is not None:
                profile["usage_limits"] = limits
            attacks.append(profile)
            produced += 1
        if not produced:
            fallback = parse_prose_attack(action, 0)
            if fallback is not None:
                attacks.append(fallback)
    _resolve_free_attack_riders(attacks)
    return attacks


_COUNT_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_ATTACK_NAME = r"(?P<name>[A-Z][A-Za-z'’ -]*?)"
# "The armor makes two Slam attacks." —— 三种可表达的形状之一。
_MULTI_REPEAT_RE = re.compile(
    r"makes (?P<count>one|two|three|four|five) " + _ATTACK_NAME + r" attacks?\.",
)
# "The bear makes one Bite attack and one Claw attack."
# S0-MM8d：三段也常见——"two Claw attacks and one Sting attack"（Giant Scorpion）。
#: 第一段可能是复数（"makes two Claw attack**s** and one Sting attack"）。
_MULTI_COMBO_RE = re.compile(
    r"makes (?P<count>one|two|three) " + _ATTACK_NAME + r" attacks? and "
    r"(?P<count2>one|two|three) (?P<name2>[A-Z][A-Za-z'’ -]*?) attacks?"
    r"(?: and (?P<count3>one|two|three) (?P<name3>[A-Z][A-Za-z'’ -]*?) attacks?)?\.",
)
# 这些说法需要本片没有表达力的机制（替换攻击、组合自由选择、施法）。整条
# 不解析，不做"近似成 repeat"。
_MULTI_UNSUPPORTED = (
    "replace", "Spellcasting", "in any combination", " or ", "uses ", "use ",
)


#: "The X makes two Greatsword or Heavy Crossbow attacks." —— 整组二选一。
_WHOLE_GROUP_OR_RE = re.compile(
    r"makes (?P<count>one|two|three|four) (?P<a>[A-Z][A-Za-z'’ -]*?) or "
    r"(?P<b>[A-Z][A-Za-z'’ -]*?) attacks\."
)
#: "... using A and B in any combination" / "using A or B in any combination".
#: 名字之间可以是 "and"、"or"，也可以是逗号——"using Bite, Claw, or Harpoon
#: in any combination"（Merrow）。名字本身允许连字符与空格，所以分隔符必须写死，
#: 否则 "Claw, or Harpoon" 会被当成一个名字。
_POOL_RE = re.compile(
    r"makes (?P<count>one|two|three|four) attacks?, using "
    r"(?P<names>.+?) in any combination"
)
#: 名单分隔符。名字本身可能带空格与连字符，所以先截出整段再切，而不是在
#: 一个名字模式里塞分隔符——后者会把 "Claw, or Harpoon" 读成一个名字。
_POOL_NAME_SPLIT_RE = re.compile(r",\s*(?:and|or)?\s*|\s+(?:and|or)\s+")
_WORD_COUNT = {"one": 1, "two": 2, "three": 3, "four": 4}


def _resolve_attack_id(attacks: list[dict], name: str) -> str | None:
    wanted = name.strip().lower()
    for attack in attacks:
        if str(attack.get("name") or "").strip().lower() == wanted:
            return str(attack.get("id") or "")
    return None


def _parse_pool_combination(action: dict, attacks: list[dict]) -> dict | None:
    """"N 次攻击，从这几把里任意挑" → ``pool``。

    只要有一个名字在本生物的攻击里对不上就整条不解析：一个少了选项的池会
    让这只怪少一种打法，而且看不出来。
    """

    text = str(action.get("desc") or "")
    # "还能把一次攻击换成另一个**攻击**" 用 ``at_most`` 表达（S0-MM8f 的 C 类）：
    # 池里多一个选项，并限制它最多出现一次。换成**动作**（use of …）或施法时
    # 池只表达得了一半，整条不解析。
    substitute = re.search(
        r"replace (?P<count>one|two|any) attacks? with an? "
        r"(?P<name>[A-Z][A-Za-z' -]*?) attack",
        text,
    )
    if re.search(r"uses |use of|Spellcasting", text):
        return None
    if "replace" in text and substitute is None:
        return None
    match = _POOL_RE.search(text)
    if not match:
        return None
    ids = []
    for name in _POOL_NAME_SPLIT_RE.split(match.group("names")):
        attack_id = _resolve_attack_id(attacks, name)
        if attack_id is None:
            return None
        ids.append(attack_id)
    if len(set(ids)) != len(ids):
        return None
    pool: dict = {
        "attacks": ids, "count": _WORD_COUNT[match.group("count").lower()],
    }
    if substitute is not None:
        if substitute.group("count") != "one":
            # "replace two/any attacks" 会同时改变总次数，池契约表达不了；
            # 宁可整条不导入，也不把 "any" 静默当成一次。
            return None
        extra = _resolve_attack_id(attacks, substitute.group("name"))
        if extra is None or extra in ids:
            return None
        pool["attacks"] = [*ids, extra]
        # 原文是"把一次攻击换掉"，所以这个选项最多出现一次。
        pool["at_most"] = [{"attack_id": extra, "count": 1}]
    return {
        "id": str(action.get("id") or "multiattack-0"),
        "name": str(action.get("name") or "Multiattack"),
        "kind": "multiattack",
        "pool": pool,
    }


def _parse_whole_group_or(
    match: re.Match, attacks: list[dict], action: dict,
) -> dict | None:
    """"两次 A 或两次 B" → ``choice`` 两个分支，各是同一把打满。"""

    count = _WORD_COUNT[match.group("count").lower()]
    branches = []
    for letter in ("a", "b"):
        attack_id = _resolve_attack_id(attacks, match.group(letter))
        if attack_id is None:
            return None
        branches.append({
            "label": match.group(letter).strip().lower().replace(" ", "_")[:32],
            "parts": [{"attack_id": attack_id, "count": count}],
        })
    if branches[0]["label"] == branches[1]["label"]:
        return None
    return {
        "id": str(action.get("id") or "multiattack-0"),
        "name": str(action.get("name") or "Multiattack"),
        "kind": "multiattack",
        "choice": branches,
    }


#: "and uses X"（固定附加，"makes two Claw attacks and uses Roar"）。
_USES_ACTION_RE = re.compile(r"\band uses? (?P<name>[A-Z][A-Za-z' -]*?)(?: twice)?(?: if available)?[.,]")
#: S0-MM14 C2：替换句——"It can replace one/two attacks with ..." 或指名
#: "replace the Claw attack with ..."（Chimera）。替换项可以是动作、固定施法或攻击。
_REPLACE_CLAUSE_RE = re.compile(
    r"It can replace "
    r"(?:(?:the (?P<named>[A-Z][A-Za-z' -]*?) attack)|(?P<count>one|two|any) attacks?)"
    r" with (?P<what>.+?)\.\s*$",
    re.DOTALL,
)
_REPLACE_PAIR_RE = re.compile(r"^\(A\) (?P<a>.+?) or \(B\) (?P<b>.+)$")
_REPLACE_ATTACK_RE = re.compile(r"^an? (?P<name>[A-Z][A-Za-z' -]*?) attack$")
_SPELLCAST_OPTION_RE = re.compile(
    r"^Spellcasting to cast (?P<spell>[A-Z][A-Za-z' -]*?)"
    r"(?:\s*\(level (?P<level>\d+) version\))?$"
)


def _save_action_declaration(actions: list[dict], name: str) -> dict | None:
    wanted = name.strip().lower()
    for action in actions:
        if str(action.get("kind") or "") != "save_action":
            continue
        if str(action.get("name") or "").strip().lower() == wanted:
            return action
    return None


def _spellcasting_declaration(actions: list[dict]) -> dict | None:
    """The creature's primary Spellcasting declaration (replacement casts use it)."""

    for action in actions:
        if str(action.get("kind") or "") != "spellcasting":
            continue
        if str(action.get("id") or "") == "spellcasting":
            return action
        if str(action.get("name") or "").strip().lower() == "spellcasting":
            return action
    return None


def _action_changes_the_target(declaration: dict) -> bool:
    """Whether this action lands something the target keeps (a condition / a push)."""

    for row in [
        *(declaration.get("on_fail") or []), *(declaration.get("on_success") or []),
    ]:
        if isinstance(row, dict) and ("condition" in row or "push" in row):
            return True
    return False


def multiattack_gap(action: dict, actions: list[dict]) -> str:
    """Why a Multiattack that mentions an action cannot be expressed, if it can't.

    引擎明确不接"动作施加条件后又打攻击"的顺序（见 `combat/validation.py`：
    后续攻击读的是批前快照）。这里给出可读的原因，账本上才不会只剩一个
    "Multiattack"。
    """

    text = str(action.get("desc") or "")
    for match in _USES_ACTION_RE.finditer(text):
        declaration = _save_action_declaration(actions, match.group("name") or "")
        if declaration is None:
            continue
        if _action_changes_the_target(declaration) and re.search(
            r"(?:and uses?|and it can)[^.]*?\.\s*\S", text,
        ):
            return "effect ordering"
    return ""


def _branch_label(parts: list[dict], *, taken: set[str] | None = None) -> str:
    """A stable, contract-legal label for a choice branch.

    两个分支可能取到同一个首词（``hurl-flame-0`` 与 ``hurl-rock-0`` 都是
    ``hurl``）。以前撞名就整条不解析，于是一只怪的能力凭空消失；现在换成加
    序号，冲突只影响标签，不影响语义。
    """

    names = [str(part.get("attack_id") or part.get("action_id") or "") for part in parts]
    base = "_".join(name.split("-")[0] for name in names if name)
    base = re.sub(r"[^a-z0-9_.-]", "", base.lower()) or "branch"
    label = base[:32]
    if taken is None or label not in taken:
        return label
    for suffix in range(2, 10):
        candidate = f"{base[:28]}_{suffix}"
        if candidate not in taken:
            return candidate
    return f"{base[:29]}_x"


def _parse_two_combo_or(action: dict, attacks: list[dict]) -> dict | None:
    """D 类：``makes one Claws and one Tail, or it makes two Hurl Flame``.

    两个分支是**整组打法**，不是池：选了一边就不能混另一边。用 ``choice`` 表达，
    分支名从攻击 id 派生，稳定且能过契约。
    """

    text = str(action.get("desc") or "")
    match = re.search(r"^(?P<left>.+?),\s*or it makes (?P<right>.+)$", text)
    if match is None:
        return None
    left = _parse_attack_sequence({"desc": match.group("left")}, attacks)
    right = _parse_attack_sequence({"desc": f"It makes {match.group('right')}"}, attacks)
    if not left or not right:
        return None
    first = _branch_label(left)
    second = _branch_label(right, taken={first})
    branches = [
        {"label": first, "parts": left},
        {"label": second, "parts": right},
    ]
    return {
        "id": str(action.get("id") or "multiattack-0"),
        "name": str(action.get("name") or "Multiattack"),
        "kind": "multiattack",
        "choice": branches,
    }


def _replacement_parts(
    clause: re.Match, attacks: list[dict], actions: list[dict],
) -> list[tuple[str, dict]] | None:
    """One replacement clause as ``[(kind, part), ...]`` or ``None`` (gap).

    ``(A) X or (B) Y`` yields two alternatives; every alternative must resolve
    (unknown spell, unresolved action or unparsed breath fails the whole line).
    """

    what = clause.group("what").strip()
    if what.lower().endswith(" if available"):
        what = what[: -len(" if available")].strip()
    if what.startswith("a use of "):
        what = what[len("a use of "):].strip()
    pair = _REPLACE_PAIR_RE.fullmatch(what)
    options = [pair.group("a").strip(), pair.group("b").strip()] if pair else [what]
    if any(not option for option in options):
        return None
    resolved: list[tuple[str, dict]] = []
    for option in options:
        if option.lower().endswith(" if available"):
            option = option[: -len(" if available")].strip()
        # 拆分 (A)/(B) 之后每一项都要各自剥掉句首的 "a use of "：单个
        # 替换项在拆对之前已经剥过，成对写法里的第二项还没有。
        if option.startswith("a use of "):
            option = option[len("a use of "):].strip()
        if not option:
            return None
        cast = _SPELLCAST_OPTION_RE.fullmatch(option)
        if cast is not None:
            declaration = _spellcasting_declaration(actions)
            if declaration is None:
                return None
            spell_id = _spell_id_from_name(cast.group("spell"))
            if spell_id not in _spell_ids():
                return None
            listed = {
                str(row.get("spell") or "")
                for row in declaration.get("spells") or []
                if isinstance(row, dict)
            }
            if spell_id not in listed:
                return None
            part: dict = {
                "action_id": str(declaration.get("id") or ""),
                "spell_id": spell_id, "count": 1,
            }
            if cast.group("level") is not None:
                slot_level = int(cast.group("level"))
                if not 1 <= slot_level <= 9:
                    return None
                part["slot_level"] = slot_level
            resolved.append(("cast", part))
            continue
        attack = _REPLACE_ATTACK_RE.fullmatch(option)
        if attack is not None:
            attack_id = _resolve_attack_id(attacks, attack.group("name"))
            if attack_id is None:
                return None
            resolved.append(("attack", {"attack_id": attack_id, "count": 1}))
            continue
        if option.startswith("Spellcasting"):
            # "a use of Spellcasting" 没点名法术：读不出要放什么，整条留缺口。
            return None
        declaration = _save_action_declaration(actions, option)
        if declaration is None:
            return None
        resolved.append((
            "action",
            {"action_id": str(declaration.get("id") or ""), "count": 1},
        ))
    return resolved


def _drop_named_attack_part(
    parts: list[dict], attack_id: str | None,
) -> list[dict] | None:
    """Take one count off the attack part named by "replace the X attack"."""

    if attack_id is None:
        return None
    reduced: list[dict] = []
    dropped = False
    for part in parts:
        count = int(part["count"])
        if not dropped and part.get("attack_id") == attack_id and count > 0:
            count -= 1
            dropped = True
        if count > 0:
            reduced.append({**part, "count": count})
    return reduced if dropped else None


def _parse_action_part(
    action: dict, attacks: list[dict], actions: list[dict],
) -> dict | None:
    """S0-MM8f 的 A 类与 B 类，以及 S0-MM14 C2 的替换形态。

    * A ``"makes two Pincer attacks and uses Paralyzing Tentacles"`` →
      ``combo`` 里直接多一个 action part（固定附加，不占攻击位）；
    * B ``"makes three Spear attacks. It can replace one attack with ..."`` →
      ``choice`` 分支：不替换 / 少几次攻击 + 替换项。替换项可以是本生物的
      ``save_action``（含区域动作）、固定施法（Spellcasting 动作 + 法术），或
      另一记攻击；``(A) X or (B) Y`` 拆成两个替换分支。

    任何引用解析不到本生物已映射的声明时整条不解析——把没落地的动作塞进
    part，等于宣称一个引擎执行不了的动作。
    """

    text = str(action.get("desc") or "")
    clause = _REPLACE_CLAUSE_RE.search(text)
    if clause is not None:
        if clause.group("named") is None and clause.group("count") == "any":
            # "replace any attacks" 没有可安全表达的次数：不能把 any 静默当成
            # 两次（那会凭空多扣一次攻击），宁可走 unmapped fail-closed。
            return None
        options = _replacement_parts(clause, attacks, actions)
        base = _parse_attack_sequence(action, attacks)
        if options is None or base is None:
            return None
        if clause.group("named") is not None:
            reduced = _drop_named_attack_part(
                base, _resolve_attack_id(attacks, clause.group("named")),
            )
        else:
            spent = 2 if clause.group("count") == "two" else 1
            reduced = _drop_attack_part(base, attacks, spent)
        if reduced is None:
            return None
        branches = [{"label": "attacks_only", "parts": base}]
        if len(options) == 1:
            kind, part = options[0]
            label = {
                "attack": "replace_with_attack",
                "cast": "replace_with_cast",
                "action": "replace_with_action",
            }[kind]
            branches.append({"label": label, "parts": [*reduced, part]})
        else:
            for letter, (_kind, part) in zip(("a", "b"), options):
                branches.append({"label": f"replace_{letter}", "parts": [*reduced, part]})
        return {
            "id": str(action.get("id") or "multiattack-0"),
            "name": str(action.get("name") or "Multiattack"),
            "kind": "multiattack",
            "choice": branches,
        }
    used = _USES_ACTION_RE.search(text)
    if used is None:
        return None
    declaration = _save_action_declaration(actions, used.group("name"))
    if declaration is None:
        return None
    action_id = str(declaration.get("id") or "")
    base = _parse_attack_sequence(action, attacks)
    if base is None:
        return None
    if _action_changes_the_target(declaration):
        # 动作施加条件 / 推动目标之后还有攻击：后续攻击读的是批前快照，看不到
        # 那个条件（引擎在契约层同样拒绝）。只在"动作在攻击之前"时才是问题。
        tail = text[used.end():]
        if re.search(r"attack", tail, re.IGNORECASE):
            return None
    # 只看 "uses X twice" 里那个 twice：整句扫会把别处的 twice 也算上。
    repeats = 2 if re.search(r"\btwice\b", used.group(0)) else 1
    return {
        "id": str(action.get("id") or "multiattack-0"),
        "name": str(action.get("name") or "Multiattack"),
        "kind": "multiattack",
        "combo": [*base, {"action_id": action_id, "count": repeats}],
    }


def _parse_attack_sequence(action: dict, attacks: list[dict]) -> list[dict] | None:
    """The attack-only half of a Multiattack sentence, as combo parts.

    只扫 "N 次 X 攻击" 这一种片段，顺序照原文。逗号并列（"one Ram attack, one
    Bite attack, and one Claw attack"）与 and 并列一样处理——两种都是同一件事。
    """

    text = str(action.get("desc") or "")
    head = re.split(r"\sIt can |\s? and uses? |\s? and it can ", text)[0].strip()
    found = re.findall(
        r"(one|two|three|four|five) ([A-Z][A-Za-z' -]*?) attacks?", head,
    )
    if not found:
        return None
    parts: list[dict] = []
    for count_word, name in found:
        attack_id = _resolve_attack_id(attacks, name)
        if attack_id is None:
            return None
        parts.append({"attack_id": attack_id, "count": _COUNT_WORDS[count_word]})
    return parts


def _drop_attack_part(parts: list[dict], attacks: list[dict], spent: int) -> list[dict] | None:
    """Take ``spent`` attacks out of an attack sequence, from the back.

    原文只说 "replace one attack"，没说是哪一击。引擎的意图面目前没有"替换第
    几击"这个字段，所以固定从尾部扣：对 "three Spear attacks" 这类同型连击是
    等价的，对异型连击则不是（玩家不能自己挑）。这是**建模限制**，不是漏实现；
    要放开得先给 Multiattack 意图加"替换位置"。
    """

    result = [dict(part) for part in parts]
    left = spent
    for part in reversed(result):
        if left <= 0:
            break
        take = min(left, int(part["count"]))
        part["count"] -= take
        left -= take
    if left > 0:
        return None
    return [part for part in result if int(part["count"]) > 0]


def parse_multiattack(
    action: dict, attacks: list[dict], actions: list[dict] | None = None,
) -> dict | None:
    """One Multiattack line as a ``repeat`` / ``combo`` / ``choice`` / ``pool``.

    Every referenced name must resolve inside *this* creature's attack list:
    "Rend" is a real attack for some beasts and another creature's combo name
    for others, so a global lookup would attach the wrong numbers.  ``actions``
    is the creature's already-mapped ``actions[]``, used only to resolve the
    save action a part may name (S0-MM8f).
    """

    text = str(action.get("desc") or "")
    if any(word in text for word in _MULTI_UNSUPPORTED):
        # S0-MM5：唯二被放行的两句话——"in any combination" 与整组二选一——
        # 都在下面单独解析。
        if "in any combination" in text:
            return _parse_pool_combination(action, attacks)
        if " or it makes " in text:
            return _parse_two_combo_or(action, attacks)
        whole = _WHOLE_GROUP_OR_RE.search(text)
        if whole:
            return _parse_whole_group_or(whole, attacks, action)
        # S0-MM8f：A/B 两类——把动作作为一个 part。
        if actions:
            return _parse_action_part(action, attacks, actions)
        return None

    def resolve(name: str) -> str | None:
        wanted = name.strip().lower()
        for attack in attacks:
            if str(attack.get("name") or "").lower() == wanted:
                return str(attack["id"])
        return None

    combo = _MULTI_COMBO_RE.search(text)
    if combo is not None:
        parts = []
        for count_word, name in (
            (combo.group("count"), combo.group("name")),
            (combo.group("count2"), combo.group("name2")),
            (combo.group("count3"), combo.group("name3")),
        ):
            if not count_word:
                continue
            attack_id = resolve(name or "")
            if not attack_id:
                return None
            parts.append({"attack_id": attack_id, "count": _COUNT_WORDS[count_word]})
        return {
            "id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
            "combo": parts,
        }
    repeat = _MULTI_REPEAT_RE.search(text)
    if repeat is not None:
        attack_id = resolve(repeat.group("name"))
        if not attack_id:
            return None
        return {
            "id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
            "repeat": {
                "attack_id": attack_id, "count": _COUNT_WORDS[repeat.group("count")],
            },
        }
    return None


_SAVE_ACTION_RE = re.compile(
    r"(?P<ability>Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma) "
    r"Saving Throw: DC (?P<dc>\d+)",
)
#: S0-MM10B："one Medium or smaller creature"。约束的是**选谁**，与结果行里的
#: 同名键（谁吃到效果）不同，所以写在动作级。
_SAVE_TARGET_SIZE_RE = re.compile(
    r"\bone (?P<size>Tiny|Small|Medium|Large|Huge|Gargantuan) or smaller creature",
    re.IGNORECASE,
)
#: S0-MM10B 的空间补充：目标句里的 "within N feet" 与 "can see" 是选谁的前提。
#: 只在明确印着时记录；没写的动作保持无空间声明，行为与旧数据一致（GAP-40）。
_SAVE_TARGET_RANGE_RE = re.compile(
    r"\bwithin (?P<range>\d+) feet", re.IGNORECASE,
)
_SAVE_TARGET_SIGHT_RE = re.compile(r"\bcan see\b", re.IGNORECASE)
_SAVE_ROLL_RE = re.compile(
    r"(?P<flat>\d+)?\s*\((?P<count>\d+)d(?P<sides>\d+)(?:\s*\+\s*(?P<bonus>\d+))?\)\s*"
    r"(?P<type>Bludgeoning|Piercing|Slashing|Fire|Cold|Acid|Poison|Necrotic|"
    r"Radiant|Lightning|Thunder|Psychic|Force)\s+damage",
    re.IGNORECASE,
)
_USAGE_RE = re.compile(r"\(Recharge (?P<from>\d)(?:-(?P<to>\d))?\)", re.IGNORECASE)
_USAGE_PER_DAY_RE = re.compile(r"\((?P<count>\d)/(?:Day|day)\)")


#: S0-MM8e：区域声明的四种可读写法。形状只是**事实**，引擎不据它判定"谁在
#: 里面"（位置模型是一维的，算不出来），所以这里只抄印刷的尺寸。
_SAVE_AREA_RE = re.compile(
    r"each (?:creature|enemy) (?:in|within) an? (?P<size>\d+)-foot"
    r"(?P<mods>(?:-(?:long|radius|high)|, \d+-foot-(?:wide|high))*)"
    r"\s+(?P<shape>Cone|Line|Sphere|Cube|Cylinder|Emanation)",
    re.IGNORECASE,
)
_WIDTH_RE = re.compile(r"(\d+)-foot-wide")
_HEIGHT_RE = re.compile(r"(\d+)-foot-high")


def parse_save_area(desc: str) -> dict | None:
    """The printed area of a save action, when it states one."""

    match = _SAVE_AREA_RE.search(desc)
    if match is None:
        return None
    area: dict = {
        "shape": match.group("shape").lower(), "size_ft": int(match.group("size")),
    }
    mods = match.group("mods") or ""
    width = _WIDTH_RE.search(mods)
    if width is not None:
        area["width_ft"] = int(width.group(1))
    height = _HEIGHT_RE.search(mods)
    if height is not None:
        area["height_ft"] = int(height.group(1))
    return area


# ---------------------------------------------------------------------------
# S0-MM14：四种龙息的印刷句式。全文匹配、读不全就 None（留给账本记缺口），
# 不靠"看起来像"半截落地。两阶段失败复用 v2 效果项的 repeat_save/repeat_fail。
# ---------------------------------------------------------------------------

_BREATH_HEAD_RE = re.compile(
    r"(?P<ability>Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma) "
    r"Saving Throw: DC (?P<dc>\d+), each creature in a (?P<size>\d+)-foot Cone\. "
    r"(?P<body>.+)\Z"
)
_SLEEP_BREATH_RE = re.compile(
    r"Failure: The target has the Incapacitated condition until the end of its next turn, "
    r"at which point it repeats the save\. Second Failure The target has the Unconscious "
    r"condition for (?P<duration>1 minute|10 minutes)\. This effect ends for the target if it "
    r"takes damage or a creature within 5 feet of it takes an action to wake it\."
)
_PARALYZING_BREATH_RE = re.compile(
    r"First Failure The target has the Incapacitated condition until the end of its next turn, "
    r"when it repeats the save\. Second Failure The target has the Paralyzed condition, and it "
    r"repeats the save at the end of each of its turns, ending the effect on itself on a "
    r"success\. After 1 minute, it succeeds automatically\."
)
_SLOWING_BREATH_RE = re.compile(
    r"Failure: The target can't take Reactions; its Speed is halved; and it can take either an "
    r"action or a Bonus Action on its turn, not both\. This effect lasts until the end of its "
    r"next turn\."
)
_REPULSION_BREATH_RE = re.compile(
    r"Failure: The target is pushed up to (?P<feet>\d+) feet straight away from the dragon "
    r"and has the Prone condition\."
)
#: S0-MM14 后续 Weakening 片：金龙五世代的第二种龙息。它把"尚未被此息影响"
#: 写进目标句，所以不走 `_BREATH_HEAD_RE` 的通用头。骰值只收 1d4/1d6/1d10，
#: 且印刷平均值必须与骰式一致（2↔1d4、3↔1d6、5↔1d10）。
_WEAKENING_BREATH_RE = re.compile(
    r"Strength Saving Throw: DC (?P<dc>\d+), each creature that isn't currently affected "
    r"by this breath in a (?P<size>\d+)-foot Cone\. Failure: The target has Disadvantage on "
    r"Strength-based D20 Test and subtracts (?P<flat>\d+) \((?P<count>\d+)d(?P<sides>\d+)\) "
    r"from its damage rolls\. It repeats the save at the end of each of its turns, ending "
    r"the effect on itself on a success\. After 1 minute, it succeeds automatically\."
)
_WEAKENING_BREATH_CONDITIONS = (
    "weakening_breath_d4", "weakening_breath_d6", "weakening_breath_d10",
)
_SLEEP_DURATIONS = {"1 minute": "1_minute", "10 minutes": "10_minute"}


def _parse_dragon_breath(text: str) -> dict | None:
    """One of the dragon breath shapes that need more than one plain outcome row.

    Sleep / Paralyzing carry a two-stage failure (incapacitated -> repeat save
    -> upgrade); Slowing applies a source-bound condition effect; Repulsion
    pushes and knocks Prone; Weakening Breath applies a Strength-based D20-Test
    condition with a damage-roll subtraction and excludes creatures already
    affected by the same breath.
    """

    weakening = _WEAKENING_BREATH_RE.fullmatch(text)
    if weakening is not None:
        dc = int(weakening.group("dc"))
        size = int(weakening.group("size"))
        count = int(weakening.group("count"))
        sides = int(weakening.group("sides"))
        flat = int(weakening.group("flat"))
        if (
            not 1 <= dc <= 30 or not 5 <= size <= 200 or count != 1
            or sides not in (4, 6, 10) or flat != (sides + 1) // 2
        ):
            return None
        return {
            "ability": "str", "dc": dc,
            "area": {"shape": "cone", "size_ft": size},
            # 已被"此息"（任一年龄段的 weakening_breath_*）影响的目标不参与
            # 这次豁免：校验拒绝选择、也避免同一龙息重复叠层。
            "exclude_conditions": list(_WEAKENING_BREATH_CONDITIONS),
            "on_fail": [{
                "condition": {"code": f"weakening_breath_d{sides}"},
                "lifetime": {"duration": "1_minute"},
                "upkeep": {"repeat_save": "str"},
            }],
        }
    head = _BREATH_HEAD_RE.fullmatch(text)
    if head is None:
        return None
    ability = _ABILITIES.get(head.group("ability").lower())
    dc = int(head.group("dc"))
    size = int(head.group("size"))
    if ability is None or not 1 <= dc <= 30 or not 5 <= size <= 200:
        return None
    body = head.group("body")
    area = {"shape": "cone", "size_ft": size}
    if ability == "con":
        sleep = _SLEEP_BREATH_RE.fullmatch(body)
        if sleep is not None:
            duration = _SLEEP_DURATIONS[sleep.group("duration")]
            return {
                "ability": ability, "dc": dc, "area": area,
                "on_fail": [{
                    "condition": {"code": "incapacitated"},
                    "lifetime": {"duration": "target_turn_end", "ends_on_damage": True},
                    "upkeep": {
                        "repeat_save": "con",
                        "repeat_fail": [{
                            "condition": {"code": "unconscious"},
                            "lifetime": {"duration": duration, "ends_on_damage": True},
                        }],
                    },
                }],
            }
        if _PARALYZING_BREATH_RE.fullmatch(body) is not None:
            return {
                "ability": ability, "dc": dc, "area": area,
                "on_fail": [{
                    "condition": {"code": "incapacitated"},
                    "lifetime": {"duration": "target_turn_end"},
                    "upkeep": {
                        "repeat_save": "con",
                        "repeat_fail": [{
                            "condition": {"code": "paralyzed"},
                            "lifetime": {"duration": "1_minute"},
                            "upkeep": {"repeat_save": "con"},
                        }],
                    },
                }],
            }
        if _SLOWING_BREATH_RE.fullmatch(body) is not None:
            return {
                "ability": ability, "dc": dc, "area": area,
                "on_fail": [{
                    "condition": {"code": "slowing_breath"},
                    "lifetime": {"duration": "target_turn_end"},
                }],
            }
        return None
    if ability == "str":
        repulsion = _REPULSION_BREATH_RE.fullmatch(body)
        if repulsion is not None:
            feet = int(repulsion.group("feet"))
            if not 5 <= feet <= 600:
                return None
            return {
                "ability": ability, "dc": dc, "area": area,
                "on_fail": [
                    {"push": feet},
                    {"condition": "prone", "duration": "until_stand"},
                ],
            }
    return None


def parse_save_action(action: dict) -> dict | None:
    """One "save or suffer" action as ``on_fail`` / ``on_success`` damage.

    Only the plain shape is read: a line naming one save DC, one damage roll
    charged on a failure, and either "Half damage" or a second named roll on a
    success.  A failure that also applies a condition **is** read (S0-MM10B):
    the condition becomes a second outcome row, which the engine has accepted
    since S0-EFFECT1 P3.  What still needs primitives we do not have -- a
    repeated save, a tiered failure ("Second Failure"), a target-type predicate
    -- is left out rather than approximated.

    "Half damage" becomes an explicit, independently rolled pool: the failure's
    dice halved when the count is even (``4d6`` → ``2d6``), and the same pool
    flagged ``half`` when it is odd — two and a half dice do not exist, and
    rounding the *failure* roll would make the success branch depend on dice it
    must not share.
    """

    text = str(action.get("desc") or "")
    breath = _parse_dragon_breath(text)
    if breath is not None:
        # 龙息分支早于通用尾部，所以使用次数必须在这里自己守住：带充能/
        # 每日次数的龙息还没在本片验证过，宁可留缺口也不能悄悄丢掉限制。
        name = str(action.get("name") or "")
        if (
            action.get("usage_limits")
            or _USAGE_RE.search(text) or _USAGE_PER_DAY_RE.search(text)
            or _USAGE_RE.search(name) or _USAGE_PER_DAY_RE.search(name)
        ):
            return None
        return {
            "id": "save-action",
            "name": str(action.get("name") or "Breath"),
            "kind": "save_action",
            **breath,
        }
    # S0-MM20：只有条件、没有伤害的两阶段失败（Petrifying Gaze / Breath）。
    # 首段 Restrained 走 v2 `upkeep.repeat_save/repeat_fail`，第二段替换为
    # Petrified；豁免 DC 由动作自身记录。
    chain = _parse_failure_chain_item(text)
    if (
        chain is not None and "upkeep" in chain[0]
        and "Attack Roll:" not in text
    ):
        item, save = chain
        item = {key: value for key, value in item.items() if key != "gate"}
        action_row: dict = {
            "id": "save-0",
            "name": str(action.get("name") or "Save action"),
            "kind": "save_action",
            "ability": save["ability"],
            "dc": int(save["dc"]),
            "on_fail": [item],
        }
        area = parse_save_area(text)
        if area is not None:
            action_row["area"] = area
        marker = text.find("First Failure")
        target_sentence = text[:marker] if marker >= 0 else text
        sized = _SAVE_TARGET_SIZE_RE.search(target_sentence)
        if sized is not None:
            action_row["max_target_size"] = sized.group("size").lower()
        ranged = _SAVE_TARGET_RANGE_RE.search(target_sentence)
        if ranged is not None:
            action_row["range_ft"] = int(ranged.group("range"))
        if _SAVE_TARGET_SIGHT_RE.search(target_sentence):
            action_row["requires_sight"] = True
        _attach_save_action_usage(action, text, action_row)
        return action_row
    head = _SAVE_ACTION_RE.search(text)
    if head is None:
        return None
    # 目标已经被某个状态占住才轮得到这条动作（"one creature … that has the
    # Prone condition" / "Grappled by the behir"）。S0-MM21 起只放行单条件
    # "that has the X condition"（写进 `requires_target_conditions`，由选谁
    # 的校验与可用性过滤强制执行）；其余前提（"that is …"、Grappled by、
    # 多个条件）仍整条不解析——把 Elephant 的 Trample 或 Swallow 当成"打谁都
    # 可以"比不导入更糟。只看目标句（到 Failure: 为止）：动作正文后半的
    # "it can have only one creature Grappled by this action" 是容量声明，
    # 不是选谁的前提。
    scope_end = text.find("Failure:")
    target_scope = text[head.start():scope_end] if scope_end >= 0 else text
    required_conditions: list[str] | None = None
    precondition = _SAVE_TARGET_PRECONDITION_RE.search(target_scope)
    if precondition is not None:
        condition_match = _SAVE_TARGET_CONDITION_RE.search(target_scope)
        if (
            condition_match is None
            or precondition.group(0) != condition_match.group(0)
            or len(re.findall(r"\bcondition\b", target_scope)) != 1
        ):
            return None
        required_conditions = [condition_match.group("condition").lower()]
    if text.count("Saving Throw:") > 1 or any(
        word in text for word in ("repeats the save", "Failure by", "Second Failure")
    ):
        # 重掷豁免或分档失败都需要本片没有的机制。
        return None
    failure = text.find("Failure:")
    if failure < 0:
        return None
    fail_rows = _SAVE_ROLL_RE.findall(text[failure:])
    if not fail_rows:
        # S0-MM21：失败只施加条件、没有伤害（"Failure: The target has the
        # Charmed condition until …"）。成功句里若有别的效果（Moan 的 24h
        # 免疫）不猜，整条留给缺口账本。
        return _condition_only_save_action(
            action, text, head, target_scope, required_conditions,
        )
    if len(fail_rows) != 1:
        # 多条表示一次豁免打两种伤害，当前契约只收一条 outcome 的骰子。
        return None
    flat, count, sides, bonus, kind = fail_rows[0]
    fail_formula = f"{int(count)}d{int(sides)}" + (f"+{int(bonus)}" if bonus else "")
    action_row: dict = {
        "id": "save-0", "name": str(action.get("name") or "Save action"),
        "kind": "save_action",
        "ability": _ABILITIES[head.group("ability").lower()],
        "dc": int(head.group("dc")),
        "on_fail": [{"damage": [{"dice": fail_formula, "type": kind.lower()}]}],
    }
    area = parse_save_area(text)
    if area is not None:
        action_row["area"] = area
    head_end = text.find("Failure:") if "Failure:" in text else len(text)
    target_sentence = text[head.start():head_end]
    sized = _SAVE_TARGET_SIZE_RE.search(target_sentence)
    if sized is not None:
        action_row["max_target_size"] = sized.group("size").lower()
    ranged = _SAVE_TARGET_RANGE_RE.search(target_sentence)
    if ranged is not None:
        action_row["range_ft"] = int(ranged.group("range"))
    if _SAVE_TARGET_SIGHT_RE.search(target_sentence):
        action_row["requires_sight"] = True
    if required_conditions:
        action_row["requires_target_conditions"] = required_conditions
    # 失败句里若还施加了条件，它必须真的进结果行——只记进缺口账本不算落地。
    extra_rows = _save_action_condition_rows(text)
    if extra_rows:
        if len(action_row["on_fail"]) + len(extra_rows) > 3:
            # 复合擒抱占三行（伤害 + Grappled + 挂在其上的 Restrained）；
            # 超过三条才整条不解析（宁可缺，不可半）。
            return None
        action_row["on_fail"].extend(extra_rows)
    success = text.find("Success:")
    if success >= 0:
        tail = text[success:]
        success_rows = _SAVE_ROLL_RE.findall(tail)
        if len(success_rows) == 1:
            _f, s_count, s_sides, s_bonus, s_kind = success_rows[0]
            formula = f"{int(s_count)}d{int(s_sides)}" + (
                f"+{int(s_bonus)}" if s_bonus else ""
            )
            action_row["on_success"] = [{"damage": [{"dice": formula, "type": s_kind.lower()}]}]
        elif "Half damage" in tail:
            dice_count = int(count)
            if dice_count % 2 == 0:
                pool = {"dice": f"{dice_count // 2}d{int(sides)}", "type": kind.lower()}
            else:
                pool = {"dice": fail_formula, "type": kind.lower(), "half": True}
            action_row["on_success"] = [{"damage": [pool]}]
    _attach_save_action_usage(action, text, action_row)
    return action_row


def _condition_only_save_action(
    action: dict, text: str, head: re.Match[str], target_scope: str,
    required_conditions: list[str] | None,
) -> dict | None:
    """S0-MM21: a save action whose failure only applies conditions.

    The engine has accepted condition-only outcome rows since S0-EFFECT1 P3;
    this branch only lets the importer reach that shape.  A ``Success:`` clause
    is not modelled here (Moan's "immune for the next 24 hours" needs an
    action-immunity state the engine does not have), so such actions stay gaps.
    """

    if "Success:" in text:
        return None
    # 只收"整句就是这一条条件 rider"的失败句；后面还有从句（Web 的 "until the
    # web is destroyed (AC 10; HP 5; …)"、Fetid Cloud 的 "While Poisoned …"）
    # 时整条不解析——半条原文比没有更糟，这些仍由缺口账本记账。
    failure_text = text[text.find("Failure:"):].strip()
    if _CONDITION_ONLY_FAILURE_RE.fullmatch(failure_text) is None:
        return None
    rows = _save_action_condition_rows(text)
    if not rows:
        return None
    action_row: dict = {
        "id": "save-0",
        "name": str(action.get("name") or "Save action"),
        "kind": "save_action",
        "ability": _ABILITIES[head.group("ability").lower()],
        "dc": int(head.group("dc")),
        "on_fail": rows,
    }
    area = parse_save_area(text)
    if area is not None:
        action_row["area"] = area
    sized = _SAVE_TARGET_SIZE_RE.search(target_scope)
    if sized is not None:
        action_row["max_target_size"] = sized.group("size").lower()
    ranged = _SAVE_TARGET_RANGE_RE.search(target_scope)
    if ranged is not None:
        action_row["range_ft"] = int(ranged.group("range"))
    if _SAVE_TARGET_SIGHT_RE.search(target_scope):
        action_row["requires_sight"] = True
    if required_conditions:
        action_row["requires_target_conditions"] = required_conditions
    _attach_save_action_usage(action, text, action_row)
    return action_row


def _attach_save_action_usage(action: dict, text: str, row: dict) -> None:
    """Attach Recharge / per-day usage to one parsed save action."""

    structured = action.get("usage_limits")
    if isinstance(structured, dict) and structured.get("type"):
        kind = str(structured["type"])
        param = int(structured.get("param") or 0)
        if kind in {"RECHARGE_ON_ROLL", "RECHARGE"} and param:
            row["usage_limits"] = {"recharge": {"from": param, "to": 6}}
            return
        if kind == "PER_DAY" and param:
            row["usage_limits"] = {"per_day": param}
            return
    usage = _USAGE_RE.search(text)
    per_day = _USAGE_PER_DAY_RE.search(text)
    if usage is not None:
        start = int(usage.group("from"))
        end = int(usage.group("to") or 6)
        row["usage_limits"] = {"recharge": {"from": start, "to": max(start, end)}}
    elif per_day is not None:
        row["usage_limits"] = {"per_day": int(per_day.group("count"))}


_SPELLCASTING_ABILITY_RE = re.compile(
    r"using (?P<ability>[A-Za-z]+) as (?:the )?spellcasting ability",
)
_SPELLCASTING_DC_RE = re.compile(r"spell save DC (?P<dc>\d+)")
_SPELLCASTING_ATTACK_RE = re.compile(r"\+(?P<bonus>\d+) to hit with spell attacks")
_SPELLCASTING_BUCKET_RE = re.compile(r"^-\s*\*\*(?P<label>[^*]+):\*\*\s*(?P<names>.*)$")
_SPELLCASTING_PER_DAY_RE = re.compile(r"^(?P<count>\d+)/Day(?P<each> Each)?$")
_SPELLCASTING_NO_COMPONENTS_RE = re.compile(r"requiring no spell components", re.IGNORECASE)

_SPELL_IDS: set[str] | None = None


def _spell_ids() -> set[str]:
    """Spell ids from the committed catalog (lazy: unit tests may not run main)."""

    global _SPELL_IDS
    if _SPELL_IDS is None:
        payload = json.loads(SPELLS_PATH.read_text(encoding="utf-8"))
        _SPELL_IDS = {
            str(row.get("id") or "") for row in payload.get("spells") or []
            if isinstance(row, dict)
        }
    return _SPELL_IDS


def _spell_id_from_name(name: str) -> str:
    text = name.strip().lower().replace("’", "'").replace("'", "")
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def parse_spellcasting_action(action: dict) -> dict | None:
    """The primary ``Spellcasting`` action (MC-S0), or ``None`` if unreadable.

    The 2024 template is one header line (ability, optional save DC / attack
    bonus, component phrase) plus ``- **<bucket>:** a, b, c`` lines.  Every
    step fails closed: an unknown bucket, an unknown spell id, or a non-empty
    line that is not a bucket makes the whole action a gap rather than a
    partial list.
    """

    if str(action.get("action_type") or "ACTION") != "ACTION":
        return None
    if str(action.get("name") or "").strip().lower() != "spellcasting":
        return None
    lines = [line.strip() for line in str(action.get("desc") or "").splitlines()]
    lines = [line for line in lines if line]
    if len(lines) < 2:
        return None
    header = lines[0]
    if "casts one of the following spells," not in header:
        return None
    ability_match = _SPELLCASTING_ABILITY_RE.search(header)
    if ability_match is None:
        return None
    ability = _ABILITIES.get(ability_match.group("ability").lower())
    if ability is None:
        return None
    row: dict = {
        "id": "spellcasting", "kind": "spellcasting", "cost": "action",
        "ability": ability,
        "requires_components": not _SPELLCASTING_NO_COMPONENTS_RE.search(header),
    }
    dc = _SPELLCASTING_DC_RE.search(header)
    if dc is not None:
        row["save_dc"] = int(dc.group("dc"))
    attack = _SPELLCASTING_ATTACK_RE.search(header)
    if attack is not None:
        row["attack_bonus"] = int(attack.group("bonus"))
    known = _spell_ids()
    spells: list[dict] = []
    seen: set[str] = set()
    for line in lines[1:]:
        bucket = _SPELLCASTING_BUCKET_RE.match(line)
        if bucket is None:
            return None
        label = bucket.group("label").strip()
        per_day: int | None
        each = False
        if label == "At Will":
            per_day = None
        else:
            count = _SPELLCASTING_PER_DAY_RE.match(label)
            if count is None:
                return None
            per_day = int(count.group("count"))
            each = bool(count.group("each"))
        raw_names = bucket.group("names").strip()
        # An empty bucket is legal (oni prints "**At Will:**" with no spells).
        names = (
            [name.strip().strip(" .;") for name in raw_names.split(",")]
            if raw_names else []
        )
        if any(not name for name in names):
            return None
        if per_day is not None and not each and len(names) > 1:
            # "1/Day: Command, Bless" is one shared daily pool, not one use
            # each.  The per-spell usage ledger would grant N uses instead of
            # one pool, so an un-"Each" multi-spell bucket is a gap, not data.
            return None
        for name in names:
            spell_id = _spell_id_from_name(name)
            if not spell_id or spell_id not in known or spell_id in seen:
                return None
            seen.add(spell_id)
            entry: dict = {"spell": spell_id}
            if per_day is not None:
                entry["usage_limits"] = {"per_day": per_day}
            spells.append(entry)
    if not spells:
        return None
    row["spells"] = spells
    return row


_NAMED_CASTS_RE = re.compile(
    r"^The [A-Za-z][A-Za-z' -]{0,40}? casts\s+(?P<rest>.+)$",
    re.IGNORECASE | re.DOTALL,
)
_NAMED_SAME_ABILITY_RE = re.compile(
    r"using the same spellcasting ability as Spellcasting(?P<suffix>.*)$",
    re.IGNORECASE | re.DOTALL,
)
_NAMED_INLINE_ABILITY_RE = re.compile(
    r"using (?P<ability>[A-Za-z]+) as (?:the )?spellcasting ability(?P<suffix>.*)$",
    re.IGNORECASE | re.DOTALL,
)
_NAMED_SAME_SUFFIX_RE = re.compile(r"^\s*\.?\s*$")
_NAMED_INLINE_SUFFIX_RE = re.compile(
    r"^\s*(?:\(\s*spell save DC \d+"
    r"(?:\s*,\s*[+-]?\d+ to hit with spell attacks)?\s*\))?\s*\.?\s*$",
    re.IGNORECASE,
)
_NAMED_LEVEL_RE = re.compile(r"\s*\(level (?P<level>\d+) version\)", re.IGNORECASE)
_NAMED_TARGET_RE = re.compile(
    r"\s+on (?:itself|that creature|one creature|a creature|the target)\s*$",
    re.IGNORECASE,
)
_NAMED_SPELL_SPLIT_RE = re.compile(r"\s*(?:,\s*or\s+|,\s*|\s+or\s+)\s*", re.IGNORECASE)


def parse_named_spellcasting_action(action: dict, primary: dict | None) -> dict | None:
    """MC-S4: a separate named action that casts one or more fixed spells.

    The action prints ``casts <spell list> [on itself], [requiring no spell
    components and] using <ability> as the spellcasting ability`` or
    ``using the same spellcasting ability as Spellcasting``.  The numbers in
    the latter case are copied from the same creature's primary Spellcasting
    row so the data stays self-contained.  Anything unreadable fails closed.
    """

    action_type = str(action.get("action_type") or "ACTION").upper()
    if action_type not in {"ACTION", "BONUS_ACTION"}:
        return None
    name = str(action.get("name") or "").strip()
    if not name or name.lower() in {"spellcasting", "multiattack"}:
        return None
    desc = str(action.get("desc") or "").strip()
    cast = _NAMED_CASTS_RE.fullmatch(desc)
    if cast is None:
        return None
    tail = cast.group("rest")
    same = _NAMED_SAME_ABILITY_RE.search(tail)
    inline = _NAMED_INLINE_ABILITY_RE.search(tail)
    ability_match = same or inline
    if ability_match is None:
        return None
    suffix = str(ability_match.group("suffix") or "")
    if same is not None:
        if _NAMED_SAME_SUFFIX_RE.fullmatch(suffix) is None:
            return None
    elif _NAMED_INLINE_SUFFIX_RE.fullmatch(suffix) is None:
        return None
    before = tail[:ability_match.start()]
    for marker in (", requiring", " requiring", ", and requiring"):
        pos = before.lower().find(marker)
        if pos >= 0:
            before = before[:pos]
    before = before.strip().rstrip(",").strip()
    target_scope = None
    target_hit = _NAMED_TARGET_RE.search(before)
    if target_hit is not None:
        if target_hit.group(0).strip().lower().endswith("itself"):
            target_scope = "self"
        before = before[:target_hit.start()].strip().rstrip(",").strip()
    before = re.sub(r",?\s+and\s*$", "", before, flags=re.IGNORECASE).strip()
    if not before:
        return None
    tokens = [
        token.strip()
        for token in _NAMED_SPELL_SPLIT_RE.split(before)
        if token.strip()
    ]
    if not tokens:
        return None
    known = _spell_ids()
    spells: list[dict] = []
    seen: set[str] = set()
    for raw in tokens:
        token = raw.strip()
        slot_level = None
        level_match = _NAMED_LEVEL_RE.search(token)
        if level_match is not None:
            slot_level = int(level_match.group("level"))
            if not 1 <= slot_level <= 9:
                return None
            token = (token[:level_match.start()] + token[level_match.end():]).strip()
        if token.lower().startswith("the "):
            token = token[4:].strip()
        if token.lower().endswith(" spell"):
            token = token[:-6].strip()
        if not token or "(" in token or ")" in token:
            return None
        spell_id = _spell_id_from_name(token)
        if not spell_id or spell_id not in known or spell_id in seen:
            return None
        seen.add(spell_id)
        entry: dict = {"spell": spell_id}
        if slot_level is not None:
            entry["slot_level"] = slot_level
        if target_scope:
            entry["target_scope"] = target_scope
        spells.append(entry)
    if same is not None:
        if primary is None:
            return None
        ability = primary.get("ability")
        save_dc = primary.get("save_dc")
        attack_bonus = primary.get("attack_bonus")
    else:
        ability = _ABILITIES.get(str(inline.group("ability") or "").lower())
        if ability is None:
            return None
        header = tail[ability_match.start():]
        dc_match = _SPELLCASTING_DC_RE.search(header)
        save_dc = int(dc_match.group("dc")) if dc_match is not None else None
        attack_match = _SPELLCASTING_ATTACK_RE.search(header)
        attack_bonus = (
            int(attack_match.group("bonus")) if attack_match is not None else None
        )
    row: dict = {
        "id": (
            re.sub(r"[^a-z0-9]+", "-", name.lower().replace("'", "")).strip("-")
            or "spell"
        ),
        "kind": "spellcasting",
        "cost": "bonus_action" if action_type == "BONUS_ACTION" else "action",
        "ability": ability,
        "requires_components": not re.search(
            r"requiring no spell components", desc, re.IGNORECASE,
        ),
        "spells": spells,
    }
    if save_dc is not None:
        row["save_dc"] = int(save_dc)
    if attack_bonus is not None:
        row["attack_bonus"] = int(attack_bonus)
    limits = action.get("usage_limits")
    if isinstance(limits, dict) and limits.get("type"):
        limit_kind = str(limits["type"]).upper()
        param = int(limits.get("param") or 0)
        if limit_kind in {"RECHARGE_ON_ROLL", "RECHARGE"} and param:
            row["usage_limits"] = {"recharge": {"from": param, "to": 6}}
        elif limit_kind == "PER_DAY" and param:
            row["usage_limits"] = {"per_day": param}
    return row


def map_actions(
    actions: list[dict], attacks: list[dict], record_size: str = "",
) -> list[dict]:
    """The stat block's ``actions[]``: Multiattack and save-based actions.

    两遍：先把豁免型动作编好号，再解析 Multiattack——后者可以引用同一档案里
    靠后声明的动作（S0-MM8f 的 action part），一遍扫过去时它还看不到。
    """

    by_index: dict[int, dict] = {}
    save_actions: list[dict] = []
    spellcasting_actions: list[dict] = []
    form_actions: list[dict] = []
    move_actions: list[dict] = []
    convert_actions: list[dict] = []
    swallow_actions: list[dict] = []
    teleport_actions: list[dict] = []
    rampage_actions: list[dict] = []
    primary_spellcasting = next(
        (
            parsed
            for item in actions
            if str(item.get("name") or "").strip().lower() == "spellcasting"
            and (parsed := parse_spellcasting_action(item)) is not None
        ),
        None,
    )
    for index, action in enumerate(actions):
        action_type = str(action.get("action_type") or "ACTION")
        # S0-MM9A：`BONUS_ACTION` 里凡是能解析成"一次豁免 + 结果行"的，就是
        # 同一种动作、只是花另一个池——成本写进声明，不另立 kind。
        if action_type not in {"ACTION", "BONUS_ACTION"}:
            continue
        if str(action.get("name") or "").strip().lower() == "multiattack":
            continue
        if str(action.get("name") or "").strip().lower() == "spellcasting":
            parsed_spellcasting = parse_spellcasting_action(action)
            if parsed_spellcasting is not None:
                by_index[index] = parsed_spellcasting
                spellcasting_actions.append(parsed_spellcasting)
            continue
        named_spellcasting = parse_named_spellcasting_action(action, primary_spellcasting)
        if named_spellcasting is not None:
            by_index[index] = named_spellcasting
            spellcasting_actions.append(named_spellcasting)
            continue
        if str(action.get("name") or "").strip().lower() == "swallow":
            parsed_swallow = parse_swallow_action(action, attacks)
            if parsed_swallow is not None:
                if action_type == "BONUS_ACTION":
                    parsed_swallow["cost"] = "bonus_action"
                parsed_swallow["id"] = f"swallow-{len(swallow_actions)}"
                swallow_actions.append(parsed_swallow)
                by_index[index] = parsed_swallow
                continue
        teleport_action = parse_teleport_action(action)
        if teleport_action is not None:
            teleport_action["id"] = f"teleport-{len(teleport_actions)}"
            teleport_actions.append(teleport_action)
            by_index[index] = teleport_action
            continue
        rampage_action = parse_rampage_action(action, attacks)
        if rampage_action is not None:
            rampage_action["id"] = f"rampage-{len(rampage_actions)}"
            rampage_actions.append(rampage_action)
            by_index[index] = rampage_action
            continue
        if action_type == "BONUS_ACTION":
            # 形态优先：Shape-Shift 的正文里没有豁免，不会被误判成存档动作，
            # 但把顺序写死能让"两种都像"的情况有唯一答案。
            form_action = parse_shape_shift(action, str(record_size or ""))
            if form_action is not None:
                form_action["id"] = f"form-{len(form_actions)}"
                form_actions.append(form_action)
                by_index[index] = form_action
                continue
        if action_type == "BONUS_ACTION":
            convert_action = parse_convert_action(action)
            if convert_action is not None:
                convert_action["id"] = f"convert-{len(convert_actions)}"
                convert_actions.append(convert_action)
                by_index[index] = convert_action
                continue
        if action_type == "BONUS_ACTION":
            move_action = parse_move_grant(action)
            if move_action is not None:
                move_action["id"] = f"move-{len(move_actions)}"
                move_actions.append(move_action)
                by_index[index] = move_action
                continue
        parsed = parse_save_action(action)
        if parsed is None:
            continue
        if action_type == "BONUS_ACTION":
            # 附赠动作里有一类"先移动、再对路过的每个生物结算"：Trampling
            # Charge 就是。它的一半是位移，目标集合又是"路上进过谁"——我们既
            # 不算路径也不选目标，只取后半段等于把一半原文吞掉。判定在
            # `bonus_action_maps_to_save` 里，与账本共用。
            if not bonus_action_maps_to_save(action):
                continue
            parsed["cost"] = "bonus_action"
        parsed["id"] = f"save-{len(save_actions)}"
        save_actions.append(parsed)
        by_index[index] = parsed
    for index, action in enumerate(actions):
        if str(action.get("action_type") or "ACTION") != "ACTION":
            continue
        if str(action.get("name") or "").strip().lower() != "multiattack":
            continue
        parsed = parse_multiattack(
            action, attacks, [*save_actions, *spellcasting_actions],
        )
        if parsed is not None:
            by_index[index] = parsed
    # 输出按档案里的声明顺序，不按"先动作后连击"：顺序也是数据的一部分，
    # 界面按它排列动作。
    ordered = [by_index[index] for index in sorted(by_index)]
    resolve_only_in_forms(ordered)
    # S0-MM11A：每一行都带印刷名与原文。原文是 stat block 的事实，GM 叙述与
    # 界面展示都要它；统一在这里补，比在七八个解析分支里各补一次可靠。
    for index, row in by_index.items():
        source = actions[index]
        _put_text(row, "name", source.get("name"))
        _put_text(row, "description", source.get("desc"))
    return ordered


#: S0-MM11A / S0-MM13：只声明不结算的特质。与
#: `combat/primitives.PASSIVE_TRAITS` 同一份名单——导入器是独立脚本、不 import
#: 规则集代码，所以这里重复一份，并用测试把两者铐住。
#: 战斗里可观察、但引擎目前只声明不结算的子集，与 combat/primitives.py 同步。
UNSETTLED_PASSIVE_TRAITS = frozenset({
    "immutable_form", "air_form", "fire_form", "vampire_weakness",
})
PASSIVE_TRAITS = frozenset({
    "hold_breath", "illumination", "sunlight_sensitivity", "web_walker",
    # S0-MM13：地形/移动/体型。
    "tunneler", "standing_leap", "running_leap", "jumper", "beast_of_burden",
    "earth_glide", "air_form", "fire_form", "compression", "ice_walk",
    "limited_amphibiousness", "siege_monster", "water_susceptibility",
    # S0-MM13：感官/社交/背景。
    "speak_with_beasts_and_plants", "sense_magic", "training",
    "shielded_mind", "telepathic_bond", "treasure_sense", "iron_scent",
    "draconic_origin", "confer_fire_resistance", "ethereal_sight",
    "shark_telepathy", "vampiric_connection", "mimicry", "soul_bag",
    "vampire_weakness", "troll_spawn",
    # S0-MM13：变形/复原说明。
    "immutable_form", "diabolical_restoration", "demonic_restoration",
    "eldritch_restoration", "exalted_restoration", "elemental_restoration",
    "fiendish_restoration", "hellish_restoration",
})


def _put_text(row: dict, field: str, value: object) -> None:
    """Only emit printed text when the feed actually printed something."""

    text = str(value).strip() if value is not None else ""
    if text:
        row[field] = text
#: "can hold its breath for 15 minutes"，也有按小时印的（Crocodile 是 "for 1 hour"）。
_HOLD_BREATH_RE = re.compile(
    r"hold its breath for (?:(?P<minutes>\d+) minute|(?P<hours>\d+) hour)",
    re.IGNORECASE,
)

_TRAIT_IDS = {
    "magic resistance": "magic_resistance",
    "amphibious": "amphibious",
    "legendary resistance": "legendary_resistance",
    "pack tactics": "pack_tactics",
    "spider climb": "spider_climb",
    "water breathing": "water_breathing",
    "flyby": "flyby",
    "amorphous": "amorphous",
    # S0-MM10C：群体共享格子 + 不能回血。特质的形状是名字映射，不解析正文。
    "swarm": "swarm",
    # S0-MM11A：只声明不结算的四个特质。
    "web walker": "web_walker",
    # S0-MM11A：只声明不结算的四个特质。
    "sunlight sensitivity": "sunlight_sensitivity",
    # S0-MM11A：只声明不结算的四个特质。
    "illumination": "illumination",
    # S0-MM11A：只声明不结算的四个特质。
    "hold breath": "hold_breath",
    # S0-MM13：37 个只声明不结算的特质（印刷名小写后精确匹配）。
    "tunneler": "tunneler",
    "standing leap": "standing_leap",
    "running leap": "running_leap",
    "jumper": "jumper",
    "beast of burden": "beast_of_burden",
    "earth glide": "earth_glide",
    "air form": "air_form",
    "fire form": "fire_form",
    "compression": "compression",
    "ice walk": "ice_walk",
    "limited amphibiousness": "limited_amphibiousness",
    "siege monster": "siege_monster",
    "water susceptibility": "water_susceptibility",
    "speak with beasts and plants": "speak_with_beasts_and_plants",
    "sense magic": "sense_magic",
    "training": "training",
    "shielded mind": "shielded_mind",
    "telepathic bond": "telepathic_bond",
    "treasure sense": "treasure_sense",
    "iron scent": "iron_scent",
    "draconic origin": "draconic_origin",
    "confer fire resistance": "confer_fire_resistance",
    "ethereal sight": "ethereal_sight",
    "shark telepathy": "shark_telepathy",
    "vampiric connection": "vampiric_connection",
    "mimicry": "mimicry",
    "soul bag": "soul_bag",
    "vampire weakness": "vampire_weakness",
    "troll spawn": "troll_spawn",
    "immutable form": "immutable_form",
    "diabolical restoration": "diabolical_restoration",
    "demonic restoration": "demonic_restoration",
    "eldritch restoration": "eldritch_restoration",
    "exalted restoration": "exalted_restoration",
    "elemental restoration": "elemental_restoration",
    "fiendish restoration": "fiendish_restoration",
    "hellish restoration": "hellish_restoration",
}
_LEGENDARY_USES_RE = re.compile(r"\((?P<count>\d)/(?:Day|day)")
_LEGENDARY_LAIR_USES_RE = re.compile(
    r"or (?P<count>\d)/Day in Lair", re.IGNORECASE,
)
#: "…has the Poisoned condition." 后面没有期限词：规则上它没有时限，
#: 而引擎只有按遭遇的兜底。记成缺口，而不是悄悄填一个凑合的期限。
_NO_STATED_DURATION = re.compile(r"has the \w+ condition\.(?! until)", re.IGNORECASE)
#: 传奇抗性的巢穴变体："(3/Day, or 4/Day in Lair)"。
_LAIR_VARIANT = re.compile(r"/Day,? or \d/Day in Lair")
#: 描述里声称了一个区域（"each creature/enemy in a …"）。与 ``_SAVE_AREA_RE``
#: 成对使用：后者能读出来的话就不算缺口，读不出来就是缺口。
_CLAIMS_AN_AREA = re.compile(r"each (?:creature|enemy) (?:in|within) ", re.IGNORECASE)
#: 描述里"还有一个效果没被读出来"的线索。只用于判定缺口，不参与映射。
#: "the target is Bloodied" 是**判定前提**（Blood Hawk 的血腥伤害），不是施加
#: 的效果，所以 "the target is/has the " 后面必须紧跟一个条件名。
_CLAIMS_A_RIDER = re.compile(
    r"the target (?:is |has the )(?:" + "|".join(sorted(CONDITION_CODES_PATTERN))
    + r")\b|and the target |knocked |grappled |restrained |prone",
    re.IGNORECASE,
)


#: S0-MM6：能映射的反应只有 Parry，且它只加熟练加值。
_REACTION_KINDS = {"parry": "ac_bonus"}
#: Parry 的加值：原文印的就是数字（"adds 2 to its AC against that attack"）。
#: 照抄，不从熟练加值推算——七只的印刷值恰好都等于 PB，但那是巧合。
_PARRY_BONUS_RE = re.compile(r"adds (?P<bonus>\d+) to its AC against")


def map_reactions(actions: list[dict]) -> list[dict]:
    """Stat-block reactions this slice can settle.  Everything else stays a gap."""

    produced: list[dict] = []
    for action in actions:
        if str(action.get("action_type") or "").upper() != "REACTION":
            continue
        name = str(action.get("name") or "").strip().lower()
        kind = _REACTION_KINDS.get(name)
        if kind is None:
            continue
        bonus = _PARRY_BONUS_RE.search(str(action.get("desc") or ""))
        if bonus is None:
            # 名字叫 Parry 却没印数字（Black Pudding 的 "Parry" 其实是分裂）：
            # 那不是这条反应，映射不了。
            continue
        reaction_row = {
            "id": name.replace(" ", "_"), "kind": kind, "bonus": int(bonus.group("bonus")),
        }
        _put_text(reaction_row, "name", action.get("name"))
        _put_text(reaction_row, "description", action.get("desc"))
        produced.append(reaction_row)
    return produced


#: S0-MM13：CR≤5 特质缺口里能落到既有 `ability_rules` 契约的几条。这些特质不进
#: `traits[]`/闭集，而是从印刷原文解析成自定义规则行（带 name/text，无 trait_id），
#: 展示走 `custom_traits`。解析不完整一律返回 []，留给缺口账本继续记着。
_TRAIT_DAMAGE_TYPES = frozenset({
    "acid", "bludgeoning", "cold", "fire", "force", "lightning", "necrotic",
    "piercing", "poison", "psychic", "radiant", "slashing", "thunder",
})
_AGILE_TEXT_RE = re.compile(
    r"^The .+? doesn't provoke (?:an? )?Opportunity Attacks? when it moves out "
    r"of an enemy's reach\.$",
)
_DEATH_BURST_RE = re.compile(
    r"^The .+? explodes when it dies\. "
    r"(?P<ability>Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma) "
    r"Saving Throw: DC (?P<dc>\d+), each creature in a (?P<radius>\d+)-foot "
    r"Emanation originating from the .+?\. "
    r"Failure: \d+ \((?P<dice>\d+d\d+)\) (?P<damage_type>[A-Za-z]+) damage\. "
    r"Success: Half damage\.$",
)
_UNDEAD_FORTITUDE_RE = re.compile(
    r"^If damage reduces the .+? to 0 Hit Points, it makes a "
    r"(?P<ability>Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma) "
    r"saving throw \(DC (?P<base>\d+) plus the damage taken\) unless the damage "
    r"is (?P<excluded>[A-Za-z]+) or from a Critical Hit\. On a successful save, "
    r"the .+? drops to 1 Hit Point instead\.$",
)
_BLOODIED_FURY_RE = re.compile(
    r"^(?:While Bloodied, the .+? has Advantage on (?:(?:melee|ranged) )?attack "
    r"rolls\.|The .+? has Advantage on (?:(?:melee|ranged) )?attack rolls while "
    r"it is Bloodied\.)$",
)
_BLOODIED_FRENZY_RE = re.compile(
    r"^(?:While Bloodied, the .+? has Advantage on attack rolls and saving "
    r"throws\.|The .+? has Advantage on attack rolls and saving throws while it "
    r"is Bloodied\.)$",
)


def parse_trait_ability_rules(trait: dict) -> list[dict]:
    """S0-MM13: turn the supported prose traits into ``ability_rules`` rows."""

    name = str(trait.get("name") or "").strip()
    desc = str(trait.get("desc") or "").strip()
    key = name.lower()
    if not desc:
        return []
    if key == "agile":
        if _AGILE_TEXT_RE.fullmatch(desc) is None:
            return []
        return [{
            "id": "agile", "name": name, "text": desc, "trigger": "passive",
            "effects": [{"modifier": {"opportunity_attacks": "none"}}],
        }]
    if key == "death burst":
        matched = _DEATH_BURST_RE.fullmatch(desc)
        if matched is None:
            return []
        ability = _ABILITIES.get(matched.group("ability").lower())
        dc = int(matched.group("dc"))
        radius = int(matched.group("radius"))
        damage_type = matched.group("damage_type").lower()
        if (
            ability is None
            or not 1 <= dc <= 30
            or not 5 <= radius <= 30
            or damage_type not in _TRAIT_DAMAGE_TYPES
        ):
            return []
        return [{
            "id": "death_burst", "name": name, "text": desc,
            "trigger": "on_death", "targets": {"within_ft": radius},
            "effects": [{
                "gate": {"save": {"ability": ability, "dc": dc}},
                "damage": {
                    "dice": matched.group("dice"), "type": damage_type,
                    "half_on_success": True,
                },
            }],
        }]
    if key == "undead fortitude":
        matched = _UNDEAD_FORTITUDE_RE.fullmatch(desc)
        if matched is None:
            return []
        ability = _ABILITIES.get(matched.group("ability").lower())
        excluded = matched.group("excluded").lower()
        base = int(matched.group("base"))
        if (
            ability is None
            or excluded not in _TRAIT_DAMAGE_TYPES
            or not 0 <= base <= 30
        ):
            return []
        return [{
            "id": "undead_fortitude", "name": name, "text": desc,
            "trigger": "on_reduced_to_0",
            "when": {
                "damage_type_not": [excluded], "not_from_critical": True,
            },
            "effects": [{
                "gate": {"save": {"ability": ability, "dc": {
                    "base": base, "plus_damage_taken": True,
                }}},
                "revive": {},
            }],
        }]
    if key == "bloodied fury":
        if _BLOODIED_FURY_RE.fullmatch(desc) is None:
            return []
        when = {"roll": "attack", "requires": ["bloodied"]}
        lowered = desc.lower()
        if "melee attack rolls" in lowered:
            when["attack_kind"] = "melee"
        elif "ranged attack rolls" in lowered:
            when["attack_kind"] = "ranged"
        return [{
            "id": "bloodied_fury", "name": name, "text": desc,
            "trigger": "passive",
            "when": when,
            "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
        }]
    if key == "bloodied frenzy":
        if _BLOODIED_FRENZY_RE.fullmatch(desc) is None:
            return []
        return [
            {
                "id": f"bloodied_frenzy_{surface}", "name": name, "text": desc,
                "trigger": "passive",
                "when": {"roll": roll, "requires": ["bloodied"]},
                "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
            }
            for surface, roll in (("attack", "attack"), ("save", "save"))
        ]
    return []


def map_traits(record_traits: list[dict]) -> list[dict]:
    """The supported traits, by closed id.

    Every other trait in the feed is left out on purpose: a trait the engine
    cannot settle would load and then do nothing, which is worse than a trait
    the catalog never claimed.
    """

    produced: list[dict] = []
    seen: set[str] = set()
    for trait in record_traits or []:
        name = str(trait.get("name") or "").strip().lower()
        if name.startswith("legendary resistance"):
            # 真实 feed 把次数写在印刷名里：``Legendary Resistance (3/Day)``。
            # 按前缀识别，次数从名字或正文读；读不出用默认 3。
            trait_id = "legendary_resistance"
        else:
            trait_id = _TRAIT_IDS.get(name)
        if trait_id is None or trait_id in seen:
            continue
        row: dict = {"id": trait_id}
        # S0-MM11A：印刷名 + 原文。`settles` 只在被动特质上写，值必须与闭集一致。
        _put_text(row, "name", trait.get("name"))
        _put_text(row, "text", trait.get("desc"))
        if trait_id in PASSIVE_TRAITS:
            row["settles"] = False
        if trait_id == "hold_breath":
            held = _HOLD_BREATH_RE.search(str(trait.get("desc") or ""))
            # 读不出时长就整条不收：一条"能憋气但不知多久"的特质没有内容。
            if held is None:
                continue
            # 统一换算成分钟：下游只认一个单位，免得"小时"和"分钟"各写一遍。
            row["params"] = {"minutes": (
                int(held.group("minutes")) if held.group("minutes")
                else int(held.group("hours")) * 60
            )}
        if trait_id == "legendary_resistance":
            printed = f"{trait.get('name') or ''} {trait.get('desc') or ''}"
            uses = _LEGENDARY_USES_RE.search(printed)
            per_day = int(uses.group("count")) if uses else 3
            if not 1 <= per_day <= 6:
                continue
            params = {"per_day": per_day}
            if re.search(r"in\s+lair", printed, re.IGNORECASE):
                lair = _LEGENDARY_LAIR_USES_RE.search(printed)
                if lair is None:
                    continue
                lair_per_day = int(lair.group("count"))
                if not 1 <= per_day <= lair_per_day <= 6:
                    continue
                params["lair_per_day"] = lair_per_day
            row["params"] = params
        seen.add(trait_id)
        produced.append(row)
    return produced


#: 2024 SRD 5.2.1 p344-364：每只传奇生物每轮可用的传奇动作次数（基础值，
#: 非巢穴）。对官方 PDF 逐只核对后显式列出 30 项；open5e 不返回这个字段，
#: 也不猜默认 3。巢穴中的 ``(4 in Lair)`` 变体不在本线（GAP-109）。
LEGENDARY_ACTION_USES: dict[str, int] = {
    "srd-2024_unicorn": 3, "srd-2024_aboleth": 3, "srd-2024_sphinx-of-lore": 3,
    "srd-2024_adult-brass-dragon": 3, "srd-2024_adult-white-dragon": 3,
    "srd-2024_vampire": 3, "srd-2024_adult-black-dragon": 3,
    "srd-2024_adult-copper-dragon": 3, "srd-2024_adult-bronze-dragon": 3,
    "srd-2024_adult-green-dragon": 3, "srd-2024_mummy-lord": 3,
    "srd-2024_adult-blue-dragon": 3, "srd-2024_adult-silver-dragon": 3,
    "srd-2024_adult-gold-dragon": 3, "srd-2024_adult-red-dragon": 3,
    "srd-2024_sphinx-of-valor": 3, "srd-2024_ancient-brass-dragon": 3,
    "srd-2024_ancient-white-dragon": 3, "srd-2024_ancient-black-dragon": 3,
    "srd-2024_ancient-copper-dragon": 3, "srd-2024_lich": 3,
    "srd-2024_solar": 3, "srd-2024_ancient-bronze-dragon": 3,
    "srd-2024_ancient-green-dragon": 3, "srd-2024_ancient-blue-dragon": 3,
    "srd-2024_ancient-silver-dragon": 3, "srd-2024_kraken": 3,
    "srd-2024_ancient-gold-dragon": 3, "srd-2024_ancient-red-dragon": 3,
    "srd-2024_tarrasque": 3,
}
#: 41/82 选项带"直到自己下回合开始前不能再次使用"锁。19 条以
#: ``Failure or Success:`` 开头（存进 description 的原文照留，解析前连前缀剥掉）。
OPTION_LOCK_RE = re.compile(
    r"(?:Failure or Success:\s*)?The [^.]*? can't take this action again "
    r"until the start of its next turn\.?\s*$"
)
_LA_MOVE_PREFIX_RE = re.compile(
    r"^The (?P<owner>[a-z']+) (?:can )?(?:move|moves) up to half its Speed"
    r"(?P<no_oa> without provoking Opportunity Attacks)?, "
    r"and it makes one (?P<names>.+?) attack\.$"
)
_LA_TELEPORT_PREFIX_RE = re.compile(
    r"^The (?P<owner>[a-z']+) can teleport up to (?P<ft>\d+) feet "
    r"to an unoccupied space it can see, and it makes one (?P<names>.+?) attack\.$"
)
_LA_PLAIN_ATTACK_RE = re.compile(
    r"^The (?P<owner>[a-z']+) makes one (?P<names>.+?) attack\.$"
)
_LA_CAST_SPELLCASTING_RE = re.compile(
    r"^The (?P<owner>[a-z']+) uses Spellcasting to cast "
    r"(?P<spell>[A-Z][A-Za-z' -]+?)(?: \(level (?P<level>\d+) version\))?"
    r"(?: on itself)?\.$"
)
_LA_CAST_SAME_ABILITY_RE = re.compile(
    r"^The (?P<owner>[a-z']+) casts (?P<spell>[A-Z][A-Za-z' -]+?)"
    r"(?: \(level (?P<level>\d+) version\))?, "
    r"using the same spellcasting ability as Spellcasting\.$"
)
_LA_CAST_INLINE_RE = re.compile(
    r"^The (?P<owner>[a-z']+) casts (?P<spell>[A-Z][A-Za-z' -]+?)"
    r"(?: \(level (?P<level>\d+) version\))?, "
    r"requiring no (?P<components>Material|spell) components and using "
    r"(?P<ability>[A-Za-z]+) as the spellcasting ability "
    r"\(spell save DC (?P<dc>\d+)(?:, \+(?P<attack_bonus>\d+) to hit with spell attacks)?\)\.$"
)
#: 传奇豁免选项的"完整消费"模板（S0 核对版）：只有整套文本都被现有
#: parse_save_action 与 validate_save_action 表达时才产出 effect；复杂 rider
#: （速度/AC/推离/放逐/罚骰/专注劣势/目标过滤/传送等）一律 not_automated。
_LA_SAVE_FULL_RE = re.compile(
    r"^(?P<ability>Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma) "
    r"Saving Throw: DC (?P<dc>\d+), "
    r"(?:one creature the [a-z']+ can see within (?P<one_range>\d+) feet"
    r"|each creature in a (?P<size>\d+)-foot-radius Sphere"
    r"(?: \[Area of Effect\]\|XPHB\|Sphere)? centered on a point the [a-z']+ "
    r"can see within (?P<range>\d+) feet)"
    r"\. Failure: (?P<flat>\d+) \((?P<dice>\d+d\d+(?: \+ \d+)?)\) "
    r"(?P<damage_type>[A-Z][a-z]+) damage"
    r"(?:, and the target has the (?P<condition>[A-Z][a-z]+) condition "
    r"until the end of its next turn)?"
    r"\.(?: Success: (?P<success>Half damage(?: only)?|"
    r"\d+ \(\d+d\d+(?: \+ \d+)?\) [A-Z][a-z]+ damage)\.)?$"
)


def _legendary_attack_lookup(attacks: list[dict]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for attack in attacks:
        attack_id = str(attack.get("id") or "")
        if not attack_id:
            continue
        for raw in (str(attack.get("name") or ""), attack_id):
            key = " ".join(raw.lower().split())
            if key:
                lookup.setdefault(key, attack_id)
    return lookup


def _legendary_effect_from_attack(
    names: str, attacks: list[dict], displacement: dict | None,
) -> dict | None:
    parts = [part.strip() for part in names.split(" or ", 1)]
    if not parts or any(not part for part in parts):
        return None
    lookup = _legendary_attack_lookup(attacks)
    ids: list[str] = []
    for part in parts:
        attack_id = lookup.get(" ".join(part.lower().split()))
        if attack_id is None:
            return None
        if attack_id in ids:
            return None
        ids.append(attack_id)
    effect: dict = {"kind": "attack", "attack_ids": ids}
    if displacement is not None:
        effect["displacement"] = displacement
    return effect


def _legendary_complete_save_effect(work: str) -> dict | None:
    match = _LA_SAVE_FULL_RE.fullmatch(work)
    if match is None or "Saving Throw:" not in work:
        return None
    parsed = parse_save_action({
        "name": "Legendary Save", "desc": work, "action_type": "ACTION",
    })
    if parsed is None:
        return None
    if not _validated_legendary_save_declaration(parsed, "legendary save"):
        return None
    fail_rows = list(parsed.get("on_fail") or [])
    damage_rows = [row for row in fail_rows if "damage" in row]
    condition_rows = [row for row in fail_rows if "damage" not in row]
    if len(damage_rows) != 1:
        return None
    condition = match.group("condition")
    if condition is None:
        if condition_rows:
            return None
    elif len(condition_rows) != 1 or (
        condition_rows[0].get("condition") != condition.lower()
        or condition_rows[0].get("duration") != "target_turn_end"
    ):
        return None
    parts = damage_rows[0]["damage"]
    if len(parts) != 1:
        return None
    expected_dice = match.group("dice").replace(" ", "")
    if parts[0].get("dice") != expected_dice:
        return None
    area = parsed.get("area")
    if match.group("one_range") is not None:
        if area is not None or parsed.get("range_ft") != int(match.group("one_range")):
            return None
        if not parsed.get("requires_sight"):
            return None
    else:
        expected_area = {"shape": "sphere", "size_ft": int(match.group("size"))}
        if area != expected_area or parsed.get("range_ft") != int(match.group("range")):
            return None
        if not parsed.get("requires_sight"):
            return None
    success = match.group("success")
    success_rows = parsed.get("on_success")
    if success is None:
        if success_rows:
            return None
    elif not success_rows:
        return None
    elif success.startswith("Half damage"):
        pool = success_rows[0].get("damage") or [{}]
        if not (pool[0].get("half") or pool[0].get("dice") != expected_dice):
            return None
    else:
        expected = re.search(r"\((\d+d\d+(?: \+ \d+)?)\)", success)
        pool = success_rows[0].get("damage") or [{}]
        if expected is None or pool[0].get("dice") != expected.group(1).replace(" ", ""):
            return None
    if parsed.get("max_target_size") is not None:
        return None
    effect: dict = {"kind": "save_action"}
    for key in (
        "ability", "dc", "on_fail", "on_success", "area",
        "max_target_size", "range_ft", "requires_sight",
    ):
        if key in parsed and parsed[key] is not None:
            effect[key] = parsed[key]
    return effect


def _legendary_effect_from_spell(
    work: str, spellcasting: dict | None,
) -> dict | None:
    def casting_numbers(
        ability: str | None, save_dc: int | None, attack_bonus: int | None,
        requires_components: bool | None,
    ) -> dict | None:
        if ability is None:
            return None
        numbers: dict = {"ability": ability}
        if save_dc is not None:
            numbers["save_dc"] = save_dc
        if attack_bonus is not None:
            numbers["attack_bonus"] = attack_bonus
        if requires_components is not None:
            numbers["requires_components"] = requires_components
        return numbers

    match = _LA_CAST_SPELLCASTING_RE.fullmatch(work)
    if match is not None:
        if spellcasting is None:
            return None
        numbers = casting_numbers(
            spellcasting.get("ability"), spellcasting.get("save_dc"),
            spellcasting.get("attack_bonus"),
            spellcasting.get("requires_components"),
        )
    else:
        match = _LA_CAST_SAME_ABILITY_RE.fullmatch(work)
        if match is not None:
            if spellcasting is None:
                return None
            numbers = casting_numbers(
                spellcasting.get("ability"), spellcasting.get("save_dc"),
                spellcasting.get("attack_bonus"),
                spellcasting.get("requires_components"),
            )
        else:
            match = _LA_CAST_INLINE_RE.fullmatch(work)
            if match is None:
                return None
            ability = _ABILITIES.get(match.group("ability").lower())
            if ability is None:
                return None
            attack_bonus = match.group("attack_bonus")
            numbers = casting_numbers(
                ability, int(match.group("dc")),
                int(attack_bonus) if attack_bonus is not None else None,
                match.group("components") != "spell",
            )
    if numbers is None:
        return None
    slug = _spell_id_from_name(match.group("spell"))
    if not slug or slug not in _spell_ids():
        return None
    effect: dict = {"kind": "spellcasting", "spell": slug, **numbers}
    level = match.group("level")
    if level is not None:
        effect["slot_level"] = int(level)
    return effect


#: S0-MM14 C3：成年/古龙剩余的六类"豁免 + 骑手"传奇动作与 Cloaked Flight。
#: 每条都全文匹配——多一个词、少一个词都返回 None 留给账本记缺口，不靠
#: "看起来像"半截落地。骑手落成条件效果条目（`srd_combat_core.json` 的
#: `condition_effects`），结果行沿用 C1 的 v2 效果项方言。
_LA_RIDER_SAVE_HEAD = (
    r"(?P<ability>Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma) "
    r"Saving Throw: DC (?P<dc>\d+), "
)
_LA_SCORCHING_SANDS_RE = re.compile(
    _LA_RIDER_SAVE_HEAD
    + r"one creature the (?P<owner>[a-z']+) can see within (?P<range>\d+) feet\. "
    r"Failure: (?P<flat>\d+) \((?P<dice>\d+d\d+)\) Fire damage, and the target's "
    r"Speed is halved until the end of its next turn\."
)
_LA_FREEZING_BURST_RE = re.compile(
    _LA_RIDER_SAVE_HEAD
    + r"each creature in a (?P<size>\d+)-foot-radius Sphere "
    r"(?:\[Area of Effect\]\|XPHB\|Sphere )?centered on a point the (?P<owner>[a-z']+) "
    r"can see within (?P<range>\d+) feet\. Failure: (?P<flat>\d+) \((?P<dice>\d+d\d+)\) "
    r"Cold damage, and the target's Speed is 0 until the end of the target's next turn\."
)
_LA_CLOUD_OF_INSECTS_RE = re.compile(
    _LA_RIDER_SAVE_HEAD
    + r"one creature the (?P<owner>[a-z']+) can see within (?P<range>\d+) feet\. "
    r"Failure: (?P<flat>\d+) \((?P<dice>\d+d\d+)\) Poison damage, and the target has "
    r"Disadvantage on saving throws to maintain Concentration until the end of its next turn\."
)
_LA_GIGGLING_MAGIC_RE = re.compile(
    _LA_RIDER_SAVE_HEAD
    + r"one creature the (?P<owner>[a-z']+) can see within (?P<range>\d+) feet\. "
    r"Failure: (?P<flat>\d+) \((?P<dice>\d+d\d+)\) Psychic damage\. Until the end of its "
    r"next turn, the target rolls (?P<die>1d[68]) whenever it makes an ability check or "
    r"attack roll and subtracts the number rolled from the D20 Test\."
)
_LA_NOXIOUS_MIASMA_RE = re.compile(
    _LA_RIDER_SAVE_HEAD
    + r"each creature in a (?P<size>\d+)-foot-radius Sphere "
    r"(?:\[Area of Effect\]\|XPHB\|Sphere )?centered on a point the (?P<owner>[a-z']+) "
    r"can see within (?P<range>\d+) feet\. Failure: (?P<flat>\d+) \((?P<dice>\d+d\d+)\) "
    r"Poison damage, and the target takes a -2 penalty to AC until the end of its next turn\."
)
_LA_COLD_GALE_RE = re.compile(
    _LA_RIDER_SAVE_HEAD
    + r"each creature in a (?P<length>\d+)-foot-long, (?P<width>\d+)-foot-wide Line\. "
    r"Failure: (?P<flat>\d+) \((?P<dice>\d+d\d+)\) Cold damage, and the target is pushed "
    r"up to (?P<push>\d+) feet straight away from the (?P<owner>[a-z']+)\. "
    r"Success: Half damage only\."
)
_LA_CLOAKED_FLIGHT_RE = re.compile(
    r"The (?P<owner>[a-z']+) uses Spellcasting to cast (?P<spell>Invisibility) on itself, "
    r"and it can fly up to half its Fly Speed\."
)
_GIGGLING_CONDITIONS = {"1d6": "giggling_magic_d6", "1d8": "giggling_magic_d8"}


def _legendary_rider_damage_row(dice: str, damage_type: str) -> dict:
    return {"damage": [{"dice": dice, "type": damage_type}]}


def _legendary_rider_condition_row(code: str) -> dict:
    return {
        "condition": {"code": code},
        "lifetime": {"duration": "target_turn_end"},
    }


def _legendary_half_damage_row(dice: str, damage_type: str) -> dict:
    count, _, sides = dice.partition("d")
    n = int(count)
    if n % 2 == 0:
        pool = {"dice": f"{n // 2}d{sides}", "type": damage_type}
    else:
        pool = {"dice": dice, "type": damage_type, "half": True}
    return {"damage": [pool]}


def _validated_legendary_save_declaration(effect: dict, label: str) -> bool:
    """Run the catalog's save-action validator without swallowing import errors."""

    from src.rulesets.dnd2024.combat.primitives import CombatIntentError
    from src.rulesets.dnd2024.combat.validation_multiattack import validate_save_action
    try:
        validate_save_action(effect, label)
    except CombatIntentError:
        return False
    return True


def _validated_legendary_save(effect: dict) -> dict | None:
    if not _validated_legendary_save_declaration(effect, "legendary save"):
        return None
    return effect


def _legendary_dragon_rider_save_effect(work: str) -> dict | None:
    """Six "save + rider" dragon legendary actions, each full-text matched."""

    def base(match: re.Match[str], expected_ability: str) -> dict | None:
        ability = _ABILITIES.get(match.group("ability").lower())
        dc = int(match.group("dc"))
        if ability != expected_ability or not 1 <= dc <= 30:
            return None
        return {"kind": "save_action", "ability": ability, "dc": dc}

    match = _LA_SCORCHING_SANDS_RE.fullmatch(work)
    if match is not None:
        effect = base(match, "dex")
        range_ft = int(match.group("range"))
        if effect is None or not 5 <= range_ft <= 600:
            return None
        effect.update({
            "on_fail": [
                _legendary_rider_damage_row(match.group("dice"), "fire"),
                _legendary_rider_condition_row("scorching_sands"),
            ],
            "range_ft": range_ft,
            "requires_sight": True,
        })
        return _validated_legendary_save(effect)

    match = _LA_FREEZING_BURST_RE.fullmatch(work)
    if match is not None:
        effect = base(match, "con")
        size = int(match.group("size"))
        range_ft = int(match.group("range"))
        if effect is None or not 5 <= size <= 600 or not 5 <= range_ft <= 600:
            return None
        effect.update({
            "on_fail": [
                _legendary_rider_damage_row(match.group("dice"), "cold"),
                _legendary_rider_condition_row("freezing_burst"),
            ],
            "area": {"shape": "sphere", "size_ft": size},
            "range_ft": range_ft,
            "requires_sight": True,
        })
        return _validated_legendary_save(effect)

    match = _LA_CLOUD_OF_INSECTS_RE.fullmatch(work)
    if match is not None:
        effect = base(match, "dex")
        range_ft = int(match.group("range"))
        if effect is None or not 5 <= range_ft <= 600:
            return None
        effect.update({
            "on_fail": [
                _legendary_rider_damage_row(match.group("dice"), "poison"),
                _legendary_rider_condition_row("cloud_of_insects"),
            ],
            "range_ft": range_ft,
            "requires_sight": True,
        })
        return _validated_legendary_save(effect)

    match = _LA_GIGGLING_MAGIC_RE.fullmatch(work)
    if match is not None:
        effect = base(match, "cha")
        range_ft = int(match.group("range"))
        condition = _GIGGLING_CONDITIONS.get(match.group("die"))
        if effect is None or condition is None or not 5 <= range_ft <= 600:
            return None
        effect.update({
            "on_fail": [
                _legendary_rider_damage_row(match.group("dice"), "psychic"),
                _legendary_rider_condition_row(condition),
            ],
            "range_ft": range_ft,
            "requires_sight": True,
        })
        return _validated_legendary_save(effect)

    match = _LA_NOXIOUS_MIASMA_RE.fullmatch(work)
    if match is not None:
        effect = base(match, "con")
        size = int(match.group("size"))
        range_ft = int(match.group("range"))
        if effect is None or not 5 <= size <= 600 or not 5 <= range_ft <= 600:
            return None
        effect.update({
            "on_fail": [
                _legendary_rider_damage_row(match.group("dice"), "poison"),
                _legendary_rider_condition_row("noxious_miasma"),
            ],
            "area": {"shape": "sphere", "size_ft": size},
            "range_ft": range_ft,
            "requires_sight": True,
        })
        return _validated_legendary_save(effect)

    match = _LA_COLD_GALE_RE.fullmatch(work)
    if match is not None:
        effect = base(match, "dex")
        length = int(match.group("length"))
        width = int(match.group("width"))
        push = int(match.group("push"))
        if (
            effect is None
            or not 5 <= length <= 600 or not 5 <= width <= 60
            or not 5 <= push <= 600
        ):
            return None
        dice = match.group("dice")
        effect.update({
            "on_fail": [
                _legendary_rider_damage_row(dice, "cold"),
                {"push": push},
            ],
            "on_success": [_legendary_half_damage_row(dice, "cold")],
            "area": {"shape": "line", "size_ft": length, "width_ft": width},
        })
        return _validated_legendary_save(effect)
    return None


def _legendary_cloaked_flight(work: str, spellcasting: dict | None) -> dict | None:
    """Cloaked Flight: cast Invisibility on itself, then fly half its Speed."""

    match = _LA_CLOAKED_FLIGHT_RE.fullmatch(work)
    if match is None or spellcasting is None:
        return None
    ability = spellcasting.get("ability")
    if ability is None:
        return None
    slug = _spell_id_from_name(match.group("spell"))
    if not slug or slug not in _spell_ids():
        return None
    effect: dict = {"kind": "spellcasting", "spell": slug, "ability": ability}
    if spellcasting.get("save_dc") is not None:
        effect["save_dc"] = spellcasting["save_dc"]
    if spellcasting.get("attack_bonus") is not None:
        effect["attack_bonus"] = spellcasting["attack_bonus"]
    if spellcasting.get("requires_components") is not None:
        effect["requires_components"] = spellcasting["requires_components"]
    effect["target_scope"] = "self"
    effect["displacement"] = {"kind": "move", "fraction": "half", "provokes": True}
    return effect


def parse_legendary_effect(
    work: str, record: dict, attacks: list[dict],
) -> dict:
    for pattern, build in (
        (_LA_MOVE_PREFIX_RE, lambda m: {
            "kind": "move", "fraction": "half",
            "provokes": m.group("no_oa") is None,
        }),
        (_LA_TELEPORT_PREFIX_RE, lambda m: {
            "kind": "teleport", "up_to_ft": int(m.group("ft")),
        }),
    ):
        match = pattern.fullmatch(work)
        if match is not None:
            effect = _legendary_effect_from_attack(
                match.group("names"), attacks, build(match),
            )
            return effect if effect is not None else {"kind": "not_automated"}
    match = _LA_PLAIN_ATTACK_RE.fullmatch(work)
    if match is not None:
        effect = _legendary_effect_from_attack(match.group("names"), attacks, None)
        return effect if effect is not None else {"kind": "not_automated"}

    spellcasting: dict | None = None
    for action in record.get("actions") or []:
        if (
            str(action.get("action_type") or "ACTION") == "ACTION"
            and str(action.get("name") or "").strip().lower() == "spellcasting"
        ):
            spellcasting = parse_spellcasting_action(action)
            break
    cloaked = _legendary_cloaked_flight(work, spellcasting)
    if cloaked is not None:
        return cloaked
    effect = _legendary_effect_from_spell(work, spellcasting)
    if effect is not None:
        return effect

    if "Saving Throw:" in work:
        save = _legendary_complete_save_effect(work)
        if save is None:
            save = _legendary_dragon_rider_save_effect(work)
        return save if save is not None else {"kind": "not_automated"}
    return {"kind": "not_automated"}


def parse_legendary_actions(record: dict, attacks: list[dict]) -> list[dict]:
    """Every readable ``LEGENDARY_ACTION`` row, in printed order.

    ``description`` keeps the printed text including the reuse lock.  A row that
    cannot even name itself / state its cost is skipped and stays a gap; an
    unautomated *effect* is kept as ``not_automated`` (D3: not a gap).
    """

    rows: list[dict] = []
    seen: set[str] = set()
    for raw in record.get("actions") or []:
        if str(raw.get("action_type") or "").upper() != "LEGENDARY_ACTION":
            continue
        name = str(raw.get("name") or "").strip()
        desc = str(raw.get("desc") or "").strip()
        cost = raw.get("legendary_action_cost")
        if (
            not name or not desc
            or isinstance(cost, bool) or not isinstance(cost, int) or not 1 <= cost <= 3
        ):
            continue
        option_id = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:64]
        if not option_id or option_id in seen:
            continue
        lock = OPTION_LOCK_RE.search(desc)
        work = desc[:lock.start()].strip() if lock is not None else desc
        if not work:
            continue
        seen.add(option_id)
        row: dict = {
            "id": option_id,
            "name": name,
            "cost": cost,
            "description": desc,
            "effect": parse_legendary_effect(work, record, attacks),
        }
        if lock is not None:
            row["option_limit"] = "until_owner_turn_start"
        rows.append(row)
    return rows


def map_record(record: dict) -> dict:
    scores = {
        ABILITIES[key]: int(value)
        for key, value in (record.get("ability_scores") or {}).items()
        if key in ABILITIES
    }
    declared_saves = {
        ABILITIES[key]: int(value)
        for key, value in (record.get("saving_throws") or {}).items()
        if key in ABILITIES
    }
    # 只保留「与裸调整值不同」的那几项：相同的条目没有信息量，存下来反而会
    # 把覆盖表撑成六项全量，让「派生」永远失效。
    saving_throws = {
        ability: value for ability, value in declared_saves.items()
        if ability in scores and value != ability_modifier(scores[ability])
    }
    speeds_raw = record.get("speed") or {}
    # ``hover`` 是布尔而不是尺数；``True`` 在 Python 里是 int 子类，若一起
    # 走 int() 会变成数字，契约会以「hover must be a boolean」拒绝整条。
    speeds: dict[str, int | bool] = {
        key: int(value) for key, value in speeds_raw.items()
        if key != "unit" and key != "hover"
        and isinstance(value, (int, float)) and not isinstance(value, bool)
    }
    speeds = {key: value for key, value in speeds.items() if value > 0}
    if speeds_raw.get("hover"):
        speeds["hover"] = True
    if not speeds:
        speeds = {"walk": 30}
    senses = {
        name: int(record[key]) for key, name in SENSE_RANGES.items()
        if isinstance(record.get(key), (int, float)) and record[key] > 0
    }
    raw_languages = (record.get("languages") or {}).get("data") or []
    # 语言在目录里是**引用**（`language:common`），不是显示名：显示名会被
    # 本地化，而引用不会。feed 给的是 name/key，这里取 key 做 canonical id。
    languages = []
    for item in raw_languages:
        if isinstance(item, dict):
            key = str(item.get("key") or item.get("name") or "").strip()
        else:
            key = str(item).strip()
        key = key.lower().replace(" ", "_").replace("'", "")
        if key:
            languages.append(f"language:{key}")
    languages = list(dict.fromkeys(languages))
    defenses = record.get("resistances_and_immunities") or {}
    attacks = map_attacks(record.get("actions") or [])
    record_traits = record.get("traits") or []
    trait_rules = [
        rule for trait in record_traits
        for rule in parse_trait_ability_rules(trait)
    ]
    legendary_actions = parse_legendary_actions(record, attacks)
    legendary_fields: dict = {}
    if legendary_actions:
        key = str(record["key"])
        if key not in LEGENDARY_ACTION_USES:
            raise ValueError(f"no legendary action uses entry for {key}")
        legendary_fields = {
            "legendary_action_uses": LEGENDARY_ACTION_USES[key],
            "legendary_actions": legendary_actions,
        }
    return {
        "id": str(record["key"]).removeprefix("srd-2024_"),
        "name": str(record["name"]),
        "source_ref": f"srd-5.2.1:creatures:{record['key']}",
        "creature_type": str((record.get("type") or {}).get("key") or "beast"),
        "subtype": str(record.get("subcategory") or ""),
        "size": str((record.get("size") or {}).get("key") or ""),
        "cr": cr_label(record.get("challenge_rating") or 0),
        "xp": int(record.get("experience_points") or 0),
        "proficiency_bonus": proficiency_bonus_for_cr(record),
        "armor_class": int(record.get("armor_class") or 10),
        "hp": int(record.get("hit_points") or 1),
        "hit_dice": str(record.get("hit_dice") or "").replace(" ", ""),
        "speeds": speeds,
        "abilities": scores,
        "saving_throws": saving_throws,
        "skills": {
            str(key): int(value)
            for key, value in (record.get("skill_bonuses") or {}).items()
        },
        "passive_perception": int(record.get("passive_perception") or 0),
        "languages": languages,
        "senses": senses,
        "resist_damage_types": list(defenses.get("resistances") or []),
        "immune_damage_types": list(defenses.get("immunities") or []),
        "vulnerable_damage_types": list(defenses.get("vulnerabilities") or []),
        # 条件免疫是 stat block 的防御栏，引擎按目标查它
        # （``combat/conditions.py::_statblock_immunity_events``）。此前导入器
        # 整栏没读，目录里 0 条——Skeleton 能被打中毒、元素能被打恐惧。
        "condition_immunities": condition_immunities(defenses),
        "attacks": attacks,
        "actions": map_actions(record.get("actions") or [], attacks),
        "traits": map_traits(record_traits),
        **({"ability_rules": trait_rules} if trait_rules else {}),
        **({"reactions": map_reactions(record.get("actions") or [])}
           if map_reactions(record.get("actions") or []) else {}),
        **legendary_fields,
    }


def _save_action_condition_rows(desc: str) -> list[dict]:
    """失败句里的条件，写成 ``save_action`` 的结果行。

    引擎从 S0-EFFECT1 P3 起就收这种行：``normalize_outcome_row`` 把没有
    ``damage`` 的行当效果项，交给 ``_apply_effect_items``。所以这里能真的落地，
    而不是只在缺口账本上"算作已解析"——后者正是审核抓到的那类静默丢失。
    """

    rows: list[dict] = []
    # 传整段而不是从 Failure: 切片：S0-MM21 起 `_RIDER_SAVE_RE` 需要看到
    # "Saving Throw: DC …" 才能认出无伤害的条件句（Quick Grapple / Captain's
    # Charm）；切片会把它挡在正则之外。
    for rider in parse_riders(desc):
        kind = str(rider.get("kind") or "")
        if kind == "prone":
            code = "prone"
        elif kind in {"condition", "grapple"}:
            code = str(rider.get("condition") or ("grappled" if kind == "grapple" else ""))
        else:
            continue
        if not code:
            continue
        row: dict = {"condition": code}
        if rider.get("duration"):
            row["duration"] = rider["duration"]
        if rider.get("max_target_size"):
            row["max_target_size"] = rider["max_target_size"]
        if rider.get("escape_dc"):
            row["escape_dc"] = rider["escape_dc"]
        rows.append(row)
    return rows


def _claimed_rider_gap(name: str, desc: str, riders: list[dict], *, exclude: int = 0) -> str:
    """这段话声称了一个 hit rider，而落地的 rider 里没有它，返回缺口名。

    *exclude* 表示这段话里"不是骑乘项"的部分有多长（save 动作的伤害句），
    判定只在它之后找线索。
    """

    body = desc[exclude:]
    # S0-MM21：目标前提句 "one creature … that has the Prone condition" 是"选谁"
    # 的门槛（已写进 `requires_target_conditions`），不是失败后施加的效果；先从
    # 文本里摘掉它，否则会被 `_NO_STATED_DURATION` 误判成无期限 rider。
    precondition = _SAVE_TARGET_CONDITION_RE.search(body)
    if precondition is not None:
        body = body[:precondition.start()] + body[precondition.end():]
    if _FREE_ATTACK_RE.search(body) and not any(
        isinstance(rider, dict)
        and str(rider.get("kind") or "") == "free_attack"
        and rider.get("attack_id")
        for rider in riders
    ):
        return f"{name} (rider)"
    if _ATTACH_START_RE.search(body) or re.search(
        r"\battaches to (?:the target|it)\b", body, re.IGNORECASE,
    ):
        if not any(
            isinstance(rider, dict) and str(rider.get("kind") or "") == "attach"
            for rider in riders
        ):
            return f"{name} (rider)"
    if not _CLAIMS_A_RIDER.search(body):
        return ""
    # GAP-105：otyugh 这类"Whenever the Poisoned target finishes a Long Rest…"
    # 的疾病段仍然是未建模的后续效果：无期限条件本身已能表达，但不能因此把
    # 整段疾病当作已兑现——它照样是一条缺口，只是名义不再是"缺期限"。
    # S0-MM20：疾病段落成 `meta.affliction` 之后才算兑现。
    affliction_covered = _affliction_covers_state_clause(riders)
    if (
        not affliction_covered
        and re.search(r"Whenever the \w+ target finishes a (?:Long|Short) Rest", body)
    ):
        return f"{name} (disease effect)"
    # 复合状态：抓到了 Grappled 的 rider 不代表后面那句 "While Grappled ..."
    # 也跟着落地了。没有 until_grapple_ends 行就仍是缺口（tarrasque 的 Bite
    # 另带 "can't teleport"，不整段算已兑现）。别的 While <条件> 修饰同样
    # 还没有消费者（bone-devil 的 can't regain Hit Points）。
    has_linked = any(
        isinstance(rider, dict)
        and str(rider.get("duration") or "") == "until_grapple_ends"
        for rider in riders
    )
    if _CLAIMS_GRAPPLE_DEPENDENT.search(body) and not has_linked:
        return f"{name} (rider)"
    if not _has_engine_fallbacks(riders) and _NO_STATED_DURATION.search(body):
        return f"{name} (condition without a stated duration)"
    if not affliction_covered and _CLAIMS_STATE_DEPENDENT.search(body):
        return f"{name} (rider)"
    if _has_engine_fallbacks(riders):
        return ""
    return f"{name} (rider)"


#: 引擎里真有 escape 路径的条件（`srd_combat_core.json` 的 conditions 段声明了
#: ``escape`` 的那些）。有测试拿目录对照这份清单，改一边就会红。
ESCAPABLE_CONDITIONS = frozenset({"grappled", "restrained"})
#: S0-MM14：按持有者回合计数的时长（1_minute / 10_minute / one_minute 等）。
_TURN_COUNTED_DURATION_RE = re.compile(r"(?:one|\d+)_(?:round|minute|hour)s?")


def _has_engine_fallbacks(riders: list[dict]) -> bool:
    """这些 rider 里有没有必须靠引擎兜底才不泄漏的（无期限 / 挣脱 / 推挤 / 豁免）。

    「条件」「击倒」两种只要时长在闭集内就算兑现；擒抱没有期限但挣脱是它规则
    的一部分（``escape_dc``），推挤与"豁免失败才吃"各有自己的落地路径。反过
    来说，一条 ``poisoned`` 没写期限，就只剩引擎的"按遭遇"兜底——那是数据
    泄漏，记缺口。
    """

    for rider in riders:
        if "save" in rider or rider.get("kind") in {"push", "grapple", "attach"} or "push" in rider:
            return True
        kind = str(rider.get("kind") or "")
        if kind == "free_attack" and rider.get("attack_id"):
            return True
        # S0-MM14：v2 效果项结果行（龙息的两阶段链/条件效果）。有轮数或
        # 按回合计数的时长、或有"受伤结束"都说明结束条件已落地。
        if isinstance(rider.get("condition"), dict):
            lifetime = rider.get("lifetime")
            if isinstance(lifetime, dict):
                duration = str(lifetime.get("duration") or "")
                if (
                    lifetime.get("rounds") is not None
                    or lifetime.get("ends_on_damage")
                    or duration in RIDER_DURATIONS
                    or _TURN_COUNTED_DURATION_RE.fullmatch(duration)
                ):
                    return True
            continue
        # S0-MM10B：结果行里的效果项没有 ``kind``，它用 ``condition`` 直说。
        # 挣脱难度就是它的"期限"——但**只有引擎声明了 escape 的条件**才算数：
        # conditions 注册表里目前只有 grappled / restrained 有这条路径，别的条件
        # 拿着 escape_dc 会变成永远挂着，账本却把它算作已兑现。
        if rider.get("escape_dc") and str(rider.get("condition") or "") in ESCAPABLE_CONDITIONS:
            return True
        duration = rider.get("duration")
        if isinstance(duration, str) and duration in RIDER_DURATIONS:
            return True
    return False


def condition_immunities(defenses: dict) -> list[str]:
    """The printed condition immunities, as canonical condition codes.

    feed 给的是 ``[{"name": "Poisoned", "key": "poisoned"}]``。只收 15 个标准
    条件码：其余（"cannot be surprised" 这类）不是条件，写进闭集只会变成一条
    永远匹配不上的惰性条目。
    """

    codes: list[str] = []
    for row in defenses.get("condition_immunities") or []:
        raw = row.get("key") if isinstance(row, dict) else row
        code = str(raw or "").strip().lower()
        if code in CONDITION_CODES_PATTERN and code not in codes:
            codes.append(code)
    return codes


#: 挑战等级 → 熟练加值（与 ``monsters/catalog.PROFICIENCY_BONUS_BY_CR`` 同一张表）。
#: feed 把 ``proficiency_bonus`` 全部给成 null，早先的 ``or 2`` 于是让 CR 5 的怪
#: 也拿 +2——凡是按"8 + PB + 属性调整"算 DC 的地方（擒抱、推撞、骑乘豁免）都低 1。
PROFICIENCY_BONUS_BY_CR: tuple[tuple[float, int], ...] = (
    (4.0, 2), (8.0, 3), (12.0, 4), (16.0, 5), (20.0, 6), (24.0, 7), (28.0, 8),
)


#: 挑战等级里的分数写法。``float("1/8")`` 会抛异常，不能靠它兜底：
#: 那会把"读不懂"与"CR 1/8"，以及所有真正的坏数据，静默压成同一个 +2。
_CR_FRACTIONS = {"1/8": 0.125, "1/4": 0.25, "1/2": 0.5}


def _cr_number(value: object) -> float | None:
    """Challenge rating as a number, fractions spelled out explicitly."""

    text = str(value or "").strip()
    if text in _CR_FRACTIONS:
        return _CR_FRACTIONS[text]
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def proficiency_bonus_for_cr(record: dict) -> int:
    """The printed bonus when the feed gives one, otherwise the CR table."""

    printed = record.get("proficiency_bonus")
    if isinstance(printed, int) and not isinstance(printed, bool) and 1 <= printed <= 9:
        return printed
    value = _cr_number(record.get("challenge_rating"))
    if value is None:
        return 2
    for ceiling, bonus in PROFICIENCY_BONUS_BY_CR:
        if value <= ceiling:
            return bonus
    return 9


#: 目标身上必须先有某个状态，这条动作才用得上（"one creature … that has the Prone
#: condition"）。我们既不能在意图里声明这个前提，也不会在结算前验它，所以整条不
#: 解析——否则 Elephant 的 Trample 会变成"打谁都可以"，比不导入更糟。
_SAVE_TARGET_PRECONDITION_RE = re.compile(
    r"one (?:[A-Za-z]+ or smaller )?creature[^.]*?"
    r"(?:that has the \w+ condition|that is \w+|Grappled by\b)",
    re.IGNORECASE,
)
#: S0-MM21：放行的前提形状——单条件 "that has the X condition"（Trample 的
#: Prone）。其它前提（"that is …"、Grappled by、多条件）仍由上面那条拒绝。
_SAVE_TARGET_CONDITION_RE = re.compile(
    r"one (?:[A-Za-z]+ or smaller )?creature[^.]*?"
    r"that has the (?P<condition>[A-Za-z]+) condition",
    re.IGNORECASE,
)
#: S0-MM21：无伤害存活动作的失败句必须是"整句只有这条条件"（含可选挣脱 DC
#: 与"到某方下回合起/止"）。多一句从句就留给缺口账本，不半解析。
_CONDITION_ONLY_FAILURE_RE = re.compile(
    r"Failure: The target has the (?:" + _CONDITION_ALT + r") condition"
    r"(?: \(escape DC \d+\))?"
    r"(?: until the (?:start|end) of (?:its|the [A-Za-z' -]+?'s) next turn)?\.?",
    re.IGNORECASE,
)


#: "shape-shifts into a Large wolf-humanoid hybrid or a Medium wolf" /
#: "shape-shifts to resemble a rat (Speed 20 ft.), a raven (…)". 两种写法都只给
#: 形态名；尺寸有时写、有时不写，速度更少。没写的就继承 stat block——原文说的是
#: "statistics are the same"，那不是猜测。
_SHAPE_ITEM_RE = re.compile(
    r"^\s*(?:a |an )?(?:(?P<size>tiny|small|medium|large|huge|gargantuan)\s+)?"
    r"(?P<name>[a-z][a-z -]*?)\s*(?:\((?P<extra>[^)]*)\))?\s*$",
    re.IGNORECASE,
)
_SHAPE_SIZE_WORDS = frozenset({
    "tiny", "small", "medium", "large", "huge", "gargantuan",
    "humanoid", "object", "form", "creature", "true",
})
#: "Speed 20 ft." / "Fly 60 ft." / "20 ft., Climb 20 ft." —— 只有括注里写了才覆盖。
_SHAPE_SPEED_RE = re.compile(
    r"(?:(?P<kind>fly|swim|climb|burrow)\s+)?(?:speed\s+)?(?P<feet>\d+)\s*(?:ft|feet)",
    re.IGNORECASE,
)


def _shape_form_items(text: str) -> list[str]:
    """The comma/or list after "shape-shifts" — the forms, as written."""

    lowered = text.lower()
    marker = lowered.find("shape-shift")
    if marker < 0:
        return []
    tail = text[marker:]
    # 去掉引导语，留下形态列表本身。
    for lead in ("shape-shifts into", "shape-shifts to resemble", "shape-shifts to", "shape-shift into"):
        index = tail.lower().find(lead)
        if index >= 0:
            tail = tail[index + len(lead):]
            break
    # "or it returns to its true form" 之后不是形态；句子结束也不是。
    stop = tail.lower().find("or it returns")
    if stop >= 0:
        tail = tail[:stop]
    sentence = tail.find(". ")
    if sentence >= 0:
        tail = tail[:sentence]
    # 只在括号外切分：`a raven (20 ft., Fly 60 ft.)` 里的逗号属于同一形态。
    parts: list[str] = []
    current = ""
    depth = 0
    index = 0
    while index < len(tail):
        char = tail[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        if depth == 0 and tail[index:index + 2] == ", ":
            parts.append(current)
            current = ""
            index += 2
            if tail[index:index + 3].lower() == "or ":
                index += 3
            continue
        if depth == 0 and tail[index:index + 4].lower() == " or ":
            parts.append(current)
            current = ""
            index += 4
            continue
        current += char
        index += 1
    parts.append(current)
    return [item for item in (part.strip(" .") for part in parts) if item]


def parse_shape_shift(action: dict, own_size: str = "") -> dict | None:
    """``Shape-Shift`` 作为一个 ``form_change`` 动作。

    尺寸没写就继承 stat block 的尺寸（原文："statistics are the same"）；显式
    写了就照写。速度只在括注里写了才覆盖。解析不出两个形态就整条不解析——一个
    "只能变一半"的形态表会让这只怪在错误的形态里打架。
    """

    text = str(action.get("desc") or "")
    forms: list[dict] = []
    for item in _shape_form_items(text):
        match = _SHAPE_ITEM_RE.match(item)
        if match is None:
            continue
        name = re.sub(r"[^a-z0-9]+", "-", match.group("name").strip().lower()).strip("-")
        # 读不出一个像样的形态名就整条放弃：Succubus 的原文是"Medium 或 Small
        # Humanoid"，那是"任选尺寸的人形"而不是两个形态，硬切只会切出垃圾。
        if (
            len(name) < 3
            or name in _SHAPE_SIZE_WORDS
            or any(word in name for word in ("except", "its", "back", "true", "statistics"))
        ):
            return None
        form: dict = {
            "id": name[:32],
            "size": (match.group("size") or own_size or "").lower(),
        }
        extra = match.group("extra") or ""
        speeds = {
            ("walk" if (m.group("kind") or "").lower() in {"", "speed"} else m.group("kind").lower()):
            int(m.group("feet"))
            for m in _SHAPE_SPEED_RE.finditer(extra)
        }
        if speeds:
            form["speeds"] = speeds
        if not form["size"]:
            # 连自己的尺寸都读不出来：不猜，整条不解析。
            return None
        forms.append(form)
    deduped: list[dict] = []
    seen: set[str] = set()
    for form in forms:
        if form["id"] in seen:
            continue
        seen.add(form["id"])
        deduped.append(form)
    if len(deduped) < 2:
        return None
    return {
        "id": "form-0",
        "name": str(action.get("name") or "Shape-Shift"),
        "kind": "form_change",
        "cost": "bonus_action",
        "forms": deduped[:3],
    }


_MOVE_GRANT_RE = re.compile(
    r"(?:moves?|jumps?|swims?) up to (?:(?P<half>half )?its "
    r"(?P<kind>speed|swim speed|fly speed|climb speed)|(?P<feet>\d+) feet)",
    re.IGNORECASE,
)
_SPEND_RE = re.compile(r"by spending (?P<feet>\d+) feet of movement", re.IGNORECASE)
_ONLY_FORM_RE = re.compile(r"\((?P<forms>[A-Z][a-z]+(?: or [A-Z][a-z]+)*) Form Only\)", re.IGNORECASE)


#: 整句锚定：只认"the X takes the … action."这一句，**没有别的从句**。
#: 关键词黑名单挡不住 "When X takes the Dash action, it gains +5 AC" 这类句子——
#: 它会先匹配上转换、再把后半句吞掉。整句匹配把这类风险从"能不能想到"变成
#: "句子对不上就不解析"。
_CONVERT_SENTENCE_RE = re.compile(
    r"^(?P<light>While in Dim Light or darkness, )?"
    r"(?:the [a-z' -]+?\s)?takes the "
    r"(?P<verbs>(?:dash|dodge|disengage|hide)"
    r"(?:(?:,\s*(?:or\s+)?|\s+or\s+|\s+and\s+)(?:dash|dodge|disengage|hide))*)"
    r" actions?\.?$",
    re.IGNORECASE,
)
_CONVERT_VERB_RE = re.compile(r"\b(dash|dodge|disengage|hide)\b", re.IGNORECASE)


def parse_convert_action(action: dict) -> dict | None:
    """"The goblin takes the Disengage or Hide action." —— 一个成本声明。

    只认**整句**：正文必须就是这么一句。多一个从句（附带效果、形态限制）就
    整条不解析——半条原文比没有更糟，这条规则在 Trampling Charge 上已经付过
    学费。S0-MM21 起带结构化 ``usage_limits``（Hasten 的 Recharge 5-6）可解析，
    限制写进动作行、由引擎的动作使用账管；无结构化的限制仍整条拒。
    S0-MM24 起 "While in Dim Light or darkness, …" 这个整句前缀写进
    ``requires_light``（Shadow Stealth），仍不允许任何额外从句。
    """

    if _ONLY_FORM_RE.search(str(action.get("name") or "")):
        return None
    text = " ".join(str(action.get("desc") or "").split())
    match = _CONVERT_SENTENCE_RE.fullmatch(text)
    if match is None:
        return None
    verbs: list[str] = []
    for verb in _CONVERT_VERB_RE.findall(match.group("verbs")):
        normalized = verb.lower()
        if normalized not in verbs:
            verbs.append(normalized)
    if not verbs:
        return None
    row = {
        "id": "convert-0",
        "name": str(action.get("name") or "Convert"),
        "kind": "convert_action",
        "cost": "bonus_action",
        "grants": verbs,
    }
    if match.groupdict().get("light"):
        # S0-MM24：Shadow Stealth 的 "While in Dim Light or darkness, ..." 整句
        # 前提（不是半句）——引擎按权威光照出口校这一条，不是忽略。
        row["requires_light"] = "dim_or_dark"
    if action.get("usage_limits"):
        # S0-MM21：Hasten 印着 (Recharge 5-6)。只接受结构化限制；读不出就
        # 整条不解析，不把限制静默丢掉。引擎侧 convert_action 已有 usage_limits。
        _attach_save_action_usage(action, text, row)
        if "usage_limits" not in row:
            return None
    return row


_TELEPORT_SELF_RE = re.compile(
    r"^The (?P<who>[a-z' -]+?) teleports up to (?P<feet>\d+) feet to an "
    r"unoccupied space (?:it|the (?P=who)) can see\.$",
    re.IGNORECASE,
)
_TELEPORT_ALLY_RE = re.compile(
    r"^The (?P<who>[a-z' -]+?) teleports itself or a willing [a-z]+ within "
    r"(?P<within>\d+) feet of itself up to (?P<feet>\d+) feet to an "
    r"unoccupied space (?:it|the (?P=who)) can see\.$",
    re.IGNORECASE,
)


def parse_teleport_action(action: dict) -> dict | None:
    """S0-MM22：``teleports up to N feet to an unoccupied space it can see``。

    只认整句：位移目标（树、位面）与附带伤害的传奇传送都不匹配。Balor 的
    「自身或 10 尺内一个自愿生物」写成可选 ``willing_ally_within_ft``。
    """

    text = " ".join(str(action.get("desc") or "").split())
    match = _TELEPORT_SELF_RE.fullmatch(text) or _TELEPORT_ALLY_RE.fullmatch(text)
    if match is None:
        return None
    row: dict = {
        "id": "teleport-0",
        "name": str(action.get("name") or "Teleport"),
        "kind": "teleport",
        "distance": {"kind": "fixed", "feet": int(match.group("feet"))},
        # 两句正则都要求原文印着 "space it can see"：落点可见是规则前提，
        # 引擎侧按这个声明校 blinded 与棋盘视线。
        "requires_sight": True,
    }
    if str(action.get("action_type") or "ACTION").upper() == "BONUS_ACTION":
        row["cost"] = "bonus_action"
    within = match.groupdict().get("within")
    if within:
        row["willing_ally_within_ft"] = int(within)
    if action.get("usage_limits"):
        # 只接受结构化限制（Recharge / Per Day）；读不出就整条不解析。
        _attach_save_action_usage(action, text, row)
        if "usage_limits" not in row:
            return None
    return row


_RAMPAGE_TEXT_RE = re.compile(
    r"^Immediately after dealing damage to a creature that (?:was|is) already Bloodied, "
    r"(?:the [A-Za-z' -]+? )?(?:can move|moves) up to half its Speed, and "
    r"it (?:makes|can make) (?:one|1) (?P<attack>[A-Z][A-Za-z' -]*?) attack\.$"
)


def parse_rampage_action(action: dict, attacks: list[dict]) -> dict | None:
    """S0-MM23: ``Immediately after dealing damage … Bloodied …`` + half move + attack."""

    if str(action.get("action_type") or "ACTION").upper() != "BONUS_ACTION":
        return None
    text = " ".join(str(action.get("desc") or "").split())
    match = _RAMPAGE_TEXT_RE.fullmatch(text)
    if match is None:
        return None
    attack_id = _resolve_attack_id(attacks, match.group("attack"))
    if attack_id is None:
        return None
    return {
        "id": "rampage-0",
        "name": str(action.get("name") or "Rampage"),
        "kind": "rampage",
        "cost": "bonus_action",
        "attack_id": attack_id,
        "description": text,
    }


def parse_move_grant(action: dict) -> dict | None:
    """``moves up to its Speed without provoking …`` 作为一个 ``grant_move``。

    只认**纯位移**：同一段里如果还有"路过的每个生物各结算一次"，那是位移 + 判定
    的复合形状，目标集合由路径决定，我们既不算路径也不选目标——整条不解析。
    """

    text = str(action.get("desc") or "")
    lowered = text.lower()
    match = _MOVE_GRANT_RE.search(text)
    if match is None:
        return None
    if "saving throw" in lowered or "each creature whose space" in lowered:
        return None
    # 两类不是"花资源换位移"，混进来等于把触发条件丢掉：
    # - "Immediately after dealing damage …" 是伤害后钩子（Rampage）；
    # - "While underwater …" 是环境限定（Bubble Dash），我们没有环境模型。
    if "immediately after" in lowered or lowered.startswith("while "):
        return None
    if "while " in lowered and "while underwater" in lowered:
        return None
    if match.group("feet"):
        distance: dict = {"kind": "fixed", "feet": int(match.group("feet"))}
    else:
        distance = {"kind": "speed", "multiplier": 0.5 if match.group("half") else 1}
    parsed: dict = {
        "id": "move-0",
        "name": str(action.get("name") or "Move"),
        "kind": "grant_move",
        "cost": "bonus_action",
        "distance": distance,
        "provokes": "without provoking" not in lowered,
    }
    spend = _SPEND_RE.search(text)
    if spend is not None:
        parsed["cost_feet"] = int(spend.group("feet"))
    if "straight toward" in lowered or "toward an enemy" in lowered:
        parsed["toward"] = "target"
    forms = _ONLY_FORM_RE.search(str(action.get("name") or ""))
    if forms is not None:
        parsed["only_in_forms"] = [
            _form_id(part) for part in re.split(r"\s+or\s+", forms.group("forms"))
        ]
    return parsed


def resolve_only_in_forms(actions: list[dict]) -> None:
    """把 "(Tiger or Hybrid Form Only)" 里的词换成本档案真正声明的形态 id。

    原文用的是简称（Hybrid），而 Shape-Shift 声明的是 `tiger-humanoid-hybrid`。
    在导入期对齐一次，比让引擎在运行期做模糊匹配可靠：模糊匹配会把 `wolf`
    匹配到毫不相干的形上。
    """

    declared: list[str] = []
    for action in actions:
        if str(action.get("kind") or "") == "form_change":
            declared.extend(
                str(form.get("id") or "")
                for form in action.get("forms") or [] if isinstance(form, dict)
            )
    if not declared:
        return
    for action in actions:
        labels = action.get("only_in_forms")
        if not labels:
            continue
        resolved: list[str] = []
        matched_all = True
        for label in labels:
            match = next(
                (
                    form_id for form_id in declared
                    if form_id == label or form_id.endswith(f"-{label}")
                ),
                None,
            )
            if match is None:
                # 对不上就不写前置：宁可让动作"任何形态都能用"，也不要写一个
                # 永远不成立的 id 让它彻底消失。
                matched_all = False
                break
            resolved.append(match)
        if matched_all:
            action["only_in_forms"] = resolved
        else:
            action.pop("only_in_forms", None)


def _form_id(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", label.strip().lower()).strip("-")


def bonus_action_maps_to_save(action: dict) -> bool:
    """Whether a ``BONUS_ACTION`` maps as a plain save action.

    **唯一的判定**：`map_actions` 与 `unmapped` 都调它。两处各判一遍必然分叉——
    第一版就是这样：映射侧拒绝了"先移动再结算"的 Trampling Charge，账本侧却
    因为 `parse_save_action` 能解析后半段而认为它已经落地，那只半人马于是带着
    半条原文进了库。
    """

    if _bonus_action_shape(str(action.get("desc") or "")) != "save":
        return False
    return parse_save_action(action) is not None


def _bonus_action_shape(desc: str) -> str:
    """What a bonus action is, when it is not a save action.

    只用来写缺口原因，不驱动任何映射：账本上写 `(Bonus Action: form)` 比写
    `(Bonus Action)` 有用，因为前者直接指向下一片该做什么。
    """

    text = desc.lower()
    if "shape-shift" in text or "shape shift" in text:
        return "form"
    # 位移要在最前面：Trampling Charge 同时有位移与豁免，它属于位移那一类。
    if re.search(r"\bmoves? up to|jumps? up to|teleports?\b", text):
        return "movement"
    if re.search(r"takes the (dash|disengage|hide)(?: or (?:dash|disengage|hide))? action", text):
        return "conversion"
    if re.search(r"\bcasts?\b|spell", text):
        return "spell"
    if re.search(r"saving throw|failure:", text):
        return "save"
    return "other"


def unmapped(record: dict) -> list[str]:
    size = str(record.get("size") or "")
    """这个条目里**真的**被丢掉了的动作/特质名。

    S0-MM7 之前这里是"再解析一遍 prose"，与 ``map_*`` 是两份实现，于是出现了
    "标记为完整、实际丢了能力"：Otyugh 的 Tentacle Slam 把 Stunned 丢了，而被判
    为零缺口。现在改成"读回已落地的 profile"，判定与产物同源：

    * ``map_attacks`` / ``map_actions`` 只处理 ``ACTION``：Bonus/Reaction 动作
      会被整条跳过，所以它们一律是缺口（Parry 除外，S0-MM6）；
    * 攻击上的 ``RECHARGE_ON_ROLL`` / 每日限次现在落成攻击档案的
      ``usage_limits``（GAP-104），与 save_action 共用同一本使用账；
    * 攻击与 save 动作的 outcome 行都有 hit rider 的位置：描述里声称了一个，
      而落地的 ``riders`` 里没有它（含"没有写期限"这条），就是缺口；
    * 传奇抗性的 "or 4/Day in Lair" 变体：巢穴部分没有参数，只能记缺口；
    * 已经由 ``attacks`` 结构化产出、只是 prose 解析不出来的动作**不算**缺口。
    """

    actions = record.get("actions") or []
    attacks = map_attacks(actions)
    captured_legendary = [
        str(row.get("name") or "") for row in parse_legendary_actions(record, attacks)
    ]
    mapped = {str(attack.get("name") or ""): attack for attack in attacks}
    mapped_actions = map_actions(actions, attacks, str(record.get("size") or ""))
    primary_spellcasting = next(
        (
            parsed
            for item in actions
            if str(item.get("name") or "").strip().lower() == "spellcasting"
            and (parsed := parse_spellcasting_action(item)) is not None
        ),
        None,
    )
    dropped: list[str] = []
    for action in actions:
        name = str(action.get("name") or "")
        kind = str(action.get("action_type") or "ACTION").upper()
        desc = str(action.get("desc") or "")
        if name.strip().lower() == "swallow" and parse_swallow_action(action, attacks) is not None:
            continue
        if kind != "ACTION":
            if kind == "LEGENDARY_ACTION":
                # 已捕获进 legendary_actions 的选项不是缺口；只有连 name/desc/
                # cost 都读不出来、被 parse_legendary_actions 跳过的行仍是缺口。
                if name in captured_legendary:
                    captured_legendary.remove(name)
                    continue
                dropped.append(f"{name} (Legendary Action)")
                continue
            # Bonus 动作仍是缺口；Reaction 里只有 Parry 有消费者（S0-MM6）。
            if any(row.get("id") == name.strip().lower().replace(" ", "_")
                   for row in map_reactions([action])):
                # Parry 现在照原文的固定值落地（S0-MM8h），能映射就是没有缺口。
                continue
            if kind == "BONUS_ACTION":
                # S0-MM9A：能解析成存档动作的已经在 map_actions 里落地，走到这里
                # 的都是别的形状。把"别的形状"分成可读的几类，账本才看得出下一步
                # 该做哪一片（MM9B 形态 / MM9C 位移 / 施法 / 预算转换）。
                if parse_named_spellcasting_action(action, primary_spellcasting) is not None:
                    continue
                if parse_shape_shift(action, size) is not None:
                    continue
                if parse_move_grant(action) is not None:
                    continue
                if parse_convert_action(action) is not None:
                    continue
                if parse_teleport_action(action) is not None:
                    continue
                if parse_rampage_action(action, attacks) is not None:
                    continue
                if not bonus_action_maps_to_save(action):
                    dropped.append(f"{name} (Bonus Action: {_bonus_action_shape(desc)})")
                    continue
                # S0-MM17 review：能解析成 save action 也要查 `_claimed_rider_gap`，
                # 否则附赠动作里没落地的那半句原文会借"已映射"混成零缺口。
                parsed_save = parse_save_action(action) or {}
                riders = [
                    row for row in
                    [*(parsed_save.get("on_fail") or []),
                     *(parsed_save.get("on_success") or [])]
                    if "damage" not in row
                ]
                gap = _claimed_rider_gap(name, desc, riders)
                if gap:
                    dropped.append(gap)
                continue
            dropped.append(f"{name} ({kind.replace(chr(95), chr(32)).title()})")
            continue
        if name.strip().lower() == "multiattack":
            if parse_multiattack(action, attacks, mapped_actions) is None:
                reason = multiattack_gap(action, mapped_actions)
                dropped.append(f"{name} ({reason})" if reason else name)
            continue
        if name.strip().lower() == "spellcasting":
            if parse_spellcasting_action(action) is not None:
                continue
        if parse_named_spellcasting_action(action, primary_spellcasting) is not None:
            continue
        if parse_teleport_action(action) is not None:
            continue
        if kind == "ACTION" and name in mapped:
            gap = _claimed_rider_gap(name, desc, list(mapped[name].get("riders") or []))
            if gap:
                dropped.append(gap)
            continue
        save_action = parse_save_action(action)
        if save_action is not None:
            # 只判"落地的 rider 里有没有它的位置"，不按句裁：save 动作的
            # 伤害句本身不含线索，而失败句里的条件正是要找的东西。
            if _CLAIMS_AN_AREA.search(desc) and save_action.get("area") is None:
                # 原文写了"每个生物在一个区域内"，而区域抄不出来：这条动作会被
                # 静默当成单体。宁可记缺口，也不让目录宣称一个它做不到的范围。
                dropped.append(f"{name} (area)")
            riders = [
                row for row in
                [*(save_action.get("on_fail") or []), *(save_action.get("on_success") or [])]
                if "damage" not in row
            ]
            gap = _claimed_rider_gap(name, desc, riders)
            if gap:
                dropped.append(gap)
            continue
        dropped.append(name)
    for trait in record.get("traits") or []:
        mapped = map_traits([trait])
        if not mapped:
            if parse_trait_ability_rules(trait):
                continue
            dropped.append(str(trait.get("name") or ""))
            continue
        if str(mapped[0].get("id") or "") == "hold_breath" and not mapped[0].get("params"):
            dropped.append(f"{trait.get('name')} (duration)")
            continue
    return sorted({name for name in dropped if name})


def main() -> int:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    # open5e 拒绝没有 User-Agent 的请求（403），与内容无关。
    opener.addheaders = [("User-Agent", "diceframe-srd-import/1.0")]
    global CR_MAX
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-cr", type=float, default=CR_MAX,
                        help="highest challenge rating to import (default 30)")
    CR_MAX = parser.parse_args().max_cr
    records = fetch_all(opener)
    monsters: list[dict] = []
    skipped: dict[str, list[str]] = {}
    incomplete: dict[str, list[str]] = {}
    for record in records:
        gaps = unmapped(record)
        entry = map_record(record)
        if gaps:
            # CR 0–1 是已交付档位：条目保留（删条目是独立决定），但缺口如实列出。
            # 更高的档位只收完整的，避免"库里有这只、它的招牌能力是空气"。
            if float(record.get("challenge_rating") or 0) <= DELIVERED_CR:
                incomplete[entry["id"]] = gaps
            else:
                skipped[entry["id"]] = gaps
                continue
        monsters.append(entry)
    monsters.sort(key=lambda row: (row["cr"], row["name"]))
    missing_attacks = [row["id"] for row in monsters if not row["attacks"]]
    payload = {
        "schema_version": 1,
        "kind": "monster_catalog",
        "id": "srd_monsters",
        "source_ref": "srd-5.2.1:p344-364:stat-blocks",
        # 目录是 bundle 实体，头字段缺失会让整个 ruleset 加载失败。
        "automation_level": "deterministic",
        "entries": monsters,
        # 目录级、不是条目级：条目要过 `validate_enemy_profiles`，而那是
        # `combat.start` 的同一个闭集边界。这两张表只给内容方查账用。
        "incomplete": dict(sorted(incomplete.items())),
        "skipped": dict(sorted(skipped.items())),
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"{len(monsters)} creatures (CR <= {CR_MAX:g}) -> {OUTPUT}\n"
        f"  incomplete: {len(incomplete)}  skipped: {len(skipped)}"
    )
    if missing_attacks:
        print(f"no attacks parsed: {', '.join(missing_attacks)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Shared identifiers, errors, and dice primitives for D&D 2024 combat stages."""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from typing import Any

from ..timeunits import ROUNDS_PER_MINUTE, duration_turns


DICE_RE = re.compile(r"^(\d+)d(\d+)([+-]\d+)?$")
# 减伤/反击类骰公式必须是纯 NdM（正骰数、正面数、不带加值）。
NDM_DICE_RE = re.compile(r"^([1-9]\d{0,2})d([1-9]\d{0,3})$")
# 徒手打击的 canonical 攻击引用：它是每个 player-like actor 的天然攻击能力，
# 不是捆绑物品，因此没有 "item:" 前缀，也永远不写入 equipment.item_refs。
UNARMED_STRIKE_REF = "unarmed_strike"
# 狂暴至多持续 10 分钟；一轮 6 秒，即 100 轮。
RAGE_MAX_ROUNDS = 100
# 掷先攻时可以选择使用的开场能力。声明只能出现在 combat.start 的
# ``initiative_choices`` 里，且只能表达"用不用"，不能带任何数量或骰值。
INITIATIVE_CHOICES = frozenset({"uncanny_metabolism", "persistent_rage"})
# 15 级的持久狂暴用这个 duration 记账：它不靠每回合续期维持，
# 只被 Unconscious 与真实穿上重甲提前结束。
PERSISTENT_RAGE_DURATION = "persistent_rage"
# 传奇动作规划期的事件投影在这份 combat 副本上挂一张非敌方角色的
# {actor_id: {hp, temp_hp, conditions}} 覆写表；只有临时副本会带这个键，
# 永远不会进入落盘状态。读取点 `_build_base_actor_view` 与写入点
# `project_combat_after_events` 共用同一个名字。
PROJECTED_ACTORS_KEY = "projected_actors"
# 英雄激励溢出的可选转让决策：不阻塞回合、休息或传奇动作窗口。
HEROIC_TRANSFER_DECISION = "heroic_inspiration_transfer"

# 怪物尺寸（S0-MM1）。顺序即大小序：比较只能走 ``size_at_most``，不要在
# 各处自己比较字符串——"large 比 medium 大"这种事实只应该写一次。
SIZE_CODES = ("tiny", "small", "medium", "large", "huge", "gargantuan")


def size_at_most_step(size: str, base: str) -> bool:
    """Whether ``size`` is no more than one step above ``base``.

    Unarmed Strike's Grapple option reaches "no more than one size larger than
    you" -- one step, not "at most": a Medium grappler may seize a Large
    creature and nothing bigger.  Unknown sizes are refused, same as
    :func:`size_at_most`.
    """

    if size not in SIZE_CODES or base not in SIZE_CODES:
        return False
    return SIZE_CODES.index(size) <= SIZE_CODES.index(base) + 1


def size_at_most(size: str, limit: str) -> bool:
    """Whether ``size`` is no larger than ``limit``; unknown is always False.

    尺寸未知时一律不满足上限（fail closed）：Trip 只对 Large 或更小生效，
    Repelling Blast 只推 Large 或更小的目标——"不知道多大"不是"够小"。
    """

    if size not in SIZE_CODES or limit not in SIZE_CODES:
        return False
    return SIZE_CODES.index(size) <= SIZE_CODES.index(limit)


def save_action_target_size_error(
    action: Mapping[str, Any], target: Mapping[str, Any], target_id: str,
) -> str:
    """Return why ``target`` violates the action's ``max_target_size``.

    Empty string means the target is allowed.  Unknown sizes fail closed, but
    report themselves separately from "too large" so the log names the real
    cause.  Both the standalone save-action entry and the Multiattack entry use
    this, so the two never drift apart.
    """
    declared = action.get("max_target_size")
    if declared is None:
        return ""
    size = str(target.get("size") or "")
    if size_at_most(size, str(declared)):
        return ""
    if size not in SIZE_CODES:
        return f"save action target {target_id} has no known size"
    return f"save action target {target_id} is too large for this action"


def slot_available(economy: Mapping[str, Any] | None, slot: str) -> bool:
    """Whether the actor still holds the named action-economy slot.

    ``slot`` is an economy key such as ``action`` or ``bonus_action``.  This is
    the availability question only; the matching payment is the ``spent`` event
    a resolution emits, so the two never read the economy in different ways.
    """

    if not slot:
        return False
    return int((economy or {}).get(slot, 0) or 0) > 0

# 18 级卓越防御：一条自带"除 Force 外全部抗性"的条件。它既不是 ``combat``
# （战斗结束不等于一分钟到）也不是回合域（它按分钟计时），因此有自己的
# duration，并靠 duration_minutes + 到期轮数两个上限之一结束。
SUPERIOR_DEFENSE_CONDITION = "superior_defense"
SUPERIOR_DEFENSE_DURATION = "superior_defense"
# 回合开始窗口的关闭事件。窗口本身存在 economy 上（它不消耗任何经济，只是
# "此刻允许支付"的记号），所以关闭它同样是一条事件，而不是某处直接改状态。
TURN_WINDOW_CLOSED_EVENT = "dnd2024.turn_window.closed"
# 驱散亡灵与神圣感知各自的条件域。前者是"每个受影响生物身上的一分钟状态"
# （目标自己的回合按轮推进），后者是"施法者自己身上的一段侦测"（按分钟计时，
# 失能即结束），两者都不属于 combat 域，所以各有一个 duration。
TURN_UNDEAD_DURATION = "turn_undead"
TURN_UNDEAD_MAX_ROUNDS = 10
DIVINE_SENSE_CONDITION = "divine_sense"
DIVINE_SENSE_DURATION = "divine_sense"
# Gaze of Two Minds (S0-F42): a link on the caster that expires at the end of
# the caster's next turn unless maintained.  The linked creature's id rides on
# the condition's meta; `caster_next_turn_end` already owns the expiry sweep.
GAZE_OF_TWO_MINDS_CONDITION = "gaze_of_two_minds"
GAZE_OF_TWO_MINDS_FEATURE = "gaze_of_two_minds"
GAZE_OF_TWO_MINDS_DURATION = "caster_next_turn_end"
# 圣洁武器绑定的是一把具体的武器引用，因此它是"持有者身上 + weapon_ref"的
# 一段状态，按世界时钟计时（十分钟），也按装备协调结束（不再携带该武器）。
SACRED_WEAPON_CONDITION = "sacred_weapon"
SACRED_WEAPON_DURATION = "sacred_weapon"
# 守护至圣斩给的是"下一次施放至圣斩之后到你下一回合开始"的一段掩蔽。它挂在
# 圣武士自己身上而不是逐个盟友身上：掩蔽的范围是灵光，离开就失去、回到灵光
# 且未到期就恢复，逐个复制到盟友身上反而做不到这一点。
SMITE_OF_PROTECTION_CONDITION = "smite_of_protection"
SMITE_OF_PROTECTION_DURATION = "actor_turn_start"
# 斥退敌人给的是"一分钟或直到受伤"的 Frightened，另加一条"每回合只能三选一"
# 的限制。一分钟在回合制里同样是十个自己的回合，所以和 Turn Undead 共用同一套
# 计数逻辑，而不是另立一个计时器。
ABJURE_FOES_DURATION = "abjure_foes"
#: S0-F30：恐惧来自 Berserker 的特性而不是圣武士的引导神力，时长同为一分钟，
#: 但解除条件与免疫来源不同，所以它是自己的 duration 而不是复用上面那条。
MINUTES_PER_DAY = 1440


def world_clock_minutes(instance: Any) -> int | None:
    """Absolute logical minute of the world clock, or ``None`` when unset.

    ``None`` means the game has no world clock at all -- distinct from a real
    clock that reads minute 0 (day 1, 00:00).  Callers that stamp a fact with an
    absolute moment (death clock, revive window) use this to avoid inventing a
    `0` that would look like a tracked time.

    与 ``ruleset_rest._rest_tick`` 同一口径。这里**不 import** ``world_state``：
    ``src.rulesets`` 不许直接触达 World Runtime，只能读已经投影在 instance 上的
    时钟字段——换算公式与 ``engine.world.contracts.clock_minutes`` 一致。
    """

    state = getattr(instance, "world_state", None)
    raw = state.get("clock") if isinstance(state, dict) else None
    if not isinstance(raw, dict):
        payload = getattr(state, "payload", None)
        raw = payload.get("clock") if isinstance(payload, dict) else None
    if not isinstance(raw, dict):
        return None
    day, minute = raw.get("day"), raw.get("minute")
    if isinstance(day, bool) or not isinstance(day, int) or day < 1:
        return None
    if isinstance(minute, bool) or not isinstance(minute, int):
        return None
    if not 0 <= minute < MINUTES_PER_DAY:
        return None
    return (day - 1) * MINUTES_PER_DAY + minute


def world_minutes(instance: Any) -> int:
    """Absolute logical minute of the world clock; 0 when unset."""

    value = world_clock_minutes(instance)
    return 0 if value is None else value


INTIMIDATING_PRESENCE_DURATION = "intimidating_presence"
#: 诡诈打击的淬毒与击昏给的是"一分钟"，按目标自己的回合计数（10 个回合）。
#: 不复用 ``INTIMIDATING_PRESENCE_DURATION``：那个名字是特性的名字，不是
#: 时长的名字，借用会让"哪条特性给的"与"持续多久"混成一个键。
ONE_MINUTE_DURATION = "one_minute"
#: S0-MM14：Sleep Breath 的二级失败是"昏迷 10 分钟"（100 个持有者回合）。
#: 战斗内按持有者的回合计数器到期，和一分钟同一套机制。
TEN_MINUTE_DURATION = "10_minute"
#: 一分钟在回合制里是十个自己的回合（比值见 ``timeunits.ROUNDS_PER_MINUTE``），
#: 不是十轮——被震慑之类错过的回合不该白送时长。
#: 比值只在 ``timeunits`` 定义一次，这里保留旧名字。
ONE_MINUTE_ROUNDS = ROUNDS_PER_MINUTE
#: 码 → 轮数。**唯一一张表在 ``timeunits.duration_turns``**：条件记账
#: （``TURNS_SCOPED_DURATIONS``）、法术时长（``spells.duration``）都从那里读，
#: 不再各解析一遍。这里保留同名再导出，旧导入路径不变。
#:
#: 为什么同一件事有两种拼写：特性目录写 ``one_minute``，法术目录写 ``1_minute``，
#: 两处都早于这张表。把它们统一成一套要改事件字面（``charm_person`` 的
#: ``1_hour`` 已经进了用例断言），所以表认两套，写出的仍是内容里那一个。
#: 按回合推进、由条件自己的计数器到期的时长。它是 ``duration_turns`` 的
#: **子集**：``target_turn_start`` 这类也按回合结束，但由 reducer 的
#: ``_TURN_SCOPED_DURATIONS`` 处理，不进这张表。
TURNS_SCOPED_DURATIONS = frozenset({
    TURN_UNDEAD_DURATION, ABJURE_FOES_DURATION, INTIMIDATING_PRESENCE_DURATION,
    ONE_MINUTE_DURATION, TEN_MINUTE_DURATION,
})
#: 目录里 "N unit" 写法 → **同一段长度**在 `TURNS_SCOPED_DURATIONS` 里的标记。
#:
#: 为什么要换码而不是把 `1_minute` 直接加进集合：集合里的码不只有"长度"，
#: 还有"哪条特性给的"（`turn_undead`…）和持有者自己的到期规则；把每个数字
#: 形态都塞进去，集合就同时承担了两件事。换码只发生在**带计数器**的那条路径
#: （`expiring` tier），有维护者的条件原样保留内容里的写法。
#:
#: ``1_hour`` 不在这张表里：它现在落不到按回合推进的分支（`duration_turns`
#: 给出 600 轮，但集合里没有对应的"一小时"标记）。那条路径要等"分钟/小时在
#: 战斗内是否该按回合数走"定下来再开——见 GAP-55 的后续条目。
TURNS_SCOPED_DURATION_MARKS: dict[int, str] = {
    ONE_MINUTE_ROUNDS: ONE_MINUTE_DURATION,
    ONE_MINUTE_ROUNDS * 10: TEN_MINUTE_DURATION,
}


def stamp_expiry_tier(applied: dict[str, Any], duration_code: str) -> None:
    """Give an applied condition a turn counter iff no *maintainer* holds it.

    This is the ``lifetime`` tier decision, kept next to the table it reads:

    * length expressible in turns, no maintainer -> ``expiring``: the deadline
      must exist, so ``turns_remaining`` goes on and ``duration`` is rewritten
      to the code the expiry sweep knows (same length, other spelling);
    * anything with a maintainer -> ``maintained``: the maintainer ends it, and
      a counter would make the condition expire while it still holds.

    The only maintainer is concentration.  ``save_repeat`` is **not** one: it is
    an extra chance to break out early, while the printed duration still ends
    the spell when every save fails -- Blindness/Deafness is "1 minute, repeat
    the save at the end of each turn". Both facts therefore travel together.

    The maintainer is read from ``applied["concentration_owner"]``, which the
    caller sets while building the event; it must **not** be read from
    ``applied["save_repeat"]``, which the caller writes only afterwards -- a
    guard asking that key answers "no maintainer, ever", which is how the first
    version of this check became dead code (S0-SP4).
    """

    if applied.get("concentration_owner"):
        return
    turns = duration_turns(duration_code)
    mark = TURNS_SCOPED_DURATION_MARKS.get(turns or 0, "")
    if not mark:
        return
    applied["turns_remaining"] = turns
    # 不另起 `duration_text` 保留原文：公共事件 feed 的字段白名单里没有它，
    # 写进去只会被静默丢弃（`runtime._recent_combat_events`）。
    applied["duration"] = mark
def _meta_int(meta: Mapping[str, Any], key: str) -> int | None:
    value = meta.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def action_usage_available(actor: Mapping[str, Any], action_id: str) -> bool:
    """Whether an action/attack usage row still allows another use (GAP-104)."""

    stored = (actor.get("usage") or {}).get(action_id)
    stored = stored if isinstance(stored, Mapping) else {}
    return bool(stored.get("available", True))


def condition_sustain_rank(meta: Mapping[str, Any]) -> tuple[int, int, int, int, int]:
    """How hard one condition instance is to end, as a comparable tuple.

    Used only when a second source applies the same condition code while it is
    already active (the condition map is keyed by code).  Higher outlives
    lower:

    * ``while_worn`` (an equipped item sustains it) outranks any pure timer;
      among worn sources the one with no clock outranks one that also expires;
    * ``until_removed`` has no automatic ending at all, so it outranks every
      finite timer: a one-turn source of the same condition must not shorten
      a monster-inflicted condition that only an explicit removal clears;
    * a world-clock expiry (``expires_at_minute``) outranks a combat turn
      counter or ``duration: combat``; a later absolute minute wins, and for
      the same clock fewer ``ends_on`` triggers is more durable;
    * a turn counter outranks a bare ``duration: combat``; more remaining
      turns wins;
    * anything else (markers without a lifetime) ties and the newer call wins.
    """

    if not isinstance(meta, Mapping):
        return (0, 0, 0, 0, 0)
    while_worn = 1 if (
        meta.get("while_worn") is True and str(meta.get("item_ref") or "")
    ) else 0
    expires = _meta_int(meta, "expires_at_minute")
    turns = _meta_int(meta, "turns_remaining")
    ends_on = meta.get("ends_on")
    triggers = len(ends_on) if isinstance(ends_on, list) else 0
    if while_worn:
        return (
            4,
            0 if expires is not None else 1,
            expires if expires is not None else 0,
            turns if turns is not None else 0,
            -triggers,
        )
    if str(meta.get("duration") or "") == UNTIL_SWALLOW_ENDS_DURATION:
        # Swallowed states outlive turn timers; an explicit until_removed source
        # still wins (second element 0 > -1).
        return (3, -1, 0, 0, 0)
    if str(meta.get("duration") or "") == UNTIL_REMOVED_DURATION:
        return (3, 0, 0, 0, 0)
    if expires is not None:
        return (2, expires, turns if turns is not None else 0, -triggers, 0)
    duration = str(meta.get("duration") or "")
    if turns is not None or duration in TURNS_SCOPED_DURATIONS or duration == "combat":
        return (
            1,
            turns if turns is not None else 0,
            0 if duration == "combat" else 1,
            -triggers,
            0,
        )
    return (0, -triggers, 0, 0, 0)


def prefer_condition_meta(
    existing: Any, incoming: Mapping[str, Any],
) -> Mapping[str, Any]:
    """Pick the meta a repeated ``condition.applied`` leaves on the code.

    The state stores one entry per condition code, so a second source used to
    overwrite the first one's ending facts: a successful Hide (or a potion)
    could replace a worn ring's ``while_worn`` link, or a shorter source could
    drop a longer source's clock/turn deadline.  Keep the more durable source
    instead; an equal-or-stronger incoming source still replaces (that is what
    makes re-drinking a potion refresh its expiry and makes the latest equal
    source authoritative).  Concentration providers keep the old overwrite
    behaviour because their lifecycle is owned by the concentration cascade.
    """

    if not isinstance(existing, Mapping):
        return incoming
    if existing.get("concentration_owner") or incoming.get("concentration_owner"):
        return incoming
    if condition_sustain_rank(incoming) >= condition_sustain_rank(existing):
        return incoming
    return existing


# 只有世界时钟能结束的效果：它们不参与回合域到期，也不随战斗结束消失。
WORLD_CLOCK_DURATIONS = frozenset({DIVINE_SENSE_DURATION, SACRED_WEAPON_DURATION})
# GM 用裁定原语施加的状态没有"来源生物"，也不带额外的回合计数，所以只认
# 不依赖这两样东西的时长标记。带来源的（caster_turn_end、attacker_next_turn_start）
# 对它永远不会到期，认计数器的（TURNS_SCOPED / WORLD_CLOCK）则会立刻或永不结束。
GM_CONDITION_DURATIONS = frozenset({
    "combat", "actor_turn_start", "target_turn_start", "target_turn_end",
})


def combat_turn_slots(combat: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The authoritative turn schedule: one slot per turn, not per actor.

    A Thief's Reflexes grants a second turn in round one, so "who acts now"
    cannot be answered from the deduplicated ``initiative`` list.  ``initiative``
    keeps its meaning ("who is in this combat"); ``turn_slots`` answers the
    schedule.  Combats started before this slice carry no slots and fall back to
    one slot per Initiative entry, so their order is unchanged by a read.
    """

    slots = combat.get("turn_slots")
    if isinstance(slots, list):
        rows = [
            slot for slot in slots
            if isinstance(slot, dict) and str(slot.get("actor_id") or "")
        ]
        if rows:
            return rows
    return [
        {
            "slot_id": f"{actor_id}#1", "actor_id": str(actor_id),
            "initiative_total": 0, "kind": "normal",
        }
        for actor_id in combat.get("initiative") or []
    ]


def current_turn_slot(combat: Mapping[str, Any]) -> dict[str, Any] | None:
    """The slot whose turn it is, or ``None`` when the schedule is inconsistent."""

    slots = combat_turn_slots(combat)
    index = int(combat.get("turn_index", 0) or 0)
    if not slots or not 0 <= index < len(slots):
        return None
    return slots[index]


def thrown_at_range(weapon: Mapping[str, Any], distance: int | None) -> bool:
    """Whether this attack uses a weapon's thrown/ranged form beyond its reach.

    Two data shapes carry both a melee reach and a farther form: the combat
    catalog's melee thrown weapons (``range`` is the reach, ``thrown_range`` is
    the thrown form) and monster attacks printed "reach 5 ft. or range 20/60
    ft." (``range`` is the reach, ``ranged`` holds the far form).  Past the
    reach only the far form is legal, so the distance decides which one the
    attack is using.  A pure ranged weapon (``ranged: true``) is not a thrown
    melee weapon and is classified by :func:`weapon_attack_is_ranged`
    directly; an unknown distance fails closed to the in-hand form.

    This is the single distance exit: :func:`weapon_attack_is_ranged` (and
    through it :func:`rider_attack_kind` and
    ``reaction_spells.attack_is_ranged``) delegates every dual-form weapon
    here, so the riders, the melee/ranged flags and the reaction windows
    cannot disagree about where the reach ends.
    """

    ranged = weapon.get("ranged")
    if bool(weapon.get("unarmed")) or (
        bool(ranged) and not isinstance(ranged, Mapping)
    ):
        return False
    if isinstance(ranged, Mapping):
        if int(ranged.get("range") or 0) <= 0:
            return False
    elif int(weapon.get("thrown_range") or 0) <= 0:
        return False
    if distance is None:
        return False
    reach = int(weapon.get("range", 5) or 5)
    return int(distance) > reach


def weapon_attack_is_ranged(
    weapon: Mapping[str, Any], distance: int | None = None,
) -> bool:
    """Whether this weapon attack roll uses a ranged form (S0-RG2/RG3).

    The one classification behind the close-combat gate, Flanking, Brutal
    Strike's Disadvantage check, :func:`rider_attack_kind` and
    ``reaction_spells.attack_is_ranged``, so preview, validation, settlement
    and the reaction windows cannot drift apart.

    Dual-form weapons -- melee thrown weapons (``thrown_range``) and
    stat-block attacks printed "reach 5 ft. or range 20/60 ft." (``ranged``
    mapping) -- make a ranged attack only past their reach, asked once through
    :func:`thrown_at_range`.  A pure ranged weapon (``ranged: true``) is
    always ranged.  A pure stat-block ranged attack carries ``range`` /
    ``long_range`` with no ``ranged`` flag at all; melee stat-block attacks
    reach 5 or 10 feet, so a reach beyond 10 is the ranged form.  Unarmed
    strikes are always melee, and an unknown distance fails closed to the
    in-hand (melee) form for dual-form weapons.
    """

    if bool(weapon.get("unarmed")):
        return False
    ranged = weapon.get("ranged")
    if isinstance(ranged, Mapping):
        return thrown_at_range(weapon, distance)
    if bool(ranged):
        return True
    if int(weapon.get("thrown_range") or 0) > 0:
        return thrown_at_range(weapon, distance)
    return int(weapon.get("range", 5) or 5) > 10


def rider_attack_kind(
    weapon: dict[str, Any], distance: int | None = None,
) -> str:
    """Which ``attack_kinds`` value this weapon qualifies as.

    The three hit riders (Radiant, Divine, Primal) declare overlapping but not
    identical kinds: Radiant Strikes names "melee weapon or Unarmed Strike",
    Divine Strike just "a weapon", Primal Strike adds a Beast form's attack.
    Validation and resolution both need the same classification, so it lives
    here rather than being guessed twice.

    ``distance`` makes the in-hand / thrown split positional: a melee weapon
    with a thrown form (or a stat-block attack with a ranged form) is a
    ``ranged_weapon`` once the target is beyond its melee reach.  Omitting the
    distance keeps the in-hand answer (fail closed).  The weapon/ranged
    question is delegated to :func:`weapon_attack_is_ranged`, so the rider
    kind and RG2's melee flag always answer the same thing.
    """

    if bool(weapon.get("unarmed")):
        return "unarmed_strike"
    return (
        "ranged_weapon" if weapon_attack_is_ranged(weapon, distance)
        else "melee_weapon"
    )


#: 一条"命中附伤"声明可以点名的攻击种类。取值就是 `rider_attack_kind` 能返回的
#: 三种，再加上家族名 `weapon`（近战与远程都算，徒手不算）。
#:
#: 与 `features/validation.py` 的 `_RIDER_ATTACK_KINDS` 同一个词汇表，但**没有**
#: 合并成一份：那份属于特性目录，特性包不 import combat 包，反向引入会多一条
#: 依赖边去换一个四元组。合并留给"特性目录与战斗目录共用词汇"的那一片。
ATTACK_KINDS = frozenset({
    "weapon", "melee_weapon", "ranged_weapon", "unarmed_strike", "pact_weapon",
})


def attack_kind_matches(
    declared: Collection[str], kind: str, *, pact_weapon: bool = False,
) -> bool:
    """这次攻击是否落在声明的种类里（命中附伤与命中触发共用一条判据）。

    ``weapon`` 是家族名而不是某一种武器：它覆盖近战与远程，但**不**覆盖徒手
    ——"attacks with weapons" 在规则里从不包括 Unarmed Strike。``pact_weapon``
    不是第四种武器：它回答"这次攻击用的这把武器是不是契约武器"，只有武器
    自身带着服务端标记（``weapon['pact_weapon']``）时才成立。声明为空表示
    这条附伤没有任何一次命中成立，所以是 ``False`` 而不是"全匹配"。

    ``pact_weapon`` 是通用的攻击类别（Pact of the Blade 的当前契约武器）：
    它只由调用方传入的 ``pact_weapon`` 事实回答，不从 ``kind`` 推断——契约
    武器本身仍是一把近战或远程武器。
    """

    if not declared:
        return False
    if kind in declared:
        return True
    if pact_weapon and "pact_weapon" in declared:
        return True
    return "weapon" in declared and kind != "unarmed_strike"


#: GM surface-contact adjudication vocabulary.  ``stone`` means the creature is
#: on or touching a stone surface (floor, wall, ceiling); ``air`` touches no
#: surface; ``other`` touches a non-stone surface; ``none`` clears the claim.
SURFACE_INTENT_FIELD = "surface"
SURFACE_CONTACTS = ("stone", "air", "other", "none")

INTENT_TYPES = frozenset({
    "encounter.ready", "encounter.unready", "combat.start", "combat.end", "combat.message",
    # GM 撤销一次待确认的遭遇请求。请求只在等 GM 点头；在点头或摇头之前，
    # 后来的请求进不来，结局也结算不了——摇头得是一条正式的意图。
    "encounter.dismiss",
    # C2A：GM 声明某个目标当前处于什么掩护等级（剧场模式）。
    "combat.set_cover",
    "combat.set_obscurement",
    # S0-GEO7 E5：GM 在战斗中途开关一扇门。门是场地事实而不是谁的回合动作，
    # 所以它读的是墙的稳定身份（canonical_id），不是坐标。
    "combat.set_door",
    # 石面/空中等表面接触是桌子上的判断（"他正站在石地上"），只有 GM 能声明；
    # 维度让矮人石中精妙与震颤感知定位有可核实的场景事实，而不需要世界地面模型。
    "combat.set_surface",
    # G16：GM 裁定原语——施加/移除规则书里的状态。法术/特性/物品自己产生的
    # 效应不在施加范围内，但 GM 可以移除它们（清理动作）。
    "gm_condition",
    "attack", "cast_spell", "activate_item", "move", "dash", "dodge", "disengage", "hide", "end_turn",
    # S0-F35c: the owner forgoes one attack so their chained familiar attacks with its Reaction.
    "familiar_attack",
    "death_save", "stabilize", "decision.resolve",
    # 一次裸属性检定。成本由调用方声明（可能是动作、附赠动作或免费）：
    # 规则里它既可能是"花动作开锁"，也可能是对抗/失败窗口的一部分。
    "ability_check",
    # S0-F26：Circle of the Land 的主动能力。Land's Aid 仍走自己的意图；
    # Nature's Sanctuary 已迁到 class_capability（两条声明），不再有专用意图。
    "land_aid",
    # 职业特性提供的战斗能力：Combat 只认 capability id、动作/资源成本与底层
    # canonical action，"哪个职业在第几级授予它" 由 feature boundary 回答。
    "class_capability",
    # F19：把标记的额外伤害转给 30 尺内的第二个目标。
    "superior_hunters_prey",
    # S0-MM3b：一次动作里做若干次攻击。它不是"多打几次 attack"——那会各付
    # 一次动作；也不是一次的别名——它的结果是一个批次里的 N 次攻击。
    "multiattack",
    # S0-MM3c：目标掷一次豁免，失败吃全额、成功吃（数据声明的）半伤。
    # 掷骰由服务端做，客户端只提交动作 id。
    "save_action",
    # MONSTER-LEGENDARY LA-S1：另一生物回合结束后的传奇动作窗口动词。
    "legendary_action",
    "legendary_action.skip",
    # MC-S1：敌人用 stat block 上印刷的施法列表施放法术。与 cast_spell 分开，
    # 所以不会走玩家法术位/超魔/已知法术规则，也不会误开反制窗口。
    "spellcasting",
    # S0-MM9B：敌人的形态切换。它不是 Wild Shape——那条是角色级状态（已知形态表、
    # 持续等级/2 小时、写进角色卡），走 class_capability；敌人的形态只是这一场
    # 战斗里的样子（尺寸与速度覆盖），跟着 ``combat["enemies"]`` 生灭。
    "form.change",
    # S0-MM3e：从条件内部解除它。要求（DC / 允许的检定 / 成本）全部来自
    # 状态：实例给 DC，注册表给形状。客户端只能选"用哪个能力挣"。
    "escape",
    # 起身：花一半速度解除自己的 Prone。不是动作，所以与 escape 分开。
    "stand_up",
    # S0-MM17：解除“附着”关系。附着者花移动自脱，或宿主/5 尺内生物花一个
    # 动作拉开——两条成本都从附着记录里读，不靠客户端声明。
    "detach",
    # S0-MM19：吞下——把已被自己擒抱的目标吞进腹中（豁免版/无豁免版由动作
    # 声明决定），以及吞人者倒下后花移动从尸体里爬出。
    "swallow",
    "swallow_escape",
    # S0-MM22：stat block 的传送动作（blink dog / marilith / balor / nalfeshnee）。
    # 传送不是移动：不花移动力、不引借机、无视墙体，落点由 teleport_plan 回答。
    "teleport",
    # S0-MM23：Rampage——伤害到已 Bloodied 目标后花附赠动作，拿半速移动与
    # 一次指定攻击的免费攻击授予。
    "rampage",
})
# 归零前的存活决策（Relentless Rage）：伤害已被掷出并挂起，HP 尚未改变。
# 它和其它 pending decision 一样由 resolution 结算、reducer 记账，区别只在
# 开窗者是 reducer —— 只有它知道"扣完临时 HP 之后是否真的到 0"。
RELENTLESS_RAGE_DECISION = "relentless_rage"
# 物种受击反应（'when you take damage'）：伤害已掷出并挂起，等待本人决定
# 是否花反应减伤/反击。由 reducer 在统一伤害落点开窗，所以豁免、自动、
# 区域、持续伤害与攻击命中走同一条决策路径。
SPECIES_DAMAGE_REACTION_DECISION = "species_damage_reaction"
# 通用触发窗口（第一片：after_damage）。public decision 的 kind；旧
# ``species_damage_reaction`` 只作为存档里旧 pending decision 的解码兼容保留。
TRIGGER_WINDOW_DECISION = "trigger_window"
AFTER_DAMAGE_TRIGGER = "after_damage"
# 这两个内部键写在伤害事件上：`handled` 表示攻击命中路径已经给过物种反应
# 窗口（reducer 只对物种 offer 去重，法术 offer 仍开窗），`resolved` 表示
# 这一次挂起的伤害已经结算完毕。``trigger_window_resolved`` 属于通用窗口。
SPECIES_REACTION_HANDLED_KEY = "species_reaction_handled"
SPECIES_REACTION_RESOLVED_KEY = "species_reaction_resolved"
TRIGGER_WINDOW_RESOLVED_KEY = "trigger_window_resolved"
# 命中链（damage_window / savage_attacker / hit_trigger）上的待处理反击：
# 反击必须等这一击伤害真正提交后才执行，所以随 next_decision 一路传递。
SPECIES_RETALIATION_KEY = "deferred_species_retaliation"
# Savage Attacker: offered on a weapon hit, before the damage is revealed, so
# "use either roll" cannot become "look at the roll, then decide".
SAVAGE_ATTACKER_DECISION = "savage_attacker"
OPPORTUNITY_ATTACK_DECISION = "opportunity_attack"
# 该决策只能写回这一处角色特性状态；未知键必须 fail closed，不能变成通用
# character 写入口。同一个闭集也是 combat actor view 的投影范围：战斗读不到
# 的状态，reducer 就不该写，休息引擎也不该写第二种形状。
FEATURE_STATE_KEYS = {
    "relentless_rage": frozenset({"next_dc"}),
    "fiendish_resilience": frozenset({"damage_type"}),
    # S0-F28：超魔选项是角色级选择。不投影它，战斗里的 known 就恒为空，
    # 所有选项都会以 "not known" 被拒。
    "metamagic": frozenset({"known"}),
}


class CombatIntentError(ValueError):
    """Raised when a combat intent or state is structurally invalid.

    ``code`` lets a refusal keep its stable machine code (for example
    ``death_time_unknown``) instead of collapsing to ``INVALID_INTENT`` at the
    engine boundary.
    """

    def __init__(self, message: str, *, code: str = "") -> None:
        super().__init__(message)
        self.code = code


def canonical(sheet: dict[str, Any]) -> dict[str, Any]:
    nested = sheet.get("ruleset_character")
    if isinstance(nested, dict):
        return nested
    if sheet.get("rule_binding"):
        return sheet
    raise CombatIntentError("professional character is missing canonical state")


def player_actor(uid: str) -> str:
    return f"player:{uid}"


def companion_actor(companion_id: str) -> str:
    return f"companion:{companion_id}"


def enemy_actor(enemy_id: str) -> str:
    return f"enemy:{enemy_id}"


def summon_actor(summon_id: str) -> str:
    return f"summon:{summon_id}"


def actor_kind(actor_id: str) -> tuple[str, str]:
    if actor_id.startswith("player:"):
        return "player", actor_id.removeprefix("player:")
    if actor_id.startswith("companion:"):
        return "companion", actor_id.removeprefix("companion:")
    if actor_id.startswith("enemy:"):
        return "enemy", actor_id.removeprefix("enemy:")
    if actor_id.startswith("summon:"):
        return "summon", actor_id.removeprefix("summon:")
    return "", ""


def actor_side(kind: str) -> str:
    """kind → 阵营的统一入口；敌我判断必须基于 side，而不是 kind。"""
    return {
        "player": "party", "companion": "party", "summon": "party",
        "enemy": "enemy",
    }.get(kind, "")


def roll(formula: str, rng: Any, *, critical: bool = False) -> tuple[int, list[int]]:
    match = DICE_RE.fullmatch(str(formula or ""))
    if match is None:
        raise CombatIntentError(f"unsupported dice formula: {formula}")
    count, sides, bonus = (int(value or 0) for value in match.groups())
    if critical:
        count *= 2
    rolls = [int(rng.randint(1, sides)) for _ in range(count)]
    return sum(rolls) + bonus, rolls


# S0-MM3a：一次攻击可以打出两段伤害（`2d6+4 slashing plus 1d6 fire`），
# 每一段各自过抗性/免疫/易伤。契约收结构化数组；旧形状（一条 damage 字符串
# 加一个 damage_type）继续可读——冒险包、AI 临时敌人与形态数据都是旧形状。
MAX_ATTACK_DAMAGE_PARTS = 2
# 命中之后的附带效果。`prone` 与 `condition=prone` 表达同一件事，但 SRD 有
# 59 处击倒，把它单列成一种 kind 才能让数据与测试都说"击倒"而不是"一个恰好
# 叫 prone 的条件"。
# S0-MM17：`attach` 是关系（附着），不是状态：记录进 `combat["attachments"]`，
# 由每回合 tick / 攻击封锁 / detach 意图各自消费。
RIDER_KINDS = frozenset({
    "condition", "grapple", "push", "prone", "attach", "free_attack",
    # S0-MM26：命中伤害的条件调整（不是命中后落的状态）：移动 / 体型前提成立
    # 时加骰（extra_damage）或替骰（replace_damage），判定在命中拼骰处。
    "extra_damage", "replace_damage",
})
# 条件名与 `condition` kind 的差别：`grapple` 施加的条件是固定的。
GRAPPLE_CONDITION = "grappled"
MAX_ATTACK_RIDERS = 3
RIDER_PUSH_MINIMUM_FT = 5
RIDER_PUSH_MAXIMUM_FT = 60
# 附带效果能声明的时长。闭集，因为只有这几个被 ``reducer._expire_conditions``
# 真正兑现；写一个没人读的时长等于给数据一个"永远不会到期"的假承诺。
#
# ``until_stand`` 是唯一一个"由受害者自己的动作结束"的时长：它不靠时间流逝，
# 靠 ``condition.removed(reason="stand_up")``（S0-MM3e）。stat block 里成篇的
# "the target has the Prone condition."（SRD 里 30 条）并没有漏写期限，
# 它就是这条——被击倒后花半速起身。
#
# GAP-105：原文只写 "has the X condition."、没有任何期限词时，规则上条件不
# 自动到期——只能由 ``condition.removed`` 结束。它不是 ``combat``（战斗结束
# 不解除），也没有回合计数；``_expire_conditions`` 与战斗结束清理都不认识它，
# 正好等于"直到被移除"。
UNTIL_REMOVED_DURATION = "until_removed"
# 复合状态：挂在目标身上的擒抱所附带的条件（Restrained 等）。它没有自己的
# 时钟，也不认 "combat"——擒抱被移除（挣脱、松手、来源倒下）时由 reducer
# 沿 ``source_actor_id`` 级联清掉。``_expire_conditions`` 不按回合动它；
# 战斗结束清理要把它与 ``grappled`` 一起收走，否则会漏到下一场。
UNTIL_GRAPPLE_ENDS_DURATION = "until_grapple_ends"
# 吞下状态附带的 Blinded/Restrained 的期限：由 ``dnd2024.swallow.ended``
# （吐出/反胃/脱身）或吞人者倒下后的尸体脱出清理，不按回合到期。
UNTIL_SWALLOW_ENDS_DURATION = "until_swallow_ends"
RIDER_DURATIONS = frozenset({
    "combat", "target_turn_start", "target_turn_end",
    "attacker_next_turn_start", "attacker_next_turn_end", "until_stand",
    UNTIL_REMOVED_DURATION, UNTIL_GRAPPLE_ENDS_DURATION,
})


def linked_grapple_condition_codes(
    conditions: Mapping[str, Any], anchor: Any,
) -> list[str]:
    """Conditions that end with the target's ``grappled`` instance.

    The anchor is the ``grappled`` condition row about to be removed.  A
    dependent row is eligible only when its duration is
    ``until_grapple_ends`` and it was applied by the same source (when the
    anchor still records one); a Restrained from an unrelated source is not
    ours to remove.  Passing ``None`` means "the target has no grapple left"
    and returns every ``until_grapple_ends`` row regardless of source, which
    is the only safe answer once a second grappler replaced the first (the
    single-slot ``grappled`` row no longer names the old source).  Sorted for
    deterministic removal events/replay.
    """

    source = ""
    if isinstance(anchor, Mapping):
        source = str(anchor.get("source_actor_id") or "")
    codes: list[str] = []
    for code, meta in conditions.items():
        if code == GRAPPLE_CONDITION or not isinstance(meta, Mapping):
            continue
        if str(meta.get("duration") or "") != UNTIL_GRAPPLE_ENDS_DURATION:
            continue
        if source and str(meta.get("source_actor_id") or "") != source:
            continue
        codes.append(str(code))
    return sorted(codes)
# 规则的 15 个标准条件码。校验用它回答"这是不是一个条件名"；某个条件是否
# 已经有机械落点，由战斗目录的 ``conditions`` 注册表回答（两者不混用）。
CONDITION_CODES = frozenset({
    "blinded", "charmed", "deafened", "exhaustion", "frightened", "grappled",
    "incapacitated", "invisible", "paralyzed", "petrified", "poisoned", "prone",
    "restrained", "stunned", "unconscious",
})
# S0-MM3b：Multiattack 是一次动作里的若干次攻击。上限 6 不是规则数字，而是
# 契约的健全性边界：SRD 里最多 5 击，超过它的数据只可能是解析错了。
#: 一个动作声称自己花哪个池（S0-MM9A）。SRD 把一批 stat block 动作印在附赠动作位，
#: 成本是数据事实：引擎按声明扣钱，不按动作名字猜。反应有独立机制，不在这个闭集里。
ACTION_COSTS = frozenset({"action", "bonus_action"})

MULTIATTACK_MAX_ATTACKS = 6
MULTIATTACK_KINDS = frozenset({"multiattack"})
# 生物内别名解析：只在"这只生物自己的攻击表"里按 id → 别名 → 名称找。
# 全局匹配会让"Rend"同时指向三种不同生物的攻击。
def resolve_attack_ref(
    attacks: list[dict[str, Any]], ref: str,
) -> dict[str, Any] | None:
    """The attack one Multiattack part names, searched inside this creature only."""

    wanted = str(ref or "")
    if not wanted:
        return None
    for attack in attacks:
        if str(attack.get("id") or "") == wanted:
            return attack
    lowered = wanted.lower()
    for attack in attacks:
        if any(str(alias).lower() == lowered for alias in attack.get("aliases") or []):
            return attack
    for attack in attacks:
        if str(attack.get("name") or "").lower() == lowered:
            return attack
    return None


def two_handed_weapon_refs(
    actor: Mapping[str, Any], weapons: Mapping[str, Any],
) -> set[str]:
    """Carried refs whose weapon needs both hands (mounted exception aside).

    One implementation for validation and settlement: the grip question decides
    both "may this attack happen" and "does Great Weapon Fighting apply", and a
    second copy would eventually disagree with the first.  The mounted lance
    exception lives here because it is part of the same fact.

    Equipped instances are addressed (``item:<id>@inst-<n>``); both the base
    ref and the addressed ref are included so callers holding either form
    agree on the same fact.  Weapon definitions are looked up by base id.
    """

    refs: set[str] = set()
    candidates: list[tuple[str, str]] = []
    for entry in actor.get("equipment_items") or []:
        if not isinstance(entry, Mapping):
            continue
        base = str(entry.get("item_ref") or "")
        if not base:
            continue
        base_item = str(entry.get("base_item_ref") or "")
        candidates.append((base, base_item))
        instance_id = str(entry.get("instance_id") or "")
        if instance_id:
            candidates.append((f"{base}@{instance_id}", base_item))
    if not candidates:
        candidates = [
            (str(raw), "") for raw in actor.get("equipment_refs") or []
        ]
    for ref, base_item_ref in candidates:
        base = ref.split("@", 1)[0]
        weapon = weapons.get(base.removeprefix("item:"))
        if not isinstance(weapon, Mapping) and base_item_ref:
            # 通用附魔层（Weapon +N）借基座武器的双手属性。
            weapon = weapons.get(base_item_ref.removeprefix("item:"))
        if not isinstance(weapon, Mapping) or not weapon.get("two_handed"):
            continue
        exception = str(weapon.get("two_handed_exception") or "")
        if exception == "mounted" and bool(actor.get("mounted")):
            continue
        refs.add(ref)
    return refs


def attack_damage_parts(profile: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The damage instances this attack profile deals, in declaration order.

    Two shapes reach one reader: the structured ``damage: [{dice, type}]`` the
    catalog now ships, and the flat ``damage: "1d6+2"`` + ``damage_type`` still
    produced by adventure packages and AI encounters.  Returning a list for both
    keeps every consumer (resolution, the opportunity-attack estimate, the
    view) from branching on the shape.
    """

    raw = profile.get("damage")
    parts: list[dict[str, Any]] = []
    if isinstance(raw, list):
        for row in raw:
            if not isinstance(row, dict):
                continue
            parts.append({
                "dice": str(row.get("dice") or ""),
                "type": str(row.get("type") or ""),
            })
        return parts
    text = str(raw or "")
    if text:
        parts.append({
            "dice": text,
            # 旧形状可以不带类型（AI 临时敌人与模块怪物档案都不写这一栏）。
            # 缺省用 bludgeoning 是这条路径一直以来的口径；留空会让
            # ``_resist_damage`` 认为"没有类型"，等于绕过全部抗性与免疫。
            "type": str(profile.get("damage_type") or "bludgeoning"),
        })
    return parts


def attack_riders(profile: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The riders a hit from this profile applies, in declaration order."""

    raw = profile.get("riders")
    if not isinstance(raw, list):
        return []
    return [dict(row) for row in raw if isinstance(row, dict)]


def normalize_attack_profile(profile: Mapping[str, Any]) -> dict[str, Any]:
    """Store one attack profile in the structured shape.

    ``combat.start`` is the one place where the two accepted input shapes are
    collapsed: after it, every attack in the authoritative state carries
    ``damage`` as a list, so a reader never has to ask which era the data came
    from.  The legacy ``damage_type`` becomes the first part's type and is not
    kept beside the list — one question, one answer.
    """

    normalized = {
        key: value for key, value in profile.items()
        if key not in {"damage", "damage_type"}
    }
    normalized["damage"] = attack_damage_parts(profile)
    if "riders" in profile:
        normalized["riders"] = attack_riders(profile)
    return normalized


def rider_condition(rider: Mapping[str, Any]) -> str:
    """Which condition a rider applies; ``""`` when it applies none.

    ``push`` moves the target and grants nothing, so it is the one kind that
    answers empty — the caller has to treat that as "no condition", not as a
    missing field.
    """

    kind = str(rider.get("kind") or "")
    if kind == "condition":
        return str(rider.get("condition") or "")
    if kind == "prone":
        return "prone"
    if kind == "grapple":
        return GRAPPLE_CONDITION
    return ""


# S0-MM3d：九个高频被动特质。闭集 id，一个特质一种拼写；参数与 id 一起
# 声明，未知 id 或未知参数都 fail closed —— 加载成功但从不生效的特质，比
# 拒绝加载更糟。
TRAIT_IDS = frozenset({
    "magic_resistance", "amphibious", "legendary_resistance", "pack_tactics",
    "spider_climb", "water_breathing", "flyby", "amorphous",
    # S0-MM10C：群体可以与他人共享格子，双方都行。
    "swarm",
    # S0-MM11A / S0-MM13：只声明、不结算的特质（见 ``PASSIVE_TRAITS``）。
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
    # S0-MM13：变形/复原说明（发生在战斗账本之外）。
    "immutable_form", "diabolical_restoration", "demonic_restoration",
    "eldritch_restoration", "exalted_restoration", "elemental_restoration",
    "fiendish_restoration", "hellish_restoration",
})
#: S0-MM11A / S0-MM13：**引擎不结算**的特质。它们是 stat block 上的事实（能憋气
#: 多久、发光、日光下劣势、无视蛛网、钻地/窄缝/跳跃距离、感官与背景、变形与
#: 复原说明），但都需要我们还没有的环境/巢穴/生前模型。收进来是为了让数据完整、
#: 让叙述有素材，不是为了假装它们生效。
#:
#: 将来做这些模型时，把对应 id 从这里移走并接上机制；`passive_traits()` 是那份
#: 待办的机器可读清单，别靠人记。
#:
#: 其中下面这几个在战斗里**有可观察效果**（变形免疫、穿格/进入他人空间、
#: 火焰形态、吸血鬼弱点），目前只作声明记录、引擎不结算；它们与普通背景类
#: 被动特质分开标记，避免把"声明了"误读成"已结算"：
UNSETTLED_PASSIVE_TRAITS = frozenset({
    "immutable_form", "air_form", "fire_form", "vampire_weakness",
})
PASSIVE_TRAITS = frozenset({
    "hold_breath", "illumination", "sunlight_sensitivity", "web_walker",
    "tunneler", "standing_leap", "running_leap", "jumper", "beast_of_burden",
    "earth_glide", "air_form", "fire_form", "compression", "ice_walk",
    "limited_amphibiousness", "siege_monster", "water_susceptibility",
    "speak_with_beasts_and_plants", "sense_magic", "training",
    "shielded_mind", "telepathic_bond", "treasure_sense", "iron_scent",
    "draconic_origin", "confer_fire_resistance", "ethereal_sight",
    "shark_telepathy", "vampiric_connection", "mimicry", "soul_bag",
    "vampire_weakness", "troll_spawn",
    "immutable_form", "diabolical_restoration", "demonic_restoration",
    "eldritch_restoration", "exalted_restoration", "elemental_restoration",
    "fiendish_restoration", "hellish_restoration",
})


#: stat block 原文允许的长度上限。这不是排版限制：原文会进状态、进事件账本、
#: 进投影，没有上限时一条 2MB 的"描述"能同时撑爆存档与每一次广播。
MAX_STATBLOCK_TEXT = 2000


def validate_statblock_text(value: Any, label: str) -> None:
    """原文只接受有长度的字符串。空串等于没写，超长等于数据错误。"""

    if not isinstance(value, str):
        raise CombatIntentError(f"{label} must be a string")
    if not value.strip():
        raise CombatIntentError(f"{label} must not be empty")
    if len(value) > MAX_STATBLOCK_TEXT:
        raise CombatIntentError(f"{label} is longer than {MAX_STATBLOCK_TEXT} characters")


def passive_traits() -> frozenset[str]:
    """The traits that are recorded but never settled."""

    return PASSIVE_TRAITS
# 每个特质允许的参数。空集表示"这个特质就是事实本身"，没有可调的东西。
TRAIT_PARAMS: dict[str, frozenset[str]] = {
    "magic_resistance": frozenset(),
    "amphibious": frozenset(),
    "legendary_resistance": frozenset({"per_day", "lair_per_day"}),
    "pack_tactics": frozenset(),
    "spider_climb": frozenset(),
    "water_breathing": frozenset(),
    "flyby": frozenset(),
    "amorphous": frozenset(),
    "swarm": frozenset(),
    "hold_breath": frozenset({"minutes"}),
    "illumination": frozenset(),
    "sunlight_sensitivity": frozenset(),
    "web_walker": frozenset(),
    "tunneler": frozenset(),
    "standing_leap": frozenset(),
    "running_leap": frozenset(),
    "jumper": frozenset(),
    "beast_of_burden": frozenset(),
    "earth_glide": frozenset(),
    "air_form": frozenset(),
    "fire_form": frozenset(),
    "compression": frozenset(),
    "ice_walk": frozenset(),
    "limited_amphibiousness": frozenset(),
    "siege_monster": frozenset(),
    "water_susceptibility": frozenset(),
    "speak_with_beasts_and_plants": frozenset(),
    "sense_magic": frozenset(),
    "training": frozenset(),
    "shielded_mind": frozenset(),
    "telepathic_bond": frozenset(),
    "treasure_sense": frozenset(),
    "iron_scent": frozenset(),
    "draconic_origin": frozenset(),
    "confer_fire_resistance": frozenset(),
    "ethereal_sight": frozenset(),
    "shark_telepathy": frozenset(),
    "vampiric_connection": frozenset(),
    "mimicry": frozenset(),
    "soul_bag": frozenset(),
    "vampire_weakness": frozenset(),
    "troll_spawn": frozenset(),
    "immutable_form": frozenset(),
    "diabolical_restoration": frozenset(),
    "demonic_restoration": frozenset(),
    "eldritch_restoration": frozenset(),
    "exalted_restoration": frozenset(),
    "elemental_restoration": frozenset(),
    "fiendish_restoration": frozenset(),
    "hellish_restoration": frozenset(),
}
# 传奇抗性的默认次数：SRD 的"3/日（巢穴 4/日）"取前一条；巢穴次数作为
# 印刷事实保留在 params.lair_per_day，但引擎尚无巢穴模式，结算只用 per_day。
LEGENDARY_RESISTANCE_DEFAULT_PER_DAY = 3


def trait_ids(traits: Any) -> frozenset[str]:
    """The declarative trait ids a stat block carries."""

    if not isinstance(traits, list):
        return frozenset()
    return frozenset(
        str(row.get("id") or "")
        for row in traits
        if isinstance(row, dict) and row.get("id")
    )


def trait_params(traits: Any, trait_id: str) -> dict[str, Any]:
    """One trait's declared parameters (empty when the trait is a bare fact)."""

    if not isinstance(traits, list):
        return {}
    for row in traits:
        if isinstance(row, dict) and str(row.get("id") or "") == trait_id:
            params = row.get("params")
            return dict(params) if isinstance(params, dict) else {}
    return {}


# S0-MM3e：条件自带"怎么解除"。类型面在注册表（能不能挣脱、用什么检定、
# 花什么成本），数值面在实例（`escape_dc` 来自施加者）。两者缺一不可：
# 只在注册表写 DC 会让不同擒抱者有同一个 DC，只在实例写又会让"能不能挣脱"
# 变成施加者的自由裁量。
def declared_escape(
    registry: Mapping[str, Any], condition_id: str, instance: Any,
) -> dict[str, Any] | None:
    """The condition's escape declaration, narrowed by this application.

    ``escape_checks`` on the applied instance (written from the spell's
    ``condition.escape_checks`` field) keeps only the declared abilities it
    names.  A Web or Entangle Restrained can only be left with Strength
    (Athletics), while the generic Restrained condition also offers Dexterity
    (Acrobatics).  The cost still comes from the condition registry: the spell
    says what check frees you, not what action it costs.
    """

    declared = (registry.get(str(condition_id)) or {}).get("escape")
    if not isinstance(declared, dict):
        return None
    checks = [
        dict(row) for row in declared.get("checks") or []
        if isinstance(row, dict)
    ]
    data = instance if isinstance(instance, Mapping) else {}
    only = data.get("escape_checks")
    if isinstance(only, list) and only:
        allowed = {str(item) for item in only}
        checks = [row for row in checks if str(row.get("ability")) in allowed]
    return {
        "cost": str(declared.get("cost") or "action"),
        "checks": checks,
    }


def condition_escapes(
    registry: Mapping[str, Any], conditions: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Every carried condition that declares an escape, with its DC.

    A declaration without ``escape_dc`` on the instance is *not* listed: an
    attempt whose DC nobody declared cannot be made, and inventing one here
    would be the engine deciding a number the stat block never printed.  The
    one exception is an application a carried state lets its holder leave for
    movement alone (``auto_escape``): that path never rolls against the DC, so
    the row is listed with ``escape_dc: None``.
    """

    found: list[dict[str, Any]] = []
    for condition_id, entry in conditions.items():
        instance = entry if isinstance(entry, dict) else {}
        declared = declared_escape(registry, str(condition_id), instance)
        if declared is None:
            continue
        dc = instance.get("escape_dc")
        if isinstance(dc, bool) or not isinstance(dc, int) or dc <= 0:
            if auto_escape_for(registry, conditions, str(condition_id), instance) is None:
                continue
            dc = None
        found.append({
            "condition": str(condition_id),
            "cost": declared["cost"],
            "checks": declared["checks"],
            "escape_dc": dc,
            "source_actor_id": str(instance.get("source_actor_id") or ""),
        })
    return found


def auto_escape_for(
    registry: Mapping[str, Any], conditions: Mapping[str, Any],
    condition_id: str, instance: Any,
) -> dict[str, Any] | None:
    """The carried grant that lets its holder leave this application for movement.

    Freedom of Movement: "the target can spend 5 feet of movement to
    automatically escape from nonmagical restraints ... a creature imposing the
    Grappled condition".  The grant names the conditions it covers; the
    application decides whether it is nonmagical -- one stamped with
    ``source_spell_ref`` came from a spell and is not covered.  Returns
    ``{"condition": <granting state>, "movement_ft": n}`` or ``None``.
    """

    if isinstance(instance, Mapping) and str(instance.get("source_spell_ref") or ""):
        return None
    for code in conditions:
        declared = (registry.get(str(code)) or {}).get("auto_escape")
        if not isinstance(declared, Mapping):
            continue
        codes = declared.get("conditions")
        if not isinstance(codes, list) or condition_id not in codes:
            continue
        movement = declared.get("movement_ft")
        if isinstance(movement, bool) or not isinstance(movement, int) or movement <= 0:
            continue
        return {"condition": str(code), "movement_ft": movement}
    return None


def stand_up_declaration(
    registry: Mapping[str, Any], conditions: Mapping[str, Any],
) -> dict[str, Any] | None:
    """The movement price of ending a carried condition on yourself."""

    for condition_id in conditions:
        declared = (registry.get(str(condition_id)) or {}).get("stand_up")
        if not isinstance(declared, dict):
            continue
        fraction = int(declared.get("fraction") or 0)
        if fraction <= 0:
            continue
        return {"condition": str(condition_id), "fraction": fraction}
    return None


#: S0-MM8e：``save_action`` 能一次影响几个目标。上限不是规则数字，是健全性
#: 边界——SRD 里最宽的锥形也装不下二十个战斗单位。
SAVE_ACTION_MAX_TARGETS = 20
#: 区域形状。只作为事实与界面用：**不参与几何判定**。位置模型目前是一维整数，
#: 锥形/线形里"谁在里面"算不出来，那部分仍是 GAP-40 的剩余项。
SAVE_ACTION_AREA_SHAPES = frozenset({
    "cone", "line", "sphere", "emanation", "cylinder", "cube",
})


def save_action_target_ids(payload: Mapping[str, Any]) -> list[str]:
    """A save-action intent's targets, in the order they were named.

    Two spellings, one reading: ``target_ids`` for an area action, and the
    legacy single ``target_id``.  Everything downstream reads this helper, so
    "which targets does this hit" has exactly one answer.  The argument is the
    submitted payload, not a per-action switch: this helper answers one
    structural question and stays outside the intent-dispatch allowlist.
    """

    raw = payload.get("target_ids")
    single = str(payload.get("target_id") or "")
    if raw is not None and single:
        # 两个键同时出现时"打谁"有两个答案。校验层已经拒绝，这里也拒绝：
        # 只靠一层守的优先级，换个入口就会被绕过。
        raise CombatIntentError("save action takes target_ids or target_id, not both")
    if isinstance(raw, list) and raw:
        return [str(item) for item in raw]
    return [single] if single else []


def ability_check_skill(payload: Mapping[str, Any]) -> str:
    """Optional ``skill`` field of a structured ``ability_check`` (``""`` if none)."""

    raw = payload.get("skill")
    return raw.strip() if isinstance(raw, str) else ""


def ability_check_perceive_id(payload: Mapping[str, Any]) -> str:
    """Creature a ``perception`` ``ability_check`` is trying to perceive."""

    raw = payload.get("perceive_actor_id")
    return raw.strip() if isinstance(raw, str) else ""


def ability_check_actor_id(payload: Mapping[str, Any]) -> str:
    """Submitting actor of an ``ability_check`` payload."""

    raw = payload.get("actor_id")
    return raw.strip() if isinstance(raw, str) else ""


def ability_check_intent_id(payload: Mapping[str, Any]) -> str:
    """Intent id of an ``ability_check`` payload."""

    raw = payload.get("intent_id")
    return raw.strip() if isinstance(raw, str) else ""


def designated_unaffected(payload: Mapping[str, Any]) -> list[str]:
    """The creatures a cast designates as unaffected by its area.

    ``unaffected_ids`` is a list of actor ids (Spirit Guardians: "you can
    designate creatures to be unaffected by it").  Absent means nobody;
    anything else must be a list of distinct, non-empty strings -- a malformed
    list is refused here rather than stored as a zone field no reader can
    interpret.  The argument is the submitted payload, the same shape the
    target-list helper reads, so no dispatch switch is added.
    """

    raw = payload.get("unaffected_ids")
    if raw is None:
        return []
    if not isinstance(raw, list) or any(
        not isinstance(item, str) or not item for item in raw
    ):
        raise CombatIntentError("unaffected_ids must be a list of actor ids")
    if len(set(raw)) != len(raw):
        raise CombatIntentError("unaffected_ids must not repeat an actor")
    return [str(item) for item in raw]


def reject_origin_override(payload: Mapping[str, Any], intent_type: str) -> None:
    """Only a direct ``cast_spell`` may name a spell origin (Gaze of Two Minds).

    Weapons, item activations and class capabilities have no caster-space
    override; accepting the key there would silently ignore it.
    """

    if intent_type == "cast_spell":
        return
    if payload.get("origin_actor_id") is not None:
        raise CombatIntentError(
            "origin_actor_id is only valid for cast_spell intents"
        )


REACTION_KINDS = frozenset({"ac_bonus"})
#: AC 加值的来源。``proficiency`` 表示"加熟练加值"，整数表示 stat block 印的
#: 固定值。两者必须在数据里区分开：SRD 里七只 Parry 的印刷值恰好都等于熟练
#: 加值（+2/+3/+4/+5），但那是巧合，不是规则——按规则读原文，不从 PB 推算。
REACTION_BONUSES = frozenset({"proficiency"})


def validate_reactions(raw: Any, label: str) -> None:
    """S0-MM6：stat block 的反应，闭集且最多两条。

    只接受"AC 加熟练加值"这一种。别的反应（改骰、免伤、召唤）各自需要
    不同的结算点，混进同一个容器只会让某一种被静默忽略。
    """

    if raw is None:
        return
    # 目前只有一种反应形状，而且窗口只会用第一条：允许两条等于允许一条
    # 被静默忽略。等出现第二种 kind 再放宽。
    if not isinstance(raw, list) or len(raw) != 1:
        raise CombatIntentError(f"{label} reactions must list exactly 1 entry")
    seen: set[str] = set()
    for row in raw:
        # S0-MM11A：反应也带印刷名与原文，供叙述与展示。
        if not isinstance(row, dict) or set(row) - {
            "id", "kind", "bonus", "name", "description",
        }:
            raise CombatIntentError(f"{label} reaction entry is invalid")
        for field in ("name", "description"):
            if field in row:
                validate_statblock_text(row[field], f"{label} reaction {field}")
        reaction_id = str(row.get("id") or "")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", reaction_id) or reaction_id in seen:
            raise CombatIntentError(f"{label} reaction id is invalid or duplicated")
        seen.add(reaction_id)
        if str(row.get("kind") or "") not in REACTION_KINDS:
            raise CombatIntentError(f"{label} reaction kind is unknown")
        bonus = row.get("bonus")
        if isinstance(bonus, bool) or not isinstance(bonus, (str, int)):
            raise CombatIntentError(f"{label} reaction bonus is invalid")
        if isinstance(bonus, str):
            if bonus not in REACTION_BONUSES:
                raise CombatIntentError(f"{label} reaction bonus is unknown")
        elif not 1 <= bonus <= 10:
            raise CombatIntentError(f"{label} reaction bonus is out of range")


def validate_multiattack_pool(
    pool: Any, attack_ids: set[str], label: str,
) -> None:
    """S0-MM5：池形状的契约，含"有解"检查。

    逐行合法不等于有解：下界总和超过总次数、或同一攻击下界高于上界，都会让
    这个池没有任何合法 sequence —— 那是招牌动作永远打不出来的怪。
    """

    # S0-MM5："N 次攻击，从这几把里任意挑"。约束是可选的两条：
    # ``at_least``（至少几次是哪种）与 ``at_most``（最多几次，用来表达
    # "可以把一次换成另一种"）。证明不了约束的文本一律不导入。
    if not isinstance(pool, dict):
        raise CombatIntentError(f"{label} multiattack pool is invalid")
    if set(pool) - {"attacks", "count", "at_least", "at_most"}:
        raise CombatIntentError(f"{label} multiattack pool has unknown field(s)")
    ids = pool.get("attacks")
    if not isinstance(ids, list) or not 2 <= len(ids) <= 4:
        raise CombatIntentError(f"{label} multiattack pool needs 2 to 4 attacks")
    for attack_id in ids:
        if not isinstance(attack_id, str) or not re.fullmatch(
            r"[a-z0-9][a-z0-9_.-]{0,63}", attack_id
        ):
            raise CombatIntentError(f"{label} multiattack pool attack id is invalid")
    if len(set(ids)) != len(ids):
        raise CombatIntentError(f"{label} multiattack pool repeats an attack")
    for attack_id in ids:
        if attack_id.lower() not in attack_ids:
            raise CombatIntentError(
                f"{label} multiattack pool names an attack this creature does not have"
            )
    count = pool.get("count")
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MULTIATTACK_MAX_ATTACKS:
        raise CombatIntentError(f"{label} multiattack pool count is invalid")
    for key in ("at_least", "at_most"):
        rows = pool.get(key)
        if rows is None:
            continue
        if not isinstance(rows, list) or not rows:
            raise CombatIntentError(f"{label} multiattack pool {key} is invalid")
        for row in rows:
            if not isinstance(row, dict) or set(row) - {"attack_id", "count"}:
                raise CombatIntentError(f"{label} multiattack pool {key} row is invalid")
            if str(row.get("attack_id")) not in ids:
                raise CombatIntentError(
                    f"{label} multiattack pool {key} names an attack outside the pool"
                )
            bound = row.get("count")
            if isinstance(bound, bool) or not isinstance(bound, int) or not 1 <= bound <= count:
                raise CombatIntentError(f"{label} multiattack pool {key} count is invalid")
    # 跨行可行性：逐行合法不等于有解。下界总和超过总次数、或同一攻击
    # 的下界高于上界，会让这个池**没有任何**合法 sequence —— 那是一只
    # 招牌动作永远打不出来的怪，必须在加载期拒绝。
    floors = {
        str(row["attack_id"]): int(row["count"])
        for row in pool.get("at_least") or []
    }
    if sum(floors.values()) > count:
        raise CombatIntentError(
            f"{label} multiattack pool cannot satisfy its at_least rules"
        )
    for row in pool.get("at_most") or []:
        attack_id = str(row["attack_id"])
        if attack_id in floors and floors[attack_id] > int(row["count"]):
            raise CombatIntentError(
                f"{label} multiattack pool has an impossible at_least/at_most pair"
            )


def batch_starts_combat(batch: Mapping[str, Any]) -> bool:
    """Whether a batch is the combat.start transaction or a started-combat batch."""

    return str(batch.get("intent_type") or "") == "combat.start" or any(
        isinstance(event, dict) and event.get("type") == "dnd2024.combat.started"
        for event in batch.get("events") or ()
    )


def action_available_in_form(action: dict[str, Any], form: Any) -> bool:
    """Whether an action's ``only_in_forms`` matches the actor's current form.

    没声明就是任何形态都能用；当前不在任何形态（真身）时只匹配 `null`。
    """

    allowed = action.get("only_in_forms")
    if not allowed:
        return True
    current = form.get("form_id") if isinstance(form, dict) else None
    return str(current or "") in {str(item) for item in allowed}

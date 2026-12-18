"""What a zone does to whoever is inside it, and when.

An area spell used to be a single moment (cast, resolve, forget) or an
environment fact (obscurement).  A zone that *acts* on its occupants every round
needs a third thing: a declared settlement -- a trigger, a subject filter, and
an effect -- evaluated at the moments the rulebook names.

Three things this module refuses to do:

* it does not decide who is inside; that is ``obscurement.zone_contains`` and
  the zone's own projection (1-D theater vs 2-D board);
* it does not look at "can the caster see this target"; that question belongs to
  ``effective_obscurement``, and answering it here would create a second
  visibility authority;
* it does not roll dice in the reducer.  Settlements run in resolution, where an
  rng exists; the reducer only applies what they emit (GAP-60).
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Mapping

from . import apex, spatial
from .spell_shapes import ZoneKind, shape_of
from .effect_items import (
    ORDER_SPELL,
    EffectSource,
    damage_is_shared,
    duration_of,
    render_effect,
)
from .obscurement import GRID_PROJECTION, THEATER_PROJECTION, zone_contains, zone_members
from .primitives import combat_turn_slots, designated_unaffected
from .spell_damage import damage_node_for
from ..character.primitives import alignment_ethics

#: 词汇在 `settlement_declarations`：目录装载只需要认得这些名字，不该因此
#: 依赖整个结算引擎（那会把目录的小循环并进战斗主循环）。这里再导出一次，
#: 是为了让读结算的人不必跳两个文件。
from .settlement_declarations import (  # noqa: E402
    NO_SAVE,
    RESERVED_TRIGGERS,
    SETTLEMENT_TRIGGERS,
    SUBJECTS,
    forms_a_zone,
)


@dataclass(frozen=True)
class SettlementCast:
    """The cast-side facts a settlement cannot recover from the zone.

    A zone keeps what the battlefield needs -- geometry, DC, settlements, slot
    level -- but not the *intent*: "this cast paid for Empowered Spell" is a
    decision of one casting, and a zone is a fact that outlives it.  The
    on-create settlement still runs inside that casting, so it is handed the
    intent and the metamagic plan instead of re-deriving a decision nobody
    stored.  A settlement triggered later gets ``None`` and rolls plain dice;
    that is a declared limit, not an oversight (see the spec's §8.13).
    """

    intent: dict[str, Any]
    plan: Any


@dataclass(frozen=True)
class DamageBasis:
    """What a settlement needs to roll damage exactly as the cast did.

    The numbers below are snapshotted on the zone at cast time, because that is
    when they were true: the slot spent, the spell's own level (how many levels
    of upcast were bought), and the per-level dice.  Re-reading the catalog here
    would make an old zone change its numbers when the ruleset is edited.
    """

    spell_level: int
    slot_level: int
    upcast_damage: Any
    caster: dict[str, Any]
    caster_id: str
    intent: dict[str, Any]
    plan: Any


def _damage_basis(
    engine: Any, instance: Any, combat: dict[str, Any], zone: dict[str, Any],
    cast: SettlementCast | None,
) -> DamageBasis:
    spell_level = int(zone.get("spell_level") or 0)
    slot_level = int(zone.get("slot_level") or 0)
    caster_id = str(zone.get("caster_id") or "")
    caster = engine._actor_view(instance, combat, caster_id) if caster_id else {}
    return DamageBasis(
        spell_level=spell_level,
        slot_level=slot_level,
        # 没有基础环阶就算不出"买了几级升环"；按 0 减会把升环骰多加一遍，
        # 所以宁可当没升环。老快照缺这个键时也走这条。
        upcast_damage=zone.get("upcast_damage") if spell_level > 0 else None,
        caster=caster,
        caster_id=caster_id,
        intent=cast.intent if cast is not None else {},
        plan=cast.plan if cast is not None else None,
    )


def _settlement_source(
    zone: dict[str, Any], item: dict[str, Any], dc: int,
    zone_id: str = "",
) -> EffectSource:
    """这次施放的名义：解除魔法、专注、重复豁免都认这组键。

    结算落下的是一个**法术**的效应，不是区域自己的裁决，所以键集与施放路径
    相同（`ORDER_SPELL`）。只写 `source_actor_id` 的旧形状里，`dispel_magic`
    找不到这条状态由哪个法术产生，专注断了也没人清得掉它。

    期限取自 item 自己声明的 `lifetime`，不取法术的持续时长：区域里落下的
    条件说的是"这个人被毒到他的回合结束"，不是"这个法术持续多久"。

    ``concentration_owner`` 取区域自己的专注标记：区域把专注记在区域上，
    结算的每一项都不重复写，所以"这个法术要专注"这件事只有这里知道。

    但 `lifetime.ends_on` 在结算里必须拒绝。它问的是"什么事件会让**这条状态**
    结束"，而 `spell_resolution` 读它的方式是"结束那个人的整段专注"——区域
    一旦真的写上 `ends_on`，圈里任何一个人踩中触发条件都会把施法者的专注一次
    拔掉，连带清空同一专注下的其他状态。装运数据里没有这样的区域（唯一的
    `ends_on` 用法是 `invisibility`，它是 buff 不是区域），所以现在拒绝的是
    "一旦有人这么写"的未来，而不是已经在跑的东西：真要做，得先决定区域状态
    到期该不该替施法者断专注，那是设计问题，不是接线问题。
    """

    spell_ref = str(zone.get("spell_ref") or "")
    if not spell_ref:
        # 没有来源法术就答不出"由谁产生、专注归谁"；按 rider 形状静默落地
        # 会让来源字段全是空的。非法术区域（地形、特性）要自己的来源形状，
        # 那是另一个决定，不是这里顺手填一个空串。
        raise ValueError("a settlement needs the spell that made its zone")
    lifetime = item.get("lifetime")
    if isinstance(lifetime, dict) and "ends_on" in lifetime:
        raise ValueError(
            "a settlement cannot declare ends_on: expiring it would end the"
            " caster's whole concentration, not just this condition"
        )
    slot_level = int(zone.get("slot_level") or 0)
    spell_level = int(zone.get("spell_level") or 0)
    caster = str(zone.get("caster_id") or "")
    condition = item.get("condition")
    bound = bool(zone_id) and isinstance(condition, Mapping) and condition.get("while_in_zone") is True
    return EffectSource(
        ref=spell_ref,
        order=ORDER_SPELL,
        # 无槽施放（戏法/免槽）记法术自身环阶，与施法侧同一条规则：写 0 会让
        # 解除魔法把戏法当成"0 环"。
        level=slot_level if slot_level > 0 else spell_level,
        duration_text=duration_of(item, "target_turn_end"),
        save_dc=dc,
        concentration_owner=caster if zone.get("concentration") else "",
        # S0-SP S5：Web 的 Restrained 只在网内成立；实例记下区域 id 供离区检查。
        extra=(("zone_id", zone_id),) if bound else (),
    )


def _push_direction(
    combat: dict[str, Any], item: dict[str, Any], actor_id: str, caster: str,
) -> int:
    """一维推挤的符号（+1 远离 / -1 靠近）。

    只在 theater 有意义：棋盘的强制移动读的是 ``feet`` + ``away_from``，
    目的格由 `spatial.forced_target_cell` 算（"离源 N 尺"，逐步推进、遇墙或
    占位即停），这里那个有符号的 ``distance`` 根本不参与。所以棋盘上返回 1
    即可——早先这里会抛"push on a grid needs a target cell"，但目的格早就
    有了，那条拒绝挡的是一个不存在的问题。
    """

    if not isinstance(item.get("push"), dict) or spatial.is_grid(combat):
        return 1
    positions = combat.get("positions") or {}
    target_position = int(positions.get(actor_id, 0) or 0)
    caster_position = int(positions.get(caster, 0) or 0)
    return 1 if target_position >= caster_position else -1


#: 触发词里"持有者边界"那一组：它们的候选人是**这个回合的主人**，不是圈里的
#: 所有人。区域仍然决定"在不在里面"（几何不变），但边界属于谁的回合就只结算谁。
HOLDER_TRIGGERS = frozenset({"holder_turn_start", "holder_turn_end"})

#: ``dnd2024.zone.settled`` 的 v2 字段：``boundary`` + ``turn``。没有它们的事件
#: 是迁移前的形状（只记轮次），读它的人必须仍按"这一轮结算过"理解。
SETTLEMENT_EVENT_VERSION = 2


@dataclass(frozen=True)
class SettlementBoundary:
    """Which turn boundary a settlement belongs to, in the engine's own terms.

    A round is too coarse to answer "have we settled this yet": Thief's Reflexes
    gives one actor two turns inside round one, and "enters the area" plus "ends
    its turn there" are two different boundaries inside a single turn.  A turn
    is therefore the authoritative schedule slot -- ``round`` + ``turn_index``
    (+ ``slot_id`` when the combat has slots) -- never a number re-derived from
    the round.
    """

    round: int
    turn_index: int
    slot_id: str = ""

    @classmethod
    def of_combat(cls, combat: dict[str, Any]) -> "SettlementBoundary":
        """The turn that owns the state we were handed.

        Callers settle at two moments: inside the turn that is ending (its own
        identity is what ``combat`` holds) and inside the turn that is about to
        begin (``combat`` still holds the previous one).  The second caller
        passes the identity explicitly instead of letting us guess.
        """

        slots = combat_turn_slots(combat)
        index = int(combat.get("turn_index", 0) or 0)
        slot_id = ""
        if 0 <= index < len(slots):
            slot_id = str(slots[index].get("slot_id") or "")
        return cls(
            round=int(combat.get("round", 0) or 0),
            turn_index=index, slot_id=slot_id,
        )

    @property
    def turn(self) -> str:
        """The opaque turn key written into the settlement ledger."""

        tail = f":{self.slot_id}" if self.slot_id else ""
        return f"{self.round}.{self.turn_index}{tail}"


class SettlementStaging:
    """What this batch has already settled, before any of it is reduced.

    The persisted ledger is written when the batch is *applied*, so two
    declarations that share a trigger and an actor inside one batch would both
    read a zone that has not recorded the first one yet, and the creature would
    save twice.  This set is that batch's local projection: it claims
    ``(zone, actor, boundary, turn)`` and never touches live state, so replaying
    the same batch from a clean snapshot produces the same events.
    """

    def __init__(self) -> None:
        self._claimed: set[tuple[str, str, str, str]] = set()

    def claim(self, zone_id: str, actor_id: str, boundary: str, turn: str) -> bool:
        key = (zone_id, actor_id, boundary, turn)
        if key in self._claimed:
            return False
        self._claimed.add(key)
        return True


def zone_settlement_events(
    engine: Any, instance: Any, combat: dict[str, Any], trigger: str, *,
    rng: Any, holder_id: str = "", zone_ids: Any = None,
    boundary: SettlementBoundary | None = None,
    staging: SettlementStaging | None = None,
) -> list[dict[str, Any]]:
    """Every settlement this trigger fires, as events.

    ``holder_id`` is the creature whose turn boundary this is.  For the holder
    triggers it is also the *only* candidate: "a creature that starts its turn
    in the cloud" is about that creature, and someone else standing in it does
    not get a save on its neighbour's turn.  ``enter`` is likewise the mover
    alone.  The zone still decides who is inside, and the rule's ``subject``
    filter narrows the candidates afterwards -- never widens them.

    ``boundary`` names the turn this settlement belongs to.  It is explicit
    where the state we were handed belongs to a different turn (the turn that is
    about to start), and derived from ``combat`` otherwise.
    """

    if not isinstance(combat, dict):
        # 开场第一个回合的 turn-start 在战斗状态建立之前跑（combat is None），
        # 那时场上不可能有区域。
        return []
    place = boundary if boundary is not None else SettlementBoundary.of_combat(combat)
    batch = staging if staging is not None else SettlementStaging()
    events: list[dict[str, Any]] = []
    only = None if zone_ids is None else {str(item) for item in zone_ids}
    for zone_id, zone in sorted((combat.get("zones") or {}).items()):
        if not isinstance(zone, dict) or (only is not None and zone_id not in only):
            continue
        rules = zone.get("settlements")
        if not isinstance(rules, list):
            continue
        for rule in rules:
            if not isinstance(rule, dict) or str(rule.get("at")) != trigger:
                continue
            # 候选按**规则**算，不再整 zone 算一次：同一条墙的 `enter` 只认墙内，
            # 而 `holder_turn_end` 可以在选定侧多要 10 尺（`wall_side_reach_ft`）。
            # 一个 zone 一块几何回答不了"这条规则要哪块地"。
            candidates = _candidates(combat, zone, trigger, holder_id, rule)
            if not candidates:
                continue
            # 声明了 `once_per_turn` 的区域（cloudkill / black_tentacles 原文：
            # "A creature makes this save only once per turn"）把同一回合的
            # 所有边界合并成一条账：一个生物在这个回合里无论先进入还是先
            # 结束回合，都只结算一次。
            per_turn = bool(zone.get("once_per_turn"))
            ledger_key = "*" if per_turn else trigger
            subjects = [
                actor_id
                for actor_id in _subjects(zone, candidates, rule)
                if not _settled_before(zone, actor_id, trigger, place, per_turn)
                and batch.claim(zone_id, actor_id, ledger_key, place.turn)
            ]
            if not subjects:
                continue
            # 账本记在效应之前：一条结算可以结束区域自己的专注（sleet_storm
            # 的失败豁免），reducer 随后删掉这个区域；记账若排在后面，同一批
            # 里就会对一个已经不存在的区域报 "settled zone does not exist"。
            # 账本只回答"这个边界已结算过"，排在它引起的效应之前并不改变语义。
            for actor_id in subjects:
                events.append(_settled_event(zone_id, actor_id, trigger, place))
            events.extend(
                _settle_rule(
                    engine, instance, combat, zone, rule, subjects, rng,
                    zone_id=zone_id,
                ),
            )
    return events


def _settled_event(
    zone_id: str, actor_id: str, trigger: str, place: SettlementBoundary,
) -> dict[str, Any]:
    """The ledger entry for one boundary."""

    return {
        "type": "dnd2024.zone.settled", "zone_id": zone_id,
        "actor_id": actor_id, "round": place.round,
        "settlement_version": SETTLEMENT_EVENT_VERSION,
        "boundary": trigger, "turn": place.turn,
    }


def _candidates(
    combat: dict[str, Any], zone: dict[str, Any], trigger: str, holder_id: str,
    rule: dict[str, Any] | None = None,
) -> list[str]:
    """Who this rule can reach at all, before the rule's subject filter.

    The trigger picks the candidates and the filter narrows them.  Doing it the
    other way round is how a holder outside the zone still triggered a save for
    everyone inside, and how the cloud poisoned its occupants on a stranger's
    turn.  Geometry stays where it was: :func:`obscurement.zone_members`.

    ``rule`` decides *which* piece of ground counts.  A wall's ``enter`` is the
    wall itself ("enters the wall"), while the same wall's ``holder_turn_end``
    reaches ``wall_side_reach_ft`` beyond the chosen side ("within 10 feet of
    that side or inside the wall").  One membership shared by every rule would
    make those two the same fact, and the wall would either damage the wrong
    face or trigger on someone who merely walked past it.

    Being inside the template and being reachable from its origin are then
    two different questions, and only the second one decides whether the
    settlement happens: see :func:`_within_line_of_effect`.
    """

    reach = 0
    if isinstance(rule, dict):
        raw = rule.get("wall_side_reach_ft")
        # bool 是 int 的子类，`True` 不能当成"扩 1 尺"。
        if isinstance(raw, int) and not isinstance(raw, bool):
            reach = max(0, raw)
    members = zone_members(combat, zone, reach_ft=reach)
    if trigger == "enter" or trigger in HOLDER_TRIGGERS:
        # 进入是移动者本人的事实；持有者边界是"谁的回合"的事实。两者都只有
        # 一个人，而且必须是**真的在圈里**的那个人。
        picked = [actor for actor in members if actor == holder_id]
    elif trigger == "on_create":
        picked = members
    else:
        return []
    return _within_line_of_effect(combat, zone, picked)


def _within_line_of_effect(
    combat: dict[str, Any], zone: dict[str, Any], candidates: list[str],
) -> list[str]:
    """Who the area's effect can actually reach from its origin.

    XPHB: an effect expands from its origin in straight lines, and a location
    no unblocked line reaches is not part of the area.  The obstacle that
    blocks such a line is one that grants Total Cover -- and E2 settled that,
    in this engine, "blocks sight" *is* "grants Total Cover".  So this asks the
    sight channel of the same ``first_blocking_wall``, rather than inventing a
    second obstacle model that would eventually disagree with the first.

    A sphere overlaps the far side of a wall; the effect does not spread there.
    The line is drawn to the token's centre, the same point cover and range
    already use: an engine that judged a large creature's edge here but its
    centre there would answer "hittable but not covered" about one wall.

    Without a board or an origin there is nothing to draw a line with.
    ``area_intersects_position`` already refuses a grid area that has no
    origin, so the guard is a guard and not a second rule -- and it leans the
    same way as the rest of this function: unanswerable is never "nobody is
    affected".
    """

    if not candidates or not spatial.is_grid(combat):
        return candidates
    board = combat.get("board")
    origin = zone.get("origin_point")
    if not isinstance(board, Mapping) or not isinstance(origin, Mapping):
        return candidates
    doors = spatial.door_overrides(combat)
    start = spatial.point_as_position(origin)
    return [
        actor_id
        for actor_id in candidates
        if spatial.first_blocking_wall(
            board, start, spatial.position_of(combat, actor_id),
            channel="sight", doors=doors,
        ) is None
    ]


def _subjects(
    zone: dict[str, Any], candidates: list[str], rule: dict[str, Any],
    chosen: Any = None,
) -> list[str]:
    """The candidates the rule's ``subject`` filter keeps."""

    subject = str(rule.get("subject") or "all")
    if subject == "others":
        caster = str(zone.get("caster_id") or "")
        kept = [actor for actor in candidates if actor != caster]
    elif subject == "chosen":
        # "of your choice"：客户端报的就是被选中者，与候选者求交——报一个
        # 区域外的人不会因此被法术影响。
        picked = {str(item) for item in chosen or []}
        kept = [actor for actor in candidates if actor in picked]
    elif subject == "designated":
        target = str(zone.get("target_id") or "")
        kept = [actor for actor in candidates if actor == target]
    else:
        kept = list(candidates)
    excluded = {str(item) for item in zone.get("unaffected") or []}
    if not excluded:
        return kept
    return [actor for actor in kept if actor not in excluded]


def _settled_before(
    zone: dict[str, Any], actor_id: str, boundary: str, place: SettlementBoundary,
    once_per_turn: bool = False,
) -> bool:
    """Whether this creature already settled this boundary on this turn.

    New snapshots answer per boundary and per turn.  A snapshot written before
    the ledger had turn identity only says "settled once this round"; it is
    honoured for the round it names and takes over as soon as a boundary record
    exists for that creature (an old round number cannot name a turn, so reading
    it as one would block the second turn of the same round).

    ``once_per_turn`` switches the question from "this boundary" to "any
    boundary of this zone on this turn": the declaration that carries it says
    the creature saves at most once per turn whatever brought it in.
    """

    log = zone.get("settled_boundaries")
    if isinstance(log, dict):
        per_actor = log.get(actor_id)
        if isinstance(per_actor, dict) and per_actor:
            if once_per_turn:
                return place.turn in per_actor.values()
            return per_actor.get(boundary) == place.turn
    settled = zone.get("settled")
    if not isinstance(settled, dict):
        return False
    return int(settled.get(actor_id, -1) or -1) == place.round


def rule_effects(rule: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """One save, then any number of effect items.

    ``thunderwave`` needs two (8d8 and a 10-ft push) behind one save, so the
    settlement declares a list under ``effect_items`` -- the same v2 shape every
    other producer uses (`{"damage": ...}`, `{"condition": ..., "lifetime": ...}`,
    `{"push": {"feet": n}}`), validated by the same ``validate_effect_item``.
    A flat dict from before the migration is refused rather than half-read: only
    half of its fields were ever read.
    """

    items = rule.get("effect_items")
    if not isinstance(items, list):
        raise ValueError(
            "a settlement declares its effects as a list of items"
            f" (got {type(items).__name__})"
        )
    save = str(rule.get("save") or "")
    return save, [item for item in items if isinstance(item, dict)]


@dataclass(frozen=True)
class RolledDamage:
    """One damage roll, before any creature's save has been applied to it."""

    damage_type: str
    half_on_success: bool
    amount: int
    rolls: list[int]
    overchannel: bool = False


def _settle_rule(
    engine: Any, instance: Any, combat: dict[str, Any], zone: dict[str, Any],
    rule: dict[str, Any], subjects: list[str], rng: Any,
    cast: SettlementCast | None = None, zone_id: str = "",
) -> list[dict[str, Any]]:
    """One settlement rule, against everyone it lands on at this moment.

    **How many times the dice are rolled is the item's statement, not ours.**
    `damage.shared_roll: true` means "each creature takes 8d6" (fireball): one
    roll, every target reads the same dice. Absent it -- the default, per
    `S0SP_EFFECT_ALIGNMENT_CONTRACT` §3 -- each target gets its own roll, which
    is what `magic_missile`'s darts and every separate application do. The
    contract puts this in the payload precisely so that content decides it and
    two callers cannot disagree.

    What is never shared is the save: every creature rolls its own, and the
    halving (or Evasion) applies to its own result.

    Empowered Spell stays a decision of *one casting*: `empowered_spent` is
    threaded through every roll in this rule, so a paid point rerolls once no
    matter how many targets are hit.
    """

    save, items = rule_effects(rule)
    if not save:
        raise ValueError("a settlement needs a save before it can be settled")
    # ``NO_SAVE`` 不是"DC 为 0 的豁免"：原文根本没有这次判定。DC 仍然读出来
    # （落下的条件、它的重复豁免都要它），只是不拿它判"过没过"。
    no_save = save == NO_SAVE
    dc = int(zone.get("save_dc") or 0)
    if not no_save and dc <= 0:
        # A zone with no DC cannot answer "did they resist?"; refusing here is
        # better than silently saving with DC 0.
        raise ValueError(f"zone has no save DC: {zone.get('spell_ref') or '?'}")
    if not subjects:
        # 没人挨着就不掷骰：掷了会白推 rng 的数列，后面每一次掷骰都错位。
        return []
    basis = _damage_basis(engine, instance, combat, zone, cast)
    # Careful Spell 是**这一次施放**的决定：花掉的点数保护它点名的那几个人。
    # 读法与施法路径同源（metamagic plan 的同名参数），结算不另立一套判断。
    careful = _careful_targets(basis.plan)
    events: list[dict[str, Any]] = []
    spent = _EmpoweredSpent()
    # 共享的那些先掷一次：它们与"谁在里面"无关，只与这次施放有关。
    shared = _roll_shared(engine, items, basis, rng, events, spent)
    caster = str(zone.get("caster_id") or "")
    for actor_id in subjects:
        target = engine._actor_view(instance, combat, actor_id)
        if no_save:
            # 没有豁免这一关：全伤、条件照落。Careful Spell 也不参与——它保护
            # 的是"豁免失败"的人，而这里没有会失败的判定；让它把伤害清零等于
            # 凭空造出一次豁免。
            protected = False
            succeeded = False
            save_ability = ""
        else:
            protected = actor_id in careful
            check = engine._saving_throw_check(
                instance, combat, target, actor_id, save, dc, caster, [], rng,
                against_spell=True,
                # Careful Spell 的选中者直接成功，且不掷骰：让它看起来像"运气好
                # 的豁免"会让日志与"自动成功"混成一件事。
                forced_outcome="success" if protected else "",
            )
            events.append(check)
            succeeded = bool(check.get("success"))
            save_ability = save
        for index, item in enumerate(items):
            applied = shared.get(index)
            if applied is None and _is_damage(item):
                # 缺省语义：这个目标自己掷一组。掷在循环里是对的——它本来就
                # 是"这一次应用对这个目标"的事实。
                applied = _roll_one(engine, item, basis, rng, events, spent)
            if applied is not None:
                # 豁免只否定"条件"与"推动"。伤害不能跟着一起跳过：
                # `half_on_success` 的法术在成功豁免时是半伤，跳过就等于零伤。
                events.extend(_damage_events(
                    engine, instance, applied, target, actor_id, save_ability,
                    succeeded, careful=protected, source_actor_id=caster,
                ))
            if succeeded:
                continue
            # 条件与推挤走同一个渲染器，与施法路径逐键相同：来源快照、键序、
            # 维护者都由这里声明，结算不再自己拼一份"区域版"的事件。
            # 推挤排在条件之前，是渲染器的顺序（施法侧也是这个顺序）。
            events.extend(render_effect(
                item, target_id=actor_id, source_actor_id=caster,
                source=_settlement_source(zone, item, dc, zone_id),
                direction=_push_direction(combat, item, actor_id, caster),
                concentrating=bool(target.get("concentration")),
            ))
    return events


def _careful_targets(plan: Any) -> frozenset[str]:
    """The creatures a paid Careful Spell protects, empty when none was paid.

    The metamagic plan is the same object the cast path reads, and the key is
    the same parameter name.  A settlement that triggered later than the cast
    has no plan (``SettlementCast`` is only handed to ``on_create``), so it rolls
    plain and protects nobody -- a declared limit, not a second rule.
    """

    if plan is None or not hasattr(plan, "has") or not plan.has("careful_spell"):
        return frozenset()
    chosen = plan.parameter("careful_spell") or ()
    return frozenset(str(item) for item in chosen)


def zone_bound_exit_events(
    engine: Any, instance: Any, combat: dict[str, Any],
    combat_after: Mapping[str, Any], actor_ids: list[str],
) -> list[dict[str, Any]]:
    """End conditions that only hold while their bearer stays in the zone.

    A condition rendered with ``while_in_zone`` carries the id of the zone that
    applied it (Web: "while in the webs"); leaving that zone, or the zone moving
    away, ends it with the same ``condition.removed`` an escape emits.  Conditions
    without a ``zone_id`` (Entangle, Black Tentacles) are not touched.
    """

    zones = combat_after.get("zones") or {}
    events: list[dict[str, Any]] = []
    for actor_id in actor_ids:
        conditions = (
            engine._actor_view(instance, combat, actor_id).get("conditions") or {}
        )
        for condition_id, meta in sorted(conditions.items()):
            if not isinstance(meta, Mapping):
                continue
            zone_id = str(meta.get("zone_id") or "")
            zone = zones.get(zone_id) if zone_id else None
            if isinstance(zone, Mapping) and not zone_contains(
                combat_after, zone, actor_id,
            ):
                events.append({
                    "type": "condition.removed", "target_id": actor_id,
                    "condition": str(condition_id), "reason": "left_zone",
                })
    return events


def zone_expiry_ends_concentration(
    zone: Mapping[str, Any], zone_reason: str, events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """A concentration zone that ends also ends the caster's Concentration.

    Expiry removes the zone; the spell is over, so the caster no longer maintains
    it and the reducer's cascade ends the conditions it applied.
    """

    caster_id = str(zone.get("caster_id") or "")
    if not zone.get("concentration") or not caster_id:
        return []
    if any(
        isinstance(event, Mapping)
        and event.get("type") == "dnd2024.concentration.ended"
        and str(event.get("actor_id") or "") == caster_id
        for event in events
    ):
        return []
    return [{"type": "dnd2024.concentration.ended", "actor_id": caster_id,
             "reason": f"zone_{zone_reason}"}]


def entered_zone_events(
    engine: Any, instance: Any, combat: dict[str, Any], actor_id: str, *,
    distance: int, target_cell: dict[str, int] | None, rng: Any,
    staging: SettlementStaging | None = None,
) -> list[dict[str, Any]]:
    """Zones this move walks into or out of, on the same transition preview.

    Entry is a *transition*, so it needs both sides: where the actor was and
    where the move puts them.  The preview is a shallow copy carrying only the
    new coordinate -- nothing is written to state here, the reducer does that
    when it applies the batch.
    """

    if spatial.is_grid(combat):
        if target_cell is None:
            return []
        positions = dict(combat.get("spatial_position") or {})
        current = spatial.position_of(combat, actor_id)
        positions[actor_id] = {
            "x": int(target_cell["x"]), "y": int(target_cell["y"]),
            "footprint": dict(current.get("footprint") or {"w": 1, "h": 1}),
        }
        preview = {**combat, "spatial_position": positions}
    else:
        positions = dict(combat.get("positions") or {})
        positions[actor_id] = int(positions.get(actor_id, 0) or 0) + int(distance)
        preview = {**combat, "positions": positions}
    entered = [
        zone_id
        for zone_id, zone in sorted((combat.get("zones") or {}).items())
        if isinstance(zone, dict)
        and zone_contains(preview, zone, actor_id)
        and not zone_contains(combat, zone, actor_id)
    ]
    events = zone_bound_exit_events(engine, instance, combat, preview, [actor_id])
    if not entered:
        return events
    events.extend(zone_settlement_events(
        engine, instance, preview, "enter", rng=rng,
        holder_id=actor_id, zone_ids=entered, staging=staging,
    ))
    return events


def zone_turn_start_events(
    engine: Any, instance: Any, combat: dict[str, Any], actor_id: str, *,
    rng: Any, boundary: SettlementBoundary | None = None,
    staging: SettlementStaging | None = None,
) -> list[dict[str, Any]]:
    """A turn begins: self-driven zones drift, then holder-turn-start rules settle.

    The drift runs first and everything after it reads the moved geometry.
    A sphere that moves into a creature's space settles that creature at once
    (its ``enter`` rule); a holder-turn-start rule of the same zone then sees
    the zone where it now is, not where it was.

    ``combat`` is never mutated: the moved zones live in a preview handed to
    the settlement pass, while the authoritative state changes only when the
    reducer applies the ``zone.moved`` events.  Moving does not refresh the
    zone's deadlines -- only its origin changes, as ``zone.moved`` always meant.
    """

    if not isinstance(combat, dict):
        return []
    batch = staging if staging is not None else SettlementStaging()
    place = boundary if boundary is not None else SettlementBoundary.of_combat(combat)
    zones = combat.get("zones") or {}
    events: list[dict[str, Any]] = []
    moved: dict[str, dict[str, Any]] = {}
    for zone_id, zone in sorted(zones.items()):
        if not isinstance(zone, dict):
            continue
        if str(zone.get("anchor") or "fixed") != "self_driven":
            continue
        if str(zone.get("caster_id") or "") != str(actor_id):
            continue
        feet = int(zone.get("self_driven_ft") or 0)
        if feet <= 0:
            continue
        shifted = _drift_origin(combat, zone, str(actor_id), feet)
        if shifted is None:
            continue
        moved_zone = {**zone, **shifted}
        moved[zone_id] = moved_zone
        events.append({
            "type": "dnd2024.zone.moved", "zone_id": zone_id, **shifted,
        })
    preview = combat
    if moved:
        preview = {**combat, "zones": {**zones, **moved}}
        for zone_id, zone in sorted(moved.items()):
            before = set(zone_members(combat, zones[zone_id]))
            after = set(zone_members(preview, zone))
            events.extend(zone_bound_exit_events(
                engine, instance, combat, preview, sorted(before - after)))
            for target_id in sorted(after - before):
                events.extend(zone_settlement_events(
                    engine, instance, preview, "enter", rng=rng,
                    holder_id=target_id, zone_ids=[zone_id],
                    boundary=place, staging=batch,
                ))
    events.extend(zone_settlement_events(
        engine, instance, preview, "holder_turn_start", rng=rng,
        holder_id=str(actor_id), boundary=place, staging=batch,
    ))
    return events


def _drift_origin(
    combat: Mapping[str, Any], zone: Mapping[str, Any], caster_id: str, feet: int,
) -> dict[str, Any] | None:
    """Where a self-driven zone sits after one step away from its caster.

    The two projections answer "away" in their own coordinates.  On a board the
    origin steps along the sign of (origin - caster centre) once per
    ``cell_size`` of declared movement (10 ft = 2 cells); in theater the single
    coordinate moves +/- feet, choosing + when origin and caster coincide (the
    same convention `spatial.position_delta` uses for a push from the same
    spot).  Walls and occupied cells do not stop a fog: the rule says the
    sphere moves, not that it is pushed.
    """

    if spatial.is_grid(combat):
        point = zone.get("origin_point")
        if (
            not isinstance(point, Mapping)
            or point.get("x") is None or point.get("y") is None
        ):
            return None
        board = combat.get("board") or {}
        if not isinstance(board, Mapping) or "cell_size" not in board:
            raise spatial.SpatialError("INVALID_BOARD", "grid combat has no board")
        cell = int(board["cell_size"])
        if cell <= 0:
            raise spatial.SpatialError(
                "INVALID_BOARD", "board.cell_size must be positive",
            )
        caster = spatial.anchor_point(spatial.position_of(combat, str(caster_id)))
        dx = float(point["x"]) - float(caster["x"])
        dy = float(point["y"]) - float(caster["y"])
        sx = (dx > 0) - (dx < 0)
        sy = (dy > 0) - (dy < 0)
        if sx == 0 and sy == 0:
            sx = 1
        steps = max(1, int(feet) // cell)
        return {"origin_point": {
            "x": float(point["x"]) + sx * steps,
            "y": float(point["y"]) + sy * steps,
        }}
    origin = int(zone.get("origin", 0) or 0)
    positions = combat.get("positions") or {}
    caster_position = int(positions.get(str(caster_id), 0) or 0)
    direction = 1 if origin >= caster_position else -1
    return {"origin": origin + direction * int(feet)}


def following_zone_events(
    engine: Any, instance: Any, combat: dict[str, Any], actor_id: str, *,
    distance: int, target_cell: dict[str, int] | None, rng: Any,
    staging: SettlementStaging | None = None,
) -> list[dict[str, Any]]:
    """Zones anchored to their caster follow a move, then settle who they cover.

    ``follows_caster`` (Spirit Guardians' Emanation) is the aura that moves
    with its caster.  A move of the caster writes the new origin as a normal
    ``zone.moved`` event and, on a preview of the moved board, settles ``enter``
    for every creature the moved zone now covers and did not before -- the
    rulebook's "whenever the Emanation enters a creature's space".  Time and
    duration are untouched: moving only changes the origin, as ``zone.moved``
    always meant.

    Only the mover's own zones follow; a zone whose caster is someone else
    keeps the origin that caster's last move gave it.
    """

    if not isinstance(combat, dict):
        return []
    zones = combat.get("zones") or {}
    following = [
        (zone_id, zone)
        for zone_id, zone in sorted(zones.items())
        if isinstance(zone, dict)
        and str(zone.get("anchor") or "fixed") == "follows_caster"
        and str(zone.get("caster_id") or "") == str(actor_id)
    ]
    if not following:
        return []
    grid = spatial.is_grid(combat)
    if grid:
        if target_cell is None:
            return []
        positions = dict(combat.get("spatial_position") or {})
        current = spatial.position_of(combat, actor_id)
        moved_position = {
            "x": int(target_cell["x"]), "y": int(target_cell["y"]),
            "footprint": dict(current.get("footprint") or {"w": 1, "h": 1}),
        }
        positions[actor_id] = moved_position
        moved_combat = {**combat, "spatial_position": positions}
        point = spatial.anchor_point(moved_position)
        shifted: dict[str, Any] = {
            "origin_point": {"x": float(point["x"]), "y": float(point["y"])},
        }
    else:
        positions = dict(combat.get("positions") or {})
        moved_position_int = int(positions.get(actor_id, 0) or 0) + int(distance)
        positions[actor_id] = moved_position_int
        moved_combat = {**combat, "positions": positions}
        shifted = {"origin": moved_position_int}
    events: list[dict[str, Any]] = []
    moved_zones: dict[str, dict[str, Any]] = {}
    for zone_id, zone in following:
        if grid:
            current_origin = zone.get("origin_point")
            same = (
                isinstance(current_origin, Mapping)
                and float(current_origin.get("x", -1)) == shifted["origin_point"]["x"]
                and float(current_origin.get("y", -1)) == shifted["origin_point"]["y"]
            )
        else:
            same = int(zone.get("origin", 0) or 0) == shifted["origin"]
        if same:
            continue
        moved_zones[zone_id] = {**zone, **shifted}
        events.append({
            "type": "dnd2024.zone.moved", "zone_id": zone_id, **shifted,
        })
    if not moved_zones:
        return []
    preview = {**moved_combat, "zones": {**zones, **moved_zones}}
    batch = staging if staging is not None else SettlementStaging()
    for zone_id, zone in sorted(moved_zones.items()):
        before = set(zone_members(combat, zones[zone_id]))
        after = set(zone_members(preview, zone))
        events.extend(zone_bound_exit_events(
            engine, instance, combat, preview, sorted(before - after)))
        for target_id in sorted(after - before):
            events.extend(zone_settlement_events(
                engine, instance, preview, "enter", rng=rng,
                holder_id=target_id, zone_ids=[zone_id], staging=batch,
            ))
    return events


def move_entry_events(
    engine: Any, instance: Any, combat: dict[str, Any], event: dict[str, Any],
    *, rng: Any, staging: SettlementStaging | None = None,
) -> list[dict[str, Any]]:
    """Settle what one ``dnd2024.position.changed`` event walks into.

    Every walk-speed path that moves a creature builds that event and hands it
    here: a walked step, the resume of a move whose opportunity-attack window
    opened, a dragged creature, a push.  One reader for "did this move enter an
    area" means a zone cannot depend on *why* the creature arrived.

    Not claimed: a granted "rider" move (``_rider_move_events``), a teleport
    (which this engine treats as not movement at all), and a settlement's own
    push effect item still emit ``position.changed`` on their own; wiring those
    would nest a settlement inside a settlement and is left as a known gap.

    ``combat`` is the state before the batch is applied; the event says where the
    creature ends up.  On a board that is the event's ``target_cell`` (or the
    cell ``forced_target_cell`` derives), in theater the signed ``position_delta``.

    Declared limit: this reads the two ends of the step, not the cells in
    between.  On a board a destination that is still inside the area after
    crossing it is exact, but a creature that steps *through* a five-foot strip
    in one move is only settled if it stops there.  Theater keeps one coordinate
    per creature, so a move that starts and ends outside an area never "passes
    through" it at all.  Full path traversal is not claimed.
    """

    actor_id = str(event.get("actor_id") or "")
    if not actor_id or not isinstance(combat, dict):
        return []
    batch = staging if staging is not None else SettlementStaging()
    if spatial.is_grid(combat):
        cell = event.get("target_cell")
        if not isinstance(cell, dict):
            cell = spatial.forced_target_cell(combat, actor_id, event)
        if not isinstance(cell, dict):
            return []
        events = entered_zone_events(
            engine, instance, combat, actor_id, distance=0,
            target_cell=cell, rng=rng, staging=batch,
        )
        events.extend(following_zone_events(
            engine, instance, combat, actor_id, distance=0,
            target_cell=cell, rng=rng, staging=batch,
        ))
        return events
    distance = spatial.position_delta(combat, event)
    events = entered_zone_events(
        engine, instance, combat, actor_id,
        distance=distance, target_cell=None, rng=rng, staging=batch,
    )
    events.extend(following_zone_events(
        engine, instance, combat, actor_id, distance=distance,
        target_cell=None, rng=rng, staging=batch,
    ))
    return events


def settle_area_on_create(
    engine: Any, instance: Any, combat: dict[str, Any], area: dict[str, Any], *,
    rng: Any, settlements: Any, chosen: Any = None,
    cast: SettlementCast | None = None, zone_id: str = "",
) -> list[dict[str, Any]]:
    """An instantaneous area: one settlement, at cast, and no instance.

    ``area`` is a zone-shaped dict (shape / size_ft / origin / projection /
    origin_point / save_dc / caster_id), so membership goes through the same
    projection-aware path as a persistent zone.  Nothing is stored: there is no
    round to remember, because the area is gone by the next one.

    ``cast`` carries the intent and metamagic plan of *this* casting.  They are
    not stored on the area, so this is the only settlement that can honour a
    point spent on Empowered Spell or Overchannel.
    """

    rules = [rule for rule in settlements or [] if isinstance(rule, dict)]
    if not any(str(rule.get("at")) == "on_create" for rule in rules):
        return []
    candidates = _candidates(combat, area, "on_create", "")
    place = SettlementBoundary.of_combat(combat)
    events: list[dict[str, Any]] = []
    for rule in rules:
        if str(rule.get("at")) != "on_create":
            continue
        subjects = _subjects(area, candidates, rule, chosen)
        if zone_id:
            # 落地就结算也进账本：once_per_turn 的区域在施法回合内被移出再移回不得重复结算。
            for actor_id in subjects:
                events.append(_settled_event(zone_id, actor_id, "on_create", place))
        events.extend(
            _settle_rule(engine, instance, combat, area, rule, subjects, rng, cast),
        )
    return events


def area_from_intent(
    engine: Any, combat: dict[str, Any], effect: dict[str, Any],
    payload: Any, actor_id: str, target_ids: list[str], *, anchor_actor_id: str | None = None,
) -> dict[str, Any]:
    """A zone-shaped area built from a cast, so it can be settled or stored.

    On a board the origin comes from `area_origin` when the intent named one; a
    cone or a line without one gets an apex derived from its direction (see
    ``_derived_origin``), and every other shape keeps the anchor's cell as the
    old fallback.  In theater the origin is the anchor's one-dimensional
    position.  ``anchor_actor_id`` (Gaze of Two Minds) opens self-originating
    shapes from another space; the caster stays the area's owner.
    """

    point, direction = spatial.area_placement(payload)
    # 一个角度、一个来源。payload 没给时才回落到声明上的默认值，而顶点推导必须用
    # **同一个**值：两边各取一次，会出现"区域朝 A、顶点按 B 挑"的分裂，且
    # `direction_deg` 是登记在册的合法声明键（`effect_items` 的 AREA_ORDER）。
    chosen_direction = direction if direction is not None else effect.get("direction_deg")
    # 「哪一侧」与朝向同一条规则：意图给了就用意图的，没给才回落声明。读取器在
    # `spatial.area_side`（它把非法值读成"没说"而不是抛），拒绝由
    # `spatial.require_area_side` 在意图层完成——一个来源、一个答案。
    chosen_side = spatial.area_side(payload) or effect.get("wall_side")
    area: dict[str, Any] = {
        "shape": str(effect.get("shape") or "sphere"),
        "size_ft": int(effect.get("size_ft") or 0),
        "length_ft": int(effect.get("length_ft") or 0),
        "width_ft": int(effect.get("width_ft") or 0),
        "origin_mode": str(effect.get("origin_mode") or "center"),
        "direction_deg": chosen_direction,
        "wall_side": str(chosen_side) if chosen_side else None,
        # 由 cast_area_events 填：它拿得到 instance 与法术快照。
        "save_dc": 0,
        "caster_id": actor_id,
        "projection": THEATER_PROJECTION,
    }
    if spatial.is_grid(combat):
        if point is not None:
            area["origin_point"] = point
        else:
            point = _derived_origin(
                combat, _anchor_actor(anchor_actor_id or actor_id, target_ids, area), area,
                chosen_direction,
            )
            if point is None:
                raise spatial.SpatialError(
                    "MISSING_AREA_ORIGIN",
                    "a grid area needs area_origin or an anchor on the board",
                )
            area["origin_point"] = point
        if str(area["shape"]) == "emanation":
            # 2024 Emanation 从源生物底座边缘向外延伸 size_ft（spatial 的
            # `origin_footprint` 分支）：不写这块底座，圆盘会从底座中心量起，
            # 斜向的边角格会少算。源生物是谁与原点同源（`_anchor_actor`）。
            anchor_id = _anchor_actor(actor_id, target_ids, area)
            footprint = spatial.position_of(combat, anchor_id).get("footprint")
            if isinstance(footprint, Mapping):
                area["origin_footprint"] = dict(footprint)
        area["projection"] = GRID_PROJECTION
    else:
        anchor = _anchor_actor(anchor_actor_id or actor_id, target_ids, area)
        area["origin"] = int((combat.get("positions") or {}).get(anchor, 0) or 0)
    if effect.get("designates_unaffected"):
        # 施放时点名的"放过谁"跟着区域走：on_create 结算与之后每一次 enter /
        # holder_turn_end 读的是同一份名单，否则只会在施放那一下放过他们。
        area["unaffected"] = designated_unaffected(payload)
    return area


def _derived_origin(
    combat: Mapping[str, Any], anchor_id: str, area: Mapping[str, Any],
    direction: float | None,
) -> dict[str, float] | None:
    """Where a cast lands when the intent named no point.

    A turned area anchored on its caster gets the apex the geometry allows:
    ``apex.turn_origin`` walks the footprint's eight boundary points and returns
    the one whose bearing is **closest to the aim** among those that do not open
    through the caster's own cell.  That is the default a player who only chose a
    direction gets -- and it is why the centre is no longer used, since a centre
    apex always covers the source cell (S0-GEO6 D1/D3, §9.1).

    Everything else keeps the old fallback: ``zone_origin_point``, the anchor's
    footprint centre.  A ``None`` here is "the board cannot answer", and the
    caller must say so rather than invent a point.
    """

    if direction is not None and apex.needs_point_apex(area):
        try:
            position = spatial.position_of(combat, str(anchor_id))
        except spatial.SpatialError:
            return spatial.zone_origin_point(combat, str(anchor_id))
        cell = int(
            (combat.get("board") or {}).get("cell_size")
            or spatial.DEFAULT_CELL_SIZE_FT
        )
        point_at = apex.turn_origin(area, position, direction, cell=cell)
        if point_at is None:
            raise spatial.SpatialError(
                "MISSING_AREA_ORIGIN",
                "no apex can open in this direction without covering the caster",
            )
        return {"x": point_at[0], "y": point_at[1]}
    return spatial.zone_origin_point(combat, str(anchor_id))


def anchored_on_target(area: Mapping[str, Any]) -> bool:
    """这块区域的源点是"第一个被点名的生物"，还是施法者自己。

    三种情况源点都在施法者身上，但**理由不同**，所以判据也不同：

    * ``origin_mode: face`` —— 源点在形状的面上，而那个面贴着你（立方
      "originating from you"）；
    * ``origin_mode: self`` —— 显式声明"以你为心"（例如以自身为中心的球）；
    * ``cone`` / ``line`` —— 规则里这两种形状的源点**定义**就在施法者身上
      （"a 15-foot Cone originating from you"、"a line emanating from you"），
      所以不看 ``origin_mode``，也不需要数据记得写它。

    其余形状在**没有落点**时回落到 ``picked[0]``（GEO1-D4 保留的旧行为：
    点一只怪就把球放在它脚下，现网客户端就是这么施法的）。

    这个判据有两个消费者：`_anchor_actor` 拿它决定原点，`view` 拿它投影成
    `area_anchor` 让卡片说出"没有落点时区域落在谁身上"。分成两份写就一定会
    分叉——新增一种以自身为源的形状时，第二份会先漏。
    """

    if str(area.get("origin_mode") or "center") in {"face", "self"}:
        return False
    return str(area.get("shape") or "") not in {"cone", "line"}


def spares_caster(area: Mapping[str, Any]) -> bool:
    """Whether this area's settlements can never reach its own caster.

    Only ``subject: others`` excludes the caster by construction. ``all``
    reaches whoever is inside, and ``chosen`` / ``designated`` reach an actor
    the caster names -- neither is a promise about the caster. This is the one
    question that decides whether aiming a shape whose apex is the caster
    forward is self-harm, so it is answered where the subject filter lives.
    """

    rules = area.get("settlements")
    if not isinstance(rules, (list, tuple)) or not rules:
        return False
    return all(
        isinstance(rule, Mapping) and str(rule.get("subject") or "all") == "others"
        for rule in rules
    )


def _anchor_actor(actor_id: str, picked: list[str], area: dict[str, Any]) -> str:
    """这块区域以谁的位置为原点。

    意图层还会拒绝带目标的贴面立方（`validation_spells`），这里守的是另一条
    路径：直接调 `_spell_events` 的内部调用方，不该因为多传了一个目标就把区域
    挪到别人脚下。锥与线则不拒绝目标——``subject: chosen`` 的锥仍要"选谁中"，
    锚点自源与目标列表可以同时存在。
    """

    if not anchored_on_target(area):
        return actor_id
    return picked[0] if picked else actor_id


def cast_area_events(
    engine: Any, instance: Any, combat: dict[str, Any], payload: Any,
    effect: dict[str, Any], actor_id: str, spell: dict[str, Any] | None, rng: Any,
    target_ids: list[str] | None = None,
    caster: dict[str, Any] | None = None, anchor_actor_id: str | None = None, **zone_kwargs: Any,
) -> list[dict[str, Any]]:
    """Either settle an instantaneous area once, or leave a zone behind.

    ``caster`` is the already-resolved caster view for this cast (an item cast
    overrides the DC through ``cast_fixed``); when omitted the actor's own view
    is read.  ``anchor_actor_id`` is a self-originating shape's space (Gaze of Two Minds).
    """

    picked = [str(item) for item in target_ids or [] if str(item)]
    area = area_from_intent(engine, combat, effect, payload, actor_id, picked, anchor_actor_id=anchor_actor_id)
    if caster is None:
        caster = engine._actor_view(instance, combat, actor_id)
    area["save_dc"] = int(engine._spell_save_dc(caster, spell or {}) or 0)
    # 结算要自己回答"几环放的、这法术每升一环多几颗骰"。三者都是**这次施放**
    # 的事实，和几何一样跟着区域走：瞬时区域会被丢掉，持续区域会入库，
    # 两条路都得带上，否则同一个法术走区域就退回不升环的骰子。
    area["spell_ref"] = str(zone_kwargs.get("spell_ref") or "")
    area["slot_level"] = int(zone_kwargs.get("slot_level") or 0)
    area["spell_level"] = int((spell or {}).get("level") or 0)
    area["upcast_damage"] = effect.get("upcast_damage")
    # 专注写在区域上（持续时间型区域就是这么读的），瞬时区域没有区域可存，
    # 所以这份快照要自己带上：不带的后果是条件拿到空的 `concentration_owner`，
    # 断专注之后它还在——"看着像支持、实际不生效"。
    area["concentration"] = bool(effect.get("concentration"))
    settlements = effect.get("settlements") or []
    events: list[dict[str, Any]] = []
    # 先让区域出现，再让它结算：同一次施放里"墙立起来了"在因果上先于"墙烧了
    # 谁"。两条路的载荷互不依赖（`settle_area_on_create` 读的是 `area`，不读
    # zones），所以顺序没有副作用，只影响读日志的人。
    zone_id = ""
    if forms_a_zone(effect):
        zone_event = engine._obscuring_zone_event(
            instance, combat, payload, effect, actor_id, spell=spell,
            target_ids=picked, area=area, anchor_actor_id=anchor_actor_id, **zone_kwargs,
        )
        zone_id = str(zone_event.get("zone_id") or "")
        events.append(zone_event)
    if any(str(rule.get("at")) == "on_create"
           for rule in settlements if isinstance(rule, dict)):
        # "出现时结算"不等于"只结算这一次"。`wall_of_fire` 在墙出现的一瞬烧
        # 一次圈里的人，然后墙留下来继续烧；两个都是原文的事实。此前这两条
        # 分支是 if/else，只因为还没有法术同时需要它们。
        events.extend(settle_area_on_create(
            engine, instance, combat, area, rng=rng, settlements=settlements,
            chosen=picked,
            cast=SettlementCast(
                intent=payload if isinstance(payload, dict) else {},
                plan=zone_kwargs.get("plan"),
            ),
            zone_id=zone_id,
        ))
    return events


def apply_area_fields(payload: dict[str, Any], area: dict[str, Any]) -> None:
    """Copy the geometry a cast computed onto the `zone.created` payload."""

    payload.update({
        "shape": area["shape"], "size_ft": area["size_ft"],
        "length_ft": area["length_ft"], "width_ft": area["width_ft"],
        "origin_mode": area["origin_mode"], "direction_deg": area["direction_deg"],
        "projection": area["projection"], "save_dc": area["save_dc"],
    })
    # 只有真的选了侧才写进事件：一堵没有选定侧的墙（旧存档、非墙形状）不该在
    # 事件流里带一个 `wall_side: null`，那会让"这一侧"看起来是被裁定过的。
    if area.get("wall_side"):
        payload["wall_side"] = area["wall_side"]
    # Emanation 的源底座：不随事件落盘，区域一入库就退回"从中心量"的圆盘，
    # 同一块光环在施放当刻与之后查询会盖住不同的格子。
    footprint = area.get("origin_footprint")
    if isinstance(footprint, Mapping):
        payload["origin_footprint"] = dict(footprint)
    for key in ("origin_point", "origin"):
        if key in area:
            payload[key] = area[key]


@dataclass
class _EmpoweredSpent:
    """One Empowered point buys one reroll per casting, not one per target.

    The cast path threads the same flag through its per-target loop; a
    settlement that re-rolled inside the loop would let a single paid point buy
    a reroll for every creature in the area.
    """

    spent: bool = False


def _is_damage(item: dict[str, Any]) -> bool:
    damage = item.get("damage")
    return isinstance(damage, dict) and bool(damage.get("dice"))


def _roll_damage_node(
    engine: Any, item: dict[str, Any], basis: DamageBasis, rng: Any,
    events: list[dict[str, Any]], spent: _EmpoweredSpent,
) -> RolledDamage:
    """One damage roll for one item, through the cast path's own machinery.

    Same builder (``damage_node_for``: dice, upcast, cantrip scaling), same
    roller (``_damage_roll``: Empowered Spell rerolls the lowest dice of *this*
    node), same dice the cast path would have rolled for the same slot.  A
    settlement that rolled its own dice would be a second damage path, and the
    same spell would deal different numbers depending on whether it landed
    through a cast or through a zone.
    """

    payload = item.get("damage") or {}
    node = damage_node_for(
        item, upcast_damage=basis.upcast_damage,
        # `damage_node_for` reads exactly one field of the spell: its level.
        spell={"level": basis.spell_level}, slot_level=basis.slot_level,
        actor=basis.caster,
    )
    # Overchannel 把骰面取满，Empowered 重掷最低的几颗：两者都是"这一次施放
    # 付过点数的决定"，所以只在还能看见那份 intent 的瞬时区域上生效。
    overchannel = bool(basis.intent.get("overchannel"))
    node = engine._maybe_overchannel(basis.intent, node)
    damage, rolls, empowered = engine._damage_roll(
        node, basis.plan, rng, allow_metamagic=not spent.spent,
    )
    spent.spent = spent.spent or bool(empowered)
    if empowered:
        events.append({
            "type": "dnd2024.metamagic.rerolled",
            "actor_id": basis.caster_id, **empowered,
        })
    damage_type = str(payload.get("type") or "force")
    by_alignment = payload.get("type_by_alignment")
    if isinstance(by_alignment, Mapping):
        # 类型随施法者的道德阵营（Spirit Guardians）：good / neutral → radiant，
        # evil → necrotic。对齐值缺失或未知时按 neutral 读，与建卡缺省一致。
        ethics = alignment_ethics(str(basis.caster.get("alignment") or "neutral"))
        damage_type = str(by_alignment.get(ethics) or by_alignment.get("neutral") or "force")
    return RolledDamage(
        damage_type=damage_type,
        half_on_success=bool(payload.get("half_on_success")),
        amount=damage, rolls=rolls, overchannel=overchannel,
    )


def _roll_shared(
    engine: Any, items: list[dict[str, Any]], basis: DamageBasis, rng: Any,
    events: list[dict[str, Any]], spent: _EmpoweredSpent,
) -> dict[int, RolledDamage]:
    """Rolls for every item that declares ``shared_roll``, taken once per rule."""

    rolled: dict[int, RolledDamage] = {}
    for index, item in enumerate(items):
        if _is_damage(item) and damage_is_shared(item):
            rolled[index] = _roll_damage_node(engine, item, basis, rng, events, spent)
    return rolled


def _roll_one(
    engine: Any, item: dict[str, Any], basis: DamageBasis, rng: Any,
    events: list[dict[str, Any]], spent: _EmpoweredSpent,
) -> RolledDamage:
    """A roll that belongs to one target (the default when ``shared_roll`` is
    absent): this creature's own dice, taken at the moment it is settled."""

    return _roll_damage_node(engine, item, basis, rng, events, spent)


def _damage_events(
    engine: Any, instance: Any, applied: RolledDamage, target: dict[str, Any],
    actor_id: str, save_ability: str, succeeded: bool, *, careful: bool = False,
    source_actor_id: str = "",
) -> list[dict[str, Any]]:
    """One creature's share of a settled damage roll.

    The branches are the cast path's branches, in the cast path's order, because
    the same spell must not deal different numbers depending on whether it
    landed through a cast or through an area:

    * Evasion rewrites the "half damage on a success" effect itself -- success
      takes nothing, **failure takes half** -- and is read only for such an
      effect on its own save ability;
    * Careful Spell's chosen creature takes nothing where a success would have
      left it with half;
    * otherwise a success halves (``half_on_success``) or negates;
    * resistance applies once, after the save has done its work.

    The roll is already fixed by the time we get here (whether it was shared
    with everyone in the area or rolled for this creature alone).
    """

    damage = applied.amount
    if applied.half_on_success and engine._evasion_applies(target, save_ability):
        damage = 0 if succeeded else damage // 2
    elif succeeded and careful:
        damage = 0
    elif succeeded:
        damage = damage // 2 if applied.half_on_success else 0
    damage, resistance = engine._resist_damage(target, damage, applied.damage_type)
    if damage <= 0:
        return []
    event: dict[str, Any] = {
        "type": "resource.changed", "resource": "hp", "target_id": actor_id,
        "delta": -damage, "amount": damage,
        "damage_type": applied.damage_type,
        "critical": False, "rolls": applied.rolls,
    }
    if source_actor_id:
        # 区域伤害也是施法者打出的：阵营判据（`ends_on_damage`）要读它；
        # 没有施法者的区域（地形/机关）没有这个键，与"未知来源"同义。
        event["source_actor_id"] = source_actor_id
    if applied.overchannel:
        event["overchannel"] = True
    if resistance:
        event["resisted"] = True
        event["resistance"] = resistance
    relentless = engine._relentless_rage_marker(instance, target)
    if relentless:
        event["relentless"] = relentless
    return [event]


def zone_created_event(
    engine: Any, instance: Any, combat: dict[str, Any], zone_id: str,
    effect: dict[str, Any], actor_id: str, spell_ref: str, slot_level: int,
    target_ids: list[str], spell: dict[str, Any] | None = None,
    plan: Any = None, area: dict[str, Any] | None = None, anchor_actor_id: str | None = None,
) -> dict[str, Any]:
    """The zone a cast leaves behind: a fact on the battlefield, no targets.

    ``origin`` is a coordinate on the same one-dimensional axis positions
    already use, snapshotted at cast time from the first target/caster --
    that is the whole spatial model the theater projection gets.

    On a board the point comes from ``area`` (``area_from_intent`` already
    resolved ``area_origin`` and the anchor fallback).  Recomputing it here
    is how the placement used to disappear for *persistent* zones while
    staying intact for instantaneous ones.
    """

    anchor_id = target_ids[0] if target_ids else (anchor_actor_id or actor_id)
    shape = shape_of(effect)
    origin = engine._position(combat, anchor_id)
    # 寿命存成两个绝对时限，不是倒计时：`turn.advanced` 是每人一次，谁在
    # 那里扣一轮，八人桌的十轮区域就只活一轮多。到点由
    # `engine._zone_expiry_events` 比对并发 `zone.removed`。
    from ..spells import duration as spell_duration

    expires_at_round, expires_at_minute = spell_duration.zone_deadlines(
        engine._duration_for(effect, spell, slot_level, plan),
        round_now=int(combat.get("round", 0) or 0),
        minute_now=engine._logical_minutes(instance),
    )
    payload = {
        "type": "dnd2024.zone.created",
        "zone_id": zone_id,
        "kind": str(effect.get("shape") or "sphere"),
        # 遮蔽区给 level；纯结算区不改环境，写 "none" 让遮蔽合并忽略它。
        "level": str(effect.get("level") or (
            "heavily" if shape.zone is ZoneKind.OBSCURING else "none"
        )),
        "shape": str(effect.get("shape") or "sphere"),
        "size_ft": int(effect.get("size_ft") or effect.get("radius_ft") or 0),
        "settlements": deepcopy(effect.get("settlements") or []),
        "save_dc": (
            engine._spell_save_dc(
                engine._actor_view(instance, combat, actor_id), spell or {},
            ) if shape.zone is ZoneKind.SETTLED else 0
        ),
        "origin": origin,
        "radius_ft": int(effect.get("radius_ft", 0) or 0),
        "magical": bool(effect.get("magical")),
        "darkness": bool(effect.get("darkness")),
        "spell_ref": spell_ref,
        "caster_id": actor_id,
        # Terrain expires with the zone; only declared zones carry the key.
        **({"difficult_terrain": True} if effect.get("difficult_terrain") else {}),
        # S0-SP zone_cells S3：区域自身的锚定/移动/去重声明。只在数据写了时
        # 才进事件（旧法术的事件形状逐字不变）；reducer 给缺省值。
        **({"anchor": str(effect["anchor"])} if effect.get("anchor") else {}),
        **({
            "self_driven_ft": int(effect["self_driven_ft"])
        } if effect.get("self_driven_ft") is not None else {}),
        **({"once_per_turn": True} if effect.get("once_per_turn") else {}),
        # S0-SP zone_cells S5（spirit_guardians）：区域内的他人速度减半，以及
        # 施放时点名不受影响的名单（空名单不落键，旧事件形状不变）。
        **({"speed_halved": True} if effect.get("speed_halved") else {}),
        **({
            "unaffected": list(area["unaffected"])
        } if area and area.get("unaffected") else {}),
        "concentration": bool(effect.get("concentration")),
        "slot_level": slot_level,
        "expires_at_round": expires_at_round,
        "expires_at_minute": expires_at_minute,
    }
    if area is not None:
        apply_area_fields(payload, area)
    if shape.zone is ZoneKind.SETTLED:
        # 落在区域上的结算要知道"几环放的、每升一环多几颗骰"。`slot_level`
        # 已在上面；法术自己的环阶与升环骰只在区域模式下有意义，所以不写进
        # 遮蔽区的事件里（那里的读者没有结算）。
        payload["spell_level"] = int((spell or {}).get("level") or 0)
        payload["upcast_damage"] = effect.get("upcast_damage")
    if spatial.is_grid(combat):
        # 原点问 `area`（它已经处理过 `area_origin` 与"锚在目标"的回落）。
        # 在这里重算一次会让落点在**持续区域**这条路上被悄悄丢掉：瞬时区域
        # 走 `settle_area_on_create` 用同一份 area，持续区域却曾经自己另算
        # ——于是"火球能放到空地、油腻术不能"，同一个字段两种行为。
        point = (area or {}).get("origin_point")
        if point is None:
            point = spatial.zone_origin_point(combat, anchor_id)
        if point is not None:
            payload["projection"] = "grid_2d"
            payload["origin_point"] = point
    return payload

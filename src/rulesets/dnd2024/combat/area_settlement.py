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

from dataclasses import dataclass
from typing import Any

from . import spatial
from .effect_items import (
    ORDER_SPELL,
    EffectSource,
    damage_is_shared,
    duration_of,
    render_effect,
)
from .obscurement import GRID_PROJECTION, THEATER_PROJECTION, zone_contains, zone_members
from .spell_damage import damage_node_for

#: 词汇在 `settlement_declarations`：目录装载只需要认得这些名字，不该因此
#: 依赖整个结算引擎（那会把目录的小循环并进战斗主循环）。这里再导出一次，
#: 是为了让读结算的人不必跳两个文件。
from .settlement_declarations import (  # noqa: E402
    RESERVED_TRIGGERS,
    SETTLEMENT_TRIGGERS,
    SUBJECTS,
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
    return EffectSource(
        ref=spell_ref,
        order=ORDER_SPELL,
        # 无槽施放（戏法/免槽）记法术自身环阶，与施法侧同一条规则：写 0 会让
        # 解除魔法把戏法当成"0 环"。
        level=slot_level if slot_level > 0 else spell_level,
        duration_text=duration_of(item, "target_turn_end"),
        save_dc=dc,
        concentration_owner=caster if zone.get("concentration") else "",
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


def zone_settlement_events(
    engine: Any, instance: Any, combat: dict[str, Any], trigger: str, *,
    rng: Any, holder_id: str = "", zone_ids: Any = None,
) -> list[dict[str, Any]]:
    """Every settlement this trigger fires, as events.

    ``holder_id`` is the creature whose turn boundary this is.  It decides who
    the "holder" triggers apply to and nothing else: membership still comes from
    the zone.
    """

    if not isinstance(combat, dict):
        # 开场第一个回合的 turn-start 在战斗状态建立之前跑（combat is None），
        # 那时场上不可能有区域。
        return []
    events: list[dict[str, Any]] = []
    round_index = int(combat.get("round", 0) or 0)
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
            settled = [
                actor_id for actor_id in _subjects(
                    engine, combat, zone, rule, holder_id, trigger,
                )
                # "A creature makes this save only once per turn": the same
                # zone cannot hit the same creature twice at one boundary,
                # even when two rules list the same trigger.
                if not _already_settled(zone, actor_id, round_index)
            ]
            if not settled:
                continue
            events.extend(
                _settle_rule(engine, instance, combat, zone, rule, settled, rng),
            )
            for actor_id in settled:
                events.append({
                    "type": "dnd2024.zone.settled", "zone_id": zone_id,
                    "actor_id": actor_id, "round": round_index,
                })
    return events


def _subjects(
    engine: Any, combat: dict[str, Any], zone: dict[str, Any],
    rule: dict[str, Any], holder_id: str, trigger: str,
    chosen: Any = None,
) -> list[str]:
    members = zone_members(combat, zone)
    if trigger == "enter":
        # 进入是一次移动造成的事实：只有移动者本人算"进入"，圈里原来的人
        # 不能因为别人走进来就被再结算一次。
        members = [actor for actor in members if actor == holder_id]
    subject = str(rule.get("subject") or "all")
    if subject == "others":
        caster = str(zone.get("caster_id") or "")
        members = [actor for actor in members if actor != caster]
    elif subject == "chosen":
        # "of your choice"：客户端报的就是被选中者，与区域成员求交——报一个
        # 区域外的人不会因此被法术影响。
        picked = {str(item) for item in chosen or []}
        members = [actor for actor in members if actor in picked]
    elif subject == "designated":
        target = str(zone.get("target_id") or "")
        members = [actor for actor in members if actor == target]
    return members


def _already_settled(zone: dict[str, Any], actor_id: str, round_index: int) -> bool:
    settled = zone.get("settled")
    if not isinstance(settled, dict):
        return False
    return int(settled.get(actor_id, -1) or -1) == round_index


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
    cast: SettlementCast | None = None,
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
    dc = int(zone.get("save_dc") or 0)
    if dc <= 0:
        # A zone with no DC cannot answer "did they resist?"; refusing here is
        # better than silently saving with DC 0.
        raise ValueError(f"zone has no save DC: {zone.get('spell_ref') or '?'}")
    if not subjects:
        # 没人挨着就不掷骰：掷了会白推 rng 的数列，后面每一次掷骰都错位。
        return []
    basis = _damage_basis(engine, instance, combat, zone, cast)
    events: list[dict[str, Any]] = []
    spent = _EmpoweredSpent()
    # 共享的那些先掷一次：它们与"谁在里面"无关，只与这次施放有关。
    shared = _roll_shared(engine, items, basis, rng, events, spent)
    caster = str(zone.get("caster_id") or "")
    for actor_id in subjects:
        target = engine._actor_view(instance, combat, actor_id)
        check = engine._saving_throw_check(
            instance, combat, target, actor_id, save, dc, caster, [], rng,
            against_spell=True,
        )
        events.append(check)
        succeeded = bool(check.get("success"))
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
                    engine, instance, applied, target, actor_id, save, succeeded,
                ))
            if succeeded:
                continue
            # 条件与推挤走同一个渲染器，与施法路径逐键相同：来源快照、键序、
            # 维护者都由这里声明，结算不再自己拼一份"区域版"的事件。
            # 推挤排在条件之前，是渲染器的顺序（施法侧也是这个顺序）。
            events.extend(render_effect(
                item, target_id=actor_id, source_actor_id=caster,
                source=_settlement_source(zone, item, dc),
                direction=_push_direction(combat, item, actor_id, caster),
            ))
    return events


def entered_zone_events(
    engine: Any, instance: Any, combat: dict[str, Any], actor_id: str, *,
    distance: int, target_cell: dict[str, int] | None, rng: Any,
) -> list[dict[str, Any]]:
    """Zones this move walks into, settled at the moment of entry.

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
    if not entered:
        return []
    return zone_settlement_events(
        engine, instance, preview, "enter", rng=rng,
        holder_id=actor_id, zone_ids=entered,
    )


def settle_area_on_create(
    engine: Any, instance: Any, combat: dict[str, Any], area: dict[str, Any], *,
    rng: Any, settlements: Any, chosen: Any = None,
    cast: SettlementCast | None = None,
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
    events: list[dict[str, Any]] = []
    for rule in rules:
        if str(rule.get("at")) != "on_create":
            continue
        subjects = _subjects(
            engine, combat, area, rule, "", "on_create", chosen,
        )
        events.extend(
            _settle_rule(engine, instance, combat, area, rule, subjects, rng, cast),
        )
    return events


def area_from_intent(
    engine: Any, combat: dict[str, Any], effect: dict[str, Any],
    payload: Any, actor_id: str, target_ids: list[str],
) -> dict[str, Any]:
    """A zone-shaped area built from a cast, so it can be settled or stored.

    On a board the origin is a **grid intersection** taken from `area_origin`;
    without one it falls back to the anchor's cell, which is the old behaviour
    and is recorded as a limitation.  In theater the origin is the anchor's
    one-dimensional position.
    """

    point, direction = spatial.area_placement(payload)
    area: dict[str, Any] = {
        "shape": str(effect.get("shape") or "sphere"),
        "size_ft": int(effect.get("size_ft") or 0),
        "length_ft": int(effect.get("length_ft") or 0),
        "width_ft": int(effect.get("width_ft") or 0),
        "origin_mode": str(effect.get("origin_mode") or "center"),
        "direction_deg": direction if direction is not None
        else effect.get("direction_deg"),
        # 由 cast_area_events 填：它拿得到 instance 与法术快照。
        "save_dc": 0,
        "caster_id": actor_id,
        "projection": THEATER_PROJECTION,
    }
    if spatial.is_grid(combat):
        if point is not None:
            area["origin_point"] = point
        else:
            point = spatial.zone_origin_point(
                combat, _anchor_actor(actor_id, target_ids, area),
            )
            if point is None:
                raise spatial.SpatialError(
                    "MISSING_AREA_ORIGIN",
                    "a grid area needs area_origin or an anchor on the board",
                )
            area["origin_point"] = point
        area["projection"] = GRID_PROJECTION
    else:
        anchor = _anchor_actor(actor_id, target_ids, area)
        area["origin"] = int((combat.get("positions") or {}).get(anchor, 0) or 0)
    return area


def _anchor_actor(actor_id: str, picked: list[str], area: dict[str, Any]) -> str:
    """这块区域以谁的位置为原点。

    三种情况源点都在施法者身上，但**理由不同**，所以判据也不同：

    * ``origin_mode: face`` —— 源点在形状的面上，而那个面贴着你（立方
      "originating from you"）；
    * ``origin_mode: self`` —— 显式声明"以你为心"（例如以自身为中心的球）；
    * ``cone`` / ``line`` —— 规则里这两种形状的源点**定义**就在施法者身上
      （"a 15-foot Cone originating from you"、"a line emanating from you"），
      所以不看 ``origin_mode``，也不需要数据记得写它。

    意图层还会拒绝带目标的贴面立方（`validation_spells`），这里守的是另一条
    路径：直接调 `_spell_events` 的内部调用方，不该因为多传了一个目标就把区域
    挪到别人脚下。锥与线则不拒绝目标——``subject: chosen`` 的锥仍要"选谁中"，
    锚点自源与目标列表可以同时存在。
    """

    if str(area.get("origin_mode") or "center") in {"face", "self"}:
        return actor_id
    if str(area.get("shape") or "") in {"cone", "line"}:
        return actor_id
    return picked[0] if picked else actor_id


def cast_area_events(
    engine: Any, instance: Any, combat: dict[str, Any], payload: Any,
    effect: dict[str, Any], actor_id: str, spell: dict[str, Any] | None, rng: Any,
    target_ids: list[str] | None = None, **zone_kwargs: Any,
) -> list[dict[str, Any]]:
    """Either settle an instantaneous area once, or leave a zone behind."""

    picked = [str(item) for item in target_ids or [] if str(item)]
    area = area_from_intent(engine, combat, effect, payload, actor_id, picked)
    area["save_dc"] = int(engine._spell_save_dc(
        engine._actor_view(instance, combat, actor_id), spell or {},
    ) or 0)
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
    if any(str(rule.get("at")) == "on_create"
           for rule in settlements if isinstance(rule, dict)):
        # 瞬时区域：结算一次，不落盘。它不是"持续到下一回合"，而是这一瞬间
        # 发生的事实，所以没有实例可存。
        return settle_area_on_create(
            engine, instance, combat, area, rng=rng, settlements=settlements,
            chosen=picked,
            cast=SettlementCast(
                intent=payload if isinstance(payload, dict) else {},
                plan=zone_kwargs.get("plan"),
            ),
        )
    return [engine._obscuring_zone_event(
        instance, combat, payload, effect, actor_id, spell=spell,
        target_ids=picked, area=area, **zone_kwargs,
    )]


def apply_area_fields(payload: dict[str, Any], area: dict[str, Any]) -> None:
    """Copy the geometry a cast computed onto the `zone.created` payload."""

    payload.update({
        "shape": area["shape"], "size_ft": area["size_ft"],
        "length_ft": area["length_ft"], "width_ft": area["width_ft"],
        "origin_mode": area["origin_mode"], "direction_deg": area["direction_deg"],
        "projection": area["projection"], "save_dc": area["save_dc"],
    })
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
    return RolledDamage(
        damage_type=str(payload.get("type") or "force"),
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
    actor_id: str, save_ability: str, succeeded: bool,
) -> list[dict[str, Any]]:
    """One creature's share of a settled damage roll.

    The order is the cast path's order and matters: the roll is already fixed
    (whether it was shared with everyone else in the area or rolled for this
    creature alone, the dice never change here), then the save's half with
    Evasion rewriting those two branches, then resistance once.
    """

    damage = applied.amount
    if succeeded:
        if not applied.half_on_success:
            damage = 0
        elif engine._evasion_applies(target, save_ability):
            # Evasion 改写的是"允许敏捷豁免半伤"的分支：成功 0、失败半伤，
            # 之后抗性仍只应用一次。
            damage = 0
        else:
            damage = damage // 2
    damage, resistance = engine._resist_damage(target, damage, applied.damage_type)
    if damage <= 0:
        return []
    event: dict[str, Any] = {
        "type": "resource.changed", "resource": "hp", "target_id": actor_id,
        "delta": -damage, "amount": damage,
        "damage_type": applied.damage_type,
        "critical": False, "rolls": applied.rolls,
    }
    if applied.overchannel:
        event["overchannel"] = True
    if resistance:
        event["resisted"] = True
        event["resistance"] = resistance
    relentless = engine._relentless_rage_marker(instance, target)
    if relentless:
        event["relentless"] = relentless
    return [event]


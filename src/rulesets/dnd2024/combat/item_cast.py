"""Item activation that casts a spell through the normal spell pipeline."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..items.activation_spells import item_spell_effect, spell_is_offered
from ..spells.adjudications import adjudication_entry, has_branch
from ..spells.wish import (
    GM_TEXT_ROUTE,
    MAX_REPLICATE_LEVEL,
    ITEM_REPLICATE_ALLOWED_KEYS,
    WISH_SPELL_ID,
    WISH_SPELL_REF,
    WishRefusal,
    normalize_wish_cast,
    replicate_spell_ref,
    wish_locked_in,
)
from .primitives import CombatIntentError
from .spell_shapes import Window, shape_of


def item_caster_view(
    actor: dict[str, Any], cast_fixed: Mapping[str, Any],
) -> dict[str, Any]:
    """The caster view for an item cast whose DC / attack bonus lives on the item.

    The fixed numbers replace the character's derived spell numbers inside this
    cast only: they come from ``activation.cast_fixed``, not from the sheet.
    Innate Sorcery is removed from the view too — a fixed item number is not
    the caster's sorcerer spell DC to improve.
    """

    view = dict(actor)
    if "save_dc" in cast_fixed:
        view["spell_save_dc"] = int(cast_fixed["save_dc"])
    if "attack_bonus" in cast_fixed:
        view["spell_attack_bonus"] = int(cast_fixed["attack_bonus"])
    if "ability" in cast_fixed:
        view["spell_ability"] = str(cast_fixed["ability"])
    conditions = actor.get("conditions")
    if isinstance(conditions, Mapping) and "innate_sorcery" in conditions:
        view["conditions"] = {
            code: value for code, value in conditions.items()
            if code != "innate_sorcery"
        }
    return view


def tag_cast_provenance(
    events: list[dict[str, Any]], actor_id: str, cast_fixed: Mapping[str, Any],
) -> None:
    """Name the source on the checks an item cast produced.

    ``modifier_source`` / ``dc_source`` say ``item`` only when the number really
    came from the declaration; a caster's own spell numbers never get tagged.
    A stat-block cast passes ``source: "statblock"`` on the same override map.
    """

    source = str(cast_fixed.get("source") or "item")
    for event in events:
        if event.get("type") != "check.resolved":
            continue
        kind = str(event.get("kind") or "")
        if kind == "spell_attack" and "attack_bonus" in cast_fixed:
            event["modifier_source"] = source
        elif (
            kind == "saving_throw"
            and "save_dc" in cast_fixed
            and str(event.get("source_actor_id") or "") == actor_id
        ):
            event["dc_source"] = source


def item_spell_replicable(automation: Any) -> bool:
    """Single-target, placeable, direct-cast spell that an item can express."""

    if not spell_is_offered(automation) or not isinstance(automation, Mapping):
        return False
    if int(automation.get("target_count") or 1) != 1 or automation.get("repeat_targets"):
        return False
    shape = shape_of(dict(automation))
    if shape.window is not Window.CAST:
        return False
    if (
        shape.construct_target or shape.summon_target or shape.form_target
        or shape.preserve_target or automation.get("summon_kind")
        or shape.cell_target
    ):
        return False
    return True


def item_wish_target_id(
    replicate: Mapping[str, Any], actor_id: str, effect: Mapping[str, Any],
) -> str:

    raw_ids = replicate.get("target_ids")
    if raw_ids is not None:
        if (
            not isinstance(raw_ids, list) or len(raw_ids) != 1
            or not isinstance(raw_ids[0], str) or not raw_ids[0]
        ):
            raise WishRefusal(
                "wish_replicate_not_item_castable", "item wish replicate needs one target"
            )
        value: Any = raw_ids[0]
    else:
        value = replicate.get("target_id")
    if value in (None, ""):
        if effect.get("target_scope") == "self":
            return actor_id
        raise WishRefusal(
            "wish_replicate_not_item_castable", "item wish replicate requires target_id"
        )
    if not isinstance(value, str):
        raise WishRefusal(
            "wish_replicate_not_item_castable", "target_id must be a string"
        )
    return actor_id if value == "self" else value


def validate_wish_item_cast(
    engine: Any, instance: Any, combat: dict[str, Any], payload: Mapping[str, Any],
    actor: Mapping[str, Any], selected: Mapping[str, Any],
    entry_decl: Mapping[str, Any],
) -> None:
    """Validate an in-combat item activation that casts a branch spell (Wish)."""

    from ..field.adjudications import (
        AdjudicationRefusal,
        validate_adjudication_cast,
    )
    from ..field.communications import CommRefusal

    actor_id = str(actor["actor_id"])
    canonical = engine._canonical_for_actor(instance, actor_id) or {}
    if wish_locked_in(canonical.get("conditions")) or wish_locked_in(actor.get("conditions")):
        raise WishRefusal("wish_locked", "you can never cast Wish again")
    try:
        wish_cast = normalize_wish_cast(payload, entry=entry_decl, spells=engine.spells)
    except WishRefusal as exc:
        raise WishRefusal(exc.code, exc.message) from None

    raw_target = payload.get("target_id")
    if raw_target is not None and str(raw_target) not in {actor_id, "self"}:
        raise CombatIntentError("this item can only target its user")

    if wish_cast.option.get("route") == GM_TEXT_ROUTE:
        try:
            validate_adjudication_cast(
                engine.read_state(instance), dict(entry_decl), dict(payload), gm_request=True,
            )
        except (AdjudicationRefusal, CommRefusal) as exc:
            raise WishRefusal(exc.code, exc.message) from None
        return

    replicate = dict(wish_cast.replicate or {})
    extra_keys = sorted(set(replicate) - ITEM_REPLICATE_ALLOWED_KEYS)
    if extra_keys:
        raise WishRefusal(
            "wish_replicate_not_item_castable",
            f"field is not expressible on item Wish: {extra_keys[0]}",
        )
    dup_ref = replicate_spell_ref(wish_cast)
    dup_id = dup_ref.removeprefix("spell:")
    effect = engine.catalog.spell_effects.get(dup_id)
    if not item_spell_replicable(effect) or not isinstance(effect, Mapping):
        raise WishRefusal(
            "wish_replicate_not_item_castable",
            "this spell cannot be duplicated by an item",
        )
    dt_choice = effect.get("damage_type_choice")
    if dt_choice:
        if replicate.get("damage_type") not in dt_choice:
            raise WishRefusal(
                "wish_replicate_not_item_castable", "replicate damage_type choice is required"
            )
    elif "damage_type" in replicate:
        raise WishRefusal(
            "wish_replicate_not_item_castable", "this spell does not take damage_type"
        )
    r_choice = effect.get("resist_choice")
    if r_choice:
        if replicate.get("resist_type") not in r_choice:
            raise WishRefusal(
                "wish_replicate_not_item_castable", "replicate resist_type choice is required"
            )
    elif "resist_type" in replicate:
        raise WishRefusal(
            "wish_replicate_not_item_castable", "this spell does not take resist_type"
        )
    dup_target_id = item_wish_target_id(replicate, actor_id, effect)
    engine._validate_item_spell_target(
        instance, combat, dict(actor), dup_target_id, {"spell": dup_id},
        {**replicate, "target_id": dup_target_id},
    )


def wish_item_cast_events(
    engine: Any, instance: Any, combat: dict[str, Any], payload: Mapping[str, Any],
    actor_id: str, selected: Mapping[str, Any], entry_decl: Mapping[str, Any], rng: Any,
) -> list[dict[str, Any]]:
    """Settle an item's Wish cast after the item already paid action and charges."""

    from ..field.adjudications import adjudication_effect_events, adjudication_id_for

    wish_cast = normalize_wish_cast(payload, entry=entry_decl, spells=engine.spells)
    is_dup = wish_cast.option.get("route") != GM_TEXT_ROUTE
    cast_event: dict[str, Any] = {
        "type": "dnd2024.spell.cast", "actor_id": actor_id,
        "spell_ref": WISH_SPELL_REF, "slot_level": 9,
        "target_ids": [actor_id], "context": "item", "branch": wish_cast.branch,
    }
    if is_dup:
        cast_event["replicate_spell_ref"] = replicate_spell_ref(wish_cast)
    events: list[dict[str, Any]] = [cast_event]

    if not is_dup:
        spell = engine.spells.get(WISH_SPELL_REF)
        spell = spell if isinstance(spell, dict) else {"id": WISH_SPELL_ID, "level": 9}
        intent_id = str(payload.get("intent_id") or "")
        events.extend(adjudication_effect_events(
            engine, instance, dict(payload), actor_id=actor_id,
            spell_ref=WISH_SPELL_REF, spell=spell, entry=dict(entry_decl),
            slot_level=9, target_ids=[],
            adjudication_id=adjudication_id_for(intent_id, WISH_SPELL_REF),
            now_minute=int(engine._logical_minutes(instance)), clock_offset_minutes=0,
            branch=wish_cast.branch, wish_text=wish_cast.wish_text, rng=rng,
        ))
        return events

    replicate = dict(wish_cast.replicate or {})
    dup_ref = replicate_spell_ref(wish_cast)
    dup_id = dup_ref.removeprefix("spell:")
    effect = engine.catalog.spell_effects.get(dup_id)
    effect = effect if isinstance(effect, Mapping) else {}
    target_id = item_wish_target_id(replicate, actor_id, effect)
    extra_intent = {
        k: replicate[k] for k in ("damage_type", "resist_type", "remove_condition")
        if k in replicate
    }
    inner_entry: dict[str, Any] = {"spell": dup_id, "charge_cost": 0}
    events.extend(item_cast_events(
        engine, instance, combat, actor_id, inner_entry, target_id, rng,
        extra_intent=extra_intent,
    ))
    return events


def item_wish_row_projection(
    bundle: Any, spell_id: str, spell_effects: Mapping[str, Any], spell_catalog: Any,
) -> dict[str, Any]:
    """``branches`` and ``replicate_options`` for an item's branch-spell row."""

    from ..spells.adjudications import project_branch_options
    from ..combat.spell_shapes import SPELL_MODE_SHAPES

    entry_decl = adjudication_entry(bundle, spell_id)
    catalog_rows = getattr(spell_catalog, "spells", None)
    if catalog_rows is None and isinstance(spell_catalog, Mapping):
        catalog_rows = {
            str(key).removeprefix("spell:"): value
            for key, value in spell_catalog.items()
            if isinstance(value, Mapping) and "level" in value
        }
    catalog_rows = catalog_rows or {}
    options: list[dict[str, Any]] = []
    for bare in sorted(catalog_rows):
        effect = spell_effects.get(bare)
        if not item_spell_replicable(effect) or not isinstance(effect, dict):
            continue
        spell = spell_catalog.get(f"spell:{bare}") or catalog_rows.get(bare) or {}
        level = int(spell.get("level") or 0)
        if level < 0 or level > MAX_REPLICATE_LEVEL:
            continue
        row: dict[str, Any] = {
            "spell_ref": f"spell:{bare}",
            "name": str(spell.get("name") or bare),
            "level": int(spell.get("level") or 0),
            "mode": str(effect.get("mode") or ""),
            "target_side": SPELL_MODE_SHAPES[str(effect["mode"])].side.value,
        }
        if effect.get("target_scope"):
            row["target_scope"] = effect["target_scope"]
        for key in ("damage_type_choice", "resist_choice", "remove_condition_choices"):
            if effect.get(key):
                row[key] = list(effect[key])
        options.append(row)
    options.sort(key=lambda row: (int(row.get("level") or 0), row["name"], row["spell_ref"]))
    out: dict[str, Any] = {}
    if isinstance(entry_decl, dict):
        out["branches"] = project_branch_options(entry_decl)
    out["replicate_options"] = options
    return out


def selected_item_spell_events(
    settler: Any, instance: Any, combat: dict[str, Any], payload: Mapping[str, Any],
    actor_id: str, selected: dict[str, Any], target_id: str, rng: Any,
    *, cast_fixed: Mapping[str, Any] | None = None, bundle: Any = None,
) -> list[dict[str, Any]]:
    """Settle one selected item spell row (branch Wish or ordinary item spell)."""

    entry = (
        adjudication_entry(bundle, str(selected.get("spell") or ""))
        if bundle is not None else None
    )
    if isinstance(entry, dict) and has_branch(entry):
        return wish_item_cast_events(
            settler, instance, combat, payload, actor_id, selected, entry, rng,
        )
    return item_cast_events(
        settler, instance, combat, actor_id, selected, target_id, rng,
        cast_fixed=cast_fixed,
        extra_intent=(
            {"remove_condition": str(payload["remove_condition"])}
            if payload.get("remove_condition") is not None else None
        ),
    )


def item_cast_events(
    settler: Any, instance: Any, combat: dict[str, Any], actor_id: str,
    entry: dict[str, Any], target_id: str, rng: Any,
    cast_fixed: Mapping[str, Any] | None = None,
    extra_intent: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """One item casting one spell: the spell's own events, paid once.

    合成的 intent 是**最小**的：不带施法者的超魔法、强效、幸运点——那些属于
    "角色在施法"，这一次是物品在施法。``slot_level`` 只在数据**声明了**才写：
    法杖的"火球术（七环版本）"就是它付的那一环；没声明时才用法术自身环阶。
    写死一个数会让"以几环放"变成代码里的常量，而不是物品的声明。

    ``cast_fixed`` 是物品自带的固定 DC / 攻击加值（``activation.cast_fixed``）：
    它替代施法者自己的法术数值，并在结算事件里以 ``dc_source: "item"`` /
    ``modifier_source: "item"`` 标明来源。玩家自己施法（intent 的
    ``cast_spell``）永远拿不到这条覆盖。

    分派留在 ``resolution`` 那一层而不是 ``activation_effect_events``：那个
    工厂拿不到 combat、也不该拿（法术结算归引擎），脱战侧对同一个 mode 直接
    拒绝。这是对"一个 mode 一处分派"的有意偏离，不是漏改。

    ``settler`` 是提供 ``_spell_events`` 的战斗混入（``spell_resolution``）；
    独立成模块只为 ``spell_resolution.py`` 的体积棘轮，逻辑仍只有这一处。

    物品激活只有一个 ``target_id``，而多发法术（Magic Missile 的飞弹）把
    ``target_ids`` 的条数当发数。声明了 ``repeat_targets`` 的多目标法术由物品
    施放时，把唯一的 ``target_id`` 重复到本次施放的 ``target_count`` 次；非
    ``repeat_targets`` 的多目标法术仍只指向一个目标。

    本次发数不是数据里那个常量：条目声明了 ``slot_level`` 时按那一环升环
    （``target_count + upcast_target_count * (slot_level - spell_level)``）。
    法杖的"火球术（七环版本）"是七环，替身法杖的三环魔法飞弹就是五发——只数
    基础三发会把声明的环阶吞掉，结算只看到三发。
    """

    spell_id = str(entry["spell"])
    spell_effect = item_spell_effect(
        settler.catalog.spell_effects.get(spell_id), entry,
    )
    if entry.get("self_only") and target_id != actor_id:
        raise CombatIntentError("this item can only target its user")
    if spell_effect is None:
        spell_effect = {}
    raw_slot = entry.get("slot_level")
    declared = raw_slot if isinstance(raw_slot, int) and not isinstance(raw_slot, bool) else None
    count = int(spell_effect.get("target_count", 1) or 1)
    upcast_targets = int(spell_effect.get("upcast_target_count", 0) or 0)
    if declared is not None and upcast_targets:
        spells = getattr(settler, "spells", None)
        base = spells.get(f"spell:{spell_id}") if spells is not None else None
        if isinstance(base, dict) and isinstance(base.get("level"), int):
            count += upcast_targets * max(0, declared - int(base["level"]))
    target_ids = [target_id]
    if count > 1 and bool(spell_effect.get("repeat_targets")):
        target_ids = [target_id] * count
    intent: dict[str, Any] = {
        "type": "cast_spell",
        "actor_id": actor_id,
        # 数据写的是目录条目的裸 id，intent 里的施法者身份是 ``spell:<id>``；
        # 命名空间的补全只在这里发生一次。
        "spell_ref": f"spell:{spell_id}",
        "target_ids": target_ids,
    }
    if declared is not None:
        # 不新增 intent 键分支（fitness 的 intent_switch 只看字面量下标）。
        intent = {**intent, "slot_level": declared}
    if extra_intent:
        intent = {**intent, **dict(extra_intent)}
    override = spell_effect or None
    call: dict[str, Any] = {"pay_cost": False}
    if cast_fixed:
        # 只在声明了固定数值时才把新关键字传给 ``_spell_events``：没有
        # ``cast_fixed`` 的施放与引入本片之前调用形状完全一致。
        call["cast_fixed"] = cast_fixed
    if any(key in entry for key in ("no_concentration", "duration")):
        # 同理：只有条目真的改写了效果（去专注 / 改时长）时才传覆盖形状；
        # 纯 ``self_only`` 条目与目录同形，不传时读目录即可。
        call["spell_effect"] = override
    events = settler._spell_events(instance, combat, intent, rng, **call)
    if cast_fixed:
        tag_cast_provenance(events, actor_id, cast_fixed)
    return events

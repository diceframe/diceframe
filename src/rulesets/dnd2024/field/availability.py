"""Dock projection for out-of-combat (field) actions.

The field engine and the dock must ask the same question: may this actor take
this action without initiative?  The hostile/non-hostile answer comes from the
single ``field.scope.classify`` predicate; spell slots, item charges and
capability preconditions come from the combat projection helpers, so a row
shown here is one the field validator will actually accept.

Combat availability keeps its own entry point.  This module only runs when no
combat is active; the field engine delegates to ``super()`` otherwise.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..combat.capability_projection import project_capability_action
from ..combat.check_modes import condition_flags
from ..items.activation import ItemActivationError, validate_activation_declaration
from ..items.activation_save import ACTIVATION_SAVE_MODES
from ..spells.adjudications import (
    adjudication_entry,
    comm_part,
    has_branch,
    project_branch_options,
    spell_adjudication_ids,
)
from ..spells.wish import MAX_REPLICATE_LEVEL, WISH_SPELL_ID
from ..spells.casting import free_cast_resource
from ..spells.casting_time_modes import casting_time_mode_rows, has_casting_time_modes
from ..spells.ritual import ritual_capable_refs, spellbook_refs
from ..timeunits import casting_time_to_seconds
from .adjudications import has_gm_text
from .eligibility import field_action_eligible
from .expiry import (
    minutes_for_effect,
    minutes_for_narrative,
    narrative_is_permanent,
    needs_deadline,
)
from .revive import REVIVE_SEMANTICS, is_fully_implemented, revive_definition
from .scope import FIELD, FIELD_SPELL_MODES, classify


def _item_field_allowed(engine: Any, item_ref: Any) -> bool:
    """Drop reaction and spell activations the field validator would refuse."""

    item = engine.bundle.get("item", str(item_ref or "").removeprefix("item:"))
    if not isinstance(item, dict):
        return False
    try:
        declaration = validate_activation_declaration(item)
    except ItemActivationError:
        return False
    if declaration is None or str(declaration.get("cost") or "") == "reaction":
        return False
    if declaration.get("spells"):
        # 物品施法走战斗结算（目标规则、掩体、先攻内的动作经济）；脱战
        # 这条路径没有战斗引擎的目标校验，不能在这里悄悄放出一发法术。
        return False
    mode = str((declaration.get("effect") or {}).get("mode") or "")
    if mode in ACTIVATION_SAVE_MODES:
        return False
    return mode != "spell"


def _field_targets(
    engine: Any, instance: Any, combat: dict[str, Any], *, include_dead: bool = False,
) -> list[dict[str, Any]]:
    """Only allies are offered: an enemy row is a shortcut to a refusal.

    ``include_dead`` widens the party list to fallen allies so a revive spell
    has someone to target; callers pass it only when a revive row exists.
    """

    if include_dead:
        return [
            target for target in engine._all_targets(instance, combat)
            if target.get("side") == "party"
        ]
    return engine._party_targets(instance, combat)


def _actor_ref(actor_id: str, instance: Any) -> str:
    """Accept both the gameplay boundary's bare uid and a full actor id."""

    if actor_id.startswith("player:"):
        return actor_id
    if actor_id.startswith("companion:"):
        return actor_id
    return f"player:{actor_id.removeprefix('player:')}"


def _has_canonical_state(instance: Any, uid: str) -> bool:
    """Legacy sheets without canonical state are skipped instead of raising.

    A pure read projection must not crash on an un-migrated save; the same
    rule as ``combat.primitives.canonical`` without its exception.
    """

    sheet = instance.get_character_sheet(uid)
    return isinstance(sheet, dict) and (
        isinstance(sheet.get("ruleset_character"), dict)
        or bool(sheet.get("rule_binding"))
    )


def _spell_slot_levels(
    actor: dict[str, Any], spell_ref: str, spell: dict[str, Any],
) -> list[int]:
    level = int(spell.get("level") or 0)
    if level == 0:
        return [0]
    levels = [
        int(number) for number, count in (actor.get("slots") or {}).items()
        if int(count) > 0 and int(number) >= level
    ]
    for number, count in (actor.get("font_slots") or {}).items():
        if int(count) > 0 and int(number) >= level:
            levels.append(int(number))
    if free_cast_resource(actor, spell_ref, level) is not None:
        levels.append(0)
    return sorted(set(levels))


def _ritual_refs(
    engine: Any, actor: dict[str, Any], canonical: dict[str, Any],
) -> set[str]:
    return ritual_capable_refs(
        prepared_refs=actor.get("spell_refs") or (),
        spellbook_refs=spellbook_refs(canonical),
        spells=engine.spells,
        ritual_adept=engine.features.has_feature(canonical, "ritual_adept"),
    )


def _spell_text_fields(spell: Mapping[str, Any]) -> dict[str, Any]:
    """Presentation fields every field cast row carries for the spell card."""

    return {
        "description": str(spell.get("description") or ""),
        "school": str(spell.get("school") or ""),
        "duration": str(spell.get("duration") or ""),
        "range_text": str(spell.get("range") or ""),
        "components": [str(item) for item in (spell.get("components") or [])],
        "material_text": str(spell.get("material_text") or ""),
        "concentration": bool(spell.get("concentration")),
    }


def _field_spell_rows(
    engine: Any, instance: Any, actor: dict[str, Any], canonical: dict[str, Any],
) -> list[dict[str, Any]]:
    if condition_flags(
        engine.catalog.conditions, actor.get("conditions") or {},
    )["blocks_spellcasting"]:
        return []
    capabilities = engine._field_capability_table(canonical)
    adjudication_spells = spell_adjudication_ids(engine.bundle)
    revive_refs = frozenset(REVIVE_SEMANTICS)
    revive_ids = frozenset(key.removeprefix('spell:') for key in revive_refs)
    ritual = _ritual_refs(engine, actor, canonical)
    rows: list[dict[str, Any]] = []
    economy = {"action": 1, "bonus_action": 1, "reaction": 1}
    declared_rows = engine._available_spells(instance, actor, economy)
    from ..spells.sources import actor_spell_source

    declared = {str(row["spell_ref"]) for row in declared_rows}
    for row in declared_rows:
        spell_ref = str(row["spell_ref"])
        source = actor_spell_source(actor, spell_ref)
        decision = classify(
            {"type": "cast_spell", "spell_ref": spell_ref},
            spell_effects=engine.catalog.spell_effects,
            spells=engine.spells,
            capabilities=capabilities,
            adjudication_spells=adjudication_spells,
            revive_spells=revive_ids,
        )
        if not decision.allowed:
            continue
        spell = engine.spells.get(spell_ref, source=source)
        if not isinstance(spell, dict):
            continue
        row.update(_spell_text_fields(spell))
        if has_casting_time_modes(spell_ref.removeprefix("spell:")):
            row["casting_time_modes"] = casting_time_mode_rows(spell_ref.removeprefix("spell:"))
        adj_entry = adjudication_entry(engine.bundle, spell_ref)
        if has_branch(adj_entry):
            row["branches"] = project_branch_options(adj_entry)
            row["replicate_options"] = _field_wish_replicate_options(engine, actor)
        effect = engine.catalog.spell_effect(spell_ref, source=source)
        if needs_deadline(effect):
            levels = [
                int(level) for level in row.get("available_slot_levels") or []
                if minutes_for_effect(effect, spell, int(level)) is not None
            ]
            if not levels:
                continue
            row["available_slot_levels"] = levels
        if spell_ref in ritual:
            row["ritual"] = True
            row["ritual_only"] = not row.get("available_slot_levels")
        rows.append(row)

    seen = set(declared)
    known = list(actor.get("spell_refs") or []) + sorted(ritual - seen)
    for spell_ref in known:
        spell_ref = str(spell_ref)
        if spell_ref in seen:
            continue
        seen.add(spell_ref)
        source = actor_spell_source(actor, spell_ref)
        spell = engine.spells.get(spell_ref, source=source)
        if not isinstance(spell, dict):
            continue
        effect = engine.catalog.spell_effect(spell_ref, source=source)
        if effect is not None:
            # A declared spell with no combat slot is not a field spell: the
            # combat projection is the authority for those rows.
            continue
        decision = classify(
            {"type": "cast_spell", "spell_ref": spell_ref},
            spell_effects=engine.catalog.spell_effects,
            spells=engine.spells,
            capabilities=capabilities,
            adjudication_spells=adjudication_spells,
            revive_spells=revive_ids,
        )
        if not decision.allowed:
            continue
        if spell_ref in revive_refs:
            definition = revive_definition(spell_ref)
            prepared = set(actor.get("spell_refs") or ())
            levels = (
                _spell_slot_levels(actor, spell_ref, spell)
                if spell_ref in prepared else []
            )
            if definition is None or not is_fully_implemented(definition) or not levels:
                continue
            rows.append({
                "spell_ref": spell_ref, "name": spell["name"],
                "level": spell["level"], "casting_time": spell["casting_time"],
                "available_slot_levels": levels, "mode": "revive",
                "target_kind": "creature", "required_targets": True,
                "target_side": "ally", "target_count": 1,
                **_spell_text_fields(spell),
            })
            continue
        entry = adjudication_entry(engine.bundle, spell_ref)
        if not isinstance(entry, dict):
            continue
        targets = entry.get("targets") or {}
        is_ritual = spell_ref in ritual
        prepared = set(actor.get("spell_refs") or ())
        # A prepared ritual spell keeps both routes: its normal slot cast and
        # the ritual (slot_level 0).  A spellbook-only Ritual Adept spell has
        # no slot route at all -- it is not prepared.
        levels = (
            _spell_slot_levels(actor, spell_ref, spell)
            if spell_ref in prepared else []
        )
        if is_ritual:
            if not levels:
                levels = [0]
            ritual_only = levels == [0]
        else:
            ritual_only = False
        if not levels:
            continue
        if (
            bool(spell.get("concentration"))
            and minutes_for_narrative(spell) is None
            and not narrative_is_permanent(spell)
        ):
            continue
        adj_row: dict[str, Any] = {
            "spell_ref": spell_ref,
            "name": spell["name"],
            "level": spell["level"],
            "casting_time": spell["casting_time"],
            "available_slot_levels": levels,
            "mode": "adjudication",
            "adjudication": True,
            **({"casting_time_modes": casting_time_mode_rows(spell_ref.removeprefix("spell:"))} if has_casting_time_modes(spell_ref.removeprefix("spell:")) else {}),
            "needs_gm_reply": has_gm_text(entry),
            "target_kind": str(targets.get("kind") or "self"),
            "required_targets": bool(targets.get("required")),
            "target_side": "ally",
            "target_count": 1,
            **_spell_text_fields(spell),
            **({"ritual": True, "ritual_only": ritual_only} if is_ritual else {}),
        }
        if has_branch(entry):
            adj_row["branches"] = project_branch_options(entry)
            adj_row["replicate_options"] = _field_wish_replicate_options(engine, actor)
        rows.append(adj_row)
    return rows


def _field_wish_replicate_options(
    engine: Any, actor: dict[str, Any],
) -> list[dict[str, Any]]:
    """Field-routable spells of level <= 8 that Wish may duplicate."""

    from ..combat.action_adapter import spell_target_limit
    from ..combat.spell_shapes import SPELL_MODE_SHAPES, Window, shape_of

    capabilities = engine._field_capability_table()
    adjudication_spells = spell_adjudication_ids(engine.bundle)
    catalog_rows = getattr(engine.spells, "spells", None) or {}
    options: list[dict[str, Any]] = []
    for bare in sorted(catalog_rows):
        if bare == WISH_SPELL_ID:
            continue
        spell_ref = f"spell:{bare}"
        spell = engine.spells.get(spell_ref)
        if not isinstance(spell, dict):
            continue
        level = spell.get("level")
        if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= MAX_REPLICATE_LEVEL:
            continue
        decision = classify(
            {"type": "cast_spell", "spell_ref": spell_ref},
            spell_effects=engine.catalog.spell_effects,
            spells=engine.spells,
            capabilities=capabilities,
            adjudication_spells=adjudication_spells,
        )
        if not decision.allowed:
            continue
        effect = engine.catalog.spell_effects.get(bare)
        entry = adjudication_entry(engine.bundle, bare)
        if effect is not None:
            mode = str(effect.get("mode") or "")
            if mode not in FIELD_SPELL_MODES or shape_of(effect).window is not Window.CAST:
                continue
            revive_semantics = revive_definition(spell_ref)
            if revive_semantics is not None and not is_fully_implemented(revive_semantics):
                continue
            target_scope = effect.get("target_scope")
            row: dict[str, Any] = {
                "spell_ref": spell_ref,
                "name": str(spell.get("name") or bare),
                "level": level,
                "mode": mode,
                "target_side": SPELL_MODE_SHAPES[mode].side.value,
                "target_count": int(spell_target_limit(
                    effect, spell, level,
                    character_level=int((actor.get("build") or {}).get("level", 1) or 1),
                )),
                "required_targets": True,
                "needs_gm_reply": False,
            }
            if target_scope:
                row["target_scope"] = str(target_scope)
            if effect.get("resist_choice"):
                row["resist_choice"] = list(effect["resist_choice"])
            if effect.get("damage_type_choice"):
                row["damage_type_choice"] = list(effect["damage_type_choice"])
            if effect.get("remove_condition_choices"):
                row["remove_condition_choices"] = list(effect["remove_condition_choices"])
            options.append(row)
            continue
        if (
            not isinstance(entry, dict) or has_branch(entry)
            or comm_part(entry) is not None or has_casting_time_modes(bare)
        ):
            continue
        targets = entry.get("targets") or {}
        options.append({
            "spell_ref": spell_ref,
            "name": str(spell.get("name") or bare),
            "level": level,
            "mode": "adjudication",
            "target_side": "ally",
            "target_count": int(targets.get("max") or 1),
            "target_kind": str(targets.get("kind") or "self"),
            "required_targets": bool(targets.get("required")),
            "target_scope": "self" if targets.get("kind") == "self" else "",
            "needs_gm_reply": has_gm_text(entry),
        })
    options.sort(key=lambda row: (int(row.get("level") or 0), row["name"], row["spell_ref"]))
    return options


def _gm_override_action(
    engine: Any, instance: Any, actor_ref: str, version: int,
    adjudication_spells: frozenset[str],
) -> dict[str, Any] | None:
    """The GM-only override catalogue: undeclared spells and player actors.

    The row is data for the GM override form / Agent tool; submitting still
    goes through a normal ``cast_spell`` intent with ``gm_override: true``.
    """

    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    if not gm_uid or actor_ref != f"player:{gm_uid}":
        return None
    effects = engine.catalog.spell_effects
    catalog = engine.spells
    catalog_rows = getattr(catalog, "spells", None) or {}
    labels = getattr(catalog, "labels", None) or {}
    spells: list[dict[str, Any]] = []
    for bare, spell in catalog_rows.items():
        if (
            bare in effects or bare in adjudication_spells
            or revive_definition(f"spell:{bare}") is not None
        ):
            continue
        if not isinstance(spell, Mapping):
            continue
        # Only offer what the field validator will actually accept: reaction
        # casts are refused by scope and an ambiguous casting time cannot be
        # scheduled out of combat.
        decision = classify(
            {"type": "cast_spell", "spell_ref": f"spell:{bare}", "gm_override": True},
            spell_effects=effects,
            spells=catalog,
            capabilities={},
            adjudication_spells=adjudication_spells,
        )
        if decision.kind != FIELD:
            continue
        if casting_time_to_seconds(str(spell.get("casting_time") or "")) is None:
            continue
        spells.append({
            "spell_ref": f"spell:{bare}",
            "name": str(labels.get(bare) or spell.get("name") or bare),
            "level": int(spell.get("level") or 0),
            "casting_time": str(spell.get("casting_time") or ""),
            "ritual": bool(spell.get("ritual")),
        })
    spells.sort(key=lambda row: (row["level"], row["name"], row["spell_ref"]))
    players = getattr(instance, "players", None) or {}
    actors = [
        {
            "actor_id": f"player:{uid}",
            "name": str((players.get(uid) or {}).get("character_name") or uid),
        }
        for uid in sorted(players)
    ]
    return {
        "type": "gm_spell_override",
        "label": "GM: allow an undeclared spell",
        "expected_version": version,
        "actor_id": f"player:{gm_uid}",
        "spells": spells,
        "actors": actors,
    }


def field_available_intents(
    engine: Any, instance: Any, actor_id: str,
) -> list[dict[str, Any]]:
    """Project the field actions one actor may submit right now."""

    state = engine.read_state(instance)
    combat = state["combat"]
    version = int(state["version"])
    actor_ref = _actor_ref(actor_id, instance)
    adjudication_spells = spell_adjudication_ids(engine.bundle)
    gm_row = _gm_override_action(engine, instance, actor_ref, version, adjudication_spells)
    gm_rows = [gm_row] if gm_row else []
    if not actor_ref.startswith("player:") or actor_ref.removeprefix("player:") not in instance.players:
        return gm_rows
    if not all(_has_canonical_state(instance, uid) for uid in instance.players):
        return gm_rows
    actor = engine._actor_view(instance, combat, actor_ref)
    canonical = engine._canonical_for_actor(instance, actor_ref)
    if not field_action_eligible(engine.catalog.conditions, canonical):
        return gm_rows
    economy = {"action": 1, "bonus_action": 1, "reaction": 1, "field_mode": True}
    actions: list[dict[str, Any]] = list(gm_rows)
    capabilities = engine._field_capability_table(canonical, actor)

    spells = _field_spell_rows(engine, instance, actor, canonical)
    if spells:
        revive_ready = any(
            revive_definition(row["spell_ref"]) is not None
            or any(
                revive_definition(str(opt.get("spell_ref") or "")) is not None
                for opt in (row.get("replicate_options") or ())
            )
            for row in spells
        )
        actions.append({
            "type": "cast_spell", "label": "Cast a spell", "actor_id": actor_ref,
            "expected_version": version, "spells": spells,
            "targets": _field_targets(
                engine, instance, combat, include_dead=revive_ready,
            ),
        })

    items = engine._available_item_activations(instance, combat, actor, economy)
    if items:
        allowed_items = [
            item for item in items
            if _item_field_allowed(engine, item.get("item_ref"))
            and classify(
                {"type": "activate_item", "item_ref": item.get("item_ref")},
                spell_effects=engine.catalog.spell_effects,
                spells=engine.spells,
                capabilities=capabilities,
                adjudication_spells=adjudication_spells,
            ).allowed
        ]
        if allowed_items:
            actions.append({
                "type": "activate_item", "label": "Use an item", "actor_id": actor_ref,
                "expected_version": version, "items": allowed_items,
                "targets": _field_targets(engine, instance, combat),
            })

    offered = engine._available_class_capabilities(
        actor, economy, language=str(getattr(instance, "language", "") or ""),
    )
    for capability in offered:
        decision = classify(
            {"type": "class_capability", "capability_id": capability.id},
            spell_effects=engine.catalog.spell_effects,
            spells=engine.spells,
            capabilities=capabilities,
            adjudication_spells=adjudication_spells,
        )
        if not decision.allowed:
            continue
        entry = project_capability_action(
            engine, capability, instance=instance, combat=combat,
            actor=actor, actor_id=actor_ref, version=version, include_self=True,
        )
        if entry is not None:
            actions.append(entry)
    return actions


__all__ = ["field_available_intents"]

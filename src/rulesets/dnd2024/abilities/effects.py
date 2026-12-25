"""Enabled trigger/effect table for monster ``ability_rules`` (S0 + S1 slice).

This is the single table allowed to narrow ``combat.effect_items`` per trigger
(D12); no other module may carry a second whitelist.  Later slices widen these
constants together with their positive tests, never ahead of the code that
settles them.
"""

from __future__ import annotations

from typing import Any

from .errors import AbilityRuleError
from .resolver import PASSIVE_STATIC_MODIFIER_FIELDS

#: Triggers wired into settlement in this slice (S0 + S1 + S2).
ENABLED_TRIGGERS = frozenset({
    "passive", "on_hit", "on_damaged", "on_reduced_to_0", "on_death",
    "on_turn_start",
})

#: ``modifier`` fields a passive rule may carry: static facts plus the two S1
#: roll/threat modifiers.
PASSIVE_MODIFIER_FIELDS = PASSIVE_STATIC_MODIFIER_FIELDS | frozenset({
    "roll", "opportunity_attacks",
})

#: Payloads/dimensions allowed on the two S1 triggered rules.
_TRIGGERED_EFFECT_FIELDS: dict[str, frozenset[str] | None] = {
    "damage": frozenset({"dice", "type", "half_on_success"}),
    "heal": frozenset({"dice"}),
    "temp_hp": frozenset({"dice", "flat"}),
    "condition": frozenset({"code", "escape_dc", "escape_checks"}),
    # ``remove_condition`` is a list of condition codes, not an object.
    "remove_condition": None,
    "push": frozenset({"feet", "size_at_most"}),
    "gate": frozenset({"save", "size_at_most", "creature_types"}),
    "lifetime": frozenset({"duration", "rounds", "ends_on"}),
}

#: ``on_turn_start`` only carries the self-sustain payload subset (S2).
_TURN_START_EFFECT_FIELDS: dict[str, frozenset[str] | None] = {
    "heal": frozenset({"dice"}),
    "temp_hp": frozenset({"dice", "flat"}),
    "condition": frozenset({"code", "escape_dc", "escape_checks"}),
    "remove_condition": None,
}

#: ``(trigger, effect item key) -> allowed sub-fields`` in this slice.
#: ``None`` is the list form (``remove_condition``).
ENABLED_EFFECT_FIELDS: dict[tuple[str, str], frozenset[str] | None] = {
    ("passive", "modifier"): PASSIVE_MODIFIER_FIELDS,
    **{
        ("on_hit", key): fields
        for key, fields in _TRIGGERED_EFFECT_FIELDS.items()
    },
    **{
        ("on_damaged", key): fields
        for key, fields in _TRIGGERED_EFFECT_FIELDS.items()
    },
    **{
        ("on_death", key): fields
        for key, fields in _TRIGGERED_EFFECT_FIELDS.items()
    },
    **{
        ("on_turn_start", key): fields
        for key, fields in _TURN_START_EFFECT_FIELDS.items()
    },
    ("on_reduced_to_0", "revive"): frozenset(),
    ("on_reduced_to_0", "gate"): frozenset({"save"}),
}

#: ``trigger -> allowed when keys`` in this slice.
ENABLED_WHEN_FIELDS: dict[str, frozenset[str]] = {
    "passive": frozenset({"roll", "requires", "against", "attack_kind"}),
    "on_hit": frozenset({"attack_kind"}),
    "on_damaged": frozenset({"damage_type_in", "melee_only", "source_within_ft"}),
    "on_reduced_to_0": frozenset({"damage_type_not", "not_from_critical"}),
    "on_death": frozenset(),
    "on_turn_start": frozenset(),
}


def validate_rule_enabled(rule: dict[str, Any], label: str) -> None:
    """Reject any trigger/when/effect this slice has not wired (fail closed)."""

    trigger = str(rule.get("trigger") or "")
    if trigger not in ENABLED_TRIGGERS:
        raise AbilityRuleError(
            f"{label}.trigger is not enabled in this slice: {trigger}"
        )
    when = rule.get("when")
    if when is not None:
        allowed_when = ENABLED_WHEN_FIELDS.get(trigger, frozenset())
        if not allowed_when:
            raise AbilityRuleError(
                f"{label}.when is not enabled for trigger {trigger}"
            )
        extra_when = sorted(set(when) - allowed_when)
        if extra_when:
            raise AbilityRuleError(
                f"{label}.when has field not enabled: {extra_when[0]}"
            )
    effects = rule.get("effects")
    if not isinstance(effects, list):
        return
    conditional = trigger == "passive" and when is not None
    for index, item in enumerate(effects):
        if not isinstance(item, dict):
            continue
        item_label = f"{label}.effects[{index}]"
        for key, value in item.items():
            if (trigger, key) not in ENABLED_EFFECT_FIELDS:
                raise AbilityRuleError(
                    f"{item_label}.{key} is not enabled for trigger {trigger}"
                )
            allowed = ENABLED_EFFECT_FIELDS[(trigger, key)]
            if allowed is None:
                if (
                    not isinstance(value, list) or not value
                    or any(not isinstance(entry, str) or not entry for entry in value)
                ):
                    raise AbilityRuleError(
                        f"{item_label}.{key} must be a non-empty list of strings"
                    )
                continue
            if not isinstance(value, dict):
                raise AbilityRuleError(f"{item_label}.{key} must be an object")
            extra = sorted(set(value) - allowed)
            if extra:
                raise AbilityRuleError(
                    f"{item_label}.{key} has field not enabled: {extra[0]}"
                )
        if trigger == "passive":
            _validate_passive_item(item, item_label, conditional=conditional)
        elif trigger != "on_reduced_to_0":
            _validate_triggered_item(item, item_label)
    if trigger == "on_reduced_to_0":
        _validate_reduced_to_0_rule(rule, label)


def _validate_passive_item(
    item: dict[str, Any], label: str, *, conditional: bool,
) -> None:
    """Cross-field closure for ``passive`` modifiers (S1)."""

    modifier = item.get("modifier")
    if not isinstance(modifier, dict):
        return
    if conditional:
        # A conditional passive rule is a roll modifier only: static facts on
        # it would be silently ignored by ``passive_facts``.
        extra = sorted(set(modifier) - {"roll"})
        if extra:
            raise AbilityRuleError(
                f"{label}.modifier.{extra[0]} is not allowed with when"
            )
        if not isinstance(modifier.get("roll"), dict):
            raise AbilityRuleError(f"{label}.modifier.roll is required with when")
        return
    if "roll" in modifier:
        raise AbilityRuleError(f"{label}.modifier.roll requires when.roll")
    opportunity = modifier.get("opportunity_attacks")
    if opportunity is not None and opportunity != "none":
        raise AbilityRuleError(
            f"{label}.modifier.opportunity_attacks must be 'none'"
        )


def _validate_triggered_item(item: dict[str, Any], label: str) -> None:
    """Cross-field closure for ``on_hit`` / ``on_damaged`` effect items (S1)."""

    gate = item.get("gate")
    if isinstance(gate, dict):
        if "save" in gate:
            save = gate.get("save")
            if not isinstance(save, dict):
                raise AbilityRuleError(f"{label}.gate.save must be an object")
            dc = save.get("dc")
            if isinstance(dc, bool) or not isinstance(dc, int):
                raise AbilityRuleError(
                    f"{label}.gate.save.dc must be an integer"
                )
            if not 1 <= dc <= 30:
                raise AbilityRuleError(
                    f"{label}.gate.save.dc must be an integer in 1..30"
                )
        if "size_at_most" in gate and not isinstance(gate.get("size_at_most"), str):
            raise AbilityRuleError(f"{label}.gate.size_at_most must be a string")
        if "creature_types" in gate:
            _string_list(gate.get("creature_types"), f"{label}.gate.creature_types")
    condition = item.get("condition")
    if isinstance(condition, dict) and "escape_dc" in condition:
        dc = condition.get("escape_dc")
        if dc == "spell":
            raise AbilityRuleError(
                f"{label}.condition.escape_dc 'spell' is not available to "
                "ability rules"
            )
        if isinstance(dc, bool) or not isinstance(dc, int) or not 1 <= dc <= 30:
            raise AbilityRuleError(
                f"{label}.condition.escape_dc must be an integer in 1..30"
            )
    push = item.get("push")
    if isinstance(push, dict) and "size_at_most" in push and not isinstance(
        push.get("size_at_most"), str,
    ):
        raise AbilityRuleError(f"{label}.push.size_at_most must be a string")
    temp_hp = item.get("temp_hp")
    if isinstance(temp_hp, dict) and "flat" in temp_hp:
        flat = temp_hp.get("flat")
        if isinstance(flat, bool) or not isinstance(flat, int) or flat < 0:
            raise AbilityRuleError(
                f"{label}.temp_hp.flat must be a non-negative integer"
            )


def _string_list(value: Any, label: str) -> None:
    if not isinstance(value, list) or not value:
        raise AbilityRuleError(f"{label} must be a non-empty list of strings")
    if any(not isinstance(entry, str) or not entry for entry in value):
        raise AbilityRuleError(f"{label} must be a non-empty list of strings")


def _validate_reduced_to_0_rule(rule: dict[str, Any], label: str) -> None:
    """Cross-field closure for ``on_reduced_to_0`` (S2).

    One item only, carrying ``revive: {}`` and optionally ``gate.save`` whose
    DC is an integer or the closed dynamic object ``{base, plus_damage_taken}``.
    """

    effects = rule.get("effects")
    if not isinstance(effects, list) or len(effects) != 1:
        raise AbilityRuleError(
            f"{label}.effects must list exactly 1 entry for on_reduced_to_0"
        )
    item = effects[0]
    if not isinstance(item, dict):
        raise AbilityRuleError(f"{label}.effects[0] must be an object")
    revive = item.get("revive")
    if not isinstance(revive, dict):
        raise AbilityRuleError(f"{label}.effects[0].revive is required")
    if revive:
        raise AbilityRuleError(
            f"{label}.effects[0].revive must be an empty object"
        )
    gate = item.get("gate")
    if gate is None:
        return
    if not isinstance(gate, dict) or set(gate) != {"save"}:
        raise AbilityRuleError(f"{label}.effects[0].gate only allows save")
    save = gate.get("save")
    if not isinstance(save, dict):
        raise AbilityRuleError(f"{label}.effects[0].gate.save must be an object")
    if not str(save.get("ability") or ""):
        raise AbilityRuleError(
            f"{label}.effects[0].gate.save.ability is required"
        )
    if "dc" not in save:
        raise AbilityRuleError(f"{label}.effects[0].gate.save.dc is required")
    dc = save.get("dc")
    if isinstance(dc, int) and not isinstance(dc, bool):
        if not 1 <= dc <= 30:
            raise AbilityRuleError(
                f"{label}.effects[0].gate.save.dc must be an integer in 1..30"
            )
        return
    if isinstance(dc, dict):
        base = dc.get("base")
        if (
            set(dc) != {"base", "plus_damage_taken"}
            or isinstance(base, bool) or not isinstance(base, int)
            or not 0 <= base <= 30
            or dc.get("plus_damage_taken") is not True
        ):
            raise AbilityRuleError(
                f"{label}.effects[0].gate.save.dc dynamic object is invalid"
            )
        return
    raise AbilityRuleError(f"{label}.effects[0].gate.save.dc is invalid")

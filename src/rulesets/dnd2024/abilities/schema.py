"""Closed row schema for monster ``ability_rules`` (MONSTER-ABILITIES S0).

Effect-item validation, stat-block text validation and the damage-type
vocabulary are injected by the caller: this module only owns the row shape
(closed triggers, ``when`` fields, targets, uses) and forward-compatible error
locations such as ``ability_rules[1].effects[0].modifier``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from .defaults import MIGRATED_TRAIT_IDS
from .effects import validate_rule_enabled
from .errors import AbilityRuleError

RULE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
MAX_RULES = 20
MAX_EFFECTS = 8

TRIGGER_KEYS = frozenset({
    "passive", "on_hit", "on_damaged", "on_reduced_to_0", "on_death",
    "on_turn_start",
})

RULE_KEYS = frozenset({
    "id", "trait_id", "name", "text", "trigger", "when", "targets", "effects",
    "uses",
})

#: Closed ``when`` keys per trigger (v1 contract).
WHEN_FIELDS: dict[str, frozenset[str]] = {
    "passive": frozenset({"roll", "requires", "against", "attack_kind"}),
    "on_hit": frozenset({"attack_kind"}),
    "on_damaged": frozenset({"damage_type_in", "melee_only", "source_within_ft"}),
    "on_reduced_to_0": frozenset({"damage_type_not", "not_from_critical"}),
    "on_death": frozenset(),
    "on_turn_start": frozenset(),
}

#: Closed string targets per trigger.  ``passive`` forbids ``targets`` entirely.
TARGETS_ALLOWED: dict[str, frozenset[str]] = {
    "passive": frozenset(),
    "on_hit": frozenset({"target", "self"}),
    "on_damaged": frozenset({"source", "self"}),
    "on_reduced_to_0": frozenset({"self"}),
    "on_death": frozenset({"self"}),
    "on_turn_start": frozenset({"self"}),
}

#: Only ``on_death`` accepts the ``{"within_ft": N}`` object form.
WITHIN_FT_TRIGGERS = frozenset({"on_death"})
WITHIN_FT_MIN = 5
WITHIN_FT_MAX = 30

USES_KEYS = frozenset({"per_turn", "recharge"})

ATTACK_KINDS = frozenset({"melee", "ranged", "any"})
#: ``bloodied``（S0-MM13）：攻击者/豁免者当前 1 <= hp <= max_hp // 2。与攻击的
#: ``ally_within_5ft`` 共用一套 ``requires`` 闭集，两种 roll 都可用。
PASSIVE_ATTACK_REQUIRES = frozenset({"ally_within_5ft", "bloodied"})
PASSIVE_SAVE_REQUIRES = frozenset({"bloodied"})
PASSIVE_SAVE_AGAINST = frozenset({"spell"})

DamageTypes = frozenset[str]


def validate_ability_rules(
    record: Any,
    *,
    validate_effect: Callable[[Any, str], None],
    validate_text: Callable[[Any, str], None],
    damage_types: DamageTypes,
    label: str,
) -> None:
    """Validate one stat block's ``ability_rules`` container.

    ``record`` is the whole stat-block mapping (``traits[]`` is consulted for
    migrated ``trait_id`` rows).  Callers inject the authoritative effect and
    text validators so this package never imports ``combat`` / ``content``.
    """

    raw = record.get("ability_rules") if isinstance(record, dict) else None
    if raw is None:
        return
    if not isinstance(raw, list) or len(raw) > MAX_RULES:
        raise AbilityRuleError(
            f"{label} ability_rules must list 0 to {MAX_RULES} entries"
        )
    trait_ids = _declared_trait_ids(record)
    seen_ids: set[str] = set()
    for index, row in enumerate(raw):
        row_label = f"{label} ability_rules[{index}]"
        if not isinstance(row, dict):
            raise AbilityRuleError(f"{row_label} must be an object")
        unknown = sorted(set(row) - RULE_KEYS)
        if unknown:
            raise AbilityRuleError(
                f"{row_label} has unknown field(s): {unknown[0]}"
            )
        rule_id = row.get("id")
        if not isinstance(rule_id, str) or RULE_ID_RE.fullmatch(rule_id) is None:
            raise AbilityRuleError(f"{row_label}.id is invalid")
        if rule_id in seen_ids:
            raise AbilityRuleError(f"{row_label}.id is duplicated: {rule_id}")
        seen_ids.add(rule_id)
        _validate_trait_id(row, row_label, trait_ids, validate_text)
        trigger = row.get("trigger")
        if not isinstance(trigger, str) or trigger not in TRIGGER_KEYS:
            raise AbilityRuleError(f"{row_label}.trigger is not supported")
        if "when" in row:
            _validate_when(trigger, row["when"], row_label, damage_types)
        if "targets" in row:
            _validate_targets(trigger, row["targets"], row_label)
        if "uses" in row:
            _validate_uses(row["uses"], row_label)
            if trigger == "passive":
                raise AbilityRuleError(
                    f"{row_label}.uses is not allowed on passive rules"
                )
        effects = row.get("effects")
        if not isinstance(effects, list) or not 1 <= len(effects) <= MAX_EFFECTS:
            raise AbilityRuleError(
                f"{row_label}.effects must list 1 to {MAX_EFFECTS} entries"
            )
        for effect_index, item in enumerate(effects):
            validate_effect(item, f"{row_label}.effects[{effect_index}]")
        validate_rule_enabled(row, row_label)


def _declared_trait_ids(record: dict[str, Any]) -> set[str]:
    traits = record.get("traits")
    if not isinstance(traits, list):
        return set()
    return {
        str(row.get("id") or "")
        for row in traits
        if isinstance(row, dict) and row.get("id")
    }


def _validate_trait_id(
    row: dict[str, Any],
    label: str,
    trait_ids: set[str],
    validate_text: Callable[[Any, str], None],
) -> None:
    if "trait_id" not in row:
        for field in ("name", "text"):
            if field not in row:
                raise AbilityRuleError(f"{label}.{field} is required")
            validate_text(row[field], f"{label}.{field}")
        return
    trait_id = row.get("trait_id")
    if not isinstance(trait_id, str) or trait_id not in MIGRATED_TRAIT_IDS:
        raise AbilityRuleError(f"{label}.trait_id is not migratable: {trait_id!r}")
    if trait_id not in trait_ids:
        raise AbilityRuleError(
            f"{label}.trait_id must be declared in traits[]: {trait_id}"
        )
    for field in ("name", "text"):
        if field in row:
            raise AbilityRuleError(
                f"{label}.{field} must not accompany trait_id"
            )


def _validate_when(
    trigger: str, when: Any, label: str, damage_types: DamageTypes,
) -> None:
    if not isinstance(when, dict) or not when:
        raise AbilityRuleError(f"{label}.when must be a non-empty object")
    allowed = WHEN_FIELDS.get(trigger, frozenset())
    if not allowed:
        raise AbilityRuleError(f"{label}.when is not allowed for trigger {trigger}")
    unknown = sorted(set(when) - allowed)
    if unknown:
        raise AbilityRuleError(f"{label}.when has unknown field(s): {unknown[0]}")
    if trigger == "passive":
        _validate_passive_when(when, label)
    elif trigger == "on_hit":
        if "attack_kind" in when and when["attack_kind"] not in ATTACK_KINDS:
            raise AbilityRuleError(f"{label}.when.attack_kind is invalid")
    elif trigger == "on_damaged":
        if "damage_type_in" in when:
            _validate_type_list(
                when["damage_type_in"], damage_types,
                f"{label}.when.damage_type_in",
            )
        if "melee_only" in when and not isinstance(when["melee_only"], bool):
            raise AbilityRuleError(f"{label}.when.melee_only must be a boolean")
        if "source_within_ft" in when:
            value = when["source_within_ft"]
            if isinstance(value, bool) or not isinstance(value, int) or not 5 <= value <= 120:
                raise AbilityRuleError(
                    f"{label}.when.source_within_ft must be an integer in 5..120"
                )
    elif trigger == "on_reduced_to_0":
        if "damage_type_not" in when:
            _validate_type_list(
                when["damage_type_not"], damage_types,
                f"{label}.when.damage_type_not",
            )
        if "not_from_critical" in when and not isinstance(when["not_from_critical"], bool):
            raise AbilityRuleError(
                f"{label}.when.not_from_critical must be a boolean"
            )


def _validate_passive_when(when: dict[str, Any], label: str) -> None:
    roll = when.get("roll")
    if roll == "attack":
        if set(when) - {"roll", "requires", "attack_kind"} or "requires" not in when:
            raise AbilityRuleError(
                f"{label}.when attack roll requires roll, requires and optional attack_kind"
            )
        if "attack_kind" in when:
            kind = when["attack_kind"]
            if not isinstance(kind, str) or kind not in ATTACK_KINDS:
                raise AbilityRuleError(f"{label}.when.attack_kind is invalid")
        _validate_passive_requires(when.get("requires"), label, PASSIVE_ATTACK_REQUIRES)
    elif roll == "save":
        if set(when) - {"roll", "against", "requires"}:
            raise AbilityRuleError(
                f"{label}.when save roll has unknown field(s)"
            )
        if "against" not in when and "requires" not in when:
            raise AbilityRuleError(
                f"{label}.when save roll requires against or requires"
            )
        if "against" in when:
            against = when["against"]
            if not isinstance(against, str) or against not in PASSIVE_SAVE_AGAINST:
                raise AbilityRuleError(f"{label}.when.against is invalid")
        if "requires" in when:
            _validate_passive_requires(when.get("requires"), label, PASSIVE_SAVE_REQUIRES)
    else:
        raise AbilityRuleError(f"{label}.when.roll is invalid")


def _validate_passive_requires(requires: Any, label: str, allowed: frozenset[str]) -> None:
    if not isinstance(requires, list) or not requires:
        raise AbilityRuleError(f"{label}.when.requires must be a non-empty list")
    if any(not isinstance(item, str) for item in requires):
        raise AbilityRuleError(f"{label}.when.requires is invalid")
    if len(requires) != len(set(requires)):
        raise AbilityRuleError(f"{label}.when.requires repeats an entry")
    extra = [item for item in requires if item not in allowed]
    if extra:
        raise AbilityRuleError(
            f"{label}.when.requires has unknown condition: {extra[0]}"
        )


def _validate_type_list(
    value: Any, damage_types: DamageTypes, label: str,
) -> None:
    if not isinstance(value, list) or not 1 <= len(value) <= 10:
        raise AbilityRuleError(f"{label} must list 1 to 10 damage types")
    seen: set[str] = set()
    for entry in value:
        if not isinstance(entry, str) or entry not in damage_types:
            raise AbilityRuleError(f"{label} has an unknown damage type")
        if entry in seen:
            raise AbilityRuleError(f"{label} repeats {entry}")
        seen.add(entry)


def _validate_targets(trigger: str, targets: Any, label: str) -> None:
    if trigger == "passive":
        raise AbilityRuleError(f"{label}.targets is not allowed on passive rules")
    if isinstance(targets, str):
        if targets not in TARGETS_ALLOWED.get(trigger, frozenset()):
            raise AbilityRuleError(f"{label}.targets is invalid for {trigger}")
        return
    if isinstance(targets, dict) and trigger in WITHIN_FT_TRIGGERS:
        if set(targets) != {"within_ft"}:
            raise AbilityRuleError(
                f"{label}.targets has unknown field(s) for {trigger}"
            )
        feet = targets.get("within_ft")
        if isinstance(feet, bool) or not isinstance(feet, int) or not WITHIN_FT_MIN <= feet <= WITHIN_FT_MAX:
            raise AbilityRuleError(
                f"{label}.targets.within_ft must be an integer in "
                f"{WITHIN_FT_MIN}..{WITHIN_FT_MAX}"
            )
        return
    raise AbilityRuleError(f"{label}.targets is invalid for {trigger}")


def _validate_uses(uses: Any, label: str) -> None:
    if not isinstance(uses, dict) or len(uses) != 1:
        raise AbilityRuleError(
            f"{label}.uses must be exactly one of per_turn or recharge"
        )
    key = next(iter(uses))
    if key not in USES_KEYS:
        raise AbilityRuleError(f"{label}.uses has unknown field: {key}")
    value = uses[key]
    if key == "per_turn":
        if value is not True:
            raise AbilityRuleError(f"{label}.uses.per_turn must be true")
        return
    if not isinstance(value, dict) or set(value) != {"from", "to"}:
        raise AbilityRuleError(
            f"{label}.uses.recharge must contain exactly from and to"
        )
    low, high = value.get("from"), value.get("to")
    for name, number in (("from", low), ("to", high)):
        if isinstance(number, bool) or not isinstance(number, int) or not 2 <= number <= 6:
            raise AbilityRuleError(
                f"{label}.uses.recharge.{name} must be an integer in 2..6"
            )
    if isinstance(low, int) and isinstance(high, int) and low > high:
        raise AbilityRuleError(
            f"{label}.uses.recharge.from must not exceed recharge.to"
        )

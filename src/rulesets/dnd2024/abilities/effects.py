"""Enabled trigger/effect table for monster ``ability_rules`` (S0 slice).

This is the single table allowed to narrow ``combat.effect_items`` per trigger
(D12); no other module may carry a second whitelist.  Later slices widen these
constants together with their positive tests, never ahead of the code that
settles them.
"""

from __future__ import annotations

from typing import Any

from .errors import AbilityRuleError
from .resolver import PASSIVE_STATIC_MODIFIER_FIELDS

#: Triggers wired into settlement in this slice.
ENABLED_TRIGGERS = frozenset({"passive"})

#: ``(trigger, effect item key) -> allowed sub-fields`` in this slice.
#: S0 enables only unconditional static ``modifier`` facts.
ENABLED_EFFECT_FIELDS: dict[tuple[str, str], frozenset[str]] = {
    ("passive", "modifier"): PASSIVE_STATIC_MODIFIER_FIELDS,
}

#: ``trigger -> allowed when keys`` in this slice.  An empty set means the
#: trigger does not accept ``when`` yet (S1 wires passive roll / opportunity
#: attacks and adds the key here).
ENABLED_WHEN_FIELDS: dict[str, frozenset[str]] = {
    "passive": frozenset(),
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
    for index, item in enumerate(effects):
        if not isinstance(item, dict):
            continue
        item_label = f"{label}.effects[{index}]"
        for key, value in item.items():
            allowed = ENABLED_EFFECT_FIELDS.get((trigger, key))
            if allowed is None:
                raise AbilityRuleError(
                    f"{item_label}.{key} is not enabled for trigger {trigger}"
                )
            if not isinstance(value, dict):
                raise AbilityRuleError(f"{item_label}.{key} must be an object")
            extra = sorted(set(value) - allowed)
            if extra:
                raise AbilityRuleError(
                    f"{item_label}.{key} has field not enabled: {extra[0]}"
                )

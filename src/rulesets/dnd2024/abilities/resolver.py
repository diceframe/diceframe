"""Read-only resolution of declared monster ``ability_rules``.

Nothing here mutates a stat block, caches derived facts, or touches combat
state: every call recomputes from the authoritative record so form changes and
new rules are always visible to the next reader.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

#: Optional presentation hook: returns localized ``name`` / ``text`` for one
#: rule row.  A missing or malformed answer falls back to the content text.
RuleLocalizer = Callable[[dict[str, Any]], Mapping[str, Any] | None]

#: Static ``modifier`` fields that produce unconditional passive facts in S0.
#: Kept here so both the enabled table (``effects``) and the projection read
#: one set of names instead of two drifting lists.
PASSIVE_STATIC_MODIFIER_FIELDS = frozenset({
    "resistance", "resistance_except", "immune_conditions",
    "speed", "sense", "armor_class",
})


def effective_rules(record: Any) -> list[dict[str, Any]]:
    """The normalised rule rows carried by one stat block, in declaration order."""

    if not isinstance(record, dict):
        return []
    raw = record.get("ability_rules")
    if not isinstance(raw, list):
        return []
    return [rule for rule in raw if isinstance(rule, dict)]


def trigger_rules(record: Any, trigger: str) -> list[dict[str, Any]]:
    """Effective rules declared for one trigger, in declaration order."""

    return [rule for rule in effective_rules(record) if rule.get("trigger") == trigger]


def has_declared_trait_rule(record: Any, trait_id: str) -> bool:
    """Whether an explicit rule row carries this migrated ``trait_id``.

    Consumers of the three legacy hardcoded traits use this to yield: an
    explicit row replaces the old branch instead of stacking with it.
    """

    return any(rule.get("trait_id") == trait_id for rule in effective_rules(record))


def rule_source_code(rule: dict[str, Any]) -> str:
    """Event/source code for one rule (``trait_id`` or ``trait:<rule_id>``)."""

    trait_id = rule.get("trait_id")
    if isinstance(trait_id, str) and trait_id:
        return trait_id
    return f"trait:{str(rule.get('id') or '')}"


def rule_display_rows(
    record: Any, *, localize: RuleLocalizer | None = None,
) -> list[dict[str, str]]:
    """Display rows for custom traits: rules without a closed-set ``trait_id``.

    Closed-set rows already have a printed ``traits[]`` entry and are not
    repeated here; order is declaration order.  Content ``name`` / ``text``
    are the safe fallback; a caller with a locale layer may pass ``localize``
    and only non-empty string overrides are accepted.  (No locale overlay is
    shipped for monster ability rule rows yet, so today the content text is
    the displayed one.)
    """

    rows: list[dict[str, str]] = []
    for rule in effective_rules(record):
        if rule.get("trait_id"):
            continue
        row = {
            "id": str(rule.get("id") or ""),
            "name": str(rule.get("name") or ""),
            "text": str(rule.get("text") or ""),
        }
        if localize is not None:
            localized = localize(rule)
            if isinstance(localized, Mapping):
                for field in ("name", "text"):
                    value = localized.get(field)
                    if isinstance(value, str) and value.strip():
                        row[field] = value
        rows.append(row)
    return rows


def passive_facts(record: Any) -> dict[str, Any]:
    """Unconditional static facts granted by passive rules.

    Only rules without ``when`` contribute static facts: a conditional passive
    rule (a roll modifier) is evaluated at its consumer, not folded in here.
    """

    resist: list[str] = []
    resist_except: list[str] = []
    immunities: list[str] = []
    speeds: dict[str, int] = {}
    senses: dict[str, int] = {}
    armor_class = 0
    opportunity_attacks: str | None = None
    for rule in effective_rules(record):
        if rule.get("trigger") != "passive" or rule.get("when") is not None:
            continue
        for item in rule.get("effects") or ():
            if not isinstance(item, dict):
                continue
            modifier = item.get("modifier")
            if not isinstance(modifier, dict):
                continue
            if modifier.get("opportunity_attacks") == "none":
                opportunity_attacks = "none"
            _extend_unique(resist, modifier.get("resistance"))
            _extend_unique(resist_except, modifier.get("resistance_except"))
            _extend_unique(immunities, modifier.get("immune_conditions"))
            _merge_feet(speeds, modifier.get("speed"))
            _merge_feet(senses, modifier.get("sense"))
            bonus = modifier.get("armor_class")
            if isinstance(bonus, int) and not isinstance(bonus, bool):
                armor_class += bonus
    return {
        "resist_damage_types": resist,
        "resist_all_except": resist_except,
        "condition_immunities": immunities,
        "speeds": speeds,
        "senses": senses,
        "armor_class_bonus": armor_class,
        "opportunity_attacks": opportunity_attacks,
    }


def _extend_unique(target: list[str], value: Any) -> None:
    if not isinstance(value, list):
        return
    for entry in value:
        if isinstance(entry, str) and entry and entry not in target:
            target.append(entry)


def _merge_feet(target: dict[str, int], value: Any) -> None:
    if not isinstance(value, dict):
        return
    for key, feet in value.items():
        if not isinstance(key, str) or not key:
            continue
        if isinstance(feet, bool) or not isinstance(feet, int):
            continue
        target[key] = max(target.get(key, 0), feet)

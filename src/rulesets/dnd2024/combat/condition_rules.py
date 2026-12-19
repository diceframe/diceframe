"""S0-MV S1: condition declarations that do not depend on the whole catalog.

The catalog validates every condition entry; the two cross-checks at the end of
that validation (suppression/immunity targets and the self-release grammar) and
the speed vocabulary (S0-MV S1) live here so neither grows ``catalog.py`` past
the size ratchet.  Everything raises ``CombatCatalogError`` -- the same class
the catalog raises for the shape checks it still owns.
"""

from __future__ import annotations

from typing import Any

from .catalog_errors import CombatCatalogError

#: The six ability ids, here so ``validate_condition_release`` can check escape
#: abilities without importing the catalog back (the catalog imports this module).
SAVE_ABILITIES = frozenset({"str", "dex", "con", "int", "wis", "cha"})

#: Speed types a carried condition may grant.  Only the two the movement layer
#: actually prices: flight spares the mud (``terrain.movement_mode_of``) and a
#: swim speed spares the deep water (``terrain.swim_speed_of``).  Climb and
#: burrow join when some price reads them -- a grant nothing consumes is a
#: declaration the table silently ignores.
SPEED_GRANT_MODES = frozenset({"fly", "swim"})


def validate_condition_speed(entry: dict[str, Any], condition_id: str) -> None:
    """Validate the S1 speed and armour-class declarations on one entry.

    ``speed_grants`` states the speed types this condition gives its holder:
    either a fixed number of feet or ``equal_to: "speed"`` (the spell-setting
    wording "a Swim Speed equal to its Speed").  One row per mode: two rows for
    the same mode would need a stacking rule nobody has, so a duplicate is
    refused instead of letting catalog order pick a winner.

    ``armor_class_bonus`` is the flat bonus a carried state adds to AC
    (Shield of Faith's +2).  The AC path reads the stamped instance, so this is
    the declaration that gets stamped -- the reader never looks up a condition
    name.  The bound matches the ``reaction_defense`` payload (1..10).
    """

    grants = entry.get("speed_grants")
    if grants is not None:
        if not isinstance(grants, list) or not grants:
            raise CombatCatalogError(
                f"combat condition speed_grants must be a non-empty array: {condition_id}"
            )
        seen: set[str] = set()
        for row in grants:
            if not isinstance(row, dict) or set(row) - {"mode", "feet", "equal_to"}:
                raise CombatCatalogError(
                    f"combat condition speed_grant has unknown fields: {condition_id}"
                )
            mode = str(row.get("mode") or "")
            if mode not in SPEED_GRANT_MODES:
                raise CombatCatalogError(
                    f"combat condition speed_grant mode is invalid: {condition_id}"
                )
            if mode in seen:
                raise CombatCatalogError(
                    f"combat condition speed_grant mode is duplicated: {condition_id}"
                )
            seen.add(mode)
            # Exactly one of the two spellings: both ("60 feet, equal to Speed")
            # is two answers to one question, neither is no answer at all.
            if ("feet" in row) == ("equal_to" in row):
                raise CombatCatalogError(
                    "combat condition speed_grant needs exactly one of feet or "
                    f"equal_to: {condition_id}"
                )
            if "feet" in row:
                feet = row["feet"]
                if (
                    isinstance(feet, bool) or not isinstance(feet, int)
                    or not 1 <= feet <= 600
                ):
                    raise CombatCatalogError(
                        f"combat condition speed_grant feet is invalid: {condition_id}"
                    )
            elif str(row.get("equal_to") or "") != "speed":
                raise CombatCatalogError(
                    f"combat condition speed_grant equal_to is invalid: {condition_id}"
                )
    bonus = entry.get("armor_class_bonus")
    if bonus is not None and (
        isinstance(bonus, bool) or not isinstance(bonus, int) or not 1 <= bonus <= 10
    ):
        raise CombatCatalogError(
            f"combat condition armor class bonus is invalid: {condition_id}"
        )


def validate_suppression_targets(conditions: dict[str, Any]) -> None:
    """S0-SP9: a suppression or immunity must name a state that exists.

    ``suppresses_conditions: ["invizible"]`` loads, is stored, and then
    matches nothing -- the caster spends a slot on a sentence that does
    nothing, and the single entry looks perfectly fine on its own. Only
    the merged registry can tell a typo from a code, so the check lives
    here next to the tick/save cross-check and not in the per-entry
    validator. ``immune_conditions`` has the same failure shape: the
    condition it names would never be blocked.
    """

    for condition_id, entry in conditions.items():
        if not isinstance(entry, dict):
            continue
        for field, verb in (
            ("suppresses_conditions", "suppresses"),
            ("immune_conditions", "grants immunity to"),
        ):
            for code in entry.get(field) or ():
                if code not in conditions:
                    raise CombatCatalogError(
                        f"combat condition {verb} an unknown condition: "
                        f"{condition_id} -> {code}"
                    )


def validate_condition_release(entry: dict[str, Any], condition_id: str) -> None:
    """S0-MM3e: how a condition can be ended from inside it.

    ``escape`` names the checks that may remove it and what they cost;
    ``stand_up`` names the movement price of ending it yourself.  The DC is
    *not* here: two creatures can grab with different DCs, so the number
    lives on the applied instance and this block only says what shape the
    attempt has.
    """

    escape = entry.get("escape")
    if escape is not None:
        if not isinstance(escape, dict) or set(escape) - {"cost", "checks"}:
            raise CombatCatalogError(
                f"combat condition escape is invalid: {condition_id}"
            )
        if escape.get("cost") not in {"action", "bonus_action"}:
            raise CombatCatalogError(
                f"combat condition escape cost is invalid: {condition_id}"
            )
        checks = escape.get("checks")
        if not isinstance(checks, list) or not 1 <= len(checks) <= 4:
            raise CombatCatalogError(
                f"combat condition escape checks are invalid: {condition_id}"
            )
        seen_abilities: set[str] = set()
        for row in checks:
            if not isinstance(row, dict) or set(row) - {"ability", "skill"}:
                raise CombatCatalogError(
                    f"combat condition escape check is invalid: {condition_id}"
                )
            ability = row.get("ability")
            if ability not in SAVE_ABILITIES or ability in seen_abilities:
                raise CombatCatalogError(
                    f"combat condition escape ability is invalid: {condition_id}"
                )
            seen_abilities.add(str(ability))
            skill = row.get("skill")
            if skill is not None and (not isinstance(skill, str) or not skill):
                raise CombatCatalogError(
                    f"combat condition escape skill is invalid: {condition_id}"
                )
    stand_up = entry.get("stand_up")
    if stand_up is not None:
        if not isinstance(stand_up, dict) or set(stand_up) - {"cost", "fraction"}:
            raise CombatCatalogError(
                f"combat condition stand up is invalid: {condition_id}"
            )
        if stand_up.get("cost") != "movement":
            raise CombatCatalogError(
                f"combat condition stand up cost is invalid: {condition_id}"
            )
        fraction = stand_up.get("fraction")
        if (
            isinstance(fraction, bool) or not isinstance(fraction, int)
            or not 1 <= fraction <= 4
        ):
            raise CombatCatalogError(
                f"combat condition stand up fraction is invalid: {condition_id}"
            )

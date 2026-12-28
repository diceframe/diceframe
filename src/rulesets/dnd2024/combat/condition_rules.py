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

#: The d20-test surfaces a condition can bend.  ``saving_throw`` is the only
#: one with an Advantage consumer today; the other two still roll Disadvantage
#: from ``check_modes`` and flat bonuses from ``saving_throw_bonus`` only where
#: a reader exists.  ``concentration`` is the Constitution save to maintain
#: Concentration: a separate surface because Cloud of Insects only burdens that
#: one roll, not every save the holder makes.
CHECK_SURFACES = frozenset({
    "ability_check", "skill_check", "saving_throw", "concentration",
})

#: Modes a ``check_modes`` row may state.  Advantage is refused on a surface
#: with no Advantage reader, so a declaration can never look effective while
#: the roll ignores it.
CHECK_MODES = frozenset({"advantage", "disadvantage"})

#: Choices the turn-choice cap can name.  Same three names Abjure Foes' data
#: already uses; nothing new is invented for Slow.
TURN_CHOICE_LIMITS = frozenset({"move", "action", "bonus_action"})

#: Verbs the restricted extra-action pool can pay for.  Only verbs with a
#: combat intent and a consumer are accepted; Haste's printed "Utilize" has
#: no intent in this engine yet and is left out rather than accepted silently.
EXTRA_ACTION_VERBS = frozenset({"attack", "dash", "disengage", "hide"})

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

    ``armor_class_bonus`` is the signed flat modifier a carried state adds to
    AC (Shield of Faith's +2, Slow's -2).  The AC path reads the stamped
    instance, so this is the declaration that gets stamped -- the reader never
    looks up a condition name.  Zero is refused because a zero modifier states
    nothing; the bound stays at +-10 so a typo cannot silently erase AC.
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
        isinstance(bonus, bool) or not isinstance(bonus, int)
        or bonus == 0 or not -10 <= bonus <= 10
    ):
        raise CombatCatalogError(
            f"combat condition armor class bonus is invalid: {condition_id}"
        )
    immune = entry.get("speed_reduction_immune")
    if immune is not None and not isinstance(immune, bool):
        raise CombatCatalogError(
            f"combat condition speed_reduction_immune is invalid: {condition_id}"
        )


def validate_condition_auto_escape(entry: dict[str, Any], condition_id: str) -> None:
    """The movement price a carried state offers to end listed conditions.

    Freedom of Movement: "the target can spend 5 feet of movement to
    automatically escape from nonmagical restraints ... or a creature imposing
    the Grappled condition on it".  The declaration lives on the *granting*
    state and names the conditions it may end.  Whether one application is
    nonmagical is a fact about that application (an instance stamped with
    ``source_spell_ref`` came from a spell), so it is decided at the table, not
    here.
    """

    declared = entry.get("auto_escape")
    if declared is None:
        return
    if (
        not isinstance(declared, dict)
        or set(declared) != {"movement_ft", "conditions"}
    ):
        raise CombatCatalogError(
            f"combat condition auto_escape is invalid: {condition_id}"
        )
    movement = declared.get("movement_ft")
    if (
        isinstance(movement, bool) or not isinstance(movement, int)
        or not 1 <= movement <= 600
    ):
        raise CombatCatalogError(
            f"combat condition auto_escape movement_ft is invalid: {condition_id}"
        )
    codes = declared.get("conditions")
    if (
        not isinstance(codes, list) or not codes
        or any(not isinstance(code, str) or not code for code in codes)
        or len(set(codes)) != len(codes)
    ):
        raise CombatCatalogError(
            f"combat condition auto_escape conditions are invalid: {condition_id}"
        )


def validate_condition_check_modes(entry: dict[str, Any], condition_id: str) -> None:
    """Validate ``check_modes`` rows (the S0-SP2 vocabulary, extended by S2).

    ``advantage`` is accepted only on ``saving_throw``: that is the surface
    with an Advantage reader today.  Writing it on ability or skill checks
    would load and then roll a straight d20, which is the silent-ignore shape
    the original validator was written to refuse.
    """

    check_modes = entry.get("check_modes")
    if check_modes is None:
        return
    if not isinstance(check_modes, list):
        raise CombatCatalogError(
            f"combat condition check_modes must be an array: {condition_id}"
        )
    for row in check_modes:
        if not isinstance(row, dict):
            raise CombatCatalogError(
                f"combat condition check_modes row must be an object: {condition_id}"
            )
        if set(row) - {"surface", "mode", "abilities"}:
            raise CombatCatalogError(
                f"combat condition check_modes row has unknown fields: {condition_id}"
            )
        surface = str(row.get("surface") or "")
        if surface not in CHECK_SURFACES:
            raise CombatCatalogError(
                f"combat condition check_modes surface is invalid: {condition_id}"
            )
        mode = str(row.get("mode") or "")
        if mode not in CHECK_MODES or (mode == "advantage" and surface != "saving_throw"):
            raise CombatCatalogError(
                f"combat condition check_modes mode is invalid: {condition_id}"
            )
        abilities = row.get("abilities")
        if abilities is not None and (
            not isinstance(abilities, list)
            or any(str(a) not in SAVE_ABILITIES for a in abilities)
        ):
            raise CombatCatalogError(
                f"combat condition check_modes abilities are invalid: {condition_id}"
            )


def validate_condition_saving_throw_bonus(
    entry: dict[str, Any], condition_id: str,
) -> None:
    """Signed flat modifiers a carried state adds to saving throws.

    Slow's "-2 penalty to Dexterity saving throws" is a number, not Advantage,
    so it cannot ride ``check_modes``.  Rows are scoped by optional ``abilities``
    exactly like ``check_modes``: absent means every save, present narrows.
    """

    rows = entry.get("saving_throw_bonus")
    if rows is None:
        return
    if not isinstance(rows, list) or not rows:
        raise CombatCatalogError(
            f"combat condition saving_throw_bonus must be a non-empty array: {condition_id}"
        )
    for row in rows:
        if not isinstance(row, dict) or set(row) - {"bonus", "abilities"}:
            raise CombatCatalogError(
                f"combat condition saving_throw_bonus row is invalid: {condition_id}"
            )
        bonus = row.get("bonus")
        if (
            isinstance(bonus, bool) or not isinstance(bonus, int)
            or bonus == 0 or not -20 <= bonus <= 20
        ):
            raise CombatCatalogError(
                f"combat condition saving_throw_bonus bonus is invalid: {condition_id}"
            )
        abilities = row.get("abilities")
        if abilities is not None and (
            not isinstance(abilities, list) or not abilities
            or any(str(a) not in SAVE_ABILITIES for a in abilities)
            or len(set(map(str, abilities))) != len(abilities)
        ):
            raise CombatCatalogError(
                f"combat condition saving_throw_bonus abilities are invalid: {condition_id}"
            )


def validate_condition_turn_choice_limit(
    entry: dict[str, Any], condition_id: str,
) -> None:
    """Declaration form of the turn-choice cap Abjure Foes already used.

    Stored on the applied instance so the validator keeps reading one place;
    the declaration only names which choices compete.
    """

    limit = entry.get("turn_choice_limit")
    if limit is None:
        return
    if (
        not isinstance(limit, list) or not limit
        or any(str(item) not in TURN_CHOICE_LIMITS for item in limit)
        or len(set(map(str, limit))) != len(limit)
    ):
        raise CombatCatalogError(
            f"combat condition turn_choice_limit is invalid: {condition_id}"
        )


def validate_condition_extra_action(entry: dict[str, Any], condition_id: str) -> None:
    """The restricted extra action Haste grants on each of its turns.

    ``verbs`` is the closed list of intents that pool may pay for; ``attacks``
    caps how many attacks an Attack paid with it buys (Haste: one).
    """

    declaration = entry.get("extra_action")
    if declaration is None:
        return
    if not isinstance(declaration, dict) or set(declaration) - {"verbs", "attacks"}:
        raise CombatCatalogError(
            f"combat condition extra_action is invalid: {condition_id}"
        )
    verbs = declaration.get("verbs")
    if (
        not isinstance(verbs, list) or not verbs
        or any(not isinstance(verb, str) or verb not in EXTRA_ACTION_VERBS for verb in verbs)
        or len(set(verbs)) != len(verbs)
    ):
        raise CombatCatalogError(
            f"combat condition extra_action verbs are invalid: {condition_id}"
        )
    attacks = declaration.get("attacks")
    if attacks is not None and (
        isinstance(attacks, bool) or not isinstance(attacks, int)
        or not 1 <= attacks <= 10
    ):
        raise CombatCatalogError(
            f"combat condition extra_action attacks are invalid: {condition_id}"
        )


def validate_condition_attack_limit(entry: dict[str, Any], condition_id: str) -> None:
    """Maximum attacks one Attack action may make while this state holds.

    Slow's "it can make only one attack if it takes the Attack action".  It
    caps the Attack action budget only; Multiattack is a different action.
    """

    limit = entry.get("attack_action_limit")
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10
    ):
        raise CombatCatalogError(
            f"combat condition attack_action_limit is invalid: {condition_id}"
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
        auto_escape = entry.get("auto_escape")
        if isinstance(auto_escape, dict):
            for code in auto_escape.get("conditions") or ():
                if code not in conditions:
                    raise CombatCatalogError(
                        "combat condition auto_escape names an unknown condition: "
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


def validate_condition_attack_modes(entry: dict[str, Any], condition_id: str) -> None:
    """Validate ``attack_modes`` rows, including the D20-Test ``abilities`` scope.

    ``abilities`` narrows a row to attacks made with the listed abilities
    (Weakening Breath's "Strength-based D20 Test").  An absent list means every
    attack, the same convention ``check_modes`` rows use.
    """

    modes = entry.get("attack_modes")
    if not isinstance(modes, list):
        raise CombatCatalogError(
            f"combat condition attack_modes must be an array: {condition_id}"
        )
    for declaration in modes:
        if not isinstance(declaration, dict):
            raise CombatCatalogError(
                f"combat condition attack mode must be an object: {condition_id}"
            )
        if set(declaration) - {
            "side", "mode", "negated_by", "consume_on", "within_ft", "beyond_ft",
            # Grappled 的"对非擒抱者才有劣势"：它在读取时要看条件实例上
            # 的 source_actor_id，所以只能是声明字段，不能由 combat 猜。
            "unless_target_grappler",
            # Weakening Breath 的 "Strength-based D20 Test"：按本次攻击所用
            # 属性收窄（`attack_mode(ability=...)`），缺省仍对全部攻击生效。
            "abilities",
        }:
            raise CombatCatalogError(
                f"combat condition attack mode has unknown fields: {condition_id}"
            )
        for bound in ("within_ft", "beyond_ft"):
            value = declaration.get(bound)
            if value is None:
                continue
            if (
                isinstance(value, bool) or not isinstance(value, int)
                or not 0 <= value <= 600
            ):
                raise CombatCatalogError(
                    f"combat condition attack mode {bound} is invalid: {condition_id}"
                )
        if "within_ft" in declaration and "beyond_ft" in declaration:
            raise CombatCatalogError(
                "combat condition attack mode cannot be both within and beyond"
                f": {condition_id}"
            )
        if (
            declaration.get("side") not in {"actor", "target"}
            or declaration.get("mode") not in {"advantage", "disadvantage"}
        ):
            raise CombatCatalogError(
                f"combat condition attack mode is invalid: {condition_id}"
            )
        negated_by = declaration.get("negated_by")
        if negated_by is not None and (
            not isinstance(negated_by, list)
            or any(not isinstance(code, str) or not code for code in negated_by)
        ):
            raise CombatCatalogError(
                f"combat condition negated_by is invalid: {condition_id}"
            )
        if "consume_on" in declaration and declaration["consume_on"] != "attack_resolved":
            raise CombatCatalogError(
                f"combat condition consume_on is invalid: {condition_id}"
            )
        abilities = declaration.get("abilities")
        if abilities is not None and (
            not isinstance(abilities, list) or not abilities
            or any(not isinstance(a, str) or a not in SAVE_ABILITIES for a in abilities)
            or len(set(abilities)) != len(abilities)
        ):
            raise CombatCatalogError(
                f"combat condition attack mode abilities are invalid: {condition_id}"
            )

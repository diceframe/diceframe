"""Ruleset-authoritative character lifecycle operations.

Professional character mechanics live in ``ruleset_character``.  These
operations deliberately accept only non-mechanical profile data and rebuild
the legacy projection through the selected runtime before persisting once.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
import inspect
from typing import TYPE_CHECKING, Any

from src.engine.modules import ruleset_runtime
from src.engine.persona_profile import PROFILE_FIELDS
from src.webui.character_card_projection import dedupe_cards, stamp_card_activity
from src.engine import module_hooks
from src.webui.character_contracts import MAX_BIO_CHARS
from src.webui.character_sheet_authority import adopt_requires_gm_failure
from src.webui.content_scope import call_with_optional_instance
from src.localization.messages import t
from src.rulesets.contracts import CharacterAdjustmentRefreshRuntime

if TYPE_CHECKING:
    from src.rulesets.registry import RulesetRuntimeRegistry


def normalize_submission_for_context(
    runtime: Any,
    rule: Any,
    character: dict[str, Any],
    locale: str = "",
    *,
    instance: Any = None,
) -> dict[str, Any]:
    """Normalize a submission against its game's context when supported.

    Legacy callers pass ``instance=None`` and make the exact original 3-arg call.
    """

    if instance is None:
        return runtime.normalize_character_submission(rule, character, locale)
    params: Mapping[str, inspect.Parameter]
    try:
        params = dict(inspect.signature(runtime.normalize_character_submission).parameters)
    except (TypeError, ValueError):
        params = {}
    if "instance" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return runtime.normalize_character_submission(rule, character, locale, instance=instance)
    return runtime.normalize_character_submission(rule, character, locale)


@dataclass(frozen=True)
class RulesetCharacterDependencies:
    get_instance: Callable[[tuple[str, ...]], Any | None]
    parse_game_key: Callable[[str], tuple[str, ...]]
    save_instance: Callable[[Any], Awaitable[None]]
    load_rule_by_id: Callable[[str, str], Any | None]
    load_rule_for_game: Callable[[Any], Any | None]
    ruleset_registry: "RulesetRuntimeRegistry"
    read_cards: Callable[[], list[dict[str, Any]]]
    write_cards: Callable[[list[dict[str, Any]]], None]
    validate_portrait: Callable[[Any], dict[str, str] | None]


PROFILE_PATCH_FIELDS = frozenset({"character_name", "portrait", "profile", "roleplay_profile"})
MAX_CHARACTER_NAME_CHARS = 120


def carry_narrative_fields(
    source: dict[str, Any],
    normalized: dict[str, Any],
) -> dict[str, Any]:
    """Carry the webui-owned narrative data a ruleset rebuild cannot own.

    ``normalize_character_submission`` rebuilds the canonical blueprint from
    mechanical choices only, so ``ruleset_character.profile`` and the
    portrait reference come back empty.  Every boundary that turns a card
    into a seat (create, join, seed restart, adopt) must carry them over
    explicitly: dropping them silently resets an authored card to a blank
    sheet, and the create-time library auto-save then writes that blank state
    back over the player's card.

    Only non-mechanical fields move here, and only in the tolerant direction:
    unknown profile keys are never trusted, nothing mechanical is read from
    ``source``, and the same ``MAX_BIO_CHARS`` budget the profile PATCH
    endpoint enforces applies here too (a create/join payload must not smuggle
    an oversized bio past it).  After the carry the canonical profile always
    mirrors the validated source fields — never a stale rebuild leftover.
    """

    if not isinstance(source, dict) or not isinstance(normalized, dict):
        return normalized
    target = normalized.get("ruleset_character")
    if not isinstance(target, dict):
        return normalized
    source_canonical = source.get("ruleset_character")
    raw_profile = (
        source_canonical.get("profile")
        if isinstance(source_canonical, dict)
        else None
    )
    carried: dict[str, str] = {}
    for key, value in (raw_profile if isinstance(raw_profile, dict) else {}).items():
        if key in PROFILE_FIELDS and isinstance(value, str) and value.strip():
            carried[key] = value.strip()
    if sum(len(text) for text in carried.values()) > MAX_BIO_CHARS:
        raise RulesetCharacterOperationError(
            "INVALID_CHARACTER_PROFILE",
            t("webui.services.ruleset_characters.profile_too_long", max_bio_chars=MAX_BIO_CHARS),
        )
    if carried:
        target["profile"] = carried
    else:
        target.pop("profile", None)
    portrait = source.get("portrait")
    if isinstance(portrait, dict) and portrait:
        normalized["portrait"] = deepcopy(portrait)
    return normalized


def carry_seat_creation_fields(
    source: dict[str, Any],
    normalized: dict[str, Any],
) -> dict[str, Any]:
    """Keep create-time controller fields that ruleset normalization drops."""
    if isinstance(source, dict) and isinstance(normalized, dict):
        for key in ("control", "ai_seat"):
            if key in source:
                normalized[key] = deepcopy(source[key])
    return normalized


class RulesetCharacterOperationError(ValueError):
    """A user-facing ruleset character lifecycle validation failure."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code

    @property
    def error_code(self) -> str:
        # ``professional_character_validation_error`` reads ``error_code``;
        # keep both spellings on one value so create/join preflights map the
        # same stable code the profile endpoints already return.
        return self.code


def _failure(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_code": code, "error": message}


def _is_rules_aware(runtime: Any) -> bool:
    return getattr(runtime.capabilities, "character_lifecycle", "legacy") == "rules_aware"


def runtime_for_card(
    dependencies: RulesetCharacterDependencies,
    card: dict[str, Any],
) -> Any | None:
    """Resolve a card's runtime without matching translated names or rule IDs."""

    canonical = card.get("ruleset_character")
    binding = canonical.get("rule_binding") if isinstance(canonical, dict) else None
    if not isinstance(binding, dict):
        binding = card.get("rule_binding")
    if isinstance(binding, dict):
        runtime_id = str(binding.get("runtime_id") or "").strip()
        raw_version = binding.get("runtime_version", 1)
        if runtime_id:
            try:
                minimum_version = int(raw_version)
                return dependencies.ruleset_registry.get(
                    runtime_id, minimum_version=max(1, minimum_version),
                )
            except (AttributeError, TypeError, ValueError):
                return None

    rule_id = str(card.get("rule_id") or "").strip()
    if not rule_id:
        return None
    rule = dependencies.load_rule_by_id(
        rule_id, str(card.get("language") or ""),
    )
    if rule is None:
        return None
    try:
        return dependencies.ruleset_registry.resolve(rule.template)
    except (AttributeError, TypeError, ValueError):
        return None


def card_has_rules_aware_lifecycle(
    dependencies: RulesetCharacterDependencies,
    card: dict[str, Any],
) -> bool:
    runtime = runtime_for_card(dependencies, card)
    return runtime is not None and _is_rules_aware(runtime)


def runtime_metadata_for_card(
    dependencies: RulesetCharacterDependencies,
    card: dict[str, Any],
) -> dict[str, Any] | None:
    runtime = runtime_for_card(dependencies, card)
    if runtime is None:
        return None
    canonical = card.get("ruleset_character")
    binding = canonical.get("rule_binding") if isinstance(canonical, dict) else None
    requested = 1
    if isinstance(binding, dict):
        try:
            requested = max(1, int(binding.get("runtime_version", 1)))
        except (TypeError, ValueError):
            requested = 1
    return {
        "id": runtime.runtime_id,
        "version": runtime.runtime_version,
        "requested_minimum_version": requested,
        "capabilities": runtime.capabilities.to_dict(),
    }


def normalize_character_card_blueprint(
    dependencies: RulesetCharacterDependencies,
    character: dict[str, Any],
) -> dict[str, Any]:
    """Validate and rebuild a professional card before it enters local storage.

    A display ``rule_id`` or runtime ID is never enough. The rule template must
    resolve to the same runtime, and that runtime rebuilds every mechanical
    value from canonical choices. Only validated profile/portrait data is
    reapplied afterward. Legacy and unbound cards keep their existing path.
    """

    if not isinstance(character, dict):
        raise RulesetCharacterOperationError(
            "INVALID_RULESET_CHARACTER", t("webui.services.ruleset_characters.card_not_object"),
        )
    runtime = runtime_for_card(dependencies, character)
    if runtime is None or not _is_rules_aware(runtime):
        return deepcopy(character)

    canonical = character.get("ruleset_character")
    binding = canonical.get("rule_binding") if isinstance(canonical, dict) else None
    if not isinstance(canonical, dict) or not isinstance(binding, dict):
        raise RulesetCharacterOperationError(
            "PROFESSIONAL_CHARACTER_BLUEPRINT_REQUIRED",
            t("webui.services.ruleset_characters.card_missing_authoritative_data"),
        )
    rule_id = str(binding.get("rule_id") or character.get("rule_id") or "").strip()
    if not rule_id:
        raise RulesetCharacterOperationError(
            "RULESET_NOT_FOUND", t("webui.services.ruleset_characters.card_without_rule_id"),
        )
    locale = str(canonical.get("locale") or character.get("language") or "")
    rule = dependencies.load_rule_by_id(rule_id, locale)
    if rule is None:
        raise RulesetCharacterOperationError(
            "RULESET_NOT_FOUND", t("webui.services.ruleset_characters.card_rule_missing", rule_id=rule_id),
        )
    try:
        selected_runtime = dependencies.ruleset_registry.resolve(rule.template)
    except (AttributeError, TypeError, ValueError) as exc:
        raise RulesetCharacterOperationError(
            "RULESET_RUNTIME_UNAVAILABLE", str(exc),
        ) from exc
    if selected_runtime.runtime_id != runtime.runtime_id:
        raise RulesetCharacterOperationError(
            "INCOMPATIBLE_RULESET_CHARACTER", t("webui.services.ruleset_characters.card_runtime_binding_mismatch"),
        )
    try:
        normalized = runtime.normalize_character_submission(
            rule, deepcopy(character), locale,
        )
    except (TypeError, ValueError) as exc:
        code = str(getattr(exc, "error_code", "") or "")
        raise RulesetCharacterOperationError(
            code or "INVALID_RULESET_CHARACTER", t("webui.services.ruleset_characters.card_failed_validation", exc=exc),
        ) from exc

    profile_patch: dict[str, Any] = {}
    source_profile = canonical.get("profile")
    if isinstance(source_profile, dict):
        profile_patch["profile"] = deepcopy(source_profile)
    # An empty portrait is the card schema's "use default" sentinel, not a
    # user-supplied portrait object that needs validation.
    if character.get("portrait") not in (None, {}):
        profile_patch["portrait"] = deepcopy(character.get("portrait"))
    if profile_patch:
        normalized, _name = _apply_profile(
            dependencies, runtime, normalized, profile_patch,
        )

    # Retain human-facing library metadata, never imported operation/revision
    # journals. A newly stored blueprint starts with a fresh entity revision.
    for key in (
        "id", "card_id", "source", "source_plugin", "plugin_content_id",
        "rule_id", "rule_name", "rule_version", "mechanics", "language",
    ):
        if key in character:
            normalized[key] = deepcopy(character[key])
    return normalized


def _validate_profile_patch(
    dependencies: RulesetCharacterDependencies,
    patch: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(patch, dict):
        raise RulesetCharacterOperationError("INVALID_CHARACTER_PROFILE", t("webui.services.ruleset_characters.profile_not_object"))
    unknown = sorted(set(patch) - PROFILE_PATCH_FIELDS)
    if unknown:
        raise RulesetCharacterOperationError(
            "MECHANICAL_CHARACTER_FIELD_FORBIDDEN",
            t("webui.services.ruleset_characters.profile_cannot_change_rule_fields", unknown=', '.join(unknown)),
        )

    result: dict[str, Any] = {}
    if "character_name" in patch:
        name = str(patch.get("character_name") or "").strip()
        if not name:
            raise RulesetCharacterOperationError("INVALID_CHARACTER_PROFILE", t("webui.services.ruleset_characters.name_empty"))
        if len(name) > MAX_CHARACTER_NAME_CHARS:
            raise RulesetCharacterOperationError(
                "INVALID_CHARACTER_PROFILE",
                t("webui.services.ruleset_characters.name_too_long", max_character_name_chars=MAX_CHARACTER_NAME_CHARS),
            )
        result["character_name"] = name

    if "portrait" in patch:
        try:
            result["portrait"] = dependencies.validate_portrait(
                patch.get("portrait"),
            )
        except ValueError as exc:
            raise RulesetCharacterOperationError("INVALID_CHARACTER_PROFILE", str(exc)) from exc

    if "roleplay_profile" in patch:
        from src.engine.roleplay_profile import validate_roleplay_profile

        try:
            result["roleplay_profile"] = validate_roleplay_profile(patch.get("roleplay_profile"))
        except ValueError as exc:
            raise RulesetCharacterOperationError("invalid_roleplay_profile", str(exc)) from exc

    if "profile" in patch:
        raw_profile = patch.get("profile")
        if not isinstance(raw_profile, dict):
            raise RulesetCharacterOperationError("INVALID_CHARACTER_PROFILE", t("webui.services.ruleset_characters.profile_fields_not_object"))
        unknown_profile = sorted(set(raw_profile) - PROFILE_FIELDS)
        if unknown_profile:
            raise RulesetCharacterOperationError(
                "INVALID_CHARACTER_PROFILE",
                t("webui.services.ruleset_characters.unsupported_profile_fields", unknown_profile=', '.join(unknown_profile)),
            )
        profile: dict[str, str] = {}
        total = 0
        for key, value in raw_profile.items():
            if not isinstance(value, str):
                raise RulesetCharacterOperationError(
                    "INVALID_CHARACTER_PROFILE", t("webui.services.ruleset_characters.profile_field_not_text", field=key),
                )
            text = value.strip()
            total += len(text)
            profile[key] = text
        if total > MAX_BIO_CHARS:
            raise RulesetCharacterOperationError(
                "INVALID_CHARACTER_PROFILE",
                t("webui.services.ruleset_characters.profile_too_long", max_bio_chars=MAX_BIO_CHARS),
            )
        result["profile"] = profile
    return result


def _apply_profile(
    dependencies: RulesetCharacterDependencies,
    runtime: Any,
    current: dict[str, Any],
    patch: dict[str, Any],
    *,
    instance: Any = None,
) -> tuple[dict[str, Any], str]:
    validated = _validate_profile_patch(dependencies, patch)
    canonical = current.get("ruleset_character")
    if not isinstance(canonical, dict):
        raise RulesetCharacterOperationError(
            "PROFESSIONAL_CHARACTER_BLUEPRINT_REQUIRED",
            t("webui.services.ruleset_characters.character_missing_authoritative_data"),
        )
    canonical = deepcopy(canonical)
    binding = canonical.get("rule_binding")
    if not isinstance(binding, dict) or str(binding.get("runtime_id") or "") != runtime.runtime_id:
        raise RulesetCharacterOperationError(
            "INCOMPATIBLE_RULESET_CHARACTER", t("webui.services.ruleset_characters.rule_version_incompatible"),
        )

    current_identity = canonical.get("identity")
    identity = deepcopy(current_identity) if isinstance(current_identity, dict) else {}
    name = str(identity.get("name") or current.get("character_name") or "").strip()
    if "character_name" in validated:
        name = validated["character_name"]
        identity["name"] = name
        canonical["identity"] = identity

    if "profile" in validated:
        current_profile = canonical.get("profile")
        profile = deepcopy(current_profile) if isinstance(current_profile, dict) else {}
        for key, value in validated["profile"].items():
            if value:
                profile[key] = value
            else:
                profile.pop(key, None)
        if profile:
            canonical["profile"] = profile
        else:
            canonical.pop("profile", None)

    try:
        projected = call_with_optional_instance(
            runtime.project_legacy_character, canonical, instance=instance,
        )
    except (TypeError, ValueError) as exc:
        raise RulesetCharacterOperationError(
            "INVALID_RULESET_CHARACTER", t("webui.services.ruleset_characters.projection_failed", exc=exc),
        ) from exc
    if not isinstance(projected, dict):
        raise RulesetCharacterOperationError(
            "INVALID_RULESET_CHARACTER", t("webui.services.ruleset_characters.projection_invalid"),
        )

    updated = deepcopy(current)
    updated.update(projected)
    updated["rule_binding"] = deepcopy(binding)
    updated["ruleset_character"] = canonical
    updated["character_name"] = name
    if "portrait" in validated:
        portrait = validated["portrait"]
        if portrait is None:
            updated.pop("portrait", None)
        else:
            updated["portrait"] = portrait
    if "roleplay_profile" in validated:
        roleplay_profile = validated["roleplay_profile"]
        if roleplay_profile is None:
            updated.pop("roleplay_profile", None)
        else:
            updated["roleplay_profile"] = roleplay_profile
    return updated, name


async def update_live_character_profile(
    dependencies: RulesetCharacterDependencies,
    game_key: str,
    user_id: str,
    patch: dict[str, Any],
) -> dict[str, Any]:
    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if instance is None or user_id not in instance.players:
        return _failure("CHARACTER_NOT_FOUND", "角色不存在")
    async with instance.authoritative_write() as write_entered:
        if not write_entered:
            return _failure("REWRITE_IN_PROGRESS", t("webui.services.ruleset_characters.rewriting_wait_and_retry"))
        return await _update_live_character_profile_authority(
            dependencies, instance, game_key, user_id, patch,
        )


async def _update_live_character_profile_authority(
    dependencies: RulesetCharacterDependencies,
    instance: Any,
    game_key: str,
    user_id: str,
    patch: dict[str, Any],
) -> dict[str, Any]:
    rule = dependencies.load_rule_for_game(instance)
    if rule is None:
        return _failure("RULESET_NOT_FOUND", t("webui.services.ruleset_characters.game_rule_missing"))
    try:
        runtime = dependencies.ruleset_registry.resolve(rule.template)
    except (AttributeError, TypeError, ValueError) as exc:
        return _failure("RULESET_RUNTIME_UNAVAILABLE", str(exc))
    if not _is_rules_aware(runtime):
        return _failure("RULESET_CHARACTER_NOT_SUPPORTED", t("webui.services.ruleset_characters.rule_not_professional_profile"))

    before_player = deepcopy(instance.players[user_id])
    try:
        updated, name = _apply_profile(
            dependencies, runtime, instance.get_character_sheet(user_id), patch,
            instance=instance,
        )
    except RulesetCharacterOperationError as exc:
        return _failure(exc.code, str(exc))

    instance.set_player_name(user_id, name)
    instance.set_character_sheet(user_id, updated)
    try:
        await dependencies.save_instance(instance)
    except Exception:
        instance.put_player(user_id, before_player)
        raise
    return {"ok": True, "character": deepcopy(updated)}


async def adopt_character_card(
    dependencies: RulesetCharacterDependencies,
    game_key: str,
    user_id: str,
    card_id: str,
    *,
    gm_authority: bool,
) -> dict[str, Any]:
    """Replace one live professional character from a server-owned blueprint.

    Once the seat has acted only the GM may replace its sheet (adoption
    resets HP, resources and equipment: a free refill / re-roll).  Checked
    inside the authoritative write so it cannot race the seat's first action.
    """
    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if instance is None or user_id not in instance.players:
        return _failure("CHARACTER_NOT_FOUND", "角色不存在")
    async with instance.authoritative_write() as write_entered:
        if not write_entered:
            return _failure("REWRITE_IN_PROGRESS", t("webui.services.ruleset_characters.rewriting_wait_and_retry"))
        if not gm_authority and module_hooks.seat_has_acted(instance, user_id):
            return adopt_requires_gm_failure()
        return await _adopt_character_card_authority(
            dependencies, instance, game_key, user_id, card_id,
        )


async def _adopt_character_card_authority(
    dependencies: RulesetCharacterDependencies,
    instance: Any,
    game_key: str,
    user_id: str,
    card_id: str,
) -> dict[str, Any]:
    """Replace one live professional character from a server-owned blueprint."""
    card = next(
        (
            item for item in dedupe_cards(dependencies.read_cards())
            if str(item.get("id") or "") == str(card_id or "")
        ),
        None,
    )
    if card is None:
        return _failure("CHARACTER_NOT_FOUND", t("webui.services.ruleset_characters.card_missing", card_id=card_id))
    rule = dependencies.load_rule_for_game(instance)
    if rule is None:
        return _failure("RULESET_NOT_FOUND", t("webui.services.ruleset_characters.game_rule_missing"))
    try:
        runtime = dependencies.ruleset_registry.resolve(rule.template)
    except (AttributeError, TypeError, ValueError) as exc:
        return _failure("RULESET_RUNTIME_UNAVAILABLE", str(exc))
    card_runtime = runtime_for_card(dependencies, card)
    if (
        not _is_rules_aware(runtime)
        or card_runtime is None
        or card_runtime.runtime_id != runtime.runtime_id
    ):
        return _failure("INCOMPATIBLE_RULESET_CHARACTER", t("webui.services.ruleset_characters.card_incompatible_with_ruleset"))
    try:
        normalized = carry_narrative_fields(
            card,
            normalize_submission_for_context(
                runtime, rule, deepcopy(card), str(getattr(instance, "language", "") or ""),
                instance=instance,
            ),
        )
    except ValueError as exc:
        return _failure(
            str(getattr(exc, "error_code", "") or "INVALID_RULESET_CHARACTER"),
            str(exc),
        )
    canonical = normalized.get("ruleset_character")
    binding = canonical.get("rule_binding") if isinstance(canonical, dict) else None
    # 绑定由游戏在创建时决定；采用角色卡只能匹配，不能反向建立绑定。
    if not ruleset_runtime.binding(instance):
        return _failure(
            "RULESET_BINDING_MISSING",
            t("webui.services.ruleset_characters.save_without_ruleset_version"),
        )
    if not isinstance(binding, dict) or not instance.ruleset_binding_matches(binding):
        return _failure("INCOMPATIBLE_RULESET_CHARACTER", t("webui.services.ruleset_characters.card_incompatible_with_save_version"))
    name = str(normalized.get("character_name") or card.get("character_name") or "").strip()
    if not name:
        return _failure("INVALID_CHARACTER_PROFILE", t("webui.services.ruleset_characters.name_empty"))
    before_player = deepcopy(instance.players[user_id])
    instance.set_player_name(user_id, name)
    instance.set_character_sheet(user_id, normalized)
    try:
        await dependencies.save_instance(instance)
    except Exception:
        instance.put_player(user_id, before_player)
        raise
    return {"ok": True, "character": deepcopy(normalized)}


def update_character_card_profile(
    dependencies: RulesetCharacterDependencies,
    card_id: str,
    patch: dict[str, Any],
) -> dict[str, Any]:
    # Local import keeps the storage module independent from ruleset runtime code.
    cards = dedupe_cards(dependencies.read_cards())
    for index, card in enumerate(cards):
        if str(card.get("id") or "") != card_id:
            continue
        runtime = runtime_for_card(dependencies, card)
        if runtime is None or not _is_rules_aware(runtime):
            return _failure(
                "RULESET_CHARACTER_NOT_SUPPORTED", t("webui.services.ruleset_characters.card_not_professional_profile"),
            )
        try:
            updated, _name = _apply_profile(
                dependencies, runtime, card, patch,
            )
        except RulesetCharacterOperationError as exc:
            return _failure(exc.code, str(exc))
        updated["id"] = card_id
        updated["schema_version"] = max(2, int(card.get("schema_version", 2) or 2))
        stamp_card_activity(updated, previous=card)
        cards[index] = updated
        dependencies.write_cards(cards)
        return {"ok": True, "card": deepcopy(updated)}
    return _failure(
        "CHARACTER_NOT_FOUND",
        t("webui.services.ruleset_characters.card_missing", card_id=card_id),
    )


GM_ADJUST_FIELDS = frozenset({"hp", "max_hp", "temp_hp", "gold", "abilities", "full_heal"})
GM_ABILITY_KEYS = frozenset({"str", "dex", "con", "int", "wis", "cha"})


def _parse_int_bound(raw: Any, field: str, lo: int, hi: int) -> int:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise RulesetCharacterOperationError("invalid_gm_adjustment", f"{field} must be a number")
    val = int(raw)
    if val < lo or val > hi:
        raise RulesetCharacterOperationError("invalid_gm_adjustment", f"{field} out of range ({lo}..{hi})")
    return val


def _apply_gm_adjustment(
    runtime: Any,
    current: dict[str, Any],
    patch: dict[str, Any],
    *,
    instance: Any = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if not isinstance(patch, dict) or not patch:
        raise RulesetCharacterOperationError("invalid_gm_adjustment", "Adjustment payload is empty")
    unknown = sorted(set(patch) - GM_ADJUST_FIELDS)
    if unknown:
        raise RulesetCharacterOperationError("invalid_gm_adjustment", f"Unsupported adjustment fields: {', '.join(unknown)}")
    canonical = current.get("ruleset_character")
    if not isinstance(canonical, dict):
        raise RulesetCharacterOperationError(
            "PROFESSIONAL_CHARACTER_BLUEPRINT_REQUIRED",
            t("webui.services.ruleset_characters.character_missing_authoritative_data"),
        )
    canonical = deepcopy(canonical)
    binding = canonical.get("rule_binding")
    if not isinstance(binding, dict) or str(binding.get("runtime_id") or "") != runtime.runtime_id:
        raise RulesetCharacterOperationError(
            "INCOMPATIBLE_RULESET_CHARACTER",
            t("webui.services.ruleset_characters.rule_version_incompatible"),
        )

    resources = canonical.setdefault("resources", {})
    if not isinstance(resources, dict):
        resources = {}
        canonical["resources"] = resources
    hp_before = int(resources.get("hp", current.get("hp", 0)) or 0)
    death_conditions = canonical.get("conditions")
    was_dead = isinstance(death_conditions, dict) and "dead" in death_conditions

    summary: dict[str, Any] = {}
    if "max_hp" in patch:
        new_max = _parse_int_bound(patch["max_hp"], "max_hp", 1, 9999)
        resources["max_hp"] = new_max
        if int(resources.get("hp", new_max) or 0) > new_max:
            resources["hp"] = new_max
        summary["max_hp"] = new_max

    max_hp = max(1, int(resources.get("max_hp", current.get("max_hp", 1)) or 1))
    if patch.get("full_heal") is True:
        resources["hp"] = max_hp
        summary["hp"] = max_hp
    elif "hp" in patch:
        new_hp = _parse_int_bound(patch["hp"], "hp", 0, max_hp)
        resources["hp"] = new_hp
        summary["hp"] = new_hp

    hp_after = int(resources.get("hp", 0) or 0)
    revived = False
    if hp_after > 0 and (hp_before <= 0 or was_dead):
        conditions = canonical.get("conditions")
        if not isinstance(conditions, dict):
            conditions = {}
            canonical["conditions"] = conditions
        for condition in ("dead", "unconscious", "stable", "death_saves"):
            conditions.pop(condition, None)
        revived = True
        summary["revived"] = True

    if "temp_hp" in patch:
        new_temp = _parse_int_bound(patch["temp_hp"], "temp_hp", 0, 9999)
        resources["temp_hp"] = new_temp
        summary["temp_hp"] = new_temp

    if "gold" in patch:
        new_gold = _parse_int_bound(patch["gold"], "gold", 0, 99_999_999)
        equipment = canonical.setdefault("equipment", {})
        if isinstance(equipment, dict):
            equipment["coins_gp"] = new_gold
        summary["gold"] = new_gold

    if "abilities" in patch:
        raw_ab = patch["abilities"]
        if not isinstance(raw_ab, dict):
            raise RulesetCharacterOperationError("invalid_gm_adjustment", "abilities must be an object")
        abilities = canonical.setdefault("abilities", {})
        if not isinstance(abilities, dict):
            abilities = {}
            canonical["abilities"] = abilities
        old_mods: dict[str, int] = {
            k: (int(abilities.get(k, 10) or 10) - 10) // 2 for k in GM_ABILITY_KEYS
        }
        changed_abilities: dict[str, int] = {}
        for raw_k, raw_v in raw_ab.items():
            key = str(raw_k).strip().lower()
            if key not in GM_ABILITY_KEYS:
                raise RulesetCharacterOperationError("invalid_gm_adjustment", f"Unsupported ability: {raw_k}")
            score = _parse_int_bound(raw_v, f"abilities.{key}", 1, 30)
            abilities[key] = score
            changed_abilities[key] = score
        if changed_abilities:
            new_mods = {k: (int(abilities.get(k, 10) or 10) - 10) // 2 for k in GM_ABILITY_KEYS}
            if isinstance(canonical.get("ability_modifiers"), dict):
                canonical["ability_modifiers"].update(new_mods)
            derived = canonical.get("derived")
            if isinstance(derived, dict):
                dex_delta = new_mods["dex"] - old_mods["dex"]
                wis_delta = new_mods["wis"] - old_mods["wis"]
                if "initiative" in derived and isinstance(derived["initiative"], int):
                    derived["initiative"] = int(derived["initiative"]) + dex_delta
                if "passive_perception" in derived and isinstance(derived["passive_perception"], int):
                    derived["passive_perception"] = int(derived["passive_perception"]) + wis_delta
            profs = canonical.get("proficiencies")
            if isinstance(profs, dict) and isinstance(profs.get("saving_throws"), dict):
                for ab_k, delta_v in ((k, new_mods[k] - old_mods[k]) for k in GM_ABILITY_KEYS):
                    if ab_k in profs["saving_throws"] and isinstance(profs["saving_throws"][ab_k], int):
                        profs["saving_throws"][ab_k] = int(profs["saving_throws"][ab_k]) + delta_v
            summary["abilities"] = changed_abilities

    if isinstance(runtime, CharacterAdjustmentRefreshRuntime):
        call_with_optional_instance(runtime.refresh_adjusted_character, canonical, current, instance=instance)
    try:
        projected = call_with_optional_instance(runtime.project_legacy_character, canonical, instance=instance)
    except (TypeError, ValueError) as exc:
        raise RulesetCharacterOperationError(
            "INVALID_RULESET_CHARACTER",
            t("webui.services.ruleset_characters.projection_failed", exc=exc),
        ) from exc

    updated = deepcopy(current)
    updated.update(projected)
    updated["rule_binding"] = deepcopy(binding)
    updated["ruleset_character"] = canonical
    if revived:
        updated["deceased"] = False
        updated["status"] = "active"
        updated.pop("death_round", None)
        updated.pop("death_saves", None)
    if "temp_hp" in resources:
        updated["temp_hp"] = int(resources["temp_hp"] or 0)
    return updated, summary


def sync_settled_currency_to_canonical(sheet: dict[str, Any]) -> None:
    """Mirror a settled economy currency balance into canonical equipment storage.

    ``economy`` / ``character_utils.apply_currency_delta`` own the rule-neutral
    ``currency.amount`` and ``gold`` projection; D&D canonical cards keep gold in
    ``ruleset_character.equipment.coins_gp`` (used by weight and sheet rebuilds).
    Non-canonical or non-D&D sheets are left untouched.
    """

    canonical = sheet.get("ruleset_character")
    if not isinstance(canonical, dict):
        return
    equipment = canonical.get("equipment")
    if not isinstance(equipment, dict) or "coins_gp" not in equipment:
        return
    raw_currency = sheet.get("currency")
    currency: dict[str, Any] = raw_currency if isinstance(raw_currency, dict) else {}
    amount = currency.get("amount", sheet.get("gold", 0))
    if isinstance(amount, bool) or not isinstance(amount, (int, float)):
        return
    equipment["coins_gp"] = max(0, int(amount))


def _sync_active_combat_actor(instance: Any, user_id: str, updated_sheet: dict[str, Any]) -> None:
    """Keep active combat actor HP mirror aligned when GM adjusts a live character."""
    try:
        rt = ruleset_runtime.state(instance)
    except Exception:
        return
    combat = rt.get("combat") if isinstance(rt, dict) else None
    if not isinstance(combat, dict) or combat.get("status") != "active":
        return
    actors = combat.get("actors")
    if not isinstance(actors, list):
        return
    target_ids = {f"player:{user_id}", str(user_id)}
    for actor in actors:
        if not isinstance(actor, dict):
            continue
        if str(actor.get("actor_id") or "") in target_ids:
            for field in ("hp", "max_hp", "temp_hp"):
                if field in updated_sheet:
                    actor[field] = int(updated_sheet[field])
            if int(updated_sheet.get("hp", 0) or 0) > 0:
                conditions = actor.get("conditions")
                if isinstance(conditions, dict):
                    for condition in ("dead", "unconscious", "stable", "death_saves"):
                        conditions.pop(condition, None)
                if "is_dead" in actor:
                    actor["is_dead"] = False


async def gm_adjust_live_character(
    dependencies: RulesetCharacterDependencies,
    game_key: str,
    user_id: str,
    patch: dict[str, Any],
    *,
    gm_authority: bool,
) -> dict[str, Any]:
    """Allow the table GM to apply audited mechanical adjustments to a ruleset-authoritative character."""
    if not gm_authority:
        return _failure("gm_only", t("webui.routes.game_character_routes.forbidden_edit_character"))
    instance = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if instance is None or user_id not in instance.players:
        return _failure("CHARACTER_NOT_FOUND", t("webui.services.ruleset_characters.card_missing", card_id=user_id))
    async with instance.authoritative_write() as write_entered:
        if not write_entered:
            return _failure("REWRITE_IN_PROGRESS", t("webui.services.ruleset_characters.rewriting_wait_and_retry"))
        rule = dependencies.load_rule_for_game(instance)
        if rule is None:
            return _failure("RULESET_NOT_FOUND", t("webui.services.ruleset_characters.game_rule_missing"))
        try:
            runtime = dependencies.ruleset_registry.resolve(rule.template)
        except (AttributeError, TypeError, ValueError) as exc:
            return _failure("RULESET_RUNTIME_UNAVAILABLE", str(exc))
        if not _is_rules_aware(runtime):
            return _failure("RULESET_CHARACTER_NOT_SUPPORTED", t("webui.services.ruleset_characters.rule_not_professional_profile"))

        before_player = deepcopy(instance.players[user_id])
        try:
            updated, summary = _apply_gm_adjustment(
                runtime, instance.get_character_sheet(user_id), patch, instance=instance,
            )
        except RulesetCharacterOperationError as exc:
            return _failure(exc.code, str(exc))

        instance.set_character_sheet(user_id, updated)
        _sync_active_combat_actor(instance, user_id, updated)
        try:
            await dependencies.save_instance(instance)
        except Exception:
            instance.put_player(user_id, before_player)
            raise
        return {"ok": True, "character": deepcopy(updated), "adjusted": summary}
    return _failure("CHARACTER_NOT_FOUND", t("webui.services.ruleset_characters.card_missing", card_id=user_id))

"""Stateless orchestration for the character workbench protocol.

The route layer resolves the rule template, runtime and authorization inputs
once and hands them over as an explicit dependency bundle.  This module only
resolves card / seat targets and delegates the protocol computation to the
runtime, which owns request validation, result validation and serialization.
It never imports a concrete ruleset package.
"""

from __future__ import annotations

import hashlib
import inspect
import json
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractContextManager
from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from src.engine.modules import ruleset_runtime
from src.localization.messages import t
from src.rulesets.contracts import LiveAdvancementTransactionRuntime
from src.webui.character_card_projection import stamp_card_activity
from src.webui.ruleset_draft_validation import validate_draft_shape

if TYPE_CHECKING:
    from src.webui.services.character_cards import CharacterCardDependencies

_NS = "webui.services.ruleset_workbench"
_CONTRACT_VERSION = 1
_MAX_WORKBENCH_OPERATIONS = 4


@dataclass(frozen=True)
class RulesetWorkbenchDependencies:
    rule_id: str
    rule_template: dict[str, Any]
    runtime: Any
    cards: CharacterCardDependencies
    get_game_instance: Callable[[str], Any]
    save_game_instance: Callable[[Any], Awaitable[None]]
    card_library_allowed: bool
    session_uid: str
    owner_authenticated: bool
    can_modify: Callable[[str, str, str, bool], bool]
    read_cards: Callable[[], list[dict[str, Any]]]
    write_cards: Callable[[list[dict[str, Any]]], None]
    cards_lock: Callable[[], AbstractContextManager[Any]]
    language: str = ""


def _error(code: str, language: str) -> dict[str, Any]:
    return {
        "ok": False,
        "contract_version": _CONTRACT_VERSION,
        "error_code": code,
        "error": t(f"{_NS}.{code}", language),
    }


def _body(body: Any) -> dict[str, Any] | None:
    try:
        parsed = validate_draft_shape(body)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _resolve_card_target(
    dependencies: RulesetWorkbenchDependencies, card_id: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if not dependencies.card_library_allowed:
        return None, _error("target_not_found", dependencies.language)
    with dependencies.cards_lock():
        cards = dependencies.read_cards()
    card = next(
        (
            row for row in cards
            if isinstance(row, dict) and row.get("id") == card_id
        ),
        None,
    )
    if not isinstance(card, dict):
        return None, _error("target_not_found", dependencies.language)
    return deepcopy(card), None


def _resolve_seat_target(
    dependencies: RulesetWorkbenchDependencies,
    game_key: str,
    user_id: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    instance = dependencies.get_game_instance(game_key)
    if instance is None:
        return None, _error("target_not_found", dependencies.language)
    players = getattr(instance, "players", None)
    if not isinstance(players, dict) or user_id not in players:
        return None, _error("target_not_found", dependencies.language)
    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    if dependencies.session_uid != user_id and not dependencies.can_modify(
        dependencies.session_uid,
        user_id,
        gm_uid,
        dependencies.owner_authenticated,
    ):
        return None, _error("target_not_found", dependencies.language)
    get_sheet = getattr(instance, "get_character_sheet", None)
    sheet = get_sheet(user_id) if callable(get_sheet) else {}
    if not isinstance(sheet, dict):
        sheet = {}
    return deepcopy(sheet), None


def _resolve_target(
    dependencies: RulesetWorkbenchDependencies,
    body: dict[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    raw = body.get("target")
    if not isinstance(raw, dict):
        # Missing or malformed targets are left to runtime model validation.
        return None, None
    kind = raw.get("kind")
    if kind == "card":
        card_id = raw.get("card_id")
        if not isinstance(card_id, str) or not card_id.strip():
            return None, None
        return _resolve_card_target(dependencies, card_id)
    if kind == "seat":
        game_key = raw.get("game_key")
        user_id = raw.get("user_id")
        if not isinstance(game_key, str) or not game_key.strip():
            return None, None
        if not isinstance(user_id, str) or not user_id.strip():
            return None, None
        return _resolve_seat_target(dependencies, game_key, user_id)
    return None, None


def _runtime_call(
    dependencies: RulesetWorkbenchDependencies,
    method_name: str,
    request: dict[str, Any],
    target_character: dict[str, Any] | None = None,
    *,
    with_target: bool = True,
    instance: Any = None,
) -> dict[str, Any]:
    method = getattr(dependencies.runtime, method_name)
    extra: dict[str, Any] = {}
    if instance is not None:
        params: Mapping[str, Any]
        try:
            params = inspect.signature(method).parameters
        except (TypeError, ValueError):
            params = {}
        if "instance" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
            extra["instance"] = instance
    try:
        if with_target:
            result = method(
                dependencies.rule_template,
                request,
                target_character=target_character,
                **extra,
            )
        else:
            result = method(dependencies.rule_template, request, **extra)
    except Exception:
        return _error("ruleset_workbench_unavailable", dependencies.language)
    if not isinstance(result, dict):
        return _error("ruleset_workbench_unavailable", dependencies.language)
    return result


def _seat_instance(dependencies: RulesetWorkbenchDependencies, body: Mapping[str, Any]) -> Any:
    target = body.get("target")
    if not isinstance(target, Mapping) or target.get("kind") != "seat":
        return None
    game_key = target.get("game_key")
    if not isinstance(game_key, str) or not game_key.strip():
        return None
    return dependencies.get_game_instance(game_key)


def plan(
    dependencies: RulesetWorkbenchDependencies, body: Any,
) -> dict[str, Any]:
    request = _body(body)
    if request is None:
        return _error("invalid_request", dependencies.language)
    target_character: dict[str, Any] | None = None
    if request.get("mode") == "advancement":
        target_character, error = _resolve_target(dependencies, request)
        if error is not None:
            return error
    return _runtime_call(
        dependencies, "workbench_plan", request, target_character,
        instance=_seat_instance(dependencies, request),
    )


def evaluate(
    dependencies: RulesetWorkbenchDependencies, body: Any,
) -> dict[str, Any]:
    request = _body(body)
    if request is None:
        return _error("invalid_request", dependencies.language)
    target_character: dict[str, Any] | None = None
    if request.get("target") is not None:
        target_character, error = _resolve_target(dependencies, request)
        if error is not None:
            return error
    return _runtime_call(
        dependencies, "workbench_evaluate", request, target_character,
        instance=_seat_instance(dependencies, request),
    )


def sheet(
    dependencies: RulesetWorkbenchDependencies, body: Any,
) -> dict[str, Any]:
    request = _body(body)
    if request is None:
        return _error("invalid_request", dependencies.language)
    if request.get("target") is not None:
        _target_character, error = _resolve_target(dependencies, request)
        if error is not None:
            return error
    return _runtime_call(
        dependencies, "workbench_sheet", request, with_target=False,
        instance=_seat_instance(dependencies, request),
    )


def roll(
    dependencies: RulesetWorkbenchDependencies, body: Any,
) -> dict[str, Any]:
    request = _body(body)
    if request is None:
        return _error("invalid_request", dependencies.language)
    return _runtime_call(
        dependencies, "workbench_roll", request, with_target=False,
    )


def _int_or_zero(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _target_digest_value(raw: Any) -> Any:
    if not isinstance(raw, Mapping):
        return raw
    return {
        key: raw[key]
        for key in ("kind", "card_id", "game_key", "user_id")
        if raw.get(key) is not None
    }


def _request_digest(request: dict[str, Any]) -> str:
    payload = {
        "plan_id": request.get("plan_id"),
        "target": _target_digest_value(request.get("target")),
        "expected_revision": request.get("expected_revision"),
        "draft_revision": request.get("draft_revision"),
        "draft": request.get("draft"),
    }
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _operations(entity: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw = entity.get("ruleset_workbench_operations")
    if not isinstance(raw, list):
        return []
    return [deepcopy(row) for row in raw if isinstance(row, dict)]


def _find_operation(
    entity: Mapping[str, Any], operation_id: Any,
) -> dict[str, Any] | None:
    if not isinstance(operation_id, str):
        return None
    for entry in _operations(entity):
        if entry.get("operation_id") == operation_id:
            return entry
    return None


def _replay(
    record: dict[str, Any], digest: str, language: str,
) -> dict[str, Any]:
    if record.get("request_digest") != digest:
        return _error("operation_id_reused", language)
    result = record.get("result")
    if not isinstance(result, dict):
        return _error("ruleset_workbench_unavailable", language)
    replayed = deepcopy(result)
    replayed["replayed"] = True
    return {
        "ok": True,
        "contract_version": _CONTRACT_VERSION,
        "result": replayed,
    }


def _commit_card(
    dependencies: RulesetWorkbenchDependencies,
    request: dict[str, Any],
    card_id: str,
) -> dict[str, Any]:
    if not dependencies.card_library_allowed:
        return _error("target_not_found", dependencies.language)
    digest = _request_digest(request)
    with dependencies.cards_lock():
        cards = dependencies.read_cards()
        index = next(
            (
                position for position, card in enumerate(cards)
                if isinstance(card, dict) and card.get("id") == card_id
            ),
            -1,
        )
        if index < 0:
            return _error("target_not_found", dependencies.language)
        card = cards[index]
        if str(card.get("rule_id") or "").strip() != dependencies.rule_id:
            return _error("target_not_found", dependencies.language)
        revision = _int_or_zero(card.get("ruleset_revision", 0))
        operation_id = request.get("operation_id")
        previous = _find_operation(card, operation_id)
        if previous is not None:
            return _replay(previous, digest, dependencies.language)
        envelope = _runtime_call(
            dependencies, "workbench_commit", request, card,
        )
        if envelope.get("ok") is not True:
            return envelope
        result = envelope.get("result")
        character = result.get("character") if isinstance(result, dict) else None
        if not isinstance(result, dict) or not isinstance(character, dict):
            return _error(
                "ruleset_workbench_unavailable", dependencies.language,
            )
        revision_after = revision + 1
        character["ruleset_revision"] = revision_after
        result["revision"] = revision_after
        original_log = card.get("ruleset_operation_log")
        if "ruleset_operation_log" in character:
            if isinstance(original_log, list):
                character["ruleset_operation_log"] = deepcopy(original_log)
            else:
                character.pop("ruleset_operation_log", None)
        updated = deepcopy(card)
        updated.update(deepcopy(character))
        updated["id"] = card_id
        updated["schema_version"] = max(
            2, _int_or_zero(card.get("schema_version", 2)) or 2,
        )
        updated["ruleset_revision"] = revision_after
        operations = _operations(card)
        operations.append({
            "operation_id": operation_id,
            "plan_id": request.get("plan_id"),
            "request_digest": digest,
            "revision": revision_after,
            "result": deepcopy(result),
        })
        updated["ruleset_workbench_operations"] = operations[
            -_MAX_WORKBENCH_OPERATIONS:
        ]
        stamp_card_activity(updated, previous=card)
        cards[index] = updated
        dependencies.write_cards(cards)
        return envelope


async def _commit_seat(
    dependencies: RulesetWorkbenchDependencies,
    request: dict[str, Any],
    game_key: str,
    user_id: str,
) -> dict[str, Any]:
    instance = dependencies.get_game_instance(game_key)
    if instance is None:
        return _error("target_not_found", dependencies.language)
    async with instance.authoritative_write() as entered:
        if not entered or dependencies.get_game_instance(game_key) is not instance:
            return _error("stale_revision", dependencies.language)
        players = getattr(instance, "players", None)
        if not isinstance(players, dict) or user_id not in players:
            return _error("target_not_found", dependencies.language)
        gm_uid = str(getattr(instance, "gm_uid", "") or "")
        if (
            dependencies.session_uid != user_id
            and not dependencies.can_modify(
                dependencies.session_uid,
                user_id,
                gm_uid,
                dependencies.owner_authenticated,
            )
        ):
            return _error("target_not_found", dependencies.language)
        get_sheet = getattr(instance, "get_character_sheet", None)
        sheet = get_sheet(user_id) if callable(get_sheet) else None
        if (
            not isinstance(sheet, dict)
            or not isinstance(sheet.get("ruleset_character"), dict)
        ):
            return _error(
                "ruleset_workbench_unavailable", dependencies.language,
            )
        try:
            ruleset_runtime.require_binding(
                instance, dependencies.runtime.runtime_id,
            )
        except ruleset_runtime.RulesetBindingError:
            return _error(
                "ruleset_workbench_unavailable", dependencies.language,
            )
        digest = _request_digest(request)
        revision = _int_or_zero(sheet.get("ruleset_revision", 0))
        operation_id = request.get("operation_id")
        previous = _find_operation(sheet, operation_id)
        if previous is not None:
            return _replay(previous, digest, dependencies.language)
        envelope = _runtime_call(
            dependencies, "workbench_commit", request, sheet, instance=instance,
        )
        if envelope.get("ok") is not True:
            return envelope
        result = envelope.get("result")
        character = result.get("character") if isinstance(result, dict) else None
        if not isinstance(result, dict) or not isinstance(character, dict):
            return _error(
                "ruleset_workbench_unavailable", dependencies.language,
            )
        new_canonical = character.get("ruleset_character")
        build = (
            new_canonical.get("build")
            if isinstance(new_canonical, dict) else None
        )
        raw_to_level = build.get("level") if isinstance(build, dict) else None
        to_level = (
            raw_to_level
            if isinstance(raw_to_level, int) and not isinstance(raw_to_level, bool)
            else 0
        )
        live_policy = (
            dependencies.runtime
            if isinstance(dependencies.runtime, LiveAdvancementTransactionRuntime)
            else None
        )
        if live_policy is not None:
            try:
                live_policy.validate_live_advancement(
                    instance, user_id, to_level,
                )
            except ValueError:
                return _error(
                    "ruleset_workbench_unavailable", dependencies.language,
                )
        revision_after = revision + 1
        character["ruleset_revision"] = revision_after
        result["revision"] = revision_after
        original_log = sheet.get("ruleset_operation_log")
        if "ruleset_operation_log" in character:
            if isinstance(original_log, list):
                character["ruleset_operation_log"] = deepcopy(original_log)
            else:
                character.pop("ruleset_operation_log", None)
        updated = deepcopy(sheet)
        updated.update(deepcopy(character))
        updated["ruleset_revision"] = revision_after
        operations = _operations(sheet)
        operations.append({
            "operation_id": operation_id,
            "plan_id": request.get("plan_id"),
            "request_digest": digest,
            "revision": revision_after,
            "result": deepcopy(result),
        })
        updated["ruleset_workbench_operations"] = operations[
            -_MAX_WORKBENCH_OPERATIONS:
        ]
        before_player = deepcopy(instance.players[user_id])
        before_advancement = (
            live_policy.snapshot_live_advancement(instance)
            if live_policy is not None
            else None
        )
        try:
            if live_policy is not None:
                live_policy.consume_live_advancement(
                    instance, user_id, to_level,
                )
            instance.set_character_sheet(user_id, updated)
            if live_policy is not None:
                live_policy.reconcile_live_advancement(instance, user_id)
            await dependencies.save_game_instance(instance)
        except Exception:
            instance.put_player(user_id, before_player)
            if live_policy is not None:
                live_policy.restore_live_advancement(
                    instance, before_advancement,
                )
            raise
        return envelope


async def commit(
    dependencies: RulesetWorkbenchDependencies, body: Any,
) -> dict[str, Any]:
    request = _body(body)
    if request is None:
        return _error("invalid_request", dependencies.language)
    target = request.get("target")
    if isinstance(target, Mapping):
        kind = target.get("kind")
        if kind == "card":
            card_id = target.get("card_id")
            if isinstance(card_id, str) and card_id.strip():
                return _commit_card(dependencies, request, card_id)
        elif kind == "seat":
            game_key = target.get("game_key")
            user_id = target.get("user_id")
            if (
                isinstance(game_key, str) and game_key.strip()
                and isinstance(user_id, str) and user_id.strip()
            ):
                return await _commit_seat(
                    dependencies, request, game_key, user_id,
                )
    return _runtime_call(
        dependencies, "workbench_commit", request, None,
    )

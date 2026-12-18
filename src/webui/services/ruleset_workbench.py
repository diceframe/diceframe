"""Stateless orchestration for the character workbench protocol.

The route layer resolves the rule template, runtime and authorization inputs
once and hands them over as an explicit dependency bundle.  This module only
resolves card / seat targets and delegates the protocol computation to the
runtime, which owns request validation, result validation and serialization.
It never imports a concrete ruleset package.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager
from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from src.localization.messages import t
from src.webui.ruleset_draft_validation import validate_draft_shape

if TYPE_CHECKING:
    from src.webui.services.character_cards import CharacterCardDependencies

_NS = "webui.services.ruleset_workbench"
_CONTRACT_VERSION = 1


@dataclass(frozen=True)
class RulesetWorkbenchDependencies:
    rule_id: str
    rule_template: dict[str, Any]
    runtime: Any
    cards: CharacterCardDependencies
    get_game_instance: Callable[[str], Any | None]
    save_game_instance: Callable[[Any], Awaitable[None]]
    card_library_allowed: bool
    session_uid: str
    owner_authenticated: bool
    can_modify: Callable[[str, str, str, bool], bool]
    read_cards: Callable[[], list[dict[str, Any]]]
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
) -> dict[str, Any]:
    method = getattr(dependencies.runtime, method_name)
    try:
        if with_target:
            result = method(
                dependencies.rule_template,
                request,
                target_character=target_character,
            )
        else:
            result = method(dependencies.rule_template, request)
    except Exception:
        return _error("ruleset_workbench_unavailable", dependencies.language)
    if not isinstance(result, dict):
        return _error("ruleset_workbench_unavailable", dependencies.language)
    return result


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
    )


def sheet(
    dependencies: RulesetWorkbenchDependencies, body: Any,
) -> dict[str, Any]:
    request = _body(body)
    if request is None:
        return _error("invalid_request", dependencies.language)
    return _runtime_call(
        dependencies, "workbench_sheet", request, with_target=False,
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

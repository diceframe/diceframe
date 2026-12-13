"""Application service for read-only player questions to the AI GM."""

from __future__ import annotations

import copy
import logging
import time
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Literal, Protocol, TypedDict
from uuid import uuid4

from src.commands.kp_questions import MAX_NEGOTIATION_MEMO_CHARS, MAX_NEGOTIATION_TURNS
from src.engine import module_hooks
from src.engine.game_instance import GameState
from src.engine.modules import progression_state
from src.engine.modules.private_channels import (
    increment_round_appeal_count,
    remove_table_talk_exchange,
    round_appeal_count,
)
from src.localization.messages import t

logger = logging.getLogger("trpg")
GameKey = tuple[str, ...]
MAX_ADOPTED_RULINGS_PER_ROUND = 2
MAX_APPEALS_PER_ROUND = 2


class KPQuestionRegistry(Protocol):
    def get(self, game_key: GameKey) -> Any | None: ...
    async def save(self, instance: Any) -> None: ...


KPAnswerer = Callable[..., Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class KPQuestionDependencies:
    registry: KPQuestionRegistry
    parse_game_key: Callable[[str], GameKey]
    answer_question: KPAnswerer | None
    negotiate_question: KPAnswerer | None = None


class KPQuestionResult(TypedDict):
    payload: dict[str, Any]
    status: int


def _result(payload: dict[str, Any], status: int = 200) -> KPQuestionResult:
    return {"payload": payload, "status": status}


async def ask(
    dependencies: KPQuestionDependencies,
    game_key: str,
    actor_uid: str,
    question: str,
    visibility: Literal["private", "party"] = "private",
) -> KPQuestionResult:
    """Answer table talk outside the turn pipeline; persist only party exchanges."""
    parsed_key = dependencies.parse_game_key(game_key)
    instance = dependencies.registry.get(parsed_key)
    if not instance:
        return _result({
            "ok": False,
            "code": "GAME_NOT_FOUND", "error_code": "GAME_NOT_FOUND",
            "error": t("webui.services.kp_questions.game_missing_refresh"),
        }, 404)
    if actor_uid not in instance.players:
        return _result({
            "ok": False,
            "code": "PLAYER_NOT_IN_GAME", "error_code": "PLAYER_NOT_IN_GAME",
            "error": t("webui.services.kp_questions.claim_character_first"),
        }, 403)
    question = str(question or "").strip()
    if not question:
        return _result({
            "ok": False,
            "code": "EMPTY_QUESTION", "error_code": "EMPTY_QUESTION",
            "error": t("webui.services.kp_questions.question_required"),
        }, 400)
    if visibility not in {"private", "party"}:
        return _result({
            "ok": False,
            "code": "INVALID_VISIBILITY", "error_code": "INVALID_VISIBILITY",
            "error": t("webui.services.kp_questions.visibility_invalid"),
        }, 400)
    answerer = dependencies.answer_question
    if answerer is None:
        return _result({
            "ok": False,
            "code": "LLM_NOT_CONFIGURED", "error_code": "LLM_NOT_CONFIGURED",
            "error": t("webui.services.kp_questions.kp_model_unconfigured"),
        }, 503)

    if instance._process_lock.locked():
        return _result({
            "ok": False,
            "code": "GAME_PROCESSING", "error_code": "GAME_PROCESSING",
            "error": t("webui.services.kp_questions.game_advancing"),
        }, 409)

    # Capture one coherent, immutable view while holding the per-game lock.
    # The model request runs after releasing it so Q&A never blocks a round.
    async with instance._process_lock:
        snapshot = instance.__class__.from_dict(copy.deepcopy(instance.to_dict()))

    try:
        generated = await answerer(
            snapshot, actor_uid, question, visibility=visibility,
        )
    except Exception:
        logger.exception("Table-talk question generation failed: game=%s actor=%s", game_key, actor_uid)
        return _result({
            "ok": False,
            "code": "LLM_REQUEST_FAILED", "error_code": "LLM_REQUEST_FAILED",
            "error": t("webui.services.kp_questions.kp_unavailable"),
        }, 502)

    answer = str((generated or {}).get("answer") or "").strip()
    if not answer:
        return _result({
            "ok": False,
            "code": "EMPTY_ANSWER", "error_code": "EMPTY_ANSWER",
            "error": t("webui.services.kp_questions.kp_empty_answer"),
        }, 502)
    if dependencies.registry.get(parsed_key) is not instance:
        return _result({
            "ok": False,
            "code": "GAME_CHANGED", "error_code": "GAME_CHANGED",
            "error": t("webui.services.kp_questions.game_replaced_during_question"),
        }, 409)
    exchange: dict[str, Any] | None = None
    if visibility == "party":
        actor = snapshot.players.get(actor_uid) or {}
        exchange = {
            "id": uuid4().hex,
            "actor_uid": actor_uid,
            "actor_name": str(actor.get("character_name") or actor_uid),
            "question": question,
            "answer": answer,
            "round": progression_state.round_value(snapshot),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "visibility": "party",
        }
        # The LLM call stays outside the lock. Only the small append/save step is
        # serialized, so table talk cannot block or enter the turn pipeline.
        try:
            async with instance.authoritative_write() as entered, instance._process_lock:
                if not entered:
                    return _result({
                        "ok": False,
                        "code": "RUN_READ_ONLY", "error_code": "RUN_READ_ONLY",
                        "error": t("webui.services.kp_questions.run_read_only"),
                    }, 409)
                instance.append_table_talk(exchange)
                try:
                    await dependencies.registry.save(instance)
                except Exception:
                    remove_table_talk_exchange(instance, exchange["id"])
                    raise
        except Exception:
            logger.exception("Public table-talk answer save failed: game=%s actor=%s", game_key, actor_uid)
            return _result({
                "ok": False,
                "code": "TABLE_TALK_SAVE_FAILED", "error_code": "TABLE_TALK_SAVE_FAILED",
                "error": t("webui.services.kp_questions.public_answer_save_failed"),
            }, 500)

    return _result({
        "ok": True,
        "kind": "kp_table_talk",
        "answer": answer,
        "visibility": visibility,
        "exchange": exchange,
        "advanced": False,
        "action_consumed": False,
        "round_number": progression_state.round_value(snapshot),
        "basis": str((generated or {}).get("basis") or "none"),
        "provider_used": str((generated or {}).get("provider_used") or ""),
        "total_tokens": int((generated or {}).get("total_tokens", 0) or 0),
    })


async def negotiate(
    dependencies: KPQuestionDependencies,
    game_key: str,
    actor_uid: str,
    message: str,
    history: list[dict[str, str]] | None = None,
    *,
    topic: str = "",
) -> KPQuestionResult:
    """Run one bounded table-talk negotiation turn without mutating turn state."""
    parsed_key = dependencies.parse_game_key(game_key)
    instance = dependencies.registry.get(parsed_key)
    if not instance:
        return _result({
            "ok": False,
            "code": "GAME_NOT_FOUND", "error_code": "GAME_NOT_FOUND",
            "error": t("webui.services.kp_questions.game_missing_refresh"),
        }, 404)
    if actor_uid not in instance.players:
        return _result({
            "ok": False,
            "code": "PLAYER_NOT_IN_GAME", "error_code": "PLAYER_NOT_IN_GAME",
            "error": t("webui.services.kp_questions.claim_character_first"),
        }, 403)
    clean_message = str(message or "").strip()
    if not clean_message:
        return _result({
            "ok": False,
            "code": "EMPTY_QUESTION", "error_code": "EMPTY_QUESTION",
            "error": t("webui.services.kp_questions.question_required"),
        }, 400)
    prior_player_turns = sum(
        1 for item in (history or [])
        if isinstance(item, dict) and str(item.get("role") or "").strip().lower() == "player"
    )
    if prior_player_turns >= MAX_NEGOTIATION_TURNS:
        return _result({
            "ok": False,
            "code": "negotiation_limit_reached", "error_code": "negotiation_limit_reached",
            "error": t("webui.services.kp_questions.negotiation_limit_reached"),
        }, 400)
    negotiator = dependencies.negotiate_question
    if negotiator is None:
        return _result({
            "ok": False,
            "code": "LLM_NOT_CONFIGURED", "error_code": "LLM_NOT_CONFIGURED",
            "error": t("webui.services.kp_questions.kp_model_unconfigured"),
        }, 503)
    if instance._process_lock.locked():
        return _result({
            "ok": False,
            "code": "GAME_PROCESSING", "error_code": "GAME_PROCESSING",
            "error": t("webui.services.kp_questions.game_advancing"),
        }, 409)

    async with instance._process_lock:
        current_round = progression_state.round_value(instance)
        used_appeals = round_appeal_count(instance, current_round, actor_uid)
        if prior_player_turns == 0 and used_appeals >= MAX_APPEALS_PER_ROUND:
            return _result({
                "ok": False,
                "code": "appeal_round_limit_reached", "error_code": "appeal_round_limit_reached",
                "error": t("webui.services.kp_questions.appeal_round_limit_reached"),
            }, 400)
        snapshot = instance.__class__.from_dict(copy.deepcopy(instance.to_dict()))

    try:
        generated = await negotiator(
            snapshot, actor_uid, clean_message, history or [], topic=topic,
        )
    except Exception:
        logger.exception("Table-talk negotiation failed: game=%s actor=%s", game_key, actor_uid)
        return _result({
            "ok": False,
            "code": "LLM_REQUEST_FAILED", "error_code": "LLM_REQUEST_FAILED",
            "error": t("webui.services.kp_questions.kp_unavailable"),
        }, 502)

    reply = str((generated or {}).get("reply") or "").strip()
    if not reply:
        return _result({
            "ok": False,
            "code": "EMPTY_ANSWER", "error_code": "EMPTY_ANSWER",
            "error": t("webui.services.kp_questions.kp_empty_answer"),
        }, 502)
    if dependencies.registry.get(parsed_key) is not instance:
        return _result({
            "ok": False,
            "code": "GAME_CHANGED", "error_code": "GAME_CHANGED",
            "error": t("webui.services.kp_questions.game_replaced_during_question"),
        }, 409)

    stance = str((generated or {}).get("stance") or "ruling_stands")
    is_multiplayer = len(snapshot.players) > 1
    visibility: Literal["private", "party"] = "party" if is_multiplayer else "private"
    exchange: dict[str, Any] | None = None
    appeals_used_after = used_appeals

    if prior_player_turns == 0 or is_multiplayer:
        actor = snapshot.players.get(actor_uid) or {}
        actor_name = str(actor.get("character_name") or actor_uid)
        language = getattr(snapshot, "language", "zh-CN")
        stance_label = t(f"commands.kp_questions.appeal_stance_labels.{stance}", language)
        exchange_id = uuid4().hex
        if is_multiplayer:
            exchange = {
                "id": exchange_id,
                "kind": "ruling_appeal",
                "actor_uid": actor_uid,
                "actor_name": actor_name,
                "question": t("commands.kp_questions.appeal_table_talk_question", language, message=clean_message[:240]),
                "answer": t(
                    "commands.kp_questions.appeal_table_talk_answer",
                    language,
                    stance_label=stance_label,
                    reply=reply,
                ),
                "stance": stance,
                "round": current_round,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "visibility": "party",
            }
        try:
            async with instance.authoritative_write() as entered, instance._process_lock:
                if not entered:
                    return _result({
                        "ok": False,
                        "code": "RUN_READ_ONLY", "error_code": "RUN_READ_ONLY",
                        "error": t("webui.services.kp_questions.run_read_only"),
                    }, 409)
                incremented = False
                if prior_player_turns == 0:
                    if round_appeal_count(instance, current_round, actor_uid) >= MAX_APPEALS_PER_ROUND:
                        return _result({
                            "ok": False,
                            "code": "appeal_round_limit_reached", "error_code": "appeal_round_limit_reached",
                            "error": t("webui.services.kp_questions.appeal_round_limit_reached"),
                        }, 400)
                    appeals_used_after = increment_round_appeal_count(instance, current_round, actor_uid, 1)
                    incremented = True
                if exchange is not None:
                    instance.append_table_talk(exchange)
                try:
                    await dependencies.registry.save(instance)
                except Exception:
                    if exchange is not None:
                        remove_table_talk_exchange(instance, exchange_id)
                    if incremented:
                        increment_round_appeal_count(instance, current_round, actor_uid, -1)
                    raise
        except Exception:
            logger.exception("Table-talk appeal persistence failed: game=%s actor=%s", game_key, actor_uid)
            return _result({
                "ok": False,
                "code": "TABLE_TALK_SAVE_FAILED", "error_code": "TABLE_TALK_SAVE_FAILED",
                "error": t("webui.services.kp_questions.public_answer_save_failed"),
            }, 500)

    return _result({
        "ok": True,
        "kind": "kp_negotiation",
        "reply": reply,
        "stance": stance,
        "ruling_memo": str((generated or {}).get("ruling_memo") or ""),
        "condition": str((generated or {}).get("condition") or ""),
        "turn_number": int((generated or {}).get("turn_number", 1) or 1),
        "max_turns": int((generated or {}).get("max_turns", MAX_NEGOTIATION_TURNS) or MAX_NEGOTIATION_TURNS),
        "turns_remaining": int((generated or {}).get("turns_remaining", 0) or 0),
        "appeals_used": appeals_used_after,
        "max_appeals": MAX_APPEALS_PER_ROUND,
        "is_multiplayer": is_multiplayer,
        "visibility": visibility,
        "exchange": exchange,
        "round_number": current_round,
        "provider_used": str((generated or {}).get("provider_used") or ""),
        "total_tokens": int((generated or {}).get("total_tokens", 0) or 0),
    })


async def adopt_ruling(
    dependencies: KPQuestionDependencies,
    game_key: str,
    actor_uid: str,
    ruling_memo: str,
    *,
    condition: str = "",
    summary: str = "",
) -> KPQuestionResult:
    """Adopt a negotiated ruling memo into the next round (one-shot GM directive + party transparency)."""
    parsed_key = dependencies.parse_game_key(game_key)
    instance = dependencies.registry.get(parsed_key)
    if not instance:
        return _result({
            "ok": False,
            "code": "GAME_NOT_FOUND", "error_code": "GAME_NOT_FOUND",
            "error": t("webui.services.kp_questions.game_missing_refresh"),
        }, 404)
    if actor_uid not in instance.players:
        return _result({
            "ok": False,
            "code": "PLAYER_NOT_IN_GAME", "error_code": "PLAYER_NOT_IN_GAME",
            "error": t("webui.services.kp_questions.claim_character_first"),
        }, 403)
    clean_memo = str(ruling_memo or "").strip()[:MAX_NEGOTIATION_MEMO_CHARS]
    if not clean_memo:
        return _result({
            "ok": False,
            "code": "ruling_memo_required", "error_code": "ruling_memo_required",
            "error": t("webui.services.kp_questions.ruling_memo_required"),
        }, 400)
    clean_condition = str(condition or "").strip()[:200]
    clean_summary = str(summary or clean_memo).strip()[:160]
    if instance._process_lock.locked():
        return _result({
            "ok": False,
            "code": "GAME_PROCESSING", "error_code": "GAME_PROCESSING",
            "error": t("webui.services.kp_questions.game_advancing"),
        }, 409)

    actor = instance.players.get(actor_uid) or {}
    actor_name = str(actor.get("character_name") or actor_uid)
    language = getattr(instance, "language", "zh-CN")
    condition_part = (
        t("commands.kp_questions.ruling_condition_suffix", language, condition=clean_condition)
        if clean_condition
        else ""
    )
    directive_id = uuid4().hex
    exchange_id = uuid4().hex

    try:
        async with instance.authoritative_write() as entered, instance._process_lock:
            if not entered:
                return _result({
                    "ok": False,
                    "code": "RUN_READ_ONLY", "error_code": "RUN_READ_ONLY",
                    "error": t("webui.services.kp_questions.run_read_only"),
                }, 409)
            current_round = progression_state.round_value(instance)
            target_round = current_round
            if instance.state != GameState.ACTIVE_ACTION:
                target_round += 1

            # Enforce per-round adoption cap per player via persisted party table-talk records
            existing_talk = module_hooks.read(instance, module_hooks.TABLE_TALK) or []
            adopted_this_round = sum(
                1 for item in existing_talk
                if isinstance(item, dict)
                and item.get("kind") == "negotiation_ruling"
                and item.get("actor_uid") == actor_uid
                and int(item.get("target_round", item.get("round", -1)) or -1) == target_round
            )
            if adopted_this_round >= MAX_ADOPTED_RULINGS_PER_ROUND:
                return _result({
                    "ok": False,
                    "code": "ruling_round_limit_reached", "error_code": "ruling_round_limit_reached",
                    "error": t("webui.services.kp_questions.ruling_round_limit_reached"),
                }, 400)

            directive_text = t(
                "commands.kp_questions.ruling_directive_text",
                language,
                actor_name=actor_name,
                ruling_memo=clean_memo,
                condition_part=condition_part,
            )
            exchange = {
                "id": exchange_id,
                "kind": "negotiation_ruling",
                "actor_uid": actor_uid,
                "actor_name": actor_name,
                "question": t("commands.kp_questions.ruling_table_talk_question", language, summary=clean_summary),
                "answer": t(
                    "commands.kp_questions.ruling_table_talk_answer",
                    language,
                    ruling_memo=clean_memo,
                    condition_part=condition_part,
                ),
                "ruling_memo": clean_memo,
                "condition": clean_condition,
                "round": current_round,
                "target_round": target_round,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "visibility": "party",
            }
            instance.add_gm_directive({
                "id": directive_id,
                "text": directive_text,
                "created_at": time.time(),
                "target_round": target_round,
                "source": "kp_negotiation",
                "actor_uid": actor_uid,
            })
            instance.append_table_talk(exchange)
            try:
                await dependencies.registry.save(instance)
            except Exception:
                remove_table_talk_exchange(instance, exchange_id)
                instance.consume_gm_directives({directive_id})
                raise
    except Exception:
        logger.exception("Table-talk ruling adopt failed: game=%s actor=%s", game_key, actor_uid)
        return _result({
            "ok": False,
            "code": "ruling_save_failed", "error_code": "ruling_save_failed",
            "error": t("webui.services.kp_questions.ruling_save_failed"),
        }, 500)

    return _result({
        "ok": True,
        "kind": "kp_negotiation_ruling",
        "directive_id": directive_id,
        "target_round": target_round,
        "ruling_memo": clean_memo,
        "condition": clean_condition,
        "visibility": "party",
        "exchange": exchange,
    })


class KPQuestionService:
    """Read-only KP questions + bounded table-talk negotiation with transparent party rulings."""

    def __init__(self, dependencies: KPQuestionDependencies) -> None:
        self._dependencies = dependencies

    async def ask(
        self,
        game_key: str,
        actor_uid: str,
        question: str,
        visibility: Literal["private", "party"] = "private",
    ) -> KPQuestionResult:
        return await ask(
            self._dependencies, game_key, actor_uid, question, visibility,
        )

    async def negotiate(
        self,
        game_key: str,
        actor_uid: str,
        message: str,
        history: list[dict[str, str]] | None = None,
        *,
        topic: str = "",
    ) -> KPQuestionResult:
        return await negotiate(
            self._dependencies, game_key, actor_uid, message, history, topic=topic,
        )

    async def adopt_ruling(
        self,
        game_key: str,
        actor_uid: str,
        ruling_memo: str,
        *,
        condition: str = "",
        summary: str = "",
    ) -> KPQuestionResult:
        return await adopt_ruling(
            self._dependencies,
            game_key,
            actor_uid,
            ruling_memo,
            condition=condition,
            summary=summary,
        )

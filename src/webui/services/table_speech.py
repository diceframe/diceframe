"""Application service for spoken lines at the table.

A spoken line is neither an action nor a question: it changes no mechanics and
reads no snapshot, so it does not need the round lock's *consistency* guarantee
the way ``kp_questions.ask`` does. It only needs the same write gate every other
writer uses.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Protocol, TypedDict
from uuid import uuid4

from src.engine import table_speech
from src.engine.modules import progression_state
from src.engine.modules.private_channels import (
    append_utterance,
    remove_utterance,
    utterances,
)
from src.webui.errors import error_payload

logger = logging.getLogger("trpg")
GameKey = tuple[str, ...]
NS = "webui.services.table_speech"


class SpeechRegistry(Protocol):
    def get(self, game_key: GameKey) -> Any | None: ...
    async def save(self, instance: Any) -> None: ...


@dataclass(frozen=True)
class SpeechDependencies:
    registry: SpeechRegistry
    parse_game_key: Callable[[str], GameKey]


class SpeechResult(TypedDict):
    payload: dict[str, Any]
    status: int


def _result(payload: dict[str, Any], status: int = 200) -> SpeechResult:
    return {"payload": payload, "status": status}


def _error(code: str, status: int, **params: object) -> SpeechResult:
    return _result(error_payload(f"{NS}.{code}", **params), status)


async def say(
    dependencies: SpeechDependencies,
    game_key: str,
    actor_uid: str,
    text: str,
    mode: str = table_speech.MODE_IN_CHARACTER,
    audience: str = table_speech.AUDIENCE_TABLE,
) -> SpeechResult:
    """Record one spoken line; never resolves, advances or consumes anything."""
    parsed_key = dependencies.parse_game_key(game_key)
    instance = dependencies.registry.get(parsed_key)
    if not instance:
        return _error("game_missing", 404)
    if actor_uid not in instance.players:
        return _error("player_not_in_game", 403)

    max_chars = table_speech.MAX_SPEECH_CHARS
    fields, code = table_speech.normalize(
        text, mode, audience, players=instance.players, max_chars=max_chars,
    )
    if code:
        # The limit is part of the message, so the client never has to guess it.
        return _error(code, 400, max_chars=max_chars)

    actor = instance.players.get(actor_uid) or {}

    def build() -> dict[str, Any]:
        # Built under the write gate: ``round_value`` materializes the
        # progression slot when it is absent, and speech must not create module
        # state outside the same lock every other writer takes.
        return {
            "id": uuid4().hex,
            "actor_uid": actor_uid,
            "actor_name": str(actor.get("character_name") or actor_uid),
            "text": fields["text"],
            "mode": fields["mode"],
            "audience": fields["audience"],
            "round": progression_state.round_value(instance),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

    # A line spoken while a round is generating must not be dropped, but it also
    # must not drag the half-built round onto disk: persist it through that
    # round's own commit instead of saving here. The only loss window is a hard
    # kill between the two, which is cheaper than a mid-judgment save.
    if instance._process_lock.locked():
        async with instance.authoritative_write() as entered, instance._lock:
            if not entered:
                return _error("run_read_only", 409)
            utterance = build()
            append_utterance(instance, utterance)
    else:
        try:
            async with instance.authoritative_write() as entered, instance._process_lock, instance._lock:
                if not entered:
                    return _error("run_read_only", 409)
                utterance = build()
                append_utterance(instance, utterance)
                try:
                    await dependencies.registry.save(instance)
                except Exception:
                    remove_utterance(instance, utterance["id"])
                    raise
        except Exception:
            logger.exception(
                "Table speech save failed: game=%s actor=%s", game_key, actor_uid,
            )
            return _error("save_failed", 500)

    return _result({
        "ok": True,
        "kind": "table_speech",
        "utterance": utterance,
        "round_number": utterance["round"],
        # Always false, and asserted by the client contract: saying something is
        # not an action. Kept explicit so no caller has to infer it.
        "action_consumed": False,
        "advanced": False,
    })


async def list_speech(
    dependencies: SpeechDependencies,
    game_key: str,
    viewer_uid: str,
    *,
    is_gm: bool = False,
) -> SpeechResult:
    """Read every line this viewer may see, oldest first."""
    parsed_key = dependencies.parse_game_key(game_key)
    instance = dependencies.registry.get(parsed_key)
    if not instance:
        return _error("game_missing", 404)
    # A human GM may have no seat of their own, but they still host the table and
    # have to read what was said at it.
    if viewer_uid not in instance.players and not is_gm:
        return _error("player_not_in_game", 403)
    visible = [
        dict(item) for item in utterances(instance)
        if table_speech.visible_to(item, viewer_uid, is_gm=is_gm)
    ]
    return _result({"ok": True, "kind": "table_speech", "utterances": visible})


class TableSpeechService:
    """Explicit-dependency facade for the spoken-line endpoints."""

    def __init__(self, dependencies: SpeechDependencies) -> None:
        self._dependencies = dependencies

    async def say(
        self,
        game_key: str,
        actor_uid: str,
        text: str,
        mode: str = table_speech.MODE_IN_CHARACTER,
        audience: str = table_speech.AUDIENCE_TABLE,
    ) -> SpeechResult:
        return await say(
            self._dependencies, game_key, actor_uid, text, mode, audience,
        )

    async def list_speech(
        self, game_key: str, viewer_uid: str, *, is_gm: bool = False,
    ) -> SpeechResult:
        return await list_speech(
            self._dependencies, game_key, viewer_uid, is_gm=is_gm,
        )

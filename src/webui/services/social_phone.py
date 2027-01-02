"""In-game social phone service (1v1 DMs, moments feed, schedules).

Uses explicit ``SocialPhoneDependencies`` (no WebAPI service locator) and
strictly honors ``instance.language`` for single-language LLM calls.
Affection adjustments always flow through ``settle_affection`` so rule caps
and invariants remain authoritative.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import inspect
import json
import logging
from pathlib import Path
import re
from typing import Any, Callable

from src.commands.affection_effects import settle_affection
from src.engine.language import normalize_language
from src.engine.module_state import ModuleStateError
from src.engine.modules import affection, progression_state, social_phone as phone_mod
from src.imagegen.contracts import ImageGenerationRequest, ImageReference, game_image_owner_id
from src.localization.messages import t
from src.webui.errors import error_payload

logger = logging.getLogger("trpg")

_CODE_FENCE_RE = re.compile(r"^```(?:json|[a-zA-Z]*)?\s*|\s*```$", re.MULTILINE)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^\d{1,2}:\d{2}$")


@dataclass(frozen=True)
class SocialPhoneDependencies:
    get_instance: Callable[[str], Any | None]
    save_instance: Callable[[Any], Any]
    get_llm_client: Callable[[], Any | None] = lambda: None
    llm_configuration_error: Callable[[str], dict[str, Any] | None] = lambda _lang="": None
    load_rule_for_game: Callable[[Any], Any | None] = lambda _inst: None
    imagegen: Any | None = None
    avatar_file: Callable[[str], Path | None] | None = None
    standing_portrait_file: Callable[[str], Path | None] | None = None


async def _maybe_await(result: Any) -> Any:
    if inspect.isawaitable(result):
        return await result
    return result


def _game_language(instance: Any) -> str:
    raw = str(getattr(instance, "language", "") or "").strip()
    return normalize_language(raw) if raw else normalize_language("")


def _strip_fences(text: str) -> str:
    return _CODE_FENCE_RE.sub("", str(text or "")).strip()


def _parse_json_object(raw: str) -> dict[str, Any] | None:
    cleaned = _strip_fences(raw)
    if not cleaned:
        return None
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            return parsed if isinstance(parsed, dict) else None
        except ValueError:
            return None
    return None


def _extract_llm_text(response: Any) -> str:
    if isinstance(response, str):
        return response
    if response is None:
        return ""
    for attr in ("content", "narration", "text"):
        value = getattr(response, attr, None)
        if isinstance(value, str) and value.strip():
            return value
    if isinstance(response, dict):
        for key in ("content", "narration", "text"):
            value = response.get(key)
            if isinstance(value, str) and value.strip():
                return value
    return ""


def _npc_map(instance: Any) -> dict[str, dict[str, Any]]:
    raw = getattr(instance, "npcs", None)
    if not isinstance(raw, dict):
        return {}
    return {str(k): v for k, v in raw.items() if isinstance(v, dict)}


def _npc_display_name(npc_key: str, npc: dict[str, Any]) -> str:
    return str(npc.get("name") or npc.get("display_name") or npc_key).strip() or npc_key


def _npc_persona(npc: dict[str, Any]) -> str:
    for key in ("persona", "description", "personality", "background", "notes"):
        val = str(npc.get(key) or "").strip()
        if val:
            return val[:600]
    return ""


def _recent_story_excerpt(instance: Any, max_rounds: int = 3) -> str:
    log = getattr(instance, "log", None)
    if not isinstance(log, list) or not log:
        return ""
    chunks: list[str] = []
    for entry in log[-max_rounds:]:
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("gm_response") or entry.get("narration") or "").strip()
        if text:
            chunks.append(text[:300])
    return "\n".join(chunks)[:1000]


def _player_display_name(instance: Any, actor_uid: str, actor_name: str, language: str) -> str:
    clean = str(actor_name or "").strip()
    if clean:
        return clean
    players = getattr(instance, "players", None)
    if isinstance(players, dict) and actor_uid:
        player = players.get(actor_uid)
        if isinstance(player, dict):
            name = str(player.get("name") or player.get("character_name") or "").strip()
            if name:
                return name
        elif player is not None:
            name = str(getattr(player, "name", "") or "").strip()
            if name:
                return name
    return t("webui.services.social_phone.default_player_name", language)


def _in_game_time_label(instance: Any) -> str:
    round_num = progression_state.round_value(instance)
    return f"R{round_num}" if round_num else ""


def _affection_config(deps: SocialPhoneDependencies, instance: Any) -> Any:
    try:
        rule = deps.load_rule_for_game(instance)
    except Exception:
        return None
    if rule is None:
        return None
    return getattr(rule, "affection", None)


def _build_contacts(instance: Any, state: dict[str, Any]) -> list[dict[str, Any]]:
    npcs = _npc_map(instance)
    try:
        scores = affection.scores(instance)
    except ModuleStateError:
        scores = {}
    threads = state.get("threads") or {}
    contacts: list[dict[str, Any]] = []
    for npc_key, npc in npcs.items():
        history = threads.get(npc_key) or []
        last_msg = history[-1] if history else None
        contacts.append({
            "npc_key": npc_key,
            "name": _npc_display_name(npc_key, npc),
            "persona": _npc_persona(npc),
            "portrait": npc.get("portrait"),
            "standing_portrait": npc.get("standing_portrait"),
            "affection": scores.get(npc_key, 0),
            "last_message": last_msg,
            "message_count": len(history),
        })
    return contacts


def _normalize_time(value: str) -> str:
    text = str(value or "").strip()
    match = re.match(r"^(\d{1,2}):(\d{2})$", text)
    if not match:
        return ""
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return ""
    return f"{hour:02d}:{minute:02d}"


def _parse_schedule_lines(raw_text: str) -> list[dict[str, Any]]:
    """Parse pipe-delimited schedule lines inspired by calendar-engine.ts.

    Supports both:
    - ``YYYY-MM-DD|day_label|start_time|end_time|location|emoji|title``
    - ``day_label|start_time|end_time|location|emoji|title``
    - ``day_label|start_time|end_time|location|title``
    """
    cleaned = _strip_fences(raw_text)
    items: list[dict[str, Any]] = []
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        line = re.sub(r"^[-*]\s*", "", line)
        line = re.sub(r"^\d+[.)]\s*", "", line)
        if "|" not in line:
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 5:
            continue

        idx = 0
        if _DATE_RE.match(parts[0]) and len(parts) >= 6:
            day_label = parts[1] or parts[0]
            idx = 2
        else:
            day_label = parts[0]
            idx = 1

        if idx + 2 >= len(parts):
            continue
        start_time = _normalize_time(parts[idx])
        end_time = _normalize_time(parts[idx + 1])
        if not start_time or not end_time:
            continue
        location = parts[idx + 2]
        if location == "-":
            location = ""

        rest = parts[idx + 3 :]
        if not rest:
            continue
        emoji = ""
        title = ""
        if len(rest) >= 2 and 0 < len(rest[0]) <= 3 and not rest[0].isascii():
            emoji = rest[0]
            title = "|".join(rest[1:]).strip()
        else:
            title = "|".join(rest).strip()
        if not title:
            continue

        items.append({
            "day_label": day_label,
            "start_time": start_time,
            "end_time": end_time,
            "location": location,
            "emoji": emoji,
            "title": title,
            "manual_locked": False,
        })
    return items


def _load_npc_reference(
    deps: SocialPhoneDependencies,
    npc: dict[str, Any],
    npc_key: str,
) -> ImageReference | None:
    standing = npc.get("standing_portrait")
    if isinstance(standing, dict) and standing.get("kind") == "upload" and deps.standing_portrait_file:
        asset_id = str(standing.get("asset_id") or "")
        path = deps.standing_portrait_file(asset_id)
        if path is not None and path.is_file():
            try:
                content = path.read_bytes()
                if content:
                    return ImageReference(
                        character_id=npc_key,
                        content=content,
                        content_type="image/webp",
                        file_name=f"{npc_key}.webp",
                    )
            except OSError:
                pass
    portrait = npc.get("portrait")
    if isinstance(portrait, dict) and portrait.get("kind") == "upload" and deps.avatar_file:
        asset_id = str(portrait.get("asset_id") or "")
        path = deps.avatar_file(asset_id)
        if path is not None and path.is_file():
            try:
                content = path.read_bytes()
                if content:
                    return ImageReference(
                        character_id=npc_key,
                        content=content,
                        content_type="image/webp",
                        file_name=f"{npc_key}.webp",
                    )
            except OSError:
                pass
    return None


async def _call_llm(
    deps: SocialPhoneDependencies,
    language: str,
    *,
    system_prompt: str,
    user_message: str,
    max_tokens: int = 800,
) -> str:
    client = deps.get_llm_client()
    if client is None:
        raise RuntimeError(t("webui.services.social_phone.llm_unavailable"))
    cfg_error = deps.llm_configuration_error(language)
    if cfg_error:
        raise RuntimeError(str(cfg_error.get("error") or t("webui.services.social_phone.llm_unavailable")))
    response = await client.call(
        system_prompt=system_prompt,
        user_message=user_message,
        temperature=0.75,
        max_tokens=max_tokens,
    )
    return _extract_llm_text(response)


def get_phone_view(deps: SocialPhoneDependencies, game_key: str, uid: str = "") -> dict[str, Any]:
    instance = deps.get_instance(game_key)
    if instance is None:
        return error_payload("webui.services.social_phone.game_not_found", code="game_not_found")
    try:
        state = phone_mod.snapshot(instance, uid)
    except ModuleStateError:
        return error_payload("webui.services.social_phone.schema_unsupported")
    contacts = _build_contacts(instance, state)
    moments = list(reversed(state.get("moments") or []))
    return {
        "ok": True,
        "enabled": state["enabled"],
        "unread_count": state["unread_count"],
        "contacts": contacts,
        "threads": state["threads"],
        "moments": moments,
        "schedule": state["schedule"],
    }


def mark_phone_read(deps: SocialPhoneDependencies, game_key: str, uid: str = "") -> dict[str, Any]:
    instance = deps.get_instance(game_key)
    if instance is None:
        return error_payload("webui.services.social_phone.game_not_found", code="game_not_found")
    try:
        phone_mod.mark_read(instance, uid)
    except ModuleStateError:
        return error_payload("webui.services.social_phone.schema_unsupported")
    save_res = deps.save_instance(instance)
    if inspect.isawaitable(save_res):
        # Caller in async routes should prefer mark_phone_read_async.
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(save_res)
        except RuntimeError:
            asyncio.run(save_res)
    return {"ok": True, "unread_count": 0}


async def mark_phone_read_async(deps: SocialPhoneDependencies, game_key: str, uid: str = "") -> dict[str, Any]:
    instance = deps.get_instance(game_key)
    if instance is None:
        return error_payload("webui.services.social_phone.game_not_found", code="game_not_found")
    try:
        phone_mod.mark_read(instance, uid)
    except ModuleStateError:
        return error_payload("webui.services.social_phone.schema_unsupported")
    await _maybe_await(deps.save_instance(instance))
    return {"ok": True, "unread_count": 0}


async def send_dm(
    deps: SocialPhoneDependencies,
    game_key: str,
    npc_key: str,
    text: str,
    *,
    actor_uid: str = "",
    actor_name: str = "",
) -> dict[str, Any]:
    instance = deps.get_instance(game_key)
    if instance is None:
        return error_payload("webui.services.social_phone.game_not_found", code="game_not_found")
    npcs = _npc_map(instance)
    npc = npcs.get(npc_key)
    if npc is None:
        return error_payload("webui.services.social_phone.npc_not_found")
    clean_text = str(text or "").strip()
    if not clean_text:
        return error_payload("webui.services.social_phone.text_empty")
    try:
        phone_mod.require_writable(instance)
    except ModuleStateError:
        return error_payload("webui.services.social_phone.schema_unsupported")

    language = _game_language(instance)
    time_label = _in_game_time_label(instance)
    player_msg = phone_mod.append_dm(
        instance,
        npc_key,
        sender="player", uid=actor_uid,
        text=clean_text,
        in_game_time=time_label,
        increment_unread=False,
    )

    npc_name = _npc_display_name(npc_key, npc)
    player_name = _player_display_name(instance, actor_uid, actor_name, language)
    current_score = affection.score(instance, npc_key)
    system_prompt = t(
        "webui.services.social_phone.prompt_dm_system",
        language,
        npc_name=npc_name,
        persona=_npc_persona(npc) or npc_name,
        affection=current_score if current_score is not None else 0,
        recent_story=_recent_story_excerpt(instance) or "-",
    )
    user_message = t(
        "webui.services.social_phone.prompt_dm_user",
        language,
        player_name=player_name,
        message=clean_text,
    )

    bubbles: list[dict[str, str]] = []
    affection_proposal: list[dict[str, Any]] = []
    try:
        raw = await _call_llm(
            deps, language, system_prompt=system_prompt, user_message=user_message, max_tokens=600,
        )
        parsed = _parse_json_object(raw)
        if parsed and isinstance(parsed.get("messages"), list):
            for entry in parsed["messages"][:3]:
                if isinstance(entry, dict):
                    msg_text = str(entry.get("text") or "").strip()
                    if msg_text:
                        bubbles.append({
                            "text": msg_text,
                            "emotion": str(entry.get("emotion") or "neutral").strip().lower(),
                        })
                elif isinstance(entry, str) and entry.strip():
                    bubbles.append({"text": entry.strip(), "emotion": "neutral"})
            raw_delta = parsed.get("affection_delta")
            if raw_delta is not None and raw_delta != 0:
                affection_proposal.append({
                    "subject": npc_key,
                    "delta": raw_delta,
                    "reason": str(parsed.get("affection_reason") or "").strip(),
                })
        elif raw.strip():
            bubbles.append({"text": raw.strip()[:600], "emotion": "neutral"})
    except Exception as exc:
        logger.warning("social_phone DM LLM failed: %s", exc)
        await _maybe_await(deps.save_instance(instance))
        return error_payload("webui.services.social_phone.llm_failed", reason=str(exc))

    if not bubbles:
        bubbles.append({
            "text": t("webui.services.social_phone.default_dm_fallback", language),
            "emotion": "neutral",
        })

    reply_messages = [
        phone_mod.append_dm(
            instance,
            npc_key,
            sender="npc", uid=actor_uid,
            text=bubble["text"],
            emotion=bubble["emotion"],
            in_game_time=time_label,
            increment_unread=True,
        )
        for bubble in bubbles
    ]

    affection_applied = settle_affection(
        instance, affection_proposal, _affection_config(deps, instance),
    )
    await _maybe_await(deps.save_instance(instance))
    return {
        "ok": True,
        "player_message": player_msg,
        "replies": reply_messages,
        "affection_changes": affection_applied,
        "unread_count": phone_mod.unread_count(instance, actor_uid),
    }


async def create_player_moment(
    deps: SocialPhoneDependencies,
    game_key: str,
    *,
    content: str,
    location: str = "",
    photo_data: str = "",
    actor_uid: str = "",
    actor_name: str = "",
) -> dict[str, Any]:
    instance = deps.get_instance(game_key)
    if instance is None:
        return error_payload("webui.services.social_phone.game_not_found", code="game_not_found")
    clean_content = str(content or "").strip()
    if not clean_content:
        return error_payload("webui.services.social_phone.content_empty")
    try:
        phone_mod.require_writable(instance)
    except ModuleStateError:
        return error_payload("webui.services.social_phone.schema_unsupported")

    language = _game_language(instance)
    player_id = str(actor_uid or getattr(instance, "gm_uid", "") or "player").strip()
    player_name = _player_display_name(instance, player_id, actor_name, language)
    post = phone_mod.add_moment(
        instance,
        author_type="player",
        author_id=player_id,
        author_name=player_name,
        content=clean_content,
        location=location,
        photo_description=str(photo_data or "").strip() if photo_data and not photo_data.startswith("data:") else "",
        photo_asset_id=None,
        round_created=progression_state.round_value(instance),
        increment_unread=False,
    )

    reactions: list[dict[str, Any]] = []
    npcs = list(_npc_map(instance).items())[:2]
    if npcs and deps.get_llm_client() is not None and not deps.llm_configuration_error(language):
        for npc_key, npc in npcs:
            npc_name = _npc_display_name(npc_key, npc)
            system_prompt = t(
                "webui.services.social_phone.prompt_moment_react_system",
                language,
                npc_name=npc_name,
                player_name=player_name,
                persona=_npc_persona(npc) or npc_name,
                affection=affection.score(instance, npc_key) or 0,
            )
            user_message = t(
                "webui.services.social_phone.prompt_moment_react_user",
                language,
                content=clean_content,
                location=str(location or "").strip() or "-",
            )
            try:
                raw = await _call_llm(
                    deps, language, system_prompt=system_prompt, user_message=user_message, max_tokens=240,
                )
                parsed = _parse_json_object(raw) or {}
                liked = bool(parsed.get("like", False))
                comment_text = str(parsed.get("comment") or "").strip()
                if liked:
                    phone_mod.toggle_like(
                        instance, post["id"],
                        author_type="npc", author_id=npc_key, author_name=npc_name,
                    )
                if comment_text:
                    comment = phone_mod.add_comment(
                        instance, post["id"],
                        author_type="npc", author_id=npc_key, author_name=npc_name,
                        content=comment_text, increment_unread=True,
                    )
                    reactions.append({"npc_key": npc_key, "liked": liked, "comment": comment})
                elif liked:
                    reactions.append({"npc_key": npc_key, "liked": True, "comment": None})
            except Exception as exc:
                logger.warning("social_phone moment reaction failed for %s: %s", npc_key, exc)

    updated_post = phone_mod.find_moment(instance, post["id"]) or post
    await _maybe_await(deps.save_instance(instance))
    return {
        "ok": True,
        "post": updated_post,
        "reactions": reactions,
        "unread_count": phone_mod.unread_count(instance),
    }


async def generate_npc_moment(
    deps: SocialPhoneDependencies,
    game_key: str,
    *,
    npc_key: str = "",
) -> dict[str, Any]:
    instance = deps.get_instance(game_key)
    if instance is None:
        return error_payload("webui.services.social_phone.game_not_found", code="game_not_found")
    npcs = _npc_map(instance)
    if not npcs:
        return error_payload("webui.services.social_phone.npc_not_found")
    selected_key = str(npc_key or "").strip()
    if selected_key:
        if selected_key not in npcs:
            return error_payload("webui.services.social_phone.npc_not_found")
    else:
        selected_key = next(iter(npcs))
    npc = npcs[selected_key]
    try:
        phone_mod.require_writable(instance)
    except ModuleStateError:
        return error_payload("webui.services.social_phone.schema_unsupported")

    language = _game_language(instance)
    npc_name = _npc_display_name(selected_key, npc)
    system_prompt = t(
        "webui.services.social_phone.prompt_moment_npc_system",
        language,
        npc_name=npc_name,
        persona=_npc_persona(npc) or npc_name,
        affection=affection.score(instance, selected_key) or 0,
        recent_story=_recent_story_excerpt(instance) or "-",
    )
    user_message = t("webui.services.social_phone.prompt_moment_npc_user", language)
    try:
        raw = await _call_llm(
            deps, language, system_prompt=system_prompt, user_message=user_message, max_tokens=400,
        )
    except Exception as exc:
        return error_payload("webui.services.social_phone.llm_failed", reason=str(exc))

    parsed = _parse_json_object(raw)
    if parsed:
        content = str(parsed.get("content") or "").strip()
        location = str(parsed.get("location") or "").strip()
        photo_desc = str(parsed.get("photo_description") or "").strip()
    else:
        content = raw.strip()[:600]
        location = ""
        photo_desc = ""
    if not content:
        return error_payload("webui.services.social_phone.content_empty")

    post = phone_mod.add_moment(
        instance,
        author_type="npc",
        author_id=selected_key,
        author_name=npc_name,
        content=content,
        location=location,
        photo_description=photo_desc,
        photo_asset_id=None,
        photo_use_reference=True,
        round_created=progression_state.round_value(instance),
        increment_unread=True,
    )
    await _maybe_await(deps.save_instance(instance))
    return {"ok": True, "post": post, "unread_count": phone_mod.unread_count(instance)}


async def toggle_moment_like(
    deps: SocialPhoneDependencies,
    game_key: str,
    post_id: str,
    *,
    actor_uid: str = "",
    actor_name: str = "",
) -> dict[str, Any]:
    instance = deps.get_instance(game_key)
    if instance is None:
        return error_payload("webui.services.social_phone.game_not_found", code="game_not_found")
    language = _game_language(instance)
    player_id = str(actor_uid or getattr(instance, "gm_uid", "") or "player").strip()
    player_name = _player_display_name(instance, player_id, actor_name, language)
    try:
        post, liked = phone_mod.toggle_like(
            instance, post_id,
            author_type="player", author_id=player_id, author_name=player_name,
        )
    except ModuleStateError:
        return error_payload("webui.services.social_phone.schema_unsupported")
    except KeyError:
        return error_payload("webui.services.social_phone.moment_not_found")
    await _maybe_await(deps.save_instance(instance))
    return {"ok": True, "post": post, "liked": liked}


async def add_moment_comment(
    deps: SocialPhoneDependencies,
    game_key: str,
    post_id: str,
    content: str,
    *,
    reply_to_id: str | None = None,
    actor_uid: str = "",
    actor_name: str = "",
) -> dict[str, Any]:
    instance = deps.get_instance(game_key)
    if instance is None:
        return error_payload("webui.services.social_phone.game_not_found", code="game_not_found")
    clean_content = str(content or "").strip()
    if not clean_content:
        return error_payload("webui.services.social_phone.comment_empty")
    language = _game_language(instance)
    player_id = str(actor_uid or getattr(instance, "gm_uid", "") or "player").strip()
    player_name = _player_display_name(instance, player_id, actor_name, language)
    try:
        post = phone_mod.find_moment(instance, post_id)
        if post is None:
            return error_payload("webui.services.social_phone.moment_not_found")
        comment = phone_mod.add_comment(
            instance,
            post_id,
            author_type="player",
            author_id=player_id,
            author_name=player_name,
            content=clean_content,
            reply_to_id=reply_to_id,
            increment_unread=False,
        )
    except ModuleStateError:
        return error_payload("webui.services.social_phone.schema_unsupported")
    except KeyError:
        return error_payload("webui.services.social_phone.moment_not_found")

    reply_comment = None
    if post.get("author_type") == "npc":
        npc_key = str(post.get("author_id") or "")
        npc = _npc_map(instance).get(npc_key)
        if npc is not None and deps.get_llm_client() is not None and not deps.llm_configuration_error(language):
            npc_name = _npc_display_name(npc_key, npc)
            system_prompt = t(
                "webui.services.social_phone.prompt_comment_reply_system",
                language,
                npc_name=npc_name,
                player_name=player_name,
                persona=_npc_persona(npc) or npc_name,
                affection=affection.score(instance, npc_key) or 0,
            )
            user_message = t(
                "webui.services.social_phone.prompt_comment_reply_user",
                language,
                post_content=str(post.get("content") or ""),
                player_name=player_name,
                comment=clean_content,
            )
            try:
                raw = await _call_llm(
                    deps, language, system_prompt=system_prompt, user_message=user_message, max_tokens=240,
                )
                parsed = _parse_json_object(raw)
                reply_text = str((parsed or {}).get("content") or "").strip() if parsed else raw.strip()[:400]
                if reply_text:
                    reply_comment = phone_mod.add_comment(
                        instance,
                        post_id,
                        author_type="npc",
                        author_id=npc_key,
                        author_name=npc_name,
                        content=reply_text,
                        reply_to_id=comment["id"],
                        increment_unread=True,
                    )
            except Exception as exc:
                logger.warning("social_phone comment reply failed: %s", exc)

    updated_post = phone_mod.find_moment(instance, post_id) or post
    await _maybe_await(deps.save_instance(instance))
    return {
        "ok": True,
        "comment": comment,
        "reply": reply_comment,
        "post": updated_post,
        "unread_count": phone_mod.unread_count(instance),
    }


async def generate_moment_photo(
    deps: SocialPhoneDependencies,
    game_key: str,
    post_id: str,
) -> dict[str, Any]:
    instance = deps.get_instance(game_key)
    if instance is None:
        return error_payload("webui.services.social_phone.game_not_found", code="game_not_found")
    if deps.imagegen is None or not getattr(deps.imagegen, "available", False):
        return error_payload("webui.services.social_phone.imagegen_unavailable")
    try:
        post = phone_mod.find_moment(instance, post_id)
    except ModuleStateError:
        return error_payload("webui.services.social_phone.schema_unsupported")
    if post is None:
        return error_payload("webui.services.social_phone.moment_not_found")
    photo_desc = str(post.get("photo_description") or "").strip()
    if not photo_desc:
        return error_payload("webui.services.social_phone.photo_desc_empty")

    refs: tuple[ImageReference, ...] = ()
    context: dict[str, Any] = {"manual": True, "moment_post_id": post_id}
    if post.get("photo_use_reference") and post.get("author_type") == "npc":
        npc_key = str(post.get("author_id") or "")
        npc = _npc_map(instance).get(npc_key)
        if npc is not None:
            ref = _load_npc_reference(deps, npc, npc_key)
            if ref is not None:
                refs = (ref,)
                context["avatar_reference_names"] = {npc_key: _npc_display_name(npc_key, npc)}

    request = ImageGenerationRequest(
        prompt=photo_desc,
        purpose="scene",
        owner_type="game",
        owner_id=game_image_owner_id(getattr(instance, "game_key", game_key)),
        context=context,
        reference_images=refs,
    )
    try:
        result = await deps.imagegen.generate(request)
    except Exception as exc:
        return error_payload("webui.services.social_phone.photo_failed", reason=str(exc))

    updated_post = phone_mod.set_moment_photo(instance, post_id, result.asset_id)
    await _maybe_await(deps.save_instance(instance))
    return {
        "ok": True,
        "post": updated_post,
        "photo_asset_id": result.asset_id,
        "generation_id": result.generation_id,
    }


async def generate_npc_schedule(
    deps: SocialPhoneDependencies,
    game_key: str,
    npc_key: str,
) -> dict[str, Any]:
    instance = deps.get_instance(game_key)
    if instance is None:
        return error_payload("webui.services.social_phone.game_not_found", code="game_not_found")
    npc = _npc_map(instance).get(npc_key)
    if npc is None:
        return error_payload("webui.services.social_phone.npc_not_found")
    try:
        state = phone_mod.snapshot(instance)
    except ModuleStateError:
        return error_payload("webui.services.social_phone.schema_unsupported")

    locked_items = [
        item for item in (state.get("schedule", {}).get(npc_key) or [])
        if isinstance(item, dict) and item.get("manual_locked") is True
    ]
    locked_summary = "\n".join(
        f"{item.get('day_label', '')}|{item.get('start_time', '')}|{item.get('end_time', '')}|"
        f"{item.get('location', '')}|{item.get('emoji', '')}|{item.get('title', '')}"
        for item in locked_items
    ) or "-"

    language = _game_language(instance)
    npc_name = _npc_display_name(npc_key, npc)
    system_prompt = t(
        "webui.services.social_phone.prompt_schedule_system",
        language,
        npc_name=npc_name,
        persona=_npc_persona(npc) or npc_name,
        recent_story=_recent_story_excerpt(instance) or "-",
    )
    user_message = t(
        "webui.services.social_phone.prompt_schedule_user",
        language,
        locked_items=locked_summary,
    )
    try:
        raw = await _call_llm(
            deps, language, system_prompt=system_prompt, user_message=user_message, max_tokens=600,
        )
    except Exception as exc:
        return error_payload("webui.services.social_phone.llm_failed", reason=str(exc))

    parsed_items = _parse_schedule_lines(raw)
    if not parsed_items:
        return error_payload("webui.services.social_phone.schedule_empty")

    merged = phone_mod.replace_schedule(instance, npc_key, parsed_items)
    await _maybe_await(deps.save_instance(instance))
    return {"ok": True, "npc_key": npc_key, "items": merged}


class SocialPhoneService:
    """Thin object wrapper around the functional social-phone service."""

    def __init__(self, deps: SocialPhoneDependencies) -> None:
        self._deps = deps

    def get_instance(self, game_key: str) -> Any:
        return self._deps.get_instance(game_key)

    def get_view(self, game_key: str, uid: str = "") -> dict[str, Any]:
        return get_phone_view(self._deps, game_key, uid)

    async def mark_read(self, game_key: str, uid: str = "") -> dict[str, Any]:
        return await mark_phone_read_async(self._deps, game_key, uid)

    async def send_dm(
        self, game_key: str, npc_key: str, text: str, *, actor_uid: str = "", actor_name: str = "",
    ) -> dict[str, Any]:
        return await send_dm(
            self._deps, game_key, npc_key, text, actor_uid=actor_uid, actor_name=actor_name,
        )

    async def create_player_moment(
        self,
        game_key: str,
        *,
        content: str,
        location: str = "",
        photo_data: str = "",
        actor_uid: str = "",
        actor_name: str = "",
    ) -> dict[str, Any]:
        return await create_player_moment(
            self._deps,
            game_key,
            content=content,
            location=location,
            photo_data=photo_data,
            actor_uid=actor_uid,
            actor_name=actor_name,
        )

    async def generate_npc_moment(self, game_key: str, *, npc_key: str = "") -> dict[str, Any]:
        return await generate_npc_moment(self._deps, game_key, npc_key=npc_key)

    async def toggle_moment_like(
        self, game_key: str, post_id: str, *, actor_uid: str = "", actor_name: str = "",
    ) -> dict[str, Any]:
        return await toggle_moment_like(
            self._deps, game_key, post_id, actor_uid=actor_uid, actor_name=actor_name,
        )

    async def add_moment_comment(
        self,
        game_key: str,
        post_id: str,
        content: str,
        *,
        reply_to_id: str | None = None,
        actor_uid: str = "",
        actor_name: str = "",
    ) -> dict[str, Any]:
        return await add_moment_comment(
            self._deps,
            game_key,
            post_id,
            content,
            reply_to_id=reply_to_id,
            actor_uid=actor_uid,
            actor_name=actor_name,
        )

    async def generate_moment_photo(self, game_key: str, post_id: str) -> dict[str, Any]:
        return await generate_moment_photo(self._deps, game_key, post_id)

    async def generate_npc_schedule(self, game_key: str, npc_key: str) -> dict[str, Any]:
        return await generate_npc_schedule(self._deps, game_key, npc_key)

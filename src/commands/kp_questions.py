"""Read-only table-talk questions from players to the AI GM."""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Literal

from src.engine.game_instance import GameInstance
from src.engine.language import DEFAULT_LANGUAGE, gm_language_instruction
from src.llm.context_builder import (
    filter_player_visible_lorebook_entries,
    filter_public_lorebook_entries,
)
from src.llm.parser import sanitize_narration
from src.localization.messages import t
from src.lorebook.retrieval import LoreRetriever


MAX_KP_ANSWER_CHARS = 2000
MAX_NEGOTIATION_TURNS = 3
MAX_NEGOTIATION_HISTORY = 6
MAX_NEGOTIATION_MEMO_CHARS = 360
VALID_NEGOTIATION_STANCES = frozenset({"open", "ruling_stands", "rule_path", "clarified"})
VALID_NEGOTIATION_TOPICS = frozenset({"explain_ruling", "alternate_skill", "clarify_fact", "rule_resource"})


def gm_title_for_rule(rule: Any | None) -> str:
    """The current rule's declared host title, defaulting to a neutral GM."""

    template = getattr(rule, "template", None)
    if isinstance(template, dict):
        title = str(template.get("gm_title") or "").strip()
        if title:
            return title
    return "GM"


def build_kp_question_prompt(
    instance: GameInstance,
    actor_name: str,
    rule_appendix: str = "",
    visibility: Literal["private", "party"] = "private",
    *,
    gm_title: str = "GM",
) -> str:
    """Build a dedicated prompt that cannot be confused with a game action."""
    language = getattr(instance, "language", DEFAULT_LANGUAGE)
    audience_key = (
        "commands.kp_questions.audience_party"
        if visibility == "party"
        else "commands.kp_questions.audience_private"
    )
    audience_rule = t(audience_key, language)
    prompt = t(
        "commands.kp_questions.system_prompt",
        language,
        gm_title=gm_title,
        actor_name=actor_name,
        audience_rule=audience_rule,
    )
    if rule_appendix:
        heading = t("commands.kp_questions.rules_heading", language)
        # The appendix is a settlement constraint ("do not change HP"), not rules
        # text. Say so, otherwise the model reads the heading as a rulebook it
        # was given and answers with invented clause numbers.
        scope_note = t("commands.kp_questions.rules_scope_note", language)
        prompt = f"{prompt}\n\n{heading}\n{rule_appendix}\n\n{scope_note}"
    return f"{prompt}\n\n{gm_language_instruction(language)}"


class KPQuestionResponder:
    """Build context and answer without invoking any turn/state mutation path."""

    def __init__(
        self,
        llm_client: Any,
        matcher: Any,
        prompt_composer: Any,
        load_world_template: Callable[[str, str], dict | None],
        ensure_matcher_for_world: Callable[[str, str], None],
        max_tokens: int = 768,
        lore_retriever: Any | None = None,
        content_projection: Any | None = None,
    ) -> None:
        self.llm_client = llm_client
        self.content_projection = content_projection
        self.matcher = matcher
        self.lore_retriever = lore_retriever or LoreRetriever(matcher)
        self.prompt_composer = prompt_composer
        self.load_world_template = load_world_template
        self.ensure_matcher_for_world = ensure_matcher_for_world
        self.max_tokens = max(128, int(max_tokens or 768))

    def _audience_lore(
        self,
        instance: GameInstance,
        matches: list[dict],
        actor_uid: str,
        actor_name: str,
        visibility: Literal["private", "party"],
    ) -> list[dict]:
        """Keep only matches the answer's audience may see (Track R6-b).

        The content projection is the authority for what may reach a player:
        a private answer may use the questioner's character projection, a
        party answer only the party projection.  The shared retriever is a
        relevance ranking, not a permission boundary (it is shared with GM
        rounds), so its hits are intersected with the projection by id.
        """

        matches = (
            filter_public_lorebook_entries(matches)
            if visibility == "party"
            else filter_player_visible_lorebook_entries(matches, actor_uid, actor_name)
        )
        projection = self.content_projection
        if projection is None:
            return matches
        projected = (
            projection.for_party(instance)
            if visibility == "party"
            else projection.for_character(instance, actor_uid, viewer_name=actor_name)
        )
        allowed = {str(entry.get("id") or "") for entry in projected} - {""}
        return [entry for entry in matches if str(entry.get("id") or "") in allowed]

    async def answer(
        self,
        instance: GameInstance,
        actor_uid: str,
        question: str,
        visibility: Literal["private", "party"] = "private",
    ) -> dict[str, Any]:
        actor = instance.players.get(actor_uid) or {}
        actor_name = str(actor.get("character_name") or actor_uid)
        if instance.world_id:
            self.ensure_matcher_for_world(instance.world_id, instance.language)
        # 与正常回合 / swipe 同一个 LoreRetriever，差异只由参数表达：玩家视角（公开
        # 或本人可见）+ 不修改计时器。Lorebook 匹配正常会激活 sticky/cooldown/delay，
        # 桌外提问必须观察这些计时器而不改变它们。
        matches = await self.lore_retriever.retrieve(
            instance,
            question,
            viewer_is_gm=False,
            viewer_uid=None if visibility == "party" else actor_uid,
            viewer_name="" if visibility == "party" else actor_name,
            mutate_timers=False,
            action_actor_uids=[actor_uid] if visibility != "party" else [],
        )
        matches = self._audience_lore(instance, matches, actor_uid, actor_name, visibility)
        rule_ctx = self.prompt_composer.load_rule_context(instance, self.load_world_template)
        gm_title = gm_title_for_rule(getattr(rule_ctx, "rule", None))
        system_prompt = build_kp_question_prompt(
            instance, actor_name, rule_ctx.rule_appendix, visibility,
            gm_title=gm_title,
        )
        language = getattr(instance, "language", DEFAULT_LANGUAGE)
        player_message = t(
            "commands.kp_questions.player_message",
            language,
            gm_title=gm_title,
            actor_name=actor_name,
            question=question,
        )
        if visibility == "party":
            player_message += t(
                "commands.kp_questions.party_audience_suffix", language,
            )
        provider_name = self.llm_client.default if self.llm_client else ""
        context = await self.prompt_composer.build_player_safe_context(
            instance,
            system_prompt,
            matches,
            player_message,
            actor_uid,
            provider_name=provider_name,
            world_data=rule_ctx.world_data,
            visibility=visibility,
        )
        response = await self.llm_client.call(
            system_prompt,
            context,
            temperature=0.2,
            max_tokens=self.max_tokens,
        )
        answer = sanitize_narration(str(response.narration or response.content or "")).strip()
        if not answer:
            raise ValueError(t(
                "commands.kp_questions.empty_answer", language, gm_title=gm_title,
            ))
        if len(answer) > MAX_KP_ANSWER_CHARS:
            answer = answer[:MAX_KP_ANSWER_CHARS].rstrip() + "…"
        return {
            "answer": answer,
            # What the answer could actually be grounded in. The score has no
            # rules corpus, so a rules question lands on "none" — that is the
            # honest label, not a failure. Callers surface it instead of
            # letting prose imply authority it does not have.
            "basis": "lore" if matches else "none",
            "total_tokens": int(getattr(response, "total_tokens", 0) or 0),
            "provider_used": str(getattr(response, "provider_used", "") or ""),
        }

    async def negotiate(
        self,
        instance: GameInstance,
        actor_uid: str,
        message: str,
        history: list[dict[str, str]] | None = None,
        *,
        topic: str = "",
    ) -> dict[str, Any]:
        """Run one bounded table-talk negotiation turn without mutating game state."""
        actor = instance.players.get(actor_uid) or {}
        actor_name = str(actor.get("character_name") or actor_uid)
        language = getattr(instance, "language", DEFAULT_LANGUAGE)
        clean_history = _normalize_negotiation_history(history)
        prior_player_turns = sum(1 for item in clean_history if item["role"] == "player")
        turn_number = min(MAX_NEGOTIATION_TURNS, prior_player_turns + 1)

        if instance.world_id:
            self.ensure_matcher_for_world(instance.world_id, language)

        # Always keep player-safe, non-mutating lore retrieval so banter can never leak secrets.
        query_text = " ".join(
            [*(item["text"] for item in clean_history[-2:] if item["role"] == "player"), message]
        ).strip()
        matches = await self.lore_retriever.retrieve(
            instance,
            query_text or message,
            viewer_is_gm=False,
            viewer_uid=actor_uid,
            viewer_name=actor_name,
            mutate_timers=False,
            action_actor_uids=[actor_uid],
        )
        matches = self._audience_lore(instance, matches, actor_uid, actor_name, "private")

        rule_ctx = self.prompt_composer.load_rule_context(instance, self.load_world_template)
        gm_title = gm_title_for_rule(getattr(rule_ctx, "rule", None))
        system_prompt = build_kp_negotiation_prompt(
            instance,
            actor_name,
            rule_ctx.rule_appendix,
            gm_title=gm_title,
            turn_number=turn_number,
            max_turns=MAX_NEGOTIATION_TURNS,
        )

        clean_topic = str(topic or "").strip().lower()
        topic_line = ""
        if clean_topic in VALID_NEGOTIATION_TOPICS:
            topic_label = t(f"commands.kp_questions.negotiation_topics.{clean_topic}", language)
            topic_line = t("commands.kp_questions.negotiation_topic_line", language, topic=topic_label)

        history_block = ""
        if clean_history:
            role_player = t("commands.kp_questions.negotiation_role_player", language)
            lines = [
                f"- {role_player if item['role'] == 'player' else gm_title}: {item['text']}"
                for item in clean_history
            ]
            history_block = (
                t("commands.kp_questions.negotiation_history_heading", language)
                + "\n".join(lines)
                + "\n\n"
            )

        player_message = t(
            "commands.kp_questions.negotiation_player_message",
            language,
            gm_title=gm_title,
            actor_name=actor_name,
            topic_line=topic_line,
            history_block=history_block,
            turn_number=turn_number,
            max_turns=MAX_NEGOTIATION_TURNS,
            message=message,
        )
        provider_name = self.llm_client.default if self.llm_client else ""
        context = await self.prompt_composer.build_player_safe_context(
            instance,
            system_prompt,
            matches,
            player_message,
            actor_uid,
            provider_name=provider_name,
            world_data=rule_ctx.world_data,
            visibility="private",
        )
        response = await self.llm_client.call(
            system_prompt,
            context,
            temperature=0.55,
            max_tokens=self.max_tokens,
        )
        raw_text = str(response.narration or response.content or "").strip()
        parsed = _parse_negotiation_payload(raw_text, is_final_turn=turn_number >= MAX_NEGOTIATION_TURNS)
        if not parsed["reply"]:
            raise ValueError(t("commands.kp_questions.empty_answer", language, gm_title=gm_title))
        return {
            **parsed,
            "turn_number": turn_number,
            "max_turns": MAX_NEGOTIATION_TURNS,
            "turns_remaining": max(0, MAX_NEGOTIATION_TURNS - turn_number),
            "total_tokens": int(getattr(response, "total_tokens", 0) or 0),
            "provider_used": str(getattr(response, "provider_used", "") or ""),
        }


def _normalize_negotiation_history(raw: list[dict[str, Any]] | None) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for item in (raw or [])[-MAX_NEGOTIATION_HISTORY:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "").strip().lower()
        if role not in {"player", "gm"}:
            continue
        text = str(item.get("text") or "").strip()[:600]
        if text:
            out.append({"role": role, "text": text})
    return out


def build_kp_negotiation_prompt(
    instance: GameInstance,
    actor_name: str,
    rule_appendix: str = "",
    *,
    gm_title: str = "GM",
    turn_number: int = 1,
    max_turns: int = MAX_NEGOTIATION_TURNS,
) -> str:
    language = getattr(instance, "language", DEFAULT_LANGUAGE)
    final_turn_rule = (
        t("commands.kp_questions.negotiation_final_turn_rule", language)
        if turn_number >= max_turns
        else t("commands.kp_questions.negotiation_continue_rule", language)
    )
    prompt = t(
        "commands.kp_questions.negotiation_system_prompt",
        language,
        gm_title=gm_title,
        actor_name=actor_name,
        turn_number=turn_number,
        max_turns=max_turns,
        final_turn_rule=final_turn_rule,
    )
    if rule_appendix:
        heading = t("commands.kp_questions.rules_heading", language)
        # The appendix is a settlement constraint ("do not change HP"), not rules
        # text. Say so, otherwise the model reads the heading as a rulebook it
        # was given and answers with invented clause numbers.
        scope_note = t("commands.kp_questions.rules_scope_note", language)
        prompt = f"{prompt}\n\n{heading}\n{rule_appendix}\n\n{scope_note}"
    return f"{prompt}\n\n{gm_language_instruction(language)}"


def _parse_negotiation_payload(raw_text: str, *, is_final_turn: bool = False) -> dict[str, str]:
    cleaned = str(raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    parsed_obj: dict[str, Any] | None = None
    try:
        candidate = json.loads(cleaned)
        if isinstance(candidate, dict):
            parsed_obj = candidate
    except Exception:
        match = re.search(r"\{[\s\S]*\}", cleaned)
        if match:
            try:
                candidate = json.loads(match.group(0))
                if isinstance(candidate, dict):
                    parsed_obj = candidate
            except Exception:
                parsed_obj = None

    if parsed_obj is not None:
        reply = sanitize_narration(str(parsed_obj.get("reply") or "")).strip()
        raw_stance = str(parsed_obj.get("stance") or "ruling_stands").strip().lower()
        # Gracefully map any legacy synonyms emitted by weaker models into strict appeal stances
        stance_aliases = {
            "declined": "ruling_stands",
            "bargain": "rule_path",
            "agreed": "rule_path",
        }
        stance = stance_aliases.get(raw_stance, raw_stance)
        if stance not in VALID_NEGOTIATION_STANCES:
            stance = "ruling_stands"
        ruling_memo = sanitize_narration(str(parsed_obj.get("ruling_memo") or "")).strip()
        condition = sanitize_narration(str(parsed_obj.get("condition") or "")).strip()
    else:
        reply = sanitize_narration(cleaned).strip()
        stance = "ruling_stands" if is_final_turn else "open"
        ruling_memo = ""
        condition = ""

    if is_final_turn and stance == "open":
        stance = "rule_path" if ruling_memo else "ruling_stands"
    if stance not in {"rule_path", "clarified"}:
        ruling_memo = ""
        condition = ""
    if stance == "clarified":
        condition = ""
    if len(reply) > MAX_KP_ANSWER_CHARS:
        reply = reply[:MAX_KP_ANSWER_CHARS].rstrip() + "…"
    if len(ruling_memo) > MAX_NEGOTIATION_MEMO_CHARS:
        ruling_memo = ruling_memo[:MAX_NEGOTIATION_MEMO_CHARS].rstrip() + "…"
    if len(condition) > 200:
        condition = condition[:200].rstrip() + "…"

    return {
        "reply": reply,
        "stance": stance,
        "ruling_memo": ruling_memo,
        "condition": condition,
    }

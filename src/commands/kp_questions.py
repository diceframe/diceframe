"""Read-only table-talk questions from players to the AI GM."""

from __future__ import annotations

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
        prompt = f"{prompt}\n\n{heading}\n{rule_appendix}"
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
            "total_tokens": int(getattr(response, "total_tokens", 0) or 0),
            "provider_used": str(getattr(response, "provider_used", "") or ""),
        }

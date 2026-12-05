"""S7: the agent picks one of a few rolled encounters; the server stages it.

The temporary-encounter path (``temporary_encounter.py``) asks a model to *write*
stat blocks and then checks them. This one asks the model to do the only part of
an encounter that cannot be enumerated -- which of these situations fits this
moment -- and writes nothing else:

* the candidates come from the S6 table, priced by S2's budget;
* the creatures come from the S1 catalog, expanded by ``stage_encounter``;
* the model's entire output is one id from a list the server handed it.

That is why "validate the output" is small here: there is no arithmetic for a
model to get wrong. The id is checked against the list the server itself rolled,
extra fields are refused, and the staged roster is priced again before it is
returned. A model that wants to add a wolf has nothing to say it with.

Returning ``""`` is a real answer: if none of the candidates fits the fiction
(all forest rows, party in a crypt), the caller gets ``None`` and can leave the
scene alone. Forcing a pick would make the table the only thing that can happen.
"""

from __future__ import annotations

import json
import random
from typing import Any, Sequence

from ..combat.validation import validate_enemy_profiles
from ..encounters import (
    DEFAULT_CANDIDATES,
    EncounterCandidate,
    EncounterPricing,
    EncounterTable,
    roster_candidates,
    stage_encounter,
)
from .temporary_encounter import generation_context

WILDERNESS_ENCOUNTER_TOOL_NAME = "dnd2024_wilderness_encounter"

#: The one answer that is not an id. Kept as a named constant because an empty
#: string in a tool schema reads like a bug otherwise.
DECLINE = ""


def wilderness_encounter_tool(candidate_ids: list[str]) -> dict[str, Any]:
    """The tool for one call: the ids are the enum, so nothing else validates.

    Building the schema per call rather than once is deliberate. A static schema
    would have to accept any string and then find out server-side that the model
    invented a fourth encounter; here the allowed set is the schema.
    """

    return {
        "type": "function",
        "function": {
            "name": WILDERNESS_ENCOUNTER_TOOL_NAME,
            "description": (
                "Choose the one rolled wilderness encounter that fits the current scene. "
                "You cannot add, remove or resize creatures: the rosters are already "
                "rolled and priced. Return an empty candidate_id when none of them fits."
            ),
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "candidate_id": {
                        "type": "string",
                        "enum": [*candidate_ids, DECLINE],
                        "description": "One of the offered ids, or \"\" for none.",
                    },
                },
                "required": ["candidate_id"],
            },
        },
    }


def _prompt(language: str) -> str:
    if str(language or "").lower().startswith("zh"):
        return (
            "你是 D&D 2024 的野外遭遇裁判。下面是从随机遭遇表掷出的几条候选，"
            "每条都有前因（它们为什么在这里）与已经定好价的阵容。"
            "你的唯一任务是选出此刻最贴合场景的那一条。"
            "不要改写、增删、调整任何敌人或数量——阵容已经掷好并定过价；"
            "你也没有写 stat block 的任务，敌人取自规则集目录。"
            "如果没有任何一条合乎此地此景（例如队伍在地穴里、候选全是林地遭遇），"
            "把 candidate_id 留空：这一轮不出遭遇，比硬塞一场好。"
            "只返回工具调用，不要输出额外文本。"
        )
    return (
        "You are the D&D 2024 wilderness encounter referee. Below are a few encounters "
        "rolled from a random encounter table; each carries a premise (why these creatures "
        "are here) and a roster that has already been priced. Your only job is to pick the "
        "one that fits this moment. Do not rewrite, add, remove or resize anything -- the "
        "rosters are rolled and priced, and the creatures come from the ruleset's own "
        "catalog, so there are no stat blocks for you to write. If none of them suits this "
        "place (a crypt, say, and every candidate is a forest row), return an empty "
        "candidate_id: no encounter this beat is better than a forced one. Return only the "
        "tool call."
    )


async def plan_wilderness_encounter(
    instance: Any,
    campaign: dict[str, Any],
    llm_client: Any,
    pricing: EncounterPricing,
    table: EncounterTable,
    environment: str,
    tier: str,
    *,
    table_id: str = "",
    rng: Any = None,
    limit: int = DEFAULT_CANDIDATES,
    avoid: Sequence[Any] = (),
) -> dict[str, Any] | None:
    """Roll, ask, stage, price. Returns ``None`` when the model declines the lot."""

    if not llm_client or not hasattr(llm_client, "call_tools"):
        raise ValueError("未配置可用的 AI 服务商")
    candidates = roster_candidates(
        table, pricing.budget, pricing.levels, pricing.catalog,
        environment, tier, rng if rng is not None else random.Random(),
        limit=limit, avoid=avoid,
    )
    context = json.dumps(
        _context(instance, campaign, pricing, candidates, environment, tier),
        ensure_ascii=False, separators=(",", ":"),
    )
    response = await llm_client.call_tools(
        _prompt(str(getattr(instance, "language", "") or "")),
        context,
        tools=[wilderness_encounter_tool([c.candidate_id for c in candidates])],
        max_tokens=512,
        temperature=0.3,
    )
    instance.record_llm_usage(int(getattr(response, "total_tokens", 0) or 0))
    chosen = _chosen(candidates, response)
    if chosen is None:
        return None
    return _proposal(chosen, pricing, table_id=table_id, candidates=candidates, response=response)


def _context(
    instance: Any,
    campaign: dict[str, Any],
    pricing: EncounterPricing,
    candidates: tuple[EncounterCandidate, ...],
    environment: str,
    tier: str,
) -> dict[str, Any]:
    """The same party and scene the writing planner sees, plus the offers."""

    context = generation_context(instance, campaign, pricing)
    context["environment"] = environment
    context["tier"] = tier
    context["candidates"] = [candidate.describe(pricing.catalog) for candidate in candidates]
    return context


def _chosen(
    candidates: tuple[EncounterCandidate, ...],
    response: Any,
) -> EncounterCandidate | None:
    """The candidate the model named, ``None`` for a refusal.

    Three outcomes are kept apart on purpose: no tool call means the model failed
    (an error), an empty id means it declined (``None``), and anything else must
    be one of the ids the server rolled.
    """

    by_id = {candidate.candidate_id: candidate for candidate in candidates}
    for call in getattr(response, "tool_calls", []) or []:
        if str(call.get("name") or "") != WILDERNESS_ENCOUNTER_TOOL_NAME:
            continue
        arguments = call.get("arguments")
        if not isinstance(arguments, dict):
            raise ValueError("AI 返回的遭遇选择结构无效")
        extra = sorted(set(arguments) - {"candidate_id"})
        if extra:
            # 模型只能在给定阵容里挑：多出来的字段就是它在试图改阵容。
            raise ValueError(f"AI 返回了不该有的字段: {extra[0]}")
        candidate_id = arguments.get("candidate_id")
        if not isinstance(candidate_id, str):
            raise ValueError("AI 没有给出候选编号")
        if candidate_id == DECLINE:
            return None
        if candidate_id not in by_id:
            raise ValueError(f"AI 选择的遭遇不在候选里: {candidate_id!r}")
        return by_id[candidate_id]
    raise ValueError("AI 没有返回有效的遭遇选择")


def _proposal(
    chosen: EncounterCandidate,
    pricing: EncounterPricing,
    *,
    table_id: str,
    candidates: tuple[EncounterCandidate, ...],
    response: Any,
) -> dict[str, Any]:
    """Stage the chosen roster and price it again, instance by instance.

    Twice, because the two prices answer different questions: the candidate was
    priced as a roster (creature + count), the staged payload is priced as the
    instances that will actually stand on the field. They must agree, and the
    only way to know is to ask both -- a count expanded wrongly is invisible to
    the first.
    """

    staged = stage_encounter(chosen.roster, pricing.catalog, premise=chosen.premise)
    # 同一道边界，只是挪到能引 ``combat`` 的这一层：``encounters`` 不能反向依赖
    # 战斗校验（SCC），所以"暂存"只负责翻译，拒绝发生在提案这一层。校验会顺手
    # 归一化 stat block，所以喂给它的是一份深拷贝——提案本身要说暂存说了什么。
    validate_enemy_profiles(staged.as_dict()["enemies"])
    result = pricing.price(list(staged.enemies))
    if result.unpriced:
        raise ValueError(
            "staged encounter could not be priced: " + ", ".join(result.unpriced)
        )
    if result.verdict is None or result.verdict.blocked:
        reasons = () if result.verdict is None else result.verdict.reasons
        raise ValueError("staged encounter is refused: " + "; ".join(reasons))
    payload = staged.as_dict()
    # 同一个字符串两个名字：``description`` 是遭遇卡片的字段（与临时遭遇提案同
    # 形状），``premise`` 是表行的字段。GM 改过卡片文案时两者才会分叉。
    payload["description"] = payload["premise"]
    payload["balance"] = {
        "difficulty": result.verdict.difficulty,
        "xp": result.verdict.xp,
        "thresholds": dict(result.verdict.thresholds),
        "blocked": False,
        "reasons": [],
    }
    payload["source"] = {
        "table": str(table_id or ""),
        "environment": chosen.environment,
        "tier": chosen.tier,
        "candidate": chosen.candidate_id,
        "trimmed": chosen.trimmed,
    }
    payload["candidates"] = [
        candidate.describe(pricing.catalog) for candidate in candidates
    ]
    payload["planner"] = {
        "provider": str(getattr(response, "provider_used", "") or ""),
        "native_tools": bool(getattr(response, "native_tools", False)),
    }
    return payload


__all__ = [
    "DECLINE",
    "WILDERNESS_ENCOUNTER_TOOL_NAME",
    "plan_wilderness_encounter",
    "wilderness_encounter_tool",
]

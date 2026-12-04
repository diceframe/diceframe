"""AI-generated temporary encounter proposals for D&D 2024.

模型只负责"临时提案"：GM 确认后提交现有 ``combat.start``（mode=sandbox），
服务端权威校验仍然生效。生成是只读操作 —— 不写 Adventure Bundle、不写
encounter catalog、不改任何游戏状态；失败时完全无副作用。
"""

from __future__ import annotations

from src.engine import module_hooks

import json
import re
from typing import Any


from src.rulesets.dnd2024.combat.validation import validate_enemy_profiles
from src.rulesets.dnd2024.encounters import EncounterPricing, normalize_cr
from src.rulesets.dnd2024.encounters.temporary import (
    ATTACK_FIELD_BOUNDS,
    ATTACK_FIELD_DEFAULTS,
    ENEMY_FIELD_BOUNDS,
    ENEMY_FIELD_DEFAULTS,
    MAX_TEMPORARY_ENEMIES,
    coerce_bounded_int,
    passthrough_statblock_facts,
    temporary_encounter_budget,
    validate_temporary_encounter_balance,
)

TEMPORARY_ENCOUNTER_TOOL_NAME = "dnd2024_temporary_encounter"

_ID_SANITIZE = re.compile(r"[^a-z0-9]+")


TEMPORARY_ENCOUNTER_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": TEMPORARY_ENCOUNTER_TOOL_NAME,
        "description": (
            "Propose one temporary free-play encounter matching the current fiction and party. "
            "Enemies must be simple stat blocks the combat engine fully supports: move, attack, "
            "dodge, end turn."
        ),
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "title": {"type": "string", "maxLength": 80},
                "description": {"type": "string", "maxLength": 300},
                "enemies": {
                    "type": "array", "minItems": 1, "maxItems": MAX_TEMPORARY_ENEMIES,
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "id": {"type": "string"},
                            "name": {"type": "string", "maxLength": 60},
                            # 挑战等级是这场遭遇的**价格标签**：整场的 XP 由它算出来，
                            # 再由 SRD 的预算表判定能不能开。没有它就定不了价，
                            # 所以它是必填项而不是可选的注释。
                            "cr": {"type": "string", "maxLength": 8},
                            "hp": {"type": "integer", "minimum": 1, "maximum": 500},
                            "armor_class": {"type": "integer", "minimum": 8, "maximum": 25},
                            "speed": {"type": "integer", "minimum": 0, "maximum": 80},
                            "position": {"type": "integer"},
                            "initiative_modifier": {
                                "type": "integer", "minimum": -5, "maximum": 10,
                            },
                            "attacks": {
                                "type": "array", "minItems": 1, "maxItems": 3,
                                "items": {
                                    "type": "object",
                                    "additionalProperties": False,
                                    "properties": {
                                        "id": {"type": "string"},
                                        "name": {"type": "string", "maxLength": 60},
                                        "attack_bonus": {
                                            "type": "integer", "minimum": -2, "maximum": 15,
                                        },
                                        "damage": {"type": "string", "maxLength": 40},
                                        "range": {"type": "integer", "minimum": 5, "maximum": 600},
                                        "long_range": {
                                            "type": "integer", "minimum": 5, "maximum": 600,
                                        },
                                    },
                                    "required": ["id", "name", "attack_bonus", "damage"],
                                },
                            },
                        },
                        "required": ["id", "name", "cr", "hp", "armor_class", "speed", "attacks"],
                    },
                },
            },
            "required": ["title", "description", "enemies"],
        },
    },
}


def _temporary_prompt(language: str) -> str:
    if str(language or "").lower().startswith("zh"):
        return (
            "你是 D&D 2024 临时遭遇生成器。根据当前剧情、冒险步骤、敌情与队伍构成，"
            "生成一场普通难度、预计持续 2-5 轮的自由战斗（GM 已明确请求临时遭遇）。"
            "敌人只能使用战斗引擎完整支持的简单模型：移动、普通攻击、闪避、结束回合；"
            "不要生成法术、传奇动作、巢穴动作、复杂被动或新机制。"
            "每个敌人都必须给出 SRD 的挑战等级 cr：整场遭遇的难度由各敌人的 XP 之和决定，"
            "而 XP 只从 cr 查表得到，所以 cr 是定价依据，不是注释。"
            "各敌人 XP 之和不得超过 encounter_budget.xp_budget；单只 cr 不得超过 max_cr。"
            "stat block 的数值必须与所报 cr 相符：生命值、护甲等级、攻击加值与单次平均伤害"
            "都应落在 SRD 同 cr 怪物的范围内，不要用低 cr 写出一只高威胁的怪物。"
            "所有数值必须落在给定范围内，伤害必须是骰子表达式，id 必须唯一。"
            "只返回工具调用，不要输出额外文本。"
        )
    return (
        "You are the D&D 2024 temporary encounter generator. Based on the current fiction, "
        "adventure step, opposition, and party, propose one normal-difficulty free encounter "
        "expected to last 2-5 rounds (the GM explicitly requested a temporary encounter). Enemies "
        "must be simple stat blocks the combat engine fully supports: move, attack, dodge, end "
        "turn — no spells, legendary actions, lair actions, complex passives, or new mechanics. "
        "Every enemy must state an SRD challenge rating (cr): the difficulty of the encounter is "
        "the sum of its creatures' XP, and XP is looked up from cr alone, so cr is the price tag "
        "and not a comment. Keep the total XP within encounter_budget.xp_budget and every "
        "individual cr at or below max_cr. The stat block must match the cr it claims: hit points, "
        "armor class, attack bonus and average damage should sit inside the range of SRD creatures "
        "at that cr — do not write a deadly creature and label it low cr. Keep every value inside "
        "the given ranges, write damage as dice expressions, and make ids unique. Return only the "
        "tool call."
    )


def generation_context(
    instance: Any, campaign: dict[str, Any], pricing: EncounterPricing,
) -> dict[str, Any]:
    """生成输入只包含与当前敌情直接相关的信息，不携带整段冒险历史。

    两个遭遇规划器（"写一场"与"挑一场"）共用这一份：队伍、场景、最近叙述与
    敌情理应是同一批事实，否则同一个模型会在两条路径上看到两个队伍。
    """

    players = getattr(instance, "players", {}) or {}
    members: list[dict[str, Any]] = []
    for uid, player in players.items():
        sheet = player.get("character_sheet") if isinstance(player, dict) else {}
        sheet = sheet if isinstance(sheet, dict) else {}
        canonical = sheet.get("ruleset_character")
        canonical = canonical if isinstance(canonical, dict) else {}
        identity = canonical.get("identity")
        identity = identity if isinstance(identity, dict) else {}
        build = canonical.get("build")
        build = build if isinstance(build, dict) else {}
        resources = canonical.get("resources")
        resources = resources if isinstance(resources, dict) else {}
        derived = canonical.get("derived")
        derived = derived if isinstance(derived, dict) else {}
        class_levels = build.get("class_levels")
        class_levels = class_levels if isinstance(class_levels, list) else []
        primary_class = ""
        if class_levels and isinstance(class_levels[0], dict):
            primary_class = str(class_levels[0].get("class_ref") or "")
        member = {
            "name": str(
                identity.get("name")
                or canonical.get("character_name")
                or sheet.get("character_name")
                or uid
            )[:60],
            "class": str(
                primary_class
                or canonical.get("class")
                or canonical.get("class_name")
                or sheet.get("class")
                or sheet.get("class_name")
                or ""
            )[:80],
            "level": build.get("level", canonical.get("level", sheet.get("level"))),
            "hp": resources.get("hp", canonical.get("hp", sheet.get("hp"))),
            "max_hp": resources.get(
                "max_hp", canonical.get("max_hp", sheet.get("max_hp")),
            ),
            "armor_class": derived.get(
                "armor_class", canonical.get("armor_class", sheet.get("armor_class")),
            ),
        }
        members.append({key: value for key, value in member.items() if value not in (None, "")})
    tutorial = campaign.get("tutorial") if isinstance(campaign, dict) else None
    tutorial = tutorial if isinstance(tutorial, dict) else {}
    step = tutorial.get("current_step") if isinstance(tutorial.get("current_step"), dict) else {}
    request = campaign.get("encounter_request")
    request = request if isinstance(request, dict) else {}
    adventure = None
    if tutorial.get("status") == "active":
        adventure = {
            "id": str(tutorial.get("adventure_id") or "")[:80],
            "step_id": str(step.get("id") or "")[:80],
            "title": str(step.get("title") or "")[:200],
            "narration": str(step.get("narration") or step.get("objective") or "")[:600],
        }
    dialogue: list[dict[str, Any]] = []
    for entry in (getattr(instance, "log", []) or [])[-3:]:
        if not isinstance(entry, dict):
            continue
        actions = []
        for action in entry.get("actions") or entry.get("player_actions") or []:
            if not isinstance(action, dict) or str(action.get("user_id") or "") == "system":
                continue
            uid = str(action.get("user_id") or "")
            actions.append({
                "actor": str((players.get(uid) or {}).get("character_name") or uid)[:60],
                "text": str(action.get("text") or action.get("action") or "")[:400],
            })
        dialogue.append({
            "round": int(entry.get("round", 0) or 0),
            "actions": [item for item in actions if item["text"]],
            "gm": str(entry.get("gm_response") or "")[:800],
        })
    return {
        "scene": str(module_hooks.narrative_view(instance)["scene"] or "")[:500],
        "recent_narration": [
            str(item.get("gm_response") or "")[:800]
            for item in (getattr(instance, "log", []) or [])[-2:]
            if isinstance(item, dict) and item.get("gm_response")
        ],
        "recent_dialogue": dialogue,
        "adventure": adventure,
        "encounter_request": {
            "status": str(request.get("status") or ""),
            "reason": str(request.get("reason") or "")[:300],
        },
        "party": {"size": len(members), "members": members},
        "encounter_budget": temporary_encounter_budget(pricing),
    }


def _slug(value: str, fallback_index: int) -> str:
    slug = _ID_SANITIZE.sub("_", str(value or "").strip().casefold()).strip("_")[:48]
    if not slug or not re.match(r"[a-z0-9]", slug[0]):
        slug = f"enemy_{fallback_index + 1}"
    return slug


def _assign_unique_ids(enemies: list[dict[str, Any]]) -> None:
    """同名敌人由服务端派生唯一 id（wolf / wolf_2 / wolf_3…）。"""

    seen: set[str] = set()
    for index, enemy in enumerate(enemies):
        base = _slug(str(enemy.get("name") or ""), index)
        candidate, suffix = base, 2
        while candidate in seen:
            candidate = f"{base}_{suffix}"
            suffix += 1
        enemy["id"] = candidate
        seen.add(candidate)
    for enemy in enemies:
        attack_seen: set[str] = set()
        for attack_index, attack in enumerate(enemy["attacks"]):
            base = _slug(str(attack.get("name") or ""), attack_index)
            candidate, suffix = base, 2
            while candidate in attack_seen:
                candidate = f"{base}_{suffix}"
                suffix += 1
            attack["id"] = candidate
            attack_seen.add(candidate)


def normalize_temporary_encounter(payload: Any) -> dict[str, Any]:
    """把模型输出收敛成合法敌人档案；非法输入抛 ValueError，绝不放行。"""

    if not isinstance(payload, dict):
        raise ValueError("AI 临时遭遇结构无效")
    raw_enemies = payload.get("enemies")
    if not isinstance(raw_enemies, list) or not 1 <= len(raw_enemies) <= MAX_TEMPORARY_ENEMIES:
        raise ValueError(f"临时遭遇需要 1 到 {MAX_TEMPORARY_ENEMIES} 个敌人")
    enemies: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_enemies):
        if not isinstance(raw, dict):
            raise ValueError("敌人数据无效")
        name = str(raw.get("name") or "").strip()[:60] or f"敌人{index + 1}"
        # CR 先归一：`"1/4"`、`0.25` 与 `1` 在这里变成同一个键，定价才比得准。
        # 缺 CR 就等于没有价格标签，直接拒绝而不是猜一个。
        enemy: dict[str, Any] = {"id": "", "name": name, "cr": normalize_cr(raw.get("cr"))}
        for field_name, bounds in ENEMY_FIELD_BOUNDS.items():
            enemy[field_name] = coerce_bounded_int(
                raw.get(field_name), field_name, bounds,
                ENEMY_FIELD_DEFAULTS.get(field_name),
            )
        raw_attacks = raw.get("attacks")
        if not isinstance(raw_attacks, list) or not 1 <= len(raw_attacks) <= 3:
            raise ValueError(f"敌人 {name} 需要 1 到 3 个攻击")
        attacks: list[dict[str, Any]] = []
        for attack_index, raw_attack in enumerate(raw_attacks):
            if not isinstance(raw_attack, dict):
                raise ValueError(f"敌人 {name} 的攻击数据无效")
            attack = {
                "id": "",
                "name": str(raw_attack.get("name") or "").strip()[:60] or f"攻击{attack_index + 1}",
                "attack_bonus": coerce_bounded_int(
                    raw_attack.get("attack_bonus"), "attack_bonus",
                    ATTACK_FIELD_BOUNDS["attack_bonus"],
                ),
                "damage": str(raw_attack.get("damage") or "").strip()[:40],
                "range": coerce_bounded_int(
                    raw_attack.get("range"), "range",
                    ATTACK_FIELD_BOUNDS["range"], ATTACK_FIELD_DEFAULTS["range"],
                ),
            }
            attack["long_range"] = coerce_bounded_int(
                raw_attack.get("long_range"), "long_range",
                ATTACK_FIELD_BOUNDS["long_range"], attack["range"],
            )
            if attack["long_range"] < attack["range"]:
                attack["long_range"] = attack["range"]
            attacks.append(attack)
        enemy["attacks"] = attacks
        passthrough_statblock_facts(raw, enemy)
        enemies.append(enemy)
    _assign_unique_ids(enemies)
    # 与 combat.start / preset loading 完全同一份底层安全边界。
    validate_enemy_profiles(enemies)
    title = str(payload.get("title") or "").strip()[:80]
    if not title:
        title = f"{enemies[0]['name']} ×{len(enemies)}"
    description = str(payload.get("description") or "").strip()[:300]
    return {"title": title, "description": description, "enemies": enemies}


async def plan_temporary_encounter(
    instance: Any, campaign: dict[str, Any], llm_client: Any,
    pricing: EncounterPricing,
) -> dict[str, Any]:
    """生成一场临时遭遇提案；输出只是 proposal，不落任何权威状态。"""

    if not llm_client or not hasattr(llm_client, "call_tools"):
        raise ValueError("未配置可用的 AI 服务商")
    language = str(getattr(instance, "language", "") or "")
    context = json.dumps(
        generation_context(instance, campaign, pricing),
        ensure_ascii=False, separators=(",", ":"),
    )
    response = await llm_client.call_tools(
        _temporary_prompt(language),
        context,
        tools=[TEMPORARY_ENCOUNTER_TOOL],
        max_tokens=2048,
        temperature=0.2,
    )
    instance.record_llm_usage(int(getattr(response, "total_tokens", 0) or 0))
    for call in getattr(response, "tool_calls", []) or []:
        if str(call.get("name") or "") != TEMPORARY_ENCOUNTER_TOOL_NAME:
            continue
        arguments = call.get("arguments") if isinstance(call.get("arguments"), dict) else {}
        proposal = normalize_temporary_encounter(arguments)
        verdict = validate_temporary_encounter_balance(pricing, proposal)
        proposal["balance"] = {
            **temporary_encounter_budget(pricing),
            "difficulty": verdict.verdict.difficulty if verdict.verdict else "",
            "xp": verdict.verdict.xp if verdict.verdict else 0,
        }
        proposal["planner"] = {
            "provider": str(getattr(response, "provider_used", "") or ""),
            "native_tools": bool(getattr(response, "native_tools", False)),
        }
        return proposal
    raise ValueError("AI 没有返回有效的临时遭遇结构")

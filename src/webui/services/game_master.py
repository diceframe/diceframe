"""GM-only rollback, recap, directive, resource, and private-message operations."""

from __future__ import annotations

import re
import time
import uuid
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from src.commands.resource_triggers import check_resource_triggers
from src.compat.resource_names import normalize_spelling
from src.engine import progression
from src.engine.character_utils import (
    apply_resource_delta,
    get_resource,
    revive_character,
    wake_character,
)
from src.engine.currency import (
    CurrencySystemError,
    format_currency_amount,
    legacy_currency_spec,
    parse_currency_amount,
)
from src.engine.currency.models import CurrencySpec, CurrencyUnit
from src.engine.game_instance import GameState
from src.engine.health import record_health_event
from src.engine.modules import progression_state
from src.engine.round_recovery import MissingProgressionSnapshot
from src.engine.round_snapshots import entry_restores_narrative_state
from src.rules.rule_system import RuleSystem
from src.rulesets.contracts import CharacterDeathStateRuntime, CharacterRevivalRuntime
from src.localization.messages import t
from src.webui.errors import error_payload

_NS = "webui.services.game_master"

GameKey = tuple[str, ...]
RecapGenerator = Callable[[Any], Awaitable[dict[str, Any]]]
EconomyOutboxDrainer = Callable[[Any], Awaitable[bool]]
logger = logging.getLogger("trpg")

# 资源名 → 资源 key 的显示名映射在 `src/compat/resource_names.py`（五语言）。
# 以前它就在这个文件里，只有中英，于是德语 `Leben`、俄语 `здоровье` 匹配不上，
# GM 的数值修正被静默丢弃（ADR-0015 §2）。规则自己的 resource_schema 仍然优先。


def _currency_generic_aliases() -> tuple[str, ...]:
    from src.compat.resource_names import currency_generic_aliases

    return currency_generic_aliases()


@dataclass(frozen=True)
class GameMasterDependencies:
    parse_game_key: Callable[[str], GameKey]
    get_instance: Callable[[GameKey], Any | None]
    save_instance: Callable[[Any], Awaitable[None]]
    load_rule: Callable[[Any], RuleSystem | None]
    load_runtime: Callable[[Any], Any | None] | None = None
    generate_recap: RecapGenerator | None = None
    drain_economy_outbox: EconomyOutboxDrainer | None = None


def _resource_aliases_for_rule(rule: RuleSystem | None) -> dict[str, str]:
    from src.compat.resource_names import resource_name_aliases

    # The command itself is compacted (`hit points` arrives as `hitpoints`),
    # so the spellings must be compacted the same way before they can match.
    aliases: dict[str, str] = {}
    for spelling, resource_key in resource_name_aliases().items():
        normalized = normalize_spelling(spelling)
        if normalized:
            aliases[normalized] = resource_key
    if rule:
        for spec in rule.resource_schema:
            key = str(spec.get("key") or "").strip()
            if not key:
                continue
            for alias in spec.get("aliases") or []:
                normalized = normalize_spelling(alias)
                if normalized:
                    aliases[normalized] = key
            label = normalize_spelling(spec.get("label"))
            if label:
                aliases[label] = key
            aliases[normalize_spelling(key)] = key
    return aliases


def _resource_display_label(
    resource_key: str, matched_alias: str, rule: RuleSystem | None,
) -> str:
    if resource_key == "currency" and rule:
        return rule.currency_spec.display.name
    if rule:
        for spec in rule.resource_schema:
            if str(spec.get("key") or "") == resource_key:
                label = str(spec.get("label") or "").strip()
                if label:
                    return label
    if resource_key == "currency":
        return "金币"
    return matched_alias


def _currency_aliases_for_rule(
    rule: RuleSystem | None,
) -> tuple[CurrencySpec, dict[str, CurrencyUnit]]:
    """GM 指令可用的货币单位别名 → CurrencyUnit（name/symbol/id + 泛化称呼）。"""

    spec = rule.currency_spec if rule else legacy_currency_spec("")
    aliases: dict[str, CurrencyUnit] = {}
    for unit in spec.units:
        for label in (unit.name, unit.symbol, unit.id):
            key = normalize_spelling(label)
            if key:
                aliases.setdefault(key, unit)
    for generic in _currency_generic_aliases():
        normalized = normalize_spelling(generic)
        if normalized:
            aliases.setdefault(normalized, spec.display)
    return spec, aliases


def _parse_currency_delta(
    match: re.Match[str],
    *,
    sign: int,
    spec: CurrencySpec,
    unit: CurrencyUnit,
) -> int:
    """把 GM 指令里的金额经 CurrencyCodec 换算为 canonical base-unit 整数。"""

    raw_delta = match.groupdict().get("delta")
    if raw_delta:
        delta_sign = -1 if raw_delta.startswith("-") else 1
        magnitude = raw_delta[1:]
    else:
        delta_sign = sign
        magnitude = match.group("amount")
    canonical = parse_currency_amount(magnitude, unit.id, spec)
    return delta_sign * canonical


def _parse_gm_resource_change(
    instance: Any, command: str, rule: RuleSystem | None, runtime: Any | None = None,
) -> dict[str, Any] | None:
    compact = normalize_spelling(command)
    resource_aliases = _resource_aliases_for_rule(rule)
    aliases = sorted(resource_aliases, key=len, reverse=True)
    resource_group = "|".join(re.escape(alias) for alias in aliases)

    # 货币走专属分支：金额允许小数（0.25 / 12.50），单位别名来自规则货币
    # 结构（美元/美分/$/灵石……），换算统一经 CurrencyCodec，本层不做 ×100。
    # 同时兼容两种语序：「增加0.25美元」（金额在前）与「加金币5」（单位在前）。
    currency_spec, currency_aliases = _currency_aliases_for_rule(rule)
    currency_group = "|".join(
        re.escape(alias)
        for alias in sorted(currency_aliases, key=len, reverse=True)
    )
    decimal_amount = r"\d+(?:\.\d+)?"
    currency_patterns: tuple[tuple[re.Pattern[str], int], ...] = (
        (re.compile(rf"^给(?P<target>.+?)(?:加|增加|恢复|补充|给予)(?P<amount>{decimal_amount})点?(?P<resource>{currency_group})$"), 1),
        (re.compile(rf"^给(?P<target>.+?)(?:加|增加|恢复|补充|给予)(?P<resource>{currency_group})(?P<amount>{decimal_amount})点?$"), 1),
        (re.compile(rf"^(?P<target>.+?)(?:的)?(?P<resource>{currency_group})(?P<delta>[+-]{decimal_amount})点?$"), 1),
        (re.compile(rf"^(?:扣除|减少)(?P<target>.+?)(?P<amount>{decimal_amount})点?(?P<resource>{currency_group})$"), -1),
        (re.compile(rf"^(?:扣除|减少)(?P<target>.+?)(?P<resource>{currency_group})(?P<amount>{decimal_amount})点?$"), -1),
        (re.compile(rf"^(?:give|add)(?P<amount>{decimal_amount})(?P<resource>{currency_group})(?:to)?(?P<target>.+)$"), 1),
        (re.compile(rf"^(?:remove|subtract)(?P<amount>{decimal_amount})(?P<resource>{currency_group})(?:from)?(?P<target>.+)$"), -1),
    )

    currency_match: re.Match[str] | None = None
    currency_sign = 1
    for pattern, candidate_sign in currency_patterns:
        currency_match = pattern.fullmatch(compact)
        if currency_match:
            currency_sign = candidate_sign
            break

    match: re.Match[str] | None = None
    sign = 1
    delta = 0
    unit: CurrencyUnit | None = None
    if currency_match and currency_match.group("resource") in currency_aliases:
        resource_alias = currency_match.group("resource")
        unit = currency_aliases[resource_alias]
        resource_key = "currency"
        try:
            delta = _parse_currency_delta(
                currency_match, sign=currency_sign, spec=currency_spec, unit=unit,
            )
        except CurrencySystemError as exc:
            return {"error": str(exc), "error_code": "gm_command_rejected"}
    else:
        currency_match = None
        generic_patterns: tuple[tuple[re.Pattern[str], int], ...] = (
            (re.compile(rf"^给(?P<target>.+?)(?:加|增加|恢复|补充|给予)(?P<resource>{resource_group})(?P<amount>\d+)点?$"), 1),
            (re.compile(rf"^(?P<target>.+?)(?:的)?(?P<resource>{resource_group})(?P<delta>[+-]\d+)点?$"), 1),
            (re.compile(rf"^(?:扣除|减少)(?P<target>.+?)(?P<resource>{resource_group})(?P<amount>\d+)点?$"), -1),
            (re.compile(rf"^(?:扣除|减少)(?P<target>.+?)(?P<amount>\d+)点?(?P<resource>{resource_group})$"), -1),
            (re.compile(rf"^(?:give|add)(?P<amount>\d+)(?P<resource>{resource_group})(?:to)?(?P<target>.+)$"), 1),
            (re.compile(rf"^(?:remove|subtract)(?P<amount>\d+)(?P<resource>{resource_group})(?:from)?(?P<target>.+)$"), -1),
        )
        for pattern, candidate_sign in generic_patterns:
            match = pattern.fullmatch(compact)
            if match:
                sign = candidate_sign
                break
        if not match:
            return None
        resource_alias = match.group("resource")
        resource_key = resource_aliases[resource_alias]
        raw_delta = match.groupdict().get("delta")
        delta = int(raw_delta) if raw_delta else sign * int(match.group("amount"))
    if delta == 0:
        return error_payload(f"{_NS}.delta_zero", code="delta_zero")

    target_source = currency_match or match
    user_id, error = _resolve_gm_command_target(
        instance, target_source.group("target")
    )
    if error:
        return {"error": error, "error_code": "gm_command_rejected"}
    character_sheet = instance.get_character_sheet(user_id)
    allowed_resources = {
        "currency",
        *(
            str(spec.get("key") or "")
            for spec in (rule.resource_schema if rule else [])
        ),
    }
    if (
        resource_key not in allowed_resources
        and get_resource(character_sheet, resource_key) is None
    ):
        return {"error": t("webui.services.game_master.resource_missing_in_rule", resource_alias=resource_alias), "error_code": "game_master_resource_missing_in_rule"}
    before_resource = (
        None
        if resource_key == "currency"
        else get_resource(character_sheet, resource_key)
    )
    before = (
        int(character_sheet.get("gold", 0) or 0)
        if resource_key == "currency"
        else int(
            (before_resource or {}).get(
                "current", character_sheet.get(resource_key, 0)
            )
            or 0
        )
    )
    after = apply_resource_delta(character_sheet, resource_key, delta, rule)
    actual_delta = after - before
    revived = False
    canonical_dead = False
    if isinstance(runtime, CharacterDeathStateRuntime):
        canonical_dead = runtime.character_needs_revival(instance, user_id)
    if resource_key == "hp" and after > 0 and (character_sheet.get("deceased") or canonical_dead):
        character_sheet["deceased"] = False
        character_sheet.pop("death_round", None)
        revived = True
    if resource_key == "hp" and after > 0:
        wake_character(character_sheet)
    result = {
        "uid": user_id,
        "character_name": (
            instance.players.get(user_id, {}).get("character_name") or user_id
        ),
        "resource": resource_key,
        "resource_label": _resource_display_label(
            resource_key, resource_alias, rule
        ),
        "requested_delta": delta,
        "actual_delta": actual_delta,
        "before": before,
        "after": after,
        "revived": revived,
    }
    if currency_match and unit is not None:
        # 小数货币只透出格式化后的显示金额，避免把 canonical base-unit
        # 整数当成展示值（25 美分显示为 $0.25）。
        result["resource_label"] = unit.name
        result["display_before"] = format_currency_amount(before, currency_spec)
        result["display_after"] = format_currency_amount(after, currency_spec)
        result["display_delta"] = format_currency_amount(actual_delta, currency_spec)
    return result


def _resolve_gm_command_target(
    instance: Any,
    raw_target: str,
    *,
    prefer_deceased: bool = False,
) -> tuple[str, str] | tuple[None, str]:
    target = re.sub(r"\s+", "", raw_target).strip("的")
    for pattern in (
        r"^(?:名为|名字是|名字叫|叫做|叫|角色名为)(.+?)(?:的)?(?:人|玩家|角色)?$",
        r"^(?:玩家|角色)(?:名为|叫做|叫)(.+)$",
    ):
        wrapped = re.fullmatch(pattern, target, flags=re.IGNORECASE)
        if wrapped:
            target = wrapped.group(1).strip("的")
            break
    # The command is casefolded before parsing, so character names compare the
    # same way (a GM typing `alice hit points -5` still targets `Alice`).
    target = target.casefold()
    for user_id, player in instance.players.items():
        name = str(player.get("character_name") or "")
        if target in {
            str(user_id).casefold(),
            re.sub(r"\s+", "", name).casefold(),
        }:
            return str(user_id), ""
    generic_targets = {
        "用户", "玩家", "冒险者", "角色", "当前玩家", "当前角色",
        "user", "player", "adventurer", "currentplayer", "currentcharacter",
    }
    if target in generic_targets:
        if len(instance.players) == 1:
            user_id = next(iter(instance.players))
            return user_id, ""
        if prefer_deceased:
            deceased = [
                str(user_id)
                for user_id in instance.players
                if bool(instance.get_character_sheet(user_id).get("deceased"))
            ]
            if len(deceased) == 1:
                return deceased[0], ""
        names = [
            str(player.get("character_name") or user_id)
            for user_id, player in instance.players.items()
        ]
        return None, (
            "当前有多名玩家，请写明角色名（可用："
            + "、".join(names)
            + "），例如“复活" + names[0] + "”"
        )
    names = [
        str(player.get("character_name") or user_id)
        for user_id, player in instance.players.items()
    ]
    suffix = f"；可用角色：{'、'.join(names)}" if names else ""
    return None, f"找不到角色：{raw_target}{suffix}"


def _normalize_revive_method(raw: str) -> str:
    """GM 指令里的复活方式归一化为 `spell` / `npc` / `natural`（§2）。"""

    from src.engine.revival import revival_method

    return revival_method(re.sub(r"\s+", "", raw or ""))


def _parse_gm_revive_command(
    instance: Any, command: str,
) -> dict[str, Any] | None:
    compact = re.sub(r"\s+", "", command)
    match = re.fullmatch(
        r"(?:复活|救活)(?P<target>.+?)(?:[:：(\-（](?P<method>[^:：()（）]+)[)）]?)?",
        compact,
        flags=re.IGNORECASE,
    )
    if not match:
        match = re.fullmatch(
            r"revive(?P<target>.+?)(?:[:(\-](?P<method>[^:()]+)\)?)?",
            compact,
            flags=re.IGNORECASE,
        )
    if not match:
        return None
    user_id, error = _resolve_gm_command_target(
        instance,
        match.group("target"),
        prefer_deceased=True,
    )
    if error:
        return {"error": error, "error_code": "gm_command_rejected"}
    method = _normalize_revive_method(
        match.groupdict().get("method") or "spell"
    )
    return {"uid": user_id, "method": method}


class GameMasterService:
    """GM transactions with explicit instance, rule, recap, and save dependencies."""

    def __init__(self, dependencies: GameMasterDependencies) -> None:
        self._dependencies = dependencies

    def _instance(self, game_key: str) -> Any | None:
        return self._dependencies.get_instance(
            self._dependencies.parse_game_key(game_key)
        )

    def _sync_revived_character(
        self, instance: Any, user_id: str, runtime: Any | None = None,
    ) -> None:
        if runtime is None:
            if self._dependencies.load_runtime is None:
                return
            runtime = self._dependencies.load_runtime(instance)
        if isinstance(runtime, CharacterRevivalRuntime):
            runtime.on_character_revived(instance, str(user_id))

    async def rollback_round(self, game_key: str) -> dict[str, Any]:
        instance = self._instance(game_key)
        if not instance:
            return error_payload(f"{_NS}.game_not_found", code="game_not_found")
        async with instance.authoritative_write() as write_entered:
            if not write_entered:
                return self._rewrite_conflict()
            if self._instance(game_key) is not instance:
                return self._stale_run()
            return await self._rollback_round_authority(instance)

    async def _rollback_round_authority(self, instance: Any) -> dict[str, Any]:
        # Read under the same authority gate as the rollback itself: the newest
        # entry decides whether the narrative memory can be put back.
        narrative_restored = not instance.log or entry_restores_narrative_state(instance.log[-1])
        try:
            round_number = await instance.rollback_last_round()
        except MissingProgressionSnapshot:
            return error_payload(
                f"{_NS}.rollback_missing_progression", code="rollback_missing_progression",
            )
        if round_number is None:
            return {"ok": False, "error": t("webui.services.game_master.no_previous_round"), "error_code": "game_master_no_previous_round"}
        record_health_event(
            instance,
            component="gm_control",
            code="GM_ROLLBACK",
            severity="info",
            title="GM 回退",
            message=f"已撤回到第 {round_number} 轮开始前的玩家状态。",
            impact="上一轮叙事日志已移除，玩家公开状态已恢复到快照。",
            fallback="rollback_snapshot",
            repair_hint="如果仍不满意，可继续用 GM 指令修正下一次判定。",
        )
        if not narrative_restored:
            # 旧条目没有叙事侧 before-image：已确认事项 / 场景 / 摘要 / 剧情追踪 /
            # 谜题保持原样，不能假装已经还原。
            record_health_event(
                instance,
                component="gm_control",
                code="GM_ROLLBACK_NARRATIVE_KEPT",
                severity="warning",
                title=t("webui.services.game_master.rollback_narrative_kept_title"),
                message=t("webui.services.game_master.rollback_narrative_kept_message"),
                impact=t("webui.services.game_master.rollback_narrative_kept_impact"),
                fallback="legacy_entry_without_narrative_state",
                repair_hint=t("webui.services.game_master.rollback_narrative_kept_repair_hint"),
            )
        await self._dependencies.save_instance(instance)
        external_effects_committed = True
        if self._dependencies.drain_economy_outbox is not None:
            external_effects_committed = await self._dependencies.drain_economy_outbox(
                instance,
            )
        return {
            "ok": True,
            "message": t("webui.services.game_master.rolled_back_to_round", round_number=round_number),
            "external_effects_committed": external_effects_committed,
        }

    async def generate_story_recap(self, game_key: str) -> dict[str, Any]:
        """Generate and persist a public recap without a synthetic round."""

        instance = self._instance(game_key)
        if not instance:
            return error_payload(f"{_NS}.game_not_found", code="game_not_found")
        if self._dependencies.generate_recap is None:
            return {"ok": False, "error": t("webui.services.game_master.system_not_ready"), "error_code": "game_master_system_not_ready"}
        result = await self._dependencies.generate_recap(instance)
        if result.get("ok"):
            await self._dependencies.save_instance(instance)
        return result

    async def command(
        self, game_key: str, command: str, mode: str = "note",
    ) -> dict[str, Any]:
        instance = self._instance(game_key)
        if not instance:
            return error_payload(f"{_NS}.game_not_found", code="game_not_found")
        normalized = (command or "").strip().lower()
        if mode != "rollback" and normalized in {"/pause", "/resume"}:
            if instance.state == GameState.ENDED:
                return error_payload(
                    f"{_NS}.cannot_resume_ended_game"
                    if normalized == "/resume"
                    else f"{_NS}.cannot_pause_in_current_state",
                    code=(
                        "cannot_resume_ended_game"
                        if normalized == "/resume"
                        else "cannot_pause_in_current_state"
                    ),
                )
        async with instance.authoritative_write() as write_entered:
            if not write_entered:
                return self._rewrite_conflict()
            if self._instance(game_key) is not instance:
                return self._stale_run()
            return await self._command_authority(instance, game_key, command, mode)

    async def _command_authority(
        self, instance: Any, game_key: str, command: str, mode: str,
    ) -> dict[str, Any]:
        command = (command or "").strip()
        if mode == "rollback":
            return await self._rollback_round_authority(instance)
        if not command:
            return error_payload(f"{_NS}.gm_command_empty", code="gm_command_empty")

        normalized = command.lower()
        if normalized in {"/pause", "/resume"}:
            return await self._lifecycle_command_authority(instance, normalized)

        rule = self._dependencies.load_rule(instance)
        runtime = None
        if self._dependencies.load_runtime is not None:
            try:
                runtime = self._dependencies.load_runtime(instance)
            except Exception:  # noqa: BLE001 - a missing adapter must not block legacy GM commands
                logger.warning("规则运行时加载失败，跳过 canonical 复活检查", exc_info=True)
        resource_change = _parse_gm_resource_change(instance, command, rule, runtime)
        if resource_change:
            if resource_change.get("error"):
                return {
            "ok": False,
            "error": resource_change["error"],
            "error_code": str(resource_change.get("error_code") or "gm_resource_change_failed"),
        }
            if resource_change.get("revived"):
                self._sync_revived_character(instance, str(resource_change["uid"]), runtime)
            record_health_event(
                instance,
                component="gm_control",
                code="GM_RESOURCE_CHANGE",
                severity="info",
                title="GM 数值修正",
                message=(
                    f"{resource_change['character_name']} · "
                    f"{resource_change['resource_label']} "
                    f"{resource_change['before']} → {resource_change['after']}"
                    + ("，已复活" if resource_change["revived"] else "")
                ),
                impact="数值已由服务端直接写入角色卡，不依赖模型输出。",
                fallback="direct_state_update",
                repair_hint="如修正有误，可提交相反数值恢复。",
            )
            await self._dependencies.save_instance(instance)
            triggered = check_resource_triggers(
                instance, str(resource_change.get("uid") or ""), rule
            )
            return {
                "ok": True,
                "message": (
                    f"{resource_change['character_name']}的"
                    f"{resource_change['resource_label']}："
                    f"{resource_change['before']} → {resource_change['after']}"
                    + ("，已复活" if resource_change["revived"] else "")
                ),
                "kind": "resource_update",
                "resource_update": resource_change,
                "triggered": triggered,
            }

        revive = _parse_gm_revive_command(instance, command)
        if revive:
            if revive.get("error"):
                return {
            "ok": False,
            "error": revive["error"],
            "error_code": str(revive.get("error_code") or "gm_revive_failed"),
        }
            character_sheet = instance.get_character_sheet(revive["uid"])
            if not revive_character(character_sheet, revive["method"]):
                return error_payload(f"{_NS}.character_not_dead", code="character_not_dead")
            instance.set_character_sheet(revive["uid"], character_sheet)
            self._sync_revived_character(instance, str(revive["uid"]))
            await self._dependencies.save_instance(instance)
            name = (
                instance.players[revive["uid"]].get("character_name")
                or revive["uid"]
            )
            # 复活方式现在是对局内容里的 code：渲染成对局语言的标签再写进事件。
            from src.engine.intent.locale_messages import locale_message

            method_label = locale_message(
                instance.language, f"revival_method_{revive['method']}", revive["method"],
            )
            record_health_event(
                instance,
                component="gm_control",
                code="GM_REVIVE",
                severity="info",
                title="GM 复活",
                message=f"{name} 已复活（{method_label}）",
                impact="角色死亡状态已清除，HP 按复活方式恢复。",
                fallback="direct_state_update",
            )
            return {
                "ok": True,
                "message": t("webui.services.game_master.revived", name=name, method=method_label),
                "kind": "revive",
            }

        target_round = progression.current_round(instance)
        if instance.state != GameState.ACTIVE_ACTION:
            target_round += 1
        instance.add_gm_directive({
            "id": uuid.uuid4().hex,
            "text": command,
            "created_at": time.time(),
            "target_round": target_round,
        })
        record_health_event(
            instance,
            component="gm_control",
            code="GM_COMMAND",
            severity="info",
            title="GM 私密叙事指令",
            message=command,
            impact="下一轮会私密注入 GM 上下文；不参与行动检定，也不出现在玩家日志中。",
            fallback="private_directive",
            repair_hint="如果指令写错，可撤回上一轮或追加新的 GM 修正指令覆盖。",
        )
        await self._dependencies.save_instance(instance)
        return {
            "ok": True,
            "kind": "directive",
            "message": t("webui.services.game_master.private_command_queued"),
        }

    async def _lifecycle_command_authority(
        self, instance: Any, normalized: str,
    ) -> dict[str, Any]:
        in_flight = callable(getattr(instance, "round_processing_in_flight", None)) and instance.round_processing_in_flight()
        proc_lock = getattr(instance, "_process_lock", None)
        processing = bool(in_flight or (proc_lock is not None and proc_lock.locked()))
        if normalized == "/pause":
            if instance.state == GameState.PAUSED:
                return error_payload(f"{_NS}.game_already_paused", code="game_already_paused")
            if instance.state == GameState.ACTIVE_JUDGMENT or processing:
                return error_payload(f"{_NS}.cannot_pause_during_judgment", code="cannot_pause_during_judgment")
            if instance.state != GameState.ACTIVE_ACTION:
                return error_payload(f"{_NS}.cannot_pause_in_current_state", code="cannot_pause_in_current_state")
            await instance.pause()
            if instance.state != GameState.PAUSED:
                return error_payload(f"{_NS}.cannot_pause_in_current_state", code="cannot_pause_in_current_state")
            await self._dependencies.save_instance(instance)
            return {
                "ok": True,
                "kind": "pause",
                "state": instance.state.value,
                "message": t(f"{_NS}.game_paused"),
            }
        if instance.state == GameState.ENDED:
            return error_payload(f"{_NS}.cannot_resume_ended_game", code="cannot_resume_ended_game")
        if instance.state == GameState.ACTIVE_JUDGMENT or processing:
            return error_payload(f"{_NS}.cannot_resume_during_judgment", code="cannot_resume_during_judgment")
        if instance.state != GameState.PAUSED:
            return error_payload(f"{_NS}.game_not_paused", code="game_not_paused")
        await instance.resume()
        if instance.state == GameState.PAUSED:
            return error_payload(f"{_NS}.cannot_resume_in_current_state", code="cannot_resume_in_current_state")
        await self._dependencies.save_instance(instance)
        return {
            "ok": True,
            "kind": "resume",
            "state": instance.state.value,
            "message": t(f"{_NS}.game_resumed"),
        }

    async def private_message(
        self, game_key: str, user_id: str, text: str,
    ) -> dict[str, Any]:
        instance = self._instance(game_key)
        if not instance:
            return error_payload(f"{_NS}.game_not_found", code="game_not_found")
        async with instance.authoritative_write() as write_entered:
            if not write_entered:
                return self._rewrite_conflict()
            if self._instance(game_key) is not instance:
                return self._stale_run()
            return await self._private_message_authority(instance, user_id, text)

    async def _private_message_authority(
        self, instance: Any, user_id: str, text: str,
    ) -> dict[str, Any]:
        user_id = (user_id or "").strip()
        text = (text or "").strip()
        if user_id not in instance.players:
            return error_payload(f"{_NS}.target_player_missing", code="player_not_found")
        if not text:
            return {"ok": False, "error": t("webui.services.game_master.whisper_required"), "error_code": "game_master_whisper_required"}
        instance.append_private_message(user_id, {
            "round": progression_state.round_value(instance),
            "text": text,
            "source": "gm",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        await self._dependencies.save_instance(instance)
        return {"ok": True, "message": t("webui.services.game_master.whisper_sent")}

    @staticmethod
    def _rewrite_conflict() -> dict[str, Any]:
        return {
            "ok": False,
            "code": "REWRITE_IN_PROGRESS",
            "error": t("webui.services.game_master.rewriting_wait_and_retry"), "error_code": "REWRITE_IN_PROGRESS",
        }

    @staticmethod
    def _stale_run() -> dict[str, Any]:
        return {"ok": False, "code": "STALE_RUN", "error": t("webui.services.game_master.game_restarted_refresh_and_retry"), "error_code": "STALE_RUN"}

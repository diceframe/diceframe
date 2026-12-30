"""GM initiated, independent dice requests."""
from __future__ import annotations
from contextlib import AsyncExitStack
from dataclasses import dataclass
import inspect
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable
from uuid import uuid4
from src.engine.dice_rng import parse_dice_expression, roll
from src.engine.modules import checks, progression_state, session_stats
from src.engine.visibility_rules import manual_roll_visible_to
from src.webui.errors import error_payload
from src.webui.run_write_admission import read_only_payload

# 防止自由掷骰无限堆积导致存档膨胀；超限时仅裁剪最旧的已完成 quick 自由掷骰。
MAX_QUICK_ROLLS_PER_INSTANCE = 200

@dataclass(frozen=True)
class ManualRollDependencies:
    parse_game_key: Callable[[str], tuple[str, ...]]
    get_instance: Callable[[tuple[str, ...]], Any | None]
    save_instance: Callable[[Any], Awaitable[None]]
    load_rule: Callable[[Any], Any | None] | None = None
    # G4：技能/属性检定由规则集结算。通用服务只转发，不认 D&D 的属性表。
    # None 表示当前组合没有运行时，技能检定不可用（fail closed）。
    resolve_check: Callable[[Any, str, dict], Any] | None = None


_CHECK_KEYS = frozenset({
    "ability", "skill", "dc",
    "advantage_sources", "disadvantage_sources", "passive",
})
_MAX_CHECK_SOURCES = 8
_MAX_SOURCE_LENGTH = 200


def _validated_sources(raw: object) -> list[str]:
    if isinstance(raw, (str, bytes)) or not isinstance(raw, (list, tuple)):
        raise ValueError("check_invalid")
    if len(raw) > _MAX_CHECK_SOURCES:
        raise ValueError("check_invalid")
    labels: list[str] = []
    for item in raw:
        if (
            not isinstance(item, str)
            or not item.strip()
            or len(item.strip()) > _MAX_SOURCE_LENGTH
        ):
            raise ValueError("check_invalid")
        labels.append(item.strip())
    return labels


def _validated_check(value: object) -> dict[str, Any]:
    """One table-facing check: an ability or a skill, plus the DC the GM set.

    ``advantage_sources`` / ``disadvantage_sources`` are labels (why the roll
    has Advantage or Disadvantage), not numbers; settlement cancels the two
    lists.  ``passive`` asks for 10 + modifier instead of a roll.
    """

    if not isinstance(value, dict) or set(value) - _CHECK_KEYS:
        raise ValueError("check_invalid")
    ability = str(value.get("ability") or "").strip()
    skill = str(value.get("skill") or "").strip()
    if not ability and not skill:
        raise ValueError("check_invalid")
    if ability and skill:
        raise ValueError("check_both_ability_and_skill")
    dc = value.get("dc")
    if isinstance(dc, bool) or not isinstance(dc, int) or not 1 <= dc <= 100:
        raise ValueError("check_invalid")
    check: dict[str, Any] = {"ability": ability, "skill": skill, "dc": int(dc)}
    for key in ("advantage_sources", "disadvantage_sources"):
        if key in value and value[key] is not None:
            check[key] = _validated_sources(value[key])
    if "passive" in value:
        if not isinstance(value["passive"], bool):
            raise ValueError("check_invalid")
        check["passive"] = value["passive"]
    return check

def _now() -> str: return datetime.now(timezone.utc).isoformat()

class ManualRollService:
    def __init__(self, deps: ManualRollDependencies): self.d = deps
    def _inst(self, key): return self.d.get_instance(self.d.parse_game_key(key))
    def _rule(self, inst): return self.d.load_rule(inst) if self.d.load_rule else None
    @staticmethod
    def _visible(req, uid, gm_uid="", *, is_gm: bool = False):
        return manual_roll_visible_to(
            req,
            viewer_uid=uid,
            viewer_is_gm=bool(is_gm) or (bool(uid) and uid == gm_uid),
        )
    def list(self, key, uid, *, is_gm: bool = False):
        inst=self._inst(key)
        if not inst: return None
        return [r for r in checks.manual_roll_requests(inst) if self._visible(r, uid, inst.gm_uid, is_gm=is_gm)]

    @staticmethod
    def _purpose(value: object) -> str:
        normalized = str(value or "").strip().lower()
        return normalized if normalized in {"free", "check", "contest"} else "free"

    @staticmethod
    def _include_in_ai_context(purpose: str, value: object) -> bool:
        # AI 上下文契约：检定/对抗结果服务端强制收录；自由投掷默认不收录，
        # 仅当客户端发来 JSON 真布尔 true 时才收录（字符串 "true"/数字 1 等
        # 一律视为 False，存严格布尔）。
        # 旧存档缺失字段时由读取方按同一规则解释（context_builder.format_manual_roll_context）。
        if purpose in {"check", "contest"}: return True
        return value is True

    @staticmethod
    def _comparison(value: object, rule: Any | None) -> str:
        raw = str(value or "").strip().lower()
        if raw in {"at_least", "at_most"}:
            return raw
        # CoC percentile checks succeed below the target; d20-style checks
        # succeed at or above it. This remains a generic dice contract.
        return "at_most" if str(getattr(rule, "dice_system", "d20")).lower() == "d100" else "at_least"
    async def _enter_write(self, stack: AsyncExitStack, inst: Any) -> dict[str, Any] | None:
        gate = getattr(inst, "authoritative_write", None)
        if not callable(gate):
            return None
        entered = await stack.enter_async_context(gate())
        return None if entered else read_only_payload(inst)

    async def create(self,key,uid,body,*,is_gm:bool=False):
        inst=self._inst(key)
        if not inst: return error_payload("webui.services.manual_rolls.game_not_found", code="game_not_found")
        caller_is_gm = bool(is_gm) or (bool(uid) and uid == inst.gm_uid)
        if not caller_is_gm: return error_payload("webui.services.manual_rolls.gm_only", code="gm_only")
        async with AsyncExitStack() as stack:
            denied = await self._enter_write(stack, inst)
            if denied is not None:
                return denied
            return await self._create_locked(inst, uid, body, caller_is_gm=caller_is_gm)

    async def _create_locked(self, inst, uid, body, *, caller_is_gm: bool):
        actor_uid = str(uid or getattr(inst, "gm_uid", "") or "").strip()
        if str(body.get("run_id") or "") != inst.run_id: return error_payload("webui.services.manual_rolls.run_changed", code="manual_rolls_run_changed")
        try: formula = parse_dice_expression(body.get("formula","d20")).formula
        except ValueError: return error_payload("webui.services.manual_rolls.formula_invalid", code="manual_roll_request_invalid")
        targets=[str(x).strip() for x in (body.get("target_uids") or []) if str(x).strip() in inst.players]
        if not targets: return error_payload("webui.services.manual_rolls.targets_required", code="manual_rolls_targets_required")
        purpose = self._purpose(body.get("purpose"))
        check = body.get("check")
        try:
            check = _validated_check(check) if check is not None else None
        except ValueError as exc:
            if str(exc) == "check_both_ability_and_skill":
                return error_payload("webui.services.manual_rolls.check_both_ability_and_skill", code="manual_roll_request_invalid")
            return error_payload("webui.services.manual_rolls.check_invalid", code="manual_roll_request_invalid")
        if check is not None and purpose != "check":
            return error_payload("webui.services.manual_rolls.purpose_mismatch", code="manual_roll_purpose_mismatch")
        if check is not None and self.d.resolve_check is None:
            return error_payload("webui.services.manual_rolls.checks_unsupported", code="manual_roll_checks_unsupported")
        rule = self._rule(inst)
        comparison = self._comparison(body.get("comparison"), rule)
        if check is not None and comparison == "at_most":
            return error_payload("webui.services.manual_rolls.comparison_invalid", code="manual_roll_comparison_invalid")
        target = None
        if purpose == "check":
            # check 块自带 DC；旧的裸公式检定仍从 body.target 取目标值。
            raw_target = check["dc"] if check is not None else body.get("target")
            try:
                target = int(raw_target)
            except (TypeError, ValueError):
                return error_payload("webui.services.manual_rolls.target_required", code="manual_rolls_target_required")
            if not 1 <= target <= 10000:
                return error_payload("webui.services.manual_rolls.target_out_of_range", code="manual_rolls_target_out_of_range")
        op=str(body.get("operation_id") or "").strip()
        if not op or len(op)>128: return error_payload("webui.services.manual_rolls.operation_id_invalid", code="manual_rolls_operation_id_invalid")
        for old in checks.manual_roll_requests(inst):
            if old.get("operation_id")==op:
                return {"ok":True,"request":old,"idempotent":True}
        session_stats.require_writable(inst)
        checks.require_writable(inst)
        req={"check":check,"id":f"mr_{uuid4().hex}","operation_id":op,"run_id":inst.run_id,"round_number":progression_state.round_value(inst),"created_by":actor_uid,"created_at":_now(),"label":str(body.get("label") or "")[:200],"formula":formula,"purpose":purpose,"target":target,"comparison":comparison,"include_in_ai_context":self._include_in_ai_context(purpose,body.get("include_in_ai_context")),"visibility":"private" if body.get("visibility")=="private" else "party","target_uids":targets,"target_names":{u:inst.players[u].get("character_name") or u for u in targets},"status":"pending","results":{}}
        if check is not None and check.get("passive") is True:
            # A passive check rolls nothing: 10 + modifier is compared with the
            # DC right here, so the request is already settled when created.
            results, err = await self._settle_passive(inst, check, targets, actor_uid, comparison)
            if err is not None:
                return err
            req["results"] = results
            req["status"] = "resolved"
        checks.add_manual_roll_request(inst, req); session_stats.touch(inst); await self.d.save_instance(inst)
        return {"ok":True,"request":req}

    async def _settle_passive(self, inst, check, targets, uid, comparison):
        resolve_check = self.d.resolve_check
        if resolve_check is None:
            return None, error_payload("webui.services.manual_rolls.checks_unsupported", code="manual_roll_checks_unsupported")
        results = {}
        for target_uid in targets:
            resolved = resolve_check(inst, target_uid, check)
            resolved = await resolved if inspect.isawaitable(resolved) else resolved
            if not isinstance(resolved, dict) or "total" not in resolved:
                return None, error_payload("webui.services.manual_rolls.result_invalid", code="manual_roll_result_invalid")
            value = {**resolved, "rolled_by": uid, "rolled_at": _now()}
            value["target"] = int(check["dc"])
            value["comparison"] = str(comparison or "at_least")
            value["verdict"] = "success" if value.get("success") else "failure"
            value.setdefault("formula", "d20")
            results[target_uid] = value
        return results, None
    async def resolve(self,key,uid,rid,body,*,is_gm:bool=False):
        inst=self._inst(key)
        if not inst: return error_payload("webui.services.manual_rolls.game_not_found", code="game_not_found")
        async with AsyncExitStack() as stack:
            denied = await self._enter_write(stack, inst)
            if denied is not None:
                return denied
            return await self._resolve_locked(inst, uid, rid, body, is_gm=is_gm)

    async def _resolve_locked(self, inst, uid, rid, body, *, is_gm: bool = False):
        req=next((r for r in checks.manual_roll_requests(inst) if r.get("id")==rid),None)
        if not req or req.get("run_id")!=body.get("run_id"): return error_payload("webui.services.manual_rolls.request_missing", code="manual_rolls_request_missing")
        target=str(body.get("target_uid") or uid)
        caller_is_gm = bool(is_gm) or (bool(uid) and uid == inst.gm_uid)
        if target not in req.get("target_uids",[]) or (uid!=target and not caller_is_gm): return error_payload("webui.services.manual_rolls.not_allowed_to_roll", code="manual_rolls_not_allowed_to_roll")
        roller_uid = str(uid or (getattr(inst, "gm_uid", "") if caller_is_gm else "")).strip()
        if req.get("status") == "cancelled": return error_payload("webui.services.manual_rolls.request_cancelled", code="manual_rolls_request_cancelled")
        if target in req["results"]:
            # An earlier save may have failed after the result was recorded.
            await self.d.save_instance(inst)
            return {"ok":True,"result":req["results"][target],"idempotent":True}
        session_stats.require_writable(inst)
        checks.require_writable(inst)
        check = req.get("check")
        if isinstance(check, dict) and self.d.resolve_check is not None:
            resolved = self.d.resolve_check(inst, target, check)
            resolved = await resolved if inspect.isawaitable(resolved) else resolved
            if not isinstance(resolved, dict) or "total" not in resolved:
                return error_payload("webui.services.manual_rolls.result_invalid", code="manual_roll_result_invalid")
            value = {**resolved, "rolled_by": roller_uid, "rolled_at": _now()}
            value["target"] = int(check["dc"])
            value["comparison"] = str(req.get("comparison") or "at_least")
            value["verdict"] = "success" if value.get("success") else "failure"
            value.setdefault("formula", "d20")
        else:
            result=roll(req["formula"]); value={"formula":result.formula,"rolls":result.rolls,"modifier":result.modifier,"total":result.total,"natural":result.natural,"faces":list(result.faces or []),"rolled_by":roller_uid,"rolled_at":_now()}
        if check is None and req.get("purpose") == "check" and req.get("target") is not None:
            value["target"] = int(req["target"])
            value["comparison"] = str(req.get("comparison") or "at_least")
            value["verdict"] = "success" if (
                value["total"] >= value["target"]
                if value["comparison"] == "at_least" else value["total"] <= value["target"]
            ) else "failure"
        req["results"][target]=value
        if all(u in req["results"] for u in req["target_uids"]):
            if req.get("purpose") == "contest":
                totals = {u: int(item.get("total", 0)) for u, item in req["results"].items()}
                # 百分制（at_most）规则低者为佳；d20 式（at_least）高者为佳。
                pick = min if str(req.get("comparison") or "at_least") == "at_most" else max
                best = pick(totals.values()) if totals else 0
                winners = {u for u, total in totals.items() if total == best}
                for target_uid, item in req["results"].items():
                    item["verdict"] = "winner" if target_uid in winners else "loss"
            req["status"]="resolved"
        session_stats.touch(inst); await self.d.save_instance(inst); return {"ok":True,"result":value,"request":req}
    async def cancel(self,key,uid,rid,body,*,is_gm:bool=False):
        inst=self._inst(key)
        caller_is_gm = bool(is_gm) or (bool(uid) and uid == getattr(inst, "gm_uid", None))
        if not inst or not caller_is_gm: return error_payload("webui.services.manual_rolls.gm_only", code="gm_only")
        async with AsyncExitStack() as stack:
            denied = await self._enter_write(stack, inst)
            if denied is not None:
                return denied
            return await self._cancel_locked(inst, rid, body)

    async def _cancel_locked(self, inst, rid, body):
        req=next((r for r in checks.manual_roll_requests(inst) if r.get("id")==rid),None)
        if not req or req.get("run_id")!=body.get("run_id"): return error_payload("webui.services.manual_rolls.request_missing", code="manual_rolls_request_missing")
        # A fully rolled request is final: cancelling it would drop its results from the AI context.
        if req.get("status") == "resolved": return {**error_payload("webui.services.manual_rolls.request_already_resolved", code="manual_rolls_request_already_resolved"), "request":req}
        if req.get("status") == "cancelled": return {"ok":True,"request":req,"idempotent":True}
        session_stats.require_writable(inst)
        checks.require_writable(inst)
        req["status"]="cancelled"; req["cancel_reason"]=str(body.get("reason") or "")[:200]; session_stats.touch(inst); await self.d.save_instance(inst); return {"ok":True,"request":req}

    @staticmethod
    def _prune_old_quick_rolls(inst: Any) -> None:
        items = checks.manual_roll_requests(inst)
        quick_indices = [
            idx for idx, item in enumerate(items)
            if isinstance(item, dict)
            and item.get("source") == "quick"
            and item.get("purpose") == "free"
            and item.get("status") == "resolved"
        ]
        overflow = len(quick_indices) - MAX_QUICK_ROLLS_PER_INSTANCE
        if overflow <= 0:
            return
        drop = set(quick_indices[:overflow])
        checks.replace_manual_roll_requests(inst, [item for idx, item in enumerate(items) if idx not in drop])

    async def quick_roll(self, key: str, uid: str, body: dict[str, Any], *, is_gm: bool = False) -> dict[str, Any]:
        """Any table member (player or GM) performs an immediate one-step free roll."""
        inst = self._inst(key)
        if not inst:
            return error_payload("webui.services.manual_rolls.game_not_found", code="game_not_found")
        actor_uid = str(uid or (getattr(inst, "gm_uid", "") if is_gm else "")).strip()
        caller_is_gm = bool(is_gm) or (bool(actor_uid) and actor_uid == getattr(inst, "gm_uid", None))
        is_member = caller_is_gm or (bool(actor_uid) and actor_uid in inst.players)
        if not is_member:
            return error_payload("webui.services.manual_rolls.not_allowed_to_roll", code="manual_rolls_not_allowed_to_roll")
        async with AsyncExitStack() as stack:
            denied = await self._enter_write(stack, inst)
            if denied is not None:
                return denied
            return await self._quick_roll_locked(inst, actor_uid, body, caller_is_gm=caller_is_gm)

    async def _quick_roll_locked(self, inst: Any, actor_uid: str, body: dict[str, Any], *, caller_is_gm: bool) -> dict[str, Any]:
        if str(body.get("run_id") or "") != inst.run_id:
            return error_payload("webui.services.manual_rolls.run_changed", code="manual_rolls_run_changed")
        try:
            formula = parse_dice_expression(body.get("formula", "d20")).formula
        except ValueError:
            return error_payload("webui.services.manual_rolls.formula_invalid")
        op = str(body.get("operation_id") or "").strip()
        if not op or len(op) > 128:
            return error_payload("webui.services.manual_rolls.operation_id_invalid", code="manual_rolls_operation_id_invalid")
        for old in checks.manual_roll_requests(inst):
            # Idempotency is per actor: only the caller's own earlier quick roll
            # satisfies a repeated operation_id, never another member's request.
            if (
                old.get("operation_id") == op
                and old.get("source") == "quick"
                and old.get("created_by") == actor_uid
            ):
                existing_result = (old.get("results") or {}).get(actor_uid)
                return {"ok": True, "request": old, "result": existing_result, "idempotent": True}
        session_stats.require_writable(inst)
        checks.require_writable(inst)
        result = roll(formula)
        now = _now()
        player = inst.players.get(actor_uid) if isinstance(inst.players, dict) else None
        actor_name = (
            str(player.get("character_name") or "").strip()
            if isinstance(player, dict) else ""
        ) or ("GM" if caller_is_gm else actor_uid)
        value = {
            "formula": result.formula,
            "rolls": result.rolls,
            "modifier": result.modifier,
            "total": result.total,
            "natural": result.natural,
            "faces": list(result.faces or []),
            "rolled_by": actor_uid,
            "rolled_at": now,
        }
        rule = self._rule(inst)
        req = {
            "check": None,
            "id": f"mr_{uuid4().hex}",
            "operation_id": op,
            "run_id": inst.run_id,
            "round_number": progression_state.round_value(inst),
            "created_by": actor_uid,
            "created_at": now,
            "label": str(body.get("label") or "")[:200],
            "formula": formula,
            "purpose": "free",
            "source": "quick",
            "target": None,
            "comparison": self._comparison(None, rule),
            "include_in_ai_context": self._include_in_ai_context("free", body.get("include_in_ai_context")),
            "visibility": "private" if body.get("visibility") == "private" else "party",
            "target_uids": [actor_uid],
            "target_names": {actor_uid: actor_name},
            "status": "resolved",
            "results": {actor_uid: value},
        }
        checks.add_manual_roll_request(inst, req)
        self._prune_old_quick_rolls(inst)
        session_stats.touch(inst)
        await self.d.save_instance(inst)
        return {"ok": True, "request": req, "result": value}

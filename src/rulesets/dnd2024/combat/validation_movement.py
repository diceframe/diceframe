"""Movement, escape and stand-up declaration checks.

One of the validation mixins: the engine assembles them into
``CombatValidationMixin``; the class holds no state of its own."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from collections.abc import Mapping
from .primitives import (
    SAVE_ACTION_MAX_TARGETS,
    CombatIntentError,
    auto_escape_for,
    declared_escape,
    save_action_target_ids,
    save_action_target_size_error,
    slot_available,
    stand_up_declaration,
)
from .environment_gates import environment_precondition_error
from .spatial import DOOR_STATES
from .teleport_action import teleport_action_plan


class CombatValidationMovementMixin:
    """Movement, escape and stand-up declaration checks."""

    __slots__ = ()

    if TYPE_CHECKING:
        _actor_view: Any
        _declared_action: Any
        catalog: Any
        _distance: Any
        _spell_target_visible: Any
        _effective_conditions: Any

    def _validate_convert_intent(
        self, intent: dict[str, Any], intent_type: str, actor: dict[str, Any],
        combat: dict[str, Any],
    ) -> None:
        """S0-MM10A：这次 Dash / Disengage / Hide 由哪条能力买单。

        没有 `action_id` 就是普通动作：什么都不用验。有的话，声明必须存在、必须是
        `convert_action`，并且真的授予了这个动词——"能做哪几件事"只有声明一个答案。
        S0-MM24：声明还可以带环境前提（Shadow Stealth 的微光/黑暗），这里按权威
        光照出口校一次。
        """

        if not str(intent.get("action_id") or ""):
            return
        declared = self._declared_action(actor, intent)
        if declared is None or str(declared.get("kind") or "") != "convert_action":
            raise CombatIntentError("this action profile is not available to the actor")
        grants = {str(item) for item in declared.get("grants") or []}
        if intent_type not in grants:
            raise CombatIntentError(
                f"this action does not grant the {intent_type} action"
            )
        if not self._action_usage(actor, str(declared.get("id") or ""))["available"]:
            raise CombatIntentError("this action is not available yet")
        refusal = environment_precondition_error(combat, str(actor["actor_id"]), declared)
        if refusal:
            raise CombatIntentError(refusal)

    def _validate_move_grant(
        self, intent: dict[str, Any], actor: dict[str, Any],
        economy: dict[str, Any],
    ) -> dict[str, Any] | None:
        """S0-MM9C：这次移动是不是由 stat block 的一个动作买单。

        返回动作声明；没有 `action_id` 时返回 None（普通移动）。池在这里验，因为
        动作在结算的第一步就被扣掉——走到一半被墙挡住也不退。
        """

        action_id = str(intent.get("action_id") or "")
        if not action_id:
            return None
        action = self._declared_action(actor, intent)
        if action is None or str(action.get("kind") or "") != "grant_move":
            raise CombatIntentError("move action profile is not available to the actor")
        cost = str(action.get("cost") or "action")
        if int(economy.get(cost, 0) or 0) < 1:
            raise CombatIntentError(f"the {cost.replace('_', ' ')} has already been spent")
        return action

    def _validate_teleport_intent(
        self, instance: Any, combat: dict[str, Any], payload: dict[str, Any],
        actor: dict[str, Any],
    ) -> None:
        """S0-MM22：stat block 的传送动作（间隙落点规则见 `teleport_action`）。"""

        action = self._declared_action(actor, payload)
        if action is None or str(action.get("kind") or "") != "teleport":
            raise CombatIntentError("teleport action profile is not available to the actor")
        if not self._action_usage(actor, str(action["id"]))["available"]:
            raise CombatIntentError("this action is not available yet")
        teleport_action_plan(
            self, instance, combat, str(actor["actor_id"]), action, payload,
        )

    def _validate_form_change_intent(
        self, combat: dict[str, Any], intent: dict[str, Any],
        actor: dict[str, Any],
    ) -> None:
        """S0-MM9B：把 ``form.change`` 收敛到一个声明过的形态，或回到真身。

        ``form_id: null`` 表示"变回 stat block 的样子"，不是"缺字段"：两者必须
        能区分，否则一个漏写的意图会被当成变形回去。
        """

        action = self._declared_action(actor, intent)
        if action is None or str(action.get("kind") or "") != "form_change":
            raise CombatIntentError("form profile is not available to the actor")
        if set(intent) - {
            "intent_id", "type", "expected_version", "submitted_by", "actor_id",
            "action_id", "form_id",
        }:
            raise CombatIntentError("form change intent has unknown field(s)")
        usage = self._action_usage(actor, str(action["id"]))
        if not usage["available"]:
            raise CombatIntentError("this action is not available yet")
        if "form_id" not in intent:
            raise CombatIntentError("form change needs form_id (or null for the true form)")
        form_id = intent.get("form_id")
        if form_id is None:
            if not isinstance(actor.get("form"), dict):
                # 已经是真身：再"变回去"不是一次合法动作，别白花一个附赠动作。
                raise CombatIntentError("the creature is already in its true form")
            return
        declared = {
            str(row.get("id") or "") for row in action.get("forms") or []
            if isinstance(row, dict)
        }
        if not isinstance(form_id, str) or form_id not in declared:
            raise CombatIntentError("form id is not declared by this action")
        current = actor.get("form")
        if isinstance(current, dict) and str(current.get("form_id") or "") == form_id:
            raise CombatIntentError("the creature is already in that form")

    def _validate_save_action_intent(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        actor: dict[str, Any],
    ) -> None:
        """S0-MM3c: name an action the creature has and still may use.

        Availability is checked here rather than during resolution because a
        spent per-day action or a recharge that has not come back must refuse
        the whole intent — and must not consume the creature's action either.
        """

        action = self._declared_action(actor, intent)
        if action is None or str(action.get("kind") or "") != "save_action":
            raise CombatIntentError("save action profile is not available to the actor")
        usage = self._action_usage(actor, str(action["id"]))
        if not usage["available"]:
            raise CombatIntentError("this action is not available yet")
        self._validate_save_action_payload(
            instance, combat, action, actor, intent,
            allowed_keys={
                "intent_id", "type", "expected_version", "submitted_by",
                "actor_id", "target_id", "target_ids", "action_id",
            },
            label="save action",
        )

    def _validate_save_action_payload(
        self, instance: Any, combat: dict[str, Any], action: Mapping[str, Any],
        actor: dict[str, Any], intent: dict[str, Any], *,
        allowed_keys: set[str], label: str,
    ) -> None:
        """Target/area checks shared by ``save_action`` and legendary options."""

        if set(intent) - allowed_keys:
            raise CombatIntentError(f"{label} intent has unknown field(s)")
        # 两种写法同时出现时，"打谁"有两个答案；helper 自己就拒绝，校验层不再
        # 各写一遍。
        target_ids = save_action_target_ids(intent)
        if not target_ids:
            raise CombatIntentError(f"{label} needs a target")
        if len(target_ids) != len(set(target_ids)):
            raise CombatIntentError(f"{label} target is duplicated")
        if not 1 <= len(target_ids) <= SAVE_ACTION_MAX_TARGETS:
            raise CombatIntentError(f"{label} has too many targets")
        if len(target_ids) > 1 and action.get("area") is None:
            # 单体动作打多个目标是不可能的：区域声明才是"能同时影响几人"的
            # 唯一依据，没有它就只能是一个。
            raise CombatIntentError(
                f"this {label} affects a single target; it declares no area"
            )
        for target_id in target_ids:
            target = self._actor_view(instance, combat, target_id)
            if str(target.get("side") or "") == str(actor.get("side") or "") or target["hp"] <= 0:
                raise CombatIntentError(
                    f"{label} target {target_id} must be a living hostile actor"
                )
            size_error = save_action_target_size_error(action, target, target_id)
            if size_error:
                # S0-MM10B："one Medium or smaller creature"。
                raise CombatIntentError(size_error)
            space_error = self._save_action_space_error(
                instance, combat, action, actor, target, target_id,
            )
            if space_error:
                raise CombatIntentError(space_error)
            excluded = action.get("exclude_conditions") or ()
            if excluded:
                conditions = self._effective_conditions(instance, combat, target)
                if any(code in conditions for code in excluded):
                    raise CombatIntentError(
                        f"{label} target {target_id} is already affected"
                    )
            required = action.get("requires_target_conditions") or ()
            if required:
                conditions = self._effective_conditions(instance, combat, target)
                if any(code not in conditions for code in required):
                    raise CombatIntentError(
                        f"{label} target {target_id} lacks a required condition"
                    )

    def _save_action_space_error(
        self, instance: Any, combat: dict[str, Any], action: Mapping[str, Any],
        actor: dict[str, Any], target: dict[str, Any], target_id: str,
    ) -> str | None:
        """Optional range/visibility gate declared by a save action.

        Only actions that print a ``range_ft`` / ``requires_sight`` prerequisite
        are checked, so legacy and plugin stat blocks keep their old behavior.
        Distance comes from the engine's position model; sight reuses the same
        authoritative invisible/negation resolution as spell targeting.
        """
        range_ft = action.get("range_ft")
        if isinstance(range_ft, int) and not isinstance(range_ft, bool):
            distance = self._distance(
                combat, str(actor["actor_id"]), str(target["actor_id"]),
            )
            if distance > range_ft:
                return (
                    f"save action target {target_id} is out of range "
                    f"({distance} > {range_ft} feet)"
                )
        if action.get("requires_sight") is True and not self._spell_target_visible(
            instance, combat, actor, target,
        ):
            return f"save action target {target_id} is not visible"
        return None

    @staticmethod
    def _action_usage(actor: dict[str, Any], action_id: str) -> dict[str, Any]:
        """Whether a stat-block action can be used right now, and why not.

        Absence of state means "never used": a fresh combat starts with every
        recharge available and every per-day budget whole.
        """

        stored = (actor.get("usage") or {}).get(action_id)
        stored = stored if isinstance(stored, dict) else {}
        return {
            "available": bool(stored.get("available", True)),
            "used": int(stored.get("used", 0) or 0),
        }

    def _validate_escape(
        self, intent: dict[str, Any], actor: dict[str, Any], economy: dict[str, Any],
    ) -> None:
        """S0-MM3e: escape a condition whose DC and shape are already on record.

        The intent names a condition and an ability; the DC, the legal checks
        and the cost all come from state.  A caller cannot declare a DC — that
        is the whole point of reading it from the applied instance.
        """

        if set(intent) - {
            "intent_id", "type", "expected_version", "submitted_by", "actor_id",
            "condition", "check",
        }:
            raise CombatIntentError("escape intent has unknown field(s)")
        condition_id = str(intent.get("condition") or "")
        carried = (actor.get("conditions") or {}).get(condition_id)
        # Escapability is a property of the condition registry, so it is
        # checked before the actor's own state (prone is refused as
        # unescapable whether or not the actor is prone).
        escape = declared_escape(self.catalog.conditions, condition_id, carried)
        if escape is None:
            raise CombatIntentError("this condition cannot be escaped")
        if not isinstance(carried, dict):
            raise CombatIntentError("the actor does not have that condition")
        grant = auto_escape_for(
            self.catalog.conditions, actor.get("conditions") or {},
            condition_id, carried,
        )
        if grant is not None:
            # Freedom of Movement：花移动自动挣脱，既不掷检定也不需要 DC。
            if int(economy.get("movement", 0) or 0) < grant["movement_ft"]:
                raise CombatIntentError("not enough movement left to escape")
            return
        dc = carried.get("escape_dc")
        if isinstance(dc, bool) or not isinstance(dc, int) or dc <= 0:
            # 施加时没有写 DC 的条件无法挣：不替它编一个数。
            raise CombatIntentError("this application declares no escape DC")
        chosen = str(intent.get("check") or "")
        allowed = {
            str(row.get("ability")): (str(row.get("skill") or "") or None)
            for row in escape.get("checks") or []
            if isinstance(row, dict)
        }
        if chosen not in allowed:
            raise CombatIntentError("escape check must be one of the declared abilities")
        cost = str(escape.get("cost") or "action")
        if not slot_available(economy, cost):
            raise CombatIntentError(f"escaping costs a {cost.replace('_', ' ')}")

    def _validate_detach(
        self, combat: dict[str, Any], payload: dict[str, Any],
        actor: dict[str, Any], economy: dict[str, Any],
    ) -> None:
        """S0-MM17：解除附着的两条路径，成本都从附着记录里读。

        附着者自己脱身是花移动（只许在自己回合，调用方已经验过当前行动者）；
        宿主或 5 尺内的生物拉开它是花一个动作。客户端只能点名“解开哪一个”。
        """

        if set(payload) - {
            "intent_id", "type", "expected_version", "submitted_by", "actor_id",
            "target_id",
        }:
            raise CombatIntentError("detach intent has unknown field(s)")
        actor_id = str(payload.get("actor_id") or "")
        attached_id = str(payload.get("target_id") or "")
        record = (combat.get("attachments") or {}).get(attached_id)
        if not isinstance(record, dict):
            raise CombatIntentError("that creature is not attached to anything")
        host_id = str(record.get("target_id") or "")
        if actor_id == attached_id:
            cost = int(record.get("detach_movement_ft") or 0)
            if cost <= 0:
                raise CombatIntentError("this attachment cannot detach itself with movement")
            if int(economy.get("movement", 0) or 0) < cost:
                raise CombatIntentError("not enough movement left to detach")
            return
        if not bool(record.get("detach_action")):
            raise CombatIntentError("this attachment cannot be detached by an action")
        if actor_id != host_id and self._distance(combat, actor_id, host_id) > 5:
            raise CombatIntentError(
                "only the host or a creature within 5 feet of it can detach that creature"
            )
        if not slot_available(economy, "action"):
            raise CombatIntentError("detaching costs an action")

    def _validate_stand_up(
        self, intent: dict[str, Any], actor: dict[str, Any], economy: dict[str, Any],
    ) -> None:
        """Standing up is movement, not an action: half the walking speed."""

        if set(intent) - {
            "intent_id", "type", "expected_version", "submitted_by", "actor_id",
        }:
            raise CombatIntentError("stand up intent has unknown field(s)")
        declared = stand_up_declaration(self.catalog.conditions, actor.get("conditions") or {})
        if declared is None:
            raise CombatIntentError("the actor is not in a condition one can stand up from")
        # ``or`` would treat a real speed of 0 as "absent" and fall back to the
        # printed speed — a grappled (speed 0) creature would then be quoted the
        # price of a stand-up it cannot pay for.
        current = economy.get("speed")
        cost = self.stand_up_cost(
            actor, declared,
            speed=int(current) if isinstance(current, int) else None,
        )
        if int(economy.get("movement", 0) or 0) < cost:
            raise CombatIntentError("not enough movement left to stand up")

    @staticmethod
    def stand_up_cost(
        actor: dict[str, Any], declared: dict[str, Any], *, speed: int | None = None,
    ) -> int:
        """Half the walking speed, rounded down (2024: "spend half your Speed").

        The *effective* speed is what the movement budget already uses, so a
        creature whose speed is halved pays half of the halved value — reading
        the printed speed instead would let it buy the same stand-up twice.
        """

        base = max(0, int(actor.get("speed", 0) or 0)) if speed is None else max(0, int(speed))
        fraction = max(1, int(declared.get("fraction") or 2))
        return base // fraction

    def _validate_set_door(
        self, combat: dict[str, Any], intent: dict[str, Any],
        submitted_by: str, gm_uid: str,
    ) -> None:
        """S0-GEO7 E5：GM 在战斗中途开关一扇门。

        门是场地事实，不是哪个人的回合动作：GM 说"他把门推上了"，不该等谁的
        动作位。也正因为它换掉的是所有人脚下的几何答案，才只有 GM 能改。
        客户端提交的是状态枚举，永远不是派生布尔。
        """

        if submitted_by != gm_uid:
            raise CombatIntentError("only the GM can open or close a door")
        wall_id = str(intent.get("wall_id") or "")
        state = str(intent.get("state") or "")
        if state not in DOOR_STATES:
            raise CombatIntentError(
                f"door state must be one of {sorted(DOOR_STATES)}"
            )
        wall = _board_wall(combat, wall_id)
        if wall is None:
            raise CombatIntentError("door wall does not exist")
        if not wall.get("door"):
            # 一堵实心墙没有"开"这个状态。允许它会被 reducer 记成一条永远
            # 不生效的事实，而 GM 以为门开了。
            raise CombatIntentError("wall is not a door")


def _board_wall(combat: dict[str, Any], wall_id: str) -> dict[str, Any] | None:
    """The frozen board's wall with this id, if the board has one.

    The board is the start-of-combat snapshot, and a wall is addressed by the
    identity the scene gave it -- never by its four coordinates, which a GM
    who drags an endpoint mid-fight would silently re-address.
    """

    if not wall_id:
        return None
    board = combat.get("board")
    walls = board.get("walls") if isinstance(board, dict) else None
    for wall in walls or []:
        if isinstance(wall, dict) and str(wall.get("id") or "") == wall_id:
            return wall
    return None

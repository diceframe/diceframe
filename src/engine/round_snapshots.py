"""Round-related snapshot helpers for :class:`GameInstance`.

本模块只回答一件事：**如何复制 / 恢复单局的回合相关快照**。

- 玩家可回滚状态快照（``snapshot_players`` / ``restore_players``）；
- 判定入口的实体快照（npcs / 战斗视图记录 / world_state / adventure 进度 / 规则运行时权威
  / 叙事侧状态）；
- 快照恢复后的过期战斗结算缓存清理（``drop_stale_combat_caches``）。

边界：

- 不拥有任何锁；调用方负责在正确的 GameInstance 锁 / authority 边界内调用；
- 不决定什么时候回滚、什么时候推进回合 —— 那是 aggregate 与 recovery 的职责；
- 不 runtime import ``src.engine.game_instance``（仅 ``TYPE_CHECKING`` 类型引用），
  依赖方向保持 ``game_instance → round_snapshots``。
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from src.engine import module_hooks, progression
from src.engine.game_state_contracts import PlayerRollbackSnapshot
from src.engine.module_state import ModuleStateError
from src.engine.world_state import ensure_world_state

if TYPE_CHECKING:
    from src.engine.game_instance import GameInstance

logger = logging.getLogger("trpg")


_TRANSIENT_NULLABLE_SHEET_KEYS = frozenset({
    "status",
    "madness",
    "death_cause",
    "death_saves",
    "level_up_points",
    "attr_points_max",
    "mana",
    "mp",
    "max_mana",
    "max_mp",
    "cyberware",
    "spells_known",
})


def snapshot_players(instance: GameInstance) -> PlayerRollbackSnapshot:
    """快照所有玩家可回滚状态（含死亡玩家、XP/等级、临时状态，便于回滚/swipe 完整还原）。

    覆盖运行时可变字段（HP/金币/XP/等级/属性/技能/SAN/LUCK/MANA/MP/状态/疯狂/背包/装备/法术）；
    不含 identity（race/class）与 ruleset_character（由规则集权威快照独立管理）。
    """
    snap: PlayerRollbackSnapshot = {}
    for uid in instance.players:
        cs = instance.get_character_sheet(uid)
        snap[uid] = {
            "hp": cs.get("hp", 0),
            "max_hp": cs.get("max_hp", 0),
            "gold": cs.get("gold", 0),
            "xp": cs.get("xp", 0),
            "deceased": cs.get("deceased", False),
            "death_round": cs.get("death_round"),
            "status": copy.deepcopy(cs.get("status")),
            "madness": copy.deepcopy(cs.get("madness")),
            "death_cause": cs.get("death_cause"),
            "death_saves": copy.deepcopy(cs.get("death_saves")),
            "level_up_points": copy.deepcopy(cs.get("level_up_points")),
            "attr_points_max": copy.deepcopy(cs.get("attr_points_max")),
            "mana": copy.deepcopy(cs.get("mana")),
            "mp": copy.deepcopy(cs.get("mp")),
            "max_mana": copy.deepcopy(cs.get("max_mana")),
            "max_mp": copy.deepcopy(cs.get("max_mp")),
            "cyberware": copy.deepcopy(cs.get("cyberware")),
            "spells_known": copy.deepcopy(cs.get("spells_known")),
        }
        for opt in (
            "level", "attributes", "skills",
            "sanity", "max_sanity", "luck", "max_luck",
            "currency", "resources",
        ):
            if opt in cs:
                snap[uid][opt] = copy.deepcopy(cs[opt])  # type: ignore[literal-required]
        for lst in ("inventory", "equipment", "key_items"):
            snap[uid][lst] = copy.deepcopy(cs.get(lst, []))  # type: ignore[literal-required]
    return snap


def restore_players(instance: GameInstance, snapshot: PlayerRollbackSnapshot) -> None:
    """从快照恢复玩家可回滚状态（深拷贝，避免与日志快照共享引用）。"""
    for uid, snap in snapshot.items():
        if uid not in instance.players:
            continue
        cs = instance.get_character_sheet(uid)
        for key, value in snap.items():
            if key in _TRANSIENT_NULLABLE_SHEET_KEYS and value is None:
                cs.pop(key, None)
            else:
                cs[key] = copy.deepcopy(value)
        instance.players[uid]["character_sheet"] = cs


# ---------- 判定入口旧版实体快照 ----------------------------


def changed_npc_ids(before: Mapping[str, Any], after: Mapping[str, Any]) -> set[str]:
    """Track inserts, deletes and updates without storing a third NPC snapshot."""
    absent = object()
    return {key for key in before.keys() | after.keys()
            if before.get(key, absent) != after.get(key, absent)}


def restore_round_npcs(
    instance: GameInstance, entry: Mapping[str, Any], *, swipe: bool = False,
    branch_cut: bool = False,
) -> None:
    """Undo one entry without replacing NPCs introduced after its commit."""
    before = entry.get("pre_state_npcs") if swipe else None
    if not isinstance(before, dict):
        before = entry.get("pre_npcs")
    if not isinstance(before, dict):
        return
    changed = entry.get("changed_npc_ids")
    if branch_cut or not isinstance(changed, list):
        # A historical branch cut also discards subsequent completed rounds.
        # Older snapshots lack a list of touched rows.
        instance.npcs = copy.deepcopy(before)
        return
    for key in changed:
        if not isinstance(key, str):
            continue
        if key in before:
            instance.npcs[key] = copy.deepcopy(before[key])
        else:
            instance.npcs.pop(key, None)


def capture_round_entity_snapshot(instance: GameInstance) -> None:
    """判定入口快照旧版战斗实体与战斗状态。

    覆盖 `CombatResolver` 在判定阶段会直接改写的字段；combat_state /
    combat_active / initiative_* 只是派生战斗视图的只读记录，还原时不写回
    （权威在 ruleset_state）。旧快照里的 ``combat_enemies`` 键已退役，还原时忽略；
    与 ``round_start_snapshot``（玩家）和 ``combat_extension_round_snapshots``
    （D&D2024 权威战斗扩展）互补。回合结算还会改写叙事侧状态（叙事笔记 /
    剧情追踪 / 谜题），它们的 before-image 由 ``narrative_state`` 携带。
    """
    from src.engine.modules import adventure_runtime_state, round_safety, ruleset_runtime

    round_safety.require_writable(instance)
    adventure_runtime_state.require_writable(instance)
    ruleset_runtime.require_writable(instance)
    round_safety.replace_entity_snapshot(instance, {
        "npcs": copy.deepcopy(instance.npcs),
        "combat_state": str(module_hooks.combat_view(instance)["combat_state"] or "none"),
        "combat_active": bool(module_hooks.combat_view(instance)["combat_active"]),
        "initiative_order": copy.deepcopy(list(module_hooks.combat_view(instance)["initiative_order"] or [])),
        "initiative_current": int(module_hooks.combat_view(instance)["initiative_current"] or 0),
        "world_state": copy.deepcopy(instance.world_state),
        # FIX-07 §10 步骤 23：Adventure 进度与世界真相由同一次权威事务写入
        # （FIX-04 §6.7），所以"本轮改过的东西"必须包含它——否则回滚会把世界
        # 退回去、把进度留在被丢弃的分支上。
        "adventure_progress": copy.deepcopy(adventure_runtime_state.progress(instance)),
        # 规则运行时权威（D&D 遭遇、canonical 角色、event_ledger）在提交点前就会被
        # 战斗信号 / Director 自动化写入，必须与世界真相一起回到判定入口（#511）。
        "ruleset_runtime": ruleset_runtime.round_entry_snapshot(instance),
        # 叙事记忆同样是"这一轮结算出来的东西"，与权威状态同一条 before-image 线。
        "narrative_state": capture_narrative_state(instance),
    })


def restore_round_entity_snapshot(instance: GameInstance) -> bool:
    """还原判定入口的旧版实体快照；没有快照时返回 False（不动状态）。

    旧快照缺少的键（``ruleset_runtime`` / ``narrative_state``）保持现状。
    """
    from src.engine.modules import adventure_runtime_state, round_safety, ruleset_runtime

    snapshot = round_safety.round_entity_snapshot(instance)
    if not isinstance(snapshot, dict) or not snapshot:
        return False

    adventure_runtime_state.require_writable(instance)
    ruleset_runtime.require_writable(instance)
    instance.npcs = copy.deepcopy(snapshot.get("npcs") or {})
    # 世界真相按整轮语义回滚（ADR 0003）：本轮写入的 world ops 随本轮撤销。
    if "world_state" in snapshot:
        instance.world_state = ensure_world_state(snapshot.get("world_state"))
    # Adventure 进度与世界真相同一事务（FIX-04 §6.7），必须一起回到判定入口。
    if "adventure_progress" in snapshot:
        adventure_runtime_state.replace_progress(
            instance, copy.deepcopy(snapshot.get("adventure_progress") or {}),
        )
    # 旧快照没有该键：保持现状（与 adventure_progress 的兼容方式一致）。
    if "ruleset_runtime" in snapshot:
        if not ruleset_runtime.restore_round_entry(instance, snapshot.get("ruleset_runtime")):
            logger.warning("判定入口 event_ledger 已被替换，未回卷账本: game=%s", instance.game_key)
    restore_narrative_state(instance, snapshot.get("narrative_state"))
    return True


# ---------- 叙事侧 before-image --------------------------------------------


#: 日志条目上承载叙事侧 before-image 的字段（与 ``pre_world_state`` 同一语义）。
NARRATIVE_LOG_FIELD = "pre_narrative_state"
#: ``narrative_state`` 的结构版本。字段含义变化时递增：不认识该版本的运行时拒绝
#: 回滚（``rewind_narrative_preflight``），而不是按猜测还原。
NARRATIVE_SNAPSHOT_SCHEMA = 1

# 叙事笔记槽里随回合结算改写的字段，以及还原它们所用的 module_hooks 记录种类。
# 还原只走 hook：核心流程不点名叙事模块，模块缺席时这部分快照自然作废。
# 新增叙事笔记字段时要同步登记，否则它会被拍进快照却不会被还原。
_NARRATIVE_NOTE_KINDS = (
    ("summary", module_hooks.NARRATIVE_SUMMARY),
    ("key_facts", module_hooks.NARRATIVE_KEY_FACTS),
    ("confirmed_items", module_hooks.NARRATIVE_CONFIRMED_ITEMS),
    ("game_time", module_hooks.NARRATIVE_TIME),
    ("scene", module_hooks.NARRATIVE_SCENE),
)


def capture_narrative_state(instance: GameInstance) -> dict[str, Any]:
    """叙事侧状态的 before-image：回合结算会改写、却不在其他快照里的那部分。

    叙事笔记（摘要 / 关键事实 / 已确认事项 / 时间 / 场景）、剧情追踪与谜题状态都在
    ``finish_judgment`` 之前被结算写入。不留 before-image，回滚就只能删掉日志条目，
    删不掉模型下一轮读到的"已确认事项""最近决策"——被丢弃的分支会被当成既定事实。
    某个 owner 在判定入口尚未建立时对应部分为 ``None``：它同样是 before-image，
    还原时把"本轮之前没有它"放回去。
    """
    notes = module_hooks.read_value(instance, module_hooks.NARRATIVE_VIEW)
    return {
        "schema_version": NARRATIVE_SNAPSHOT_SCHEMA,
        "narrative_notes": copy.deepcopy(notes) if isinstance(notes, dict) else None,
        "plot_tracker": _owned_dict(getattr(instance, "plot_tracker", None)),
        "puzzles": _owned_dict(getattr(instance, "puzzle_manager", None)),
    }


def _owned_dict(owner: Any) -> dict[str, Any] | None:
    return copy.deepcopy(owner.to_dict()) if hasattr(owner, "to_dict") else None


def narrative_snapshot_supported(snapshot: Any) -> bool:
    """Whether this runtime can put ``snapshot`` back; ``False`` when there is none."""
    if not isinstance(snapshot, dict):
        return False
    version = snapshot.get("schema_version")
    return not isinstance(version, bool) and version == NARRATIVE_SNAPSHOT_SCHEMA


def entry_restores_narrative_state(entry: Mapping[str, Any]) -> bool:
    """Whether rewinding ``entry`` puts the narrative memory back.

    Entries committed before narrative state was snapshotted carry no
    before-image; rewinding them leaves that memory exactly as it is.
    """
    return narrative_snapshot_supported(entry.get(NARRATIVE_LOG_FIELD))


def _build_narrative_owners(snapshot: Mapping[str, Any]) -> tuple[Any, Any]:
    """Rebuild the plot tracker and puzzle manager a snapshot describes.

    ``None`` means the snapshot records "there was none at judgment entry" (the
    owner is only created lazily during round processing). Built from a deep
    copy, so the result never aliases the entry.
    """
    tracker = snapshot.get("plot_tracker")
    if isinstance(tracker, dict):
        from src.engine.plot_tracker import PlotTracker

        tracker = PlotTracker.from_dict(copy.deepcopy(tracker))
    else:
        tracker = None
    puzzles = snapshot.get("puzzles")
    if isinstance(puzzles, dict):
        from src.engine.puzzle import PuzzleManager

        puzzles = PuzzleManager.from_dict(copy.deepcopy(puzzles))
    else:
        puzzles = None
    return tracker, puzzles


def rewind_narrative_preflight(instance: GameInstance, entry: Mapping[str, Any]) -> None:
    """Refuse a rewind that could not restore ``entry``'s narrative state.

    Runs before anything changes, so an unknown snapshot version, a narrative-notes
    slot of another schema, a malformed part, or a snapshot the current loaders
    reject stops the rewind up front instead of failing halfway through a
    rollback. An entry without a snapshot is not refused: there is nothing to
    restore and the GM is told so (see ``GM_ROLLBACK_NARRATIVE_KEPT``).
    """
    snapshot = entry.get(NARRATIVE_LOG_FIELD)
    if snapshot is None:
        return
    if not narrative_snapshot_supported(snapshot):
        raw = snapshot.get("schema_version") if isinstance(snapshot, dict) else snapshot
        raise ModuleStateError(f"unsupported narrative state snapshot schema: {raw!r}")
    for field in ("narrative_notes", "plot_tracker", "puzzles"):
        part = snapshot.get(field)
        if part is not None and not isinstance(part, dict):
            raise ModuleStateError(f"narrative state snapshot field {field!r} is not an object")
    notes = snapshot.get("narrative_notes")
    if isinstance(notes, dict):
        # A slot of another schema was written by other code; its before-image
        # cannot be projected onto this one without guessing.
        live = module_hooks.read_value(instance, module_hooks.NARRATIVE_VIEW)
        if isinstance(live, dict) and notes.get("schema_version") != live.get("schema_version"):
            raise ModuleStateError(
                f"narrative state snapshot schema mismatch: "
                f"{notes.get('schema_version')!r} != {live.get('schema_version')!r}",
            )
    try:
        _build_narrative_owners(snapshot)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ModuleStateError(f"narrative state snapshot cannot be loaded: {exc}") from exc


def restore_narrative_state(instance: GameInstance, snapshot: Any) -> bool:
    """Put back the narrative state a rewound entry carried.

    Returns ``False`` when the entry carried none (it predates the snapshot) or this
    runtime does not know its shape; nothing is touched then. Every part the
    snapshot holds is restored, including "there was no plot tracker / puzzle
    manager before this round" (``None``).
    """
    if not narrative_snapshot_supported(snapshot):
        return False
    notes = snapshot.get("narrative_notes")
    if isinstance(notes, dict):
        for field, kind in _NARRATIVE_NOTE_KINDS:
            if field in notes:
                module_hooks.record(instance, kind, copy.deepcopy(notes[field]))
    tracker, puzzles = _build_narrative_owners(snapshot)
    if "plot_tracker" in snapshot:
        instance.plot_tracker = tracker
    if "puzzles" in snapshot:
        instance.puzzle_manager = puzzles
    return True


# ---------- 过期战斗结算缓存 -------------------------------


def drop_stale_combat_caches(instance: GameInstance, *, all_targets: bool = False) -> None:
    """丢弃"状态已回滚、缓存却仍记录伤害"的战斗结算缓存。

    实体快照与玩家快照已经把相关实体恢复到判定入口，缓存描述的却是另一个
    状态；保留它会命中 ``CombatResolver`` 的缓存重放分支——既不重掷命中骰
    也不重新扣血——于是结算记录（伤害 5）与实际 HP（恢复后的满血）互相矛盾。

    ``all_targets=True``（实体快照已完整还原，含 npcs）时一律
    丢弃。旧存档没有实体快照（``all_targets=False``）时退化为按目标核对：
    只有该目标"本轮结算后的最终血量"与当前血量不一致才丢弃，血量没有被回滚
    的目标或目标已无法解析时保留缓存，避免重试重复扣血。
    """
    by_target: dict[str, list[tuple[dict[str, Any], Mapping[str, Any]]]] = {}
    for action in instance.action_queue:
        outcome = action.get("combat_outcome") if isinstance(action, dict) else None
        if isinstance(outcome, dict):
            by_target.setdefault(str(outcome.get("target_ref") or ""), []).append(
                (action, outcome),
            )
    for target_ref, entries in by_target.items():
        if not all_targets:
            # resolve_combat 按 action_queue 顺序结算，故最后一条即最终态。
            final_hp = entries[-1][1].get("target_hp_after")
            current_hp = entity_hp(instance, target_ref)
            if current_hp is None or final_hp is None or current_hp == final_hp:
                # 无法核对，或血量仍是结算后的值：保留缓存，重放安全且必要。
                continue
        for action, _outcome in entries:
            action.pop("combat_outcome", None)


def entity_hp(instance: GameInstance, target_ref: str) -> int | None:
    """按战斗目标引用取当前血量；未知目标返回 None。

    旧版 ``CombatResolver`` 用裸 uid 表示玩家目标，战斗扩展用
    ``player:<uid>`` / ``npc:<id>``，两种都要认。退役的 ``enemy:<index>``
    与其它未知引用一样返回 None。
    """
    raw: Any = None
    if target_ref in instance.players:
        raw = instance.get_character_sheet(target_ref).get("hp")
    elif target_ref.startswith("player:"):
        uid = target_ref.removeprefix("player:")
        if uid in instance.players:
            raw = instance.get_character_sheet(uid).get("hp")
    elif target_ref.startswith("npc:"):
        npc = instance.npcs.get(target_ref.removeprefix("npc:"))
        if isinstance(npc, Mapping):
            raw = npc.get("hp")
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None

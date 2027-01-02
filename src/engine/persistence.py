"""存档持久化逻辑 —— 从 GameRegistry 拆出的读写/恢复方法（P2-G Step 2）。

GameRegistry 保留薄委托（公共方法 + 被外部调用的 _save_path），调用方零改动。
纯私有方法（_chatlog_path/_append_chatlog/_truncate_chatlog/_restore_chatlog）
仅本模块内部使用，不设委托。GameRegistry 通过延迟加载 persistence，避免
与本模块形成初始化循环。
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import logging
import re
import time
import zipfile
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from src.adventures.resolver import binding_source
from src.engine import game_instance
from src.engine import check_decisions, module_hooks
from src.engine.game_instance import GameInstance, GameState
from src.engine.game_registry import GameRegistry
from src.engine.health import record_health_event
from src.engine.module_state import ModuleStateError
from src.engine.modules import checks, media, room_access, run_finale
from src.compat.saves import normalize_save_payload
from src.compat.save_paths import save_path
from src.localization.messages import t

logger = logging.getLogger("trpg")


def _save_path(registry: GameRegistry, game_key: tuple) -> Path:
    return save_path(registry, game_key)


def _run_slug(run_id: str) -> str:
    h = hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:12]
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", run_id)[:40].strip("_")
    return f"{safe}_{h}" if safe else h


def _pending_chatlog_path(sp: Path, run_id: str) -> Path | None:
    if not run_id:
        return None
    return sp.with_name(f"chatlog.{_run_slug(run_id)}.pending.jsonl")


def _run_chatlog_path(sp: Path, run_id: str) -> Path | None:
    if not run_id:
        return None
    return sp.with_name(f"chatlog.{_run_slug(run_id)}.jsonl")


def _chatlog_path(sp: Path) -> Path:
    return sp.with_name("chatlog.jsonl")


def _atomic_write_text(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` through a temp file + atomic replace."""

    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` through a temp file + atomic replace."""

    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def _chatlog_entry_count(path: Path) -> int | None:
    """Count non-empty lines, or ``None`` when the file cannot be read."""

    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    return sum(1 for line in text.splitlines() if line.strip())


def _unlink_pending(pending: Path) -> None:
    """Remove a promoted pending file without silently leaving it behind.

    A leftover pending file would be re-promoted on the next save/load and
    could overwrite history that has already advanced. Retry briefly on the
    Windows sharing violation (``PermissionError``); any other failure, or a
    persistent lock, must propagate so the caller fails closed.
    """

    for attempt in range(3):
        try:
            pending.unlink()
            return
        except FileNotFoundError:
            return
        except PermissionError:
            if attempt == 2:
                raise
            time.sleep(0.02)


def resolve_chatlog_path(
    sp: Path,
    run_id: str | None = None,
    *,
    recovered_from_backup: bool = False,
) -> Path:
    """Resolve the authoritative chatlog file for a run or fallback to legacy."""
    if run_id:
        pending = _pending_chatlog_path(sp, run_id)
        if pending is not None and pending.exists():
            return pending
        per_run = _run_chatlog_path(sp, run_id)
        if per_run is not None and per_run.exists():
            return per_run
    if recovered_from_backup:
        backup_chatlog = sp.with_name("chatlog.backup.jsonl")
        if backup_chatlog.exists():
            return backup_chatlog
        # We only got here because state.json is unusable. Never fall back to
        # chatlog.jsonl unless the damaged state still names this same run:
        # otherwise the file may belong to a newer run.
        state_file = sp.with_name("state.json")
        try:
            state_data = json.loads(state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            # Fail closed: no trustworthy run association.
            return backup_chatlog
        state_run_id = str(state_data.get("run_id") or "")
        if run_id and state_run_id and state_run_id != run_id:
            return backup_chatlog
        return _chatlog_path(sp)
    return _chatlog_path(sp)


def _promote_pending_chatlog(sp: Path, run_id: str) -> None:
    """Roll forward an interrupted run switch for the run named by state.json.

    The pending file is a snapshot of the new run's complete history. It must
    never roll a chatlog backwards: if this run's per-run chatlog already holds
    more entries (a previous unlink failed and later saves appended), the
    leftover pending generation is stale and is dropped instead of promoted.
    """
    if not run_id:
        return
    pending = _pending_chatlog_path(sp, run_id)
    if pending is None or not pending.exists():
        return
    per_run = _run_chatlog_path(sp, run_id)
    pending_count = _chatlog_entry_count(pending)
    if per_run is not None and pending_count is not None:
        per_run_count = _chatlog_entry_count(per_run)
        if per_run_count is not None and per_run_count > pending_count:
            _unlink_pending(pending)
            return
    content = pending.read_bytes()
    if per_run is not None:
        _atomic_write_bytes(per_run, content)
    _atomic_write_bytes(_chatlog_path(sp), content)
    _unlink_pending(pending)


def _discard_stale_pending_chatlogs(sp: Path, *, keep: Path | None = None) -> None:
    for stale in sp.parent.glob("chatlog.*.pending.jsonl"):
        if keep is None or stale != keep:
            try:
                stale.unlink()
            except OSError:
                logger.warning("Failed to clean up stale pending chatlog: %s", stale)


def _referenced_run_ids(sp: Path) -> set[str]:
    referenced: set[str] = set()
    for state_file in (sp, sp.with_name("state.backup.json")):
        if state_file.exists():
            try:
                data = json.loads(state_file.read_text(encoding="utf-8"))
                rid = str(data.get("run_id") or "")
                if rid:
                    referenced.add(rid)
            except (OSError, ValueError, json.JSONDecodeError):
                pass
    return referenced


def _cleanup_unreferenced_chatlogs(sp: Path) -> None:
    referenced = _referenced_run_ids(sp)
    for path in sp.parent.glob("chatlog.*.jsonl"):
        name = path.name
        if name.endswith(".pending.jsonl"):
            continue
        if name in ("chatlog.jsonl", "chatlog.backup.jsonl"):
            continue
        is_referenced = any(_run_chatlog_path(sp, rid) == path for rid in referenced)
        if not is_referenced:
            try:
                path.unlink()
            except OSError:
                pass
    if not sp.with_name("state.backup.json").exists():
        backup_chatlog = sp.with_name("chatlog.backup.jsonl")
        if backup_chatlog.exists():
            try:
                backup_chatlog.unlink()
            except OSError:
                pass


async def save(registry: GameRegistry, instance: GameInstance) -> None:
    """写入存档: 完整 log 追加进 chatlog.jsonl（增量），核心态写 state.json。

    锁权衡（P2-K）：本方法**不持 instance._lock** 写盘，避免 IO 期间阻塞回合
    状态修改。to_dict() 是纯内存读、耗时微秒级，半更新窗口极窄，风险可接受。
    若未来改高频写盘或发现状态撕裂，可仅对 to_dict() 段持锁（它不 await、无
    死锁），但须确认所有 save 调用点不在 _lock 内（如 games.py/round_processor）。
    """
    sp = _save_path(registry, instance.game_key)
    sp.parent.mkdir(parents=True, exist_ok=True)
    backup = sp.with_name("state.backup.json")

    target_state = sp if sp.exists() else backup
    persisted_run_id: str | None = None
    if target_state.exists():
        try:
            persisted = json.loads(target_state.read_text(encoding="utf-8"))
            persisted_run_id = str(persisted.get("run_id") or "")
        except (OSError, ValueError, json.JSONDecodeError):
            persisted_run_id = None

    should_prepare_save = (
        module_hooks.admin_write_depth(instance) == 0
        and (module_hooks.non_admin_write_depth(instance) > 0 or not target_state.exists())
        and instance.state != GameState.ENDED
        and run_finale.writable(instance)
    )
    added_module_keys: set[str] = set()
    if should_prepare_save:
        modules_before = (
            set(instance.modules.keys())
            if isinstance(getattr(instance, "modules", None), dict)
            else set()
        )
        module_hooks.run(module_hooks.SAVE_BEFORE_PERSIST, instance)
        if isinstance(getattr(instance, "modules", None), dict):
            added_module_keys = set(instance.modules.keys()) - modules_before

    try:
        replace_history = False
        if persisted_run_id is not None:
            replace_history = persisted_run_id != instance.run_id

        # If this is the same run, make sure any pending promotion completes BEFORE appending;
        # let OSError propagate to fail closed!
        if not replace_history and persisted_run_id:
            _promote_pending_chatlog(sp, persisted_run_id)

        pending: Path | None = None
        persisted_count = 0
        old_chatlog_bytes: bytes | None = None
        if replace_history:
            # Preserve old run's chatlog for backup recovery before switching
            if persisted_run_id:
                old_source = resolve_chatlog_path(sp, persisted_run_id)
                if old_source.exists():
                    try:
                        old_chatlog_bytes = old_source.read_bytes()
                    except OSError:
                        logger.warning("Failed to read old run chatlog: %s", old_source)
                        old_chatlog_bytes = None
                else:
                    old_chatlog_bytes = b""

                old_per_run = _run_chatlog_path(sp, persisted_run_id)
                if old_per_run is not None and not old_per_run.exists() and old_chatlog_bytes is not None:
                    try:
                        _atomic_write_bytes(old_per_run, old_chatlog_bytes)
                    except OSError:
                        logger.warning("Failed to persist per-run chatlog for the old run: %s", old_per_run)

            # Run switch commit protocol: state.json is the single commit point.
            # 1. write the new run's full history to a run-tagged pending file
            #    (old state.json + chatlog.jsonl stay a consistent pair);
            # 2. atomically replace state.json (now names the new run_id);
            # 3. promote the pending file over chatlog.jsonl. If we crash between
            #    2 and 3, load()/save() roll forward by run_id match, so the old
            #    run's chatlog.jsonl is never read as the new run's history.
            pending = _pending_chatlog_path(sp, instance.run_id)
            if pending is not None:
                entries = list(instance.log)
                persisted_count = len(entries)
                lines = "\n".join(json.dumps(entry, ensure_ascii=False) for entry in entries)
                # Atomic write: a torn pending file must never become the source of
                # truth if state.json is committed next.
                _atomic_write_text(pending, lines + ("\n" if lines else ""))
        else:
            _append_chatlog(registry, instance)

        data = instance.to_dict()
        tmp = sp.with_name("state.tmp.json")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

        # Update state.backup.json and chatlog.backup.jsonl without unlinking sp!
        if sp.exists():
            backup_tmp = backup.with_name("state.backup.tmp.json")
            backup_tmp.write_bytes(sp.read_bytes())
            backup_tmp.replace(backup)
            if old_chatlog_bytes is not None:
                try:
                    backup_chat_tmp = sp.with_name("chatlog.backup.tmp.jsonl")
                    backup_chat_tmp.write_bytes(old_chatlog_bytes)
                    backup_chat_tmp.replace(sp.with_name("chatlog.backup.jsonl"))
                except OSError:
                    logger.warning("Failed to back up old chatlog: %s", sp.with_name("chatlog.backup.jsonl"))

        tmp.replace(sp)
    except BaseException:
        if added_module_keys and isinstance(getattr(instance, "modules", None), dict):
            for key in added_module_keys:
                instance.modules.pop(key, None)
        raise

    if pending is not None:
        # state.json is committed: the cursor now describes the new run.
        instance.last_saved_log_count = persisted_count
        _promote_pending_chatlog(sp, instance.run_id)

    # Cleanup only after state.json is committed. Discarding another run's
    # pending file earlier would destroy the only copy of its history if the
    # commit below never lands.
    _discard_stale_pending_chatlogs(sp, keep=pending)
    _cleanup_unreferenced_chatlogs(sp)


def _append_chatlog(registry: GameRegistry, instance: GameInstance) -> None:
    """把自上次保存以来的新 log 增量追加进 chatlog.jsonl。

    历史完整保存在 jsonl（逐行追加，O(1)），核心态 state.json 只留最近上下文，
    避免上万回合时每次全量重写大文件。增量通过 last_saved_log_count 跟踪。
    rollback 会使 log 缩短：此时截断 chatlog 末尾的死条目，保持文件与内存一致。
    swipe 不改 log 长度，chatlog 末尾会残留旧版本，由 _restore_chatlog 用 core_log
    对齐修正——save 时无需为 swipe 重写整个文件。
    """
    sp = _save_path(registry, instance.game_key)
    sp.parent.mkdir(parents=True, exist_ok=True)
    chatlog = _chatlog_path(sp)
    per_run = _run_chatlog_path(sp, instance.run_id) if instance.run_id else None

    if per_run is not None and not per_run.exists() and chatlog.exists():
        try:
            # Atomic: an interrupted copy must not leave a truncated per-run
            # file that resolve_chatlog_path would then prefer over a complete
            # chatlog.jsonl.
            _atomic_write_bytes(per_run, chatlog.read_bytes())
        except OSError:
            logger.warning("Failed to create per-run chatlog: %s", per_run)

    if instance.last_saved_log_count > len(instance.log):
        # log 缩短（rollback 弹出了末尾条目）：截断 chatlog 到当前长度，丢弃死条目
        _truncate_chatlog(chatlog, len(instance.log))
        if per_run is not None and per_run.exists():
            _truncate_chatlog(per_run, len(instance.log))
        instance.mark_log_persisted()
    if instance.last_saved_log_count >= len(instance.log):
        return
    new_entries = instance.log[instance.last_saved_log_count:]
    if not new_entries:
        return
    lines = "\n".join(
        json.dumps(entry, ensure_ascii=False) for entry in new_entries
    ) + "\n"
    # 追加写入（O(1)，不重写历史）
    with open(chatlog, "a", encoding="utf-8") as fh:
        fh.write(lines)
    if per_run is not None and per_run != chatlog:
        try:
            with open(per_run, "a", encoding="utf-8") as fh:
                fh.write(lines)
        except OSError:
            # Never let a lagging per-run copy shadow the complete
            # chatlog.jsonl: rebuild it atomically, or remove it entirely if
            # that is impossible.
            logger.warning("Failed to append to per-run chatlog; rebuilding it: %s", per_run)
            try:
                _atomic_write_bytes(per_run, chatlog.read_bytes())
            except OSError:
                logger.warning("Failed to rebuild per-run chatlog; removing stale copy: %s", per_run)
                try:
                    per_run.unlink()
                except OSError:
                    logger.warning("Failed to remove stale per-run chatlog: %s", per_run)
    instance.mark_log_persisted()


def _truncate_chatlog(chatlog: Path, keep: int) -> None:
    """截断 chatlog 到前 keep 行（rollback 后清理死条目）。"""
    if not chatlog.exists():
        return
    lines = [l for l in chatlog.read_text(encoding="utf-8").splitlines() if l.strip()]
    if len(lines) <= keep:
        return
    kept = lines[:keep]
    tmp = chatlog.with_name(f"{chatlog.name}.tmp")
    tmp.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    tmp.replace(chatlog)


async def load(registry: GameRegistry, game_key: tuple) -> GameInstance | None:
    """加载存档，优先 state.json，回退到 backup。兼容旧版 , 分隔存档目录。"""
    sp = _save_path(registry, game_key)
    backup = sp.with_name("state.backup.json")

    if not sp.exists():
        for old_sep in (",", "|"):
            old_key_str = old_sep.join(str(x) for x in game_key)
            old_sp = registry.save_dir / old_key_str / "state.json"
            old_backup = registry.save_dir / old_key_str / "state.backup.json"
            if old_sp.exists() or old_backup.exists():
                sp = old_sp
                backup = old_backup
                break

    recovered_from_backup = False
    if not sp.exists():
        if not backup.exists():
            return None
        sp = backup
        recovered_from_backup = True
        logger.warning("主存档不存在，使用备份: %s", sp)

    try:
        data = json.loads(sp.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        logger.exception("存档 JSON 损坏: %s", sp)
        if backup.exists() and sp != backup:
            data = json.loads(backup.read_text(encoding="utf-8"))
            recovered_from_backup = True
        else:
            return None

    try:
        _promote_pending_chatlog(sp, str(data.get("run_id") or ""))
    except OSError:
        logger.exception("Failed to promote pending chatlog: %s", sp)
    instance = GameInstance.from_dict(normalize_save_payload(data))
    if recovered_from_backup:
        record_health_event(
            instance,
            component="save",
            code="SAVE_RECOVERED_FROM_BACKUP",
            severity="warning",
            title="已从备份存档恢复",
            message="主存档缺失或损坏，系统已加载 state.backup.json。",
            impact="最近一次保存后的少量进度可能未恢复。",
            fallback="backup_state",
            repair_hint="建议检查 data/saves 目录权限、磁盘空间和 state.json 格式。",
        )
    _restore_chatlog(registry, instance, sp, recovered_from_backup=recovered_from_backup)
    _rewrite_plaintext_credentials(
        sp.with_name("state.json"),
        instance,
        state_has_plaintext=room_access.payload_has_plaintext_credentials(data),
    )
    registry.register(instance)
    # Loading opaque future module data must not require runtime interpretation.
    logger.info("Save loaded: %s", game_key)
    return instance


def _write_state(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_name(f"{path.stem}.tmp{path.suffix}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _rewrite_plaintext_credentials(
    state_path: Path, instance: GameInstance, *, state_has_plaintext: bool,
) -> None:
    """Persist upgraded (hashed) room credentials right after loading.

    The schema upgrade only happens in memory; without this an idle game would
    keep its plaintext room password and token on disk indefinitely, and the
    upgraded token's expiry would be recomputed on every load. The state file
    and the backup are checked independently (a current state can sit next to
    an older plaintext backup); the backup is upgraded in place and stays the
    older state.
    """
    if state_has_plaintext:
        try:
            _write_state(state_path, instance.to_dict())
        except OSError:
            logger.exception("升级房间凭据后写回存档失败: %s", state_path)
            return
    backup = state_path.with_name("state.backup.json")
    if not backup.exists():
        return
    try:
        raw = json.loads(backup.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raw = None
    if raw is not None and not room_access.payload_has_plaintext_credentials(raw):
        return
    try:
        upgraded = GameInstance.from_dict(normalize_save_payload(raw)).to_dict()
    except Exception as exc:
        # An unreadable backup must not keep plaintext either: fall back to
        # the state that was just loaded. Name the game, never the content
        # (no traceback: exception text could quote stored values).
        logger.warning(
            "备份存档无法解析或升级，已用当前存档覆盖以清除可能的明文房间凭据: game=%s file=%s (%s)",
            "|".join(str(part) for part in instance.game_key),
            backup,
            type(exc).__name__,
        )
        upgraded = instance.to_dict()
    try:
        _write_state(backup, upgraded)
    except OSError:
        logger.exception("升级房间凭据后写回备份失败: %s", backup)


def _restore_chatlog(
    registry: GameRegistry,
    instance: GameInstance,
    sp: Path,
    *,
    recovered_from_backup: bool = False,
) -> None:
    """把 chatlog.jsonl 的完整历史拼回 instance.log；老存档自动迁移。

    core_log（state.json 的 log[-100:]）是权威的最近窗口：save 时它直接来自内存
    log，一定反映 rollback/swipe 后的最新状态。chatlog 是 append-only 的完整历史，
    但 rollback 会留下死条目、swipe 会留下旧版本——二者都在 chatlog 末尾。因此以
    core_log[0] 为锚点对齐：找到它在 chatlog 中的位置，保留之前的更早历史作前缀，
    末尾用 core_log 替换（丢弃其后的死条目/旧版）。
    """
    chatlog = resolve_chatlog_path(
        sp, instance.run_id, recovered_from_backup=recovered_from_backup
    )
    core_log = list(instance.log)
    history: list = []
    if chatlog.exists():
        try:
            for line in chatlog.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    history.append(json.loads(line))
                except json.JSONDecodeError:
                    logger.warning("chatlog.jsonl 含无效行，已跳过: %s", chatlog)
        except OSError:
            logger.exception("读取 chatlog.jsonl 失败: %s", chatlog)
    if not history and core_log:
        if recovered_from_backup:
            # A backup state may sit next to a newer run's chatlog.jsonl.
            # Keep its core window in memory but never migrate it into a file
            # that may belong to another run; the next save writes its own.
            history = list(core_log)
        else:
            # 老存档自动迁移：把核心态里的 log 写入 chatlog.jsonl
            _append_chatlog(registry, instance)
            history = list(core_log)
    elif core_log and history:
        # 以 core_log[0] 为锚点对齐：chatlog 中锚点之前的更早历史保留，之后用 core_log
        # 替换。这丢弃了 chatlog 末尾因 rollback 残留的死条目、因 swipe 残留的旧版本。
        first_core = core_log[0]
        anchor = -1
        for i in range(len(history) - 1, -1, -1):
            if history[i] == first_core:
                anchor = i
                break
        if anchor >= 0:
            history = history[:anchor] + core_log
        else:
            # core_log[0] 不在 chatlog（swipe 改写了窗口边界轮且被非推进 save 写入
            # state.json，chatlog 仍是原版）：保留 chatlog 中早于 core_log 窗口的更早
            # 历史（按条数取前缀），末尾用 core_log 权威覆盖，避免丢失 r1..r(N-100)。
            prefix = len(history) - len(core_log)
            history = (history[:prefix] if prefix > 0 else []) + core_log
    elif core_log:
        history = core_log
    instance.restore_log_history(history)


async def recover_all(registry: GameRegistry) -> list[GameInstance]:
    """启动时恢复未完成对局；待幸运选择保持可处理，其余对局暂停。"""
    recovered: list[GameInstance] = []
    if not registry.save_dir.exists():
        return recovered

    for entry in registry.save_dir.iterdir():
        if not entry.is_dir():
            continue
        if not (entry / "state.json").exists() and \
           not (entry / "state.backup.json").exists():
            continue
        try:
            parts = entry.name.split(registry._KEY_SEPARATOR)
            if len(parts) < 3:
                for old_sep in ("|", ","):
                    parts = entry.name.split(old_sep)
                    if len(parts) >= 3:
                        break
            game_key = tuple(parts[:3])
            instance = await load(registry, game_key)
            if instance and (instance.state == GameState.ENDED or not run_finale.writable(instance)):
                # Frozen preparation / ended archive stays registered and
                # readable; never normalize its source phase or schedule it.
                continue
            if instance and instance.state != GameState.ENDED:
                kept_luck_pending = (
                    instance.state == GameState.ACTIVE_JUDGMENT
                    and checks.round_checks_prepared(instance)
                    and check_decisions.pending_any(instance)
                )
                kept_player_roll = checks.player_roll_waiting(instance)
                raw_gm_review = instance.modules.get("gm_review")
                gm_review_drafts = (
                    raw_gm_review.get("drafts")
                    if isinstance(raw_gm_review, dict)
                    else None
                )
                kept_gm_review = (
                    instance.state == GameState.ACTIVE_JUDGMENT
                    and isinstance(gm_review_drafts, dict)
                    and any(
                        isinstance(draft, dict) and draft.get("status") == "pending"
                        for draft in gm_review_drafts.values()
                    )
                )
                if kept_player_roll:
                    pending_roll = checks.player_roll(instance)
                    instance.round_unpriced_purchase_intents = list(
                        (pending_roll or {}).get("unpriced_purchase_intents") or [],
                    )
                if not kept_luck_pending and not kept_player_roll and not kept_gm_review:
                    instance.state = GameState.PAUSED
                elif kept_luck_pending:
                    # P2-F：重启后待幸运决定的局保持可处理，标记供前端提示
                    #（幸运超时定时器不跨重启；玩家手动决定或 GM decline 即可推进）。
                    instance.pending_luck_after_recovery = True
                recovered.append(instance)
        except Exception:
            logger.exception("恢复存档失败: %s", entry.name)

    logger.info("存档恢复完成: %d 个对局", len(recovered))
    return recovered


def _metadata_game_key(registry: GameRegistry, directory_name: str) -> str:
    """Derive the public game key from a save directory name (legacy separators aware)."""

    parts = directory_name.split(registry._KEY_SEPARATOR)
    if len(parts) < 3:
        for old_sep in ("|", ","):
            parts = directory_name.split(old_sep)
            if len(parts) >= 3:
                break
    return "|".join(str(part) for part in parts[:3])


def _collect_persisted_module_deps(data: dict[str, Any]) -> tuple[dict[str, list[str]], dict[str, Any]]:
    """Extract non-adventure module dependencies and selection diagnostics (read-only)."""

    from src.migrations.instance import CURRENT_INSTANCE_SCHEMA_VERSION

    reasons: list[str] = []
    has_schema_key = "instance_schema_version" in data and data.get("instance_schema_version") is not None
    raw_version = data.get("instance_schema_version")
    schema_version: int | None = None
    if has_schema_key:
        if isinstance(raw_version, bool) or not isinstance(raw_version, int) or raw_version < 1:
            reasons.append("unknown_schema")
        else:
            schema_version = raw_version
            if schema_version > CURRENT_INSTANCE_SCHEMA_VERSION:
                reasons.append("unknown_schema")

    raw_modules = data.get("modules")
    if raw_modules is not None and not isinstance(raw_modules, dict):
        reasons.append("modules_invalid")
        modules_map: dict[str, Any] = {}
    else:
        modules_map = raw_modules if isinstance(raw_modules, dict) else {}

    by_module: dict[str, list[str]] = {}

    def _add(pid: Any, source: str) -> None:
        if isinstance(pid, str) and pid:
            bucket = by_module.setdefault(pid, [])
            if source not in bucket:
                bucket.append(source)

    sel_present = "module_selection" in modules_map
    raw_sel = modules_map.get("module_selection")
    lock_slot = modules_map.get("content_pack_lock")
    lock_present = lock_slot is not None
    marker_present = isinstance(lock_slot, dict) and "selection_digest" in lock_slot
    lock_fingerprint = ""

    if isinstance(raw_sel, dict):
        pids = raw_sel.get("package_ids")
        if isinstance(pids, list):
            for pid in pids:
                _add(pid, "module_selection")
    if isinstance(lock_slot, dict):
        fp = lock_slot.get("stamp_fingerprint")
        if isinstance(fp, str):
            lock_fingerprint = fp
        pkgs = lock_slot.get("packages")
        if isinstance(pkgs, dict):
            for pid in pkgs:
                _add(pid, "content_pack_lock")

    cb = modules_map.get("content_binding")
    if isinstance(cb, dict):
        refs: list[Any] = [cb.get("world_ref")]
        book_refs = cb.get("book_refs")
        if isinstance(book_refs, list):
            refs.extend(book_refs)
        for ref in refs:
            if isinstance(ref, dict) and str(ref.get("source_kind") or "") in {"module", "plugin"}:
                _add(ref.get("source_id"), "content_binding")

    mech = modules_map.get("mechanics")
    if isinstance(mech, dict):
        for pid in mech:
            if pid != "__round_before__":
                _add(pid, "mechanics")

    # Resolve bound runtime id from persisted ruleset_runtime slot without mutating.
    persisted_rt_id = ""
    rt_slot = modules_map.get("ruleset_runtime")
    if isinstance(rt_slot, dict):
        rt_binding = rt_slot.get("binding")
        if isinstance(rt_binding, dict):
            rid = rt_binding.get("id")
            if isinstance(rid, str):
                persisted_rt_id = rid

    selection_mode = "protected_invalid" if reasons else "legacy"
    if not reasons and (sel_present or marker_present):
        if not sel_present or not marker_present or not isinstance(raw_sel, dict) or not isinstance(lock_slot, dict):
            selection_mode = "protected_invalid"
            reasons.append("selection_invalid")
        else:
            try:
                from src.engine.modules import content_pack_lock as lock_mod
                from src.engine.modules import module_selection as sel_mod

                val_reasons = sel_mod.validate_record(raw_sel)
                if val_reasons:
                    selection_mode = "protected_invalid"
                    reasons.extend(val_reasons[:4])
                elif not persisted_rt_id or persisted_rt_id != raw_sel.get("runtime_id"):
                    selection_mode = "protected_invalid"
                    reasons.append("selection_runtime_mismatch")
                elif not lock_mod._valid_stamp(lock_slot):
                    selection_mode = "protected_invalid"
                    reasons.append("selection_lock_invalid")
                else:
                    pkgs = lock_mod._normalize_packages(lock_slot.get("packages"))
                    calc_fp = lock_mod.fingerprint_of_packages(pkgs)
                    if (
                        lock_slot.get("stamp_fingerprint") != calc_fp
                        or raw_sel.get("lock_fingerprint") != calc_fp
                        or lock_slot.get(sel_mod.LOCK_MARKER_FIELD) != raw_sel.get("record_digest")
                        or set(pkgs) != set(raw_sel.get("package_ids") or ())
                    ):
                        selection_mode = "protected_invalid"
                        reasons.append("selection_lock_mismatch")
                    else:
                        selection_mode = "explicit"
            except Exception:  # noqa: BLE001 - single corrupt save stays conservative
                selection_mode = "protected_invalid"
                reasons.append("selection_validation_error")
    elif not reasons and lock_present and not isinstance(lock_slot, dict):
        selection_mode = "protected_invalid"
        reasons.append("selection_lock_invalid")
    elif reasons and (sel_present or marker_present):
        # Preserve any selection/runtime mismatch diagnostics when schema is also invalid.
        selection_mode = "protected_invalid"

    sorted_sources = {pid: sorted(srcs) for pid, srcs in sorted(by_module.items())}
    meta = {
        "instance_schema_version": schema_version,
        "module_ids": sorted(sorted_sources),
        "dependency_sources": sorted_sources,
        "selection_mode": selection_mode,
        "has_module_selection": sel_present,
        "has_content_pack_lock": lock_present,
        "lock_fingerprint": lock_fingerprint,
        "conservative_protection": bool(reasons),
        "protection_reasons": sorted(set(reasons)),
    }
    return sorted_sources, meta


def _state_metadata(path: Path) -> dict[str, Any] | None:
    """Read only the module-usage fields of one persisted state file."""

    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    binding = data.get("adventure_binding")
    binding = binding if isinstance(binding, dict) else {}
    source_kind, source_id = binding_source(binding)
    state = data.get("state")
    if isinstance(state, dict):
        state = state.get("value")
    _sources, module_meta = _collect_persisted_module_deps(data)
    return {
        "adventure_id": str(binding.get("adventure_id") or ""),
        "content_digest": str(binding.get("content_digest") or ""),
        "source_kind": source_kind,
        "source_id": source_id,
        "run_id": str(data.get("run_id") or ""),
        "state": str(state or ""),
        **module_meta,
    }


def scan_save_metadata(registry: GameRegistry) -> list[dict[str, Any]]:
    """Read-only metadata scan over every persisted save (FIX-01 §3.7).

    Module usage protection must cover **all persisted saves**, not only the
    in-memory instances recovered at startup: paused / ended saves and saves
    that failed to load but whose metadata is still readable all count.

    Never loads or mutates a save; a save whose state files are unreadable is
    still reported (``metadata_readable: False``) so the caller can surface it
    instead of silently treating it as unbound.
    """

    save_dir = registry.save_dir
    if not save_dir.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for entry in sorted(save_dir.iterdir(), key=lambda item: item.name):
        if not entry.is_dir():
            continue
        state_path = entry / "state.json"
        backup_path = entry / "state.backup.json"
        if not state_path.is_file() and not backup_path.is_file():
            continue
        metadata: dict[str, Any] | None = None
        state_json_unreadable = False
        for candidate in (state_path, backup_path):
            if candidate.is_file():
                metadata = _state_metadata(candidate)
                if metadata is not None:
                    break
                if candidate == state_path:
                    state_json_unreadable = True
        if metadata is not None:
            if state_json_unreadable:
                reasons = sorted({
                    *(metadata.get("protection_reasons") or ()),
                    "state_json_unreadable",
                })
                metadata = {
                    **metadata,
                    "conservative_protection": True,
                    "protection_reasons": reasons,
                }
            rows.append({
                "game_key": _metadata_game_key(registry, entry.name),
                "metadata_readable": True,
                **metadata,
            })
        else:
            rows.append({
                "game_key": _metadata_game_key(registry, entry.name),
                "metadata_readable": False,
                "adventure_id": "",
                "content_digest": "",
                "source_kind": "",
                "source_id": "",
                "run_id": "",
                "state": "",
                "conservative_protection": True,
                "protection_reasons": ["state_json_unreadable"] if state_json_unreadable else ["metadata_unreadable"],
            })
    return rows


_FINALE_ARCHIVE_EXACT = frozenset({
    "finale/epilogue.md",
    "finale/recap.md",
    "finale/gm-notes.md",
    "finale/source.json",
    "finale/receipt.json",
    "finale/manifest.json",
})
_FINALE_CHARACTER_RE = re.compile(r"^finale/characters/[a-f0-9]{64}\.json$")
_SAVE_PORTRAIT_MEMBER_RE = re.compile(r"^portraits/([a-f0-9]{64})\.webp$")
_MAX_SAVE_FINALE_MEMBER_BYTES = 2 * 1024 * 1024
_MAX_SAVE_PORTRAIT_MEMBER_BYTES = 3 * 1024 * 1024
_MAX_SAVE_PORTRAIT_COUNT = 64


def _save_member_limit(filename: str) -> int:
    if filename == "state.json":
        return game_instance.MAX_SAVE_STATE_BYTES
    if filename == "chatlog.jsonl":
        return game_instance.MAX_SAVE_CHATLOG_BYTES
    if filename in {"scene-image.asset", "map-background.asset"}:
        return 8 * 1024 * 1024
    if filename in _FINALE_ARCHIVE_EXACT or _FINALE_CHARACTER_RE.fullmatch(filename):
        return _MAX_SAVE_FINALE_MEMBER_BYTES
    if _SAVE_PORTRAIT_MEMBER_RE.fullmatch(filename):
        return _MAX_SAVE_PORTRAIT_MEMBER_BYTES
    return 0


def _rewrite_imported_portraits(node: Any, id_map: dict[str, str]) -> None:
    if isinstance(node, dict):
        if node.get("kind") == "upload":
            old_id = str(node.get("asset_id") or "")
            if old_id in id_map:
                node["asset_id"] = id_map[old_id]
        for value in node.values():
            _rewrite_imported_portraits(value, id_map)
    elif isinstance(node, list):
        for item in node:
            _rewrite_imported_portraits(item, id_map)


async def import_save_zip(
    registry: GameRegistry,
    payload: bytes,
    *,
    platform: str = "web",
    account_id: str = "web_bot",
    scene_image_importer: Callable[[bytes], dict[str, Any]] | None = None,
    map_background_importer: Callable[[bytes], dict[str, Any]] | None = None,
    avatar_importer: Callable[[bytes], dict[str, Any]] | None = None,
) -> dict:
    """导入导出的存档 zip（state.json + 可选历史/头图/头像/终章归档），作为新对局恢复。

    自动生成唯一新 game_key，不覆盖现有对局。关键点：
    - state.json 内的 game_key 改写为新值，否则 load 后 instance.game_key 仍是导出方
      原值，register 会把导入实例串到原始对局的内存槽（本机导出再导入即覆盖原对局）。
    - 写盘后立即 load+register，使新对局在 list_games 中可见，不必等重启 recover_all。
    安全校验：仅接受白名单成员路径（含只读 finale/ 与 portraits/），防路径穿越。
    返回 game_key 为 list（由路由层用公开 | 分隔符字符串化）。
    """
    if len(payload) > game_instance.MAX_SAVE_PACKAGE_BYTES:
        # 保持 error-only 契约（test_game_instance.py 断言精确字典），固定取 zh-CN 以便
        # HTTP 出口中间件命中冻结的 ERROR_CODE_MAP 补码并按请求语言重写。
        return {"ok": False, "error": t("engine.persistence.save_package_too_large", "zh-CN")}
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            infos = zf.infolist()
            raw_names = [info.filename for info in infos]
            names = set(raw_names)
            if len(raw_names) != len(names):
                return {"ok": False, "error": t("engine.persistence.archive_duplicate_files")}
            if "state.json" not in names:
                return {"ok": False, "error": t("engine.persistence.archive_missing_state")}
            # 先信任 ZIP 中央目录做资源预检，再解压成内存，防止高压缩比存档耗尽内存。
            unpacked_size = 0
            portrait_members: list[tuple[str, str]] = []
            for info in infos:
                if info.flag_bits & 0x1:
                    return {"ok": False, "error": t("engine.persistence.archive_encrypted")}
                if "\\" in info.filename or ".." in info.filename or info.filename.startswith("/"):
                    return {"ok": False, "error": t("engine.persistence.archive_invalid_files")}
                limit = _save_member_limit(info.filename)
                if limit <= 0:
                    return {"ok": False, "error": t("engine.persistence.archive_invalid_files")}
                if info.file_size > limit:
                    return {"ok": False, "error": t("engine.persistence.member_too_large", filename=info.filename)}
                portrait_match = _SAVE_PORTRAIT_MEMBER_RE.fullmatch(info.filename)
                if portrait_match:
                    portrait_members.append((portrait_match.group(1), info.filename))
                unpacked_size += info.file_size
            if len(portrait_members) > _MAX_SAVE_PORTRAIT_COUNT:
                return {"ok": False, "error": t("engine.persistence.archive_too_large")}
            if unpacked_size > game_instance.MAX_SAVE_UNPACKED_BYTES:
                return {"ok": False, "error": t("engine.persistence.archive_too_large")}
            state_data = zf.read("state.json")
            try:
                state_json = json.loads(state_data.decode("utf-8-sig"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return {"ok": False, "error": t("engine.persistence.state_not_json")}
            if not isinstance(state_json, dict) or "game_key" not in state_json:
                return {"ok": False, "error": t("engine.persistence.state_missing_game_key")}
            # Fail closed before creating any save directory or importing assets
            # when the archive targets an unsupported or malformed schema version.
            if "instance_schema_version" in state_json and state_json.get("instance_schema_version") is not None:
                from src.migrations.instance import CURRENT_INSTANCE_SCHEMA_VERSION

                raw_ver = state_json.get("instance_schema_version")
                if isinstance(raw_ver, bool) or not isinstance(raw_ver, int) or raw_ver < 1 or raw_ver > CURRENT_INSTANCE_SCHEMA_VERSION:
                    return {
                        "ok": False,
                        "error_code": "UNSUPPORTED_INSTANCE_SCHEMA",
                        "error": t("engine.persistence.unsupported_instance_schema"),
                        "status": 400,
                    }
            chatlog_data = zf.read("chatlog.jsonl") if "chatlog.jsonl" in names else b""
            scene_image_data = zf.read("scene-image.asset") if "scene-image.asset" in names else b""
            map_background_data = zf.read("map-background.asset") if "map-background.asset" in names else b""
            portrait_blobs = {
                old_id: zf.read(member_name)
                for old_id, member_name in portrait_members
            }
    except zipfile.BadZipFile:
        return {"ok": False, "error": t("engine.persistence.archive_not_zip")}
    except Exception as exc:
        logger.exception("导入存档解析失败")
        return {"ok": False, "error": t("engine.persistence.archive_parse_failed", exc=exc)}

    if portrait_blobs and avatar_importer is not None:
        remapped: dict[str, str] = {}
        for old_id, raw_portrait in portrait_blobs.items():
            if not raw_portrait:
                continue
            imported_portrait = avatar_importer(raw_portrait)
            portrait_ref = imported_portrait.get("portrait") if isinstance(imported_portrait, dict) else None
            if imported_portrait.get("ok") and isinstance(portrait_ref, dict):
                new_id = str(portrait_ref.get("asset_id") or "")
                if new_id:
                    remapped[old_id] = new_id
        if remapped:
            _rewrite_imported_portraits(state_json, remapped)

    try:
        container = media.payload_container(state_json)
    except ModuleStateError as exc:
        return {"ok": False, "error_code": "UNSUPPORTED_MEDIA_SCHEMA", "error": str(exc), "status": 400}
    scene_reference = container.get("scene_image")
    if isinstance(scene_reference, dict) and scene_reference.get("kind") == "save_asset":
        if scene_reference.get("path") != "scene-image.asset" or not scene_image_data:
            return {"ok": False, "error": t("engine.persistence.archive_missing_cover")}
        if scene_image_importer is None:
            return {"ok": False, "error": t("engine.persistence.cover_import_unsupported")}
        imported = scene_image_importer(scene_image_data)
        if not imported.get("ok") or not imported.get("scene_image"):
            return {"ok": False, "error": str(imported.get("error") or "冒险头图导入失败")}
        container["scene_image"] = imported["scene_image"]

    map_reference = container.get("map_background")
    if isinstance(map_reference, dict) and map_reference.get("kind") == "save_asset":
        if map_reference.get("path") != "map-background.asset" or not map_background_data:
            return {"ok": False, "error": t("engine.persistence.archive_missing_map_background")}
        if map_background_importer is None:
            return {"ok": False, "error": t("engine.persistence.map_background_import_unsupported")}
        imported = map_background_importer(map_background_data)
        if not imported.get("ok") or not imported.get("map_background"):
            return {"ok": False, "error": str(imported.get("error") or "地图背景导入失败")}
        container["map_background"] = imported["map_background"]

    # 生成唯一新 game_key：import_<毫秒时间戳>
    new_key = (platform, f"import_{int(time.time() * 1000)}", account_id)
    sp = _save_path(registry, new_key)
    sp.parent.mkdir(parents=True, exist_ok=True)
    # 导入是一个新的本地聚合体：保留进度与账本，但隔离 run/memory
    # 身份，避免同机导入后与原局共享长期记忆或接受原局异步结果。
    from src.migrations.instance import rebind_imported_game_state_payload

    # Rebinding scrubs every access credential; a password-protected save
    # arrives with its player entrance closed, which the GM is told about.
    access_closed = room_access.scrub_access_credentials(copy.deepcopy(state_json))
    state_json = rebind_imported_game_state_payload(
        state_json,
        game_key=new_key,
        run_id=f"run_{uuid4().hex}",
    )
    sp.write_text(json.dumps(state_json, ensure_ascii=False, indent=2), encoding="utf-8")
    if chatlog_data:
        sp.with_name("chatlog.jsonl").write_bytes(chatlog_data)
        imported_run_id = str(state_json.get("run_id") or "")
        per_run = _run_chatlog_path(sp, imported_run_id)
        if per_run is not None:
            _atomic_write_bytes(per_run, chatlog_data)
    # 立即加载并注册进内存，否则 list_games（只遍历内存）看不到导入的对局
    loaded_instance = await load(registry, new_key)
    module_selection_status: dict[str, Any] = {
        "mode": "legacy",
        "locked": False,
        "missing_ids": [],
        "diffs": [],
        "recovery_hint_code": "none",
        "protection_reasons": [],
    }
    if loaded_instance is not None:
        from src.engine.modules import content_pack_repair
        from src.engine.modules import module_selection as sel_mod

        sel_info = sel_mod.inspect_selection(loaded_instance)
        preview = content_pack_repair.repair_preview(loaded_instance)
        module_selection_status = {
            **preview,
            "protection_reasons": list(sel_info.get("reasons") or []),
        }
    logger.info("已导入存档为新对局: %s", sp.parent.name)
    return {
        "ok": True,
        "game_key": list(new_key),
        "player_access_closed": access_closed,
        "module_selection_status": module_selection_status,
    }


async def save_all_active(registry: GameRegistry) -> None:
    for instance in registry.list_active():
        try:
            await save(registry, instance)
        except Exception:
            logger.exception("保存失败: %s", instance.game_key)
            record_health_event(
                instance,
                component="save",
                code="SAVE_FAILED",
                severity="error",
                title="存档失败",
                message="当前游戏仍在内存中，但服务器重启后可能丢失最近进度。",
                impact="重启后可能回到旧回合。",
                fallback="memory_only",
                repair_hint="检查 data/saves 权限、磁盘空间和 JSON 文件是否被占用。",
            )

"""In-game social phone module slot (1v1 DM threads, moments, and schedules).

A self-contained persisted module slot mirroring ``affection``:
- Registers itself via ``register_module_state`` and ``module_hooks`` so core
  game flows stay decoupled from social-phone mechanics.
- Preserves unknown future ``schema_version`` values untouched on ``ensure()``
  and fails closed on writes and preflights.
- Snapshots before each round and restores cleanly on round abort, rollback,
  swipe, and instance reset.
- Exposes ``STATE_READ`` for ``"social_phone_unread"`` returning the current
  integer unread badge count.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import re
from typing import Any
import uuid

from src.engine import module_hooks
from src.engine.module_state import (
    ModuleStateError,
    ModuleStateSpec,
    get_module_state,
    register_module_state,
)

MODULE_NAME = "social_phone"
SCHEMA_VERSION = 1
LOG_FIELD = "pre_social_phone"
_BEFORE_ROUND = "_before_round"
SOCIAL_PHONE_UNREAD = "social_phone_unread"

MAX_THREADS = 64
MAX_MESSAGES_PER_THREAD = 200
MAX_MOMENTS = 100
MAX_LIKES_PER_MOMENT = 100
MAX_COMMENTS_PER_MOMENT = 100
MAX_SCHEDULE_NPCS = 64
MAX_SCHEDULE_ITEMS_PER_NPC = 40

MAX_ID_CHARS = 80
MAX_KEY_CHARS = 80
MAX_NAME_CHARS = 80
MAX_TEXT_CHARS = 2000
MAX_LOCATION_CHARS = 120
MAX_PHOTO_DESC_CHARS = 500
MAX_TIME_CHARS = 40
MAX_DAY_CHARS = 24
MAX_EMOJI_CHARS = 8
MAX_TITLE_CHARS = 120

ASSET_ID_RE = re.compile(r"^[a-f0-9]{64}$")
CANONICAL_EMOTIONS = frozenset({
    "neutral", "happy", "shy", "angry", "sad", "surprised", "serious", "smug",
})
_VALID_SENDERS = frozenset({"npc", "player"})
_VALID_AUTHOR_TYPES = frozenset({"npc", "player"})
_STATE_KEYS = ("enabled", "unread_count", "threads", "moments", "schedule", "inboxes")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _clean_str(value: Any, max_len: int) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:max_len]


def _clean_asset_id(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if ASSET_ID_RE.fullmatch(text):
        return text
    return None


def _clean_emotion(value: Any) -> str:
    text = str(value or "").strip().lower()
    return text if text in CANONICAL_EMOTIONS else "neutral"


def _clean_nonneg_int(value: Any) -> int:
    if type(value) is int and value >= 0:
        return value
    return 0


def fresh() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "enabled": True,
        "unread_count": 0,
        "threads": {},
        "inboxes": {},
        "moments": [],
        "schedule": {},
    }


def _clean_dm_message(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    sender = str(raw.get("sender") or "").strip().lower()
    if sender not in _VALID_SENDERS:
        return None
    text = _clean_str(raw.get("text"), MAX_TEXT_CHARS)
    if not text:
        return None
    msg_id = _clean_str(raw.get("id"), MAX_ID_CHARS) or _new_id("msg")
    return {
        "id": msg_id,
        "sender": sender,
        "text": text,
        "emotion": _clean_emotion(raw.get("emotion")),
        "voice_asset_id": _clean_asset_id(raw.get("voice_asset_id")),
        "image_asset_id": _clean_asset_id(raw.get("image_asset_id")),
        "in_game_time": _clean_str(raw.get("in_game_time"), MAX_TIME_CHARS),
        "created_at": _clean_str(raw.get("created_at"), MAX_TIME_CHARS) or _utc_now_iso(),
    }


def _clean_threads(raw: Any) -> dict[str, list[dict[str, Any]]]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[dict[str, Any]]] = {}
    for npc_key, items in raw.items():
        key = _clean_str(npc_key, MAX_KEY_CHARS)
        if not key or not isinstance(items, list):
            continue
        cleaned = [m for item in items if (m := _clean_dm_message(item)) is not None]
        if cleaned:
            out[key] = cleaned[-MAX_MESSAGES_PER_THREAD:]
        if len(out) >= MAX_THREADS:
            break
    return out


def _clean_like(raw: Any) -> dict[str, str] | None:
    if not isinstance(raw, dict):
        return None
    author_type = str(raw.get("author_type") or "").strip().lower()
    if author_type not in _VALID_AUTHOR_TYPES:
        return None
    author_id = _clean_str(raw.get("author_id"), MAX_KEY_CHARS)
    if not author_id:
        return None
    author_name = _clean_str(raw.get("author_name"), MAX_NAME_CHARS) or author_id
    return {
        "author_type": author_type,
        "author_id": author_id,
        "author_name": author_name,
    }


def _clean_comment(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    author_type = str(raw.get("author_type") or "").strip().lower()
    if author_type not in _VALID_AUTHOR_TYPES:
        return None
    author_id = _clean_str(raw.get("author_id"), MAX_KEY_CHARS)
    content = _clean_str(raw.get("content"), MAX_TEXT_CHARS)
    if not author_id or not content:
        return None
    reply_to = _clean_str(raw.get("reply_to_id"), MAX_ID_CHARS) or None
    return {
        "id": _clean_str(raw.get("id"), MAX_ID_CHARS) or _new_id("cmt"),
        "author_type": author_type,
        "author_id": author_id,
        "author_name": _clean_str(raw.get("author_name"), MAX_NAME_CHARS) or author_id,
        "content": content,
        "reply_to_id": reply_to,
        "created_at": _clean_str(raw.get("created_at"), MAX_TIME_CHARS) or _utc_now_iso(),
    }


def _clean_moment(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    author_type = str(raw.get("author_type") or "").strip().lower()
    if author_type not in _VALID_AUTHOR_TYPES:
        return None
    author_id = _clean_str(raw.get("author_id"), MAX_KEY_CHARS)
    content = _clean_str(raw.get("content"), MAX_TEXT_CHARS)
    if not author_id or not content:
        return None
    likes_raw = raw.get("likes")
    likes: list[dict[str, str]] = []
    seen_likes: set[tuple[str, str]] = set()
    if isinstance(likes_raw, list):
        for item in likes_raw:
            cleaned = _clean_like(item)
            if cleaned is None:
                continue
            ident = (cleaned["author_type"], cleaned["author_id"])
            if ident in seen_likes:
                continue
            seen_likes.add(ident)
            likes.append(cleaned)
            if len(likes) >= MAX_LIKES_PER_MOMENT:
                break

    comments_raw = raw.get("comments")
    comments: list[dict[str, Any]] = []
    if isinstance(comments_raw, list):
        for item in comments_raw:
            cleaned = _clean_comment(item)
            if cleaned is not None:
                comments.append(cleaned)
            if len(comments) >= MAX_COMMENTS_PER_MOMENT:
                break

    round_created = raw.get("round_created")
    clean_round = round_created if type(round_created) is int and round_created >= 0 else 0
    return {
        "id": _clean_str(raw.get("id"), MAX_ID_CHARS) or _new_id("mom"),
        "author_type": author_type,
        "author_id": author_id,
        "author_name": _clean_str(raw.get("author_name"), MAX_NAME_CHARS) or author_id,
        "content": content,
        "location": _clean_str(raw.get("location"), MAX_LOCATION_CHARS),
        "photo_description": _clean_str(raw.get("photo_description"), MAX_PHOTO_DESC_CHARS),
        "photo_asset_id": _clean_asset_id(raw.get("photo_asset_id")),
        "photo_use_reference": bool(raw.get("photo_use_reference", True)),
        "likes": likes,
        "comments": comments,
        "round_created": clean_round,
        "created_at": _clean_str(raw.get("created_at"), MAX_TIME_CHARS) or _utc_now_iso(),
    }


def _clean_moments(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw:
        cleaned = _clean_moment(item)
        if cleaned is not None:
            out.append(cleaned)
    return out[-MAX_MOMENTS:]


def _clean_schedule_item(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    title = _clean_str(raw.get("title"), MAX_TITLE_CHARS)
    if not title:
        return None
    return {
        "id": _clean_str(raw.get("id"), MAX_ID_CHARS) or _new_id("sch"),
        "day_label": _clean_str(raw.get("day_label"), MAX_DAY_CHARS),
        "start_time": _clean_str(raw.get("start_time"), 16),
        "end_time": _clean_str(raw.get("end_time"), 16),
        "location": _clean_str(raw.get("location"), MAX_LOCATION_CHARS),
        "emoji": _clean_str(raw.get("emoji"), MAX_EMOJI_CHARS),
        "title": title,
        "manual_locked": bool(raw.get("manual_locked", False)),
    }


def _clean_schedule(raw: Any) -> dict[str, list[dict[str, Any]]]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[dict[str, Any]]] = {}
    for npc_key, items in raw.items():
        key = _clean_str(npc_key, MAX_KEY_CHARS)
        if not key or not isinstance(items, list):
            continue
        cleaned = [s for item in items if (s := _clean_schedule_item(item)) is not None]
        if cleaned:
            out[key] = cleaned[:MAX_SCHEDULE_ITEMS_PER_NPC]
        if len(out) >= MAX_SCHEDULE_NPCS:
            break
    return out


def _clean_inboxes(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    return {
        uid: {
            "threads": _clean_threads(box.get("threads")),
            "unread_count": _clean_nonneg_int(box.get("unread_count")),
        }
        for uid, box in raw.items()
        if isinstance(uid, str) and uid and isinstance(box, dict)
    }


def _inbox(slot: dict[str, Any], uid: str, *, write: bool = False) -> dict[str, Any]:
    if not uid:
        return slot
    if write:
        return slot.setdefault("inboxes", {}).setdefault(uid, {"threads": {}, "unread_count": 0})
    return slot.get("inboxes", {}).get(uid, {})


def _clean_slice(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {
            "enabled": True,
            "unread_count": 0,
            "threads": {},
            "inboxes": {},
            "moments": [],
            "schedule": {},
        }
    return {
        "enabled": bool(raw.get("enabled", True)),
        "unread_count": _clean_nonneg_int(raw.get("unread_count", 0)),
        "threads": _clean_threads(raw.get("threads")),
        "inboxes": _clean_inboxes(raw.get("inboxes")),
        "moments": _clean_moments(raw.get("moments")),
        "schedule": _clean_schedule(raw.get("schedule")),
    }


def ensure(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return fresh()
    if raw.get("schema_version") != SCHEMA_VERSION:
        return raw
    cleaned = _clean_slice(raw)
    raw.update(cleaned)
    before = raw.get(_BEFORE_ROUND)
    if before is not None and not isinstance(before, dict):
        raw.pop(_BEFORE_ROUND, None)
    return raw


def require_writable(instance: Any) -> None:
    """Read-only transaction preflight; never repair or materialize a slot."""
    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        raise ModuleStateError("instance has no module state container")
    slot = modules.get(MODULE_NAME)
    if not isinstance(slot, dict):
        return
    if slot.get("schema_version") != SCHEMA_VERSION:
        raise ModuleStateError(
            f"unsupported social_phone module schema: {slot.get('schema_version')!r}"
        )


def _has_data(state: dict[str, Any]) -> bool:
    return bool(
        state.get("unread_count")
        or state.get("threads")
        or state.get("inboxes")
        or state.get("moments")
        or state.get("schedule")
        or state.get("enabled") is False
    )


def _visible_unread(slot: dict[str, Any], uid: str) -> int:
    shared = _clean_nonneg_int(slot.get("unread_count", 0))
    private = _clean_nonneg_int(_inbox(slot, uid).get("unread_count", 0)) if uid else 0
    return shared + private


def snapshot(instance: Any, uid: str = "") -> dict[str, Any]:
    """Return a deep copy of the public social_phone state (excluding internal snapshot)."""
    slot = get_module_state(instance, MODULE_NAME)
    return {
        "schema_version": SCHEMA_VERSION,
        "enabled": bool(slot.get("enabled", True)),
        "unread_count": _visible_unread(slot, uid),
        "threads": deepcopy(_inbox(slot, uid).get("threads") or {}),
        "moments": deepcopy(slot.get("moments") or []),
        "schedule": deepcopy(slot.get("schedule") or {}),
    }


def unread_count(instance: Any, uid: str = "") -> int:
    try:
        slot = get_module_state(instance, MODULE_NAME)
    except ModuleStateError:
        return 0
    return _visible_unread(slot, uid)


def mark_read(instance: Any, uid: str = "") -> int:
    require_writable(instance)
    slot = get_module_state(instance, MODULE_NAME)
    _inbox(slot, uid, write=True)["unread_count"] = 0
    slot["unread_count"] = 0
    return 0


def set_enabled(instance: Any, enabled: bool) -> bool:
    require_writable(instance)
    slot = get_module_state(instance, MODULE_NAME)
    slot["enabled"] = bool(enabled)
    return bool(enabled)


def append_dm(
    instance: Any,
    npc_key: str,
    *,
    sender: str,
    uid: str = "",
    text: str,
    emotion: str = "neutral",
    voice_asset_id: str | None = None,
    image_asset_id: str | None = None,
    in_game_time: str = "",
    created_at: str | None = None,
    increment_unread: bool = False,
) -> dict[str, Any]:
    require_writable(instance)
    key = _clean_str(npc_key, MAX_KEY_CHARS)
    if not key:
        raise ValueError("invalid npc_key")
    clean_text = _clean_str(text, MAX_TEXT_CHARS)
    if not clean_text:
        raise ValueError("DM text cannot be empty")
    clean_sender = str(sender or "").strip().lower()
    if clean_sender not in _VALID_SENDERS:
        raise ValueError(f"invalid DM sender: {sender!r}")

    slot = get_module_state(instance, MODULE_NAME)
    slot = _inbox(slot, uid, write=True)
    threads = slot.setdefault("threads", {})
    if key not in threads and len(threads) >= MAX_THREADS:
        raise ValueError("too many DM threads")

    message = {
        "id": _new_id("msg"),
        "sender": clean_sender,
        "text": clean_text,
        "emotion": _clean_emotion(emotion),
        "voice_asset_id": _clean_asset_id(voice_asset_id),
        "image_asset_id": _clean_asset_id(image_asset_id),
        "in_game_time": _clean_str(in_game_time, MAX_TIME_CHARS),
        "created_at": _clean_str(created_at, MAX_TIME_CHARS) or _utc_now_iso(),
    }
    history = threads.setdefault(key, [])
    history.append(message)
    if len(history) > MAX_MESSAGES_PER_THREAD:
        threads[key] = history[-MAX_MESSAGES_PER_THREAD:]
    if increment_unread:
        slot["unread_count"] = _clean_nonneg_int(slot.get("unread_count", 0)) + 1
    return deepcopy(message)


def add_moment(
    instance: Any,
    *,
    author_type: str,
    author_id: str,
    author_name: str,
    content: str,
    location: str = "",
    photo_description: str = "",
    photo_asset_id: str | None = None,
    photo_use_reference: bool = True,
    round_created: int = 0,
    created_at: str | None = None,
    increment_unread: bool = False,
) -> dict[str, Any]:
    require_writable(instance)
    clean_type = str(author_type or "").strip().lower()
    if clean_type not in _VALID_AUTHOR_TYPES:
        raise ValueError(f"invalid moment author_type: {author_type!r}")
    clean_id = _clean_str(author_id, MAX_KEY_CHARS)
    clean_content = _clean_str(content, MAX_TEXT_CHARS)
    if not clean_id or not clean_content:
        raise ValueError("moment author_id and content are required")
    clean_round = round_created if type(round_created) is int and round_created >= 0 else 0

    post = {
        "id": _new_id("mom"),
        "author_type": clean_type,
        "author_id": clean_id,
        "author_name": _clean_str(author_name, MAX_NAME_CHARS) or clean_id,
        "content": clean_content,
        "location": _clean_str(location, MAX_LOCATION_CHARS),
        "photo_description": _clean_str(photo_description, MAX_PHOTO_DESC_CHARS),
        "photo_asset_id": _clean_asset_id(photo_asset_id),
        "photo_use_reference": bool(photo_use_reference),
        "likes": [],
        "comments": [],
        "round_created": clean_round,
        "created_at": _clean_str(created_at, MAX_TIME_CHARS) or _utc_now_iso(),
    }
    slot = get_module_state(instance, MODULE_NAME)
    moments = slot.setdefault("moments", [])
    moments.append(post)
    if len(moments) > MAX_MOMENTS:
        slot["moments"] = moments[-MAX_MOMENTS:]
    if increment_unread:
        slot["unread_count"] = _clean_nonneg_int(slot.get("unread_count", 0)) + 1
    return deepcopy(post)


def _find_moment(slot: dict[str, Any], post_id: str) -> dict[str, Any] | None:
    target = str(post_id or "").strip()
    if not target:
        return None
    for post in slot.get("moments") or []:
        if isinstance(post, dict) and post.get("id") == target:
            return post
    return None


def find_moment(instance: Any, post_id: str) -> dict[str, Any] | None:
    slot = get_module_state(instance, MODULE_NAME)
    found = _find_moment(slot, post_id)
    return deepcopy(found) if found is not None else None


def toggle_like(
    instance: Any,
    post_id: str,
    *,
    author_type: str,
    author_id: str,
    author_name: str,
) -> tuple[dict[str, Any], bool]:
    require_writable(instance)
    clean_type = str(author_type or "").strip().lower()
    if clean_type not in _VALID_AUTHOR_TYPES:
        raise ValueError(f"invalid like author_type: {author_type!r}")
    clean_id = _clean_str(author_id, MAX_KEY_CHARS)
    if not clean_id:
        raise ValueError("like author_id is required")

    slot = get_module_state(instance, MODULE_NAME)
    post = _find_moment(slot, post_id)
    if post is None:
        raise KeyError(f"moment not found: {post_id!r}")

    likes = post.setdefault("likes", [])
    for idx, existing in enumerate(likes):
        if existing.get("author_type") == clean_type and existing.get("author_id") == clean_id:
            likes.pop(idx)
            return deepcopy(post), False

    if len(likes) >= MAX_LIKES_PER_MOMENT:
        raise ValueError("too many likes on moment")
    likes.append({
        "author_type": clean_type,
        "author_id": clean_id,
        "author_name": _clean_str(author_name, MAX_NAME_CHARS) or clean_id,
    })
    return deepcopy(post), True


def add_comment(
    instance: Any,
    post_id: str,
    *,
    author_type: str,
    author_id: str,
    author_name: str,
    content: str,
    reply_to_id: str | None = None,
    created_at: str | None = None,
    increment_unread: bool = False,
) -> dict[str, Any]:
    require_writable(instance)
    clean_type = str(author_type or "").strip().lower()
    if clean_type not in _VALID_AUTHOR_TYPES:
        raise ValueError(f"invalid comment author_type: {author_type!r}")
    clean_id = _clean_str(author_id, MAX_KEY_CHARS)
    clean_content = _clean_str(content, MAX_TEXT_CHARS)
    if not clean_id or not clean_content:
        raise ValueError("comment author_id and content are required")

    slot = get_module_state(instance, MODULE_NAME)
    post = _find_moment(slot, post_id)
    if post is None:
        raise KeyError(f"moment not found: {post_id!r}")

    comments = post.setdefault("comments", [])
    if len(comments) >= MAX_COMMENTS_PER_MOMENT:
        raise ValueError("too many comments on moment")
    comment = {
        "id": _new_id("cmt"),
        "author_type": clean_type,
        "author_id": clean_id,
        "author_name": _clean_str(author_name, MAX_NAME_CHARS) or clean_id,
        "content": clean_content,
        "reply_to_id": _clean_str(reply_to_id, MAX_ID_CHARS) or None,
        "created_at": _clean_str(created_at, MAX_TIME_CHARS) or _utc_now_iso(),
    }
    comments.append(comment)
    if increment_unread:
        slot["unread_count"] = _clean_nonneg_int(slot.get("unread_count", 0)) + 1
    return deepcopy(comment)


def set_moment_photo(instance: Any, post_id: str, photo_asset_id: str | None) -> dict[str, Any]:
    require_writable(instance)
    slot = get_module_state(instance, MODULE_NAME)
    post = _find_moment(slot, post_id)
    if post is None:
        raise KeyError(f"moment not found: {post_id!r}")
    post["photo_asset_id"] = _clean_asset_id(photo_asset_id)
    return deepcopy(post)


def replace_schedule(
    instance: Any,
    npc_key: str,
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Replace generated schedule entries while preserving ``manual_locked`` items."""
    require_writable(instance)
    key = _clean_str(npc_key, MAX_KEY_CHARS)
    if not key:
        raise ValueError("invalid npc_key")
    if not isinstance(items, list):
        raise ValueError("schedule items must be a list")

    slot = get_module_state(instance, MODULE_NAME)
    schedule = slot.setdefault("schedule", {})
    if key not in schedule and len(schedule) >= MAX_SCHEDULE_NPCS:
        raise ValueError("too many NPC schedules")

    existing = schedule.get(key) or []
    locked = [deepcopy(item) for item in existing if isinstance(item, dict) and item.get("manual_locked") is True]
    locked_ids = {item.get("id") for item in locked if item.get("id")}

    incoming: list[dict[str, Any]] = []
    for raw in items:
        cleaned = _clean_schedule_item(raw)
        if cleaned is None:
            continue
        if cleaned["id"] in locked_ids:
            continue
        incoming.append(cleaned)

    merged = (locked + incoming)[:MAX_SCHEDULE_ITEMS_PER_NPC]
    schedule[key] = merged
    return deepcopy(merged)


def add_schedule_item(instance: Any, npc_key: str, item: dict[str, Any]) -> dict[str, Any]:
    require_writable(instance)
    key = _clean_str(npc_key, MAX_KEY_CHARS)
    if not key:
        raise ValueError("invalid npc_key")
    cleaned = _clean_schedule_item(item)
    if cleaned is None:
        raise ValueError("invalid schedule item")
    slot = get_module_state(instance, MODULE_NAME)
    schedule = slot.setdefault("schedule", {})
    if key not in schedule and len(schedule) >= MAX_SCHEDULE_NPCS:
        raise ValueError("too many NPC schedules")
    bucket = schedule.setdefault(key, [])
    if len(bucket) >= MAX_SCHEDULE_ITEMS_PER_NPC:
        raise ValueError("too many schedule items for NPC")
    bucket.append(cleaned)
    return deepcopy(cleaned)


def reset(instance: Any) -> None:
    require_writable(instance)
    instance.modules[MODULE_NAME] = fresh()


def _begin(instance: Any) -> None:
    slot = get_module_state(instance, MODULE_NAME)
    slot[_BEFORE_ROUND] = deepcopy({k: slot.get(k) for k in _STATE_KEYS})


def _commit(instance: Any, entry: Any, _pre: Any) -> None:
    slot = get_module_state(instance, MODULE_NAME)
    before = slot.pop(_BEFORE_ROUND, None)
    if not isinstance(before, dict):
        before = deepcopy({k: slot.get(k) for k in _STATE_KEYS})
    if _has_data(before):
        entry[LOG_FIELD] = deepcopy(before)


def _abort(instance: Any) -> bool:
    slot = get_module_state(instance, MODULE_NAME)
    before = slot.pop(_BEFORE_ROUND, None)
    if not isinstance(before, dict):
        return False
    slot.update(_clean_slice(before))
    return True


def _rewind(instance: Any, entry: Any, _round: int, _source: str) -> None:
    require_writable(instance)
    before = entry.get(LOG_FIELD) if isinstance(entry, dict) else None
    state = fresh()
    if isinstance(before, dict):
        state.update(_clean_slice(before))
    instance.modules[MODULE_NAME] = state


def _read_state(instance: Any, kind: str) -> Any:
    if kind == SOCIAL_PHONE_UNREAD:
        return unread_count(instance)
    return None


register_module_state(ModuleStateSpec(MODULE_NAME, SCHEMA_VERSION, fresh, ensure))
module_hooks.register(module_hooks.ROUND_PROCESSING_BEGIN, MODULE_NAME, _begin)
module_hooks.register(module_hooks.ROUND_COMMIT, MODULE_NAME, _commit)
module_hooks.register(module_hooks.ROUND_ABORT, MODULE_NAME, _abort)
module_hooks.register(module_hooks.ROUND_REWIND_RESTORE, MODULE_NAME, _rewind)
module_hooks.register(module_hooks.ROUND_RECOVERY_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_RESET_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_RESET, MODULE_NAME, reset)
module_hooks.register(module_hooks.STATE_READ, MODULE_NAME, _read_state)

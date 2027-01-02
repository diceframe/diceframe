"""角色卡库服务：列表 / 保存 / 更新 / 删除 / SillyTavern 卡导入。"""

from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import logging
import tempfile
import threading
import time
import uuid
import zipfile
import functools
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.engine.character_utils import parse_character_card_document, parse_tavern_card
from src.content_modules.refs import ContentDraft, collect_content_refs
from src.lorebook.importer import commit_lorebook_import, draft_lorebook_import
from src.webui.character_card_projection import (
    card_now_ms,
    stamp_card_activity,
    valid_card_timestamp,
    CARD_PROVENANCE_KEY,
    card_provenance,
    card_signature,
    dedupe_cards,
    has_card_provenance,
    is_plugin_card,
    project_card_preview,
)
from src.localization.messages import t as translate
from src.webui.errors import error_payload

logger = logging.getLogger("trpg")


def _recovery_digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def character_content_draft(
    card: dict[str, Any], *, source_id: str = "local-card",
    kind: str = "character_template",
) -> ContentDraft:
    """Produce the shared, side-effect-free draft used by card adapters."""

    safe_source = "".join(ch.lower() if ch.isascii() and (ch.isalnum() or ch in "_-") else "_" for ch in source_id).strip("_") or "local-card"
    safe_external = "".join(
        ch.lower() if ch.isascii() and (ch.isalnum() or ch in "_-") else "_"
        for ch in str(card.get("id") or card.get("character_name") or "card")
    ).strip("_").lower() or "card"
    if not safe_external[0].isalpha() or not safe_external[0].isascii():
        safe_external = f"card-{safe_external}"
    return ContentDraft(
        kind=kind,
        source_kind="device",
        source_id=safe_source[:120],
        external_id=safe_external[:96],
        payload=copy.deepcopy(card),
        references=collect_content_refs(card, default_source=f"device:{safe_source[:120]}"),
        provenance={"adapter": "character_card"},
    )


@dataclass(frozen=True)
class CharacterCardDependencies:
    cards_path: Path
    ruleset_card_metadata: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None
    normalize_ruleset_card: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    is_ruleset_card: Callable[[dict[str, Any]], bool] | None = None
    lorebook: Any | None = None
    rebuild_lorebook_index: Callable[[str], None] | None = None
    resolve_avatar_file: Callable[[str], Path | None] | None = None
    save_avatar_upload: Callable[[str, str], dict[str, Any]] | None = None


_LIBRARY_LOCKS: dict[str, threading.RLock] = {}
_LIBRARY_LOCKS_GUARD = threading.Lock()


def library_lock(dependencies: CharacterCardDependencies) -> threading.RLock:
    """The one lock every read-modify-write of a card library file holds.

    ``cards.json`` has no storage-level invariant, so anything that checks the
    library and then writes it (signature merge, import identity uniqueness)
    must do both under this lock. It is re-entrant so a locked operation can
    call another one.

    It is a thread lock: it does not separate coroutines on the event loop
    thread (re-entrancy lets them all in). A locked section must therefore
    never ``await``; it stays atomic for coroutines only by running to
    completion without yielding.
    """

    key = str(Path(dependencies.cards_path).resolve())
    with _LIBRARY_LOCKS_GUARD:
        lock = _LIBRARY_LOCKS.get(key)
        if lock is None:
            lock = _LIBRARY_LOCKS[key] = threading.RLock()
        return lock


def _locked(function: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(function)
    def wrapper(dependencies: CharacterCardDependencies, *args: Any, **kwargs: Any) -> Any:
        with library_lock(dependencies):
            return function(dependencies, *args, **kwargs)

    return wrapper


@_locked
def authoring_recovery_snapshot(dependencies: CharacterCardDependencies, identity: str) -> dict[str, Any]:
    """Return a bounded, side-effect-free snapshot for narrative metadata undo."""
    card_id = str(identity or "").strip()
    cards = _read_cards(dependencies, strict=True)
    # update_character_card deduplicates the complete library before writing;
    # a recovery snapshot must refuse ambiguous source state rather than
    # journal a write that could silently discard an unrelated duplicate.
    if len(dedupe_cards(cards)) != len(cards):
        raise ValueError(translate("webui.services.character_cards.duplicate_cards_unsafe_recovery"))
    card = next((row for row in cards if row.get("id") == card_id), None)
    if not isinstance(card, dict):
        raise ValueError(translate("webui.services.character_cards.card_missing"))
    if dependencies.is_ruleset_card is not None and dependencies.is_ruleset_card(card):
        raise ValueError(translate("webui.services.character_cards.professional_card_no_narrative_recovery"))
    try:
        stat = dependencies.cards_path.stat()
        content_digest = hashlib.sha256(dependencies.cards_path.read_bytes()).hexdigest()
    except OSError as exc:
        raise ValueError(translate("webui.services.character_cards.library_read_failed")) from exc
    fields = {key: copy.deepcopy(card.get(key, "")) for key in ("character_name", "background", "race", "class")}
    return {
        "target_name": str(fields["character_name"]),
        "fields": fields,
        "version": _recovery_digest({"bytes": content_digest, "mtime_ns": stat.st_mtime_ns}),
    }


def _read_cards(dependencies: CharacterCardDependencies, *, strict: bool = False) -> list[dict[str, Any]]:
    path = dependencies.cards_path
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if strict and (not isinstance(data, list) or any(not isinstance(row, dict) for row in data)):
            raise ValueError("invalid character library")
        return data if isinstance(data, list) else []
    except Exception as exc:
        if strict:
            raise ValueError("existing character library could not be read") from exc
        logger.exception("读取角色卡库失败: %s", path)
        return []


def _write_cards(
    dependencies: CharacterCardDependencies,
    cards: list[dict[str, Any]],
) -> None:
    path = dependencies.cards_path
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(path)


def read_library(dependencies: CharacterCardDependencies) -> list[dict[str, Any]]:
    """Raw library rows; callers that write back must hold :func:`library_lock`."""

    return _read_cards(dependencies)


def write_library(dependencies: CharacterCardDependencies, cards: list[dict[str, Any]]) -> None:
    _write_cards(dependencies, cards)


def new_card_id(prefix: str = "card") -> str:
    return _new_card_id(prefix)


def to_library_card(character: dict, source: str = "") -> dict[str, Any]:
    """Re-shape any character/card dict into the library card shape."""

    return _to_character_card(character, source=source)


def _new_card_id(prefix: str) -> str:
    # time_ns() alone collides on coarse clocks (Windows), so two quick saves
    # could share an id and the second would overwrite the first.
    return f"{prefix}_{time.time_ns()}_{uuid.uuid4().hex[:8]}"


def _now_ms() -> int:
    return card_now_ms()


def _valid_timestamp(value: Any) -> int | None:
    return valid_card_timestamp(value)


def _sanitize_card_standing_portrait(value: Any) -> dict[str, str] | None:
    if not isinstance(value, dict):
        return None
    from src.webui.services.standing_portraits import ASSET_ID_RE

    kind = str(value.get("kind") or "").strip()
    asset_id = str(value.get("asset_id") or "").strip()
    if kind == "upload" and ASSET_ID_RE.fullmatch(asset_id):
        return {"kind": "upload", "asset_id": asset_id}
    return None


def _sanitize_card_standing_expressions(value: Any) -> dict[str, dict[str, str]]:
    if not isinstance(value, dict):
        return {}
    cleaned: dict[str, dict[str, str]] = {}
    for raw_key, raw_ref in value.items():
        if len(cleaned) >= 16:
            break
        key = str(raw_key or "").strip().lower()
        if not key or len(key) > 32:
            continue
        ref = _sanitize_card_standing_portrait(raw_ref)
        if ref is not None:
            cleaned[key] = ref
    return cleaned


def _to_character_card(character: dict, source: str = "") -> dict[str, Any]:
    cs = character.get("character_sheet", {}) if isinstance(character.get("character_sheet"), dict) else character
    name = character.get("character_name") or cs.get("character_name") or "冒险者"
    card: dict[str, Any] = {
        "id": character.get("card_id") or character.get("id") or cs.get("card_id") or cs.get("id") or _new_card_id("card"),
        "schema_version": 2,
        "character_name": name,
        "race": cs.get("race", character.get("race", "人类")),
        "class": cs.get("class", character.get("class", "冒险者")),
        "source": source,
    }
    # A library card is a reusable blueprint, not a snapshot of one running
    # game. Runtime-only HP, XP, death and temporary status are recomputed when
    # the card joins a game under its target rule.
    for key, default in (
        ("identity", {}),
        ("attributes", {}),
        ("skills", []),
        ("background", ""),
        ("equipment", []),
        ("inventory", []),
        ("key_items", []),
        ("gold", 30),
        ("currency", {}),
        ("portrait", {}),
    ):
        value = cs.get(key, character.get(key, default))
        card[key] = copy.deepcopy(value)
    standing_raw = cs.get("standing_portrait", character.get("standing_portrait"))
    standing_clean = _sanitize_card_standing_portrait(standing_raw)
    if standing_clean:
        card["standing_portrait"] = standing_clean
    expressions_raw = cs.get("standing_portrait_expressions", character.get("standing_portrait_expressions"))
    expressions_clean = _sanitize_card_standing_expressions(expressions_raw)
    if expressions_clean:
        card["standing_portrait_expressions"] = expressions_clean
    # Item instance identity: the per-sheet counter must travel with the rows
    # it numbered, otherwise minting after a card round-trip could collide.
    if "item_instance_sequence" in cs or "item_instance_sequence" in character:
        sequence = cs.get(
            "item_instance_sequence",
            character.get("item_instance_sequence", 0),
        )
        card["item_instance_sequence"] = copy.deepcopy(sequence)
    for key in ("rule_id", "rule_name", "rule_version", "mechanics", "language"):
        value = character.get(key, cs.get(key, ""))
        if value not in (None, ""):
            card[key] = str(value)
    # Professional cards retain canonical choices and version binding. Runtime
    # derived values are still discarded on reuse because create_player asks
    # the selected runtime to rebuild the complete submission from these choices.
    for key in ("rule_binding", "ruleset_character"):
        value = cs.get(key, character.get(key))
        if isinstance(value, dict):
            card[key] = copy.deepcopy(value)
    from src.engine.roleplay_profile import normalize_roleplay_profile

    rp_value = normalize_roleplay_profile(cs.get("roleplay_profile", character.get("roleplay_profile")))
    if rp_value:
        card["roleplay_profile"] = rp_value
    from src.engine.persona_profile import normalize_persona_profile

    profile_value = normalize_persona_profile(cs.get("profile", character.get("profile")))
    if profile_value:
        card["profile"] = profile_value
    # 插件导入的卡带来源标记（source_plugin / plugin_content_id），保存时必须透传；
    # 否则卸载清理按 source_plugin 过滤会匹配不到，插件卡成了无法清理的残留。
    for key in ("source_plugin", "plugin_content_id", "raw_sillytavern"):
        value = character.get(key, cs.get(key))
        if value not in (None, ""):
            card[key] = copy.deepcopy(value)
    # Import provenance is server bookkeeping: it survives every re-shaping of
    # a card, but only in its valid form. Whether a caller may *supply* it
    # is decided at the write boundary (see save_character_card), not here.
    provenance = card_provenance(character) or card_provenance(cs)
    if provenance is not None:
        card[CARD_PROVENANCE_KEY] = provenance
    return card


@_locked
def list_character_cards(
    dependencies: CharacterCardDependencies,
) -> dict[str, Any]:
    cards = _read_cards(dependencies)
    deduped = dedupe_cards(cards)
    if len(deduped) != len(cards):
        _write_cards(dependencies, deduped)
        cards = deduped
    visible_cards = []
    for card in cards:
        visible = copy.deepcopy(card)
        metadata = (
            dependencies.ruleset_card_metadata(card)
            if dependencies.ruleset_card_metadata is not None
            else None
        )
        if metadata is not None:
            visible["ruleset_runtime"] = metadata
        try:
            visible["card_preview"] = project_card_preview(visible)
        except Exception:
            # One malformed legacy card must not break the whole library listing.
            pass
        visible_cards.append(visible)
    return {"cards": visible_cards, "total": len(visible_cards)}


def is_shareable_card(card: dict[str, Any]) -> bool:
    """A card anyone at a table may see: plugin-shipped cards or cards explicitly
    marked ``owner_scope == "shared"`` by the host.

    Private owner cards (empty ``owner_scope``) and player-passport cards remain
    hidden from non-owners unless explicitly shared by the host.
    """
    return is_plugin_card(card) or str(card.get("owner_scope") or "").strip() == "shared"


def list_shareable_character_cards(
    dependencies: CharacterCardDependencies,
) -> dict[str, Any]:
    """The library as a non-owner at a table may see it (plugin & host-shared cards)."""
    listed = list_character_cards(dependencies)
    cards = [card for card in listed["cards"] if is_shareable_card(card)]
    return {"cards": cards, "total": len(cards)}


# Provenance only the plugin import path may set; a card carrying them is
# shown at every table, so a game save must never forge them.
PLUGIN_CARD_MARKERS = ("source_plugin", "plugin_content_id", "raw_sillytavern")
#: Label a save that carries no source of its own is filed under.
DEFAULT_CARD_SOURCE = "角色卡库"
#: Server bookkeeping a table save cannot legitimately carry.  When such a save
#: replaces a matched library card in place, the existing card's own markers are
#: kept: plugin ownership drives enable/disable/uninstall cleanup and table
#: visibility, and the Tavern original is what a re-export round trip needs.
#: ``ruleset_revision`` is deliberately *not* kept: the replacement content is a
#: rebuild, so a client holding the pre-rebuild revision must refresh instead of
#: advancing on top of it.
_PRESERVED_ON_REPLACE = (*PLUGIN_CARD_MARKERS, CARD_PROVENANCE_KEY)
# Identity a game save must not dictate: it would let a sheet overwrite an
# existing library card by id.
_CARD_IDENTITY_KEYS = ("id", "card_id")


def _strip_keys(character: dict, keys: tuple[str, ...]) -> dict:
    cleaned = copy.deepcopy(character)
    sheets = [cleaned]
    if isinstance(cleaned.get("character_sheet"), dict):
        sheets.append(cleaned["character_sheet"])
    for target in sheets:
        for key in keys:
            target.pop(key, None)
    return cleaned


def _strip_untrusted_card_fields(character: dict) -> dict:
    return _strip_keys(
        character, (*PLUGIN_CARD_MARKERS, *_CARD_IDENTITY_KEYS, CARD_PROVENANCE_KEY),
    )


def strip_card_provenance(character: dict) -> dict:
    """Drop caller-supplied provenance: only server-side import code sets it."""

    return _strip_keys(character, (CARD_PROVENANCE_KEY,))


def preview_character_card_create(dependencies: CharacterCardDependencies, character: dict) -> dict[str, Any]:
    """Validate a reusable blueprint and expose every create conflict without writing."""
    source = str(character.get("source") or DEFAULT_CARD_SOURCE)
    candidate = _to_character_card(character, source=source)
    if dependencies.normalize_ruleset_card is not None:
        candidate = dependencies.normalize_ruleset_card(candidate)
    card = _to_character_card(candidate, source=source)
    conflicts = [str(row.get("id") or "") for row in _read_cards(dependencies, strict=True)
                 if row.get("id") == card["id"] or card_signature(row) == card_signature(card)]
    return {"card": card, "conflicts": conflicts}


@_locked
def create_character_card(dependencies: CharacterCardDependencies, character: dict) -> dict[str, Any]:
    """Reviewed create-only boundary; the normal save upsert is deliberately separate."""
    checked = preview_character_card_create(dependencies, character)
    if checked["conflicts"]:
        raise ValueError("character target already exists")
    card = checked["card"]
    stamp_card_activity(card)
    _write_cards(dependencies, [*_read_cards(dependencies, strict=True), card])
    return {"ok": True, "card": card}


@_locked
def save_character_card(
    dependencies: CharacterCardDependencies,
    character: dict,
    *,
    from_game: bool = False,
) -> dict[str, Any]:
    """Save a card into the library.

    ``from_game``: the auto-save of a table character (join, sheet edit).
    Such a save never carries plugin provenance or a card id and never
    replaces a plugin card or an imported (provenance) card; it is kept as a
    separate card instead.

    Import provenance is never taken from the caller. A save that replaces an
    imported card by its id keeps that card's recorded provenance; signature
    matching never merges into an imported card.
    """
    character = strip_card_provenance(character)
    owner_scope = str(character.get("owner_scope") or "").strip()
    is_passport_scoped = owner_scope.startswith("passport:")
    if from_game or is_passport_scoped:
        character = _strip_untrusted_card_fields(character)
        if is_passport_scoped:
            character = {**character, "owner_scope": owner_scope, "source": DEFAULT_CARD_SOURCE}
    source = str(character.get("source") or DEFAULT_CARD_SOURCE)
    # Game creation passes a player wrapper with mechanics nested under
    # ``character_sheet``. Convert that wrapper to the reusable card shape
    # before professional validation so the canonical blueprint is not missed.
    candidate = _to_character_card(character, source=source)
    try:
        if dependencies.normalize_ruleset_card is not None:
            candidate = dependencies.normalize_ruleset_card(candidate)
    except ValueError as exc:
        return {
            "ok": False,
            "error_code": str(getattr(exc, "code", "INVALID_RULESET_CHARACTER")),
            "error": str(exc),
        }
    voice_profile = str(character.get("voice_profile") or "").strip()
    card = _to_character_card(candidate, source=source)
    # A table-save wrapper may carry the profile only inside character_sheet.
    from src.engine.persona_profile import normalize_persona_profile

    profile_value = normalize_persona_profile(
        candidate.get("profile", character.get("profile")),
    )
    if profile_value:
        card["profile"] = profile_value
    if owner_scope:
        card["owner_scope"] = owner_scope
    if voice_profile:
        card["voice_profile"] = voice_profile
    if from_game:
        card = _strip_untrusted_card_fields(card)
        card["id"] = _new_card_id("card")
    elif is_passport_scoped:
        preserved_id = str(card.get("id") or "").strip()
        card = _strip_untrusted_card_fields(card)
        card["id"] = preserved_id or _new_card_id("card")
        card["owner_scope"] = owner_scope
        card["source"] = DEFAULT_CARD_SOURCE
        if len(json.dumps(card, ensure_ascii=False).encode("utf-8")) > 256 * 1024:
            return error_payload("webui.services.sheet_proposals.card_payload_too_large", code="card_payload_too_large")
    cards = _read_cards(dependencies)
    if is_passport_scoped:
        # 绝不允许非 owner 卡片与不同 owner_scope 复用同一 id，防止跨作用域碰撞。
        if any(
            existing.get("id") == card["id"]
            and str(existing.get("owner_scope") or "") != owner_scope
            for existing in cards
        ):
            card["id"] = _new_card_id("card")
    sig = card_signature(card)

    def replaceable(existing: dict[str, Any]) -> bool:
        if str(existing.get("owner_scope") or "") != str(card.get("owner_scope") or ""):
            return False
        return not (
            from_game and (is_shareable_card(existing) or has_card_provenance(existing))
        )

    def mergeable(existing: dict[str, Any]) -> bool:
        # Same-looking is not same-identity for an imported card.
        return replaceable(existing) and not has_card_provenance(existing)

    def same_card(existing: dict[str, Any]) -> bool:
        if existing.get("id") == card["id"]:
            return replaceable(existing)
        return mergeable(existing) and card_signature(existing) == sig

    replacing_existing = False
    replaced_existing: dict[str, Any] | None = None
    for existing in cards:
        if same_card(existing):
            replacing_existing = True
            replaced_existing = existing
            card["id"] = existing.get("id") or card["id"]
            for key in _PRESERVED_ON_REPLACE:
                if key == CARD_PROVENANCE_KEY:
                    provenance = card_provenance(existing)
                    if provenance is not None:
                        card[CARD_PROVENANCE_KEY] = provenance
                    continue
                kept = existing.get(key)
                if kept not in (None, "", {}) and card.get(key) in (None, "", {}):
                    card[key] = copy.deepcopy(kept)
            # A table save carries no source of its own; only an explicit one may
            # relabel a card (the plugin/user label is otherwise the record).
            existing_source = str(existing.get("source") or "")
            if existing_source and source == DEFAULT_CARD_SOURCE:
                card["source"] = existing_source
            break
    if is_passport_scoped and not replacing_existing:
        scoped_count = sum(1 for c in cards if str(c.get("owner_scope") or "") == owner_scope)
        if scoped_count >= 64:
            return error_payload("webui.services.sheet_proposals.passport_card_limit", code="passport_card_limit")
    stamp_card_activity(card, previous=replaced_existing)
    cards = [c for c in cards if not same_card(c)]
    cards.append(card)
    cards = dedupe_cards(cards)
    _write_cards(dependencies, cards)
    return {"ok": True, "card": card}


@_locked
def update_character_card(
    dependencies: CharacterCardDependencies,
    card_id: str,
    patch: dict[str, Any],
    *,
    expected_owner_scope: str | None = None,
) -> dict[str, Any]:
    cards = dedupe_cards(_read_cards(dependencies))
    for idx, old in enumerate(cards):
        if old.get("id") != card_id:
            continue
        if expected_owner_scope is not None and str(old.get("owner_scope") or "") != expected_owner_scope:
            continue
        if (
            dependencies.is_ruleset_card is not None
            and dependencies.is_ruleset_card(old)
        ):
            # Allow the local host (expected_owner_scope is None) to toggle table
            # sharing metadata (owner_scope in {"", "shared"}) on professional cards
            # without bypassing authoritative ruleset validation for mechanical fields.
            if (
                expected_owner_scope is None
                and set(patch.keys()) == {"owner_scope"}
                and str(patch.get("owner_scope") or "").strip() in {"", "shared"}
            ):
                updated = {**old, "owner_scope": str(patch.get("owner_scope") or "").strip()}
                updated["schema_version"] = 2
                updated["id"] = card_id
                cards[idx] = updated
                _write_cards(dependencies, cards)
                return {"ok": True, "card": updated}
            return {
                "ok": False,
                "error_code": "RULESET_CHARACTER_OPERATION_REQUIRED",
                "error": translate("webui.services.character_cards.professional_card_no_legacy_edit"),
            }
        updated = {**old}
        allowed_scalar: tuple[str, ...] = (
            "character_name", "race", "class", "background", "gold",
            "rule_id", "rule_name", "rule_version", "mechanics", "language",
            "voice_profile",
        )
        if expected_owner_scope is None:
            allowed_scalar = (*allowed_scalar, "source", "owner_scope")
        for key in allowed_scalar:
            if key in patch:
                updated[key] = patch[key]
        for key in (
            "identity", "attributes", "skills", "equipment", "inventory", "key_items",
            "currency", "rule_binding", "ruleset_character",
        ):
            if key in patch and isinstance(patch[key], (dict, list)):
                updated[key] = patch[key]
        if "portrait" in patch:
            if patch["portrait"] is None:
                updated.pop("portrait", None)
            elif isinstance(patch["portrait"], dict):
                updated["portrait"] = patch["portrait"]
        if "standing_portrait" in patch:
            standing_clean = _sanitize_card_standing_portrait(patch["standing_portrait"])
            if standing_clean is None:
                updated.pop("standing_portrait", None)
            else:
                updated["standing_portrait"] = standing_clean
        if "standing_portrait_expressions" in patch:
            expressions_clean = _sanitize_card_standing_expressions(patch["standing_portrait_expressions"])
            if not expressions_clean:
                updated.pop("standing_portrait_expressions", None)
            else:
                updated["standing_portrait_expressions"] = expressions_clean
        if "roleplay_profile" in patch:
            from src.engine.roleplay_profile import validate_roleplay_profile

            try:
                rp = validate_roleplay_profile(patch["roleplay_profile"])
            except ValueError as exc:
                return {"ok": False, "error": str(exc), "error_code": "invalid_roleplay_profile"}
            if rp is None:
                updated.pop("roleplay_profile", None)
            else:
                updated["roleplay_profile"] = rp
        if "profile" in patch:
            from src.engine.persona_profile import merge_persona_profile

            try:
                profile = merge_persona_profile(updated.get("profile"), patch["profile"])
            except ValueError as exc:
                return {
                    "ok": False,
                    "error": translate("webui.services.character_cards.invalid_persona_profile", error=str(exc)),
                    "error_code": "invalid_persona_profile",
                }
            if profile is None:
                updated.pop("profile", None)
            else:
                updated["profile"] = profile
        if expected_owner_scope is not None:
            updated["owner_scope"] = expected_owner_scope
            if len(json.dumps(updated, ensure_ascii=False).encode("utf-8")) > 256 * 1024:
                return error_payload("webui.services.sheet_proposals.card_payload_too_large", code="card_payload_too_large")
        updated["schema_version"] = 2
        updated["id"] = card_id
        stamp_card_activity(updated, previous=old)
        cards[idx] = updated
        _write_cards(dependencies, cards)
        return {"ok": True, "card": updated}
    return error_payload("webui.services.character_cards.card_missing_with_id", card_id=card_id)


@_locked
def delete_character_card(
    dependencies: CharacterCardDependencies,
    card_id: str,
    *,
    expected_owner_scope: str | None = None,
) -> dict[str, Any]:
    cards = dedupe_cards(_read_cards(dependencies))
    if expected_owner_scope is not None:
        kept = [
            c for c in cards
            if not (c.get("id") == card_id and str(c.get("owner_scope") or "") == expected_owner_scope)
        ]
    else:
        kept = [c for c in cards if c.get("id") != card_id]
    if len(kept) == len(cards):
        return error_payload("webui.services.character_cards.card_missing_with_id", card_id=card_id)
    _write_cards(dependencies, kept)
    return {"ok": True, "card_id": card_id}


def _tavern_to_character_card(tavern: dict, file_name: str = "") -> dict[str, Any]:
    background_parts = []
    for label, key in (("描述", "description"), ("性格", "personality"),
                       ("场景", "scenario"), ("初次发言", "first_mes")):
        value = (tavern.get(key) or "").strip()
        if value:
            background_parts.append(f"{label}: {value}")
    # 酒馆卡的扮演指令：system_prompt / post_history_instructions 一并带进 background，
    # AI 扮演该角色时能读到行为约束（game_lifecycle 会把 background 送进 prompt）。
    for label, key in (("扮演指令", "system_prompt"), ("后续指令", "post_history_instructions")):
        value = (tavern.get(key) or "").strip()
        if value:
            background_parts.append(f"{label}: {value}")
    source = f"SillyTavern: {file_name}" if file_name else "SillyTavern"
    if tavern.get("character_book"):
        source += f"（含 {len(tavern['character_book'])} 条角色世界书）"
    return {
        "id": _new_card_id("st"),
        "schema_version": 2,
        "character_name": tavern.get("name") or "未命名",
        "race": "人类",
        "class": "冒险者",
        "attributes": {},
        "skills": [],
        "background": "\n".join(background_parts),
        "equipment": [],
        "gold": 30,
        "source": source,
        "rule_id": "",
        "raw_sillytavern": tavern,
    }


_NSFW_MARKERS = ("nsfw", "18+", "成人", "explicit", "lewd", "porn", "erotic", "submissive", "dominant", "bdsm", "sensual", "intimate")


def _tavern_has_nsfw(tavern: dict) -> bool:
    """检测酒馆卡是否带成人内容标记（NSFW/18+）。返回布尔，文案由前端 i18n 按语言显示。"""
    haystack_parts: list[str] = []
    tags = tavern.get("tags")
    if isinstance(tags, list):
        haystack_parts.extend(str(t).lower() for t in tags if str(t).strip())
    for key in ("system_prompt", "post_history_instructions", "description"):
        value = str(tavern.get(key) or "").strip()
        if value:
            haystack_parts.append(value.lower())
    haystack = " ".join(haystack_parts)
    return any(marker in haystack for marker in _NSFW_MARKERS)


#: Embedded character lore is labelled so the product flow can present it as
#: "Imported character lore" instead of an anonymous Book.
CHARACTER_LORE_ROLE = "character_card"
CHARACTER_LORE_LABEL = "Imported character lore"


def commit_character_book(
    lorebook: Any,
    *,
    name: str,
    book: dict[str, Any] | None,
    book_id: str,
    entry_id_prefix: str,
    world_id: str = "",
    character_uid: str = "",
) -> dict[str, Any]:
    """Canonicalize an embedded ``character_book`` through the lorebook_v3 path.

    Single authority for every Character Card / Tavern entry point: importing the
    card body stays separate, and the embedded book always goes

        lorebook_v3 adapter → canonical commit → binding

    Binding precedence follows the work order: a canonical character uid wins,
    otherwise the current world, otherwise the book is left unbound. The keys of
    the book are never renamed, so settings and unknown extensions survive.
    """

    payload = {"spec": "lorebook_v3", "data": {"lorebook": dict(book or {})}}
    draft = draft_lorebook_import(payload)
    if not str(draft.name or "").strip() or draft.name == "Lorebook v3":
        draft.name = f"{name} lore" if str(name or "").strip() else CHARACTER_LORE_LABEL
    draft.source["entry_id_mode"] = "external"
    # Preserve a real source entry id so provenance keeps the external identity;
    # only entries that carry no id get a deterministic synthesized one. The
    # canonical commit still guards against an external id colliding with an
    # entry that already belongs to another book.
    for index, entry in enumerate(draft.entries):
        if not str(entry.external_id or "").strip():
            entry.external_id = f"{entry_id_prefix}_{index}"

    binding: dict[str, Any] | None = None
    # A bogus world must not create a dangling binding: the card import itself
    # already succeeded, so fall back to unbound rather than binding nowhere.
    if str(world_id or "").strip() and hasattr(lorebook, "get_world") and not lorebook.get_world(str(world_id)):
        world_id = ""
    if str(character_uid or "").strip():
        binding = {
            "id": f"binding:{book_id}:character", "scope_kind": "character",
            "scope_id": str(character_uid), "role": CHARACTER_LORE_ROLE,
        }
    elif str(world_id or "").strip():
        binding = {
            "id": f"binding:{book_id}:world", "scope_kind": "world",
            "scope_id": str(world_id), "role": CHARACTER_LORE_ROLE,
        }
    commit_lorebook_import(lorebook, draft, binding, book_id=book_id)
    return {
        "book_id": book_id,
        "name": draft.name,
        "entries": len(draft.entries),
        "role": CHARACTER_LORE_ROLE,
        "label": CHARACTER_LORE_LABEL,
        "binding": binding,
    }


def _import_tavern_as_npc(
    dependencies: CharacterCardDependencies,
    tavern: dict,
    world_id: str,
    document: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """把酒馆卡导入为指定世界的 NPC 世界书条目，并拆入内嵌角色世界书。

    酒馆卡本质是「AI 扮演的角色」，落成 NPC 比塞进 TRPG 角色卡（强填 race/class/
    属性）更自然：description/personality/scenario/first_mes 拼成条目 content，
    名字+tags 做 keywords 触发出场；内嵌 character_book 拆成同世界 other 条目。
    """
    if not world_id:
        return error_payload("webui.services.character_cards.npc_import_needs_world")
    lorebook = dependencies.lorebook
    if not lorebook:
        return error_payload("webui.services.character_cards.lorebook_library_disabled")
    if not lorebook.get_world(world_id):
        return error_payload("webui.services.character_cards.target_world_missing")
    name = str(tavern.get("name") or "未命名").strip()
    safe_name = name.replace(" ", "_") or "npc"
    entry_id = f"{world_id}_tavern_{safe_name}"
    keywords = [name] + [str(t).strip() for t in (tavern.get("tags") or []) if str(t).strip()]
    content_parts: list[str] = []
    for label, key in (("描述", "description"), ("性格", "personality"),
                       ("背景", "scenario"), ("初次见面", "first_mes")):
        value = str(tavern.get(key) or "").strip()
        if value:
            content_parts.append(f"{label}: {value}")
    # 酒馆卡的扮演指令：system_prompt / post_history_instructions 一并进 content，
    # AI 扮演该 NPC 时能读到行为约束（世界书条目 content 会进 lorebook_matches）。
    for label, key in (("扮演指令", "system_prompt"), ("后续指令", "post_history_instructions")):
        value = str(tavern.get(key) or "").strip()
        if value:
            content_parts.append(f"{label}: {value}")
    npc_entry = {
        "id": entry_id,
        "world_id": world_id,
        "name": name,
        "type": "npc",
        "keywords": keywords[:12],
        "content": "\n".join(content_parts),
        "tier": "core",
    }
    if lorebook.get_entry(entry_id):
        lorebook.update_entry(entry_id, npc_entry)
    else:
        lorebook.add_entry(npc_entry)
    # Embedded character_book is a separate canonical book.  It must retain
    # settings/entry controls through the same adapter/preview/commit path.
    raw_data = (document or {}).get("data") if isinstance(document, dict) else None
    book = raw_data.get("character_book") if isinstance(raw_data, dict) else None
    if not isinstance(book, dict):
        entries = tavern.get("character_book") or []
        book = {"name": f"{name} Lorebook", "entries": entries}
    embedded_book_id = f"character_card:{world_id}:{safe_name}"
    lore = commit_character_book(
        lorebook, name=name, book=book, book_id=embedded_book_id,
        entry_id_prefix=f"{world_id}_tavern_{safe_name}_book", world_id=world_id,
    )
    book_imported = int(lore["entries"])
    if dependencies.rebuild_lorebook_index is not None:
        dependencies.rebuild_lorebook_index(world_id)
    logger.info("酒馆卡已导入为 NPC: %s -> world=%s（含 %d 条世界书）", name, world_id, book_imported)
    result: dict[str, Any] = {
        "ok": True, "imported_as": "npc", "npc_name": name,
        "world_id": world_id, "lorebook_entries": book_imported,
        "content_draft": character_content_draft(
            npc_entry, source_id=f"{world_id}-{safe_name}", kind="npc"
        ).to_portable_dict(),
    }
    if _tavern_has_nsfw(tavern):
        result["nsfw_warning"] = True
    result["lorebook_book_id"] = embedded_book_id
    result["lorebook"] = lore
    return result


def _is_diceframe_card(data: dict) -> bool:
    """判断 JSON 是否为 DiceFrame 自家角色卡格式（vs 酒馆 chara_card 格式）。

    DiceFrame 卡特征：顶层有 schema_version + 至少一个 TRPG 特有字段
    （attributes / skills / rule_id / mechanics）。酒馆卡是 {data: {...}} 包裹
    或含 description/personality 的纯酒馆结构，不带这些字段。
    """
    if not isinstance(data, dict):
        return False
    if "data" in data and isinstance(data["data"], dict):
        return False  # chara_card_v2 用 data 包裹，是酒馆格式
    if int(data.get("schema_version") or 0) != 2:
        return False
    return any(key in data for key in ("attributes", "skills", "rule_id", "mechanics", "equipment", "inventory"))


_MAX_CARD_ZIP_ENTRIES = 200
_MAX_CARD_ZIP_UNPACKED_BYTES = 20 * 1024 * 1024
_MAX_CARD_PORTRAIT_BYTES = 3 * 1024 * 1024


def _attach_portable_portrait(dependencies: CharacterCardDependencies, card: dict[str, Any]) -> None:
    if dependencies.resolve_avatar_file is None:
        return
    portrait = card.get("portrait")
    if not isinstance(portrait, dict) or portrait.get("kind") != "upload":
        return
    asset_id = str(portrait.get("asset_id") or "")
    if len(asset_id) != 64:
        return
    path = dependencies.resolve_avatar_file(asset_id)
    if path is None or not path.is_file():
        return
    raw = path.read_bytes()
    if 0 < len(raw) <= _MAX_CARD_PORTRAIT_BYTES:
        card["portrait_bundle"] = {
            "format": "webp",
            "data": base64.b64encode(raw).decode("ascii"),
        }


def _restore_portable_portrait(dependencies: CharacterCardDependencies, card: dict[str, Any]) -> None:
    bundle = card.pop("portrait_bundle", None)
    if not isinstance(bundle, dict) or dependencies.save_avatar_upload is None:
        return
    b64 = bundle.get("data")
    if not isinstance(b64, str) or not b64.strip():
        return
    imported = dependencies.save_avatar_upload(b64.strip(), "portrait.webp")
    portrait = imported.get("portrait") if isinstance(imported, dict) else None
    if imported.get("ok") and isinstance(portrait, dict):
        card["portrait"] = portrait


def _import_diceframe_card_dict(
    dependencies: CharacterCardDependencies,
    raw_card: dict[str, Any],
    *,
    safe_name: str,
    target: str,
) -> dict[str, Any]:
    if target == "npc":
        return error_payload("webui.services.character_cards.diceframe_card_not_npc")
    card = dict(raw_card)
    _restore_portable_portrait(dependencies, card)
    card.setdefault("character_name", card.get("character_name") or card.get("name") or "Unnamed")
    saved = save_character_card(dependencies, card)
    if not saved.get("ok"):
        return saved
    return {
        "ok": True,
        "card": saved["card"],
        "imported_as": "character_card",
        "format": "diceframe",
        "content_draft": character_content_draft(saved["card"], source_id=safe_name).to_portable_dict(),
    }


def _import_diceframe_cards_zip(
    dependencies: CharacterCardDependencies,
    raw_bytes: bytes,
    *,
    target: str,
) -> dict[str, Any]:
    if target == "npc":
        return error_payload("webui.services.character_cards.diceframe_card_not_npc")
    imported_cards: list[dict[str, Any]] = []
    errors: list[str] = []
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            infos = [
                info for info in zf.infolist()
                if not info.is_dir() and info.filename.lower().endswith(".json")
            ]
            if not infos or len(infos) > _MAX_CARD_ZIP_ENTRIES:
                return {"ok": False, "error": "Invalid character archive", "error_code": "character_zip_invalid"}
            unpacked = 0
            for info in infos:
                if info.flag_bits & 0x1:
                    return {"ok": False, "error": "Encrypted archive unsupported", "error_code": "character_zip_invalid"}
                if ".." in info.filename or "\\" in info.filename or info.filename.startswith("/"):
                    return {"ok": False, "error": "Unsafe archive entry", "error_code": "character_zip_invalid"}
                unpacked += info.file_size
                if unpacked > _MAX_CARD_ZIP_UNPACKED_BYTES:
                    return {"ok": False, "error": "Character archive too large", "error_code": "character_zip_invalid"}
            for info in infos:
                try:
                    parsed = json.loads(zf.read(info.filename).decode("utf-8-sig"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    errors.append(info.filename)
                    continue
                if not _is_diceframe_card(parsed):
                    errors.append(info.filename)
                    continue
                res = _import_diceframe_card_dict(
                    dependencies, parsed, safe_name=Path(info.filename).name, target=target,
                )
                if res.get("ok") and isinstance(res.get("card"), dict):
                    imported_cards.append(res["card"])
                else:
                    errors.append(info.filename)
    except zipfile.BadZipFile:
        return {"ok": False, "error": "Invalid zip archive", "error_code": "character_zip_invalid"}
    if not imported_cards:
        return {"ok": False, "error": "No valid DiceFrame character cards in archive", "error_code": "character_zip_empty"}
    return {
        "ok": True,
        "imported": len(imported_cards),
        "cards": imported_cards,
        "card": imported_cards[0],
        "imported_as": "character_card",
        "format": "diceframe_zip",
        **({"skipped": errors} if errors else {}),
    }


async def import_character_card(
    dependencies: CharacterCardDependencies,
    file_data: str = "",
    file_name: str = "card.json",
    target: str = "character_card",
    world_id: str = "",
    *,
    include_character_book: bool = True,
    character_uid: str = "",
) -> dict[str, Any]:
    if not file_data:
        return error_payload("webui.services.character_cards.file_data_missing")
    raw_bytes = base64.b64decode(file_data)
    safe_name = Path(file_name).name or "card.json"

    # DiceFrame 批量导出的 ZIP 角色卡包
    if raw_bytes[:4] == b"PK\x03\x04" or safe_name.lower().endswith(".zip"):
        if zipfile.is_zipfile(io.BytesIO(raw_bytes)):
            return _import_diceframe_cards_zip(dependencies, raw_bytes, target=target)

    # DiceFrame 自家卡格式：原样存入卡库（无损），不转酒馆字段
    try:
        as_json = json.loads(raw_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        as_json = None
    if as_json is not None and _is_diceframe_card(as_json):
        return _import_diceframe_card_dict(dependencies, as_json, safe_name=safe_name, target=target)

    tmp_path = Path(tempfile.gettempdir()) / f"trpg_card_import_{int(time.time_ns())}_{safe_name}"
    tmp_path.write_bytes(raw_bytes)
    document: dict[str, Any] | None = None
    try:
        document = parse_character_card_document(tmp_path)
        tavern = parse_tavern_card(str(tmp_path))
    finally:
        try:
            tmp_path.unlink()
        except OSError:
            pass
    if "error" in tavern:
        return {
            "ok": False,
            "error": tavern["error"],
            "error_code": "tavern_card_invalid",
        }
    if target == "npc":
        return _import_tavern_as_npc(dependencies, tavern, world_id, document=document)
    card = _tavern_to_character_card(tavern, safe_name)
    stamp_card_activity(card)
    with library_lock(dependencies):
        cards = _read_cards(dependencies)
        cards.append(card)
        _write_cards(dependencies, cards)
    result: dict[str, Any] = {"ok": True, "card": card, "imported_as": "character_card", "format": "tavern",
                              "content_draft": character_content_draft(card, source_id=safe_name).to_portable_dict()}
    # A Character Card's embedded character_book is real lore, not a footnote:
    # when the user keeps it checked it must reach the canonical store through
    # the same adapter/preview/commit path as every other import. Unchecked means
    # card only — a genuine choice, not a disabled button.
    if include_character_book:
        embedded = _embedded_character_book(document, tavern)
        if embedded is not None:
            lore = commit_character_book(
                dependencies.lorebook, name=str(card.get("character_name") or ""),
                book=embedded, book_id=f"character_card:{card['id']}",
                entry_id_prefix=f"{card['id']}_book", world_id=world_id,
                character_uid=character_uid,
            )
            result["lorebook"] = lore
            result["lorebook_book_id"] = lore["book_id"]
            result["lorebook_entries"] = lore["entries"]
            if dependencies.rebuild_lorebook_index is not None and world_id:
                dependencies.rebuild_lorebook_index(world_id)
    if _tavern_has_nsfw(tavern):
        result["nsfw_warning"] = True
    return result


def _embedded_character_book(
    document: dict[str, Any] | None, tavern: dict,
) -> dict[str, Any] | None:
    """The card's embedded ``character_book`` in its rawest available form."""

    raw_data = (document or {}).get("data") if isinstance(document, dict) else None
    book = raw_data.get("character_book") if isinstance(raw_data, dict) else None
    if isinstance(book, dict):
        return book
    entries = tavern.get("character_book") or []
    if not entries:
        return None
    return {"name": f"{str(tavern.get('name') or '').strip()} Lorebook", "entries": entries}


def export_character_cards(
    dependencies: CharacterCardDependencies,
    card_ids: list[str],
) -> dict[str, Any]:
    """批量导出 DiceFrame 角色卡：单张返回 JSON 文本，多张打包 zip。

    导出的是 DiceFrame 自家格式（含 attributes/skills/rule_id 等），
    与原样导入接口无损往返；不转酒馆格式。
    """
    card_ids = [str(c).strip() for c in card_ids if str(c).strip()] if isinstance(card_ids, list) else []
    if not card_ids:
        return error_payload("webui.services.character_cards.select_cards_to_export")
    cards = _read_cards(dependencies)
    selected = [c for c in cards if str(c.get("id") or "") in set(card_ids)]
    if not selected:
        return error_payload("webui.services.character_cards.selected_cards_missing")

    # 仅去掉运行期插件来源标记；source（人类可读来源）和 raw_sillytavern（酒馆原始数据）
    # 是业务字段，保留以保证导出→导入无损往返（否则酒馆卡丢 raw_sillytavern 后无法还原）。
    # 导入 provenance 是本服务器的同步记账，不属于可移植卡体。
    skip = {
        "source_plugin", "plugin_content_id",
        "ruleset_revision", "ruleset_operation_log", CARD_PROVENANCE_KEY,
    }
    payloads: list[tuple[str, str]] = []
    used_names: dict[str, int] = {}
    for card in selected:
        clean = {k: v for k, v in card.items() if k not in skip}
        _attach_portable_portrait(dependencies, clean)
        name = str(clean.get("character_name") or clean.get("name") or "角色卡")
        safe = "".join(ch for ch in name if ch.isalnum() or ch in "-_ ").strip() or "character"
        # 批量导出时同名卡用 card_id 短缀区分，避免 zip 内同名条目互相覆盖
        cid = str(card.get("id") or "")
        if cid:
            safe = f"{safe}_{cid[:8]}"
        filename = f"{safe}.json"
        if filename in used_names:
            used_names[filename] += 1
            filename = f"{safe}_{used_names[filename]}.json"
        else:
            used_names[filename] = 0
        payloads.append((filename, json.dumps(clean, ensure_ascii=False, indent=2)))

    if len(payloads) == 1:
        filename, content = payloads[0]
        return {"ok": True, "filename": filename, "content_type": "application/json", "payload": content.encode("utf-8")}

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in payloads:
            zf.writestr(name, content)
    return {"ok": True, "filename": "characters_export.zip", "content_type": "application/zip", "payload": buffer.getvalue()}


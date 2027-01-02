"""Game creation, reset, restart, and deletion transactions."""

from __future__ import annotations

from src.engine.modules import game_config

import json
import logging
from pathlib import Path
import re
import secrets
import shutil
import time
from typing import Any, Callable

from src.commands.affection_effects import settle_affection
from src.commands.game_lifecycle import RunInitializationError
from src.engine.game_instance import GameState
from src.engine.modules import adventure_runtime_state, content_binding, progression_state, room_access
from src.engine.world.read import world_entities
from src.content_modules.refs import ContentRef, ContentRefError, parse_content_ref
from src.engine.language import DEFAULT_LANGUAGE, normalize_language
from src.gameplays.builtin import DEFAULT_GAMEPLAYS
from src.gameplays.contracts import GameplayCreateRequest
from src.engine.narrative_perspective import validate_narrative_perspective
from src.engine.story import validate_story_mode
from src.engine import module_hooks
from src.engine import game_preferences
from src.game_preferences import UNSET, validate_preferences
from src.content.gm_style import normalize_gm_style_override
from src.lorebook.module_books import primary_module_book_ref
from src.rulesets.contracts import LiveAdvancementPolicyRuntime

from src.webui.services._common import (
    _GAME_KEY_SEP,
    _is_safe_world_id,
    professional_character_validation_error,
    resolve_default_scene_image,
)
from src.webui.services import game_creation_phases, game_seed_lifecycle, ruleset_characters
from src.webui.game_lifecycle_context import (
    CreationPhase,
    CreationTransaction,
    GameLifecycleDependencies,
    _start_created_game,
    resume_created_ai_table,
)
from src.localization.messages import t
from src.webui.errors import error_payload

logger = logging.getLogger("trpg")

_NS = "webui.services.game_lifecycle"
_MAX_INITIAL_CAST = 64
_MAX_CAST_NAME_CHARS = 80
_MAX_CAST_TEXT_CHARS = 4000
_MAX_CAST_CARD_ID_CHARS = 200
_MAX_CAST_EXPRESSIONS = 16
_EXPRESSION_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,31}$")


def _validate_cast_portrait_ref(
    value: Any,
    portrait_lookup: Callable[[str], Path | None] | None,
) -> dict[str, str] | None:
    from src.webui.services.standing_portraits import validate_standing_portrait_ref

    if value is None or value == {}:
        return None
    if portrait_lookup is None:
        raise ValueError(t("webui.services.characters.standing_portrait_service_unconfigured"))
    return validate_standing_portrait_ref(value, portrait_lookup)


def _validate_initial_cast(
    initial_cast: Any,
    portrait_lookup: Callable[[str], Path | None] | None,
) -> list[dict[str, Any]]:
    """Validate optional cast members materialized as NPCs before round 0."""
    if initial_cast is None:
        return []
    if not isinstance(initial_cast, list):
        raise ValueError("initial_cast must be a list")
    if len(initial_cast) > _MAX_INITIAL_CAST:
        raise ValueError(f"initial_cast exceeds {_MAX_INITIAL_CAST} entries")

    from src.webui.services.characters import _validated_voice_profile

    normalized: list[dict[str, Any]] = []
    for raw in initial_cast:
        if not isinstance(raw, dict):
            raise ValueError("initial_cast entry must be an object")
        name = str(raw.get("name") or "").strip()
        if not name or len(name) > _MAX_CAST_NAME_CHARS:
            raise ValueError("initial_cast entry requires a valid name")
        npc_key = str(raw.get("npc_key") or "").strip()
        if len(npc_key) > _MAX_CAST_NAME_CHARS:
            raise ValueError("initial_cast npc_key is too long")
        persona = raw.get("persona")
        if persona is not None and not isinstance(persona, str):
            raise ValueError("initial_cast persona must be a string")
        description = raw.get("description")
        if description is not None and not isinstance(description, str):
            raise ValueError("initial_cast description must be a string")
        card_id = raw.get("card_id")
        if card_id is not None and (not isinstance(card_id, str) or len(card_id) > _MAX_CAST_CARD_ID_CHARS):
            raise ValueError("initial_cast card_id is invalid")
        portrait = raw.get("portrait")
        if portrait is not None and not isinstance(portrait, dict):
            raise ValueError("initial_cast portrait must be an object")
        standing_portrait = _validate_cast_portrait_ref(
            raw.get("standing_portrait"), portrait_lookup,
        )
        raw_expressions = raw.get("standing_portrait_expressions")
        expressions: dict[str, dict[str, str]] | None = None
        if raw_expressions is not None and raw_expressions != {}:
            if not isinstance(raw_expressions, dict):
                raise ValueError("initial_cast standing_portrait_expressions must be an object")
            if len(raw_expressions) > _MAX_CAST_EXPRESSIONS:
                raise ValueError(
                    f"initial_cast standing_portrait_expressions exceeds {_MAX_CAST_EXPRESSIONS} entries"
                )
            expressions = {}
            for label, ref in raw_expressions.items():
                key = str(label or "")
                if not _EXPRESSION_KEY_RE.fullmatch(key):
                    raise ValueError(f"invalid standing portrait expression label: {label!r}")
                checked = _validate_cast_portrait_ref(ref, portrait_lookup)
                if checked is None:
                    raise ValueError(f"missing standing portrait for expression: {label!r}")
                expressions[key] = checked
        voice_profile = _validated_voice_profile(raw.get("voice_profile")) if "voice_profile" in raw else None
        raw_affection = raw.get("initial_affection")
        initial_affection = 0
        if raw_affection is not None:
            if type(raw_affection) is not int or not -100 <= raw_affection <= 100:
                raise ValueError("initial_cast initial_affection must be an integer between -100 and 100")
            initial_affection = raw_affection
        normalized.append({
            "name": name,
            "npc_key": npc_key,
            "persona": persona.strip()[:_MAX_CAST_TEXT_CHARS] if isinstance(persona, str) else None,
            "description": description.strip()[:_MAX_CAST_TEXT_CHARS] if isinstance(description, str) else None,
            "card_id": card_id.strip() if isinstance(card_id, str) and card_id.strip() else None,
            "portrait": dict(portrait) if isinstance(portrait, dict) and portrait else None,
            "standing_portrait": standing_portrait,
            "standing_portrait_expressions": expressions,
            "voice_profile": voice_profile,
            "initial_affection": initial_affection,
        })
    return normalized


def _is_public_lorebook_entry(entry: dict[str, Any]) -> bool:
    visible_to = entry.get("visible_to")
    if visible_to is None:
        return True
    if isinstance(visible_to, list):
        return "*" in visible_to
    return False


def _match_starter_npc_entry(
    entity_id: str,
    entity_name: str,
    entries: list[dict[str, Any]],
) -> dict[str, Any] | None:
    for entry in entries:
        entry_id = str(entry.get("id") or "")
        if entry_id in {entity_id, f"npc_{entity_id}", f"npc:{entity_id}"}:
            return entry
    for entry in entries:
        entry_id = str(entry.get("id") or "")
        if entry_id.endswith(f"_{entity_id}") or entry_id.endswith(f":{entity_id}"):
            return entry
    if entity_name:
        for entry in entries:
            if str(entry.get("name") or "").strip() == entity_name:
                return entry
    return None


def _materialize_world_seed_npcs(
    dependencies: GameLifecycleDependencies,
    instance: Any,
    *,
    world_id: str,
    source_world_id: str,
    language: str,
) -> None:
    """Register public world-seed NPC entities into instance.npcs without overwriting existing keys."""
    entities = world_entities(getattr(instance, "world_state", None))
    public_npcs = [
        (entity_id, entity)
        for entity_id, entity in entities.items()
        if isinstance(entity, dict)
        and str(entity.get("kind") or "") == "npc"
        and str(entity.get("visibility") or "public") == "public"
    ]
    if not public_npcs:
        return

    starter_entries: list[dict[str, Any]] = []
    loader = getattr(dependencies, "load_world_template", None)
    if callable(loader):
        template = None
        for candidate in (source_world_id, world_id):
            if not candidate:
                continue
            loaded = loader(candidate, language)
            if isinstance(loaded, dict):
                template = loaded
                break
        raw_lorebook = (template or {}).get("starter_lorebook")
        if isinstance(raw_lorebook, list):
            starter_entries = [
                entry for entry in raw_lorebook
                if isinstance(entry, dict)
                and str(entry.get("type") or "") == "npc"
                and _is_public_lorebook_entry(entry)
            ]

    existing_entity_ids = {
        str(npc.get("world_entity_id") or "")
        for npc in instance.npcs.values()
        if isinstance(npc, dict) and npc.get("world_entity_id")
    }
    for entity_id, entity in public_npcs:
        if entity_id in existing_entity_ids:
            continue
        entity_name = str(entity.get("name") or "").strip()
        matched = _match_starter_npc_entry(entity_id, entity_name, starter_entries)
        name = str((matched or {}).get("name") or entity_name).strip()[:_MAX_CAST_NAME_CHARS]
        if not name or name in instance.npcs:
            continue
        record: dict[str, Any] = {
            "name": name,
            "character_name": name,
            "world_entity_id": entity_id,
        }
        description = str((matched or {}).get("content") or entity.get("description") or "").strip()
        if description:
            record["description"] = description[:_MAX_CAST_TEXT_CHARS]
        portrait = (matched or {}).get("portrait")
        if isinstance(portrait, dict) and portrait:
            record["portrait"] = dict(portrait)
        instance.npcs[name] = record
        existing_entity_ids.add(entity_id)


def _register_initial_cast(
    instance: Any,
    cast_entries: list[dict[str, Any]],
    affection_config: Any,
) -> None:
    """Register validated initial_cast entries into instance.npcs and optional initial affection."""
    for entry in cast_entries:
        name = entry["name"]
        explicit_key = entry["npc_key"]
        target_key = explicit_key or name
        if explicit_key and target_key not in instance.npcs:
            for existing_key, existing_npc in instance.npcs.items():
                if (
                    isinstance(existing_npc, dict)
                    and existing_npc.get("world_entity_id") == explicit_key
                ):
                    target_key = existing_key
                    break
        record = dict(instance.npcs.get(target_key) or {})
        record["name"] = name
        record["character_name"] = name
        if entry["persona"] is not None:
            record["persona"] = entry["persona"]
            record["description"] = entry["persona"]
        elif entry["description"] is not None:
            record["description"] = entry["description"]
        if entry["card_id"] is not None:
            record["card_id"] = entry["card_id"]
        if entry["portrait"] is not None:
            record["portrait"] = dict(entry["portrait"])
        if entry["standing_portrait"] is not None:
            record["standing_portrait"] = dict(entry["standing_portrait"])
        if entry["standing_portrait_expressions"] is not None:
            record["standing_portrait_expressions"] = {
                label: dict(ref)
                for label, ref in entry["standing_portrait_expressions"].items()
            }
        if entry["voice_profile"] is not None:
            record["voice_profile"] = entry["voice_profile"]
        instance.npcs[target_key] = record

        initial_affection = entry["initial_affection"]
        if initial_affection and affection_config is not None:
            remaining = initial_affection
            cap = max(1, int(affection_config.max_delta_per_round))
            while remaining:
                chunk = max(-cap, min(cap, remaining))
                applied = settle_affection(
                    instance,
                    [{"subject": target_key, "delta": chunk, "reason": "initial_cast"}],
                    affection_config,
                )
                if not applied:
                    break
                remaining -= chunk


def _saved_world_id(
    dependencies: GameLifecycleDependencies, game_key: tuple[str, ...]
) -> str:
    save_path = dependencies.registry.save_package_state_path(game_key)
    for path in (save_path, save_path.with_name("state.backup.json")):
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            logger.warning("读取待删除存档的世界 ID 失败: %s", path, exc_info=True)
            continue
        return str(data.get("world_id") or "")
    return ""


def delete_game(
    dependencies: GameLifecycleDependencies, game_key: str
) -> dict[str, Any]:
    """Delete one save and release its game-scoped template when no save uses it."""
    parsed_key = dependencies.parse_game_key(game_key)
    instance = dependencies.registry.get(parsed_key)
    save_dir = dependencies.registry.save_package_state_path(parsed_key).parent
    if not instance and not save_dir.exists():
        return error_payload(f"{_NS}.save_dir_not_found", code="save_dir_not_found")
    world_id = str(getattr(instance, "world_id", "") or "") or _saved_world_id(
        dependencies, parsed_key
    )
    game_scope = _GAME_KEY_SEP.join(str(part) for part in parsed_key)
    lorebook = getattr(dependencies, "lorebook", None)
    if lorebook is None and dependencies.handler is not None:
        lorebook = getattr(dependencies.handler, "lorebook", None)
    # Game bindings are owned by the save lifecycle.  Remove only the exact
    # game scope; world/global bindings remain user content and survive.
    if lorebook is not None and hasattr(lorebook, "list_bindings"):
        for binding in list(lorebook.list_bindings(scope_kind="game", scope_id=game_scope)):
            try:
                lorebook.delete_binding(str(binding.get("id") or ""))
            except Exception:
                logger.warning("删除游戏内容绑定失败: %s", binding.get("id"), exc_info=True)
    try:
        shutil.rmtree(save_dir)
    except Exception:
        logger.exception("删除存档目录失败: %s", save_dir)
        return error_payload(
            "webui.services.game_lifecycle.delete_save_dir_failed",
            code="game_lifecycle_delete_save_dir_failed",
        )
    dependencies.registry.remove(parsed_key)
    removed_templates = (
        dependencies.cleanup_orphan_game_templates(world_id) if world_id else 0
    )
    return {
        "ok": True,
        "world_template_removed": bool(removed_templates),
    }


def _materialize_module_book_binding(
    dependencies: Any,
    ref: ContentRef,
) -> bool:
    """按需物化 module/plugin 来源的声明书（组合根未接线时是 no-op）。"""

    if ref.source_kind not in {"module", "plugin"}:
        return False
    materializer = getattr(dependencies, "materialize_module_book", None)
    if not callable(materializer):
        return False
    try:
        return bool(materializer(ref.source_kind, ref.source_id, ref.id))
    except Exception:
        logger.warning("开局按需物化模块资料册失败: %s", ref.canonical(), exc_info=True)
        return False


def _default_module_book_bindings(
    dependencies: Any,
    world_id: str,
    language: str,
) -> list[dict[str, Any]] | None:
    """Derive the primary module Book a v3 World template declares.

    Normal game creation accepts no private ``book_bindings``: a World template
    shipped by a content module points at its primary Book (world schema v3),
    and the creation transaction materializes and binds that Book through the
    same path as an explicit selection.
    """

    loader = getattr(dependencies, "load_world_template", None)
    if not callable(loader):
        return None
    template = loader(world_id, language)
    ref = primary_module_book_ref(template)
    if ref is None:
        return None
    return [{"ref": ref, "role": "runtime", "order": 110}]


def _bind_module_book_to_world(store: Any, book_id: str, world_id: str) -> str:
    """让开局带进来的模块书出现在这一局的世界的资料册列表里。

    资料册列表按 world / global / 当前对局 三个域过滤，**有 binding 但不属于
    任何一个可见域的书是隐形的**。模块书开局时只挂 game 域，于是玩家从资料册
    页进来（没有"当前对局"）就再也找不到那本书。补一条 world 域 runtime
    binding，让它留在世界里可查；已经有 world/global 归属的不动——那是用户
    自己的选择，不是我们要替他决定的。

    这条 world binding 必须保持 **enabled=False**：world 域的启用 binding 会被
    同一世界的**每一局**解析为活动书，A 局勾选的模块资料册不能悄悄自动进入
    B 局。激活只属于开局时显式勾选创建的那条 game 域 binding；世界管理页的
    可见性（列表、条目数、book_count）都不看 binding 的 enabled，不受影响。
    用户之后在资料册页手动启用这条 binding，才是「并入世界」的明确意愿。
    """

    book_id = str(book_id or "")
    world_id = str(world_id or "")
    if not book_id or not world_id:
        return ""
    lister = getattr(store, "list_bindings", None)
    for binding in (lister() if callable(lister) else []) or []:
        if str(binding.get("book_id") or "") != book_id:
            continue
        if str(binding.get("scope_kind") or "") in {"world", "global"}:
            return ""
    binding_id = f"bind:{book_id}:world:{world_id}"
    store.bind_lorebook({
        "id": binding_id,
        "book_id": book_id,
        "scope_kind": "world",
        "scope_id": world_id,
        "role": "runtime",
        "enabled": False,
        "order": 110,
    })
    return binding_id


async def create_game(
    dependencies: GameLifecycleDependencies,
    world_id: str,
    game_name: str = "",
    group_name: str = "Web端",
    rule_id: str = "",
    solo: bool = False,
    lorebook_world_id: str = "",
    difficulty: str = "standard",
    description: str = "",
    create_lorebook: bool = False,
    blank_lorebook: bool = False,
    source_world_id: str = "",
    players: list[dict] | None = None,
    custom_world: bool = False,
    gm_uid: str = "",
    room_password: str | None = None,
    language: str = DEFAULT_LANGUAGE,
    scene_image: dict[str, Any] | None = None,
    map_background: dict[str, Any] | None = None,
    adventure_id: str = "",
    adventure_source_kind: str = "",
    adventure_source_id: str = "",
    play_mode: str = "",
    player_roll_mode: Any = UNSET,
    narrative_perspective: Any = UNSET,
    story_mode: Any = UNSET,
    gm_style_override: Any = UNSET,
    advancement_mode: Any = UNSET,
    advancement_authority: Any = UNSET,
    unclaimed_control_default: str = "",
    world_ref: dict[str, Any] | None = None,
    book_bindings: list[dict[str, Any]] | None = None,
    initial_cast: list[dict[str, Any]] | None = None,
    standing_portrait_file: Callable[[str], Path | None] | None = None,
) -> dict[str, Any]:
    if not dependencies.handler or not dependencies.registry:
        return {"ok": False, "error": t("webui.services.game_lifecycle.system_not_ready"), "error_code": "game_lifecycle_system_not_ready"}
    defaults = validate_preferences(getattr(dependencies, 'get_game_defaults', lambda: {})())
    narrative_perspective = defaults['narrative_perspective'] if narrative_perspective is UNSET else narrative_perspective
    requested_story_mode = story_mode
    gm_style_override = defaults['gm_style_override'] if gm_style_override is UNSET else gm_style_override
    advancement_mode = defaults['advancement_mode'] if advancement_mode is UNSET else advancement_mode
    advancement_authority = defaults['advancement_authority'] if advancement_authority is UNSET else advancement_authority
    if requested_story_mode is not UNSET:
        try:
            validate_story_mode(requested_story_mode)
        except (TypeError, ValueError):
            return {
                "ok": False,
                "error_code": "INVALID_STORY_MODE",
                "error": t("webui.services.game_lifecycle.story_mode_invalid"),
            }
    if player_roll_mode is UNSET:
        player_roll_mode = "off"
    try:
        validate_preferences({"player_roll_mode": player_roll_mode}, partial=True)
    except ValueError:
        return error_payload(
            f"{_NS}.player_roll_mode_invalid",
            code="player_roll_mode_invalid",
        )
    if config_error := dependencies.llm_configuration_error(language):
        return config_error
    parsed_world_ref: ContentRef | None = None
    if world_ref is not None:
        try:
            parsed_world_ref = parse_content_ref(
                world_ref,
                default_source=f"world:{world_id}",
            )
            if parsed_world_ref.kind != "world":
                raise ContentRefError("world_ref must reference kind=world")
            if str(world_id or "") and str(world_id) != parsed_world_ref.id:
                raise ContentRefError("world_id disagrees with world_ref")
            world_id = parsed_world_ref.id
        except ContentRefError as exc:
            return {"ok": False, "error_code": "INVALID_WORLD_REF", "error": str(exc)}
    if not _is_safe_world_id(world_id):
        return {"ok": False, "error": t("webui.services.game_lifecycle.world_id_invalid"), "error_code": "game_lifecycle_world_id_invalid"}
    if source_world_id and not _is_safe_world_id(source_world_id):
        return error_payload(f"{_NS}.source_world_id_invalid", code="invalid_world_id")
    if book_bindings is None and not blank_lorebook:
        try:
            book_bindings = _default_module_book_bindings(
                dependencies, world_id, language,
            )
        except ValueError as exc:
            return {
                "ok": False,
                "error_code": "world_primary_book_invalid",
                "error": str(exc),
            }
    normalized_book_bindings: list[dict[str, Any]] = []
    if book_bindings is not None:
        if not isinstance(book_bindings, list):
            return error_payload(f"{_NS}.book_bindings_not_list", code="INVALID_BOOK_BINDINGS")
        try:
            for raw_binding in book_bindings:
                if not isinstance(raw_binding, dict):
                    raise ContentRefError("book binding must be an object")
                raw_ref = raw_binding.get("ref", raw_binding)
                ref = parse_content_ref(raw_ref, default_source=f"world:{world_id}")
                if ref.kind != "lorebook":
                    raise ContentRefError("book binding must reference kind=lorebook")
                normalized_book_bindings.append({
                    "ref": ref,
                    "role": str(raw_binding.get("role") or "runtime"),
                    "order": int(raw_binding.get("order", 110)),
                })
        except (ContentRefError, TypeError, ValueError) as exc:
            return {"ok": False, "error_code": "INVALID_BOOK_BINDINGS", "error": str(exc)}
        # Validate before materializing worlds or creating registry state.
        # Explicit refs address a Book, never the world's primary-book alias.
        store = dependencies.lorebook
        for binding in normalized_book_bindings:
            book_id = binding["ref"].id
            if store is None or not hasattr(store, "get_lorebook") or not store.get_lorebook(book_id):
                # catalog 交付模块的资料册不在书库里（绝不启用即灌注）；
                # 玩家开局显式勾选时按声明**按需**物化（issue #700）。
                # world 域归属在世界书落地之后补（见下方 _bind_module_book_to_world）。
                if not _materialize_module_book_binding(dependencies, binding["ref"]):
                    return {"ok": False, "error_code": "BOOK_NOT_FOUND", "error": book_id}
                if not store.get_lorebook(book_id):
                    return {"ok": False, "error_code": "BOOK_NOT_FOUND", "error": book_id}
        if normalized_book_bindings and not lorebook_world_id:
            first_ref = normalized_book_bindings[0]["ref"]
            if first_ref.source_kind == "world":
                lorebook_world_id = first_ref.source_id
    if not players:
        return {"ok": False, "error": t("webui.services.game_lifecycle.party_character_required"), "error_code": "game_lifecycle_party_character_required"}
    raw_players = list(players or [])
    try:
        normalized_narrative_perspective = validate_narrative_perspective(
            narrative_perspective
        )
        normalized_gm_style = normalize_gm_style_override(gm_style_override)
    except ValueError:
        return {"ok": False, "error": t("webui.services.game_lifecycle.narration_settings_invalid"), "error_code": "game_lifecycle_narration_settings_invalid"}
    normalized_play_mode = str(play_mode or "").strip().casefold()
    if not normalized_play_mode:
        normalized_play_mode = "adventure" if str(adventure_id or "").strip() else "free"
    gameplay = DEFAULT_GAMEPLAYS.get(normalized_play_mode)
    if gameplay is None:
        return {"ok": False, "error": t("webui.services.game_lifecycle.play_mode_invalid"), "error_code": "game_lifecycle_play_mode_invalid"}
    gameplay_rejection = gameplay.validate_create(GameplayCreateRequest(
        solo=bool(solo),
        rule_id=str(rule_id or "").strip(),
        adventure_id=str(adventure_id or "").strip(),
    ))
    if gameplay_rejection is not None:
        return gameplay_rejection.as_response()
    if requested_story_mode is UNSET:
        effective_story_mode = (
            gameplay.default_story_mode
            if gameplay.default_story_mode != "prose"
            else defaults["story_mode"]
        )
    else:
        effective_story_mode = requested_story_mode
    try:
        normalized_story_mode = validate_story_mode(effective_story_mode)
    except (TypeError, ValueError):
        return {
            "ok": False,
            "error_code": "INVALID_STORY_MODE",
            "error": t("webui.services.game_lifecycle.story_mode_invalid"),
        }
    portrait_lookup = standing_portrait_file or getattr(dependencies, "standing_portrait_file", None)
    try:
        normalized_initial_cast = _validate_initial_cast(initial_cast, portrait_lookup)
    except ValueError as exc:
        return {
            "ok": False,
            "error_code": "INVALID_INITIAL_CAST",
            "error": str(exc),
        }

    unique_id = f"{world_id}_{time.time_ns()}"
    game_key = ("web", unique_id, "web_bot")
    try:
        default_scene_images = (
            dependencies.list_default_scene_images(
                source_world_id or world_id,
                rule_id,
            )
            if dependencies.list_default_scene_images is not None
            else []
        )
        default_scene_image = resolve_default_scene_image(
            dependencies.resolve_default_scene_image,
            source_world_id or world_id,
            rule_id,
            _GAME_KEY_SEP.join(game_key),
        )
        selected_scene_image = dependencies.materialize_scene_image(
            scene_image if scene_image else default_scene_image
        )
        selected_map_background = dependencies.validate_map_background(map_background)
    except ValueError as exc:
        return {"ok": False, "error": str(exc), "error_code": "game_lifecycle_failed"}

    instance = dependencies.registry.get(game_key)
    if instance and instance.state not in (GameState.CREATED, GameState.ENDED):
        return {"ok": False, "error": t("webui.services.game_lifecycle.world_has_active_game"), "error_code": "game_lifecycle_world_has_active_game"}
    transaction = CreationTransaction(dependencies, game_key, world_id)
    resolved_world_name = game_name or world_id
    resolved_language = normalize_language(language)

    # Reject an invalid password before creating a registry entry or a
    # game-scoped world template, so validation cannot leave a phantom game.
    generated_password: str | None = None
    if room_password is None:
        if not solo:
            generated_password = secrets.token_urlsafe(6)
            room_password = generated_password
    elif room_password == "":
        room_password = ""
    else:
        room_password = str(room_password)
        try:
            room_access.validate_new_room_password(room_password)
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "error_code": "game_lifecycle_failed"}

    # Professional sheets are validated as a complete batch before any game,
    # player, card, or save mutation. create_player repeats normalization at the
    # final storage boundary so callers cannot bypass this preflight.
    try:
        selected_rule = dependencies.load_rule_by_id(rule_id, resolved_language)
        runtime = (
            dependencies.rulesets.resolve(selected_rule.template)
            if selected_rule is not None
            else None
        )
        adventure_binding = dependencies.resolve_adventure_binding(
            adventure_id,
            runtime,
            world_id,
            resolved_language,
            str(adventure_source_kind or ""),
            str(adventure_source_id or ""),
            str(rule_id or ""),
        )
        if runtime and runtime.capabilities.character_builder == "professional":
            players = [
                ruleset_characters.carry_seat_creation_fields(
                    character,
                    ruleset_characters.carry_narrative_fields(
                        character,
                        runtime.normalize_character_submission(
                            selected_rule,
                            character,
                            resolved_language,
                        ),
                    ),
                )
                for character in players
            ]
    except ValueError as exc:
        error_code, error = professional_character_validation_error(exc)
        if error_code == "PROFESSIONAL_CHARACTER_BLUEPRINT_REQUIRED":
            return {
                "ok": False,
                "error_code": error_code,
                "error": error,
            }
        if str(adventure_id or "").strip():
            return {
                "ok": False,
                "error_code": "INCOMPATIBLE_ADVENTURE",
                "error": str(exc),
            }
        return {
            "ok": False,
            "error_code": error_code,
            "error": error,
        }

    game_creation_phases.materialize_world(
        dependencies,
        transaction,
        custom_world=custom_world,
        create_lorebook=create_lorebook,
        blank_lorebook=blank_lorebook,
        source_world_id=source_world_id,
        world_id=world_id,
        world_name=resolved_world_name,
        description=description,
        language=resolved_language,
        rule_id=rule_id,
        difficulty=difficulty,
        scene_image=scene_image,
        default_scene_image=default_scene_image,
        default_scene_images=default_scene_images,
    )
    transaction.advance(CreationPhase.WORLD_MATERIALIZED)

    try:
        instance = await dependencies.handler.create_game(
            game_key,
            world_id=world_id,
            world_name=resolved_world_name,
            group_name=group_name,
            rule_id=rule_id,
            language=resolved_language,
        )
    except Exception:
        transaction.rollback()
        logger.exception("创建游戏实例失败: %s", game_key)
        return {
            "ok": False,
            "error_code": "GAME_CREATE_FAILED",
            "error": t("webui.services.game_lifecycle.create_game_failed"),
        }
    transaction.advance(CreationPhase.INSTANCE_REGISTERED)
    binding_error = game_creation_phases.bind_ruleset_runtime(
        transaction, instance, runtime, selected_rule, resolved_language,
    )
    if binding_error is not None:
        return binding_error
    instance.set_difficulty(difficulty)
    if not instance.bind_adventure(adventure_binding):
        transaction.rollback()
        return {
            "ok": False,
            "error_code": "INVALID_ADVENTURE_BINDING",
            "error": t("webui.services.game_lifecycle.adventure_binding_invalid"),
        }
    content_error = game_creation_phases.bind_content_refs(
        transaction,
        instance,
        parsed_world_ref.to_portable_dict() if parsed_world_ref is not None else {
            "source_kind": "world",
            "source_id": world_id,
            "kind": "world",
            "id": world_id,
            "digest": "",
        },
    )
    if content_error is not None:
        return content_error
    # Story mode is a module-owned preference and must be established before
    # opening generation so the generation path sees the selected mode.
    module_hooks.record(instance, module_hooks.STORY_MODE, normalized_story_mode)
    adventure_runtime_state.replace_play_mode(instance, normalized_play_mode)
    # The gameplay package owns the progression contract; the lifecycle only
    # installs the declared capability and never branches on a concrete mode.
    progression_state.set_mode(instance, gameplay.progression_mode)
    # Apply creation-requested advancement defaults before module initialization so a
    # module-owned run_initialized hook can establish its own policy afterwards.
    if isinstance(runtime, LiveAdvancementPolicyRuntime):
        try:
            runtime.configure_live_advancement(
                instance,
                advancement_mode,
                advancement_authority,
            )
        except ValueError as exc:
            transaction.rollback()
            return {
                "ok": False,
                "error_code": "INVALID_ADVANCEMENT_POLICY",
                "error": str(exc),
            }
    # FIX-04 §6.5/§6.6：v2 冒险在同一创建事务里初始化进度并原子物化世界种子；
    # 失败即整体回滚（不留下 partial save / partial world）。
    if callable(getattr(dependencies, "initialize_adventure_run", None)):
        try:
            dependencies.initialize_adventure_run(instance)
        except Exception as exc:
            transaction.rollback()
            logger.exception("初始化冒险运行时失败，已回滚: %s", game_key)
            return {
                "ok": False,
                "error_code": "ADVENTURE_RUNTIME_INIT_FAILED",
                "error": t("webui.services.game_lifecycle.adventure_init_failed", exc=exc),
            }
    _materialize_world_seed_npcs(
        dependencies,
        instance,
        world_id=world_id,
        source_world_id=source_world_id,
        language=resolved_language,
    )
    if normalized_initial_cast:
        _register_initial_cast(
            instance,
            normalized_initial_cast,
            getattr(selected_rule, "affection", None),
        )
    transaction.advance(CreationPhase.INSTANCE_CONFIGURED)
    instance.set_scene_image(selected_scene_image)
    instance.set_map_background(selected_map_background)
    # 房间密码三态：字段缺失(None) 且 多人局 → 生成随机密码回显（安全默认，
    # 防止 GM 以为设了密码实际开放）；显式空串 "" → 明确开放；非空 → 加密并校验长度。
    instance.configure_session(
        solo_mode=solo,
        entry_point="web",
        room_password=room_password or "",
        narrative_perspective=normalized_narrative_perspective,
    )
    instance.set_gm_style_override(normalized_gm_style)
    game_preferences.apply(instance, {key: defaults[key] for key in ('push_enabled', 'quick_actions_enabled', 'dice_reveal_mode', 'luck_timeout_seconds')})
    game_preferences.apply(instance, {'player_roll_mode': player_roll_mode if solo else 'off'})

    try:
        lorebook_binding_id = game_creation_phases.copy_lorebook_entries(
            dependencies,
            source_world_id=lorebook_world_id if book_bindings is None else "",
            world_id=world_id,
            world_name=resolved_world_name,
            language=resolved_language,
            game_key=game_key,
            canonical=book_bindings is not None,
        )
        if lorebook_binding_id:
            transaction.track_binding(lorebook_binding_id)
            source_book_id = (
                dependencies.lorebook.primary_world_book_id(lorebook_world_id)
                if dependencies.lorebook is not None
                and hasattr(dependencies.lorebook, "primary_world_book_id")
                else f"world:{lorebook_world_id}"
            )
            content_binding.add_book_ref(instance, {
                "source_kind": "world",
                "source_id": lorebook_world_id,
                "kind": "lorebook",
                "id": source_book_id,
                "digest": "",
            })
        if book_bindings is not None:
            content_binding.select_books_explicitly(instance)
        if normalized_book_bindings:
            store = dependencies.lorebook
            if store is None or not hasattr(store, "bind_lorebook"):
                transaction.rollback()
                return error_payload(f"{_NS}.lorebook_store_unavailable", code="BOOK_BINDING_UNAVAILABLE")
            game_scope = _GAME_KEY_SEP.join(str(part) for part in game_key)
            for item in normalized_book_bindings:
                ref = item["ref"]
                book_id = (
                    store.primary_world_book_id(ref.source_id)
                    if ref.source_kind == "world" and hasattr(store, "primary_world_book_id")
                    else ref.id
                )
                if not store.get_lorebook(book_id):
                    transaction.rollback()
                    return {"ok": False, "error_code": "BOOK_NOT_FOUND", "error": book_id}
                binding_id = f"binding:game:{game_scope}:lorebook:{book_id}"
                store.bind_lorebook({
                    "id": binding_id,
                    "book_id": book_id,
                    "scope_kind": "game",
                    "scope_id": game_scope,
                    "role": item["role"],
                    "order": item["order"],
                })
                transaction.track_binding(binding_id)
                if ref.source_kind in {"module", "plugin"}:
                    # 世界书此时已落地：把包里的书挂到这个世界，资料册页才查得到。
                    world_binding_id = _bind_module_book_to_world(store, book_id, world_id)
                    if world_binding_id:
                        transaction.track_binding(world_binding_id)
                content_binding.add_book_ref(instance, {
                    "source_kind": ref.source_kind,
                    "source_id": ref.source_id,
                    "kind": "lorebook",
                    "id": book_id,
                    "digest": ref.digest,
                })
    except Exception:
        # Book bindings live outside the save directory; any failure here must
        # still compensate them (tracked bindings) and the registered instance.
        transaction.rollback()
        logger.exception("创建游戏内容绑定失败，已回滚: %s", game_key)
        return {
            "ok": False,
            "error_code": "BOOK_BINDING_FAILED",
            "error": t("webui.services.game_lifecycle.lorebook_binding_failed"),
        }
    created_players, player_error = await game_creation_phases.create_players(
        dependencies,
        transaction,
        list(players or []),
        gm_uid,
        exception_error="创建角色失败，未留下半成品存档，请重试。",
        log_context="创建游戏角色失败，已回滚",
        unclaimed_control_default=unclaimed_control_default,
    )
    if player_error is not None:
        return player_error
    transaction.advance(CreationPhase.PLAYERS_CREATED)
    seat_applier = dependencies.apply_created_ai_seats
    seat_error = (
        seat_applier(instance, raw_players, created_players, dependencies.ai_seat_runtime)
        if seat_applier is not None else None
    )
    if seat_error is not None:
        transaction.rollback()
        return seat_error

    try:
        narration = await _start_created_game(dependencies, instance, runtime)
    except Exception:
        transaction.rollback()
        logger.exception("生成游戏开场失败，已回滚: %s", game_key)
        return {
            "ok": False,
            "error_code": "GAME_CREATE_FAILED",
            "error": t("webui.services.game_lifecycle.opening_generation_failed"),
        }
    transaction.advance(CreationPhase.OPENING_STARTED)
    world_name = instance.world_name

    # GM 严格绑定成功创建的第一个角色；没有角色就没有 GM。
    instance.configure_session(
        gm_uid=created_players[0]["user_id"] if created_players else ""
    )
    try:
        await transaction.commit(instance)
    except Exception:
        transaction.rollback()
        logger.exception("保存新游戏失败，已回滚: %s", game_key)
        return {
            "ok": False,
            "error_code": "GAME_CREATE_FAILED",
            "error": t("webui.services.game_lifecycle.save_new_game_failed"),
        }

    # 提交之后才唤醒纯 AI 对局；自动推进失败不会破坏已经成功保存的创建结果。
    await resume_created_ai_table(dependencies, instance)

    return {
        "ok": True,
        "game_key": _GAME_KEY_SEP.join(game_key),
        "world_id": instance.world_id,
        "world_name": world_name,
        "generated_password": generated_password,
        "language": normalize_language(instance.language),
        "narration": narration,
        "players": created_players,
        "round_number": progression_state.round_value(instance),
        "state": instance.state.value,
        "seed_code": game_config.seed_code(instance),
        "story_mode": module_hooks.ask(module_hooks.STATE_READ, instance, module_hooks.STORY_MODE, default="prose"),
        "adventure_binding": dict(instance.adventure_binding),
    }


def _run_init_failure(exc: RunInitializationError) -> dict[str, Any]:
    adventure = exc.code == "ADVENTURE_RUNTIME_INIT_FAILED"
    return {
        "ok": False,
        "error_code": exc.code,
        "error": t(
            "webui.services.game_lifecycle.adventure_init_failed_run_kept" if adventure
            else "webui.services.game_lifecycle.runtime_init_failed_run_kept",
            exc=exc,
        ),
    }


async def reset_game(
    dependencies: GameLifecycleDependencies, game_key: str
) -> dict[str, Any]:
    inst = dependencies.registry.get(dependencies.parse_game_key(game_key))
    if not inst:
        return error_payload(f"{_NS}.game_not_found", code="game_not_found")
    if not dependencies.handler:
        return {"ok": False, "error": t("webui.services.game_lifecycle.system_not_ready"), "error_code": "game_lifecycle_system_not_ready"}
    try:
        inst = await dependencies.handler.reset_game(inst)
    except RunInitializationError as exc:
        # Raised before the registry swap: the previous run stays current.
        logger.warning("新 run 初始化失败，已保留原对局: %s", exc, exc_info=True)
        return _run_init_failure(exc)
    return {
        "ok": True,
        "narration": dependencies.clean_public_narration(
            inst.log[-1].get("gm_response", "") if inst.log else ""
        ),
        "seed_code": game_config.seed_code(inst),
    }


async def restart_game(
    dependencies: GameLifecycleDependencies, game_key: str
) -> dict[str, Any]:
    """重开世界：保留角色卡，重置剧情/场景。"""
    inst = dependencies.registry.get(dependencies.parse_game_key(game_key))
    if not inst:
        return error_payload(f"{_NS}.game_not_found", code="game_not_found")
    if not dependencies.handler:
        return {"ok": False, "error": t("webui.services.game_lifecycle.system_not_ready"), "error_code": "game_lifecycle_system_not_ready"}
    if not inst.players:
        return {
            "ok": False,
            "error": t("webui.services.game_lifecycle.restart_without_characters"), "error_code": "game_lifecycle_restart_without_characters",
        }
    try:
        inst = await dependencies.handler.restart_game(inst)
    except RunInitializationError as exc:
        # Raised before the registry swap: the previous run stays current.
        logger.warning("新 run 初始化失败，已保留原对局: %s", exc, exc_info=True)
        return _run_init_failure(exc)
    return {
        "ok": True,
        "narration": dependencies.clean_public_narration(
            inst.log[-1].get("gm_response", "") if inst.log else ""
        ),
        "seed_code": game_config.seed_code(inst),
    }


class GameLifecycleService:
    """Lifecycle transaction facade bound to one explicit dependency set."""

    def __init__(self, dependencies: GameLifecycleDependencies) -> None:
        self._dependencies = dependencies

    def delete_game(self, game_key: str) -> dict[str, Any]:
        return delete_game(self._dependencies, game_key)

    async def create_game(self, **request: Any) -> dict[str, Any]:
        return await create_game(self._dependencies, **request)

    async def reset_game(self, game_key: str) -> dict[str, Any]:
        return await reset_game(self._dependencies, game_key)

    async def restart_game(self, game_key: str) -> dict[str, Any]:
        return await restart_game(self._dependencies, game_key)

    async def create_from_seed(self, **request: Any) -> dict[str, Any]:
        return await game_seed_lifecycle.create_from_seed(self._dependencies, **request)

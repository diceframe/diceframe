"""Three-layer deduplicated caching and auto-generation service for stage assets.

Coordinates:
1. Persistent scene-background caching keyed by normalized scene name so A->B->A
   transitions reuse existing generated artwork without duplicate generation.
2. Explicit 3-tier NPC portrait policy (``manual``, ``auto_main``, ``auto_full``)
   that skips transient characters absent from ``instance.npcs``, unrevealed
   mystery placeholders, and non-humanoid monsters/mobs in automatic mode, and
   permanently locks persisted ``standing_portrait`` /
   ``standing_portrait_expressions`` bindings.
3. Custom avatar reference gating: only real ``upload`` / ``generated`` avatars
   whose backing file exists may be forwarded as a reference image when
   generating a main portrait; ``builtin`` presets and empty portraits are
   never passed as references.
4. In-process in-flight deduplication locks and a single-concurrency queue so
   concurrent requests for the same asset never trigger duplicate image jobs.

Prompts strictly follow ``instance.language`` (single-language contract).
"""

from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import dataclass
import inspect
import logging
import re
from pathlib import Path
from typing import Any, Callable

from src.engine import module_hooks
from src.engine.language import normalize_language
from src.engine.module_state import ModuleStateError
from src.engine.modules import stage_assets as stage_assets_mod
from src.imagegen.contracts import ImageGenerationRequest, game_image_owner_id
from src.localization.messages import t
from src.webui.errors import error_payload

logger = logging.getLogger("trpg")

_EXPRESSION_LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
MAX_STANDING_PORTRAIT_EXPRESSIONS = 16

_UNREVEALED_KINDS = frozenset({"mystery", "unknown", "masked", "unrevealed"})
_MONSTER_KINDS = frozenset({
    "monster", "creature", "enemy", "mob", "beast", "undead",
    "construct", "aberration", "fiend", "elemental", "ooze",
    "plant", "vermin", "minion", "mook",
})
_QUESTION_MARKS_RE = re.compile(r"^[?\uFF1F\s]+$")
_NUMBERED_MOB_RE = re.compile(r"(?:#|\u2116)\s*\d+$")
_ASCII_LETTER_SUFFIX_RE = re.compile(r"^\s*[A-Z]$")
_ASCII_NUMBER_SUFFIX_RE = re.compile(r"^\s*(?:#|\u2116|[_-])?\d+$")
_CLASSIFICATION_LOCALES = ("zh-CN", "en")


@dataclass(frozen=True)
class StageAutoAssetsDependencies:
    get_instance: Callable[[str], Any | None]
    save_instance: Callable[[Any], Any]
    generate_standing_portrait: Callable[..., Any] | None = None
    imagegen: Any | None = None
    standing_portrait_file: Callable[[str], Path | None] | None = None
    avatar_file: Callable[[str], Path | None] | None = None
    generated_image_file: Callable[[str], Path | None] | None = None
    save_avatar_upload: Callable[[str, str], dict[str, Any]] | None = None


async def _maybe_await(result: Any) -> Any:
    if inspect.isawaitable(result):
        return await result
    return result


def _game_language(instance: Any) -> str:
    raw = str(getattr(instance, "language", "") or "").strip()
    return normalize_language(raw) if raw else normalize_language("")


def _load_locale_tokens(key: str) -> tuple[str, ...]:
    tokens: list[str] = []
    seen: set[str] = set()
    for locale in _CLASSIFICATION_LOCALES:
        raw = t(f"webui.services.stage_auto_assets.{key}", locale)
        if not isinstance(raw, str):
            continue
        for part in raw.split(","):
            item = part.strip().lower()
            if item and item not in seen:
                seen.add(item)
                tokens.append(item)
    return tuple(tokens)


def _is_unrevealed_npc(npc_id: str, npc: dict[str, Any]) -> bool:
    if npc.get("identity_revealed") is False or npc.get("hidden_identity") is True:
        return True
    kind = str(npc.get("kind") or "").strip().lower()
    category = str(npc.get("category") or "").strip().lower()
    if kind in _UNREVEALED_KINDS or category in _UNREVEALED_KINDS:
        return True

    name = _npc_display_name(npc_id, npc).strip()
    if not name or _QUESTION_MARKS_RE.fullmatch(name):
        return True

    lowered = name.lower()
    unrevealed_tokens = _load_locale_tokens("unrevealed_name_tokens")
    ordinal_suffixes = set(_load_locale_tokens("mob_ordinal_suffixes"))
    for token in unrevealed_tokens:
        if lowered == token:
            return True
        if len(token) >= 2 and lowered.startswith(token):
            rest = name[len(token):].strip()
            if not rest:
                return True
            if (
                _ASCII_NUMBER_SUFFIX_RE.fullmatch(rest)
                or _ASCII_LETTER_SUFFIX_RE.fullmatch(rest)
                or rest.lower() in ordinal_suffixes
            ):
                return True
    return False


def _is_non_humanoid_or_mob(npc_id: str, npc: dict[str, Any]) -> bool:
    if npc.get("is_monster") is True:
        return True
    kind = str(npc.get("kind") or "").strip().lower()
    category = str(npc.get("category") or "").strip().lower()
    if kind in _MONSTER_KINDS or category in _MONSTER_KINDS:
        return True

    creature_type = str(npc.get("creature_type") or "").strip().lower()
    if creature_type:
        humanoid_types = set(_load_locale_tokens("humanoid_creature_types"))
        if creature_type not in humanoid_types:
            return True

    name = _npc_display_name(npc_id, npc).strip()
    if not name:
        return False
    if _NUMBERED_MOB_RE.search(name):
        return True

    lowered = name.lower()
    mob_prefixes = _load_locale_tokens("mob_name_prefixes")
    ordinal_suffixes = set(_load_locale_tokens("mob_ordinal_suffixes"))
    for prefix in mob_prefixes:
        if not lowered.startswith(prefix):
            continue
        rest = name[len(prefix):]
        if not rest:
            continue
        if _ASCII_NUMBER_SUFFIX_RE.fullmatch(rest):
            return True
        is_ascii_prefix = prefix.isascii()
        if is_ascii_prefix:
            # For Latin mob words require whitespace before a single capital letter
            # or ordinal token to avoid matching unrelated compound words.
            if rest[:1].isspace() and (
                _ASCII_LETTER_SUFFIX_RE.fullmatch(rest)
                or rest.strip().lower() in ordinal_suffixes
            ):
                return True
        else:
            if (
                _ASCII_LETTER_SUFFIX_RE.fullmatch(rest)
                or rest.strip().lower() in ordinal_suffixes
            ):
                return True
    return False


def _resolve_custom_avatar_ref(
    npc: dict[str, Any],
    deps: StageAutoAssetsDependencies,
) -> dict[str, str] | None:
    """Return a custom avatar reference only if it is upload/generated and exists on disk."""
    portrait = npc.get("portrait")
    if not isinstance(portrait, dict):
        return None
    kind = str(portrait.get("kind") or "").strip().lower()
    if kind not in {"upload", "generated"}:
        return None
    asset_id = str(portrait.get("asset_id") or "").strip()
    if not asset_id:
        return None

    lookup = deps.avatar_file if kind == "upload" else deps.generated_image_file
    if lookup is None:
        return None
    path = lookup(asset_id)
    if path is None:
        return None
    if isinstance(path, Path) and not path.is_file():
        return None
    return {"kind": kind, "asset_id": asset_id}


def _npc_map(instance: Any) -> dict[str, dict[str, Any]]:
    raw = getattr(instance, "npcs", None)
    if not isinstance(raw, dict):
        return {}
    return {str(k): v for k, v in raw.items() if isinstance(v, dict)}


def _npc_display_name(npc_id: str, npc: dict[str, Any]) -> str:
    return str(npc.get("name") or npc.get("display_name") or npc_id).strip() or npc_id


def _npc_persona(npc: dict[str, Any]) -> str:
    for key in ("appearance", "persona", "description", "personality", "background", "notes"):
        val = str(npc.get(key) or "").strip()
        if val:
            return val[:600]
    return ""


def _world_summary(instance: Any) -> str:
    world_name = str(getattr(instance, "world_name", "") or "").strip()
    world_desc = str(getattr(instance, "world_description", "") or "").strip()
    parts = [p for p in (world_name, world_desc[:300]) if p]
    return " - ".join(parts)


def _current_scene_name(instance: Any) -> str:
    try:
        scene = str(module_hooks.narrative_view(instance).get("scene") or "").strip()
        if scene:
            return scene
    except ModuleStateError:
        pass
    scene = str(getattr(instance, "scene", "") or "").strip()
    if scene:
        return scene
    return str(getattr(instance, "world_name", "") or "").strip()


def _has_valid_portrait_ref(
    ref: Any,
    file_lookup: Callable[[str], Path | None] | None,
) -> dict[str, str] | None:
    if not isinstance(ref, dict):
        return None
    asset_id = str(ref.get("asset_id") or "").strip()
    kind = str(ref.get("kind") or "").strip()
    if not kind or not asset_id:
        return None
    if file_lookup is not None and file_lookup(asset_id) is None:
        return None
    return {"kind": kind, "asset_id": asset_id}


def _set_instance_scene_image(instance: Any, ref: dict[str, str]) -> None:
    setter = getattr(instance, "set_scene_image", None)
    if callable(setter):
        setter(ref)
        return
    try:
        module_hooks.record(instance, module_hooks.SCENE_IMAGE, dict(ref))
    except ModuleStateError:
        setattr(instance, "scene_image", dict(ref))


def _stale_asset() -> dict[str, Any]:
    return error_payload("webui.services.ruleset_gameplay.game_replaced_refresh", code="stale_run")


class StageAutoAssetsService:
    """Service coordinating persisted stage asset caching and deduplicated generation."""

    def __init__(self, dependencies: StageAutoAssetsDependencies) -> None:
        self._deps = dependencies
        self._lock = asyncio.Lock()
        self._semaphore = asyncio.Semaphore(1)
        self._in_flight: set[tuple[str, ...]] = set()

    def get_instance(self, game_key: str) -> Any | None:
        return self._deps.get_instance(game_key)

    def get_state(self, game_key: str) -> dict[str, Any]:
        instance = self._deps.get_instance(game_key)
        if instance is None:
            return error_payload("webui.services.stage_auto_assets.game_not_found", code="game_not_found")
        try:
            policy = stage_assets_mod.get_policy(instance)
            cache = stage_assets_mod.list_scene_bg_cache(instance)
        except ModuleStateError:
            return error_payload("webui.services.stage_auto_assets.schema_unsupported")
        return {
            "ok": True,
            "policy": policy,
            "scene_bg_cache": cache,
            "imagegen_available": bool(
                self._deps.imagegen is not None
                and getattr(self._deps.imagegen, "available", False)
            ),
        }

    async def set_policy(self, game_key: str, policy: str) -> dict[str, Any]:
        instance = self._deps.get_instance(game_key)
        if instance is None:
            return error_payload("webui.services.stage_auto_assets.game_not_found", code="game_not_found")
        try:
            updated = stage_assets_mod.set_policy(instance, policy)
        except ValueError:
            return error_payload(
                "webui.services.stage_auto_assets.policy_invalid",
                policy=str(policy or ""),
            )
        except ModuleStateError:
            return error_payload("webui.services.stage_auto_assets.schema_unsupported")
        await _maybe_await(self._deps.save_instance(instance))
        return {"ok": True, "policy": updated}

    async def ensure_npc_portrait(
        self,
        game_key: str,
        npc_id: str,
        *,
        emotion: str = "",
        force_manual: bool = False,
    ) -> dict[str, Any]:
        instance = self._deps.get_instance(game_key)
        if instance is None:
            return error_payload("webui.services.stage_auto_assets.game_not_found", code="game_not_found")

        clean_npc_id = str(npc_id or "").strip()
        npcs = _npc_map(instance)
        npc = npcs.get(clean_npc_id) if clean_npc_id else None
        if npc is None:
            return {
                "ok": True,
                "status": "skipped_transient",
                "npc_id": clean_npc_id,
            }

        clean_emotion = str(emotion or "").strip().lower()
        if clean_emotion and not _EXPRESSION_LABEL_RE.fullmatch(clean_emotion):
            return error_payload(
                "webui.services.stage_auto_assets.emotion_invalid",
                emotion=clean_emotion,
            )

        try:
            policy = stage_assets_mod.get_policy(instance)
        except ModuleStateError:
            return error_payload("webui.services.stage_auto_assets.schema_unsupported")

        is_main = not clean_emotion or clean_emotion == "neutral"
        if is_main:
            return await self._ensure_main_portrait(
                game_key,
                clean_npc_id,
                policy=policy,
                force_manual=force_manual,
            )
        return await self._ensure_expression_portrait(
            game_key,
            clean_npc_id,
            clean_emotion,
            policy=policy,
            force_manual=force_manual,
        )

    def _portrait_guard(
        self, game_key: str, instance: Any, npc_id: str, npc: dict[str, Any],
    ) -> Callable[[], bool]:
        original = instance
        run_id = instance.run_id
        original_npc = npc
        original_ref = deepcopy(npc.get("standing_portrait"))
        original_expressions = deepcopy(npc.get("standing_portrait_expressions"))

        def portrait_is_current() -> bool:
            return (
                self._deps.get_instance(game_key) is original
                and original.run_id == run_id
                and _npc_map(original).get(npc_id) is original_npc
                and original_npc.get("standing_portrait") == original_ref
                and original_npc.get("standing_portrait_expressions") == original_expressions
            )

        return portrait_is_current

    async def _ensure_main_portrait(
        self,
        game_key: str,
        npc_id: str,
        *,
        policy: str,
        force_manual: bool,
    ) -> dict[str, Any]:
        instance = self._deps.get_instance(game_key)
        npc = _npc_map(instance).get(npc_id) if instance is not None else None
        if instance is None or npc is None:
            return {"ok": True, "status": "skipped_transient", "npc_id": npc_id}

        cached = _has_valid_portrait_ref(
            npc.get("standing_portrait"),
            self._deps.standing_portrait_file,
        )
        if cached is not None:
            return {
                "ok": True,
                "status": "cached",
                "npc_id": npc_id,
                "standing_portrait": cached,
            }

        if not force_manual:
            if _is_unrevealed_npc(npc_id, npc):
                return {
                    "ok": True,
                    "status": "skipped_unrevealed",
                    "npc_id": npc_id,
                }
            if _is_non_humanoid_or_mob(npc_id, npc):
                return {
                    "ok": True,
                    "status": "skipped_non_humanoid_or_mob",
                    "npc_id": npc_id,
                }
            if policy == "manual":
                return {
                    "ok": True,
                    "status": "manual_required",
                    "npc_id": npc_id,
                    "policy": policy,
                }

        if self._deps.generate_standing_portrait is None:
            return error_payload("webui.services.stage_auto_assets.portrait_generator_unavailable")

        portrait_is_current = self._portrait_guard(game_key, instance, npc_id, npc)
        key = (str(game_key), npc_id)
        async with self._lock:
            if key in self._in_flight:
                return {
                    "ok": True,
                    "status": "in_progress",
                    "npc_id": npc_id,
                }
            self._in_flight.add(key)

        try:
            async with self._semaphore:
                if not portrait_is_current():
                    return _stale_asset()
                instance = self._deps.get_instance(game_key)
                if instance is None:
                    return error_payload("webui.services.stage_auto_assets.game_not_found", code="game_not_found")
                npc = _npc_map(instance).get(npc_id)
                if npc is None:
                    return {"ok": True, "status": "skipped_transient", "npc_id": npc_id}

                cached = _has_valid_portrait_ref(
                    npc.get("standing_portrait"),
                    self._deps.standing_portrait_file,
                )
                if cached is not None:
                    return {
                        "ok": True,
                        "status": "cached",
                        "npc_id": npc_id,
                        "standing_portrait": cached,
                    }

                language = _game_language(instance)
                name = _npc_display_name(npc_id, npc)
                prompt = t(
                    "webui.services.stage_auto_assets.prompt_npc_portrait",
                    language,
                    name=name,
                    persona=_npc_persona(npc) or name,
                    world=_world_summary(instance),
                )
                avatar_ref = _resolve_custom_avatar_ref(npc, self._deps)
                call_kwargs: dict[str, Any] = {
                    "prompt": prompt,
                    "owner_id": f"{game_key}:npc:{npc_id}",
                    "remove_bg": True,
                }
                if avatar_ref is not None:
                    call_kwargs["reference_asset_id"] = avatar_ref["asset_id"]

                try:
                    result = await _maybe_await(
                        self._deps.generate_standing_portrait(**call_kwargs)
                    )
                    # If the underlying generator only resolves portrait-dir references and
                    # rejects an avatar asset_id, retry cleanly as text-only.
                    if (
                        avatar_ref is not None
                        and isinstance(result, dict)
                        and not result.get("ok")
                        and result.get("error_code") == "standing_portraits_reference_missing"
                    ):
                        call_kwargs.pop("reference_asset_id", None)
                        result = await _maybe_await(
                            self._deps.generate_standing_portrait(**call_kwargs)
                        )
                except Exception as exc:
                    logger.warning(
                        "Failed to auto-generate NPC portrait (game=%s npc=%s): %s",
                        game_key,
                        npc_id,
                        exc,
                    )
                    return error_payload(
                        "webui.services.stage_auto_assets.portrait_generation_failed",
                        reason=str(exc),
                    )

                if not isinstance(result, dict) or not result.get("ok"):
                    if isinstance(result, dict) and result.get("error_code"):
                        return result
                    reason = str((result or {}).get("error") or "") if isinstance(result, dict) else ""
                    return error_payload(
                        "webui.services.stage_auto_assets.portrait_generation_failed",
                        reason=reason,
                    )

                if not portrait_is_current():
                    return _stale_asset()
                raw_ref = result.get("standing_portrait")
                if not isinstance(raw_ref, dict) or not raw_ref.get("asset_id"):
                    return error_payload(
                        "webui.services.stage_auto_assets.portrait_generation_failed",
                        reason="missing standing_portrait reference",
                    )

                ref = {
                    "kind": str(raw_ref.get("kind") or "upload"),
                    "asset_id": str(raw_ref["asset_id"]),
                }
                npc["standing_portrait"] = ref
                avatar_bound = False
                if (
                    self._deps.save_avatar_upload is not None
                    and self._deps.standing_portrait_file is not None
                ):
                    from src.webui.portrait_bindings import (
                        derive_avatar_from_standing_portrait,
                        has_custom_avatar,
                    )

                    if not has_custom_avatar(npc.get("portrait")):
                        derived = derive_avatar_from_standing_portrait(
                            self._deps.standing_portrait_file(ref["asset_id"]),
                            self._deps.save_avatar_upload,
                        )
                        if derived is not None:
                            npc["portrait"] = derived
                            avatar_bound = True
                await _maybe_await(self._deps.save_instance(instance))
                return {
                    "ok": True,
                    "status": "generated",
                    "npc_id": npc_id,
                    "standing_portrait": dict(ref),
                    "avatar_bound": avatar_bound,
                    "used_avatar_reference": "reference_asset_id" in call_kwargs,
                }
        finally:
            async with self._lock:
                self._in_flight.discard(key)

    async def _ensure_expression_portrait(
        self,
        game_key: str,
        npc_id: str,
        emotion: str,
        *,
        policy: str,
        force_manual: bool,
    ) -> dict[str, Any]:
        instance = self._deps.get_instance(game_key)
        npc = _npc_map(instance).get(npc_id) if instance is not None else None
        if instance is None or npc is None:
            return {"ok": True, "status": "skipped_transient", "npc_id": npc_id}

        expressions = npc.get("standing_portrait_expressions")
        if isinstance(expressions, dict):
            cached_expr = _has_valid_portrait_ref(
                expressions.get(emotion),
                self._deps.standing_portrait_file,
            )
            if cached_expr is not None:
                return {
                    "ok": True,
                    "status": "cached",
                    "npc_id": npc_id,
                    "emotion": emotion,
                    "standing_portrait": cached_expr,
                    "standing_portrait_expressions": deepcopy(expressions),
                }

        if not force_manual:
            if _is_unrevealed_npc(npc_id, npc):
                return {
                    "ok": True,
                    "status": "skipped_unrevealed",
                    "npc_id": npc_id,
                    "emotion": emotion,
                }
            if _is_non_humanoid_or_mob(npc_id, npc):
                return {
                    "ok": True,
                    "status": "skipped_non_humanoid_or_mob",
                    "npc_id": npc_id,
                    "emotion": emotion,
                }

        base_ref = _has_valid_portrait_ref(
            npc.get("standing_portrait"),
            self._deps.standing_portrait_file,
        )
        if base_ref is None:
            return {
                "ok": True,
                "status": "main_portrait_required",
                "npc_id": npc_id,
                "emotion": emotion,
            }

        if not force_manual and policy != "auto_full":
            return {
                "ok": True,
                "status": "policy_disabled",
                "npc_id": npc_id,
                "emotion": emotion,
                "policy": policy,
            }

        if self._deps.generate_standing_portrait is None:
            return error_payload("webui.services.stage_auto_assets.portrait_generator_unavailable")

        portrait_is_current = self._portrait_guard(game_key, instance, npc_id, npc)
        key = (str(game_key), npc_id, emotion)
        async with self._lock:
            if key in self._in_flight:
                return {
                    "ok": True,
                    "status": "in_progress",
                    "npc_id": npc_id,
                    "emotion": emotion,
                }
            self._in_flight.add(key)

        try:
            async with self._semaphore:
                if not portrait_is_current():
                    return _stale_asset()
                instance = self._deps.get_instance(game_key)
                if instance is None:
                    return error_payload("webui.services.stage_auto_assets.game_not_found", code="game_not_found")
                npc = _npc_map(instance).get(npc_id)
                if npc is None:
                    return {"ok": True, "status": "skipped_transient", "npc_id": npc_id}

                expressions = npc.get("standing_portrait_expressions")
                if not isinstance(expressions, dict):
                    expressions = {}

                cached_expr = _has_valid_portrait_ref(
                    expressions.get(emotion),
                    self._deps.standing_portrait_file,
                )
                if cached_expr is not None:
                    return {
                        "ok": True,
                        "status": "cached",
                        "npc_id": npc_id,
                        "emotion": emotion,
                        "standing_portrait": cached_expr,
                        "standing_portrait_expressions": deepcopy(expressions),
                    }

                base_ref = _has_valid_portrait_ref(
                    npc.get("standing_portrait"),
                    self._deps.standing_portrait_file,
                )
                if base_ref is None:
                    return {
                        "ok": True,
                        "status": "main_portrait_required",
                        "npc_id": npc_id,
                        "emotion": emotion,
                    }

                if emotion not in expressions and len(expressions) >= MAX_STANDING_PORTRAIT_EXPRESSIONS:
                    return error_payload(
                        "webui.services.stage_auto_assets.too_many_expressions",
                        max_count=MAX_STANDING_PORTRAIT_EXPRESSIONS,
                    )

                language = _game_language(instance)
                name = _npc_display_name(npc_id, npc)
                prompt = t(
                    "webui.services.stage_auto_assets.prompt_npc_expression",
                    language,
                    name=name,
                    persona=_npc_persona(npc) or name,
                    emotion=emotion,
                )
                try:
                    result = await _maybe_await(
                        self._deps.generate_standing_portrait(
                            prompt=prompt,
                            owner_id=f"{game_key}:npc:{npc_id}:{emotion}",
                            reference_asset_id=base_ref["asset_id"],
                            emotion=emotion,
                            remove_bg=True,
                        )
                    )
                except Exception as exc:
                    logger.warning(
                        "Failed to auto-generate NPC portrait expression (game=%s npc=%s emotion=%s): %s",
                        game_key,
                        npc_id,
                        emotion,
                        exc,
                    )
                    return error_payload(
                        "webui.services.stage_auto_assets.portrait_generation_failed",
                        reason=str(exc),
                    )

                if not isinstance(result, dict) or not result.get("ok"):
                    if isinstance(result, dict) and result.get("error_code"):
                        return result
                    reason = str((result or {}).get("error") or "") if isinstance(result, dict) else ""
                    return error_payload(
                        "webui.services.stage_auto_assets.portrait_generation_failed",
                        reason=reason,
                    )

                if not portrait_is_current():
                    return _stale_asset()
                raw_ref = result.get("standing_portrait")
                if not isinstance(raw_ref, dict) or not raw_ref.get("asset_id"):
                    return error_payload(
                        "webui.services.stage_auto_assets.portrait_generation_failed",
                        reason="missing standing_portrait reference",
                    )

                ref = {
                    "kind": str(raw_ref.get("kind") or "upload"),
                    "asset_id": str(raw_ref["asset_id"]),
                }
                expressions[emotion] = ref
                npc["standing_portrait_expressions"] = expressions
                await _maybe_await(self._deps.save_instance(instance))
                return {
                    "ok": True,
                    "status": "generated",
                    "npc_id": npc_id,
                    "emotion": emotion,
                    "standing_portrait": dict(ref),
                    "standing_portrait_expressions": deepcopy(expressions),
                }
        finally:
            async with self._lock:
                self._in_flight.discard(key)

    async def _activate_background(self, instance: Any, cached: dict[str, str]) -> None:
        if module_hooks.read_value(instance, module_hooks.SCENE_IMAGE) != cached:
            _set_instance_scene_image(instance, cached)
            await _maybe_await(self._deps.save_instance(instance))

    async def ensure_scene_bg(
        self,
        game_key: str,
        scene_name: str = "",
        *,
        force_regenerate: bool = False,
    ) -> dict[str, Any]:
        instance = self._deps.get_instance(game_key)
        if instance is None:
            return error_payload("webui.services.stage_auto_assets.game_not_found", code="game_not_found")

        original = instance
        run_id = instance.run_id
        initial_scene = _current_scene_name(instance)
        raw_scene = str(scene_name or "").strip() or _current_scene_name(instance)
        scene_key = stage_assets_mod.normalize_scene_key(raw_scene)
        if not scene_key:
            return error_payload("webui.services.stage_auto_assets.scene_name_empty")

        if not force_regenerate:
            try:
                cached = stage_assets_mod.get_cached_scene_bg(instance, scene_key)
            except ModuleStateError:
                return error_payload("webui.services.stage_auto_assets.schema_unsupported")
            if cached is not None:
                await self._activate_background(instance, cached)
                return {
                    "ok": True,
                    "status": "cached",
                    "scene_key": scene_key,
                    "scene_name": raw_scene,
                    "scene_image": cached,
                }

        imagegen = self._deps.imagegen
        if imagegen is None or not getattr(imagegen, "available", False):
            return error_payload("webui.services.stage_auto_assets.imagegen_unavailable")

        key = (str(game_key), scene_key)
        async with self._lock:
            if key in self._in_flight:
                return {
                    "ok": True,
                    "status": "in_progress",
                    "scene_key": scene_key,
                    "scene_name": raw_scene,
                }
            self._in_flight.add(key)

        try:
            async with self._semaphore:
                if self._deps.get_instance(game_key) is not original or original.run_id != run_id:
                    return _stale_asset()
                if _current_scene_name(original) != initial_scene:
                    return _stale_asset()
                instance = self._deps.get_instance(game_key)
                if instance is None:
                    return error_payload("webui.services.stage_auto_assets.game_not_found", code="game_not_found")

                if not force_regenerate:
                    try:
                        cached = stage_assets_mod.get_cached_scene_bg(instance, scene_key)
                    except ModuleStateError:
                        return error_payload("webui.services.stage_auto_assets.schema_unsupported")
                    if cached is not None:
                        await self._activate_background(instance, cached)
                        return {
                            "ok": True,
                            "status": "cached",
                            "scene_key": scene_key,
                            "scene_name": raw_scene,
                            "scene_image": cached,
                        }

                language = _game_language(instance)
                prompt = t(
                    "webui.services.stage_auto_assets.prompt_scene_bg",
                    language,
                    scene_name=raw_scene,
                    world=_world_summary(instance),
                )
                request = ImageGenerationRequest(
                    prompt=prompt,
                    purpose="scene",
                    owner_type="game",
                    owner_id=game_image_owner_id(getattr(instance, "game_key", game_key)),
                    aspect_ratio="16:9",
                    context={"scene": raw_scene, "auto_stage": True},
                )
                try:
                    gen_result = await imagegen.generate(request)
                except Exception as exc:
                    logger.warning(
                        "Failed to auto-generate scene background (game=%s scene=%s): %s",
                        game_key,
                        scene_key,
                        exc,
                    )
                    return error_payload(
                        "webui.services.stage_auto_assets.scene_bg_failed",
                        reason=str(exc),
                    )

                if self._deps.get_instance(game_key) is not original or original.run_id != run_id:
                    return _stale_asset()
                if _current_scene_name(original) != initial_scene:
                    return _stale_asset()
                asset_id = str(getattr(gen_result, "asset_id", "") or "").strip()
                ref_candidate = {"kind": "generated", "asset_id": asset_id}
                try:
                    stored_ref = stage_assets_mod.put_cached_scene_bg(instance, scene_key, ref_candidate)
                except ValueError as exc:
                    return error_payload(
                        "webui.services.stage_auto_assets.scene_bg_failed",
                        reason=str(exc),
                    )
                except ModuleStateError:
                    return error_payload("webui.services.stage_auto_assets.schema_unsupported")

                _set_instance_scene_image(instance, stored_ref)
                await _maybe_await(self._deps.save_instance(instance))
                return {
                    "ok": True,
                    "status": "generated",
                    "scene_key": scene_key,
                    "scene_name": raw_scene,
                    "scene_image": stored_ref,
                }
        finally:
            async with self._lock:
                self._in_flight.discard(key)

"""Authoritative actor and action views for D&D 2024 combat."""

from __future__ import annotations

from copy import deepcopy
from collections.abc import Mapping
from typing import Any
from .invocation_effects import free_cast_blocked_reason, free_cast_offered, free_cast_scope, spell_slot_route

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.features import CombatCapabilityView
from ..character.builder import ability_modifier
from ..character.item_targets import canonical_equipment_items
from ..character.pact_weapon import (
    carried_pact_weapon_instance,
    carried_pact_weapon_ref,
)
from ..items.worn import SWIM_SPEED_BASE_KEY, apply_worn_projection
from .form_view import CombatFormViewMixin
from src.rulesets.dnd2024.features.attack_declarations import (
    PACT_OF_THE_BLADE,
    declared_weapon_target,
)
from src.rulesets.dnd2024.features.combat import martial_arts_profile
from src.rulesets.dnd2024.features.resources import (
    OVERCHANNEL_FEATURE_ID,
    OVERCHANNEL_OWNER,
    OVERCHANNEL_SPELL_CLASS,
    fly_speed_from,
)
from src.rulesets.dnd2024.spells.casting import spell_caster, spellcasting_projection

from . import statblock
from .statblock_view import statblock_actor_view
from .action_adapter import spell_target_limit
from .area_settlement import anchored_on_target
from .spell_shapes import SPELL_MODE_SHAPES, Resolution, Window, ZoneKind, shape_of
from .spell_constructs import owned_constructs
from .summon_command import commandable_summons
from .apex import needs_direction
from .check_modes import condition_granted_speed, marked_target_id, sense_declarations, species_senses
from .chain_familiar import chain_familiar_forms_for_spell
from .obscurement import actor_light_tier, affecting_zones, zone_contains
from .check_windows import LUCKY_RESOURCE
from .equipment_view import (
    declared_attack_profile, default_hands, weapon_profile_inputs,
)
from .primitives import (
    slot_available,
    world_minutes,
    current_turn_slot,
    DIVINE_SENSE_CONDITION,
    FEATURE_STATE_KEYS,
    PROJECTED_ACTORS_KEY,
    CombatIntentError,
    UNARMED_STRIKE_REF,
    action_available_in_form,
    actor_kind as _actor_kind,
    actor_side as _actor_side,
    canonical as _canonical,
    companion_actor as _companion_actor,
    enemy_actor as _enemy_actor,
    player_actor as _player_actor,
    resolve_attack_ref,
)
from .targeting import takes_chosen_targets


def _target_side(mode: str) -> str:
    """Server-owned target side for a spell effect, matching validation.

    这张分类此前在 `validation_spells` 里还有一份内联副本（"只能对友方"那条
    检查）；两份都对，但不保证同时改。现在两份都读 `spell_shapes` 的 `side`。
    """

    return SPELL_MODE_SHAPES[mode].side.value


#: 事件类型 → 它把哪个字段写成"被点名的生物"。
#:
#: 这张表是"谁被这次施放影响到"的唯一定义。前端只负责把返回的 id 高亮，不认
#: 事件类型——认了就是第二份结算语义，而它在每次新增事件类型时都会先漏。
_NAMED_TARGET_EVENTS: dict[str, str] = {
    "condition.applied": "target_id",
    "dnd2024.long_effect.applied": "target_id",
    "dnd2024.zone.settled": "actor_id",
}


def _affected_actor(event: dict[str, Any]) -> str:
    """The creature one event lands on, or ``""`` when it lands on nobody."""

    kind = str(event.get("type") or "")
    if kind == "check.resolved":
        # 这一批里的检定几乎都是对**这一次施放**的反应，所以掷骰的人通常就是被它
        # 够到的人。攻击检定是唯一的例外：`actor_id` 是攻击者，被够到的是
        # `target_id`。按字段问"谁被点名"而不是按 kind 分支——类型分支会被耦合
        # 基线当成新的 kind 判据，而答案本来就不需要类型：有 `target_id` 就用它，
        # 没有（豁免、专注、属性检定）就退回掷骰的人。
        return str(event.get("target_id") or event.get("actor_id") or "")
    if kind == "resource.changed":
        return str(event.get("target_id") or "") if event.get("resource") == "hp" else ""
    key = _NAMED_TARGET_EVENTS.get(kind)
    return str(event.get(key) or "") if key else ""


def preview_affected(result: dict[str, Any]) -> list[str]:
    """Who this cast would touch, in the order the events name them.

    Read off the batch the preview already computed, never recomputed: the
    panel highlights exactly what the server named, so a preview cannot promise
    a different set than the cast it is previewing (the acceptance §1 约束 1).

    Deliberately ids and nothing else.  A preview's dice are seeded so two
    previews of one payload agree, while the real cast rolls its own — the
    damage and save numbers in a preview are *not* predictions, and handing
    them to the HUD would make the overlay lie.

    A zone that settles later (`holder_turn_start`) names nobody here: it is
    not in the batch yet, and inventing members would promise a hit that has
    not happened.
    """

    affected: list[str] = []
    for key in ("resolved_event_batches", "event_batch"):
        raw = result.get(key)
        batches = raw if isinstance(raw, list) else [raw]
        for batch in batches:
            if not isinstance(batch, dict):
                continue
            for event in batch.get("events") or []:
                if not isinstance(event, dict):
                    continue
                actor = _affected_actor(event)
                if actor and actor not in affected:
                    affected.append(actor)
    return affected


def project_combat_view(instance: Any) -> dict[str, Any] | None:
    """Read-only combat turn view derived from ``ruleset_state["combat"]``.

    Lives here rather than beside the runtime: it reads nothing but the combat
    slice, and the engine registers it as this runtime's projector.
    """

    combat = ruleset_runtime.read_state(instance).get("combat")
    if not isinstance(combat, Mapping):
        return None
    active = combat.get("status") == "active"
    try:
        turn_index = int(combat.get("turn_index", 0) or 0)
    except (TypeError, ValueError):
        turn_index = 0
    view = {
        "combat_state": "active" if active else "none",
        "combat_active": active,
        "initiative_order": list(combat.get("initiative") or []),
        "initiative_current": turn_index,
    }
    if active:
        slot = current_turn_slot(combat) if type(combat.get("turn_index")) is int else None
        view["current_actor_id"] = str(slot["actor_id"]) if slot is not None else ""
    return view


class CombatViewMixin(CombatFormViewMixin):
    """Project canonical combat state into presentation-safe actor views."""

    __slots__ = ()

    # Supplied by the engine that composes this mixin.
    features: Any

    def _companion(self, instance: Any, raw_id: str) -> dict[str, Any]:
        """从 DND party companion 权威状态读取一个活跃的 AI 队友。"""
        state = ruleset_runtime.read_state(instance)
        party = state.get("party") if isinstance(state, dict) else None
        companions = party.get("companions") if isinstance(party, dict) else None
        companion = companions.get(raw_id) if isinstance(companions, dict) else None
        if not isinstance(companion, dict) or not companion.get("active", True):
            raise CombatIntentError("companion actor does not exist")
        return companion

    def _active_companions(self, instance: Any) -> dict[str, dict[str, Any]]:
        state = ruleset_runtime.read_state(instance)
        party = state.get("party") if isinstance(state, dict) else None
        companions = party.get("companions") if isinstance(party, dict) else None
        if not isinstance(companions, dict):
            return {}
        return {
            companion_id: companion
            for companion_id, companion in companions.items()
            if isinstance(companion, dict) and companion.get("active", True)
        }

    def _summon(self, instance: Any, raw_id: str) -> dict[str, Any]:
        """从 ruleset_state.party.summons 读取一个活跃的召唤物记录。"""
        record = self._active_summons(instance).get(raw_id)
        if not isinstance(record, dict):
            raise CombatIntentError("summon actor does not exist")
        return record

    def _active_summons(self, instance: Any) -> dict[str, dict[str, Any]]:
        state = ruleset_runtime.read_state(instance)
        party = state.get("party") if isinstance(state, dict) else None
        summons = party.get("summons") if isinstance(party, dict) else None
        if not isinstance(summons, dict):
            return {}
        return {
            summon_id: record
            for summon_id, record in summons.items()
            if isinstance(record, dict)
        }

    @staticmethod
    def _apply_projected_actor(
        combat: Mapping[str, Any], view: dict[str, Any], actor_id: str,
    ) -> dict[str, Any]:
        """Apply the legendary planning overlay (HP / temp HP / conditions).

        ``project_combat_after_events`` copies non-enemy actors into a temporary
        combat overlay so planning sees the same HP and conditions the event
        batch would leave behind.  Normal combat state never carries the key,
        so this is a no-op outside that planning window.
        """

        overlay = combat.get(PROJECTED_ACTORS_KEY)
        if not isinstance(overlay, Mapping):
            return view
        row = overlay.get(str(actor_id))
        if not isinstance(row, Mapping):
            return view
        merged = dict(view)
        if "hp" in row:
            merged["hp"] = int(row.get("hp", 0) or 0)
        if "temp_hp" in row:
            merged["temp_hp"] = int(row.get("temp_hp", 0) or 0)
        if "conditions" in row:
            merged["conditions"] = deepcopy(row.get("conditions") or {})
        return merged

    def _build_base_actor_view(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Build an actor's mechanical view without spatial cover/obscurement queries.

        Environment queries (auras, cover, visibility) read this base view
        directly, breaking the ``_actor_view -> cover_level -> _actor_view``
        cycle structurally without an instance recursion counter.
        """

        kind, raw_id = _actor_kind(actor_id)
        if kind == "player":
            if raw_id not in instance.players:
                raise CombatIntentError("player actor does not exist")
            character = _canonical(instance.get_character_sheet(raw_id))
            view = self._with_hands(
                combat,
                self._player_view(raw_id, character, world_minutes(instance)),
            )
            view = self._shaped_view(view, character)
            return self._apply_projected_actor(combat, view, actor_id), character
        if kind == "companion":
            # Companion 是"己方角色"：复用 player canonical 视图结构与装备/法术
            # 目录，不走 enemy attack profile。
            character = self._companion(instance, raw_id).get("ruleset_character") or {}
            view = self._player_view(raw_id, character, world_minutes(instance))
            view["actor_id"] = _companion_actor(raw_id)
            view["kind"] = "companion"
            view = self._with_hands(combat, view)
            view = self._shaped_view(view, character)
            return self._apply_projected_actor(combat, view, actor_id), character
        if kind == "summon":
            record = self._summon(instance, raw_id)
            entry = {
                **deepcopy(record.get("derived") or {}),
                "hp": int(record.get("hp", 0) or 0),
                "max_hp": int(record.get("max_hp", 0) or 0),
                "temp_hp": int(record.get("temp_hp", 0) or 0),
                "conditions": record.get("conditions") or {},
                "usage": record.get("usage") or {},
            }
            view = statblock_actor_view(
                actor_id, kind="summon", side="party", entry=entry,
            )
            view["summon_id"] = raw_id
            view["name"] = str((record.get("derived") or {}).get("name") or raw_id)
            view["owner_actor_id"] = str(record.get("owner_actor_id") or "")
            view["summon_kind"] = str(record.get("summon_kind") or "")
            view["can_attack"] = bool(record.get("can_attack", True))
            if "form_id" in record:
                view["form_id"] = str(record["form_id"])
            if record.get("command_cost"):
                view["command_cost"] = str(record["command_cost"])
                view["commanded"] = bool(record.get("commanded"))
            return self._apply_projected_actor(combat, view, actor_id), None
        if kind == "enemy":
            enemy = combat.get("enemies", {}).get(raw_id)
            if not isinstance(enemy, dict):
                raise CombatIntentError("enemy actor does not exist")
            view = statblock_actor_view(
                actor_id, kind="enemy", side="enemy", entry=enemy,
            )
            if view.get("legendary_actions"):
                state = (combat.get("legendary_actions") or {}).get(actor_id) or {}
                view["legendary_action_state"] = {
                    "uses_left": int(state.get(
                        "uses_left", view.get("legendary_action_uses", 0),
                    ) or 0),
                    "options_used": list(state.get("options_used") or []),
                }
            return view, None
        raise CombatIntentError("actor_id is invalid")

    def _base_actor_view(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
    ) -> dict[str, Any]:
        """Mechanical actor snapshot without cover/obscurement/lore enrichment."""

        view, _character = self._build_base_actor_view(instance, combat, actor_id)
        return view

    def _party_base_views(
        self, instance: Any, combat: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Base actor views for every player and active companion in party order."""

        views = [
            self._base_actor_view(instance, combat, _player_actor(uid))
            for uid in instance.players
        ]
        views.extend(
            self._base_actor_view(instance, combat, _companion_actor(companion_id))
            for companion_id in sorted(self._active_companions(instance))
        )
        views.extend(
            self._base_actor_view(
                instance, combat, str(self._active_summons(instance)[summon_id]["actor_id"]),
            )
            for summon_id in sorted(self._active_summons(instance))
        )
        return views

    def _actor_view(self, instance: Any, combat: dict[str, Any], actor_id: str) -> dict[str, Any]:
        view, character = self._build_base_actor_view(instance, combat, actor_id)
        # S0-C2A / S0-C2B 投影：掩护与遮蔽由纯空间查询算得，不再经 _actor_view 回调成环。
        view["cover"] = self.cover_level(instance, combat, actor_id)
        view["obscurement"] = self.obscurement_row(combat, actor_id)
        # S0-GEO2：谁受影响由单位级区域判定给出，视图只把它点出来（前端高亮用）。
        # 不重新算几何，也不列"范围内的所有人"——那是 zone_contains，不是受影响。
        view["zones"] = affecting_zones(combat, actor_id)
        # S0-SUMMON S3：场上的造物是战斗内状态（像区域一样活在本场战斗里），
        # 投影到主人视图上供能力投影与面板显示位置。
        view["constructs"] = owned_constructs(combat, str(view["actor_id"]))
        if view.get("kind") in {"player", "companion"}:
            commands = commandable_summons(instance, str(view["actor_id"]))
            if commands:
                view["commandable_summons"] = commands
        if character is not None:
            resolved_actor_id = str(view["actor_id"])
            view["ward_resistance_type"] = self._ward_resistance_type(
                combat, actor_id, character,
            )
            self._attach_hunter_lore(instance, combat, resolved_actor_id, view)
        return view

    def _actor_view_from_data(
        self, instance: Any, enemies: dict[str, dict[str, Any]], actor_id: str,
        companions: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        kind, raw_id = _actor_kind(actor_id)
        if kind == "player":
            return self._player_view(
                raw_id, _canonical(instance.get_character_sheet(raw_id)),
                world_minutes(instance),
            )
        if kind == "companion":
            companion = (companions or {}).get(raw_id) or self._companion(instance, raw_id)
            view = self._player_view(
                raw_id, companion.get("ruleset_character") or {},
                world_minutes(instance),
            )
            view["actor_id"] = _companion_actor(raw_id)
            view["kind"] = "companion"
            return view
        if kind == "summon":
            record = self._active_summons(instance).get(raw_id)
            if not isinstance(record, dict):
                raise CombatIntentError("summon actor does not exist")
            derived = record.get("derived") or {}
            return {
                "actor_id": actor_id, "kind": "summon",
                "hp": int(record.get("hp", 0) or 0),
                "speed": int(derived.get("speed", 30) or 30),
                "conditions": deepcopy(record.get("conditions") or {}),
                "build": {},
            }
        enemy = enemies[raw_id]
        return {
            "actor_id": actor_id, "kind": "enemy", "hp": enemy["hp"],
            "speed": enemy["speed"], "conditions": {}, "build": {},
        }

    HUNTER_LORE_OWNER = "subclass:hunter"

    def _attach_hunter_lore(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        view: dict[str, Any],
    ) -> None:
        """Hunter's Lore: the marker learns the target's real defences.

        Projected onto the marker's own view rather than emitted as a feed
        event: the SRD gives *that character* the knowledge, and a public line
        would hand the same list to the rest of the table.  The data comes from
        the enemy stat block, never from the client or the creature's name.
        """

        if not self.features.has_feature(
            view, "hunters_lore", owner=self.HUNTER_LORE_OWNER,
        ):
            return
        target_id = marked_target_id(view)
        if not target_id:
            return
        try:
            target = self._base_actor_view(instance, combat, target_id)
        except CombatIntentError:
            return
        if str(target.get("kind") or "") != "enemy":
            return
        view["hunter_lore"] = {
            "target_id": target_id,
            "immunities": {
                "damage": list(target.get("immune_damage_types") or []),
                "condition": list(target.get("condition_immunities") or []),
            },
            "resistances": {
                "damage": list(target.get("resist_damage_types") or []),
                "condition": [],
            },
            "vulnerabilities": {
                "damage": list(target.get("vulnerable_damage_types") or []),
                "condition": [],
            },
        }

    def _ward_resistance_type(
        self, combat: dict[str, Any], actor_id: str, character: dict[str, Any],
    ) -> str:
        """Nature's Ward 的伤害类型：自己有，或在盟友的 Sanctuary 里被分享。

        分享是位置事实：走出 Cube 后下一次受伤就拿不到。区域上存的是**建立
        时**持有者的 land 类型——一分钟内不可能完成一次长休换 land，所以这里
        没有"当前 land 已变而区域还记着旧的"的窗口。
        """

        mapping = {"arid": "fire", "polar": "cold", "temperate": "lightning",
                   "tropical": "poison"}
        land = str(
            (self.features.spell_grant_choices(character) or {}).get(
                "circle_of_the_land_spells", {}
            ).get("terrain") or ""
        )
        owns = any(
            feature.id == "natures_ward" for feature in self.features.features_for(character)
        )
        if land and owns:
            return mapping.get(land, "")
        for zone in (combat.get("zones") or {}).values():
            if not isinstance(zone, dict) or not zone.get("resistance_from_owner"):
                continue
            if str(zone.get("beneficiaries") or "all") == "allies" and not actor_id.startswith(
                ("player:", "companion:")
            ):
                continue
            if not zone_contains(combat, zone, actor_id):
                continue
            shared = str(zone.get("ward_type") or "")
            if shared:
                return shared
        return ""
    def _initiative_view(
        self, instance: Any, uid: str, character: dict[str, Any],
    ) -> dict[str, Any] | None:
        """The character's view as shaped right now, or ``None`` if it cannot be composed.

        Initiative is rolled before any intent of the fight has run, so an
        unreadable stored shape cannot have been cleaned up yet.  Falling back
        to the sheet is safe here: the common sweep ends that shape in the same
        batch.
        """

        try:
            return self._shaped_view(self._player_view(uid, character), character)
        except CombatIntentError:
            return None

    def _initiative_modifier(
        self, character: dict[str, Any], view: dict[str, Any] | None,
    ) -> int:
        """Initiative modifier of one player-like actor as it fights right now.

        A shape replaces the physical scores, so a druid who walks into the
        fight as a wolf rolls initiative with the wolf's Dexterity.  Whatever
        the sheet's modifier owes to features rather than Dexterity is kept.
        """

        sheet = int(character.get("derived", {}).get("initiative", 0) or 0)
        dex = ((view or {}).get("abilities") or {}).get("dex")
        if dex is None:
            return sheet
        sheet_dex = ability_modifier(int((character.get("abilities") or {}).get("dex", 10) or 10))
        return sheet - sheet_dex + ability_modifier(int(dex))

    def _statblock_by_ref(self, form_ref: str) -> dict[str, Any] | None:
        if not form_ref:
            return None
        try:
            catalogs = self.bundle.list("monster_catalog")
        except Exception:  # pragma: no cover - bundle always exposes list()
            return None
        for catalog in catalogs:
            for entry in catalog.get("entries") or []:
                if str(entry.get("id") or "") == form_ref:
                    return dict(entry)
        return None

    def _statblock_summon_forms(
        self, effect: Mapping[str, Any], actor: dict[str, Any], spell_ref: str,
    ) -> list[dict[str, str]]:
        pool = effect.get("summon_form_pool") or {}
        options: list[dict[str, str]] = []
        seen: set[str] = set()
        for catalog in self.bundle.list("monster_catalog"):
            for entry in catalog.get("entries") or []:
                if (
                    str(entry.get("creature_type") or "") != str(pool.get("creature_type") or "")
                    or str(entry.get("cr") or "") != str(pool.get("cr") or "")
                ):
                    continue
                form_id = str(entry.get("id") or "")
                if not form_id or form_id in seen:
                    continue
                seen.add(form_id)
                options.append({
                    "id": form_id, "name": str(entry.get("name") or form_id),
                })
        extra_forms = chain_familiar_forms_for_spell(
            self.features, self._feature_character(actor), spell_ref,
        )
        for form_ref in extra_forms:
            if form_ref in seen:
                continue
            entry = self._statblock_by_ref(form_ref)
            if entry is None:
                continue
            seen.add(form_ref)
            options.append({
                "id": form_ref,
                "name": str(entry.get("name") or form_ref),
                "creature_type": str(entry.get("creature_type") or ""),
            })
        return options

    def _player_view(
        self, uid: str, character: dict[str, Any], now_minutes: int = 0,
    ) -> dict[str, Any]:
        # Lazy import: the field package imports the combat engine at module
        # load, so a top-level import here would close that cycle.
        from src.rulesets.dnd2024.field.long_effects_view import project_long_effects

        class_magic = character.get("spellcasting", {}).get("class")
        class_magic = class_magic if isinstance(class_magic, dict) else {}
        conditions = character.get("conditions")
        conditions = conditions if isinstance(conditions, dict) else {}
        resources = character.get("resources")
        resources = resources if isinstance(resources, dict) else {}
        feature_state = character.get("features")
        feature_state = feature_state if isinstance(feature_state, dict) else {}
        subclass_ref = feature_state.get("subclass_ref")
        subclass_ref = subclass_ref if isinstance(subclass_ref, str) else ""
        # 职业资源与 feature-derived 攻击参数在此一次性投影：后面的 combat 代码
        # 只消费结果，不再各自解析职业等级或 level -> 武艺骰。
        feature_projection = self.features.actor_projection(character)
        # 起源专长（魔法学徒）授予的戏法/1 环法术与职业特性授予并列：
        # 各自带施法属性、攻击加值与 DC，结算时按法术来源取值。
        #
        # 常驻授予还要带 `automation_status`：它只由"这个法术真的有可结算
        # 效果"派生，不手写。目录里存在一条法术不等于能施放，客户端也必须
        # 能从同一个字段看出来。
        casting = spellcasting_projection(character, self.features, feature_projection)
        spell_grants = [
            {
                **row,
                "automation_status": (
                    "automated"
                    if str(row.get("spell_ref", "")).removeprefix("spell:")
                    in self.catalog.spell_effects
                    else "not_automated"
                ),
            }
            for row in casting["spell_grants"]
        ]
        # 免费施法槽是独立资源，不是"这个法术免费"的布尔值：每槽自报
        # 固定环阶、recharge、剩余次数与所选法术，结算时按 (slot, level)
        # 匹配一个来源。
        free_cast_slots = casting["free_cast_slots"]
        derived = character.get("derived") or {}
        derived_speed = max(0, int(derived.get("speed", 30) or 30))
        # 长时效果里携带的形态事实（大型形态的 +10 速度与体形）只在持续期成立：
        # project_long_effects 已经按世界时钟裁掉过期项，视图与规则读同一份。
        long_effects = project_long_effects(character, now_minutes, True)
        speed_bonus = 0
        size_override = ""
        for effect in long_effects.values():
            detail = effect.get("detail") if isinstance(effect, dict) else None
            if not isinstance(detail, dict):
                continue
            bonus = detail.get("speed_bonus")
            if isinstance(bonus, int) and not isinstance(bonus, bool) and bonus > speed_bonus:
                speed_bonus = bonus
            declared_size = str(detail.get("size") or "")
            if declared_size:
                size_override = declared_size
        effective_speed = derived_speed + speed_bonus
        view: dict[str, Any] = {
            "actor_id": _player_actor(uid), "kind": "player", "id": uid, "side": "party",
            # 尺寸是角色卡上的事实（species 的 size_options），也是"击倒只对
            # Medium 或更小生效"这类 rider 门槛的唯一依据。缺省留空表示未知，
            # 有门槛的 rider 对未知尺寸 fail closed。
            "size": size_override or str(
                ((character.get("identity") or {}).get("size") or "")
            ),
            # 物种身份随视图走：战斗里的静态物种规则（抗性、豁免优势、受擒
            # 检定优势）都从它解析；`_feature_character` 把它带进切片。
            "species_ref": str(
                (character.get("sources") or {}).get("species_ref")
                or (character.get("identity") or {}).get("species_ref")
                or ""
            ),
            "alignment": str((character.get("identity") or {}).get("alignment") or "neutral"),
            "hp": int(resources.get("hp", 0) or 0),
            "max_hp": int(resources.get("max_hp", 0) or 0),
            "temp_hp": int(resources.get("temp_hp", 0) or 0),
            # S0-F34d：Hit Point Dice 剩余数与骰型是角色卡事实，战斗内消费
            # （声明式命中选项的 Hit Die 治疗）与视图都要读同一份投影。
            "hit_dice": deepcopy(resources.get("hit_dice") or {}),
            "armor_class": int(character.get("derived", {}).get("armor_class", 10) or 10),
            # 护甲力量惩罚已经由 ``derive_speed`` 扣过一次。战斗侧若在这里
            # 再减一遍 ``armor_training.speed_penalty``，角色卡与战斗就会报出
            # 两个不同的速度（力量 8 穿链甲：卡 20 尺、战斗 10 尺），而两边
            # 都不报错。派生值只有一份，投影只搬不重算。
            "speed": effective_speed,
            # Gear is overlaid below and recomputed after a shape changes equipment.
            # Old derived records carry only the natural swim speed.
            "swim_speed": max(
                0,
                int(derived.get(SWIM_SPEED_BASE_KEY, derived.get("swim_speed", 0)) or 0),
                condition_granted_speed(self.catalog.conditions, conditions, effective_speed, "swim"),
            ),
            # 飞行不住静态派生里：long_effects 取最高（按世界时钟到期），条件授予并入。
            "fly_speed": max(fly_speed_from(character, now_minutes, walk_speed=effective_speed), condition_granted_speed(self.catalog.conditions, conditions, effective_speed, "fly")),
            # 过期项不投出去：同一份视图里 fly_speed 已按到期判定归零，
            # long_effects 若原样搬出去，两个字段会互相矛盾。演员视图是
            # 内部/GM 视图，GM-only 条目不在这里裁剪。
            "long_effects": long_effects,
            "armor_training": deepcopy(
                character.get("derived", {}).get("armor_training") or {}
            ),
            "abilities": deepcopy(character.get("abilities") or {}),
            "saving_throws": deepcopy(character.get("derived", {}).get("saving_throws") or {}),
            "skill_values": deepcopy(character.get("proficiencies", {}).get("skill_values") or {}),
            # 技能熟练本身也要投影：Reliable Talent 只对"使用技能熟练"的检定
            # 生效，而加值数字分不清 "+2 因为熟练" 与 "+2 因为属性"。
            "skill_refs": list(character.get("proficiencies", {}).get("skill_refs") or []),
            "proficiency_bonus": int(
                character.get("derived", {}).get("proficiency_bonus", 2) or 2
            ),
            "weapon_category_refs": list(
                character.get("proficiencies", {}).get("weapon_category_refs") or []
            ),
            "equipment_refs": list(character.get("equipment", {}).get("item_refs") or []),
            # 逐实例的装备投影：武器攻击、契约刃与形态过滤都以它为准；上面
            # 的 equipment_refs 只是旧读者用的去重兼容视图。
            "equipment_items": deepcopy(canonical_equipment_items(character)),
            # Pact of the Blade 的绑定是角色卡事实（`ruleset_character.pact_weapon`）。
            # 投影的是"还在装备清单里的"那个实例：卖出或丢弃之后 Cha、熟练与
            # 类型选择必须同时消失，而不是等下一次协调才发现。同一个判断里也
            # 要求特性还在——升级时换掉这条祈唤，残留的绑定不该继续生效。
            "pact_weapon_ref": (
                carried_pact_weapon_ref(character)
                if self.features.has_feature(character, PACT_OF_THE_BLADE)
                else ""
            ),
            "pact_weapon_instance": (
                carried_pact_weapon_instance(character)
                if self.features.has_feature(character, PACT_OF_THE_BLADE)
                else ""
            ),
            "spell_refs": casting["spell_refs"],
            "class_spell_refs": casting["class_spell_refs"],
            "slots": deepcopy(class_magic.get("slots_current") or {}),
            "slots_max": deepcopy(class_magic.get("slots_max") or {}),
            # Font of Magic 造的临时槽：单独一栏，绝不并进普通槽表，否则
            # "最多 5 环"和"长休消失"这两件事就没地方可查了。
            "font_slots": casting["font_slots"],
            "spell_grants": deepcopy(spell_grants),
            "free_cast_slots": deepcopy(free_cast_slots),
            "spell_attack_bonus": int(
                character.get("derived", {}).get("spell_attack_bonus", 0) or 0
            ),
            "spell_save_dc": int(character.get("derived", {}).get("spell_save_dc", 0) or 0),
            # 当前 land 属于角色而不是视图：投影出来，抗性这类"按 land 求值"
            # 的规则才不必回头去拿 canonical 角色（视图里拿不到）。
            "land_terrain": str(
                (self.features.spell_grant_choices(character) or {}).get(
                    "circle_of_the_land_spells", {}
                ).get("terrain") or ""
            ),
            "spell_ability": str(class_magic.get("ability") or ""),
            "concentration": deepcopy(
                class_magic.get("concentration") if class_magic
                else (character.get("spellcasting") or {}).get("concentration")
            ),
            "conditions": deepcopy(conditions),
            "death_saves": deepcopy(conditions.get("death_saves") or {}),
            "build": deepcopy(character.get("build") or {}),
            "features": {
                "subclass_ref": subclass_ref,
                # Which option a two-way choice committed to (Blessed Strikes,
                # Elemental Fury).  Ownership of the chosen option is decided
                # from this record, so a view that dropped it would read as
                # "never chose" and silently withdraw the feature's mechanics.
                "feature_choices": deepcopy(feature_state.get("feature_choices") or []),
                # Copied verbatim, not sanitised: a corrupted ledger must reach
                # the counter read and fail closed there, never look like zero.
                "usage": deepcopy(feature_state["usage"])
                if feature_state.get("usage") is not None else [],
                # 专长同样是能力的授予者：不带这一项，战斗里的特性边界就
                # 看不见角色拥有的任何专长，专长的主动能力永远不可用。
                "feat_refs": deepcopy(feature_state.get("feat_refs") or []),
                # Character-scoped feature state (a re-chosen resistance, the
                # next survival DC) outlives the combat, so the view has to
                # carry it or combat would silently read "never chosen".
                **{
                    feature_id: deepcopy(feature_state[feature_id])
                    for feature_id in FEATURE_STATE_KEYS
                    if isinstance(feature_state.get(feature_id), dict)
                },
            },
            "class_resources": deepcopy(feature_projection["class_resources"]),
            "species_resources": deepcopy(resources.get("species") or {}),
            "martial_arts_die": str(feature_projection["unarmed_damage_die"]),
            # Heroic Inspiration is a character-scoped flag: a turn-start grant
            # that combat could not read back would be re-granted every round.
            "heroic_inspiration": deepcopy(character.get("heroic_inspiration")),
            "unarmed_ability_choice": list(feature_projection["unarmed_ability_choice"]),
            "martial_arts_weapon_refs": list(
                feature_projection["martial_arts_weapon_refs"]
            ),
            "ranged_attack_bonus": int(feature_projection["ranged_attack_bonus"]),
            # Light 追加攻击是否吃属性调整值（Two-Weapon Fighting 风格）。
            "light_extra_attack_ability_damage": bool(
                feature_projection["light_extra_attack_ability_damage"]
            ),
            # Great Weapon Fighting 的伤害骰下限；是否适用于这一击由结算处判定。
            "two_handed_melee_damage_die_minimum": int(
                feature_projection["two_handed_melee_damage_die_minimum"]
            ),
            # Savage Attacker 的每回合重掷次数；同上，适用性在结算处判。
            "weapon_damage_rerolls_per_turn": int(
                feature_projection["weapon_damage_rerolls_per_turn"]
            ),
        }
        # S0-F18 §4.2.4：感官是角色自己的属性，必须在 actor view 里。挂在
        # cast_spell 那一行会让"法术用尽 / 不在自己回合"时整条感官消失，
        # 而 Blindsight 30 与能否施法无关。
        # S0-GEO8：角色的物种也能授予感官（黑暗视觉）。它不来自特性——
        # `features_for` 只走 by_class——所以必须在这里按 `sources.species_ref`
        # 查实体补上，否则"精灵在黑暗里看得见"这条规则没有任何东西去实现。
        view["senses"] = sense_declarations(self, view, declared=species_senses(self, character))
        return apply_worn_projection(view, character, self.bundle)

    @staticmethod
    def _spell_caster(actor: dict[str, Any], spell_ref: str) -> dict[str, Any]:
        """The actor as the caster of one spell.

        A class spell uses the class spellcasting numbers; a spell known only
        through an origin feat uses that feat's chosen spellcasting ability.
        """

        return spell_caster(actor, spell_ref)

    def _project_character(self, character: dict[str, Any]) -> dict[str, Any]:
        from src.rulesets.dnd2024.character.builder import Dnd2024CharacterBuilder

        return {
            **Dnd2024CharacterBuilder(self.bundle).project_legacy(
                character, features=self.features,
            ),
            "rule_binding": deepcopy(character["rule_binding"]),
            "ruleset_character": deepcopy(character),
        }

    def _hand_exception_applies(self, actor: dict[str, Any], weapon: dict[str, Any]) -> bool:
        """``two_handed_exception``（目前只有骑枪的骑乘例外）是否生效。"""

        exception = str(weapon.get("two_handed_exception") or "")
        if not exception:
            return False
        return exception == "mounted" and bool(actor.get("mounted"))

    def _default_hands(self, actor: dict[str, Any]) -> dict[str, Any]:
        return default_hands(
            actor, self.catalog, self.bundle, self._hand_exception_applies,
        )

    def hands_for(self, combat: dict[str, Any], actor: dict[str, Any]) -> dict[str, Any]:
        """The actor's current grip: a declared swap, else the opening grip.

        Pure by design -- reading combat must not write combat.  Only a swap
        intent records an override, and that record dies with the encounter.
        """

        stored = (combat.get("hands") or {}).get(str(actor.get("actor_id") or ""))
        if isinstance(stored, dict):
            return {"left": stored.get("left"), "right": stored.get("right")}
        return self._default_hands(actor)

    def _with_hands(self, combat: dict[str, Any], view: dict[str, Any]) -> dict[str, Any]:
        """Attach the encounter-scoped grip and mounted flag to a party actor."""

        view["mounted"] = bool((combat.get("mounted") or {}).get(view["actor_id"]))
        view["hands"] = self.hands_for(combat, view)
        return view

    def _available_attacks(self, actor: dict[str, Any]) -> list[dict[str, Any]]:
        """Every attack profile this actor may declare right now.

        Enemy actors expose their stat-block attacks.  Player-like actors expose
        their equipped weapons plus the canonical Unarmed Strike, which is a
        natural capability rather than an inventory item: it is never part of
        ``equipment.item_refs`` and cannot be removed by equipment changes.
        Equipped weapons stay first so callers that prefer the first usable
        profile keep preferring real weapons.

        A wielded Monk Weapon keeps its canonical identity, damage type,
        properties, range and proficiency; only the *effective* damage formula
        and attack-ability choice are feature-derived (see
        :func:`~src.rulesets.dnd2024.features.combat.martial_arts_profile`),
        and only for the refs the feature boundary reported as benefiting.
        """

        if actor["kind"] in {"enemy", "summon"}:
            return deepcopy(actor["attacks"])
        if actor.get("form_ref"):
            # 野兽形态的攻击来自 stat block：命中加值、伤害段、射程都在里面，
            # 不能再和武器攻击混在一起（形态内武器已不可用）。
            return [
                {**deepcopy(attack), "source": "form"}
                for attack in actor.get("attacks") or []
            ]
        benefitting = {
            str(ref) for ref in actor.get("martial_arts_weapon_refs") or []
        }
        bonded = str(actor.get("pact_weapon_ref") or "")
        bonded_instance = str(actor.get("pact_weapon_instance") or "")
        result = []
        for ref, base_ref, instance_id, weapon_id, weapon, name in weapon_profile_inputs(
            actor, self.bundle, self.catalog.weapons,
        ):
            profile = {
                "weapon_ref": ref,
                "item_ref": base_ref,
                "instance_id": instance_id,
                "id": weapon_id,
                **deepcopy(weapon),
                "name": name,
            }
            if base_ref in benefitting or ref in benefitting:
                profile = martial_arts_profile(
                    profile,
                    damage_die=str(actor.get("martial_arts_die") or ""),
                    ability_choice=actor.get("unarmed_ability_choice") or (),
                )
            is_bonded = (
                bool(bonded_instance) and instance_id == bonded_instance
            ) or (
                not bonded_instance and not instance_id and bool(bonded)
                and base_ref == bonded
            )
            if is_bonded:
                # 契约刃：魅力**可以**替代力量/敏捷，不是必须。V1 与 Martial
                # Arts 同一条口径——给出候选项，由 `attack_ability()` 取修正
                # 值最高者；因为 Cha 不会比 Str/Dex 更差，这等价于"用魅力"，
                # 却不需要在意图里加个开关，也不会让客户端传 modifier 进来。
                profile = {
                    **profile,
                    "ability_choice": ["str", "dex", "cha"],
                    "pact_weapon": True,
                }
            result.append(profile)
        unarmed = self._unarmed_strike(actor)
        if unarmed is not None:
            result.append(unarmed)
        return result

    def _divine_sense_projection(
        self, instance: Any, combat: dict[str, Any], viewer_id: str,
    ) -> dict[str, Any]:
        """What Divine Sense shows *its owner*, and nobody else.

        A detection is private information: broadcasting the list of hidden
        Undead would hand every seat the same knowledge and make the ability
        pointless.  This projection is therefore built only for the viewer who
        holds the condition, and it reports position and creature type only --
        not Hit Points, not equipment.

        ``consecrations_supported`` is deliberately false: the baseline has no
        consecration/desecration data, and pretending to have searched would
        be worse than saying the search is not modelled.
        """

        if not viewer_id:
            return {}
        actor_id = _player_actor(str(viewer_id))
        try:
            viewer = self._actor_view(instance, combat, actor_id)
        except CombatIntentError:
            return {}
        condition = (viewer.get("conditions") or {}).get(DIVINE_SENSE_CONDITION)
        if not isinstance(condition, dict):
            return {}
        radius = int(condition.get("range_ft", 60) or 60)
        wanted = [
            str(kind) for kind in (condition.get("creature_types") or [])
            if str(kind)
        ]
        creatures: list[dict[str, Any]] = []
        for other_id in self._combat_actor_ids(instance, combat):
            if other_id == actor_id:
                continue
            try:
                other = self._actor_view(instance, combat, other_id)
            except CombatIntentError:  # pragma: no cover - actor came from combat
                continue
            creature_type = str(other.get("creature_type") or "").lower()
            if creature_type not in wanted:
                continue
            distance = self._distance(combat, actor_id, other_id)
            if distance > radius:
                continue
            creatures.append({
                "actor_id": other_id,
                "creature_type": creature_type,
                "position": self._position(combat, other_id),
                "distance_ft": distance,
            })
        return {
            "range_ft": radius,
            "creature_types": wanted,
            "creatures": creatures,
            "consecrations": [],
            "consecrations_supported": False,
        }

    def _spell_statuses(self, instance, actor, economy, *, is_current=True):
        """Known spells remain visible even when no cast is currently legal."""
        if actor["kind"] not in {"player", "companion"}:
            return []
        available = {
            row["spell_ref"]
            for row in self._available_spells(instance, actor, economy)
        }
        statuses = []
        for ref in actor["spell_refs"]:
            spell = self.spells.get(ref)
            if spell is None:
                continue
            effect = self.catalog.spell_effects.get(ref.removeprefix("spell:"))
            reason = ""
            if effect is None:
                reason = "not_automated"
            elif not is_current:
                reason = "not_your_turn"
            elif "rage" in actor["conditions"]:
                reason = "raging"
            elif shape_of(effect).window is Window.ON_BEING_HIT:
                reason = "requires_being_hit"
            elif shape_of(effect).window is Window.ON_HIT:
                reason = "requires_melee_hit"
            elif ref not in available:
                cost = "bonus_action" if str(spell["casting_time"]).startswith("Bonus Action") else "action"
                reason = "action_spent" if not slot_available(economy, cost) else "slot_already_spent" if economy.get("slot_spell_cast") else free_cast_blocked_reason(self.features, self._feature_character(actor), actor, ref, int(spell["level"]), actor_light_tier(ruleset_runtime.read_state(instance).get("combat") or {}, str(actor["actor_id"]))) or "no_spell_slot"
            statuses.append({"spell_ref": ref, "name": spell["name"], "blocked_reason": reason})
        return statuses

    def _unarmed_strike(self, actor: dict[str, Any]) -> dict[str, Any] | None:
        """Canonical Unarmed Strike profile, or None when content omits it.

        The identity, damage type and reach come from the combat catalog exactly
        once; the feature boundary only supplies the actor-specific effective
        base damage (the Martial Arts die) and ability choice, and returns both
        empty while Martial Arts is not in force, so the profile falls back to
        plain canonical Unarmed Strike.  No combat file re-derives a
        ``level -> die`` table.
        """

        if actor["kind"] not in {"player", "companion"}:
            return None
        profile = self.catalog.unarmed_strike
        if not profile:
            return None
        effective = martial_arts_profile(
            profile,
            damage_die=str(actor.get("martial_arts_die") or ""),
            ability_choice=actor.get("unarmed_ability_choice") or (),
        )
        return {
            **effective,
            "weapon_ref": UNARMED_STRIKE_REF,
            "item_ref": UNARMED_STRIKE_REF,
            "instance_id": None,
            "id": UNARMED_STRIKE_REF,
            "name": self.catalog.labels.get(UNARMED_STRIKE_REF) or UNARMED_STRIKE_REF,
            "unarmed": True,
        }

    def _declared_attack(
        self, actor: dict[str, Any], intent: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Resolve the attack an intent declares against this actor's authority.

        Player-like actors declare ``weapon_ref`` (an equipped item or the
        canonical unarmed strike); enemy stat blocks declare ``attack_id``.
        Validation and resolution share this one lookup so a client cannot
        declare a profile the actor does not actually have.
        """

        if actor["kind"] in {"enemy", "summon"}:
            attack_id = str(intent.get("attack_id") or "")
            return next(
                (deepcopy(item) for item in actor["attacks"] if item.get("id") == attack_id),
                None,
            )
        if actor.get("form_ref"):
            attack_id = str(intent.get("attack_id") or intent.get("weapon_ref") or "")
            return next(
                (
                    deepcopy(item)
                    for item in self._available_attacks(actor)
                    if str(item.get("id") or "") == attack_id
                    or str(item.get("weapon_ref") or "") == attack_id
                ),
                None,
            )
        weapon_ref = declared_weapon_target(intent)
        found = declared_attack_profile(self._available_attacks(actor), weapon_ref)
        return None if found is None else dict(found)

    def _declared_action(
        self, actor: dict[str, Any], intent: dict[str, Any],
    ) -> dict[str, Any] | None:
        """The stat-block action an intent names, from this actor's own list.

        Same boundary as ``_declared_attack``: the client names an action, the
        authoritative stat block decides whether it exists.
        """

        action_id = str(intent.get("action_id") or "")
        for action in actor.get("actions") or []:
            if not isinstance(action, dict) or str(action.get("id") or "") != action_id:
                continue
            if not action_available_in_form(action, actor.get("form")):
                # 形态前置在**唯一**的解析点生效：投影与校验都从这里读，
                # 所以"界面不该显示"和"引擎会拒绝"不可能分叉。
                return None
            return deepcopy(action)
        return self._granted_action(actor, action_id)

    def _granted_action(
        self, actor: dict[str, Any], action_id: str,
    ) -> dict[str, Any] | None:
        """一条**状态**授予的动词，长得和 stat block 的 convert_action 一样。

        怪物把"用附赠动作做 Disengage"写在自己的 ``actions`` 里（S0-MM10A）；
        法术没有那份列表，但它同样可以授权一个动词（Expeditious Retreat 的
        "附赠动作 Dash"）。两者在解析口汇合，校验与结算因此读同一份答案。

        回落**不**放宽未知 id：只有某个正在携带的状态真的声明了这个 id，
        这里才返回声明。手上没这条状态时，同一个 id 立刻变得非法——这就是
        "专注断了，附赠 Dash 也没了"在代码里的样子。
        """

        if not action_id:
            return None
        for code, entry in (actor.get("conditions") or {}).items():
            if not isinstance(entry, dict):
                continue
            declared = self.catalog.effects.get(str(code)) or {}
            for row in declared.get("convert_actions") or []:
                if not isinstance(row, dict) or str(row.get("id") or "") != action_id:
                    continue
                return {
                    "id": action_id,
                    "kind": "convert_action",
                    "cost": str(row.get("cost") or "action"),
                    "grants": [str(verb) for verb in row.get("grants") or []],
                    "source_ref": str(declared.get("source_ref") or ""),
                }
        return None

    def _multiattack_parts(
        self, actor: dict[str, Any], action: dict[str, Any], intent: dict[str, Any],
    ) -> list[tuple[str, dict[str, Any], int]]:
        """Expand a Multiattack action into ``(kind, payload, count)`` rows.

        Three shapes, one expansion: ``repeat`` is a single part, ``combo`` is
        the list, ``choice`` is the branch the intent names.  Every reference is
        resolved **inside this creature's own lists** — a Multiattack that named
        another monster's attack would silently borrow its numbers.

        S0-MM8f: a part may name one of the creature's own save actions instead
        of an attack ("makes two Pincer attacks and uses Paralyzing Tentacles").
        ``kind`` is therefore ``"attack"`` or ``"action"``; the count belongs to
        that one entry either way.
        """

        if intent.get("sequence") is not None and not isinstance(action.get("pool"), dict):
            # 只有池形状按顺序结算。别的形状带 sequence 说明客户端对形状理解
            # 错了，静默忽略会让它以为顺序生效了。
            raise CombatIntentError("only a pool multiattack takes a sequence")
        raw_parts: list[dict[str, Any]] = []
        repeat = action.get("repeat")
        if isinstance(repeat, dict):
            raw_parts = [repeat]
        elif isinstance(action.get("combo"), list):
            raw_parts = list(action["combo"])
        elif isinstance(action.get("pool"), dict):
            # S0-MM5：池由意图里的 `sequence` 决定顺序与次数。校验放在这里，
            # 因为校验与结算都从同一个展开点读它——两处各写一遍必然分叉。
            pool = action["pool"]
            allowed = [str(item) for item in pool.get("attacks") or []]
            sequence = intent.get("sequence")
            if not isinstance(sequence, list) or not sequence:
                raise CombatIntentError("this multiattack needs a sequence of attacks")
            wanted = int(pool.get("count") or 0)
            if len(sequence) != wanted:
                raise CombatIntentError(
                    f"this multiattack needs exactly {wanted} attacks in its sequence"
                )
            picked = [str(item) for item in sequence]
            for attack_id in picked:
                if attack_id not in allowed:
                    raise CombatIntentError(
                        "this multiattack sequence names an attack outside the pool"
                    )
            for row in pool.get("at_least") or []:
                need = int(row.get("count") or 0)
                if picked.count(str(row.get("attack_id"))) < need:
                    raise CombatIntentError(
                        "this multiattack sequence does not meet the at_least rule"
                    )
            for row in pool.get("at_most") or []:
                room = int(row.get("count") or 0)
                if picked.count(str(row.get("attack_id"))) > room:
                    raise CombatIntentError(
                        "this multiattack sequence breaks the at_most rule"
                    )
            # 相邻同名合并成 (attack, count)：下游只认识"打几次什么"。
            raw_parts = []
            for attack_id in picked:
                if raw_parts and raw_parts[-1]["attack_id"] == attack_id:
                    raw_parts[-1]["count"] += 1
                else:
                    raw_parts.append({"attack_id": attack_id, "count": 1})
        elif isinstance(action.get("choice"), list):
            wanted = str(intent.get("choice") or "")
            branch = next(
                (
                    row for row in action["choice"]
                    if isinstance(row, dict) and str(row.get("label") or "") == wanted
                ),
                None,
            )
            if branch is None:
                raise CombatIntentError("this multiattack has no such branch")
            raw_parts = list(branch.get("parts") or [])
        attacks = [item for item in actor.get("attacks") or [] if isinstance(item, dict)]
        declared = {
            str(row.get("id") or ""): row
            for row in actor.get("actions") or [] if isinstance(row, dict)
        }
        resolved: list[tuple[str, dict[str, Any], int]] = []
        for part in raw_parts:
            named_action = str(part.get("action_id") or "")
            if named_action:
                entry = declared.get(named_action)
                if entry is None or str(entry.get("kind") or "") != "save_action":
                    raise CombatIntentError(
                        f"multiattack names a save action this creature does not have: "
                        f"{named_action}"
                    )
                resolved.append(("action", deepcopy(entry), int(part.get("count") or 1)))
                continue
            attack = resolve_attack_ref(attacks, str(part.get("attack_id") or ""))
            if attack is None:
                raise CombatIntentError(
                    f"multiattack names an attack this creature does not have: "
                    f"{part.get('attack_id')}"
                )
            resolved.append(("attack", deepcopy(attack), int(part.get("count") or 0)))
        return resolved

    @staticmethod
    def _feature_character(actor: dict[str, Any]) -> dict[str, Any]:
        """The feature-relevant slice of an actor's canonical character.

        The actor view already carries exactly what the feature boundary reads
        (canonical build, the canonical class resource entries, and the
        currently equipped refs), so combat never reaches back into the instance
        for a second copy of character state.  The round trip is lossless for
        the fields the boundary consumes: ``current`` / ``maximum``, and the
        equipment that decides whether an equipment-gated feature is active.
        """

        class_state: dict[str, Any] = {}
        for entry in actor.get("class_resources") or []:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            class_state[str(entry["id"])] = {
                "current": entry.get("current", 0),
                "maximum": entry.get("maximum", 0),
            }
        features: dict[str, Any] = {
            "subclass_ref": str((actor.get("features") or {}).get("subclass_ref") or ""),
        }
        # The committed option of a two-way choice decides which mechanics are
        # owned; dropping it here would make every option-gated feature read as
        # "never chosen" during combat.
        raw_choices = (actor.get("features") or {}).get("feature_choices")
        if raw_choices is not None:
            features["feature_choices"] = deepcopy(raw_choices)
        raw_usage = (actor.get("features") or {}).get("usage")
        if raw_usage is not None:
            features["usage"] = deepcopy(raw_usage)
        raw_feat_refs = (actor.get("features") or {}).get("feat_refs")
        if raw_feat_refs is not None:
            features["feat_refs"] = deepcopy(raw_feat_refs)
        for feature_id in FEATURE_STATE_KEYS:
            stored = (actor.get("features") or {}).get(feature_id)
            if isinstance(stored, dict):
                features[feature_id] = deepcopy(stored)
        return {
            "build": actor.get("build") or {},
            "species_ref": str(actor.get("species_ref") or ""),
            "features": features,
            "abilities": actor.get("abilities") or {},
            "resources": {
                "class": class_state, "hit_dice": deepcopy(actor.get("hit_dice") or {}),
                "species": deepcopy(actor.get("species_resources") or {}),
            },
            "spellcasting": {"class": {
                "slots_current": actor.get("slots") or {},
                "slots_max": actor.get("slots_max") or {},
            }},
            "equipment": {"item_refs": list(actor.get("equipment_refs") or [])},
            "heroic_inspiration": deepcopy(actor.get("heroic_inspiration")),
            # 长时效果也是特性边界要读的人：光环是否生效、飞行多快都看它。
            "long_effects": deepcopy(actor.get("long_effects") or {}),
        }

    def _feature_combat_capabilities(
        self, actor: dict[str, Any], economy: dict[str, Any],
        *, include_unavailable: bool = False,
    ) -> tuple[CombatCapabilityView, ...]:
        """Raw feature-provided combat capabilities for this actor, in catalog order."""

        if actor.get("kind") not in {"player", "companion"}:
            return ()
        return self.features.combat_capabilities(
            self._feature_character(actor),
            economy,
            include_unavailable=include_unavailable,
            actor_id=str(actor.get("actor_id") or ""),
        )

    def _available_spells(
        self, instance: Any, actor: dict[str, Any], economy: dict[str, Any],
    ) -> list[dict[str, Any]]:
        if actor["kind"] not in {"player", "companion"}:
            return []
        if "rage" in actor["conditions"]:
            # 狂暴期间不能施法（SRD 5.2.1 Rage: No Concentration or Spells）。
            return []
        result = []
        character_level = int((actor.get("build") or {}).get("level", 1) or 1)
        for ref in actor["spell_refs"]:
            spell = self.spells.get(ref)
            effect = self.catalog.spell_effects.get(str(ref).removeprefix("spell:"))
            if spell is None or effect is None:
                continue
            # 只有 CAST 窗口的法术能经 cast_spell 直施；ON_HIT 与 ON_BEING_HIT
            # 各自只在自己的窗口（命中触发 / 受击反应）里出现。
            shape = shape_of(effect)
            if shape.window is not Window.CAST:
                continue
            cost = "bonus_action" if str(spell["casting_time"]).startswith("Bonus Action") else "action"
            if not slot_available(economy, cost):
                continue
            available_slots = [
                int(level) for level, count in actor["slots"].items()
                if int(count) > 0 and int(level) >= int(spell["level"]) and not economy.get("slot_spell_cast")
            ] if spell["level"] > 0 else [0]
            slot_route = spell_slot_route(actor, ref)
            if spell["level"] > 0 and not slot_route:
                # 免槽行让法术"可以施放"，但它**不是**法术位路径（Armor of
                # Shadows 的 Mage Armor 只能免费放）。列出一个服务端会拒的槽
                # 比不列更糟：玩家点了才知道不行。
                available_slots = []
            if spell["level"] > 0 and slot_route and not economy.get("slot_spell_cast"):
                # 临时槽在普通槽表之外，但施法时它是真槽：不并进来，玩家就
                # 看得到"我造了个槽"却选不了它。
                for level, count in (actor.get("font_slots") or {}).items():
                    if int(count) > 0 and int(level) >= int(spell["level"]):
                        available_slots.append(int(level))
            if spell["level"] > 0 and free_cast_offered(
                self.features, self._feature_character(actor), actor, ref,
                int(spell["level"]),
                actor_light_tier(ruleset_runtime.read_state(instance).get("combat") or {}, str(actor["actor_id"])),
            ):
                available_slots.insert(0, 0)
            available_slots = sorted(set(available_slots))
            if available_slots:
                # 目标声明随法术一起投影：前端只消费服务端语义，不再按
                # spell mode 硬编码"盟友/敌人"。
                spell_range = self._spell_effective_range(actor, spell, effect)
                row = {
                    "spell_ref": ref, "name": spell["name"], "level": spell["level"],
                    "casting_time": spell["casting_time"], "range": spell_range,
                    "mode": effect["mode"], "available_slot_levels": available_slots,
                    "target_side": _target_side(effect["mode"]),
                    "target_count": spell_target_limit(
                        effect, spell, int(spell["level"]),
                        character_level=character_level,
                    ),
                    "upcast_target_count": int(effect.get("upcast_target_count", 0) or 0),
                    "repeat_targets": bool(effect.get("repeat_targets", False)),
                }
                if "summon_kind" in effect:
                    row["summon_kind"] = str(effect.get("summon_kind") or "")
                    if effect.get("summon_creature_types"):
                        row["summon_creature_types"] = [
                            str(item) for item in effect.get("summon_creature_types") or []
                        ]
                    if str(effect.get("summon_kind") or "") == "statblock":
                        row["summon_forms"] = self._statblock_summon_forms(
                            effect, actor, ref,
                        )
                    template_id = str(effect.get("summon_template") or "")
                    template = (
                        (self.catalog.summon_templates or {}).get(template_id)
                        if template_id else None
                    )
                    forms = template.get("forms") if isinstance(template, Mapping) else None
                    if not isinstance(forms, list) or not forms:
                        forms = effect.get("summon_remains_forms")
                    if isinstance(forms, list) and forms:
                        row["summon_forms"] = [
                            {
                                "id": str(item.get("id") or ""),
                                "name": str(item.get("name") or ""),
                                **(
                                    {"remains_kind": str(item["remains_kind"])}
                                    if "remains_kind" in item else {}
                                ),
                            }
                            for item in forms if isinstance(item, Mapping)
                        ]
                    if isinstance(effect.get("summon_control"), Mapping):
                        row["summon_control"] = deepcopy(dict(effect["summon_control"]))
                    if isinstance(effect.get("summon_counts"), Mapping):
                        row["summon_counts"] = deepcopy(dict(effect["summon_counts"]))
                if effect.get("target_scope"):
                    row["target_scope"] = effect["target_scope"]
                elif not spell_slot_route(actor, ref):
                    # 这个法术对这名角色没有别的施放路径，只有免槽行：每一行都
                    # 自限时，面板就不该把盟友列成候选（Armor of Shadows）。
                    # 反过来说，法术本身没被改动——法师的 Mage Armor 仍可给盟友。
                    scope = free_cast_scope(
                        self.features, self._feature_character(actor),
                        list(actor.get("free_cast_slots") or ()), ref,
                    )
                    if scope:
                        row["target_scope"] = scope
                if shape.zone is ZoneKind.SETTLED:
                    # 区域法术的"对谁"不由目标列表决定，由几何决定；而几何里有一项
                    # 施放时才定：贴面立方（"originating from you"）朝哪边展开。
                    # 不投影出去，面板只能把它当成"选个目标"的普通法术——雷鸣波
                    # 正是这样一度放不出来。面板据此决定"发目标"还是"发朝向"。
                    row["shape"] = str(effect.get("shape") or "")
                    row["origin_mode"] = str(effect.get("origin_mode") or "center")
                    row["size_ft"] = int(effect.get("size_ft") or 0)
                    # `subject: chosen`（sleep 的 "of your choice"）是唯一一种
                    # "区域已经圈定，但还得点名其中几个人"的法术。前端不知道
                    # 这件事，就只能一律要求选目标（火球被迫点名）或一律不要求
                    # （睡眠术没人会睡）。这是结算语义，所以由服务端说。
                    row["chosen_subject"] = takes_chosen_targets(effect)
                    # 没有落点时区域以谁为原点（G4-4 保留的回落：点一只怪就把球
                    # 放它脚下）。前端拿不到这件事——它既不在形状里也不在结算规则
                    # 里，只能靠法术名猜，而猜错的表现是"卡片说落在 A、实际落在 B"。
                    # 判据与 `_anchor_actor` 是同一份（`anchored_on_target`）。
                    row["area_anchor"] = (
                        "target" if anchored_on_target(effect) else "self"
                    )
                    # 选了源点之后还要不要一个角：锥、线与贴面立方要，其余不要。
                    # 判据只有 `apex.needs_direction` 一份；面板拿它决定"这一次
                    # 点棋盘是选落点还是选方向"，不按 shape 自己再推一遍。
                    row["area_aim"] = "angle" if needs_direction(effect) else "point"
                    if effect.get("length_ft"):
                        row["length_ft"] = int(effect["length_ft"])
                    if effect.get("width_ft"):
                        row["width_ft"] = int(effect["width_ft"])
                # Innate Sorcery 的 +1 DC 与攻击优势只对"术士法术"生效，而是否为
                # 术士法术是法术自身的法表归属，不是施法者属性。投影出来，面板才
                # 能解释同一角色身上为什么有的法术吃到 +1、有的吃不到。
                row["innate_sorcery_applies"] = bool(
                    "innate_sorcery" in (actor.get("conditions") or {})
                    and self.is_sorcerer_spell(spell)
                )
                if spell_range != int(effect["range"]):
                    # 被特性改写过的射程要能对账：前端显示的是和，不是原文。
                    row["range_base"] = int(effect["range"])
                if effect.get("resist_choice"):
                    row["resist_choice"] = list(effect["resist_choice"])
                if shape.resolution is Resolution.ATTACK:
                    # Lucky is a feat resource, so it never appears in the
                    # actor's class-resource rows; ask the same authoritative
                    # pool lookup the attack/death-save declarations use.
                    row["lucky_advantage_available"] = self._window_pool_available(
                        instance, str(actor["actor_id"]), LUCKY_RESOURCE,
                    )
                character = self._feature_character(actor)
                max_slot = (
                    int(self.features.feature_value(
                        character, OVERCHANNEL_FEATURE_ID, "maximum_slot_level", 0,
                        owner=OVERCHANNEL_OWNER,
                    ) or 0)
                    if self.features.has_feature(
                        character, OVERCHANNEL_FEATURE_ID, owner=OVERCHANNEL_OWNER,
                    ) else 0
                )
                eligible_slots = [
                    level for level in available_slots if 1 <= level <= max_slot
                ]
                # 列表归属与学派是两个独立字段：Overchannel 认的是
                # `class_refs` 里的 Wizard，不是 `school == evocation`。
                row["overchannel_available"] = bool(
                    max_slot and effect.get("damage")
                    # 三格：攻击、豁免、自动。`AUTOMATIC` 那一格装 11 个 mode，
                    # 其中只有 `automatic_damage` 与 `triggered_damage` 带
                    # `damage`，所以这里实际收进来的是这两族——比 main 按 mode
                    # 名点名时多出触发型（今天不可达：三条触发法术都是 paladin，
                    # 而下面认的是 Wizard）。区域不在这里，而 `validation_spells`
                    # 的同类判断要把区域收进来再单独验"是否即时结算"——两者问的
                    # 不是同一个问题：那边问"这条规则能不能用"，这里问"面板要不要
                    # 显示这个按钮"。
                    and shape.resolution in {
                        Resolution.ATTACK, Resolution.SAVE, Resolution.AUTOMATIC,
                    }
                    and OVERCHANNEL_SPELL_CLASS in spell["class_refs"]
                    and eligible_slots
                )
                result.append(row)
        return result

    def _all_targets(self, instance: Any, combat: dict[str, Any]) -> list[dict[str, Any]]:
        targets = []
        for uid in instance.players:
            view = self._actor_view(instance, combat, _player_actor(uid))
            targets.append({
                "actor_id": view["actor_id"], "kind": "player", "side": "party", "hp": view["hp"],
                "max_hp": view["max_hp"], "position": self._position(combat, view["actor_id"]),
                "name": str(instance.players[uid].get("character_name") or uid),
                "is_dead": "dead" in view.get("conditions", {}),
            })
        for companion_id in sorted(self._active_companions(instance)):
            view = self._actor_view(instance, combat, _companion_actor(companion_id))
            targets.append({
                "actor_id": view["actor_id"], "kind": "companion", "side": "party", "hp": view["hp"],
                "max_hp": view["max_hp"], "position": self._position(combat, view["actor_id"]),
                "name": str(self._companion(instance, companion_id).get("name") or companion_id),
                "is_dead": "dead" in view.get("conditions", {}),
            })
        for summon_id in sorted(self._active_summons(instance)):
            actor_id = str(self._active_summons(instance)[summon_id]["actor_id"])
            view = self._actor_view(instance, combat, actor_id)
            targets.append({
                "actor_id": view["actor_id"], "kind": "summon", "side": "party",
                "hp": view["hp"], "max_hp": view["max_hp"],
                "position": self._position(combat, view["actor_id"]),
                "name": str(view.get("name") or summon_id),
                "is_dead": "dead" in view.get("conditions", {}),
            })
        for enemy_id in combat.get("enemies", {}):
            view = self._actor_view(instance, combat, _enemy_actor(enemy_id))
            targets.append({
                "actor_id": view["actor_id"], "kind": "enemy", "side": "enemy", "hp": view["hp"],
                "max_hp": view["max_hp"], "position": self._position(combat, view["actor_id"]),
                "name": str(combat["enemies"][enemy_id].get("name") or enemy_id),
                "is_dead": "dead" in view.get("conditions", {}),
            })
        return targets

    def _hostile_targets(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
    ) -> list[dict[str, Any]]:
        kind, _raw = _actor_kind(actor_id)
        actor_side = _actor_side(kind)
        # 敌我判断只基于 side：companion 与 player 同为 party，互不视为敌对。
        return [
            target for target in self._all_targets(instance, combat)
            if target.get("side", _actor_side(target["kind"])) != actor_side
        ]

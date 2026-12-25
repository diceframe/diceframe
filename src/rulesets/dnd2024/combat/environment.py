"""Cover, obscurement, and aura projection over the battlefield."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import TYPE_CHECKING, Any

from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.character.primitives import ABILITY_IDS
from src.rulesets.dnd2024.features.resources import long_effect_active

from .check_modes import condition_flags
from .cover import cover_row
from .initiative import initiative_rank
from .spatial import (
    SpatialError,
    door_overrides,
    first_blocking_wall,
    is_grid,
    position_of,
)
from .obscurement import (
    GRID_PROJECTION,
    best_obscurement,
    cell_obscurement,
    effective_level,
    obscurement_row,
    zone_contains,
    zone_is_darkness,
    zone_projection,
)
from .primitives import (
    SMITE_OF_PROTECTION_CONDITION,
    CombatIntentError,
    actor_kind,
    enemy_actor,
    player_actor,
    world_minutes,
)
from .zone_walls import combat_zone_walls

if TYPE_CHECKING:
    from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
    from src.rulesets.dnd2024.features import Dnd2024ClassFeatureResolver


def _level_for_bonus(bonus: int) -> str:
    """The ladder level a declared bonus corresponds to."""

    if bonus >= 5:
        return "three_quarters"
    if bonus >= 2:
        return "half"
    return "none"


def declared_surface(combat: Mapping[str, Any], actor_id: str) -> str:
    """The surface the GM confirmed for one actor, or ``""`` when unset."""

    surfaces = combat.get("surfaces")
    row = surfaces.get(str(actor_id)) if isinstance(surfaces, Mapping) else None
    if not isinstance(row, Mapping):
        return ""
    return str(row.get("surface") or "")


def _raw_actor_conditions(
    instance: Any, combat: Mapping[str, Any], actor_id: str,
) -> Mapping[str, Any]:
    """Read raw conditions for a player or enemy without building actor views."""

    kind, raw_id = actor_kind(actor_id)
    if kind == "enemy":
        enemy = (combat.get("enemies") or {}).get(raw_id)
        raw = enemy.get("conditions") if isinstance(enemy, Mapping) else None
        return raw if isinstance(raw, Mapping) else {}
    if kind == "player":
        if raw_id not in (getattr(instance, "players", None) or {}):
            return {}
        sheet = instance.get_character_sheet(raw_id)
        character = (
            sheet.get("ruleset_character")
            if isinstance(sheet, Mapping) else None
        )
        if (
            not isinstance(character, Mapping)
            and isinstance(sheet, Mapping)
            and sheet.get("rule_binding")
        ):
            character = sheet
        raw = character.get("conditions") if isinstance(character, Mapping) else None
        return raw if isinstance(raw, Mapping) else {}
    return {}


def _target_is_dead(
    instance: Any, combat: Mapping[str, Any], actor_id: str,
) -> bool:
    """Whether ``actor_id`` is dead or defeated, read directly off raw state."""

    kind, raw_id = actor_kind(actor_id)
    if kind == "enemy":
        enemy = (combat.get("enemies") or {}).get(raw_id)
        if not isinstance(enemy, Mapping):
            return True
        conditions = enemy.get("conditions")
        cond_map = conditions if isinstance(conditions, Mapping) else {}
        return (
            int(enemy.get("hp", 0) or 0) <= 0
            or "dead" in cond_map
            or "defeated" in cond_map
        )
    if kind == "player":
        if raw_id not in (getattr(instance, "players", None) or {}):
            return True
        return "dead" in _raw_actor_conditions(instance, combat, actor_id)
    return True


def zone_cover_level(
    combat: Mapping[str, Any], actor_id: str, side: str,
) -> str:
    """The best Half Cover an area gives this creature right now."""

    if not actor_id:
        return "none"
    level = "none"
    for zone in (combat.get("zones") or {}).values():
        if not isinstance(zone, dict) or not zone.get("half_cover"):
            continue
        if not zone_contains(combat, zone, actor_id):
            continue
        if str(zone.get("beneficiaries") or "all") == "allies" and side != "party":
            continue
        level = "half"
    return level


def _grid_seat(
    combat: Mapping[str, Any], actor_id: str,
) -> tuple[tuple[int, int], Mapping[str, Any] | None] | None:
    """The actor's cell and footprint on a grid board, or ``None`` off it.

    Theater combat has no cells, and a grid combat queried before placement
    has no seat yet.  Neither is an error -- ``query_obscurement_row`` is
    asked about creatures the map has never heard of.
    """

    board = combat.get("board")
    if not actor_id or not isinstance(board, Mapping) or not is_grid(combat):
        return None
    try:
        position = position_of(combat, actor_id)
    except SpatialError:
        return None
    cell = (int(position.get("x") or 0), int(position.get("y") or 0))
    footprint = position.get("footprint")
    return cell, footprint if isinstance(footprint, Mapping) else None


def query_obscurement_row(
    combat: Mapping[str, Any], actor_id: str,
) -> dict[str, Any]:
    """Pure obscurement query: level, its two effects, and where it came from."""

    levels: list[str] = []
    non_dark: list[str] = []
    sources: list[str] = []
    declared = (combat.get("obscurement") or {}).get(str(actor_id))
    if isinstance(declared, dict):
        level = str(declared.get("level") or "none")
        if level != "none":
            levels.append(level)
            # A declaration cannot prove it is Darkness; fail closed.
            non_dark.append(level)
            sources.append(str(declared.get("source") or "gm"))
    seat = _grid_seat(combat, str(actor_id))
    for zone_id, zone in sorted((combat.get("zones") or {}).items()):
        if not isinstance(zone, dict):
            continue
        # A grid combat's own zones are answered by ``cell_obscurement`` below,
        # together with lamps and the map marks; asking them twice would list
        # the same source twice.  Zones on the other projection still answer
        # through the one-dimensional position the theater rules use.
        if seat is not None and zone_projection(zone) == GRID_PROJECTION:
            continue
        if not zone_contains(combat, zone, str(actor_id)):
            continue
        level = str(zone.get("level") or "none")
        levels.append(level)
        if not zone_is_darkness(zone):
            non_dark.append(level)
        sources.append(f"zone:{zone_id}")
    # Light, zones and the map's marks share one per-cell answer; the exit
    # takes the worst of that and whatever a declaration already said.
    if seat is not None:
        cell = cell_obscurement(combat, seat[0], footprint=seat[1])
        if cell.level != "none" or cell.sources:
            levels.append(cell.level)
            non_dark.append(cell.non_dark_level)
            sources.extend(cell.sources)
    if not levels:
        return {**obscurement_row("none"), "non_dark_level": "none"}
    return {
        **obscurement_row(best_obscurement(levels), sources),
        "non_dark_level": best_obscurement(non_dark),
    }


def query_effective_obscurement(
    combat: Mapping[str, Any],
    target_id: str,
    *,
    observer_senses: Mapping[str, Any] | None,
    distance_ft: int,
) -> dict[str, Any]:
    """Pure visibility query: what an observer with ``observer_senses`` sees."""

    row = query_obscurement_row(combat, target_id)
    if row["level"] == "none":
        return {**row, "bypass": ""}
    magical = any(
        bool((combat.get("zones") or {}).get(source.removeprefix("zone:"), {}).get("magical"))
        for source in row["sources"]
        if source.startswith("zone:")
    )
    level, bypass = effective_level(
        str(row["level"]),
        magical=magical,
        senses=observer_senses,
        distance_ft=distance_ft,
        non_dark_level=str(row["non_dark_level"]),
    )
    resolved = {
        **obscurement_row(level, row["sources"]),
        "non_dark_level": row["non_dark_level"],
    }
    resolved["bypass"] = bypass
    return resolved


def project_auras(
    party_actors: Iterable[Mapping[str, Any]],
    *,
    condition_catalog: Mapping[str, Any],
    features: Dnd2024ClassFeatureResolver,
    now_minutes: int,
    feature_character: Callable[[dict[str, Any]], dict[str, Any]],
) -> list[dict[str, Any]]:
    """Pure aura projection from explicit party actor snapshots.

    One row per (holder, base aura).  ``range_ft`` already folds in that
    holder's own Aura Expansion, so a level-18 paladin widens only their own
    aura and a level-6 ally beside them keeps 10 feet -- the expansion is a
    property of who owns it, never a global maximum.

    The emanation is off as a whole whenever the holder cannot sustain it:
    any condition that implies Incapacitated disables it, and so does being
    at 0 HP or carrying the ``dead`` condition.  That second half cannot be
    left to the condition registry alone -- ``dead`` is not a catalog
    condition yet, and the reducer removes ``unconscious`` the moment it
    marks a creature dead, so a corpse would otherwise keep radiating a
    bonus to its allies.
    """

    rows: list[dict[str, Any]] = []
    for actor in party_actors:
        if str(actor.get("side") or "") != "party":
            continue
        holder_id = str(actor.get("actor_id") or "")
        if not holder_id:
            continue
        conditions = actor.get("conditions") or {}
        flags = condition_flags(condition_catalog, conditions)
        if (
            flags.get("incapacitated")
            or "dead" in conditions
            or int(actor.get("hp", 1)) <= 0
        ):
            continue
        character = feature_character(dict(actor))
        owned = features.active_features_for(character)
        for definition in owned:
            # 有些光环不是"拥有就一直开着"：Holy Nimbus 要先花附赠
            # 动作点亮十分钟，它生效与否由 long effect 决定。
            required_effect = str(
                definition.parameters.get("requires_long_effect") or ""
            )
            if required_effect:
                if long_effect_active(character, required_effect, now_minutes) is None:
                    continue
            declared = definition.parameters.get("aura_range_ft")
            if (
                isinstance(declared, bool) or not isinstance(declared, int)
                or declared < 1
            ):
                continue
            range_ft = declared
            for extension in owned:
                if extension.parameters.get("aura_expands_feature_id") != definition.id:
                    continue
                override = extension.parameters.get("aura_range_override_ft")
                if (
                    isinstance(override, int) and not isinstance(override, bool)
                    and override >= 1
                ):
                    range_ft = max(range_ft, override)
            rows.append({
                "holder_id": holder_id,
                "definition": definition,
                "range_ft": range_ft,
                "character": character,
                "owned": owned,
                "conditions": conditions,
            })
    return rows


def query_saving_throw_aura_bonus(
    combat: dict[str, Any],
    target: Mapping[str, Any],
    projected_auras: Iterable[Mapping[str, Any]],
    *,
    distance_fn: Callable[[dict[str, Any], str, str], int],
    initiative_rank_fn: Callable[[dict[str, Any], str], tuple[int, str]],
) -> dict[str, Any]:
    """Pure query for the single best saving-throw aura bonus covering ``target``."""

    target_id = str(target.get("actor_id") or "")
    if not target_id or str(target.get("side") or "") != "party":
        return {"bonus": 0, "sources": []}
    best: dict[str, Any] | None = None
    best_rank: tuple[int, str] = (0, "")
    for row in projected_auras:
        definition = row["definition"]
        ability = definition.parameters.get("aura_save_bonus_ability")
        if not isinstance(ability, str) or ability not in ABILITY_IDS:
            continue
        if distance_fn(combat, str(row["holder_id"]), target_id) > int(row["range_ft"]):
            continue
        floor = definition.parameters.get("aura_save_bonus_minimum")
        minimum = floor if isinstance(floor, int) and not isinstance(floor, bool) else 1
        score = (row["character"].get("abilities") or {}).get(ability)
        modifier = ability_modifier(int(score)) if isinstance(score, int) else 0
        bonus = max(minimum, modifier)
        rank = initiative_rank_fn(combat, str(row["holder_id"]))
        if best is None or bonus > best["bonus"] or (
            bonus == best["bonus"] and rank < best_rank
        ):
            best = {
                "bonus": bonus,
                "feature_id": definition.id,
                "owner": definition.owner,
                "source_actor_id": row["holder_id"],
                "range": row["range_ft"],
                "ability": ability,
                "ability_modifier": modifier,
            }
            best_rank = rank
    if best is None:
        return {"bonus": 0, "sources": []}
    return {"bonus": best.pop("bonus"), "sources": [best]}


def wall_cover_row(
    combat: Mapping[str, Any], observer_id: str, target_id: str,
) -> dict[str, Any] | None:
    """Total cover, when a sight-blocking wall breaks the line between two actors.

    Cover is a relation, not a property: the same crate protects a goblin from
    the archer and not from the rogue that walked around it.  A wall is the one
    cover source the map itself can settle, so answering it needs both ends of
    the line -- which is why this takes an observer, and why every consumer
    that could name one does.

    Only ``total`` can come out of a flat map.  Half and three-quarters are
    "how much of the body the obstacle hides", which a line either crosses or
    does not, so the geometry is only ever asked the question it can answer.
    Total is also the top of the ladder, so there is nothing above it to
    compare against: no merging with the declared or aura sources is needed.

    ``None`` means "no wall decides this", and the caller keeps asking.
    A grid actor with no position raises instead: that is a broken board, and
    answering "no cover" for it would be the same fail-open this slice exists
    to close.
    """

    if not observer_id or not target_id:
        return None
    if not is_grid(combat):
        # Theater combat has no geometry to stand behind.
        return None
    board = combat.get("board")
    if not isinstance(board, Mapping):
        return None
    wall = first_blocking_wall(
        board,
        position_of(combat, observer_id),
        position_of(combat, target_id),
        channel="sight",
        doors=door_overrides(combat),
        extra_walls=combat_zone_walls(combat),
    )
    if wall is None:
        return None
    wall_id = str(wall.get("id") or "")
    return cover_row("total", [f"wall:{wall_id}" if wall_id else "wall:segment"])


def query_cover_record(
    combat: dict[str, Any],
    target: Mapping[str, Any],
    projected_auras: Iterable[Mapping[str, Any]] = (),
    *,
    distance_fn: Callable[[dict[str, Any], str, str], int],
    initiative_rank_fn: Callable[[dict[str, Any], str], tuple[int, str]],
) -> dict[str, Any]:
    """Pure cover query from explicit combat terrain/zones and projected auras.

    Precedence: declared cover > zone cover > Smite of Protection aura > none.
    Takes pre-built aura snapshots instead of querying actor views, so no
    ``cover -> actor_view -> cover`` recursion cycle can occur.

    Walls are not here on purpose: this query has no observer, and cover from a
    wall is a relation between two creatures.  It is settled one level up, in
    ``CombatEnvironmentMixin._cover_record``, which knows who is looking.
    """

    target_id = str(target.get("actor_id") or "")
    declared = (combat.get("cover") or {}).get(target_id)
    if isinstance(declared, dict):
        # 声明优先：桌子说了"他躲在箱子后面"，任何派生来源都不该悄悄反对。
        source = str(declared.get("source") or "gm")
        return cover_row(str(declared.get("level") or "none"), [f"gm:{source}"])
    # 区域提供的掩护：Nature's Sanctuary 的 Cube 只保护持有者与盟友，
    # 所以受益者由区域自己声明，而不是"在区域里就算"。
    zone_cover = zone_cover_level(combat, target_id, str(target.get("side") or ""))
    if zone_cover != "none":
        # 与 GM 声明同一条路径：区域掩护也直接 return 完整的 cover_row。
        return cover_row(zone_cover, ["zone:sanctuary"])
    empty = cover_row("none")
    if not target_id or str(target.get("side") or "") != "party":
        return empty
    best: dict[str, Any] | None = None
    for row in projected_auras:
        holder_id = str(row["holder_id"])
        meta = (row.get("conditions") or {}).get(SMITE_OF_PROTECTION_CONDITION)
        if not isinstance(meta, dict):
            continue
        # 掩蔽借的是条件自己声明的那道灵光：既不复制半径，也不默认套用
        # 任何一道光环，光环换名或换属性时这里跟着走。
        source_aura = str(meta.get("cover_source_feature_id") or "aura_of_protection")
        if str(row["definition"].id) != source_aura:
            continue
        if distance_fn(combat, holder_id, target_id) > int(row["range_ft"]):
            continue
        armor_class_bonus = int(meta.get("cover_armor_class_bonus", 2) or 0)
        dex_save_bonus = int(meta.get("cover_dex_save_bonus", 2) or 0)
        if armor_class_bonus < 1 and dex_save_bonus < 1:
            continue
        rank = initiative_rank_fn(combat, holder_id)
        if best is None or (armor_class_bonus, dex_save_bonus) > (
            best["armor_class_bonus"], best["dex_save_bonus"]
        ) or (
            (armor_class_bonus, dex_save_bonus)
            == (best["armor_class_bonus"], best["dex_save_bonus"])
            and rank < best["_rank"]
        ):
            best = {
                "armor_class_bonus": armor_class_bonus,
                "dex_save_bonus": dex_save_bonus,
                "sources": [{
                    "feature_id": "smite_of_protection",
                    "source_actor_id": holder_id,
                    "range_ft": int(row["range_ft"]),
                    "source_spell_ref": str(meta.get("source_spell_ref") or ""),
                }],
                "_rank": rank,
            }
    if best is None:
        return empty
    best.pop("_rank", None)
    # 灵光给的是 +2/+5，等级由加值反推：数字仍是它声明的那个，
    # 但下游问"是否处于 ¾ 掩护"时要有等级可答。
    best["level"] = _level_for_bonus(int(best["armor_class_bonus"]))
    return best


def query_cover_save_bonus(
    cover: Mapping[str, Any],
    ability: str,
    *,
    axis: tuple[str, str] = ("horizontal", ""),
) -> dict[str, Any]:
    """Pure Dex-only saving-throw cover bonus projection."""

    if str(ability or "") != "dex" or axis[0] == "ignored":
        return {"bonus": 0, "sources": [], "level": "none"}
    return {
        "bonus": int(cover["dex_save_bonus"]),
        "sources": cover["sources"],
        "level": str(cover.get("level") or "none"),
    }


class CombatEnvironmentMixin:
    __slots__ = ()

    if TYPE_CHECKING:
        # Supplied by the combat engine and its other mixins; no runtime state.
        def _base_actor_view(
            self, instance: Any, combat: dict[str, Any], actor_id: str,
        ) -> dict[str, Any]: ...
        def _party_base_views(
            self, instance: Any, combat: dict[str, Any],
        ) -> list[dict[str, Any]]: ...
        def _distance(self, combat: dict[str, Any], first: str, second: str) -> int: ...
        @staticmethod
        def _feature_character(actor: dict[str, Any]) -> dict[str, Any]: ...
        @staticmethod
        def _position(combat: dict[str, Any], actor_id: str) -> int: ...
        def _divine_sense_projection(
            self, instance: Any, combat: dict[str, Any], viewer_id: str,
        ) -> dict[str, Any]: ...
        catalog: Dnd2024CombatCatalog
        features: Dnd2024ClassFeatureResolver

    def _projected_auras(
        self, instance: Any, combat: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Every base aura a living, conscious party member projects right now."""

        return project_auras(
            self._party_base_views(instance, combat),
            condition_catalog=self.catalog.conditions,
            features=self.features,
            now_minutes=world_minutes(instance),
            feature_character=self._feature_character,
        )

    def _saving_throw_aura_bonus(
        self, instance: Any, combat: dict[str, Any], target: dict[str, Any],
    ) -> dict[str, Any]:
        """The single best saving-throw aura bonus covering the target."""

        target_id = str(target.get("actor_id") or "")
        if not target_id or str(target.get("side") or "") != "party":
            return {"bonus": 0, "sources": []}
        return query_saving_throw_aura_bonus(
            combat,
            target,
            self._projected_auras(instance, combat),
            distance_fn=self._distance,
            initiative_rank_fn=initiative_rank,
        )

    def cover_level(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
    ) -> str:
        """Just the level: what "behind three-quarters cover" rules ask about."""

        side = "enemy" if str(actor_id).startswith("enemy:") else "party"
        row = self._cover_record(
            instance, combat, {"actor_id": str(actor_id), "side": side},
        )
        return str(row.get("level") or "none")

    def obscurement_level(
        self, combat: dict[str, Any], actor_id: str,
    ) -> str:
        """Just the level: "is he in heavy obscurement?" is the question Hide asks."""

        return str(self.obscurement_row(combat, actor_id)["level"])

    def obscurement_row(
        self, combat: dict[str, Any], actor_id: str,
    ) -> dict[str, Any]:
        """The one answer shape: level, its two effects, and where it came from."""

        return query_obscurement_row(combat, actor_id)

    def effective_obscurement(
        self, instance: Any, combat: dict[str, Any], observer_id: str, target_id: str,
    ) -> dict[str, Any]:
        """What the observer actually experiences when looking at the target."""

        row = query_obscurement_row(combat, target_id)
        if row["level"] == "none":
            return {**row, "bypass": ""}
        observer = self._base_actor_view(instance, combat, observer_id)
        return query_effective_obscurement(
            combat,
            target_id,
            observer_senses=observer.get("senses"),
            distance_ft=self._distance(combat, observer_id, target_id),
        )

    def _zone_cover_level(
        self, combat: dict[str, Any], actor_id: str, side: str,
    ) -> str:
        """The best Half Cover an area gives this creature right now."""

        return zone_cover_level(combat, actor_id, side)

    def _cover_record(
        self, instance: Any, combat: dict[str, Any], target: dict[str, Any],
        *, observer_id: str = "",
    ) -> dict[str, Any]:
        """The best cover this creature has right now.

        ``observer_id`` is who is looking.  Cover is directional, so a caller
        that knows who is attacking passes it and hears about walls; a caller
        that does not (``cover_level``, the Hide precondition) keeps the
        declared/zone/aura answers it has always had.

        Precedence: wall geometry > declared cover > zone cover > Smite of
        Protection aura > none.  A wall outranks a declaration on purpose: the
        declaration branch below says no *derived* source may quietly overrule
        the table, and a wall is not derived, it is the map.  A GM who wants a
        wall-hidden target to be attackable opens the door or moves the wall --
        declaring half cover is not a way to shoot through stone.
        """

        target_id = str(target.get("actor_id") or "")
        side = str(target.get("side") or "")
        wall = wall_cover_row(combat, observer_id, target_id)
        if wall is not None:
            # Total is the top of the ladder: nothing below it can improve the
            # answer, so the auras are not even projected.
            return wall
        declared = (combat.get("cover") or {}).get(target_id)
        needs_auras = (
            not isinstance(declared, dict)
            and zone_cover_level(combat, target_id, side) == "none"
            and bool(target_id)
            and side == "party"
        )
        auras = self._projected_auras(instance, combat) if needs_auras else ()
        return query_cover_record(
            combat,
            target,
            auras,
            distance_fn=self._distance,
            initiative_rank_fn=initiative_rank,
        )

    def _cover_save_bonus(
        self, instance: Any, combat: dict[str, Any], target: dict[str, Any],
        ability: str, *, axis: tuple[str, str] = ("horizontal", ""),
        observer_id: str = "",
    ) -> dict[str, Any]:
        """Cover's contribution to one saving throw, which is Dex-only."""

        if str(ability or "") != "dex" or axis[0] == "ignored":
            return {"bonus": 0, "sources": [], "level": "none"}
        return query_cover_save_bonus(
            self._cover_record(instance, combat, target, observer_id=observer_id),
            ability,
            axis=axis,
        )

    def _attach_tremorsense_targets(
        self, instance: Any, combat: dict[str, Any], view: dict[str, Any],
    ) -> None:
        """Add the ``tremorsense_targets`` hint only while Tremorsense is live."""

        senses = view.get("senses")
        if not isinstance(senses, list):
            return
        if not any(
            isinstance(row, Mapping) and str(row.get("code") or "") == "tremorsense"
            for row in senses
        ):
            return
        # 定位只是投影提示：列出 GM 确认为同处石面的生物（含隐形），
        # 不改变 Invisible 的攻击修正或任何目标选择规则。
        view["tremorsense_targets"] = self._tremorsense_targets(
            instance,
            combat,
            str(view.get("actor_id") or ""),
            senses,
            observer_conditions=view.get("conditions"),
        )

    def _tremorsense_targets(
        self,
        instance: Any,
        combat: dict[str, Any],
        actor_id: str,
        senses: Iterable[Mapping[str, Any]],
        *,
        observer_conditions: Mapping[str, Any] | None = None,
    ) -> list[str]:
        """Creatures the GM's surface facts let a Tremorsense observer pinpoint.

        Projection only: Tremorsense locates a creature without seeing it, so
        the list never feeds attack modifiers, target selection, or hiding.
        Both ends must be declared on a stone surface by the GM and have a
        placed position; an unconscious or dead observer pinpoints nobody, and
        dead or defeated targets are omitted (fail closed).
        """

        conditions = (
            observer_conditions
            if isinstance(observer_conditions, Mapping)
            else _raw_actor_conditions(instance, combat, actor_id)
        )
        if "dead" in conditions or "unconscious" in conditions:
            return []
        range_ft = 0
        for row in senses:
            if str(row.get("code") or "") == "tremorsense":
                range_ft = max(range_ft, int(row.get("range_ft", 0) or 0))
        if range_ft <= 0 or declared_surface(combat, actor_id) != "stone":
            return []
        positions = (
            combat.get("spatial_position") if is_grid(combat)
            else combat.get("positions")
        )
        positions = positions if isinstance(positions, Mapping) else {}
        if actor_id not in positions:
            return []
        targets: list[str] = []
        for other_id in self._surface_candidates(instance, combat):
            if other_id == actor_id or other_id not in positions:
                continue
            if _target_is_dead(instance, combat, other_id):
                continue
            if declared_surface(combat, other_id) != "stone":
                continue
            try:
                distance = self._distance(combat, actor_id, other_id)
            except CombatIntentError:
                continue
            if distance <= range_ft:
                targets.append(other_id)
        return targets

    def _surface_candidates(
        self, instance: Any, combat: dict[str, Any],
    ) -> list[str]:
        """Every combat actor that ``combat.set_surface`` can declare a surface for."""

        ids = [player_actor(uid) for uid in instance.players]
        ids.extend(
            enemy_actor(enemy_id)
            for enemy_id in (combat.get("enemies") or {})
        )
        return [actor_id for actor_id in ids if actor_id]

    def _tremorsense_projection(
        self, instance: Any, combat: dict[str, Any],
        *, viewer_id: str, viewer_is_gm: bool,
    ) -> dict[str, list[str]]:
        """Tremorsense pinpoints visible to this viewer (holder and GM only).

        Like Divine Sense, pinpointing is private knowledge: another seated
        player must never learn where an invisible creature stands through a
        teammate's Stonecunning.  The GM sees every active Tremorsense holder's
        pinpoints keyed by ``actor_id``; a non-GM player sees at most their own
        character's entry.
        """

        if viewer_is_gm:
            candidate_ids = self._surface_candidates(instance, combat)
        elif viewer_id:
            candidate_ids = [player_actor(str(viewer_id))]
        else:
            return {}
        projected: dict[str, list[str]] = {}
        for actor_id in candidate_ids:
            try:
                view = self._base_actor_view(instance, combat, actor_id)
            except CombatIntentError:
                continue
            senses = view.get("senses")
            if not isinstance(senses, list) or not any(
                isinstance(row, Mapping)
                and str(row.get("code") or "") == "tremorsense"
                for row in senses
            ):
                continue
            projected[actor_id] = self._tremorsense_targets(
                instance, combat, actor_id, senses,
                observer_conditions=view.get("conditions"),
            )
        return projected

    def _private_senses_projection(
        self, instance: Any, combat: dict[str, Any],
        *, viewer_id: str, viewer_is_gm: bool,
    ) -> dict[str, Any]:
        """Viewer-scoped private sense projections (Divine Sense + Tremorsense)."""

        senses = self._divine_sense_projection(instance, combat, viewer_id)
        tremorsense = self._tremorsense_projection(
            instance, combat, viewer_id=viewer_id, viewer_is_gm=viewer_is_gm,
        )
        if tremorsense:
            senses = {**senses, "tremorsense_targets": tremorsense}
        return senses

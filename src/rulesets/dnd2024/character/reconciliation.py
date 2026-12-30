"""Re-derive D&D 2024 canonical mechanics from live character state.

Authority runs one way only::

    character_sheet.equipment      <- 当前实际穿戴（live authority）
    character_sheet.inventory      <- 当前持有但未穿戴
    ruleset_character.equipment.item_refs
                                   <- 上面两者的 Ruleset Projection，不是第三份事实

``equipment.item_grants`` stays what it always was: character creation
provenance.  It records what a class/background package once handed out and is
never rewritten here, so selling or dropping starter gear can not be undone by
a later projection.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from copy import deepcopy
from typing import Any

from .attunement import (
    attuned_refs, attuned_targets, attunement_capacity,
    attunement_requirement_text, attunement_state_for_projection,
    normalise_attunement_requirement, pending_attunement_refs,
)
from .item_targets import (
    ItemTargetError, ensure_live_item_ids, equipped_item_refs,
    split_target,
    legacy_item_state_conflicts, migrate_legacy_item_state,
    mint_canonical_instance, owned_item_instances, project_equipped_items,
    split_instance_scoped_stacks, sync_item_instance_counter, target_for_instance,
)
from .pact_weapon import (
    attach_conjured_pact_weapon, clear_pact_weapon, pact_weapon_instance,
    pact_weapon_ref,
)
from .permanent_modifiers import permanent_modifier_projection
from .derivation import (
    derive_armor_class_parts,
    derive_armor_training_state,
    derive_movement_profile,
    derive_speed,
    rederive_skill_values,
)
from .primitives import ABILITY_IDS, derived_save, ref_id as _ref_id
from .carrying import carrying_state
from .species_resources import sync_species_resources
from .species_rules import SpeciesTraitResolver
from src.rulesets.dnd2024.features import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.features.resources import effective_character_size
from src.rulesets.dnd2024.items.charges import initialize_item_state
from src.rulesets.dnd2024.items.composition import (
    is_enchantment_layer,
    normalize_base_item_ref,
    resolve_item,
)

logger = logging.getLogger("trpg")

_MAX_OPERATION_LOG = 32


class _FailClosedProjection(Exception):
    """Internal signal: required rule inputs are missing; undo and return None."""


def _restore_mapping_snapshot(
    target: dict[str, Any], snapshot: Mapping[str, Any],
) -> None:
    """Restore ``target`` to ``snapshot`` in place.

    Nested dicts and lists are restored through the existing objects so a
    caller holding a reference (``canonical = sheet["ruleset_character"]``)
    still sees the restored value.
    """

    for key in list(target.keys()):
        if key not in snapshot:
            target.pop(key, None)
    for key, value in snapshot.items():
        current = target.get(key)
        if isinstance(current, dict) and isinstance(value, Mapping):
            _restore_mapping_snapshot(current, value)
        elif isinstance(current, list) and isinstance(value, list):
            current[:] = deepcopy(value)
        else:
            target[key] = deepcopy(value)

# 参与 canonical 装备投影的物品类型。其余（消耗品、工具包、箭矢…）留在 live
# inventory，不进入规则投影。
_PROJECTED_ITEM_TYPES = frozenset({
    "weapon", "armor", "shield", "focus",
    # 戒指与奇物没有自己的装备槽，但它们"穿在身上"这件事和武器护甲一样
    # 需要被投影：``worn_effects`` 的唯一输入就是 ``equipment_refs``，漏掉
    # 这两个类型会让写满 ``worn`` 的物品永远不生效。
    "ring", "wondrous",
    # 法杖同理（IT-15）：Staff of Power 的持握 AC / 豁免 / 法术攻击加值、
    # Staff of the Magi 的持握加值都写在 ``worn`` 上，不投影就全是死数据。
    "staff",
})

# 圣洁武器的绑定状态直接挂在 canonical 上（战斗只读这一个键）。装备协调是
# 唯一知道"这件物品还在不在身上"的地方，因此"脱手即结束"也在这里做，而不是
# 等下一次战斗回合去猜。
SACRED_WEAPON_CONDITION = "sacred_weapon"


def _end_dropped_weapon_bindings(
    canonical: Mapping[str, Any], equipped_items: Sequence[Mapping[str, Any]],
    carried_refs: Sequence[str] = (),
) -> list[str]:
    """End every weapon bond whose weapon is no longer carried.

    The bond names one equipped instance target.  Once that instance leaves
    ``equipment.items`` the feature is over, and picking the weapon back up does
    not restore it -- so this deletes rather than suspends.  A legacy bare
    ref binding is carried only while exactly one equipped instance matches.
    A bond with no ref recorded (older state, hand-written sheet) is ended as
    well: an unfalsifiable bond would keep granting a bonus to a weapon nobody
    can identify.
    """

    conditions = canonical.get("conditions")
    if not isinstance(conditions, dict):
        return []
    meta = conditions.get(SACRED_WEAPON_CONDITION)
    if not isinstance(meta, dict):
        return []
    items = list(equipped_items)
    if not items and carried_refs:
        items = [
            {"instance_id": "", "item_ref": str(ref)} for ref in carried_refs
        ]
    targets = {
        target_for_instance(str(entry.get("item_ref") or ""), entry.get("instance_id"))
        for entry in items
    }
    instance_ids = {
        str(entry.get("instance_id") or "")
        for entry in items if entry.get("instance_id")
    }
    base_counts: dict[str, int] = {}
    for entry in items:
        base = str(entry.get("item_ref") or "")
        base_counts[base] = base_counts.get(base, 0) + 1
    weapon_ref = str(meta.get("weapon_ref") or "")
    if weapon_ref:
        if "@" in weapon_ref:
            _base, instance_id = weapon_ref.split("@", 1)
            if weapon_ref in targets or instance_id in instance_ids:
                return []
        elif base_counts.get(weapon_ref, 0) == 1:
            return []
    conditions.pop(SACRED_WEAPON_CONDITION, None)
    return [weapon_ref or SACRED_WEAPON_CONDITION]

def _end_dropped_pact_weapon(
    canonical: Mapping[str, Any], equipped_items: Sequence[Mapping[str, Any]],
    carried_refs: Sequence[str] = (),
) -> str:
    """Drop the pact weapon bond once its instance is no longer equipped.

    Sold, dropped, transferred and simply unequipped all converge on one fact:
    the bound instance left ``equipment.items``.  Picking the weapon back up
    does not restore the bond -- the SRD restores it only through the feature's
    Bonus Action -- so this deletes rather than suspends.
    """

    if not isinstance(canonical, dict):
        return ""
    ref = pact_weapon_ref(canonical)
    if not ref:
        return ""
    instance_id = pact_weapon_instance(canonical)
    items = list(equipped_items)
    if instance_id:
        carried = any(
            str(entry.get("instance_id") or "") == instance_id
            and str(entry.get("item_ref") or "") == ref
            for entry in items
        )
    elif items:
        carried = sum(
            1 for entry in items if str(entry.get("item_ref") or "") == ref
        ) == 1
    else:
        carried = ref in {str(row) for row in carried_refs}
    if carried:
        return ""
    clear_pact_weapon(canonical)
    return ref


# Ruleset item type -> generic equipment slot.
#
# The generic layer owns the slot vocabulary but cannot know what a ruleset item
# is: with no item definition to consult it drops every non-weapon into "body",
# so putting on a shield or a holy symbol would evict the armor.  Mapping the
# ruleset's own item types onto generic slots keeps that knowledge where it
# belongs -- the specific layer depends on the generic vocabulary, never the
# other way round.  Armor deliberately keeps the historical "body" slot so
# existing saves need no migration.
_GENERIC_SLOTS = {
    "weapon": "main_hand",
    "armor": "body",
    "shield": "off_hand",
    "focus": "accessory",
    # 不注解 slot 的后果不是"没有槽位"，而是 generic 层把非武器一律落到
    # ``body``，挤掉真正的身体护甲。``accessory`` 是已存在的槽位名
    # （``commands/state_items.EQUIPMENT_SLOTS``），不新增槽位概念。
    "ring": "accessory",
    "wondrous": "accessory",
    # 法杖与法器一样"持握"而非"穿戴"；通用槽模型表达不了两只手，落到
    # ``accessory`` 才不会挤掉主手武器，而 worn / 攻击档案只看是否装备。
    "staff": "accessory",
}


# Fields play owns, and a lifecycle re-projection must therefore never rebuild.
#
# The list is an explicit allow-list rather than "everything except resources":
# HP, hit dice and spell slots are ruleset-owned precisely because rest, combat
# and advancement are supposed to move them.  Getting that backwards would make
# a long rest fail to heal.
LIVE_OWNED_FIELDS: tuple[str, ...] = (
    "inventory", "equipment", "key_items", "currency", "gold",
)


def merge_live_character_projection(
    current: Mapping[str, Any], projected: Mapping[str, Any],
) -> dict[str, Any]:
    """Re-project a character without rolling back what play has changed.

    ``project_legacy`` rebuilds the whole legacy sheet from the creation
    packages.  That is right when a character is created or imported, and wrong
    for one that has been played: a rest or a level up would hand back the
    starter kit, resurrect sold gear and refill the purse.

    Live-owned fields are taken from ``current``; everything else comes from
    the fresh projection.
    """

    merged = dict(projected)
    for field in LIVE_OWNED_FIELDS:
        if field in current:
            merged[field] = deepcopy(current[field])
    return merged


def _base_speed(canonical: Mapping[str, Any], bundle: Any) -> int:
    """The species Speed the derived value starts from, or 0 when unknown.

    A legacy sheet may lack ``sources.species_ref``; reporting 0 lets the caller
    keep the stored value instead of rewriting it to a guessed one.
    """

    species_ref = str(
        (canonical.get("sources") or {}).get("species_ref") or ""
    ).removeprefix("species:")
    if not species_ref:
        return 0
    species = bundle.get("species", species_ref) or {}
    value = species.get("speed")
    return int(value) if isinstance(value, int) and not isinstance(value, bool) else 0


def _normalized(text: Any) -> str:
    return str(text or "").strip().casefold()


def _resolve_base_speed(
    canonical: Mapping[str, Any],
    derived: Mapping[str, Any],
    bundle: Any,
) -> int:
    """The Speed a derived value is recomputed from, or 0 when unknowable.

    ``_base_speed`` answers 0 for a legacy sheet that lost
    ``sources.species_ref``.  Such a sheet keeps a private ``speed_base`` marker
    after its first reconciliation so the already-derived speed is never fed
    back into the formula as a new base value.

    Before this marker exists, the stored value is the only remaining candidate:
    old saves held the species value in ``derived.speed`` before the penalty and
    feature bonus moved into ``derive_speed``.
    """

    stored_base = derived.get("speed_base")
    if isinstance(stored_base, int) and not isinstance(stored_base, bool) and stored_base > 0:
        base = stored_base
    else:
        base = _base_speed(canonical, bundle)
        if base <= 0:
            stored = derived.get("speed")
            base = (
                stored
                if isinstance(stored, int) and not isinstance(stored, bool)
                else 0
            )
    if base <= 0:
        return 0
    # S2：有效基础速度取原值与激活 `speed_set` 的最大值，再进唯一公式。
    return SpeciesTraitResolver(bundle).base_speed(canonical, base)


def build_item_identity_index(bundles: Iterable[Any]) -> dict[str, str]:
    """Map every display name the ruleset ships, in every locale, to an item id.

    Locale never participates in rule authority: 锁子甲 / Chain Mail both have
    to land on ``item:chain_mail``.  The index is built from the bundle's own
    localized item definitions, so it stays correct when content is translated
    or renamed -- unlike a hand-maintained table of strings.
    """

    index: dict[str, str] = {}
    for bundle in bundles:
        for item in bundle.list("item"):
            item_id = str(item.get("id") or "")
            if not item_id:
                continue
            index.setdefault(_normalized(item_id), item_id)
            name = _normalized(item.get("name"))
            if name:
                index.setdefault(name, item_id)
        derived_getter = getattr(bundle, "derived", None)
        if callable(derived_getter):
            base_names = derived_getter("dnd2024.base_item_names", dict)
            if isinstance(base_names, Mapping):
                for item_id, base_name in base_names.items():
                    norm_base = _normalized(base_name)
                    if norm_base and item_id:
                        index.setdefault(norm_base, str(item_id))
    return index


def _compat_alias_index(known_ids: frozenset[str]) -> dict[str, str]:
    """Legacy display-name aliases, kept strictly as an old-save compat path.

    These cover locales the bundle does not ship content for (ja) and older
    hand-written names.  Only aliases that resolve to an item the ruleset
    actually defines are accepted, so the table can never invent mechanics.
    """

    from src.engine.item_names import item_name_aliases

    return {
        _normalized(alias): item_key
        for alias, item_key in item_name_aliases().items()
        if item_key in known_ids
    }


def character_worn_effects(
    canonical: Mapping[str, Any], item_refs: Sequence[str], bundle: Any,
) -> Any:
    """Passive worn effects for one canonical record (one call site)."""

    # 函数内 import：``items.worn`` 反向依赖 ``character.attunement``，
    # 模块级 import 会把本模块拉进架构审计的 import cycle（IT-1 同一手法）。
    from src.rulesets.dnd2024.items.worn import worn_effects

    return worn_effects(
        {
            "equipment_refs": list(item_refs),
            "attuned_refs": sorted(attuned_refs(canonical)),
        },
        bundle,
    )


def effective_ability_scores(
    canonical: Mapping[str, Any], item_refs: Sequence[str], bundle: Any,
) -> dict[str, Any]:
    """Ability scores after worn set-ability items and timed conditions.

    Shared by both reconciliation paths and the GM-adjustment refresh so a
    strength belt or potion cannot be silently dropped from derived numbers
    (carrying, AC, saves) just because a caller forgot the worn projection.
    """

    abilities = canonical.get("abilities")
    if not isinstance(abilities, Mapping):
        return {}
    from src.rulesets.dnd2024.items.worn import (
        bundle_condition_caps,
        condition_set_ability,
        effective_abilities,
    )

    worn = character_worn_effects(canonical, item_refs, bundle)
    # 静态穿戴（护手/力量腰带设值、矮人腰带的属性加值带上限）与限时
    # 条件（力量药水）走同一个属性求值函数；条件 meta 从 canonical 读，
    # 与战斗视图同一份事实。条件属性上限（如 wish_weakness 的力量 3）最后压顶。
    return effective_abilities(
        effective_abilities(abilities, worn.set_ability, worn.ability_bonus),
        condition_set_ability(canonical.get("conditions")),
        ability_caps=bundle_condition_caps(bundle, canonical.get("conditions")),
    )


class Dnd2024CharacterStateReconciler:
    """Project live equipment onto canonical D&D 2024 mechanics.

    Idempotent by construction: it compares the freshly derived projection with
    what the character already carries and writes nothing -- no canonical
    change, no revision bump, no operation log entry -- when they agree.
    """

    def __init__(self, bundle: Any, *, locale_bundles: Sequence[Any] = ()) -> None:
        self.bundle = bundle
        self._names = build_item_identity_index(locale_bundles or (bundle,))
        self._known_ids = frozenset(
            str(item.get("id") or "") for item in bundle.list("item")
        )
        self._aliases = _compat_alias_index(self._known_ids)

    # ------------------------------------------------------------------
    # canonical identity resolution
    # ------------------------------------------------------------------

    def _resolve_item_id(self, row: Mapping[str, Any]) -> str:
        """Resolve one live equipment row to a canonical item id.

        Priority is fixed by contract: an explicit ``item_ref`` wins, then the
        generic layer's ``item_key``, and only then -- as an old-save compat
        path -- the display name.  A localized name is never allowed to be the
        lasting identity; see :meth:`reconcile`, which writes the resolved
        ``item_ref`` back onto the row so the name is not consulted again.
        """

        raw_ref = str(row.get("item_ref") or "")
        if raw_ref:
            item_id = _ref_id(raw_ref, "item")
            if item_id in self._known_ids:
                return item_id

        item_key = str(row.get("item_key") or "")
        if item_key and item_key in self._known_ids:
            return item_key

        name = _normalized(row.get("name"))
        if not name:
            return ""
        return self._names.get(name) or self._aliases.get(name, "")

    def _equipped_conflict_entries(
        self, equipment: Sequence[Any],
    ) -> list[dict[str, Any]]:
        """Equipped rows with copy counts, used by the legacy-state precheck."""

        entries: list[dict[str, Any]] = []
        for row in equipment:
            if not isinstance(row, dict):
                continue
            item_id = self._resolve_item_id(row)
            if not item_id:
                continue
            item = self.bundle.get("item", item_id) or {}
            if item.get("item_type") not in _PROJECTED_ITEM_TYPES:
                continue
            raw_qty = row.get("qty", 1)
            qty = raw_qty if isinstance(raw_qty, int) and not isinstance(raw_qty, bool) else 1
            entries.append({
                "instance_id": str(row.get("instance_id") or ""),
                "item_ref": f"item:{item_id}",
                "slot": str(row.get("slot") or ""),
                "qty": max(1, qty),
            })
        return entries

    def _project_equipped_items(
        self, equipment: Sequence[Any], warnings: list[str],
    ) -> list[dict[str, Any]]:
        """Return the canonical equipped instance rows for what is worn."""

        entries: list[dict[str, Any]] = []
        for row in equipment:
            if not isinstance(row, dict):
                continue
            item_id = self._resolve_item_id(row)
            if not item_id:
                # §64：解析不出规则身份时只记录警告并忽略其专业规则效果，
                # 绝不猜一个最像的物品，更不能因此删除玩家的装备。
                warnings.append(f"unresolved live equipment: {row.get('name')!r}")
                continue
            item = self.bundle.get("item", item_id) or {}
            if item.get("item_type") in _PROJECTED_ITEM_TYPES:
                entry = {
                    "instance_id": str(row.get("instance_id") or ""),
                    "item_ref": f"item:{item_id}",
                    "slot": str(row.get("slot") or ""),
                }
                base_ref = normalize_base_item_ref(row.get("base_item_ref"))
                if base_ref and (
                    is_enchantment_layer(item)
                    and resolve_item(self.bundle, f"item:{item_id}", base_ref) is not None
                ):
                    entry["base_item_ref"] = base_ref
                elif base_ref:
                    warnings.append(
                        f"enchantment base item ignored: {row.get('name')!r}"
                    )
                entries.append(entry)
        return project_equipped_items(entries)

    def _annotate_live_rows(self, rows: Iterable[Any]) -> None:
        """Write canonical identity and placement onto live rows in place.

        Purchased or looted rows arrive carrying only a display name, so the
        generic layer has nothing to place them by.  Filling in ``item_ref``,
        ``type`` and ``slot`` here means a later equip lands in the right slot
        without the generic layer ever learning a D&D rule, and the localized
        name is never consulted again for this row.

        Identity and placement are *technical* metadata derived from the ruleset
        item definition, so a value that contradicts the definition is repaired
        rather than preserved: a save written back when the generic layer had to
        guess placed a shield at ``armor/body``, and keeping that guess would
        evict the real body armor forever.  Player-owned metadata (``name``,
        ``effect``, ``quality``, ``qty``, custom descriptions) is never touched.
        """

        for row in rows:
            if not isinstance(row, dict):
                continue
            self._annotate_row(row)

    def _annotate_row(self, row: dict[str, Any]) -> bool:
        """Annotate one live row in place; return whether anything changed."""

        item_id = self._resolve_item_id(row)
        if not item_id:
            return False
        item = self.bundle.get("item", item_id) or {}
        item_type = str(item.get("item_type") or "")
        slot = _GENERIC_SLOTS.get(item_type, "")
        changed = False
        # 通用附魔层的实例身份：基础物品引用是实例数据（不是定义字段），
        # 合法时保留规范化值；普通物品或解析不出的基座不得留在行上。
        base_ref = normalize_base_item_ref(row.get("base_item_ref"))
        if base_ref and (
            is_enchantment_layer(item)
            and resolve_item(self.bundle, f"item:{item_id}", base_ref) is not None
        ):
            if row.get("base_item_ref") != base_ref:
                row["base_item_ref"] = base_ref
                changed = True
        elif row.get("base_item_ref"):
            row.pop("base_item_ref", None)
            changed = True
        if row.get("item_ref") != f"item:{item_id}":
            row["item_ref"] = f"item:{item_id}"
            changed = True
        if row.get("item_key") != item_id:
            row["item_key"] = item_id
            changed = True
        # 技术 metadata：以规则定义为准，冲突值直接修正。
        if item_type and row.get("type") != item_type:
            row["type"] = item_type
            changed = True
        if slot and str(row.get("slot") or "") != slot:
            row["slot"] = slot
            changed = True
        rarity = str(item.get("rarity") or "none")
        if row.get("rarity") != rarity:
            row["rarity"] = rarity
            changed = True
        requires_attunement = bool(item.get("requires_attunement", False))
        if row.get("requires_attunement") is not requires_attunement:
            row["requires_attunement"] = requires_attunement
            changed = True
        requirement = normalise_attunement_requirement(item)
        if requirement is None:
            for stale_key in ("attunement_requirement", "attunement_requirement_text"):
                if stale_key in row:
                    row.pop(stale_key, None)
                    changed = True
        else:
            if row.get("attunement_requirement") != requirement:
                row["attunement_requirement"] = requirement
                changed = True
            requirement_text = attunement_requirement_text(self.bundle, requirement)
            if row.get("attunement_requirement_text") != requirement_text:
                row["attunement_requirement_text"] = requirement_text
                changed = True
        return changed

    def prepare_owned_rows(
        self, sheet: dict[str, Any], item_names: Iterable[str] = (),
    ) -> list[str]:
        """Canonicalize owned rows *before* the generic layer equips them.

        The generic equip resolves a target slot from the row it is given: with
        no ruleset metadata a non-weapon falls back to ``body`` and evicts the
        armor actually worn.  Running this first means the row already carries
        ``item_ref`` / ``type`` / ``slot`` when that decision is made, so the
        ruleset's knowledge is applied by the ruleset, and the generic layer
        still learns nothing about D&D.

        ``item_names`` limits the work to the rows this mutation will touch;
        an empty iterable means every row.  Returns the canonical ids that were
        (re-)established on rows whose identity resolved.
        """

        canonical = sheet.get("ruleset_character")
        ensure_live_item_ids(sheet)
        owned = owned_item_instances(
            sheet, canonical if isinstance(canonical, dict) else None,
        )
        legacy_item_state_conflicts(
            canonical if isinstance(canonical, dict) else {}, owned,
            [
                {"instance_id": str(row.get("instance_id") or ""),
                 "item_ref": f"item:{self._resolve_item_id(row) or ''}",
                 "slot": str(row.get("slot") or ""),
                 "qty": 1}
                for field in ("equipment",)
                for row in (sheet.get(field) or [])
                if isinstance(row, dict) and self._resolve_item_id(row)
                and (self.bundle.get("item", self._resolve_item_id(row)) or {}).get(
                    "item_type"
                ) in _PROJECTED_ITEM_TYPES
            ],
        )
        split_instance_scoped_stacks(sheet, self.bundle)
        wanted = {
            _normalized(name) for name in item_names if _normalized(name)
        }
        prepared: list[str] = []
        for field in ("equipment", "inventory"):
            rows = sheet.get(field)
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                if wanted and _normalized(row.get("name")) not in wanted:
                    continue
                item_id = self._resolve_item_id(row)
                if not item_id:
                    continue
                before = (
                    row.get("item_ref"), row.get("item_key"),
                    row.get("type"), row.get("slot"), row.get("base_item_ref"),
                )
                self._annotate_row(row)
                after = (
                    row.get("item_ref"), row.get("item_key"),
                    row.get("type"), row.get("slot"), row.get("base_item_ref"),
                )
                if after != before or not wanted:
                    prepared.append(item_id)
        return list(dict.fromkeys(prepared))

    # ------------------------------------------------------------------
    # reconciliation
    # ------------------------------------------------------------------

    def _armor_rules(
        self,
        canonical: dict[str, Any],
        item_refs: Sequence[str],
        warnings: list[str],
        equipped_items: Sequence[Mapping[str, Any]] = (),
    ) -> dict[str, Any] | None:
        """Derive both armor consequences from one set of canonical facts.

        Shared by the live-equipment path and the canonical-only path so the AC
        formula and the training formula can never drift apart.  Missing rule
        inputs return ``None`` (fail closed): an absent proficiency list must
        never be read as "trained in everything".
        """

        abilities = canonical.get("abilities")
        if not isinstance(abilities, dict) or not {"str", "dex"}.issubset(abilities):
            warnings.append(
                "canonical abilities are unavailable; armor rules not re-derived"
            )
            return None
        armor_category_refs = (
            (canonical.get("proficiencies") or {}).get("armor_category_refs")
        )
        if not isinstance(armor_category_refs, list):
            warnings.append(
                "canonical armor proficiencies are unavailable; armor rules not re-derived"
            )
            return None
        features = Dnd2024ClassFeatureResolver(self.bundle)
        bound = sorted(attuned_refs(canonical))
        bound_targets = sorted(attuned_targets(canonical))
        feat_state = canonical.get("features")
        owned_feats = feat_state.get("feat_refs") if isinstance(feat_state, dict) else ()
        # 属性设定是"装备经由属性间接影响派生"的入口：先算出穿戴后的属性，
        # 之后每一项派生都用它，而不是 canonical 原值。GM 调整刷新载重也
        # 读同一个 helper，避免只按基础力量重算而把护手/药水加成洗掉。
        worn = character_worn_effects(canonical, item_refs, self.bundle)
        effective = effective_ability_scores(canonical, item_refs, self.bundle)
        # 装备实例条目（带通用附魔层的 base_item_ref）优先于去重的 ref 视图：
        # 同款层的两件不同基座不能塌成同一个 ref。
        equipped = list(equipped_items or ()) or list(item_refs)
        armor_training = derive_armor_training_state(
            effective, equipped, armor_category_refs, self.bundle,
        )
        armor_parts = derive_armor_class_parts(
            effective, equipped, self.bundle,
            armor_category_refs=armor_category_refs, warnings=warnings,
            unarmored_ability_bonuses=features.unarmored_ac_bonus_abilities(canonical),
            attuned_refs=bound,
            feat_refs=owned_feats if isinstance(owned_feats, list) else (),
        )
        armor_class = armor_parts["total"]
        unarmored_ac_bonus = armor_parts["unarmored_ac_bonus"]
        # 依赖属性的三项派生。算不出就返回 ``None``（调用方跳过），绝不用 0
        # 顶替：把"缺熟练表"读成"豁免 +0"比不更新更难查。
        proficiencies = canonical.get("proficiencies")
        proficiencies = proficiencies if isinstance(proficiencies, dict) else {}
        derived_state = canonical.get("derived")
        derived_state = derived_state if isinstance(derived_state, dict) else {}
        bonus = derived_state.get("proficiency_bonus")
        save_refs = proficiencies.get("saving_throw_refs")
        skill_parts = proficiencies.get("skill_parts")
        attributes_ready = all(
            isinstance(effective.get(ability), int)
            and not isinstance(effective.get(ability), bool)
            for ability in ABILITY_IDS
        )
        saving_throws: dict[str, int] | None = None
        if (
            attributes_ready
            and isinstance(save_refs, list)
            and isinstance(bonus, int) and not isinstance(bonus, bool) and bonus > 0
        ):
            proficient = {ref for ref in save_refs if isinstance(ref, str)}
            saving_throws = {
                ability: derived_save(
                    int(effective[ability]),
                    proficiency_bonus=bonus,
                    proficient=f"ability:{ability}" in proficient,
                )
                for ability in ABILITY_IDS
            }
        skill_values: dict[str, int] | None = None
        passive_perception: int | None = None
        if attributes_ready and isinstance(skill_parts, dict) and skill_parts:
            skill_values = rederive_skill_values(skill_parts, effective)
            perception = skill_values.get("perception")
            if isinstance(perception, int) and not isinstance(perception, bool):
                passive_perception = 10 + perception + int(worn.ability_check_bonus or 0)
        return {
            "abilities": effective,
            "armor_training": armor_training,
            "armor_class": armor_class,
            "unarmored_ac_bonus": unarmored_ac_bonus,
            "saving_throws": saving_throws,
            "skill_values": skill_values,
            "passive_perception": passive_perception,
            "attunement_slots": attunement_capacity(canonical, features),
            "attuned_refs": bound,
            "attuned_targets": bound_targets,
            "attunement_pending": pending_attunement_refs(
                equipped_items or list(item_refs), self.bundle, bound_targets,
            ),
            "worn_speed_grants": worn.speed_grants,
        }

    def reconcile(
        self, sheet: dict[str, Any], changed_domains: frozenset[str] = frozenset(),
    ) -> dict[str, Any] | None:
        """Re-derive the projection from ``sheet``; return a summary or ``None``.

        ``None`` means the projection was already current (or could not be
        derived because required rule inputs are missing) and the sheet is
        untouched.  An exception -- an ambiguous legacy migration above all --
        also leaves the sheet exactly as it was before the call.

        ``changed_domains`` is only a hint about which live facts moved; the
        authoritative values are re-read from the sheet here.
        """

        if not isinstance(sheet, dict) or not isinstance(
            sheet.get("ruleset_character"), dict,
        ):
            return None
        snapshot = deepcopy(sheet)
        try:
            return self._reconcile_projection(sheet, changed_domains)
        except _FailClosedProjection:
            _restore_mapping_snapshot(sheet, snapshot)
            return None
        except Exception:
            _restore_mapping_snapshot(sheet, snapshot)
            raise

    def _reconcile_projection(
        self, sheet: dict[str, Any], changed_domains: frozenset[str] = frozenset(),
    ) -> dict[str, Any] | None:
        canonical = sheet.get("ruleset_character")
        if not isinstance(canonical, dict):
            return None
        equipment = sheet.get("equipment")
        if not isinstance(equipment, list):
            equipment = []

        inventory = sheet.get("inventory")
        if not isinstance(inventory, list):
            inventory = []

        warnings: list[str] = []
        # §42：解析成功就把 canonical identity 补齐到 live metadata。背包行也要
        # 标注，否则刚买来的盾牌在装备时仍然没有槽位信息可用。
        self._annotate_live_rows(equipment)
        self._annotate_live_rows(inventory)
        ensure_live_item_ids(sheet)
        owned_before = owned_item_instances(sheet, canonical)
        legacy_item_state_conflicts(
            canonical, owned_before, self._equipped_conflict_entries(equipment),
        )
        split_instance_scoped_stacks(sheet, self.bundle)
        # 两侧各铸各的号：live 行用 sheet 顶层计数器（含上一步拆堆新铸的），
        # 规则集生成实例（conjured 契约刃）用 canonical 根计数器；对不齐就会
        # 铸出撞号的 inst。
        sync_item_instance_counter(sheet, canonical)
        sync_item_instance_counter(canonical, sheet)
        owned_after = owned_item_instances(sheet, canonical)
        items = self._project_equipped_items(equipment, warnings)
        # conjured 契约刃没有 live 行：从 canonical 绑定补回投影，否则本次
        # reconcile 会把自己的绑定判成"脱手"并清掉。
        items = attach_conjured_pact_weapon(canonical, items)
        canonical_equipment = canonical.setdefault("equipment", {})
        original_items = canonical_equipment.get("items")
        previous_items = deepcopy(original_items)
        # Feature prerequisites (Unarmored Movement / Unarmored Defense) read
        # canonical equipment through ``equipment.items`` first, so the new
        # projection must be visible before deriving the rules.  Any failure
        # below restores the snapshot taken in ``reconcile``.
        canonical_equipment["items"] = items
        migrated_state = migrate_legacy_item_state(
            canonical, owned_after, items, prune_unknown_instances=True,
        )
        item_refs = equipped_item_refs(items)
        # 脱手结束圣洁武器：读的是刚投影出来的实例清单，不是上一层写的旧值，
        # 所以"卖出/卸下/转移"任何一条路径都在同一次协调里结束它。
        ended_bindings = _end_dropped_weapon_bindings(canonical, items, item_refs)
        # 契约刃同样按实例记账：卖出、丢弃、转移、卸下都在这一处收敛。
        ended_pact_weapon = _end_dropped_pact_weapon(canonical, items, item_refs)

        rules = self._armor_rules(canonical, item_refs, warnings, items)
        if rules is None:
            for warning in warnings:
                logger.warning("D&D2024 装备投影告警: %s", warning)
            raise _FailClosedProjection
        armor_training = rules["armor_training"]
        armor_class = rules["armor_class"]
        unarmored_ac_bonus = int(rules.get("unarmored_ac_bonus", 0) or 0)
        attuned = rules["attuned_refs"]
        attuned_target_list = rules["attuned_targets"]
        slots = rules["attunement_slots"]
        pending = rules["attunement_pending"]
        effective = rules["abilities"]
        saving_throws = rules["saving_throws"]
        skill_values = rules["skill_values"]
        passive_perception = rules["passive_perception"]
        features = Dnd2024ClassFeatureResolver(self.bundle)
        derived = canonical.setdefault("derived", {})
        carrying = carrying_state(
            self.bundle,
            strength=effective.get("str"),
            size=effective_character_size(canonical),
            size_steps=SpeciesTraitResolver(self.bundle).carrying_capacity_size_steps(
                canonical,
            ),
            rows=owned_after,
            coins_gp=canonical_equipment.get("coins_gp"),
        )
        # 速度与 AC 同源：换甲、持盾、力量不足都走同一入口重算。species 未知
        # 的旧档从已存的速度重算：既不改写成 0，也不让护甲惩罚落空。
        base_speed = _resolve_base_speed(canonical, derived, self.bundle)
        speed = (
            derive_speed(
                base_speed,
                feature_bonus=features.speed_bonus(canonical),
                armor_training=armor_training,
            )
            if base_speed > 0
            else None
        )
        # 攀爬/游泳速度是 Speed 的副本，跳跃距离只读属性：两者都没有独立来源，
        # 因此与 Speed 同一入口重算。species 未知时 Speed 为 None，速度类派生
        # 一律不写，避免把 Climb Speed 改写成 0。
        movement = (
            derive_movement_profile(
                speed, effective, features, canonical,
            )
            if speed is not None
            else None
        )
        if movement is not None:
            # 函数内 import：避免 ``items.worn`` 经 ``character.attunement`` 把本
            # 模块拉进架构审计的 import cycle（与 ``_armor_rules`` 同一手法）。
            from src.rulesets.dnd2024.items.worn import (
                apply_worn_speed_grants_to_profile,
            )

            movement = apply_worn_speed_grants_to_profile(
                movement, rules["worn_speed_grants"], speed=speed,
            )
        # 旧档没有同调段：按空集处理，并在一次投影内补写规范化结构。
        migrated = migrated_state or "attunement" not in canonical
        if migrated:
            warnings.append(
                "canonical attunement state is missing; initialised empty"
            )
        features = Dnd2024ClassFeatureResolver(self.bundle)

        previous_item_state = deepcopy(canonical_equipment.get("item_state"))
        # 旧档可能没有 resources.species（该字段先于物种资源池上线）：读取侧
        # 已 fail closed，这里在协调时按同一份同步策略补齐，让旧歌利亚角色
        # 的共享池可结算。幂等短路把这次变化算进去，补齐会落盘一次。
        species_changed = sync_species_resources(self.bundle, canonical)
        # 零数量只是历史行，不属于持有；只为 qty == 1 的实例初始化充能。
        held_pairs = [
            (str(entry["instance_id"]), str(entry["item_ref"]))
            for entry in owned_after
            if entry.get("instance_id") and int(entry.get("qty", 0) or 0) == 1
        ]
        initialize_item_state(canonical, self.bundle, held_pairs)
        previous_refs = list(canonical_equipment.get("item_refs") or [])
        previous_ac = derived.get("armor_class")
        previous_unarmored_ac_bonus = int(derived.get("unarmored_ac_bonus", 0) or 0)
        previous_training = derived.get("armor_training")
        previous_speed = derived.get("speed")
        previous_saves = derived.get("saving_throws")
        proficiencies_state = canonical.get("proficiencies")
        previous_skills = (
            proficiencies_state.get("skill_values")
            if isinstance(proficiencies_state, dict) else None
        )
        previous_derived_skills = derived.get("skill_values")
        previous_passive = derived.get("passive_perception")
        previous_attuned = list(derived.get("attuned_refs") or [])
        previous_slots = derived.get("attunement_slots")
        previous_pending = list(derived.get("attunement_pending") or [])
        previous_carrying = derived.get("carrying")
        mirror_ac = sheet.get("armor_class")
        mirror_attunement = sheet.get("attunement")
        projected_attunement = {
            **attunement_state_for_projection(canonical, slots),
            "pending": pending,
        }

        for warning in warnings:
            logger.warning("D&D2024 装备投影告警: %s", warning)

        if (
            not migrated
            and canonical.get("attunement") == {"refs": attuned_target_list}
            and previous_items == items
            and previous_refs == item_refs
            and previous_ac == armor_class
            and previous_unarmored_ac_bonus == unarmored_ac_bonus
            and mirror_ac == armor_class
            and previous_training == armor_training
            # 依赖属性的三项也必须参与幂等比较：只改这三项时（戴上力量护手
            # 但 AC / 训练 / 速度都不变）若漏比，就会被判成"已是最新"，
            # 摘下手套后豁免与技能永远不恢复。
            and (saving_throws is None or previous_saves == saving_throws)
            # ``proficiencies.skill_values`` 是消费方读的权威缓存（视图、
            # 运行时、检定规划器），``derived`` 只是附带快照；两者都要与
            # 新值一致才算"已是最新"，否则摘下手套后不会恢复旧值。
            and (
                skill_values is None
                or (
                    previous_skills == skill_values
                    and previous_derived_skills == skill_values
                )
            )
            and (
                passive_perception is None
                or previous_passive == passive_perception
            )
            and (speed is None or previous_speed == speed)
            and (movement is None or all(
                derived.get(key) == value for key, value in movement.items()
            ))
            and previous_attuned == attuned
            and previous_slots == slots
            and previous_pending == pending
            and previous_carrying == carrying
            and mirror_attunement == projected_attunement
            and canonical_equipment.get("item_state") == previous_item_state
            and not ended_bindings
            and not ended_pact_weapon
            and not species_changed
        ):
            canonical_equipment["items"] = original_items
            return None

        canonical_equipment["item_refs"] = item_refs
        canonical_equipment["items"] = items
        canonical["attunement"] = {"refs": attuned_target_list}
        derived["armor_class"] = armor_class
        if unarmored_ac_bonus:
            derived["unarmored_ac_bonus"] = unarmored_ac_bonus
        else:
            derived.pop("unarmored_ac_bonus", None)
        # 受训状态可以独立于 AC 变化（皮甲换链甲衫 AC 相同但门控不同），
        # 因此幂等短路必须比较训练段。
        derived["armor_training"] = armor_training
        # 属性设定的连带派生：``None`` 表示这次算不出（缺熟练表 / 缺属性），
        # 与 ``speed`` 同一取向——宁可不写，也不拿 0 覆盖真值。
        if saving_throws is not None:
            derived["saving_throws"] = saving_throws
        if skill_values is not None:
            derived["skill_values"] = skill_values
            proficiencies_state = canonical.get("proficiencies")
            if isinstance(proficiencies_state, dict):
                # 技能消费者（视图/运行时/检定规划）读的是这份 canonical
                # 缓存，不是 ``derived.skill_values``；只写 derived 会让
                # "戴上力量护手后力量技能仍用旧值"。
                proficiencies_state["skill_values"] = skill_values
        if passive_perception is not None:
            derived["passive_perception"] = passive_perception
        if speed is not None:
            # 速度没有 legacy mirror：canonical ``derived.speed`` 是唯一权威。
            derived["speed"] = speed
            if _base_speed(canonical, self.bundle) <= 0:
                # Old cards may not carry a species ref. Preserve the immutable
                # base once so a later reconciliation does not compound the
                # already-applied feature bonus or armor penalty.
                derived["speed_base"] = base_speed
        if movement is not None:
            derived.update(movement)
        derived["attuned_refs"] = attuned
        derived["attunement_slots"] = slots
        derived["attunement_pending"] = pending
        derived["carrying"] = carrying
        sheet["attunement"] = projected_attunement
        # 装备是职业特性生效前提的一部分（武艺要求未穿甲、未持盾、只持 Monk
        # Weapon）。canonical 装备刚变过，用户可见的职业特性/资源投影必须跟着
        # 变，否则界面会继续展示已经不再生效的武艺骰。
        sheet.update(features.projection_fields(canonical))
        # 永久修正账本投影与 class_features 同源刷新；无记录时不发这个键。
        sheet.update(permanent_modifier_projection(self.bundle, canonical))
        # §28：legacy / public mirror 必须与 canonical 一致，因为 Combat、UI、
        # LLM view 可能读不同层；但计算 authority 仍然只有上面那一处。
        sheet["armor_class"] = armor_class

        sources = canonical.get("sources")
        if isinstance(sources, dict) and isinstance(sources.get("content_entities"), list):
            sources["content_entities"] = list(dict.fromkeys(
                [*sources["content_entities"], *item_refs],
            ))

        revision = int(sheet.get("ruleset_revision", 0) or 0) + 1
        sheet["ruleset_revision"] = revision
        raw_log = sheet.get("ruleset_operation_log")
        operation_log = list(raw_log) if isinstance(raw_log, list) else []
        operation_log.append({
            "kind": "character_reconcile",
            "domains": sorted(changed_domains),
            "revision": revision,
        })
        sheet["ruleset_operation_log"] = operation_log[-_MAX_OPERATION_LOG:]

        return {
            "item_refs": item_refs,
            "items": items,
            "armor_class": armor_class,
            "unarmored_ac_bonus": unarmored_ac_bonus,
            "revision": revision,
            "warnings": warnings,
            "ended_weapon_bindings": ended_bindings,
            "ended_pact_weapon": ended_pact_weapon,
        }

    def reconcile_canonical(
        self, canonical: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Re-derive a record that has no live equipment layer.

        Companions live entirely in ``ruleset_state.party.companions``;
        ``ruleset_character.equipment.item_refs`` is the only equipment fact
        available for them.  Using it is deterministic, while an absent live
        list would otherwise project "wearing nothing" and erase the refs.
        Canonical-only records get one ``equipment.items`` instance per ref,
        minted from the canonical root counter; repeated calls are idempotent.

        Only the canonical projection is written -- no sheet mirror, revision
        or operation log exists on that record.  Missing abilities or armor
        proficiencies leave it untouched (fail closed) instead of assuming
        training, and an ambiguous legacy migration writes nothing at all.
        """

        if not isinstance(canonical, dict):
            return None
        snapshot = deepcopy(canonical)
        try:
            return self._reconcile_canonical_projection(canonical)
        except _FailClosedProjection:
            _restore_mapping_snapshot(canonical, snapshot)
            return None
        except Exception:
            _restore_mapping_snapshot(canonical, snapshot)
            raise

    def _reconcile_canonical_projection(
        self, canonical: dict[str, Any],
    ) -> dict[str, Any] | None:
        equipment = canonical.setdefault("equipment", {})
        item_refs = list(equipment.get("item_refs") or [])
        previous_items = deepcopy(equipment.get("items"))
        previous_item_state = deepcopy(equipment.get("item_state"))
        existing_items = equipment.get("items")
        existing = [
            dict(entry) for entry in existing_items
            if isinstance(entry, Mapping)
            and entry.get("instance_id") and entry.get("item_ref")
        ] if isinstance(existing_items, list) else []
        # item_refs 是 canonical-only 记录的唯一装备事实：每次协调都按它重建
        # items，能复用旧 id 的复用（重复调用幂等），新 ref 才铸造新 id。
        # 冻结旧 items 会让"给同伴换甲"这类只改 item_refs 的路径静默失效。
        items: list[dict[str, Any]] = []
        used: set[str] = set()
        for raw in item_refs:
            try:
                base, _embedded = split_target(raw)
            except ItemTargetError:
                continue
            match = next(
                (
                    entry for entry in existing
                    if str(entry.get("item_ref")) == base
                    and str(entry.get("instance_id")) not in used
                ),
                None,
            )
            if match is not None:
                item = dict(match)
                item["item_ref"] = base
                used.add(str(item["instance_id"]))
            else:
                item = {
                    "instance_id": mint_canonical_instance(canonical),
                    "item_ref": base,
                    "slot": "",
                }
            items.append(item)
        items = attach_conjured_pact_weapon(canonical, items)
        # 先算出 owned 供迁移计划使用；items 在迁移计划成功后才写回，任何失败
        # 由 ``reconcile_canonical`` 的快照回滚。
        owned = [
            {
                "instance_id": str(entry["instance_id"]),
                "item_ref": str(entry["item_ref"]),
                "qty": 1,
                "container": "canonical",
            }
            for entry in items
        ]
        migrated_state = migrate_legacy_item_state(
            canonical, owned, items, prune_unknown_instances=True,
        )
        # Feature prerequisites read ``equipment.items`` first: expose the
        # rebuilt projection before deriving rules.  ``reconcile_canonical``
        # restores its snapshot if anything below fails.
        equipment["items"] = items
        initialize_item_state(
            canonical, self.bundle,
            [
                (str(entry["instance_id"]), str(entry["item_ref"]))
                for entry in items if entry.get("instance_id")
            ],
        )
        warnings: list[str] = []
        rules = self._armor_rules(canonical, item_refs, warnings, items)
        for warning in warnings:
            logger.warning("D&D2024 装备投影告警: %s", warning)
        if rules is None:
            raise _FailClosedProjection
        armor_training = rules["armor_training"]
        armor_class = rules["armor_class"]
        unarmored_ac_bonus = int(rules.get("unarmored_ac_bonus", 0) or 0)
        attuned = rules["attuned_refs"]
        attuned_target_list = rules["attuned_targets"]
        slots = rules["attunement_slots"]
        pending = rules["attunement_pending"]
        effective = rules["abilities"]
        saving_throws = rules["saving_throws"]
        skill_values = rules["skill_values"]
        passive_perception = rules["passive_perception"]
        features = Dnd2024ClassFeatureResolver(self.bundle)
        derived = canonical.setdefault("derived", {})
        carrying = carrying_state(
            self.bundle,
            strength=effective.get("str"),
            size=effective_character_size(canonical),
            size_steps=SpeciesTraitResolver(self.bundle).carrying_capacity_size_steps(
                canonical,
            ),
            rows=(
                {
                    "item_ref": str(entry.get("item_ref") or ""),
                    "base_item_ref": entry.get("base_item_ref"),
                    "qty": 1,
                }
                for entry in items
            ),
            coins_gp=(canonical.get("equipment") or {}).get("coins_gp"),
        )
        base_speed = _resolve_base_speed(canonical, derived, self.bundle)
        speed = (
            derive_speed(
                base_speed,
                feature_bonus=features.speed_bonus(canonical),
                armor_training=armor_training,
            )
            if base_speed > 0
            else None
        )
        movement = (
            derive_movement_profile(
                speed, effective, features, canonical,
            )
            if speed is not None
            else None
        )
        if movement is not None:
            # 函数内 import：避免 ``items.worn`` 经 ``character.attunement`` 把本
            # 模块拉进架构审计的 import cycle（与 ``_armor_rules`` 同一手法）。
            from src.rulesets.dnd2024.items.worn import (
                apply_worn_speed_grants_to_profile,
            )

            movement = apply_worn_speed_grants_to_profile(
                movement, rules["worn_speed_grants"], speed=speed,
            )
        migrated = migrated_state or "attunement" not in canonical
        if migrated:
            warnings.append(
                "canonical attunement state is missing; initialised empty"
            )
        species_changed = sync_species_resources(self.bundle, canonical)
        if (
            not migrated
            and canonical.get("attunement") == {"refs": attuned_target_list}
            and previous_items == items
            and derived.get("armor_class") == armor_class
            and int(derived.get("unarmored_ac_bonus", 0) or 0) == unarmored_ac_bonus
            and derived.get("armor_training") == armor_training
            # 与 live 路径同一组比较：属性设定的三项连带派生也必须参与短路，
            # 否则同伴卡摘下手套后豁免与技能不恢复。
            and (
                saving_throws is None
                or derived.get("saving_throws") == saving_throws
            )
            and (
                skill_values is None
                or (
                    derived.get("skill_values") == skill_values
                    and (
                        (canonical.get("proficiencies") or {}).get("skill_values")
                        == skill_values
                        if isinstance(canonical.get("proficiencies"), dict) else True
                    )
                )
            )
            and (
                passive_perception is None
                or derived.get("passive_perception") == passive_perception
            )
            and (speed is None or derived.get("speed") == speed)
            and (movement is None or all(
                derived.get(key) == value for key, value in movement.items()
            ))
            and derived.get("attuned_refs") == attuned
            and derived.get("attunement_slots") == slots
            and derived.get("attunement_pending") == pending
            and derived.get("carrying") == carrying
            and equipment.get("item_state") == previous_item_state
            and not species_changed
        ):
            equipment["items"] = (
                existing_items if isinstance(existing_items, list) else None
            )
            if equipment.get("items") is None:
                equipment.pop("items", None)
            return None
        canonical["attunement"] = {"refs": attuned_target_list}
        equipment["items"] = items
        derived["armor_class"] = armor_class
        if unarmored_ac_bonus:
            derived["unarmored_ac_bonus"] = unarmored_ac_bonus
        else:
            derived.pop("unarmored_ac_bonus", None)
        derived["armor_training"] = armor_training
        if saving_throws is not None:
            derived["saving_throws"] = saving_throws
        if skill_values is not None:
            derived["skill_values"] = skill_values
            proficiencies_state = canonical.get("proficiencies")
            if isinstance(proficiencies_state, dict):
                proficiencies_state["skill_values"] = skill_values
        if passive_perception is not None:
            derived["passive_perception"] = passive_perception
        if speed is not None:
            derived["speed"] = speed
            if _base_speed(canonical, self.bundle) <= 0:
                derived["speed_base"] = base_speed
        if movement is not None:
            derived.update(movement)
        derived["attuned_refs"] = attuned
        derived["attunement_slots"] = slots
        derived["attunement_pending"] = pending
        derived["carrying"] = carrying
        return {
            "item_refs": item_refs,
            "items": items,
            "armor_class": armor_class,
            "unarmored_ac_bonus": unarmored_ac_bonus,
            "armor_training": armor_training,
            "attunement_slots": slots,
            "attunement_pending": pending,
            "warnings": warnings,
        }

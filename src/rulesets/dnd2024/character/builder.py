"""Deterministic D&D 2024 character draft validation and derivation."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from src.localization.messages import t as _t
from src.rulesets.bundle import LoadedRulesetBundle
from src.rulesets.dnd2024.features import (
    Dnd2024ClassFeatureResolver,
    FeatureChoice,
)
from src.rulesets.dnd2024.features.feat_models import FeatDefinition, load_feat_definitions
from src.rulesets.dnd2024.features.feat_requirements import (
    FeatContext,
    feat_unavailable_reasons,
)
from src.rulesets.dnd2024.features.feature_summaries import feature_summary


from src.rulesets.dnd2024.features import option_pool
from .attunement import attunement_requirement_text, normalise_attunement_requirement
from .derivation import CharacterDerivationMixin, plan_feature_choices
from .item_descriptions import item_description
from .permanent_modifiers import permanent_modifier_projection
from .species_traits import species_trait_rows
from .primitives import (
    ABILITY_IDS,
    POINT_BUY_COSTS,
    STANDARD_ARRAY,
    ability_modifier,
    humanize_id as _humanize_id,
    proficiency_bonus,
    ref_id as _ref_id,
)
from .validation import (
    CharacterValidationMixin,
    _draft_abilities,
    _draft_feat_refs,
    _draft_proficiencies,
    _fighting_style_slot,
    _slot_profile_at,
)


class ProfessionalCharacterBlueprintRequired(ValueError):
    """A professional submission cannot be safely rebuilt from legacy fields."""

    error_code = "PROFESSIONAL_CHARACTER_BLUEPRINT_REQUIRED"


@dataclass(slots=True)
class Dnd2024CharacterBuilder(CharacterValidationMixin, CharacterDerivationMixin):
    bundle: LoadedRulesetBundle

    def choices(self, draft: dict[str, Any]) -> dict[str, Any]:
        """Return presentation-safe choices constrained by the current draft."""

        def present(entity: dict[str, Any], kind: str) -> dict[str, Any]:
            entity_id = str(entity["id"])
            result = {
                "ref": f"{kind}:{entity_id}",
                "id": entity_id,
                "name": entity.get("name", entity_id),
                "summary": entity.get("summary", entity.get("description", "")),
                "automation_level": entity["automation_level"],
                "source_ref": entity["source_ref"],
            }
            if kind == "background":
                skill_refs = [str(ref) for ref in (entity.get("skill_refs") or [])]
                skill_names = [
                    str((self.bundle.get("skill", _ref_id(ref, "skill")) or {}).get("name") or _ref_id(ref, "skill"))
                    for ref in skill_refs
                ]
                tool_refs = [str(ref) for ref in (entity.get("tool_proficiency_refs") or [])]
                tool_names = [
                    str((self.bundle.get("tool", _ref_id(ref, "tool")) or {}).get("name") or _ref_id(ref, "tool"))
                    for ref in tool_refs
                ]
                feat_ref = str(entity.get("feat_ref") or "")
                feat_name = str((self.bundle.get("feat", _ref_id(feat_ref, "feat")) or {}).get("name") or "") if feat_ref else ""
                result["granted_skills"] = skill_names
                # 结构化熟练投影：建卡器要把背景提供的技能与工具作为只读项展示，
                # 并解释它们为什么不在职业技能/职业工具的候选池里。
                result["granted_skill_refs"] = skill_refs
                result["granted_tools"] = tool_names
                result["granted_tool_refs"] = tool_refs
                if feat_name:
                    result["granted_feat"] = feat_name
                if skill_names or feat_name:
                    extras: list[str] = []
                    joiner = _t("rulesets.dnd2024.character.builder.joiner", self.bundle.locale)
                    if skill_names:
                        extras.append(_t("rulesets.dnd2024.character.builder.skills_prefix", self.bundle.locale) + joiner.join(skill_names))
                    if feat_name:
                        extras.append(_t("rulesets.dnd2024.character.builder.feat_prefix", self.bundle.locale) + feat_name)
                    base_summary = str(result.get("summary") or "").strip()
                    result["summary"] = (f"{base_summary} · " if base_summary else "") + " · ".join(extras)
            if kind == "equipment_package":
                grants = entity.get("item_grants") or []
                details: list[dict[str, Any]] = []
                for grant in grants:
                    if not isinstance(grant, dict):
                        continue
                    item_ref = str(grant.get("item_ref") or "")
                    item_id = item_ref.split(":", 1)[-1]
                    item = self.bundle.get("item", item_id) or {}
                    quantity = int(grant.get("quantity", 1) or 1)
                    details.append({
                        "ref": item_ref,
                        "name": item.get("name", item_id),
                        "quantity": quantity,
                        "description": item_description(self.bundle, item_ref) or "",
                    })
                result["items"] = details
                coins = int(entity.get("coins_gp", 0) or 0)
                if details or coins:
                    result["summary"] = (
                        f"{len(details)} 项装备"
                        + (f" · {coins} GP" if coins else "")
                    )
                    if details:
                        names = [str(item["name"]) for item in details[:2]]
                        suffix = (
                            f" 等 {len(details)} 项" if self.bundle.locale.startswith("zh")
                            else f" + {len(details) - 2} more"
                        ) if len(details) > 2 else ""
                        result["name"] = " · ".join(names) + suffix
                    elif coins:
                        result["name"] = (
                            f"{coins} GP 购买" if self.bundle.locale.startswith("zh")
                            else f"Purchase with {coins} GP"
                        )
            return result

        class_ref = str(draft.get("class_ref") or "")
        class_entity = self.bundle.get("class", _ref_id(class_ref, "class"))
        background_ref = str(draft.get("background_ref") or "")
        background = self.bundle.get("background", _ref_id(background_ref, "background"))
        species_ref = str(draft.get("species_ref") or "")
        species = self.bundle.get("species", _ref_id(species_ref, "species"))
        skill_choice = (class_entity or {}).get("skill_choice") or {}
        background_skill_refs = set((background or {}).get("skill_refs") or [])
        skill_refs = set(skill_choice.get("allowed_refs") or []) - background_skill_refs
        package_refs = set((class_entity or {}).get("equipment_package_refs") or [])
        background_package_refs = set((background or {}).get("equipment_package_refs") or [])
        species_skill_choice = (species or {}).get("skill_choice") or {}
        occupied_skill_refs = background_skill_refs | set(draft.get("class_skill_refs") or [])
        species_skill_refs = set(species_skill_choice.get("allowed_refs") or []) - occupied_skill_refs
        species_feat_choice = (species or {}).get("feat_choice") or {}
        class_tool_choice = (class_entity or {}).get("tool_choice") or {}
        tool_categories = set(class_tool_choice.get("allowed_categories") or [])
        occupied_tool_refs = set((background or {}).get("tool_proficiency_refs") or [])
        class_tools = [
            item for item in self.bundle.list("tool")
            if item.get("category") in tool_categories
            and f"tool:{item['id']}" not in occupied_tool_refs
        ]
        quick_presets = []
        for item in self.bundle.list("quick_character_preset"):
            quick_presets.append({
                **present(item, "quick_character_preset"),
                "difficulty": item.get("difficulty", "intermediate"),
                "fantasy_tags": list(item.get("fantasy_tags") or []),
                "recommendation_reason": item.get("recommendation_reason", ""),
                "draft": deepcopy(item.get("draft") or {}),
            })
        feat_choices = self._present_feat_choices(
            draft, class_entity=class_entity, species=species, background=background,
        )
        skill_choices = self._present_skill_choices(draft, background, class_ref)
        language_choices = self._present_language_choices(draft, class_ref)
        option_choices = self._present_feature_options(draft, class_ref)
        invocation_choices = self._present_invocation_choices(draft, class_ref)
        fighting_styles = self._present_fighting_styles(
            draft, class_entity=class_entity, background=background, present=present,
        )
        # 选择池与校验读同一份展开结果：一个按 category 声明池、另一个还按
        # allowed_refs 读，会让"可选"与"可通过校验"分成两套。
        species_feat_refs = set(species_feat_choice.get("allowed_refs") or [])
        species_feat_category = str(species_feat_choice.get("category") or "")
        if not species_feat_refs and species_feat_category:
            species_feat_refs = {
                f"feat:{item['id']}" for item in self.bundle.list("feat")
                if str(item.get("category") or "") == species_feat_category
            }
        return {
            "ability_methods": [
                {
                    "id": "standard_array",
                    "values": list(STANDARD_ARRAY),
                    "automation_level": "deterministic",
                    "source_ref": "srd-5.2.1:p21:standard-array",
                },
                {
                    "id": "point_buy",
                    "budget": 27,
                    "costs": dict(POINT_BUY_COSTS),
                    "automation_level": "deterministic",
                    "source_ref": "srd-5.2.1:p21:point-cost",
                },
                {
                    "id": "rolled",
                    "formula": "4d6kh3",
                    "count": 6,
                    "automation_level": "guided",
                    "source_ref": "srd-5.2.1:p21:random-generation",
                },
            ],
            "classes": [present(item, "class") for item in self.bundle.list("class")],
            "species": [
                {
                    **present(item, "species"),
                    "traits": species_trait_rows(self.bundle, f"species:{item['id']}"),
                }
                for item in self.bundle.list("species")
            ],
            "backgrounds": [present(item, "background") for item in self.bundle.list("background")],
            "skills": [present(item, "skill") for item in self.bundle.list("skill")],
            # 建卡只能选 Standard：SRD p20 把罕见语言留在 DM 手里，秘密语言
            # 更是只能由特性授予。目录里的 rarity 就是为了区分这三类。
            "languages": [
                present(item, "language")
                for item in self.bundle.list("language")
                if item.get("rarity") == "standard"
            ],
            "origin_feats": [
                present(item, "feat")
                for item in self.bundle.list("feat")
                if item.get("category") == "origin"
            ],
            "default_background_feat_ref": str((background or {}).get("feat_ref") or ""),
            "class_skills": [
                present(item, "skill")
                for item in self.bundle.list("skill")
                if f"skill:{item['id']}" in skill_refs
            ],
            "class_skill_count": int(skill_choice.get("count", 0) or 0),
            "equipment_packages": [
                present(item, "equipment_package")
                for item in self.bundle.list("equipment_package")
                if f"equipment_package:{item['id']}" in package_refs
            ],
            "background_equipment_packages": [
                present(item, "equipment_package")
                for item in self.bundle.list("equipment_package")
                if f"equipment_package:{item['id']}" in background_package_refs
            ],
            "background_ability_refs": list((background or {}).get("ability_refs") or []),
            # 背景属性加值不再限定在背景列出的三项内：DMG 的“创建背景”
            # 让玩家自选三项属性，这里给出全部六项供建卡界面分配。
            "background_bonus_ability_refs": [f"ability:{ability}" for ability in ABILITY_IDS],
            "species_sizes": list((species or {}).get("size_options") or []),
            "species_choices": deepcopy((species or {}).get("choice_specs") or []),
            "species_skills": [
                present(item, "skill")
                for item in self.bundle.list("skill")
                if f"skill:{item['id']}" in species_skill_refs
            ],
            "species_skill_count": int(species_skill_choice.get("count", 0) or 0),
            "species_feats": [
                present(item, "feat")
                for item in self.bundle.list("feat")
                if f"feat:{item['id']}" in species_feat_refs
            ],
            "species_feat_count": int(species_feat_choice.get("count", 0) or 0),
            "feat_choices": feat_choices,
            "skill_choices": skill_choices,
            "language_choices": language_choices,
            "feature_option_choices": option_choices,
            "invocation_choices": invocation_choices,
            "fighting_styles": fighting_styles,
            "class_tools": [present(item, "tool") for item in class_tools],
            "class_tool_count": int(class_tool_choice.get("count", 0) or 0),
            "quick_presets": quick_presets,
            "recommended_base_abilities": deepcopy(
                (class_entity or {}).get("recommended_standard_array") or {}
            ),
            "recommended_class_spells": deepcopy(
                (class_entity or {}).get("recommended_spell_choices") or {}
            ),
        }

    def _present_fighting_styles(
        self,
        draft: dict[str, Any],
        *,
        class_entity: dict[str, Any] | None,
        background: dict[str, Any] | None,
        present: Any,
    ) -> list[dict[str, Any]]:
        """Level-1 Fighting Style options for classes that grant the slot at level 1.

        Uses the exact same slot declaration and prerequisite predicate as
        ``_validate_fighting_style_choice`` so the UI never offers an option the
        validator would refuse, and returns an empty list for every class that
        does not gain Fighting Style at level 1.
        """

        level_1_features = set((class_entity or {}).get("level_1_feature_ids") or [])
        if "fighting_style" not in level_1_features:
            return []
        slot = _fighting_style_slot(self.bundle, class_entity)
        if slot is None or slot.choice is None:
            return []
        definitions = load_feat_definitions(self.bundle)
        abilities = _draft_abilities(draft)
        owned_refs = _draft_feat_refs(draft, background)
        proficiency_refs = _draft_proficiencies(draft, class_entity, background)
        feature_ids = frozenset(level_1_features)
        slot_profile: str | None = None
        options: list[dict[str, Any]] = []
        for ref in slot.choice.enabled_options:
            feat_id = _ref_id(str(ref), "feat")
            entity = self.bundle.get("feat", feat_id)
            definition = definitions.get(feat_id)
            if (
                entity is None
                or definition is None
                or definition.category != "fighting_style"
            ):
                continue
            needs_slot_profile = any(
                req.kind == "spellcasting" for req in definition.requires
            )
            if needs_slot_profile and slot_profile is None:
                slot_profile = _slot_profile_at(self.bundle, draft.get("class_ref"), 1)
            context = FeatContext(
                level=1,
                abilities=abilities,
                owned_refs=owned_refs,
                slot_profile=slot_profile if needs_slot_profile and slot_profile else "",
                feature_ids=feature_ids,
                proficiency_refs=proficiency_refs,
            )
            reasons = list(feat_unavailable_reasons(definition, context))
            options.append({
                **present(entity, "feat"),
                "available": not reasons,
                "unavailable_reasons": reasons,
            })
        return options

    def _acquired_feat_refs(
        self,
        draft: dict[str, Any],
        background: dict[str, Any] | None,
    ) -> list[str]:
        override = draft.get("background_feat_ref")
        background_feat_ref = (
            override if isinstance(override, str) and override
            else ((background or {}).get("feat_ref") if background is not None else "")
        )
        background_refs = [str(background_feat_ref)] if background_feat_ref else []
        species_refs = [
            str(ref) for ref in (draft.get("species_feat_refs") or [])
            if isinstance(ref, str)
        ]
        return list(dict.fromkeys([*background_refs, *species_refs]))

    def _feat_choice_specs(
        self,
        draft: dict[str, Any],
        *,
        class_entity: dict[str, Any] | None,
        species: dict[str, Any] | None,
        background: dict[str, Any] | None,
    ) -> dict[str, list[dict[str, Any]]]:
        del species
        result: dict[str, list[dict[str, Any]]] = {}
        # 专长的声明现在和子职共用 ``FeatureChoice``：名称、数量、从哪些目录
        # 取候选都由 ``choice`` 决定，不再有一个只为 Skilled 存在的字段。
        definitions = load_feat_definitions(self.bundle)
        for feat_ref in self._acquired_feat_refs(draft, background):
            feat_id = _ref_id(feat_ref, "feat")
            feat = self.bundle.get("feat", feat_id)
            if feat is None and feat_id not in definitions:
                continue
            definition = definitions.get(feat_id)
            # ``choice_specs`` 里只剩"施法属性"这种规则集自己的候选；法术
            # 列表改由 ``parameters`` 的声明 + 法术目录派生（P4）。手抄的
            # ``option_ids`` 与目录是同一份事实的两次写入，加一条目录法术时
            # 前者不会跟着变，而且没有任何校验会报。
            specs = (
                deepcopy(definition.legacy.get("choice_specs") or [])
                if definition is not None else []
            )
            if definition is not None:
                specs.extend(self._spell_grant_specs(definition))
            choice = definition.choice if definition is not None else None
            if choice is not None and choice.kind == "skill_proficiency":
                occupied = {
                    *list((background or {}).get("skill_refs") or []),
                    *list(draft.get("class_skill_refs") or []),
                    *list(draft.get("species_skill_refs") or []),
                    *list((background or {}).get("tool_proficiency_refs") or []),
                    *list((class_entity or {}).get("tool_proficiency_refs") or []),
                    *list(draft.get("class_tool_refs") or []),
                }
                specs.append({
                    "id": choice.id,
                    "count": choice.count,
                    "option_refs": self._choice_pool(choice, occupied),
                })
            if specs:
                result[feat_ref] = specs
        return result

    def _spell_grant_specs(self, definition: FeatDefinition) -> list[dict[str, Any]]:
        """Cantrip / level-1 slots derived from ``spell_list`` and the catalog.

        The count comes from the feat, the candidates from every spell whose
        ``class_refs`` name the same list.  A catalog row added later shows up
        here without a code change; a feat that lists its own ``option_ids``
        would fork that truth, so it never does.
        """

        cantrips = int(definition.parameters.get("spell_grant_cantrips") or 0)
        level_one = int(definition.parameters.get("spell_grant_level_1") or 0)
        spell_list = str(definition.parameters.get("spell_list") or "")
        if not cantrips and not level_one:
            return []
        # 以下三条都是"声明了要给法术，但给不出来"的形状。它们必须在这里
        # 拒绝，而不是建出一张"什么也没得到"的卡——静默失效正是本片要消灭的。
        if not spell_list:
            raise ValueError(
                f"{definition.id} declares spell slots but no spell_list"
            )
        listed = {
            str(spec.get("id"))
            for spec in (definition.legacy.get("choice_specs") or [])
        }
        if listed & {"cantrips", "level_1_spell"}:
            raise ValueError(
                f"{definition.id} must not name a spell_list and list spells too"
            )
        # 法术不是一个 kind，而是 ``spell_catalog`` 里的数组；条目自带
        # ``class_refs``，这就是"列表"的唯一事实来源。
        catalog = self.bundle.get("spell_catalog", "srd_spells") or {}
        spells = [
            item for item in (catalog.get("spells") or [])
            if isinstance(item, dict)
            and f"class:{spell_list}" in (item.get("class_refs") or [])
        ]
        if not spells:
            raise ValueError(
                f"{definition.id} names a spell list the catalog does not have: "
                f"{spell_list!r}"
            )
        specs: list[dict[str, Any]] = []
        for spec_id, key, level in (
            ("cantrips", "spell_grant_cantrips", 0),
            ("level_1_spell", "spell_grant_level_1", 1),
        ):
            count = int(definition.parameters.get(key) or 0)
            if not count:
                continue
            specs.append({
                "id": spec_id,
                "count": count,
                "option_ids": sorted(
                    str(item["id"]) for item in spells
                    if int(item.get("level", 0) or 0) == level
                ),
            })
        return specs

    def _choice_pool(
        self, choice: FeatureChoice, occupied: set[str],
    ) -> list[str]:
        """Every ref a declared choice may still take.

        ``enabled_options`` empty means "the whole catalog(s)", which is how a
        feat says "any three skills or tools"; a named list is filtered the same
        way so an occupied ref never reappears.
        """

        if choice.enabled_options:
            candidates = list(choice.enabled_options)
        else:
            kinds = (
                ("skill", "tool") if choice.category == "skill_or_tool" else ("skill",)
            )
            candidates = [
                f"{kind}:{item['id']}"
                for kind in kinds
                for item in self.bundle.list(kind)
            ]
        return [ref for ref in candidates if ref not in occupied]

    def _present_feat_choices(
        self,
        draft: dict[str, Any],
        *,
        class_entity: dict[str, Any] | None,
        species: dict[str, Any] | None,
        background: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        raw_specs = self._feat_choice_specs(
            draft, class_entity=class_entity, species=species, background=background,
        )
        result: list[dict[str, Any]] = []
        for feat_ref, specs in raw_specs.items():
            feat = self.bundle.get("feat", _ref_id(feat_ref, "feat")) or {}
            raw_labels = feat.get("labels")
            labels: dict[str, Any] = raw_labels if isinstance(raw_labels, dict) else {}
            presented_specs = []
            for spec in specs:
                options = []
                for value in spec.get("option_ids") or spec.get("option_refs") or []:
                    value = str(value)
                    if ":" in value:
                        kind, entity_id = value.split(":", 1)
                        entity = self.bundle.get(kind, entity_id) or {}
                        name = str(entity.get("name") or _humanize_id(entity_id))
                        source_ref = str(entity.get("source_ref") or feat.get("source_ref") or "")
                    else:
                        name = str(labels.get(value) or _humanize_id(value))
                        source_ref = str(feat.get("source_ref") or "")
                    options.append({"value": value, "name": name, "source_ref": source_ref})
                spec_id = str(spec.get("id") or "")
                presented_specs.append({
                    "id": spec_id,
                    "name": str(labels.get(spec_id) or _humanize_id(spec_id)),
                    "count": int(spec.get("count", 0) or 0),
                    "options": options,
                })
            result.append({
                "feat_ref": feat_ref,
                "name": str(feat.get("name") or _humanize_id(_ref_id(feat_ref, "feat"))),
                "summary": str(feat.get("summary") or ""),
                "automation_level": str(feat.get("automation_level") or "guided"),
                "source_ref": str(feat.get("source_ref") or ""),
                "specs": presented_specs,
            })
        return result

    @staticmethod
    def _skill_proficiency_refs(
        draft: dict[str, Any], background: dict[str, Any] | None,
    ) -> set[str]:
        """Every skill proficiency the draft already has, from all four sources."""

        return {
            *((background or {}).get("skill_refs") or []),
            *(draft.get("class_skill_refs") or []),
            *(draft.get("species_skill_refs") or []),
            *(
                (draft.get("feat_choice_answers") or {}).get("feat:skilled", {}).get(
                    "proficiencies"
                ) or []
            ),
        }

    def _skill_choice_proxy(self, draft: dict[str, Any], class_ref: str) -> dict[str, Any]:
        """The minimal canonical shape a level-1 skill slot is owned through."""

        level = draft.get("level", 1)
        if isinstance(level, bool) or not isinstance(level, int):
            level = 1
        proxy: dict[str, Any] = {
            "build": {"class_levels": [{"class_ref": class_ref, "level": level}]},
        }
        feature_state = draft.get("features")
        if isinstance(feature_state, dict) and feature_state.get("subclass_ref"):
            proxy["features"] = {"subclass_ref": str(feature_state["subclass_ref"])}
        return proxy

    def validate(self, draft: dict[str, Any]) -> list[str]:
        """Draft validation plus the skill-choice slots of this slice.

        The slot rules exist exactly once (``plan_feature_choices``).  Leaving them
        out of ``validate`` would make the API boundary lie: the caller's
        validation step would pass and ``derive`` would then raise, so the same
        illegal slot would be "fine" or "fatal" depending on which entry point
        was used.  Everything reported here is raised again by ``derive``.
        """

        # 不用零参 super()：这个类带 ``@dataclass(slots=True)``，dataclass 会
        # 重建类对象，方法里的 ``__class__`` 单元仍指向重建前的那个类。在
        # Python 3.11 上零参 super() 因此抛
        # ``TypeError: super(type, obj): obj must be an instance or subtype of type``。
        # 明写 mixin 名字可以绕开这个单元，行为与 MRO 顺序一致（两个 mixin 里
        # 只有它定义了 validate）。
        errors = CharacterValidationMixin.validate(self, draft)
        if errors:
            return errors
        class_ref = str(draft.get("class_ref") or "")
        if not class_ref:
            return errors
        background = self.bundle.get(
            "background", str(draft.get("background_ref") or "").split(":", 1)[-1],
        )
        features = Dnd2024ClassFeatureResolver(self.bundle)
        _records, _languages, choice_errors = plan_feature_choices(
            self._skill_only_submissions(draft),
            features,
            self._skill_choice_proxy(draft, class_ref),
            self._skill_proficiency_refs(draft, background),
            level=int(draft.get("level", 1) or 1),
            known_languages=draft.get("language_refs") or (),
        )
        return [
            *errors, *choice_errors,
            *self._invocation_choice_errors(draft, class_ref, features),
        ]

    def _skill_only_submissions(self, draft: dict[str, Any]) -> list[Any]:
        """Drop pool records before the skill-slot planner sees them.

        ``plan_skill_choices`` rejects any record it cannot match, so a pool
        submission would be reported as "a slot this character does not have".
        """

        pool_keys = self._pool_keys(draft, str(draft.get("class_ref") or ""))
        return [
            record for record in draft.get("feature_choices") or []
            if not (
                isinstance(record, dict)
                and (
                    str(record.get("owner") or ""),
                    str(record.get("feature_id") or ""),
                    str(record.get("choice_id") or ""),
                ) in pool_keys
            )
        ]

    def _pool_keys(
        self, draft: dict[str, Any], class_ref: str,
    ) -> set[tuple[str, str, str]]:
        if not class_ref:
            return set()
        features = Dnd2024ClassFeatureResolver(self.bundle)
        return {
            (definition.owner, definition.id, definition.choice.id)
            for definition in features.features_for(
                self._skill_choice_proxy(draft, class_ref)
            )
            if definition.choice is not None and definition.choice.count_track
        }

    def _invocation_choice_errors(
        self, draft: dict[str, Any], class_ref: str,
        features: Dnd2024ClassFeatureResolver,
    ) -> list[str]:
        """Validate the pool records a draft commits at creation."""

        if not class_ref:
            return []
        level = int(draft.get("level", 1) or 1)
        cantrips = [
            str(ref) for ref in (
                (draft.get("class_spell_choices") or {}).get("cantrip_refs") or []
            )
        ]
        submitted = self._pool_submissions(draft)
        errors: list[str] = []
        for definition in features.features_for(
            self._skill_choice_proxy(draft, class_ref)
        ):
            choice = definition.choice
            if choice is None or not choice.count_track:
                continue
            _record, slot_errors = option_pool.plan_creation_pool(
                resolver=features,
                definition=definition,
                cantrips=cantrips,
                submitted=submitted.get(
                    (definition.owner, definition.id, choice.id),
                ),
                level=level,
                track_total=self._track_total(choice.count_track, class_ref, level),
                spells=self._spell_entities(),
                spell_effects=self._spell_effects(),
            )
            errors.extend(slot_errors)
        return errors

    def _present_invocation_choices(
        self, draft: dict[str, Any], class_ref: str,
    ) -> list[dict[str, Any]]:
        """The track-counted pools a level-1 build can answer right now.

        Same contract as ``skill_choices``: every option is listed with the
        reason it is unavailable, and nothing here is authoritative -- the
        derive stage re-validates with the level-up rules.
        """

        if not class_ref:
            return []
        features = Dnd2024ClassFeatureResolver(self.bundle)
        proxy = self._skill_choice_proxy(draft, class_ref)
        level = int(draft.get("level", 1) or 1)
        cantrips = [
            str(ref) for ref in (
                (draft.get("class_spell_choices") or {}).get("cantrip_refs") or []
            )
        ]
        submitted = self._pool_submissions(draft)
        slots: list[dict[str, Any]] = []
        for definition in features.features_for(proxy):
            choice = definition.choice
            if choice is None or not choice.count_track:
                continue
            slot_id = f"feature_choice:{definition.owner}:{definition.id}:{choice.id}"
            plan = option_pool.plan_pool(
                resolver=features,
                definition=definition,
                character={
                    "build": {"level": level, "class_levels": []},
                    "features": {},
                    "spellcasting": {"class": {"cantrip_refs": cantrips}},
                },
                target_level=level,
                track_total=self._track_total(choice.count_track, class_ref, level),
                submitted=None,
                replacement=None,
                spells=self._spell_entities(),
                spell_effects=self._spell_effects(),
            )
            requirement = plan.requirement
            if requirement is None:
                continue
            slots.append({
                "id": slot_id,
                "owner": requirement["owner"],
                "feature_id": requirement["feature_id"],
                "choice_id": requirement["choice_id"],
                "name": str(
                    features.catalog.labels.get(definition.id)
                    or _humanize_id(definition.id)
                ),
                "count": requirement["count"],
                "total": requirement["total"],
                "selected_refs": submitted.get(
                    (definition.owner, definition.id, choice.id), [],
                ),
                "options": requirement["options"],
            })
        return slots

    def _pool_submissions(
        self, draft: dict[str, Any],
    ) -> dict[tuple[str, str, str], list[Any]]:
        result: dict[tuple[str, str, str], list[Any]] = {}
        for record in draft.get("feature_choices") or []:
            if not isinstance(record, dict):
                continue
            refs = record.get("selected_refs")
            if not isinstance(refs, list):
                continue
            key = (
                str(record.get("owner") or ""),
                str(record.get("feature_id") or ""),
                str(record.get("choice_id") or ""),
            )
            result.setdefault(key, []).extend(refs)
        return result

    def _track_total(self, track: str, class_ref: str, level: int) -> int:
        return option_pool.track_value(
            self.bundle.get("progression_catalog", "srd_classes") or {},
            track, class_ref, level,
        )

    def _spell_entities(self) -> dict[str, dict[str, Any]]:
        catalog = self.bundle.get("spell_catalog", "srd_spells") or {}
        return {
            str(row.get("id")): row
            for row in (catalog.get("spells") or [])
            if isinstance(row, dict)
        }

    def _spell_effects(self) -> dict[str, Any]:
        combat = self.bundle.get("combat_catalog", "srd_combat_core") or {}
        effects = combat.get("spell_effects")
        return dict(effects) if isinstance(effects, dict) else {}

    def _present_feature_options(
        self, draft: dict[str, Any], class_ref: str,
    ) -> list[dict[str, Any]]:
        """The mutually exclusive branches a level-1 build still has to answer.

        Divine Order and Primal Order are available at level 1, so creation can
        commit to one; without this projection the player picks nothing and the
        branch's grants never apply.
        """

        features = Dnd2024ClassFeatureResolver(self.bundle)
        if not class_ref:
            return []
        proxy = self._skill_choice_proxy(draft, class_ref)
        result: list[dict[str, Any]] = []
        for definition in features.features_for(proxy):
            choice = definition.choice
            if choice is None or choice.kind != "feature_option" or choice.count_track:
                continue
            options: list[dict[str, Any]] = []
            for ref in choice.enabled_options:
                option_id = str(ref).removeprefix("feature:")
                option = features.catalog.features_by_key.get(
                    (definition.owner, option_id),
                )
                if option is None:  # pragma: no cover - loader guarantees it
                    continue
                options.append({
                    "value": str(ref),
                    "name": str(
                        features.catalog.labels.get(option_id) or _humanize_id(option_id)
                    ),
                    "summary": feature_summary(
                        self.bundle, option.owner, option.id, option.summary,
                    ),
                    "source_ref": option.source_ref,
                    "available": True,
                    "unavailable_reasons": [],
                })
            result.append({
                "id": f"feature_choice:{definition.owner}:{definition.id}:{choice.id}",
                "owner": definition.owner,
                "feature_id": definition.id,
                "choice_id": choice.id,
                "name": str(
                    features.catalog.labels.get(definition.id)
                    or _humanize_id(definition.id)
                ),
                "count": choice.count,
                "options": options,
            })
        return result

    def _present_language_choices(
        self, draft: dict[str, Any], class_ref: str,
    ) -> list[dict[str, Any]]:
        """The language slots a level-1 build still has to answer.

        Options are the Standard languages (the same pool creation accepts) plus
        whatever the declaration names explicitly; a rare language is listed and
        marked unavailable rather than hidden, so "you cannot pick that" and
        "that does not exist" stay distinguishable to the player.
        """

        features = Dnd2024ClassFeatureResolver(self.bundle)
        if not class_ref:
            return []
        proxy = self._skill_choice_proxy(draft, class_ref)
        known = {
            str(ref)
            for record in draft.get("feature_choices") or []
            if isinstance(record, dict)
            for ref in record.get("selected_refs") or []
            if str(ref).startswith("language:")
        }
        known.update(
            str(ref) for ref in draft.get("language_refs") or []
            if str(ref).startswith("language:")
        )
        result: list[dict[str, Any]] = []
        for definition in features.features_for(proxy):
            choice = definition.choice
            if choice is None or choice.kind != "language":
                continue
            declared = set(choice.enabled_options)
            options: list[dict[str, Any]] = []
            for entity in self.bundle.list("language"):
                ref = f"language:{entity['id']}"
                if declared and ref not in declared:
                    continue
                reasons: list[str] = []
                if not declared and entity.get("rarity") != "standard":
                    reasons.append("not_standard")
                if ref in known:
                    reasons.append("already_known")
                options.append({
                    "value": ref,
                    "name": str(entity.get("name") or _humanize_id(str(entity["id"]))),
                    "source_ref": str(entity.get("source_ref") or ""),
                    "available": not reasons,
                    "unavailable_reasons": reasons,
                })
            result.append({
                "id": f"feature_choice:{definition.owner}:{definition.id}:{choice.id}",
                "owner": definition.owner,
                "feature_id": definition.id,
                "choice_id": choice.id,
                "name": str(
                    features.catalog.labels.get(definition.id)
                    or _humanize_id(definition.id)
                ),
                "count": choice.count,
                "grants": choice.grants,
                "options": options,
            })
        return result

    def _present_skill_choices(
        self,
        draft: dict[str, Any],
        background: dict[str, Any] | None,
        class_ref: str,
    ) -> list[dict[str, Any]]:
        """The skill selections a level-1 build still has to answer.

        Only a declaration the character owns at this level is projected, so a
        Bard 2 Expertise slot never appears on a level-1 draft.  Every option in
        the pool is listed and marked unavailable with a reason code instead of
        being hidden, because "you cannot pick that yet" and "that does not
        exist" are different answers to the player.

        Availability is computed from the draft's own proficiencies, which is
        what the commit path enforces.  Nothing here is authoritative: the
        derive stage re-validates the same rules and refuses an illegal slot.
        """

        features = Dnd2024ClassFeatureResolver(self.bundle)
        if not class_ref:
            return []
        proxy = self._skill_choice_proxy(draft, class_ref)
        proficient = self._skill_proficiency_refs(draft, background)
        chosen = {
            str(ref)
            for record in draft.get("feature_choices") or []
            if isinstance(record, dict)
            for ref in record.get("selected_refs") or []
        }
        result: list[dict[str, Any]] = []
        for definition in features.features_for(proxy):
            choice = definition.choice
            if choice is None or choice.kind != "skill_proficiency":
                continue
            allowed = set(choice.enabled_options)
            options: list[dict[str, Any]] = []
            for skill in self.bundle.list("skill"):
                ref = f"skill:{skill['id']}"
                if allowed and ref not in allowed:
                    continue
                reasons: list[str] = []
                if choice.requires_proficiency and ref not in proficient:
                    reasons.append("not_proficient")
                if choice.exclude_expertise and ref in chosen:
                    reasons.append("already_expertise")
                options.append({
                    "value": ref,
                    "name": str(skill.get("name") or _humanize_id(str(skill["id"]))),
                    "source_ref": str(skill.get("source_ref") or ""),
                    "available": not reasons,
                    "unavailable_reasons": reasons,
                })
            result.append({
                "id": f"feature_choice:{definition.owner}:{definition.id}:{choice.id}",
                "owner": definition.owner,
                "feature_id": definition.id,
                "choice_id": choice.id,
                "name": str(
                    features.catalog.labels.get(definition.id)
                    or _humanize_id(definition.id)
                ),
                "count": choice.count,
                "grants": choice.grants,
                "options": options,
            })
        return result

    def finalize(self, draft: dict[str, Any]) -> dict[str, Any]:
        canonical = self.derive(draft)
        return {
            **self.project_legacy(canonical),
            "rule_binding": deepcopy(canonical["rule_binding"]),
            "ruleset_character": canonical,
        }

    def _creation_choice_kinds(
        self, *, include_pools: bool = False,
    ) -> dict[tuple[str, str], str]:
        """``{(owner, feature id): choice kind}`` for the choices creation can answer.

        Only level-1 features belong here: creation is level 1, and any later
        slot is replayed from the advancement history.  Moving a higher-level
        slot (Wizard ``scholar``, Barbarian ``primal_knowledge``, ...) into the
        level-1 rebuild makes ``plan_feature_choices`` reject it as a slot the
        level-1 character does not have, which refuses every such sheet above
        level 1.

        ``include_pools`` adds the counted pools (``eldritch_invocations``).
        Their record belongs to creation only at level 1, where the pick is a
        creation answer and nothing else carries it; from level 2 on the replay
        re-plans every pool from the advancement history, and moving the record
        into the level-1 re-derivation would validate a later-level pick against
        level 1 and refuse the card.
        """

        kinds: dict[tuple[str, str], str] = {}
        for definition in Dnd2024ClassFeatureResolver(
            self.bundle,
        ).catalog.features_by_key.values():
            if definition.choice is None:
                continue
            if definition.minimum_level > 1:
                continue
            if definition.choice.count_track and not include_pools:
                continue
            kinds.setdefault((definition.owner, definition.id), definition.choice.kind)
        return kinds

    def normalize_submission(
        self, character: dict[str, Any], *, keep_pool_records: bool = False,
    ) -> dict[str, Any]:
        """Rebuild a submitted sheet from canonical choices, never derived client values.

        ``keep_pool_records`` moves the counted-pool records into the rebuilt
        draft.  The caller sets it for a level-1 sheet, where the pool pick *is*
        a creation answer and nothing else carries it; the level-up path leaves
        it off because the replay re-plans every pool from the history.
        """

        canonical = character.get("ruleset_character")
        if not isinstance(canonical, dict):
            raise ProfessionalCharacterBlueprintRequired(
                "professional character submission is missing ruleset_character",
            )
        binding = canonical.get("rule_binding")
        if not isinstance(binding, dict):
            raise ValueError("professional character submission is missing rule_binding")
        expected_binding = {
            "rule_id": "dnd2024_srd",
            "runtime_id": "core:dnd2024",
            "runtime_version": 1,
            "content_version": self.bundle.manifest.content_version,
            "state_schema_version": 1,
        }
        if binding != expected_binding:
            raise ValueError("professional character rule binding is incompatible")
        build = canonical.get("build")
        identity = canonical.get("identity")
        if not isinstance(build, dict) or not isinstance(identity, dict):
            raise ValueError("professional character canonical choices are incomplete")
        class_levels = build.get("class_levels")
        if not isinstance(class_levels, list) or len(class_levels) != 1:
            raise ValueError("professional character must contain one class choice")
        class_level = class_levels[0]
        if not isinstance(class_level, dict):
            raise ValueError("professional character class choice is invalid")
        # 重建只搬建卡路径能校验的槽。1 级的计数池（祈唤）也是建卡答案，
        # 由调用方打开；升级路径不开，因为每一级的池都由历史重放重新规划。
        allowed_creation_keys = {
            key
            for key, kind in self._creation_choice_kinds(
                include_pools=keep_pool_records,
            ).items()
            if kind in {"skill_proficiency", "language", "feature_option"}
        }
        draft = {
            "locale": str(canonical.get("locale") or self.bundle.locale),
            "name": str(identity.get("name") or character.get("character_name") or ""),
            "level": class_level.get("level", build.get("level", 1)),
            "alignment": identity.get("alignment", "neutral"),
            "ability_method": build.get("ability_method", "standard_array"),
            "base_abilities": deepcopy(build.get("base_abilities")),
            "background_ability_bonuses": deepcopy(build.get("background_ability_bonuses")),
            "class_ref": class_level.get("class_ref"),
            "species_ref": identity.get("species_ref"),
            "background_ref": identity.get("background_ref"),
            "species_size": identity.get("size"),
            "species_choice_answers": deepcopy(build.get("species_choice_answers") or {}),
            "species_skill_refs": deepcopy(build.get("species_skill_refs") or []),
            "species_feat_refs": deepcopy(build.get("species_feat_refs") or []),
            "background_feat_ref": str(build.get("background_feat_ref") or ""),
            "class_feature_feat_choices": deepcopy(
                build.get("class_feature_feat_choices") or {}
            ),
            "feat_choice_answers": deepcopy(build.get("feat_choice_answers") or {}),
            "class_skill_refs": deepcopy(build.get("class_skill_refs") or []),
            "class_tool_refs": deepcopy(build.get("class_tool_refs") or []),
            "equipment_package_ref": build.get("equipment_package_ref"),
            "background_equipment_package_ref": build.get(
                "background_equipment_package_ref"
            ),
            "language_refs": deepcopy(build.get("language_refs") or []),
            "class_spell_choices": deepcopy(build.get("class_spell_choices")),
            # 选择槽必须一起搬回来，否则重建会静默丢掉玩家答过的槽：Expertise、
            # 二选一（Divine Order）与语言选择都不在 draft 的其它字段里。
            # 子职也要搬：子职自己的槽（Champion 的额外战斗风格）按 owner
            # 匹配，`features_for` 不知道子职就会把它们判成"这个角色没有的槽"。
            "features": {
                "subclass_ref": str(
                    (canonical.get("features") or {}).get("subclass_ref") or ""
                ),
            },
            # 只搬提交格式的四个字段——canonical 的记录还带 `granted_level`
            # 与 `grants`，那是落地信息，提交契约不接受。
            "feature_choices": [
                {
                    "owner": record.get("owner"),
                    "feature_id": record.get("feature_id"),
                    "choice_id": record.get("choice_id"),
                    "selected_refs": deepcopy(record.get("selected_refs") or []),
                }
                for record in (canonical.get("features") or {}).get(
                    "feature_choices",
                ) or []
                if isinstance(record, dict)
                # 只搬建卡路径能校验的槽（技能 / 语言 / 二选一，以及调用方
                # 打开的计数池）。`advancement_feat` 的槽由 `feat_refs` 承载，
                # 重建时从那里重新发放；一起搬进来只会被当成"这个角色没有的槽"。
                and (
                    str(record.get("owner") or ""),
                    str(record.get("feature_id") or ""),
                ) in allowed_creation_keys
            ],
        }
        return self.finalize(draft)

    def project_legacy(
        self,
        character: dict[str, Any],
        *,
        features: Dnd2024ClassFeatureResolver | None = None,
    ) -> dict[str, Any]:
        class_ref = character["build"]["class_levels"][0]["class_ref"]
        species_ref = character["identity"]["species_ref"]
        background_ref = character["identity"]["background_ref"]
        resolver = (
            features if features is not None else Dnd2024ClassFeatureResolver(self.bundle)
        )
        class_entity = self._required_entity(class_ref, "class")
        species = self._required_entity(species_ref, "species")
        background = self._required_entity(background_ref, "background")
        skills = []
        proficient_refs = set(character["proficiencies"]["skill_refs"])
        for skill_id, bonus in character["proficiencies"]["skill_values"].items():
            if f"skill:{skill_id}" not in proficient_refs:
                continue
            skill = self._required_entity(f"skill:{skill_id}", "skill")
            skills.append({"name": skill.get("name", skill_id), "value": bonus})
        equipment = []
        inventory = []
        for grant in character["equipment"].get("item_grants", []):
            item_ref = str(grant.get("item_ref") or "")
            item = self._required_entity(item_ref, "item")
            row = {
                "name": item.get("name", _ref_id(item_ref, "item")),
                "type": item.get("item_type", "item"),
                "qty": int(grant.get("quantity", 1) or 1),
                "item_ref": item_ref,
                "rarity": str(item.get("rarity") or "none"),
                "requires_attunement": bool(item.get("requires_attunement", False)),
            }
            if item.get("damage"):
                row["damage_dice"] = item["damage"]
            requirement = normalise_attunement_requirement(item)
            if requirement is not None:
                row["attunement_requirement"] = requirement
                row["attunement_requirement_text"] = attunement_requirement_text(
                    self.bundle, requirement,
                )
            if item.get("item_type") in {"weapon", "armor", "shield", "focus"}:
                equipment.append(row)
            else:
                inventory.append(row)
        return {
            "character_name": character["identity"]["name"],
            "rule_id": "dnd2024_srd",
            "race": species.get("name", _ref_id(species_ref, "species")),
            "class": class_entity.get("name", _ref_id(class_ref, "class")),
            "level": character["build"]["level"],
            "identity": {
                "origin": species.get("name", _ref_id(species_ref, "species")),
                "archetype": class_entity.get("name", _ref_id(class_ref, "class")),
                "background": background.get(
                    "name", _ref_id(background_ref, "background")
                ),
            },
            "background": background.get(
                "name", _ref_id(background_ref, "background")
            ),
            "attributes": deepcopy(character["abilities"]),
            "skills": skills,
            "hp": character["resources"]["hp"],
            "max_hp": character["resources"]["max_hp"],
            "deceased": "dead" in character.get("conditions", {}),
            "armor_class": character["derived"]["armor_class"],
            "equipment": equipment,
            "inventory": inventory,
            "gold": character["equipment"]["coins_gp"],
            "currency": {"amount": character["equipment"]["coins_gp"]},
            # 职业能力与职业资源是规则运行时对用户可见的投影；数值本身仍以
            # ruleset_character.resources.class 为唯一权威，这里只做展示。
            # 投影形状由 feature boundary 定义一次，live equipment reconcile 复用同一份。
            **resolver.projection_fields(character),
            # 永久修正的来源账本（手册/宝典研读等）；数值仍在 canonical.abilities，
            # 这里只投影给角色卡展示「这条加成从哪来」。无记录时不发这个键。
            **permanent_modifier_projection(self.bundle, character),
        }

    def _validate_choice_refs(
        self,
        raw: Any,
        *,
        choice: dict[str, Any],
        kind: str,
        label: str,
        errors: list[str],
    ) -> list[str]:
        required_count = int(choice.get("count", 0) or 0)
        if not required_count:
            if raw not in (None, []):
                errors.append(f"{label} choices are not available")
            return []
        if not isinstance(raw, list):
            errors.append(f"{label}_refs must be an array")
            return []
        if any(not isinstance(ref, str) for ref in raw):
            errors.append(f"{label} choices must be string references")
            return []
        if len(raw) != required_count or len(set(raw)) != required_count:
            errors.append(f"{label} requires exactly {required_count} different choices")
        allowed = set(choice.get("allowed_refs") or [])
        category = str(choice.get("category") or "")
        if kind == "feat" and category:
            if allowed:
                errors.append(
                    f"{label} must name allowed_refs or category, not both"
                )
            else:
                from src.rulesets.dnd2024.features.catalog import (
                    FeatCatalogError,
                    feat_entities,
                )

                try:
                    allowed = {
                        f"feat:{feat_id}"
                        for feat_id, entity in feat_entities(self.bundle).items()
                        if str(entity.get("category")) == category
                    }
                except FeatCatalogError as exc:
                    errors.append(str(exc))
                    allowed = set()
        if any(ref not in allowed for ref in raw):
            errors.append(f"{label} choice is not allowed")
        for ref in raw:
            self._entity_from_ref(ref, kind, errors)
        return raw

    def _entity_from_ref(
        self,
        raw: Any,
        kind: str,
        errors: list[str],
    ) -> dict[str, Any] | None:
        ref = str(raw or "")
        entity_id = _ref_id(ref, kind)
        if not entity_id:
            errors.append(f"{kind}_ref must use {kind}:<id>")
            return None
        entity = self.bundle.get(kind, entity_id)
        if entity is None:
            errors.append(f"unknown {kind} reference: {ref}")
        return entity

    def _required_entity(self, ref: str, kind: str) -> dict[str, Any]:
        entity = self.bundle.get(kind, _ref_id(ref, kind))
        if entity is None:
            raise ValueError(f"unknown {kind} reference: {ref}")
        return entity

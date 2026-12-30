"""Shrink-only baseline for concrete-feature coupling in the D&D 2024 combat package.

The package owns its mechanics, so naming a feature is not a defect by itself.
This baseline records every concrete feature name and every per-action switch so
that *new* ones are a reviewed decision instead of an accident.  Entries must
only be removed, and each removal must accompany the refactor that removes it
(GAP-43: one declaration, shared cost).

Do not add an entry just to make a feature PR pass.  Register it here only when
the PR explains why the new branch cannot wait for the GAP-43 migration.
"""

from __future__ import annotations

from scripts.architecture_fitness import DependencyDebt

#: Registered with #841 (S0-F30, 2026-11-25): the five long-lived features were
#: in flight before this baseline existed.  Their kinds and intent keys are the
#: first migration list of GAP-43, not a pattern to copy.
#:
#: Registered with #847 (S0-F28, 2026-11-25): the Metamagic intent switch and the
#: Sorcery Incarnate / Arcane Apotheosis reads were in flight before this baseline
#: existed.  They leave with GAP-43 C (attack and cast declarations) and the spell
#: option table; Innate Sorcery itself is already a registered kind.
#:
#: Visible since 2026-11-26, when the scanner also learned ``x.get("kind")`` and
#: ``x["kind"]``: eight kind branches that were already there and could not be
#: seen.  They are registered as they are, not as new debt.  Comparisons with an
#: actor kind (``player`` / ``enemy`` / ``companion``) are not recorded: that is the
#: engine telling a player from an enemy, not a rule written for one feature.
#:
#: Registered with the purchased move (S0-MM9C, 2026-12-01): a move intent may now
#: name the stat-block action paying for it, so `action_id` is read where the move
#: is validated and where it is settled.
#:
#: Registered with the enemy shape change (S0-MM9B, 2026-12-01): one new intent
#: verb, because an enemy's form is combat state with a different owner than Wild
#: Shape's character-level form.  It reads ``actor_id`` and ``form_id``; the intent
#: validation reads ``form_id`` as well.
#:
#: Registered with #871 (S0-F17, 2026-11-26): the Cunning Strike executor dispatches on
#: the hit-condition row's kind.  It leaves when hit conditions become declarations
#: on the ATTACK_DECLARATIONS table (GAP-48, the panel work #871 lists as its
#: remaining half).
#:
#: Re-keyed by the ``combat/resolution.py`` split: the spell pipeline and hit
#: settlement moved verbatim into ``spell_resolution.py`` and ``hit_resolution.py``,
#: and their entries moved with them.  Five intent keys (``actor_id``, ``intent_id``,
#: ``slot_level``, ``spend_luck``, ``target_id``) are now read from two files instead
#: of one, so the total grows by six while no read is added or forgiven: it is the
#: same debt sitting on both sides of a new boundary.  Those keys leave with the rest
#: of the intent switches in GAP-43 C.
#:
#: Registered with S0-F32 (2026-11-27): ``spell_push_ft`` is the player's choice
#: of how far Repelling Blast pushes (0-10).  The distance cannot be derived from
#: the declaration alone -- the option says "up to 10", the player says how many
#: -- so the field has to exist.  Everything else about the option (which cantrip
#: it is bound to, the cap) is discovered from the declaration, which is why no
#: ``feature_literal`` entry was added with it.
#:
#: The ``feature_value:feral_senses`` entry left in the same change: the sense
#: scan reads ``<code>_range_ft`` off any owned feature, so combat no longer
#: names that feature.
#:
#: One entry per (file, category, symbol), generated from the current package.
#: Categories: kind_branch, feature_branch, feature_literal, intent_switch.
#:
#: Re-keyed by the ``combat/engine.py`` split: the six feature_literal reads
#: below moved verbatim into ``combat/availability.py`` together with
#: ``available_intents`` and the rest of the availability surface.  The engine
#: keeps ``feature_value:relentless_hunter`` and its intent switches, so a pure
#: move leaves the total unchanged.
COMBAT_COUPLING_ALLOWLIST: frozenset[DependencyDebt] = frozenset({
    DependencyDebt("src/rulesets/dnd2024/combat/availability.py", "feature_literal", "feature_value:foe_slayer"),
    DependencyDebt("src/rulesets/dnd2024/combat/availability.py", "feature_literal", "has_feature:brutal_strike"),
    DependencyDebt("src/rulesets/dnd2024/combat/availability.py", "feature_literal", "has_feature:improved_brutal_strike"),
    DependencyDebt("src/rulesets/dnd2024/combat/availability_helpers.py", "feature_literal", "has_feature:lands_aid"),
    DependencyDebt("src/rulesets/dnd2024/combat/check_modes.py", "feature_literal", "feature_value:precise_hunter"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "intent_switch", "spell_push_ft"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "intent_switch", "spell_push_ft"),
    # S0-F34c: Eldritch Smite 的 Prone 是可选，选不选只能由意图声明；读取点
    # 与 `spell_push_ft` 同一形状（结算 + 校验）。等 GAP-43 把法术意图键迁到
    # 声明层时一起搬。
    # ``origin`` 是一个战场坐标，不是特性词汇：守护它的 capability 校验必须读
    # 这个字段才能判距离。登记在此而不是让 validation 去猜目标。
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "origin"),
    # S0-F7R: the mastery registry names its own effect kinds, and the commit
    # step branches on them.  Both are data about a *declaration*, not a
    # feature name, so they belong to the mastery module rather than to
    # combat at large -- registered here so the debt is visible.
    DependencyDebt("src/rulesets/dnd2024/combat/hit_resolution.py", "kind_branch", "save_condition"),
    DependencyDebt("src/rulesets/dnd2024/combat/weapon_masteries.py", "kind_branch", "light_extra_as_action"),
    # S0-F7C: Cleave is a granted attack, declared on the follow-up attack
    # itself.  Three files read that declaration and the registry names its
    # kind; all of it is data about a declaration, not a feature name.
    DependencyDebt("src/rulesets/dnd2024/combat/attack_resolution.py", "intent_switch", "cleave_from"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "cleave_from"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "intent_switch", "cleave_from"),
    DependencyDebt("src/rulesets/dnd2024/combat/weapon_masteries.py", "kind_branch", "granted_attack"),
    # S0-MM5: the pool shape is a fourth multiattack form; the engine names it
    # where it expands parts, and the importer names it where it parses.
    DependencyDebt("src/rulesets/dnd2024/combat/view.py", "intent_switch", "sequence"),
    DependencyDebt("src/rulesets/dnd2024/combat/check_windows.py", "feature_literal", "feature_value:bardic_inspiration"),
    DependencyDebt("src/rulesets/dnd2024/combat/check_windows.py", "feature_literal", "feature_value:cutting_words"),
    DependencyDebt("src/rulesets/dnd2024/combat/check_windows.py", "feature_literal", "feature_value:peerless_skill"),
    DependencyDebt("src/rulesets/dnd2024/combat/check_windows.py", "feature_literal", "has_feature:countercharm"),
    DependencyDebt("src/rulesets/dnd2024/combat/check_windows.py", "feature_literal", "has_feature:cutting_words"),
    DependencyDebt("src/rulesets/dnd2024/combat/check_windows.py", "feature_literal", "has_feature:dark_ones_own_luck"),
    DependencyDebt("src/rulesets/dnd2024/combat/check_windows.py", "feature_literal", "has_feature:peerless_skill"),
    DependencyDebt("src/rulesets/dnd2024/combat/check_windows.py", "intent_switch", "intent_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/check_windows.py", "intent_switch", "option"),
    # GAP-43 D: re-key existing reads moved with divine actions and spell healing.
    DependencyDebt("src/rulesets/dnd2024/combat/check_windows.py", "kind_branch", "death_save"),
    DependencyDebt("src/rulesets/dnd2024/combat/divine_actions.py", "feature_literal", "feature_value:blessed_healer"),
    DependencyDebt("src/rulesets/dnd2024/combat/divine_actions.py", "feature_literal", "feature_value:disciple_of_life"),
    DependencyDebt("src/rulesets/dnd2024/combat/divine_actions.py", "feature_literal", "feature_value:lay_on_hands"),
    DependencyDebt("src/rulesets/dnd2024/combat/divine_actions.py", "feature_literal", "feature_value:restoring_touch"),
    DependencyDebt("src/rulesets/dnd2024/combat/divine_actions.py", "feature_literal", "has_feature:sear_undead"),
    DependencyDebt("src/rulesets/dnd2024/combat/divine_actions.py", "feature_literal", "has_feature:supreme_healing"),
    DependencyDebt("src/rulesets/dnd2024/combat/divine_actions.py", "intent_switch", "allocations"),
    DependencyDebt("src/rulesets/dnd2024/combat/divine_actions.py", "intent_switch", "damage_type"),
    DependencyDebt("src/rulesets/dnd2024/combat/divine_actions.py", "intent_switch", "healing_amount"),
    DependencyDebt("src/rulesets/dnd2024/combat/divine_actions.py", "intent_switch", "remove_conditions"),
    DependencyDebt("src/rulesets/dnd2024/combat/divine_actions.py", "intent_switch", "sear_undead"),
    DependencyDebt("src/rulesets/dnd2024/combat/divine_actions.py", "intent_switch", "spark_mode"),
    DependencyDebt("src/rulesets/dnd2024/combat/divine_actions.py", "intent_switch", "target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/enemy_forms.py", "intent_switch", "actor_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/enemy_forms.py", "intent_switch", "form_id"),
    # MC-S1: the enemy `spellcasting` verb declares its actor, action and
    # spell in the intent; validation/settlement read exactly those keys.
    DependencyDebt("src/rulesets/dnd2024/combat/enemy_spellcasting.py", "intent_switch", "actor_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/enemy_spellcasting.py", "intent_switch", "spell_ref"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_enemy_spellcasting.py", "intent_switch", "spell_ref"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "action_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/divine_actions.py", "intent_switch", "target_ids"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "feature_literal", "feature_value:relentless_hunter"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "action"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "actor_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "condition"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "duration"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "encounter_preset_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "expected_version"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "intent_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "level"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "second_target_of"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "state"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "submitted_by"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "text"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "type"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "wall_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/engine.py", "intent_switch", "weapon_swap"),
    # GAP-43 D: re-key existing reads moved with martial actions.
    DependencyDebt("src/rulesets/dnd2024/combat/hit_resolution.py", "feature_literal", "feature_value:rage"),
    DependencyDebt("src/rulesets/dnd2024/combat/hit_resolution.py", "feature_literal", "has_feature:radiant_strikes"),
    DependencyDebt("src/rulesets/dnd2024/combat/hit_resolution.py", "intent_switch", "target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/hit_resolution.py", "intent_switch", "unarmed_damage_type"),
    DependencyDebt("src/rulesets/dnd2024/combat/hit_resolution.py", "kind_branch", "cunning_strike"),
    # Relocated with the S1 size split: the miss-mastery helpers moved to hit_mastery.py.
    # Count unchanged (2 -> 2); no new debt.
    DependencyDebt("src/rulesets/dnd2024/combat/hit_mastery.py", "kind_branch", "miss_damage"),
    DependencyDebt("src/rulesets/dnd2024/combat/hit_mastery.py", "kind_branch", "unimplemented"),
    DependencyDebt("src/rulesets/dnd2024/combat/martial_actions.py", "feature_branch", "flurry_of_blows"),
    DependencyDebt("src/rulesets/dnd2024/combat/martial_actions.py", "feature_literal", "feature_value:heightened_focus"),
    DependencyDebt("src/rulesets/dnd2024/combat/martial_actions.py", "feature_literal", "has_feature:heightened_focus"),
    DependencyDebt("src/rulesets/dnd2024/combat/martial_actions.py", "feature_literal", "has_feature:open_hand_technique"),
    DependencyDebt("src/rulesets/dnd2024/combat/martial_actions.py", "intent_switch", "open_hand_choice"),
    DependencyDebt("src/rulesets/dnd2024/combat/martial_actions.py", "intent_switch", "rider_move"),
    # GAP-43 D: re-key existing reads moved with ongoing effects.
    DependencyDebt("src/rulesets/dnd2024/combat/martial_actions.py", "kind_branch", "cunning_strike"),
    DependencyDebt("src/rulesets/dnd2024/combat/martial_actions.py", "kind_branch", "open_hand"),
    DependencyDebt("src/rulesets/dnd2024/combat/martial_actions.py", "kind_branch", "quivering_palm"),
    DependencyDebt("src/rulesets/dnd2024/combat/martial_actions.py", "kind_branch", "stunning_strike"),
    DependencyDebt("src/rulesets/dnd2024/combat/ongoing_effects.py", "feature_literal", "feature_value:sacred_weapon"),
    DependencyDebt("src/rulesets/dnd2024/combat/ongoing_effects.py", "feature_literal", "has_feature:persistent_rage"),
    DependencyDebt("src/rulesets/dnd2024/combat/ongoing_effects.py", "feature_literal", "has_feature:sacred_weapon"),
    DependencyDebt("src/rulesets/dnd2024/combat/ongoing_effects.py", "intent_switch", "sacred_weapon_damage"),
    DependencyDebt("src/rulesets/dnd2024/combat/ongoing_effects.py", "intent_switch", "target_ids"),
    DependencyDebt("src/rulesets/dnd2024/combat/reaction_spells.py", "intent_switch", "actor_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/reaction_spells.py", "intent_switch", "feature_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/reaction_spells.py", "intent_switch", "intent_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/reaction_spells.py", "intent_switch", "metamagic"),
    DependencyDebt("src/rulesets/dnd2024/combat/reaction_spells.py", "intent_switch", "option"),
    # S0-F11：拨挡的重定向要在第二个窗口里选目标。这是**新增的 intent 字段**，
    # 守卫说对了。它应该在哪一步消失：GAP-43 的 answer-intent 统一方案落地后，
    # 窗口的选择项（含目标）由注册表声明，而不是从 intent 里裸读一个键。
    DependencyDebt(
        "src/rulesets/dnd2024/combat/reaction_spells.py", "intent_switch",
        "redirect_target_id",
    ),
    DependencyDebt("src/rulesets/dnd2024/combat/reaction_spells.py", "intent_switch", "slot_level"),
    DependencyDebt("src/rulesets/dnd2024/combat/reaction_spells.py", "intent_switch", "spell_ref"),
    DependencyDebt("src/rulesets/dnd2024/combat/reducer.py", "kind_branch", "attack"),
    # 4.2 第二刀（resolution.py → attack_resolution / attack_riders / saving_throws）：
    # 同一条读取按新路径改登记，条目 65 → 76。多出的 11 条不是新增读取：7 个
    # (kind, target) 因为方法分居两个模块、按文件登记时在新边界两侧各记一次
    # （actor_id / target_id / option / spend_luck / brutal_strike_effects 等）。
    # 没有新 target、没有新增豁免，条目随 GAP-43 C 一起退出。
    DependencyDebt("src/rulesets/dnd2024/combat/attack_riders.py", "feature_literal", "feature_value:brutal_strike"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_riders.py", "feature_literal", "feature_value:colossus_slayer"),
    DependencyDebt("src/rulesets/dnd2024/combat/saving_throws.py", "feature_literal", "feature_value:danger_sense"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_riders.py", "feature_literal", "feature_value:foe_slayer"),
    DependencyDebt("src/rulesets/dnd2024/combat/saving_throws.py", "feature_literal", "feature_value:holy_nimbus"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "feature_literal", "feature_value:perfect_focus"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_resolution.py", "feature_literal", "feature_value:reckless_attack"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_riders.py", "feature_literal", "feature_value:sneak_attack"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_resolution.py", "feature_literal", "feature_value:studied_attacks"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "feature_literal", "feature_value:superior_inspiration"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "feature_literal", "feature_value:thiefs_reflexes"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "feature_literal", "has_feature:archdruid"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "feature_literal", "has_feature:beast_spells"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_resolution.py", "feature_literal", "has_feature:brutal_strike"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_riders.py", "feature_literal", "has_feature:brutal_strike"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_riders.py", "feature_literal", "has_feature:colossus_slayer"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_riders.py", "feature_literal", "has_feature:frenzy"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "feature_literal", "has_feature:heroic_warrior"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_resolution.py", "feature_literal", "has_feature:improved_brutal_strike"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_riders.py", "feature_literal", "has_feature:improved_brutal_strike"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "feature_literal", "has_feature:perfect_focus"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_resolution.py", "feature_literal", "has_feature:reckless_attack"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_riders.py", "feature_literal", "has_feature:sneak_attack"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "feature_literal", "has_feature:superior_inspiration"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "feature_literal", "has_feature:uncanny_metabolism"),
    DependencyDebt("src/rulesets/dnd2024/combat/saving_throws.py", "intent_switch", "ability"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_resolution.py", "intent_switch", "actor_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_riders.py", "intent_switch", "actor_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "actor_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/saving_throws.py", "intent_switch", "actor_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "adventure_binding"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_resolution.py", "intent_switch", "attack_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_resolution.py", "intent_switch", "brutal_strike_effects"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_riders.py", "intent_switch", "brutal_strike_effects"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "capability_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "check"),
    DependencyDebt("src/rulesets/dnd2024/combat/saving_throws.py", "intent_switch", "check_cost"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "condition"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "damage_targets"),
    DependencyDebt("src/rulesets/dnd2024/combat/saving_throws.py", "intent_switch", "dc"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "decision_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "distance"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "encounter_instance_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "encounter_preset_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "enemies"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "equipment_mode"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "equipment_modes"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "form_ref"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "heal_target"),
    DependencyDebt("src/rulesets/dnd2024/combat/initiative.py", "intent_switch", "initiative_choices"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "intent_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "item_ref"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "mode"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "mounted_player_ids"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "option"),
    DependencyDebt("src/rulesets/dnd2024/combat/saving_throws.py", "intent_switch", "option"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "origin"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "origin_step_id"),
    # ``drag_target_id`` 与 ``origin`` 同类：它是移动意图的几何参数（拖着谁走），
    # 不是特性词汇。校验与结算都必须读它才能算价格与位置。
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "drag_target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "drag_target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "player_positions"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_resolution.py", "intent_switch", "reckless_attack"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_resolution.py", "intent_switch", "sacred_weapon_damage"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_riders.py", "intent_switch", "second_target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "self_restoration_condition"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "slot_level"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_resolution.py", "intent_switch", "spend_luck"),
    DependencyDebt("src/rulesets/dnd2024/combat/saving_throws.py", "intent_switch", "spend_luck"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_resolution.py", "intent_switch", "target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_riders.py", "intent_switch", "target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/saving_throws.py", "intent_switch", "target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/attack_resolution.py", "intent_switch", "two_handed"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "intent_switch", "via_fleet_step"),
    DependencyDebt("src/rulesets/dnd2024/combat/resolution.py", "kind_branch", "normal"),
    # GAP-43 D: re-key existing reads moved with support actions.
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "feature_literal", "feature_value:evasion"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "feature_literal", "feature_value:improved_blessed_strikes"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "feature_literal", "feature_value:improved_elemental_fury"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "feature_literal", "feature_value:potent_spellcasting"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "feature_literal", "feature_value:relentless_rage"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "feature_literal", "has_feature:arcane_apotheosis"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "feature_literal", "has_feature:improved_blessed_strikes"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "feature_literal", "has_feature:improved_elemental_fury"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "feature_literal", "has_feature:potent_spellcasting"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "feature_literal", "has_feature:relentless_rage"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "feature_literal", "has_feature:sorcery_incarnate"),
    # S0-SP: re-key the existing `supreme_healing` read moved verbatim with the
    # healing settlement extracted out of `spell_resolution.py` into
    # `spell_healing.py` (same debt, different file; total unchanged).
    DependencyDebt("src/rulesets/dnd2024/combat/spell_healing.py", "feature_literal", "has_feature:supreme_healing"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "intent_switch", "actor_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "intent_switch", "cantrip_temp_hp_target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "intent_switch", "damage_type"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "intent_switch", "intent_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "intent_switch", "metamagic"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "intent_switch", "overchannel"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "intent_switch", "resist_type"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "intent_switch", "retarget_mark"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "intent_switch", "slot_level"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "intent_switch", "spell_ref"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "intent_switch", "spend_luck"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "intent_switch", "target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/spell_resolution.py", "intent_switch", "target_ids"),
    DependencyDebt("src/rulesets/dnd2024/combat/support_actions.py", "feature_literal", "feature_value:bardic_inspiration"),
    DependencyDebt("src/rulesets/dnd2024/combat/triggered_spells.py", "feature_literal", "feature_value:smite_of_protection"),
    DependencyDebt("src/rulesets/dnd2024/combat/triggered_spells.py", "feature_literal", "has_feature:smite_of_protection"),
    # 4.3（validation.py → 五个 validation_* mixin）：同一条读取按新路径改登记，
    # 条目 85 → 101。多出的 16 条不是新增读取：11 个 intent key 因为方法分居
    # 两个模块，按文件登记时在新边界两侧各记一次（actor_id / condition / mode /
    # slot_level / spell_ref / target_id 等）。它们和其余 intent switch 一起在
    # GAP-43 C 退出。没有任何新 target，也没有新增豁免。
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "feature_literal", "feature_value:brutal_strike"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "feature_literal", "feature_value:empowered_strikes"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "feature_literal", "feature_value:horde_breaker"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "feature_literal", "feature_value:improved_blessed_strikes"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "feature_literal", "feature_value:improved_brutal_strike"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "feature_literal", "feature_value:open_hand_technique"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "feature_literal", "feature_value:reckless_attack"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "feature_literal", "feature_value:stunning_strike"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "feature_literal", "feature_value:superior_hunters_prey"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "feature_literal", "has_feature:arcane_apotheosis"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "feature_literal", "has_feature:brutal_strike"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "feature_literal", "has_feature:horde_breaker"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "feature_literal", "has_feature:improved_blessed_strikes"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "feature_literal", "has_feature:improved_brutal_strike"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "feature_literal", "has_feature:metamagic"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "feature_literal", "has_feature:open_hand_technique"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "feature_literal", "has_feature:reckless_attack"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "feature_literal", "has_feature:sorcery_incarnate"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "feature_literal", "has_feature:stunning_strike"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "feature_literal", "has_feature:superior_hunters_prey"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_choices.py", "intent_switch", "ability"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "action"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "actor_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "intent_switch", "actor_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_forms.py", "intent_switch", "actor_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "intent_switch", "brutal_strike_effects"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "intent_switch", "cantrip_temp_hp_target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "capability_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_choices.py", "intent_switch", "capability_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_movement.py", "intent_switch", "check"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_choices.py", "intent_switch", "check_cost"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "condition"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_movement.py", "intent_switch", "condition"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_forms.py", "intent_switch", "damage_targets"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "intent_switch", "damage_type"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_choices.py", "intent_switch", "dc"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "decision_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "distance"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "duration"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "encounter_instance_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "encounter_preset_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "enemies"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_forms.py", "intent_switch", "equipment_mode"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_forms.py", "intent_switch", "equipment_modes"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "expected_version"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_forms.py", "intent_switch", "form_ref"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_forms.py", "intent_switch", "heal_target"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_setup.py", "intent_switch", "initiative_choices"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "intent_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "item_ref"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "level"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "intent_switch", "metamagic"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "mode"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "mounted_player_ids"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "open_hand_choice"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "intent_switch", "open_hand_choice"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "option"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_forms.py", "intent_switch", "origin"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "intent_switch", "overchannel"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "player_positions"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "intent_switch", "reckless_attack"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "intent_switch", "resist_type"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "intent_switch", "retarget_mark"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "rider_move"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "ritual"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "intent_switch", "second_target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "second_target_of"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "intent_switch", "second_target_of"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_choices.py", "intent_switch", "self_restoration_condition"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "intent_switch", "slot_level"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_choices.py", "intent_switch", "spell_ref"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_forms.py", "intent_switch", "spell_ref"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "intent_switch", "spell_ref"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "intent_switch", "spend_luck"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_choices.py", "intent_switch", "spend_luck"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "intent_switch", "spend_luck"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "submitted_by"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "intent_switch", "target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "intent_switch", "target_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "intent_switch", "target_ids"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_movement.py", "intent_switch", "action_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_movement.py", "intent_switch", "form_id"),
    # S0-GEO7 E5: 门只有"id + 状态"两个字段，而它必须被读到才能作答。
    # 登记在这里让债务可见，而不是把它藏进一个通用的 intent 字典。
    DependencyDebt("src/rulesets/dnd2024/combat/validation_movement.py", "intent_switch", "state"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_movement.py", "intent_switch", "wall_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_spells.py", "intent_switch", "teleport_distance"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "temporary_encounter"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "text"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "intent_switch", "two_handed"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "type"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "intent_switch", "unarmed_damage_type"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation.py", "intent_switch", "via_fleet_step"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_attack.py", "intent_switch", "weapon_swap"),
    # S0-F31: not a feature branch but a *rejection*. Combat has no 10-minute
    # casting mode; ignoring the flag would silently waive it, so the key is read
    # only to refuse. It cannot wait for GAP-43: dropping the read turns a
    # fail-closed rejection into a silent rules change.
    DependencyDebt("src/rulesets/dnd2024/combat/view.py", "feature_literal", "has_feature:hunters_lore"),
    DependencyDebt("src/rulesets/dnd2024/combat/view.py", "intent_switch", "action_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/view.py", "intent_switch", "attack_id"),
    DependencyDebt("src/rulesets/dnd2024/combat/view.py", "intent_switch", "choice"),
    DependencyDebt("src/rulesets/dnd2024/combat/view.py", "intent_switch", "weapon_ref"),
    # GAP-31：decision.resolve 结算前要知道它回答的是否是传奇抗性待决窗口，
    # 以便跳过重复的回合收尾后处理；读取的 `decision_id` 属 answer-intent
    # 统一方案，随 GAP-43 C 迁移一起消失。
    DependencyDebt("src/rulesets/dnd2024/combat/legendary_resistance.py", "intent_switch", "decision_id"),
    # LA-S1: the two new legendary-action window verbs.  Each remaining key is
    # the payload of the new `legendary_action` / `legendary_action.skip`
    # contract that no shared helper owns yet: the validation mixin reads the
    # submitted verb (`type`) and the window the GM is resolving (`window_id`);
    # the displacement reader reads the requested landing (`target_cell`,
    # `distance`, `teleport_distance`).  Actor/option/target/attack/id reads go
    # through the shared `legendary_action_*` payload helpers.  They leave with
    # GAP-43 C when the window verbs move to declarations.
    DependencyDebt("src/rulesets/dnd2024/combat/legendary_displacement.py", "intent_switch", "distance"),
    DependencyDebt("src/rulesets/dnd2024/combat/legendary_displacement.py", "intent_switch", "target_cell"),
    DependencyDebt("src/rulesets/dnd2024/combat/legendary_displacement.py", "intent_switch", "teleport_distance"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_legendary_actions.py", "intent_switch", "type"),
    DependencyDebt("src/rulesets/dnd2024/combat/validation_legendary_actions.py", "intent_switch", "window_id"),
})

#: Intent types the combat contract declares.  A new intent type is a new public
#: verb; it belongs in the same reviewed decision as a new per-feature branch.
DECLARED_INTENT_TYPES: frozenset[str] = frozenset({
    "ability_check",
    "activate_item",
    "attack",
    "cast_spell",
    "class_capability",
    "combat.end",
    "combat.message",
    "combat.set_cover",
    "combat.set_door",
    "combat.set_obscurement",
    "combat.set_surface",
    "combat.start",
    "dash",
    "death_save",
    "decision.resolve",
    # S0-MM17: detach an attached creature (movement by the attached creature,
    # or an action by its host / a creature within 5 feet).
    "detach",
    # S0-MM19: swallow a Grappled creature; crawl out of a dead swallower.
    "swallow",
    "swallow_escape",
    # S0-MM22: a stat block teleport action (blink dog / marilith / balor /
    # nalfeshnee) spends a pool and lands by the shared teleport plan.
    "teleport",
    # S0-MM23: Rampage, the bonus action armed by damaging a Bloodied creature
    # (half-Speed movement + one named free attack).
    "rampage",
    "disengage",
    "dodge",
    # The GM declines a requested encounter. Registered together with the
    # intent: before it, a pending request could only be cleared by fighting.
    "encounter.dismiss",
    "encounter.ready",
    "encounter.unready",
    "end_turn",
    "escape",
    "familiar_attack",
    "form.change",
    "gm_condition",
    "hide",
    "land_aid",
    # LA-S1: the GM resolves an open legendary action window.
    "legendary_action",
    "legendary_action.skip",
    "move",
    "multiattack",
    "save_action",
    # MC-S1: enemy casts from the printed spell list on its stat block.
    "spellcasting",
    "stabilize",
    "stand_up",
    "superior_hunters_prey",
})

import type { RulesetCombatActor } from './playContract'

export interface RulesetEnemySpellcastingSpell {
  spell_ref: string
  spell_id: string
  name: string
  level: number
  slot_level: number
  available: boolean
  blocked_reason: string
  usage: { per_day: number } | null
  remaining: number | null
  casting_time?: string
  range?: number
  mode?: string
  target_side?: string
  target_count?: number
  repeat_targets?: boolean
  target_scope?: string
  shape?: string
  origin_mode?: string
  size_ft?: number
  chosen_subject?: boolean
  area_anchor?: string
  area_aim?: 'point' | 'angle'
  length_ft?: number
  width_ft?: number
  resist_choice?: string[]
  damage_type_choice?: string[]
}

export interface RulesetEnemySpellcastingAction {
  type: 'spellcasting'
  label?: string
  actor_id?: string
  action_id: string
  cost?: string
  save_dc?: number
  attack_bonus?: number
  targets?: RulesetCombatActor[]
  spells: RulesetEnemySpellcastingSpell[]
}

export interface RulesetLegendaryActionDisplacement {
  kind: 'move' | 'teleport'
  fraction?: string
  provokes?: boolean
  up_to_ft?: number
}

/** One printed option row projected for the open legendary action window. */
export interface RulesetLegendaryActionRow {
  type: 'legendary_action'
  expected_version?: number
  window_id: string
  actor_id: string
  actor_name?: string
  option_id: string
  label?: string
  cost?: number
  available?: boolean
  blocked_reason?: string
  uses_left?: number
  effect_kind?: string
  targets?: RulesetCombatActor[]
  attack_ids?: string[]
  attack_names?: Record<string, string>
  displacement?: RulesetLegendaryActionDisplacement
  area?: { shape?: string; size_ft?: number }
  max_targets?: number
  max_target_size?: string
  range_ft?: number
  requires_sight?: boolean
  spell?: string
  name?: string
  spell_ref?: string
  spell_id?: string
  level?: number
  slot_level?: number
  casting_time?: string
  mode?: string
  target_side?: string
  target_count?: number
  repeat_targets?: boolean
  target_scope?: string
  shape?: string
  origin_mode?: string
  size_ft?: number
  chosen_subject?: boolean
  area_anchor?: string
  area_aim?: 'point' | 'angle'
  length_ft?: number
  width_ft?: number
  resist_choice?: string[]
  damage_type_choice?: string[]
}

/** The window's single skip verb (GM only). */
export interface RulesetLegendaryActionSkipRow {
  type: 'legendary_action.skip'
  expected_version?: number
  window_id: string
  label?: string
}

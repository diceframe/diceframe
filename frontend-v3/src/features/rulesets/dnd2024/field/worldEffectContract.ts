/** E2: cross-scene world effect records projected to the field panel. */
export interface RulesetWorldEffectDeclaration {
  kind: string
  label: string
  scene?: string
  anchor?: string
  gm_confirmed?: boolean
}

export interface RulesetWorldEffect {
  effect_id: string
  effect: string
  spell_ref?: string
  spell_name?: string
  source?: string
  actor_id?: string
  slot_level?: number
  adjudication_id?: string
  declarations?: RulesetWorldEffectDeclaration[]
  detail?: Record<string, unknown>
  visibility?: string
  status?: string
  duration_kind?: string
  created_at_minute?: number
  expires_at_minute?: number
  ended_at_minute?: number
  end_reason?: string
}

export interface RulesetWorldEffectOption {
  effect: string
  spell_ref?: string
  name?: string
  visibility?: string
  target_kind?: string
  slot_levels?: number[]
}

export interface RulesetWorldEffectView {
  effects?: RulesetWorldEffect[]
  options?: RulesetWorldEffectOption[]
}

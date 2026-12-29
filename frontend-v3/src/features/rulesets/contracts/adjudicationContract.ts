/**
 * Ruleset-agnostic adjudication projection contracts shared by generic play
 * views and ruleset-specific UI modules.
 */

export interface RulesetAdjudicationDeclaration {
  kind: string
  label: string
  scene?: string
  anchor?: string
  gm_confirmed?: boolean
}

export interface RulesetAdjudicationAutoFact {
  slot: string
  target?: string
  id?: string
  fact_id?: string
}

export interface RulesetAdjudication {
  adjudication_id: string
  status: 'pending' | 'resolved' | string
  actor_id: string
  spell_ref: string
  spell_name?: string
  level?: number
  slot_level?: number
  ritual?: boolean
  target_ids?: string[]
  declarations?: RulesetAdjudicationDeclaration[]
  auto_facts?: RulesetAdjudicationAutoFact[]
  created_at_minute?: number
  resolved_at_minute?: number
  text?: string
  description?: string
  school?: string
  casting_time?: string
  range_text?: string
  duration?: string
  concentration?: boolean
  components?: string[]
  material_text?: string
  branch?: string
  request_text?: string
  hint?: string
  material_check?: string
  actions?: { resolve?: Record<string, unknown> }
}

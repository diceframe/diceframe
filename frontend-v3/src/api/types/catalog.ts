import type { SceneImageRef } from './media'

export interface RuleSummary {
  rule_id: string
  rule_name?: string
  rule_name_en?: string
  name?: string
  display_name?: string
  description?: string
  description_en?: string
  gm_title?: string
  category?: string
  tags?: string[]
  mechanics?: string
  dice?: string
  dice_system?: string
  combat_model?: string
  currency_name?: string
  custom?: boolean
  plugin_id?: string
  plugin_name?: string
  attributes?: Array<Record<string, unknown>> | Record<string, unknown>
  ruleset_runtime?: { id?: string; version?: string; capabilities?: Record<string, unknown> } | null
  experience?: {
    tier?: 'story' | 'classic' | 'tactical'; playstyle?: 'story' | 'combat' | 'investigation'
    dice_hint_key?: 'none' | 'd20' | 'd100' | 'generic'; caution_key?: 'investigation'
    dice_hint?: string | Record<string, string>; caution?: string | Record<string, string>
  } | null
  [key: string]: unknown
}

export interface WorldSummary {
  id?: string
  world_id?: string
  name?: string
  world_name?: string
  description?: string
  language?: string
  source?: string
  rule_id?: string
  default_rule?: string
  scene_image?: SceneImageRef | null
}

export interface LorebookCard {
  id: string
  name: string
  primary?: boolean
  enabled?: boolean
  entry_count?: number
  scope?: string; language?: string
  ref?: { source_kind: string; source_id: string; kind: string; id: string; digest?: string }
}

export interface LoreEntry {
  id?: string
  name: string
  type?: string
  content: string
  keywords?: string[] | string
  tier?: string
  enabled?: boolean
  is_constant?: boolean
  visibility?: string
  visible_to?: string[]
  [key: string]: unknown
}

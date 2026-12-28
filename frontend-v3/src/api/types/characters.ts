import type { CharacterPortrait } from './media'

export interface CharacterSkill {
  name: string
  value?: number
  effect?: string
  id?: string
  improvable?: boolean
  [key: string]: unknown
}

export interface CharacterItem {
  name?: string; type?: string; damage?: number; damage_dice?: string
  slot?: string; quality?: string; qty?: number; effect?: string
  category?: string; note?: string; rarity?: string
  requires_attunement?: boolean; attuned?: boolean
  attunement_state?: string; attunement_requirement_text?: string
  [key: string]: unknown
}

export interface CharacterSheet {
  character_name?: string
  race?: string
  class?: string
  level?: number
  xp?: number
  level_up_points?: number
  hp?: number
  max_hp?: number
  mp?: number
  max_mp?: number
  san?: number
  max_san?: number
  gold?: number
  currency?: { amount?: number; label?: string; name?: string; unit?: string; base_unit?: string }
  resources?: Record<string, { current?: number; max?: number; min?: number }>
  attributes?: Record<string, number>
  skills?: Array<string | CharacterSkill>
  background?: string
  equipment?: CharacterItem[]
  inventory?: CharacterItem[]
  key_items?: CharacterItem[]
  conditions?: string[]; death_saves?: { successes?: number; failures?: number }
  portrait?: CharacterPortrait | null
  permanent_modifiers?: Array<{ id: string; kind: string; source_ref: string; name: string; effects: Array<{ op: string; ability: string; ability_name: string; bonus: number; maximum: number; before?: number; after?: number }>; applied_revision?: number }>
  [key: string]: unknown
}

export interface PlayerSeat {
  user_id: string
  character_name: string
  character_sheet?: CharacterSheet
  control?: { mode?: 'human' | 'ai' | 'unclaimed' | string; temporary?: boolean }
  has_acted?: boolean
  acted?: boolean
  status?: string
  is_gm?: boolean
  [key: string]: unknown
}

export interface CharacterCard {
  id?: string
  card_id?: string
  character_name: string
  rule_id?: string
  rule_name?: string
  race?: string
  class?: string
  level?: number
  background?: string
  source?: string
  created_at?: number | string
  updated_at?: number | string
  portrait?: CharacterPortrait | null
  card_preview?: {
    level?: number
    subtitle?: string
    tagline?: string
    highlights?: Array<{ key: string; value: string | number }>
  }
  [key: string]: unknown
}

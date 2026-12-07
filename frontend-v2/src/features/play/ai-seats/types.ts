import type { RoleplayProfile } from '@/api/types'

export type AISeatStyle = 'character' | 'concise' | 'cautious' | 'bold' | 'supportive' | 'inquisitive' | 'dramatic'
export type AISeatSpeechMode = 'action_and_dialogue' | 'action_only'

export interface AISeatSettings {
  provider_ref: string | null
  model: string | null
  style: AISeatStyle | null
  speech_mode?: AISeatSpeechMode | null
  custom_note?: string | null
}

export interface AISeatView {
  ready: boolean
  reason: string
  provider_ref?: string
  provider_name?: string
  model?: string
  style?: AISeatStyle
  speech_mode?: AISeatSpeechMode
  custom_note?: string
  roleplay_profile?: RoleplayProfile
  settings: Partial<AISeatSettings>
  inherits: boolean
  generating: boolean
  retry_reason: string
  last_outcome?: { status: 'added' | 'skipped' | 'fallback'; reason: string; round: number } | null
}

export interface AISeatResponse {
  ok: boolean
  revision: number
  defaults: AISeatSettings
  seats: Record<string, AISeatView>
  providers: Array<{ id: string; name: string; models: string[] }>
  styles: AISeatStyle[]
  speech_modes?: AISeatSpeechMode[]
  application?: { provider_ref?: string; model?: string }
  combat_policy?: string
}

const styles: AISeatStyle[] = ['character', 'concise', 'cautious', 'bold', 'supportive', 'inquisitive', 'dramatic']
const speechModes: AISeatSpeechMode[] = ['action_and_dialogue', 'action_only']
const isObj = (value: unknown): value is Record<string, unknown> => Boolean(value) && typeof value === 'object' && !Array.isArray(value)
const isSettings = (value: unknown): value is AISeatSettings =>
  isObj(value)
  && (value.provider_ref == null || typeof value.provider_ref === 'string')
  && (value.model == null || typeof value.model === 'string')
  && (value.style == null || styles.includes(value.style as AISeatStyle))
  && (value.speech_mode == null || speechModes.includes(value.speech_mode as AISeatSpeechMode))
  && (value.custom_note == null || typeof value.custom_note === 'string')

export function parseAISeatResponse(value: unknown): AISeatResponse {
  if (!isObj(value) || value.ok !== true || typeof value.revision !== 'number' || !isSettings(value.defaults)
    || !isObj(value.seats) || !Array.isArray(value.providers) || !Array.isArray(value.styles)) {
    throw new Error('Invalid AI seat payload')
  }
  const ok = value.styles.every(s => typeof s === 'string' && styles.includes(s as AISeatStyle))
    && value.providers.every(p => isObj(p) && typeof p.id === 'string' && typeof p.name === 'string' && Array.isArray(p.models))
    && Object.values(value.seats).every(s => isObj(s) && typeof s.ready === 'boolean' && typeof s.reason === 'string'
      && typeof s.inherits === 'boolean' && typeof s.generating === 'boolean' && typeof s.retry_reason === 'string'
      && isSettings(s.settings)
      && (s.style == null || styles.includes(s.style as AISeatStyle))
      && (s.speech_mode == null || speechModes.includes(s.speech_mode as AISeatSpeechMode)))
  if (!ok) throw new Error('Invalid AI seat payload')
  return value as unknown as AISeatResponse
}

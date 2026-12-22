export type AISeatStyle = 'character' | 'concise' | 'cautious' | 'bold' | 'supportive' | 'inquisitive' | 'dramatic'
export type AISeatSpeechMode = 'action_and_dialogue' | 'action_only'

export interface AISeatSettings {
  provider_ref: string | null
  model: string | null
  style: AISeatStyle | null
  speech_mode?: AISeatSpeechMode | null
  custom_note?: string | null
}

export interface AISeatRoleplayProfile {
  speech_styles?: string[]
  catchphrase?: string
  social_tendency?: string
  sample_lines?: string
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
  roleplay_profile?: AISeatRoleplayProfile | null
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

const STYLES: AISeatStyle[] = ['character', 'concise', 'cautious', 'bold', 'supportive', 'inquisitive', 'dramatic']
const SPEECH_MODES: AISeatSpeechMode[] = ['action_and_dialogue', 'action_only']

const REASON_KEYS = new Set([
  'provider_missing', 'provider_unconfigured', 'model_required', 'model_missing', 'model_not_chat',
  'unsupported_settings', 'call_failed', 'unusable_output', 'provider_timeout',
  'provider_connection_failed', 'provider_auth_failed', 'provider_rate_limited',
  'waiting_humans', 'waiting_dice', 'already_declared', 'not_ai_controlled',
  'phase_not_actionable', 'not_this_seat', 'decision_budget_exhausted',
])

function isObj(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function isSettings(value: unknown): value is AISeatSettings {
  if (!isObj(value)) return false
  return (value.provider_ref == null || typeof value.provider_ref === 'string')
    && (value.model == null || typeof value.model === 'string')
    && (value.style == null || STYLES.includes(value.style as AISeatStyle))
    && (value.speech_mode == null || SPEECH_MODES.includes(value.speech_mode as AISeatSpeechMode))
    && (value.custom_note == null || typeof value.custom_note === 'string')
}

export function parseAISeatResponse(value: unknown): AISeatResponse {
  if (
    !isObj(value) || value.ok !== true || typeof value.revision !== 'number'
    || !isSettings(value.defaults) || !isObj(value.seats)
    || !Array.isArray(value.providers) || !Array.isArray(value.styles)
  ) {
    throw new Error('Invalid AI seat payload')
  }
  const valid = value.styles.every(s => typeof s === 'string' && STYLES.includes(s as AISeatStyle))
    && value.providers.every(p =>
      isObj(p) && typeof p.id === 'string' && typeof p.name === 'string'
      && Array.isArray(p.models) && p.models.every(m => typeof m === 'string'),
    )
    && Object.values(value.seats).every(seat =>
      isObj(seat) && typeof seat.ready === 'boolean' && typeof seat.reason === 'string'
      && typeof seat.inherits === 'boolean' && typeof seat.generating === 'boolean'
      && typeof seat.retry_reason === 'string'
      && isSettings(seat.settings)
      && (seat.style == null || STYLES.includes(seat.style as AISeatStyle))
      && (seat.speech_mode == null || SPEECH_MODES.includes(seat.speech_mode as AISeatSpeechMode)),
    )
  if (!valid) throw new Error('Invalid AI seat payload')
  return value as unknown as AISeatResponse
}

export function aiSeatReasonKey(raw: string): string {
  const code = String(raw || '').startsWith('call_failed:') ? 'call_failed' : String(raw || '')
  return REASON_KEYS.has(code) ? `aiSeat_${code}` : 'aiSeat_unavailable'
}

export function hasRoleplayVoice(profile?: AISeatRoleplayProfile | null): boolean {
  if (!profile) return false
  return Boolean(
    (profile.speech_styles && profile.speech_styles.some(item => item.trim().length > 0))
    || (profile.catchphrase && profile.catchphrase.trim())
    || (profile.social_tendency && profile.social_tendency.trim())
    || (profile.sample_lines && profile.sample_lines.trim()),
  )
}

export function speechModeChoices(state?: AISeatResponse | null): AISeatSpeechMode[] {
  return state?.speech_modes?.length ? state.speech_modes : ['action_and_dialogue', 'action_only']
}

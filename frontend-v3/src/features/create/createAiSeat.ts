import type { AiProvider } from '@/api/types'
import { filterModelsByCapability } from '@/utils/providerModels'

export type CreateAiSeatStyle = 'character' | 'concise' | 'cautious' | 'bold' | 'supportive' | 'inquisitive' | 'dramatic'
export type CreateAiSeatSpeechMode = 'action_and_dialogue' | 'action_only'

export interface CreateAiSeatDraft {
  provider_ref?: string
  model?: string
  style?: CreateAiSeatStyle | ''
  speech_mode?: CreateAiSeatSpeechMode | ''
  custom_note?: string
}

export const CREATE_AI_SEAT_STYLES: readonly CreateAiSeatStyle[] = [
  'character', 'concise', 'cautious', 'bold', 'supportive', 'inquisitive', 'dramatic',
]
export const CREATE_AI_SEAT_SPEECH_MODES: readonly CreateAiSeatSpeechMode[] = [
  'action_and_dialogue', 'action_only',
]

export function chatModelsForProvider(providers: AiProvider[], providerId: string): string[] {
  const provider = providers.find(item => item.id === providerId)
  return filterModelsByCapability(provider, 'chat')
}

export function normalizeCreateAiSeatDraft(draft?: CreateAiSeatDraft | null): Record<string, unknown> | undefined {
  if (!draft) return undefined
  const out: Record<string, unknown> = {}
  const providerRef = String(draft.provider_ref || '').trim()
  const model = String(draft.model || '').trim()
  const style = String(draft.style || '').trim()
  const speechMode = String(draft.speech_mode || '').trim()
  const note = String(draft.custom_note || '').trim().slice(0, 200)
  if (providerRef) out.provider_ref = providerRef
  if (model) out.model = model
  if (style) out.style = style
  if (speechMode) out.speech_mode = speechMode
  if (note) out.custom_note = note
  return Object.keys(out).length ? out : undefined
}

export function attachAiSeatSettings<T extends Record<string, unknown>>(
  payload: T,
  draft: CreateAiSeatDraft | undefined,
  control: string,
): T | (T & { ai_seat: Record<string, unknown> }) {
  if (control !== 'ai') return payload
  const settings = normalizeCreateAiSeatDraft(draft)
  return settings ? { ...payload, ai_seat: settings } : payload
}

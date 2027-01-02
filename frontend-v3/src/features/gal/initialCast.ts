import type { CharacterCard, CharacterPortrait } from '@/api/types'
import type {
  Live2dControlPolicy,
  StandingPortraitExpressions,
  StandingPortraitRef,
} from '@/api/modules/standingPortraits'

export interface InitialCastDraft {
  id: string
  name: string
  npc_key?: string
  persona: string
  description?: string
  card_id?: string
  portrait?: CharacterPortrait | null
  standing_portrait?: StandingPortraitRef | null
  standing_portrait_expressions?: StandingPortraitExpressions | null
  voice_profile?: string
  live2d_model_url?: string
  live2d_controls?: Live2dControlPolicy | null
  initial_affection: number
}

export interface SerializedInitialCastEntry {
  name: string
  npc_key?: string
  persona?: string
  description?: string
  card_id?: string
  portrait?: CharacterPortrait
  standing_portrait?: StandingPortraitRef
  standing_portrait_expressions?: StandingPortraitExpressions
  voice_profile?: string
  initial_affection?: number
}

export function clampAffection(raw: number | string | null | undefined): number {
  const num = Number(raw)
  if (!Number.isFinite(num)) return 0
  return Math.max(-100, Math.min(100, Math.round(num)))
}

export function createCastDraftId(prefix = 'cast'): string {
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`
}

export function createEmptyCastMember(partial: Partial<InitialCastDraft> = {}): InitialCastDraft {
  return {
    id: partial.id || createCastDraftId(),
    name: partial.name || '',
    ...(partial.npc_key ? { npc_key: partial.npc_key } : {}),
    persona: partial.persona || '',
    ...(partial.description ? { description: partial.description } : {}),
    ...(partial.card_id ? { card_id: partial.card_id } : {}),
    ...(partial.portrait ? { portrait: { ...partial.portrait } } : {}),
    standing_portrait: partial.standing_portrait ? { ...partial.standing_portrait } : null,
    standing_portrait_expressions: partial.standing_portrait_expressions
      ? { ...partial.standing_portrait_expressions }
      : {},
    voice_profile: partial.voice_profile || '',
    live2d_model_url: partial.live2d_model_url || '',
    live2d_controls: partial.live2d_controls ? { ...partial.live2d_controls } : null,
    initial_affection: clampAffection(partial.initial_affection),
  }
}

export function castMemberFromCard(card: CharacterCard): InitialCastDraft {
  const rec = card as unknown as Record<string, unknown>
  const profile = (rec.profile && typeof rec.profile === 'object' ? rec.profile : {}) as Record<string, unknown>
  const personaParts = [
    String(profile.personality || '').trim(),
    String(card.background || profile.backstory || '').trim(),
  ].filter(Boolean)
  const cardId = String(card.card_id || card.id || '').trim()
  const voice = typeof rec.voice_profile === 'string' ? rec.voice_profile.trim() : ''
  return createEmptyCastMember({
    name: String(card.character_name || '').trim(),
    persona: personaParts.join(' · ') || String(card.class || card.race || '').trim(),
    description: String(profile.appearance || '').trim() || undefined,
    card_id: cardId || undefined,
    portrait: card.portrait && typeof card.portrait === 'object' ? { ...card.portrait } : null,
    voice_profile: voice,
    initial_affection: 0,
  })
}

export function serializeInitialCast(list: InitialCastDraft[]): SerializedInitialCastEntry[] {
  const out: SerializedInitialCastEntry[] = []
  for (const item of list) {
    const name = String(item.name || '').trim()
    if (!name) continue
    const entry: SerializedInitialCastEntry = { name }
    const npcKey = String(item.npc_key || '').trim()
    if (npcKey) entry.npc_key = npcKey
    const persona = String(item.persona || '').trim()
    if (persona) entry.persona = persona
    const description = String(item.description || '').trim()
    if (description) entry.description = description
    const cardId = String(item.card_id || '').trim()
    if (cardId) entry.card_id = cardId
    if (item.portrait && typeof item.portrait === 'object') entry.portrait = item.portrait
    if (item.standing_portrait?.kind === 'upload' && item.standing_portrait.asset_id) {
      entry.standing_portrait = { kind: 'upload', asset_id: item.standing_portrait.asset_id }
    }
    const exprs = item.standing_portrait_expressions
    if (exprs && typeof exprs === 'object' && Object.keys(exprs).length > 0) {
      entry.standing_portrait_expressions = { ...exprs }
    }
    const voice = String(item.voice_profile || '').trim()
    if (voice) entry.voice_profile = voice
    const affection = clampAffection(item.initial_affection)
    if (affection !== 0) entry.initial_affection = affection
    out.push(entry)
  }
  return out
}

export function countAdventurePresetNpcs(adventure: Record<string, unknown> | null | undefined): number {
  if (!adventure || typeof adventure !== 'object') return 0
  const seed = adventure.world_seed as Record<string, unknown> | undefined
  const entities = Array.isArray(seed?.entities) ? seed.entities : []
  return entities.filter((e) => {
    if (!e || typeof e !== 'object') return false
    return String((e as Record<string, unknown>).kind || '') === 'npc'
  }).length
}

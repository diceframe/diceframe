import type { CharacterCard } from '@/api/types'
import type { CharacterFormDraft, RuleAttrSpec } from '@/components/character/CharacterSheetForm.vue'
import { withRulesetBackstory } from '@/features/rulesets/builderHelper'
import { PERSONA_SLOTS, personaProfileOf, personaProfilePayload } from '@/pages/characters/personaProfile'

export function normalizeRuleAttributes(raw: unknown): RuleAttrSpec[] {
  if (Array.isArray(raw)) {
    return raw
      .map(item => {
        if (!item || typeof item !== 'object') return null
        const r = item as Record<string, unknown>
        const key = String(r.key || r.id || '').trim()
        return key ? { key, name: String(r.name || r.label || ''), name_en: String(r.name_en || ''), min: Number(r.min ?? 1), max: Number(r.max ?? 20), ...(r.roll != null && String(r.roll).trim() ? { roll: String(r.roll).trim() } : {}) } : null
      })
      .filter((x): x is NonNullable<typeof x> => x !== null)
  }
  if (raw && typeof raw === 'object') {
    return Object.entries(raw as Record<string, unknown>).map(([k, v]) => {
      const r = (v && typeof v === 'object' ? v : {}) as Record<string, unknown>
      return { key: k, name: String(r.name || r.label || ''), name_en: String(r.name_en || ''), min: Number(r.min ?? 1), max: Number(r.max ?? 20), ...(r.roll != null && String(r.roll).trim() ? { roll: String(r.roll).trim() } : {}) }
    })
  }
  return []
}

export function seedDefaultAttributes(
  current: Record<string, number>,
  specs: RuleAttrSpec[],
): Record<string, number> {
  const next: Record<string, number> = { ...current }
  for (const attr of specs) {
    if (next[attr.key] === undefined) {
      const min = Number(attr.min ?? 1)
      const max = Number(attr.max ?? 20)
      next[attr.key] = Math.round((min + max) / 2)
    }
  }
  return next
}

export function cardKeyOf(card: CharacterCard): string {
  return String(card.card_id || card.id || '')
}

/**
 * Replace the authoritative character's canonical backstory with the value
 * currently shown in the join sheet (empty clears it). Other profile fields
 * and the source object are left untouched.
 */
export function withJoinBackstory(
  character: Record<string, unknown>,
  backstory: string,
): Record<string, unknown> {
  const canonical = character.ruleset_character
  if (!canonical || typeof canonical !== 'object' || Array.isArray(canonical)) return { ...character }
  const next = withRulesetBackstory(canonical as Record<string, unknown>, backstory)
  return next ? { ...character, ruleset_character: next } : { ...character }
}

export function buildJoinPlayerPayload(
  draft: CharacterFormDraft,
  options: {
    selectedCardId: string
    matchedCard: CharacterCard | null | undefined
    hasCompatibleAuth: boolean
  },
): Record<string, unknown> {
  const isServerCard = Boolean(options.matchedCard && options.matchedCard.source !== 'local_vault')
  const matchedCanonical = options.matchedCard && options.hasCompatibleAuth
    ? (options.matchedCard as unknown as Record<string, unknown>).ruleset_character
    : undefined
  const rulesetCharacter = matchedCanonical
    ? (withRulesetBackstory(matchedCanonical as Record<string, unknown>, draft.background) ?? matchedCanonical)
    : undefined
  const matchedFields = !rulesetCharacter ? personaProfileOf(options.matchedCard) : null
  const profile = matchedFields && PERSONA_SLOTS.some(slot => Boolean(matchedFields[slot.key]?.trim()))
    ? personaProfilePayload(matchedFields)
    : undefined
  return {
    character_name: draft.character_name.trim(),
    race: draft.race.trim() || undefined,
    class: draft.class.trim() || undefined,
    hp: draft.hp === '' ? undefined : Number(draft.hp),
    background: draft.background.trim() || undefined,
    portrait: draft.portrait || undefined,
    attributes: Object.keys(draft.attributes).length ? draft.attributes : undefined,
    skills: draft.skills
      .filter(s => s.name.trim())
      .map(s => ({
        name: s.name.trim(),
        value: s.value === '' ? 0 : Number(s.value),
        ...(s.effect?.trim() ? { effect: s.effect.trim() } : {}),
      })),
    character_card_id: isServerCard ? options.selectedCardId : undefined,
    ...(rulesetCharacter ? { ruleset_character: rulesetCharacter } : {}),
    ...(profile ? { profile } : {}),
    join_as_new: true,
  }
}

export function extractSeatTokenInput(raw: string): string {
  const trimmed = raw.trim()
  if (!trimmed) return ''
  try {
    const queryPart = trimmed.includes('?') ? trimmed.slice(trimmed.indexOf('?') + 1) : ''
    if (queryPart) {
      const params = new URLSearchParams(queryPart.split('#')[0])
      const found = params.get('seat') || params.get('token')
      if (found && found.trim()) return found.trim()
    }
  } catch { /* fallback to raw token */ }
  return trimmed
}

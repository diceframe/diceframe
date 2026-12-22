export const PERSONA_SLOTS = [
  { key: 'pronouns', labelKey: 'dossierPronouns', limit: 24 },
  { key: 'appearance', labelKey: 'dossierAppearance', limit: 100 },
  { key: 'personality', labelKey: 'dossierPersonality', limit: 120 },
  { key: 'backstory', labelKey: 'background', limit: 160 },
  { key: 'ideals', labelKey: 'dossierIdeals', limit: 60 },
  { key: 'bonds', labelKey: 'dossierBonds', limit: 60 },
  { key: 'flaws', labelKey: 'dossierFlaws', limit: 60 },
] as const

export type PersonaSlot = (typeof PERSONA_SLOTS)[number]['key']
export type PersonaProfileFields = Record<PersonaSlot, string>

/**
 * Per-field / total caps mirror `src/rulesets/dnd2024/narrative_profile.py`
 * (`FIELD_LIMITS` / `TOTAL_LIMIT`): text beyond them still saves on the card,
 * it is only left out of the GM narrative summary.
 */
export const PERSONA_TOTAL_LIMIT = 400

export function blankPersonaProfile(): PersonaProfileFields {
  return {
    pronouns: '',
    appearance: '',
    personality: '',
    backstory: '',
    ideals: '',
    bonds: '',
    flaws: '',
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

/** Read the seven authored persona slots from canonical `ruleset_character.profile`. */
export function personaProfileOf(card: unknown): PersonaProfileFields {
  const record = isRecord(card) ? card : {}
  const canonical = isRecord(record.ruleset_character) ? record.ruleset_character : {}
  const profile = isRecord(canonical.profile) ? canonical.profile : {}
  const result = blankPersonaProfile()
  for (const slot of PERSONA_SLOTS) {
    const raw = profile[slot.key]
    result[slot.key] = typeof raw === 'string' ? raw : ''
  }
  return result
}

/** PATCH `profile` payload: every slot is sent so clearing a field removes the stored key. */
export function personaProfilePayload(profile: PersonaProfileFields): Record<string, string> {
  const payload: Record<string, string> = {}
  for (const slot of PERSONA_SLOTS) payload[slot.key] = (profile[slot.key] || '').trim()
  return payload
}

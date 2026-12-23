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

/** Read the seven persona slots from canonical, card, or sheet profile data. */
export function personaProfileOf(card: unknown): PersonaProfileFields {
  const record = isRecord(card) ? card : {}
  const canonical = isRecord(record.ruleset_character) ? record.ruleset_character : {}
  const sheet = isRecord(record.character_sheet) ? record.character_sheet : {}
  const profile = isRecord(canonical.profile)
    ? canonical.profile
    : isRecord(record.profile)
      ? record.profile
      : isRecord(sheet.profile)
        ? sheet.profile
        : {}
  const result = blankPersonaProfile()
  for (const slot of PERSONA_SLOTS) {
    const raw = profile[slot.key]
    result[slot.key] = typeof raw === 'string' ? raw : ''
  }
  return result
}

/** PATCH `profile` payload: every included slot is sent so cleared slots remove keys. */
export function personaProfilePayload(
  profile: PersonaProfileFields,
  options: { includeBackstory?: boolean } = {},
): Record<string, string> {
  const includeBackstory = options.includeBackstory !== false
  const payload: Record<string, string> = {}
  for (const slot of PERSONA_SLOTS) {
    if (!includeBackstory && slot.key === 'backstory') continue
    payload[slot.key] = (profile[slot.key] || '').trim()
  }
  return payload
}

/** Merge generic persona fields into a freshly finalized authoritative character. */
export function mergePersonaProfileIntoFinalized(
  finalized: Record<string, unknown>,
  profile: PersonaProfileFields,
): Record<string, unknown> {
  const patch = personaProfilePayload(profile, { includeBackstory: false })
  const canonical = isRecord(finalized.ruleset_character) ? finalized.ruleset_character : null
  if (!canonical) {
    return Object.values(patch).some(Boolean) ? { ...finalized, profile: patch } : finalized
  }
  const existing = isRecord(canonical.profile) ? canonical.profile : {}
  const merged = {
    ...existing,
    ...Object.fromEntries(Object.entries(patch).filter(([, value]) => Boolean(value))),
  }
  return {
    ...finalized,
    ruleset_character: {
      ...canonical,
      ...(Object.keys(merged).length ? { profile: merged } : {}),
    },
  }
}

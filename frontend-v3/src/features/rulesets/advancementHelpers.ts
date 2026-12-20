import type { JsonRecord } from '@/api/modules/rulesetGameplay'

export const ABILITIES = ['str', 'dex', 'con', 'int', 'wis', 'cha'] as const

export interface FeaturePick {
  ref: string
  object_ref?: string
}

export interface AbilityProfile {
  total: number
  allowed?: string | string[]
  pattern: string
  auto: { ability: string; points: number } | null
}

export function extractCanonicalCharacter(character: JsonRecord): JsonRecord {
  const nested = character.ruleset_character
  return nested && typeof nested === 'object' && !Array.isArray(nested)
    ? (nested as JsonRecord)
    : character
}

export function characterLevelOf(character: JsonRecord): number {
  const inner = extractCanonicalCharacter(character)
  const progression = inner.progression as JsonRecord | undefined
  const build = inner.build as JsonRecord | undefined
  return Number(character.level || inner.level || progression?.level || build?.level || 0)
}

export function seedSpellChoices(character: JsonRecord): {
  cantrip_refs: string[]
  prepared_spell_refs: string[]
  spellbook_refs: string[]
  spellbookBaseline: number
} | null {
  const spellcasting = extractCanonicalCharacter(character).spellcasting as JsonRecord | undefined
  const classMagic = spellcasting?.class as JsonRecord | undefined
  if (!classMagic) return null
  const book = [...((classMagic.spellbook_refs as string[]) || [])]
  return {
    cantrip_refs: [...((classMagic.cantrip_refs as string[]) || [])],
    prepared_spell_refs: [...((classMagic.prepared_spell_refs as string[]) || [])],
    spellbook_refs: book,
    spellbookBaseline: book.length,
  }
}

export function resolveAbilityProfile(
  requirements: JsonRecord[],
  choices: JsonRecord,
): AbilityProfile | null {
  const slot = requirements.find(r => r.id === 'ability_score_increases')
  if (!slot) return null
  const feat = requirements.find(r => r.id === 'epic_boon_ref' || r.id === 'feat_ref')
  const options = (feat?.options as JsonRecord[] | undefined) || []
  const selected = feat ? choices[String(feat.id)] : undefined
  const own = options.find(item => item.value === selected)?.ability_increase as JsonRecord | undefined
  const profile = own || slot
  return {
    total: Number(own ? profile.points : profile.total) || 0,
    allowed: profile.allowed as string | string[] | undefined,
    pattern: String(profile.pattern || '1'),
    auto: (profile.auto as { ability: string; points: number } | null | undefined) || null,
  }
}

export function computeSpellLimit(
  spec: JsonRecord | null,
  key: 'cantrip_refs' | 'prepared_spell_refs' | 'spellbook_refs',
  spellbookBaseline: number,
): number {
  if (!spec) return 0
  if (key === 'cantrip_refs') return Number(spec.cantrip_count || 0)
  if (key === 'prepared_spell_refs') return Number(spec.prepared_spell_count || 0)
  const floor = Number(spec.spellbook_minimum || 0)
  const additions = Number(spec.spellbook_additions || 0)
  return Math.max(floor, spellbookBaseline + additions)
}

export function buildFeatureChoicesPayload(
  featureSpecs: JsonRecord[],
  selections: Record<string, FeaturePick[]>,
): JsonRecord[] {
  const rows: JsonRecord[] = []
  for (const spec of featureSpecs) {
    const selected = selections[String(spec.id)] || []
    if (!selected.length) continue
    rows.push({
      owner: String(spec.owner || ''),
      feature_id: String(spec.feature_id || ''),
      choice_id: String(spec.choice_id || ''),
      selected_refs: selected.map(pick => (
        pick.object_ref ? { ref: pick.ref, object_ref: pick.object_ref } : pick.ref
      )),
    })
  }
  return rows
}

const REASON_KEYS: Record<string, string> = {
  effect_not_implemented: 'advReasonNotImplemented',
  not_proficient: 'advReasonNotProficient',
  already_expertise: 'advReasonAlreadyExpertise',
  level: 'advReasonLevel',
  already_owned: 'advReasonAlreadyOwned',
  already_bound: 'advReasonAlreadyBound',
  no_eligible_cantrip: 'advReasonNoCantrip',
  prerequisite_invocation: 'advReasonMissingInvocation',
  ability_prerequisite: 'advReasonAbilityPrereq',
  spellcasting: 'advReasonRequiresSpellcasting',
}

export function unavailableReasonKey(reasons: unknown): string {
  const list = Array.isArray(reasons) ? reasons.map(String) : []
  for (const code of list) {
    if (REASON_KEYS[code]) return REASON_KEYS[code]!
  }
  return 'advReasonPrereqNotMet'
}

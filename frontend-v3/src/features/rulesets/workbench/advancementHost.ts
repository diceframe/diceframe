import { isPlainObject } from './draft'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { ContentLocale } from './draft'
import type { WorkbenchTarget } from './types.gen'

/** Inputs the advancement host accepts from any legacy entry point. */
export interface AdvancementHostInput {
  character: JsonRecord
  ruleId?: string
  language?: string
  cardId?: string
  gameKey?: string
  userId?: string
}

export interface AdvancementSession {
  key: string
  ruleId: string
  contentLocale: ContentLocale
  target: WorkbenchTarget
  targetLevel: number
}

export type AdvancementSessionResolution =
  | { kind: 'ready'; session: AdvancementSession }
  | { kind: 'no-target' }
  | { kind: 'unavailable' }

export interface PendingChoiceOption {
  value: string
  label: string
}

function trimmed(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

/** The nested authoritative character, or null when the payload is legacy/non-authoritative. */
export function canonicalCharacterOf(character: JsonRecord): JsonRecord | null {
  const nested = character.ruleset_character
  return isPlainObject(nested) ? nested : null
}

export function resolveAdvancementTarget(
  input: Pick<AdvancementHostInput, 'cardId' | 'gameKey' | 'userId'>,
): WorkbenchTarget | null {
  const cardId = trimmed(input.cardId)
  if (cardId) return { kind: 'card', card_id: cardId }
  const gameKey = trimmed(input.gameKey)
  const userId = trimmed(input.userId)
  if (gameKey && userId) return { kind: 'seat', game_key: gameKey, user_id: userId }
  return null
}

export function resolveAdvancementRuleId(
  input: Pick<AdvancementHostInput, 'character' | 'ruleId'>,
): string {
  const explicit = trimmed(input.ruleId)
  if (explicit) return explicit
  const canonical = canonicalCharacterOf(input.character)
  const binding = canonical && isPlainObject(canonical.rule_binding) ? canonical.rule_binding : null
  const fromBinding = binding ? trimmed(binding.rule_id) : ''
  if (fromBinding) return fromBinding
  return trimmed(input.character.rule_id)
}

/** Current level, preferring the same authoritative field the server reads (`build.level`). */
export function characterLevelOf(character: JsonRecord): number | null {
  const canonical = canonicalCharacterOf(character)
  if (!canonical) return null
  const build = isPlainObject(canonical.build) ? canonical.build : null
  const progression = isPlainObject(canonical.progression) ? canonical.progression : null
  for (const raw of [build?.level, canonical.level, progression?.level, character.level]) {
    if (raw === undefined || raw === null || raw === '') continue
    const value = Number(raw)
    if (Number.isFinite(value) && value >= 1) return Math.floor(value)
  }
  return null
}

export function resolveAdvancementContentLocale(
  language: string | undefined,
  character: JsonRecord,
): ContentLocale {
  const canonical = canonicalCharacterOf(character)
  const raw = (canonical ? trimmed(canonical.locale) : '')
    || trimmed(language)
    || trimmed(character.language)
  return raw.toLowerCase().startsWith('zh') ? 'zh-CN' : 'en'
}

export function resolveAdvancementSession(
  input: AdvancementHostInput,
): AdvancementSessionResolution {
  const target = resolveAdvancementTarget(input)
  if (!target) return { kind: 'no-target' }
  if (!canonicalCharacterOf(input.character)) return { kind: 'unavailable' }
  const ruleId = resolveAdvancementRuleId(input)
  if (!ruleId) return { kind: 'unavailable' }
  const level = characterLevelOf(input.character)
  if (level === null) return { kind: 'unavailable' }
  const contentLocale = resolveAdvancementContentLocale(input.language, input.character)
  const targetLevel = level + 1
  const targetKey = target.kind === 'card'
    ? `card:${target.card_id}`
    : `seat:${target.game_key}:${target.user_id}`
  return {
    kind: 'ready',
    session: {
      key: `${ruleId}|${targetKey}|${targetLevel}|${contentLocale}`,
      ruleId,
      contentLocale,
      target,
      targetLevel,
    },
  }
}

/** Options offered for the pending `subclass_ref` repair row, or null when absent. */
export function pendingSubclassOptions(row: JsonRecord | null | undefined): PendingChoiceOption[] | null {
  if (!isPlainObject(row) || row.id !== 'subclass_ref') return null
  const rawOptions = Array.isArray(row.options) ? row.options : []
  const options = rawOptions
    .filter(isPlainObject)
    .map((option) => {
      const value = trimmed(option.value)
      const label = trimmed(option.name) || trimmed(option.label) || value
      return { value, label }
    })
    .filter((option) => option.value.length > 0)
  return options.length ? options : null
}

import { ABILITY_KEYS, isPlainObject, type AbilityKey } from './draft'
import { abilityIncreaseComplete, type AbilityIncreaseProfile } from './advancementView'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { ContentLocale } from './draft'
import type { WorkbenchTarget } from './types.gen'

export const MAX_CHARACTER_LEVEL = 20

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
  | { kind: 'max-level' }
  | { kind: 'unavailable' }

export interface PendingChoiceOption {
  value: string
  label: string
}

export type PendingFeatId = 'feat_ref' | 'epic_boon_ref'

export interface PendingFeatOption extends PendingChoiceOption {
  description: string
  available: boolean
  /** `undefined` means the row did not carry a per-option profile; use the group default. */
  abilityIncrease: AbilityIncreaseProfile | null | undefined
}

export interface PendingAdvancementGroup {
  level: number
  featId: PendingFeatId
  featRow: JsonRecord | null
  featOptions: PendingFeatOption[]
  abilityRow: JsonRecord | null
  ability: AbilityIncreaseProfile | null
}

export interface PendingInfoRow {
  id: string
  level: number
  reason: string
}

export interface PendingAdvancementSelection {
  featRef: string
  increments: Record<string, number>
}

export type PendingSpellListKey = 'cantrip_refs' | 'prepared_spell_refs' | 'spellbook_refs'

export interface PendingSpellOption {
  value: string
  name: string
  level: number
}

export interface PendingSpellRow {
  id: string
  listKey: PendingSpellListKey
  expected: number
  selected: string[]
  options: PendingSpellOption[]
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
  if (level >= MAX_CHARACTER_LEVEL) return { kind: 'max-level' }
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

/**
 * Clamp a requested chain goal into `[current + 1, 20]`; returns null at max level.
 * Each committed level still plans only `current + 1`; the host loops to the goal.
 */
export function clampGoalLevel(currentLevel: number, requested?: number | null): number | null {
  if (!Number.isFinite(currentLevel) || currentLevel >= MAX_CHARACTER_LEVEL) return null
  const floor = Math.max(1, Math.floor(currentLevel)) + 1
  const raw = typeof requested === 'number' && Number.isFinite(requested)
    ? Math.floor(requested)
    : floor
  return Math.min(MAX_CHARACTER_LEVEL, Math.max(floor, raw))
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

/** The first actionable pending subclass row, or null. */
export function pendingSubclassRow(rows: JsonRecord[] | null | undefined): JsonRecord | null {
  if (!Array.isArray(rows)) return null
  return rows.find((row) => isPlainObject(row) && pendingSubclassOptions(row) !== null) ?? null
}

function abilityKeyOf(value: unknown): AbilityKey | null {
  return typeof value === 'string' && (ABILITY_KEYS as readonly string[]).includes(value)
    ? (value as AbilityKey)
    : null
}

function parseAbilityProfile(raw: unknown): AbilityIncreaseProfile | null {
  if (!isPlainObject(raw)) return null
  const points = Number(raw.points ?? raw.total)
  if (!Number.isFinite(points) || points <= 0) return null
  let allowed: 'any' | AbilityKey[] = 'any'
  if (Array.isArray(raw.allowed)) {
    allowed = raw.allowed
      .map(abilityKeyOf)
      .filter((key): key is AbilityKey => key !== null)
  }
  const maxSource = raw.maximum ?? raw.maximum_score
  const maxRaw = Number(maxSource)
  const maximum = maxSource !== null && maxSource !== undefined && Number.isFinite(maxRaw)
    ? maxRaw
    : null
  const pattern = trimmed(raw.pattern) || (points === 2 ? '2_or_1_1' : 'single')
  let auto: { ability: AbilityKey; points: number } | null = null
  if (isPlainObject(raw.auto)) {
    const ability = abilityKeyOf(raw.auto.ability)
    const autoPoints = Number(raw.auto.points)
    if (ability && Number.isFinite(autoPoints) && autoPoints > 0) {
      auto = { ability, points: autoPoints }
    }
  }
  return { points: Math.floor(points), allowed, maximum, pattern, auto }
}

function parseFeatOptions(row: JsonRecord | null): PendingFeatOption[] {
  if (!row || !Array.isArray(row.options)) return []
  const out: PendingFeatOption[] = []
  for (const raw of row.options) {
    if (!isPlainObject(raw)) continue
    const value = trimmed(raw.value)
    if (!value) continue
    const hasProfile = Object.prototype.hasOwnProperty.call(raw, 'ability_increase')
    out.push({
      value,
      label: trimmed(raw.name) || trimmed(raw.label) || value,
      description: trimmed(raw.description),
      available: raw.available !== false,
      abilityIncrease: hasProfile ? parseAbilityProfile(raw.ability_increase) : undefined,
    })
  }
  return out
}

function isAdvancementRowId(id: string): boolean {
  return id === 'feat_ref' || id === 'epic_boon_ref' || id === 'ability_score_increases'
}

/** Group pending feat/epic-boon and ability-increase rows by level, in level order. */
export function pendingAdvancementGroups(rows: JsonRecord[] | null | undefined): PendingAdvancementGroup[] {
  if (!Array.isArray(rows)) return []
  const byLevel = new Map<number, { featId?: PendingFeatId; featRow?: JsonRecord; abilityRow?: JsonRecord }>()
  for (const row of rows) {
    if (!isPlainObject(row)) continue
    const id = trimmed(row.id)
    if (!isAdvancementRowId(id)) continue
    const rawLevel = Number(row.level)
    if (!Number.isFinite(rawLevel)) continue
    const level = Math.floor(rawLevel)
    const entry = byLevel.get(level) ?? {}
    if (id === 'ability_score_increases') {
      if (!entry.abilityRow) entry.abilityRow = row
    } else if (!entry.featRow) {
      entry.featRow = row
      entry.featId = id as PendingFeatId
    }
    byLevel.set(level, entry)
  }
  return [...byLevel.entries()]
    .sort(([a], [b]) => a - b)
    .map(([level, entry]) => ({
      level,
      featId: entry.featId ?? 'feat_ref',
      featRow: entry.featRow ?? null,
      featOptions: parseFeatOptions(entry.featRow ?? null),
      abilityRow: entry.abilityRow ?? null,
      ability: parseAbilityProfile(entry.abilityRow),
    }))
}

const SPELL_LIST_KEYS: readonly PendingSpellListKey[] = [
  'cantrip_refs', 'prepared_spell_refs', 'spellbook_refs',
]

function spellListKeyOf(value: unknown): PendingSpellListKey | null {
  return typeof value === 'string' && (SPELL_LIST_KEYS as readonly string[]).includes(value)
    ? (value as PendingSpellListKey)
    : null
}

function parseSpellOption(raw: unknown): PendingSpellOption | null {
  if (!isPlainObject(raw)) return null
  const value = trimmed(raw.value)
  if (!value) return null
  const level = Number(raw.level)
  return {
    value,
    name: trimmed(raw.name) || value,
    level: Number.isFinite(level) ? Math.floor(level) : 0,
  }
}

function parseSpellRow(row: JsonRecord): PendingSpellRow | null {
  if (trimmed(row.kind) !== 'spell_selection') return null
  const listKey = spellListKeyOf(row.list_key)
  if (!listKey || !Array.isArray(row.options)) return null
  const options = row.options
    .map(parseSpellOption)
    .filter((option): option is PendingSpellOption => option !== null)
  if (!options.length) return null
  const expected = Number(row.expected)
  if (!Number.isFinite(expected) || expected <= 0) return null
  const selected = Array.isArray(row.selected_refs)
    ? row.selected_refs.filter((ref): ref is string => typeof ref === 'string' && ref.length > 0)
    : []
  return {
    id: trimmed(row.id) || listKey,
    listKey,
    expected: Math.floor(expected),
    selected,
    options,
  }
}

/** Pending spell-count rows that carry the lists and options a repair form needs. */
export function pendingSpellRows(rows: JsonRecord[] | null | undefined): PendingSpellRow[] {
  if (!Array.isArray(rows)) return []
  const out: PendingSpellRow[] = []
  for (const row of rows) {
    if (!isPlainObject(row)) continue
    const parsed = parseSpellRow(row)
    if (parsed) out.push(parsed)
  }
  return out
}

/** How many more spells this row still needs. */
export function pendingSpellDeficit(row: PendingSpellRow): number {
  return Math.max(0, row.expected - row.selected.length)
}

/** True when the picks fill exactly the deficit. */
export function pendingSpellComplete(row: PendingSpellRow, picks: string[] | undefined): boolean {
  const deficit = pendingSpellDeficit(row)
  if (deficit <= 0) return true
  const fresh = new Set((picks ?? []).filter((ref) => ref && !row.selected.includes(ref)))
  return fresh.size === deficit
}

/** The complete list a repair submits: recorded spells first, then new picks. */
export function pendingSpellChoices(row: PendingSpellRow, picks: string[] | undefined): string[] {
  const extra = (picks ?? []).filter((ref) => ref && !row.selected.includes(ref))
  return [...row.selected, ...Array.from(new Set(extra))]
}

/** Pending rows with no repair interface, read-only in the host. */
export function pendingInfoRows(rows: JsonRecord[] | null | undefined): PendingInfoRow[] {
  if (!Array.isArray(rows)) return []
  const out: PendingInfoRow[] = []
  for (const row of rows) {
    if (!isPlainObject(row)) continue
    const id = trimmed(row.id)
    if (!id || id === 'subclass_ref' || isAdvancementRowId(id)) continue
    if (parseSpellRow(row)) continue
    const rawLevel = Number(row.level)
    out.push({
      id,
      level: Number.isFinite(rawLevel) ? Math.floor(rawLevel) : 0,
      reason: trimmed(row.reason) || id,
    })
  }
  return out
}

export function pendingSelectedFeat(
  group: PendingAdvancementGroup,
  featRef: string,
): PendingFeatOption | null {
  if (!featRef) return null
  return group.featOptions.find((option) => option.value === featRef) ?? null
}

/** The ability-increase profile of the selected feat; option-level wins over the row default. */
export function pendingSelectedAbility(
  group: PendingAdvancementGroup,
  option: PendingFeatOption | null,
): AbilityIncreaseProfile | null {
  if (!option) return null
  return option.abilityIncrease === undefined ? group.ability : option.abilityIncrease
}

export function pendingAdvancementComplete(
  group: PendingAdvancementGroup,
  selection: PendingAdvancementSelection | undefined,
): boolean {
  if (!selection || !selection.featRef) return false
  const option = pendingSelectedFeat(group, selection.featRef)
  if (!option || !option.available) return false
  const profile = pendingSelectedAbility(group, option)
  if (!profile || profile.auto) return true
  return abilityIncreaseComplete(profile, selection.increments)
}

function cleanIncrements(increments: Record<string, number> | undefined): Record<string, number> {
  const out: Record<string, number> = {}
  for (const [key, value] of Object.entries(increments ?? {})) {
    if (!abilityKeyOf(key)) continue
    if (!Number.isInteger(value) || value <= 0) continue
    out[key] = value
  }
  return out
}

/** One `advancements` repair entry, or null when no feat is selected. */
export function pendingAdvancementRepairEntry(
  group: PendingAdvancementGroup,
  selection: PendingAdvancementSelection | undefined,
): Record<string, unknown> | null {
  if (!selection?.featRef) return null
  const option = pendingSelectedFeat(group, selection.featRef)
  const entry: Record<string, unknown> = {
    level: group.level,
    [group.featId]: selection.featRef,
  }
  const profile = pendingSelectedAbility(group, option)
  if (profile) {
    const increments = profile.auto
      ? { [profile.auto.ability]: profile.auto.points }
      : cleanIncrements(selection.increments)
    if (Object.keys(increments).length) entry.ability_score_increases = increments
  }
  return entry
}

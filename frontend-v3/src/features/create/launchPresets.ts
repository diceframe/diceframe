import type { Ref } from 'vue'
import type { RuleSummary, WorldSummary } from '@/api/types'
import { resolveLaunchTarget, type AdventureSummary } from './adventureSelection'
import type { ResolvedQuickStarter } from './onboardingCatalog'

export interface LaunchPresetIntent {
  id: string
  launch_mode?: 'template' | 'adventure'
  rule_id?: string
  world_id?: string
  adventure_id?: string
  adventure_source_kind?: 'builtin' | 'user' | 'plugin'
  adventure_source_id?: string
  requested_modules?: string[]
  default_hero_name?: string
  difficulty?: 'easy' | 'standard' | 'hard'
  narrative_perspective?: 'auto' | 'immersive' | 'third_person'
  story_mode?: 'prose' | 'dialogue'
  lorebook_policy?: 'world_default' | 'blank'
}

export type LaunchPresetValidationResult =
  | { ok: true; intent: LaunchPresetIntent }
  | { ok: false; reason: string }

export type LaunchPresetIssue =
  | 'missing_rule'
  | 'missing_world'
  | 'missing_adventure'
  | 'ambiguous_adventure'
  | 'missing_module'

export type LaunchPresetCatalogResolution =
  | {
      ok: true
      rule?: RuleSummary
      world?: WorldSummary
      adventure?: AdventureSummary
    }
  | {
      ok: false
      issues: LaunchPresetIssue[]
    }

const ALLOWED_KEYS = new Set([
  'id',
  'launch_mode',
  'rule_id',
  'world_id',
  'adventure_id',
  'adventure_source_kind',
  'adventure_source_id',
  'requested_modules',
  'default_hero_name',
  'difficulty',
  'narrative_perspective',
  'story_mode',
  'lorebook_policy',
])

const VALID_LAUNCH_MODES = new Set(['template', 'adventure'])
const VALID_SOURCE_KINDS = new Set(['builtin', 'user', 'plugin'])
const VALID_DIFFICULTIES = new Set(['easy', 'standard', 'hard'])
const VALID_PERSPECTIVES = new Set(['auto', 'immersive', 'third_person'])
const VALID_STORY_MODES = new Set(['prose', 'dialogue'])
const VALID_LORE_POLICIES = new Set(['world_default', 'blank'])
const UNSAFE_ID_RE = /(\.\.|[\\/]|^[a-zA-Z]:|file:|[\r\n\0])/i

function isPlainObject(value: unknown): value is Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const proto = Object.getPrototypeOf(value)
  return proto === Object.prototype || proto === null
}

function readSafeId(value: unknown, field: string): { ok: true; value: string } | { ok: false; reason: string } {
  if (typeof value !== 'string') return { ok: false, reason: `invalid_${field}` }
  const trimmed = value.trim()
  if (!trimmed) return { ok: true, value: '' }
  if (UNSAFE_ID_RE.test(trimmed)) return { ok: false, reason: `unsafe_${field}` }
  return { ok: true, value: trimmed }
}

/**
 * Strictly validate a pure-data launch preset intent. Rejects unknown keys
 * (auth flags, confirmation revisions, context handles, paths, runtime objects,
 * snapshots, or executable code) fail-closed.
 */
export function validateLaunchPresetIntent(raw: unknown): LaunchPresetValidationResult {
  if (!isPlainObject(raw)) return { ok: false, reason: 'not_plain_object' }
  for (const key of Object.keys(raw)) {
    if (!ALLOWED_KEYS.has(key)) {
      return { ok: false, reason: `forbidden_key:${key}` }
    }
    if (typeof raw[key] === 'function' || typeof raw[key] === 'symbol') {
      return { ok: false, reason: `forbidden_value:${key}` }
    }
  }

  const idCheck = readSafeId(raw.id, 'id')
  if (!idCheck.ok || !idCheck.value) return { ok: false, reason: 'invalid_id' }
  const intent: LaunchPresetIntent = { id: idCheck.value }

  if (raw.launch_mode !== undefined) {
    if (typeof raw.launch_mode !== 'string' || !VALID_LAUNCH_MODES.has(raw.launch_mode)) {
      return { ok: false, reason: 'invalid_launch_mode' }
    }
    intent.launch_mode = raw.launch_mode as LaunchPresetIntent['launch_mode']
  }

  for (const field of ['rule_id', 'world_id', 'adventure_id', 'adventure_source_id'] as const) {
    if (raw[field] === undefined) continue
    const check = readSafeId(raw[field], field)
    if (!check.ok) return { ok: false, reason: check.reason }
    if (check.value) intent[field] = check.value
  }

  if (raw.adventure_source_kind !== undefined) {
    if (typeof raw.adventure_source_kind !== 'string' || !VALID_SOURCE_KINDS.has(raw.adventure_source_kind)) {
      return { ok: false, reason: 'invalid_adventure_source_kind' }
    }
    intent.adventure_source_kind = raw.adventure_source_kind as LaunchPresetIntent['adventure_source_kind']
  }

  if (raw.requested_modules !== undefined) {
    if (!Array.isArray(raw.requested_modules)) return { ok: false, reason: 'invalid_requested_modules' }
    const dedup = new Set<string>()
    for (const item of raw.requested_modules) {
      const check = readSafeId(item, 'requested_modules')
      if (!check.ok) return { ok: false, reason: check.reason }
      if (check.value) dedup.add(check.value)
    }
    intent.requested_modules = [...dedup].sort()
  }

  if (raw.default_hero_name !== undefined) {
    if (typeof raw.default_hero_name !== 'string') return { ok: false, reason: 'invalid_default_hero_name' }
    const trimmed = raw.default_hero_name.trim()
    if (trimmed) intent.default_hero_name = trimmed
  }

  if (raw.difficulty !== undefined) {
    if (typeof raw.difficulty !== 'string' || !VALID_DIFFICULTIES.has(raw.difficulty)) {
      return { ok: false, reason: 'invalid_difficulty' }
    }
    intent.difficulty = raw.difficulty as LaunchPresetIntent['difficulty']
  }

  if (raw.narrative_perspective !== undefined) {
    if (typeof raw.narrative_perspective !== 'string' || !VALID_PERSPECTIVES.has(raw.narrative_perspective)) {
      return { ok: false, reason: 'invalid_narrative_perspective' }
    }
    intent.narrative_perspective = raw.narrative_perspective as LaunchPresetIntent['narrative_perspective']
  }

  if (raw.story_mode !== undefined) {
    if (typeof raw.story_mode !== 'string' || !VALID_STORY_MODES.has(raw.story_mode)) {
      return { ok: false, reason: 'invalid_story_mode' }
    }
    intent.story_mode = raw.story_mode as LaunchPresetIntent['story_mode']
  }

  if (raw.lorebook_policy !== undefined) {
    if (typeof raw.lorebook_policy !== 'string' || !VALID_LORE_POLICIES.has(raw.lorebook_policy)) {
      return { ok: false, reason: 'invalid_lorebook_policy' }
    }
    intent.lorebook_policy = raw.lorebook_policy as LaunchPresetIntent['lorebook_policy']
  }

  return { ok: true, intent }
}

export function starterToLaunchPresetIntent(
  starter: ResolvedQuickStarter,
  heroName = '',
): LaunchPresetIntent {
  return {
    id: starter.id,
    launch_mode: 'template',
    rule_id: starter.ruleId,
    world_id: starter.worldId,
    ...(heroName.trim() ? { default_hero_name: heroName.trim() } : {}),
    difficulty: 'standard',
    narrative_perspective: 'immersive',
    story_mode: 'dialogue',
    lorebook_policy: 'world_default',
  }
}

export function resolveLaunchPresetAgainstCatalog(
  intent: LaunchPresetIntent,
  catalog: {
    worlds: WorldSummary[]
    rules: RuleSummary[]
    adventures?: AdventureSummary[]
    installedModuleIds?: string[]
  },
): LaunchPresetCatalogResolution {
  const issues: LaunchPresetIssue[] = []
  const rule = intent.rule_id
    ? catalog.rules.find(item => item.rule_id === intent.rule_id)
    : undefined
  if (intent.rule_id && !rule) issues.push('missing_rule')

  const world = intent.world_id
    ? catalog.worlds.find(item => String(item.world_id || item.id || '') === intent.world_id)
    : undefined
  if (intent.world_id && !world) issues.push('missing_world')

  let adventure: AdventureSummary | undefined
  if (intent.adventure_id) {
    const matches = resolveLaunchTarget(catalog.adventures || [], {
      adventure_id: intent.adventure_id,
      ...(intent.adventure_source_kind ? { source_kind: intent.adventure_source_kind } : {}),
      ...(intent.adventure_source_id ? { source_id: intent.adventure_source_id } : {}),
    })
    if (matches.length === 0) issues.push('missing_adventure')
    else if (matches.length > 1) issues.push('ambiguous_adventure')
    else adventure = matches[0]
  }

  if (intent.requested_modules?.length && catalog.installedModuleIds) {
    const installed = new Set(catalog.installedModuleIds)
    if (intent.requested_modules.some(pid => !installed.has(pid))) {
      issues.push('missing_module')
    }
  }

  if (issues.length) return { ok: false, issues }
  return { ok: true, rule, world, adventure }
}

interface PartySeatLike {
  character_name: string
  race: string
  class: string
  background: string
  card_id?: string
}

function isSeatEmpty(seat: PartySeatLike | undefined): boolean {
  if (!seat) return false
  return !seat.character_name.trim()
    && !seat.card_id
    && !seat.race.trim()
    && !seat.class.trim()
    && !seat.background.trim()
}

export function applyLaunchPresetIntent(
  intent: LaunchPresetIntent,
  targets: {
    worldName?: string
    worldDesc?: string
    launchMode: Ref<'template' | 'custom' | 'adventure' | 'seed'>
    selectedRuleId: Ref<string>
    selectedWorldId: Ref<string>
    templateWorldName: Ref<string>
    templateWorldDesc: Ref<string>
    lorebookPolicy: Ref<'world_default' | 'custom' | 'blank'>
    difficulty: Ref<'easy' | 'standard' | 'hard'>
    narrativePerspective: Ref<'auto' | 'immersive' | 'third_person'>
    storyMode: Ref<'prose' | 'dialogue'>
    party: Ref<PartySeatLike[]>
    onIntentApplied?: () => void
  },
): void {
  if (intent.launch_mode) targets.launchMode.value = intent.launch_mode
  if (intent.rule_id) targets.selectedRuleId.value = intent.rule_id
  if (intent.world_id) {
    targets.selectedWorldId.value = intent.world_id
    if (targets.worldName !== undefined) targets.templateWorldName.value = targets.worldName
    if (targets.worldDesc !== undefined) targets.templateWorldDesc.value = targets.worldDesc
  }
  if (intent.lorebook_policy) targets.lorebookPolicy.value = intent.lorebook_policy
  if (intent.difficulty) targets.difficulty.value = intent.difficulty
  if (intent.narrative_perspective) targets.narrativePerspective.value = intent.narrative_perspective
  if (intent.story_mode) targets.storyMode.value = intent.story_mode

  // Protect existing Step 2 character drafts: only fill seat #1 if completely empty.
  if (intent.default_hero_name && isSeatEmpty(targets.party.value[0])) {
    targets.party.value[0]!.character_name = intent.default_hero_name
  }
  targets.onIntentApplied?.()
}

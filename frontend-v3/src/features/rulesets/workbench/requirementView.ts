import { ABILITY_KEYS, requirementDraftKey, requirementSelection, type WorkbenchDraft } from './draft'
import type { Issue, PlanOption, Requirement, RequirementKind } from './types.gen'

export type SelectionMode = 'single' | 'multi'
export type RequirementState = 'complete' | 'incomplete' | 'error' | 'warning'

export interface NextSelectionOptions {
  allowClear?: boolean
  max?: number | null
}

export interface NextSelectionResult {
  value: string | string[] | undefined
  changed: boolean
  blocked?: 'max'
}

export interface RequirementStatus {
  state: RequirementState
  issues: Issue[]
}

const OPTION_KINDS: readonly RequirementKind[] = [
  'choice',
  'skill',
  'feat',
  'spell',
  'subclass',
  'feature_option',
  'equipment',
  'asi',
]

function isInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value)
}

/** Draft path addressed by a requirement (`payload.draft_key` [+ `choice_id`]); empty = read-only. */
export function draftPath(requirement: Requirement): string {
  return requirementDraftKey(requirement)
}

export function selectionMode(requirement: Requirement, draft: WorkbenchDraft): SelectionMode {
  const current = requirementSelection(requirement, draft)
  if (Array.isArray(current)) return 'multi'
  if (typeof current === 'string') return 'single'
  return requirement.max_selections === 1 ? 'single' : 'multi'
}

export function selectedRefs(requirement: Requirement, draft: WorkbenchDraft): string[] {
  const current = requirementSelection(requirement, draft)
  if (Array.isArray(current)) {
    return current.filter((value): value is string => typeof value === 'string' && value.length > 0)
  }
  if (typeof current === 'string' && current) return [current]
  return []
}

/** Options visible in the guided (collapsed) layer: recommended plus whatever is already selected. */
export function visibleOptions(
  requirement: Requirement,
  selected: readonly string[],
  expanded: boolean,
  query = '',
): PlanOption[] {
  const options = Array.isArray(requirement.options) ? requirement.options : []
  const recommended = Array.isArray(requirement.recommended_refs) ? requirement.recommended_refs : []
  const pool = expanded
    ? options
    : options.filter((option) => recommended.includes(option.ref) || selected.includes(option.ref))
  const needle = query.trim().toLowerCase()
  if (!needle) return pool
  return pool.filter((option) => option.name.toLowerCase().includes(needle))
}

export function nextSelection(
  mode: SelectionMode,
  current: string | string[] | undefined,
  ref: string,
  options: NextSelectionOptions = {},
): NextSelectionResult {
  if (mode === 'single') {
    const currentRef = typeof current === 'string' ? current : Array.isArray(current) ? (current[0] ?? undefined) : undefined
    if (currentRef === ref) {
      if (options.allowClear) return { value: undefined, changed: true }
      return { value: currentRef, changed: false }
    }
    return { value: ref, changed: true }
  }
  const list = Array.isArray(current)
    ? current.filter((value): value is string => typeof value === 'string' && value.length > 0)
    : typeof current === 'string' && current
      ? [current]
      : []
  if (list.includes(ref)) {
    return { value: list.filter((value) => value !== ref), changed: true }
  }
  if (options.max != null && list.length >= options.max) {
    return { value: list, changed: false, blocked: 'max' }
  }
  return { value: [...list, ref], changed: true }
}

function hasText(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0
}

function optionsComplete(requirement: Requirement, draft: WorkbenchDraft): boolean {
  const min = requirement.required === false ? (requirement.min_selections ?? 0) : (requirement.min_selections ?? 1)
  const count = selectedRefs(requirement, draft).length
  const max = requirement.max_selections ?? null
  return count >= min && (max == null || count <= max)
}

function personaHasContent(draft: WorkbenchDraft): boolean {
  const persona = draft.persona
  if (!persona || typeof persona !== 'object' || Array.isArray(persona)) return false
  return Object.values(persona as Record<string, unknown>).some((value) => hasText(value))
}

function abilityScoresComplete(draft: WorkbenchDraft): boolean {
  const base = draft.base_abilities
  if (!base || typeof base !== 'object' || Array.isArray(base)) return false
  return ABILITY_KEYS.every((key) => isInteger((base as Record<string, unknown>)[key]))
}

/**
 * Completion is derived from the draft vs. the requirement; server issues with the
 * same `requirement_id` take precedence. `info` issues never downgrade the state.
 */
export function requirementStatus(
  requirement: Requirement,
  draft: WorkbenchDraft,
  issues: readonly Issue[] = [],
): RequirementStatus {
  const own = (issues ?? []).filter((issue) => issue && issue.requirement_id === requirement.id)
  const severities = own.map((issue) => issue.severity ?? 'error')
  if (severities.includes('error')) return { state: 'error', issues: own }
  if (severities.includes('warning')) return { state: 'warning', issues: own }

  let complete = false
  if (requirement.kind === 'abilities') {
    complete = abilityScoresComplete(draft)
  } else if (requirement.kind === 'persona') {
    complete = personaHasContent(draft)
  } else if (requirement.kind === 'text') {
    complete = hasText(requirementSelection(requirement, draft))
  } else if (OPTION_KINDS.includes(requirement.kind) && Array.isArray(requirement.options)) {
    complete = optionsComplete(requirement, draft)
  }
  return { state: complete ? 'complete' : 'incomplete', issues: own }
}

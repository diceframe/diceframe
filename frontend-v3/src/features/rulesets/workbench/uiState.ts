import type { DepthLayer, Requirement, SheetSectionKind } from './types.gen'

export type WorkbenchPage = 'overview' | 'features' | 'spells' | 'equipment' | 'persona'

export const WORKBENCH_PAGES: readonly WorkbenchPage[] = [
  'overview',
  'features',
  'spells',
  'equipment',
  'persona',
]

export function isWorkbenchPage(value: unknown): value is WorkbenchPage {
  return typeof value === 'string' && (WORKBENCH_PAGES as readonly string[]).includes(value)
}

/** Purely presentational state; never enters canonical data or the draft history. */
export interface WorkbenchUiState {
  depth: DepthLayer
  page: WorkbenchPage
  overrides: Record<string, boolean>
}

export function defaultUiState(): WorkbenchUiState {
  return { depth: 'guided', page: 'overview', overrides: {} }
}

/**
 * Explicit per-requirement overrides always win. Otherwise the guided layer
 * defaults to the collapsed "recommended only" view, and any requirement that
 * declares a non-guided `default_layer` opens expanded even there; full and
 * workshop layers expand everything by default.
 */
export function isRequirementExpanded(requirement: Requirement, ui: WorkbenchUiState): boolean {
  const override = ui.overrides[requirement.id]
  if (typeof override === 'boolean') return override
  if (ui.depth === 'guided') return (requirement.default_layer ?? 'guided') !== 'guided'
  return true
}

function draftKeyOf(requirement: Requirement): string {
  const payload = requirement.payload ?? {}
  return typeof payload.draft_key === 'string' ? payload.draft_key : ''
}

/** Auto-page target when a requirement is touched (null = do not flip pages). */
export function pageForRequirement(requirement: Requirement): WorkbenchPage | null {
  switch (requirement.kind) {
    case 'abilities':
      return 'overview'
    case 'persona':
      return 'persona'
    case 'spell':
      return 'spells'
    case 'equipment':
      return 'equipment'
    case 'feat':
    case 'subclass':
    case 'feature_option':
    case 'asi':
      return 'features'
    case 'skill':
      return 'overview'
    case 'text':
      return null
    case 'choice': {
      const draftKey = draftKeyOf(requirement)
      if (draftKey.startsWith('background') || requirement.id.includes('background')) return 'persona'
      if (draftKey.startsWith('metamagic')) return 'features'
      return 'overview'
    }
    default:
      return null
  }
}

/** Auto-page target when a draft field is edited directly (identity picks etc.). */
export function pageForDraftField(path: string): WorkbenchPage | null {
  const clean = path.startsWith('draft.') ? path.slice('draft.'.length) : path
  if (!clean) return null
  if (clean === 'background_ref' || clean === 'persona' || clean.startsWith('persona.')) return 'persona'
  if (clean === 'class_spell_choices' || clean.startsWith('class_spell_choices.')) return 'spells'
  if (clean === 'equipment_package_ref' || clean === 'background_equipment_package_ref') return 'equipment'
  if (clean === 'features' || clean.startsWith('features.')) return 'features'
  if (
    clean === 'class_ref'
    || clean === 'species_ref'
    || clean === 'base_abilities'
    || clean.startsWith('base_abilities.')
    || clean.startsWith('ability_')
    || clean === 'background_ability_bonuses'
    || clean === 'species_size'
    || clean.startsWith('species_choice_answers')
    || clean === 'species_skill_refs'
    || clean === 'species_feat_refs'
    || clean === 'background_feat_ref'
    || clean === 'class_skill_refs'
    || clean === 'class_tool_refs'
    || clean === 'feat_choice_answers'
    || clean.startsWith('feat_choice_answers.')
    || clean === 'language_refs'
  ) {
    return 'overview'
  }
  return null
}

/** Book page that renders a server sheet section (sections[] -> 5 book pages). */
export function pageForSectionKind(kind: SheetSectionKind): WorkbenchPage {
  switch (kind) {
    case 'identity':
    case 'abilities':
    case 'skills':
    case 'proficiencies':
      return 'overview'
    case 'features':
      return 'features'
    case 'spells':
      return 'spells'
    case 'equipment':
      return 'equipment'
    case 'persona':
      return 'persona'
  }
}

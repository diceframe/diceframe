import { describe, expect, it } from 'vitest'
import {
  WORKBENCH_PAGES,
  defaultUiState,
  isRequirementExpanded,
  isWorkbenchPage,
  pageForDraftField,
  pageForRequirement,
  pageForSectionKind,
  type WorkbenchUiState,
} from '../uiState'
import type { Requirement } from '../types.gen'

function requirement(over: Partial<Requirement> & { id: string; kind: Requirement['kind'] }): Requirement {
  return { title: over.id, ...over }
}

function ui(over: Partial<WorkbenchUiState> = {}): WorkbenchUiState {
  return { ...defaultUiState(), ...over }
}

describe('workbench presentation state', () => {
  it('has stable defaults, five ordered pages and a page guard', () => {
    expect(defaultUiState()).toEqual({ depth: 'guided', page: 'overview', overrides: {} })
    expect(WORKBENCH_PAGES).toEqual(['overview', 'features', 'spells', 'equipment', 'persona'])
    for (const page of WORKBENCH_PAGES) expect(isWorkbenchPage(page)).toBe(true)
    for (const bad of ['spells2', '', null, undefined, 3, {}]) expect(isWorkbenchPage(bad)).toBe(false)
  })

  it('decides expansion from overrides, depth and default_layer', () => {
    const guidedReq = requirement({ id: 'skills', kind: 'skill', default_layer: 'guided' })
    const fullDefaultReq = requirement({ id: 'feat', kind: 'feat', default_layer: 'full' })
    const missingDefault = requirement({ id: 'persona', kind: 'persona' })

    expect(isRequirementExpanded(guidedReq, ui({ depth: 'guided' }))).toBe(false)
    expect(isRequirementExpanded(fullDefaultReq, ui({ depth: 'guided' }))).toBe(true)
    expect(isRequirementExpanded(missingDefault, ui({ depth: 'guided' }))).toBe(false)
    expect(isRequirementExpanded(guidedReq, ui({ depth: 'full' }))).toBe(true)
    expect(isRequirementExpanded(guidedReq, ui({ depth: 'workshop' }))).toBe(true)
    expect(isRequirementExpanded(guidedReq, ui({ depth: 'guided', overrides: { skills: true } }))).toBe(true)
    expect(isRequirementExpanded(fullDefaultReq, ui({ depth: 'full', overrides: { feat: false } }))).toBe(false)
  })

  it('maps requirement kinds to auto-page targets', () => {
    expect(pageForRequirement(requirement({ id: 'abilities', kind: 'abilities' }))).toBe('overview')
    expect(pageForRequirement(requirement({ id: 'persona', kind: 'persona' }))).toBe('persona')
    expect(pageForRequirement(requirement({ id: 'cantrips', kind: 'spell' }))).toBe('spells')
    expect(pageForRequirement(requirement({ id: 'equipment', kind: 'equipment' }))).toBe('equipment')
    expect(pageForRequirement(requirement({ id: 'feat', kind: 'feat' }))).toBe('features')
    expect(pageForRequirement(requirement({ id: 'subclass_ref', kind: 'subclass' }))).toBe('features')
    expect(pageForRequirement(requirement({ id: 'feature_choice:a', kind: 'feature_option' }))).toBe('features')
    expect(pageForRequirement(requirement({ id: 'ability_score_improvement', kind: 'asi' }))).toBe('features')
    expect(pageForRequirement(requirement({ id: 'class_skills', kind: 'skill' }))).toBe('overview')
    expect(pageForRequirement(requirement({ id: 'name', kind: 'text' }))).toBeNull()
    expect(pageForRequirement(requirement({
      id: 'background_equipment',
      kind: 'choice',
      payload: { draft_key: 'background_equipment_package_ref' },
    }))).toBe('persona')
    expect(pageForRequirement(requirement({
      id: 'species_size',
      kind: 'choice',
      payload: { draft_key: 'species_size' },
    }))).toBe('overview')
    expect(pageForRequirement(requirement({
      id: 'metamagic_option_ids',
      kind: 'choice',
      payload: { draft_key: 'metamagic_option_ids' },
    }))).toBe('features')
  })

  it('maps direct draft field edits to auto-page targets', () => {
    expect(pageForDraftField('background_ref')).toBe('persona')
    expect(pageForDraftField('persona.flaws')).toBe('persona')
    expect(pageForDraftField('draft.persona.ideals')).toBe('persona')
    expect(pageForDraftField('class_ref')).toBe('overview')
    expect(pageForDraftField('species_ref')).toBe('overview')
    expect(pageForDraftField('base_abilities.str')).toBe('overview')
    expect(pageForDraftField('class_spell_choices.cantrip_refs')).toBe('spells')
    expect(pageForDraftField('equipment_package_ref')).toBe('equipment')
    expect(pageForDraftField('background_equipment_package_ref')).toBe('equipment')
    expect(pageForDraftField('features.subclass_ref')).toBe('features')
    expect(pageForDraftField('name')).toBeNull()
    expect(pageForDraftField('alignment')).toBeNull()
    expect(pageForDraftField('')).toBeNull()
    expect(pageForDraftField('something_else')).toBeNull()
  })

  it('maps every sheet section kind onto the five book pages', () => {
    expect(pageForSectionKind('identity')).toBe('overview')
    expect(pageForSectionKind('abilities')).toBe('overview')
    expect(pageForSectionKind('skills')).toBe('overview')
    expect(pageForSectionKind('proficiencies')).toBe('overview')
    expect(pageForSectionKind('features')).toBe('features')
    expect(pageForSectionKind('spells')).toBe('spells')
    expect(pageForSectionKind('equipment')).toBe('equipment')
    expect(pageForSectionKind('persona')).toBe('persona')
  })
})

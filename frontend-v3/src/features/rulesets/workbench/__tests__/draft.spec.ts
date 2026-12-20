import { describe, expect, it } from 'vitest'
import {
  cloneDraft,
  emptyDraft,
  getDraftPath,
  normalizePlanInputs,
  planInputs,
  requirementDraftKey,
  requirementSelection,
  ruleContentLocale,
  samePlanInputs,
  setDraftPath,
} from '../draft'
import type { Requirement } from '../types.gen'

function requirement(over: Partial<Requirement> & { id: string; kind: Requirement['kind'] }): Requirement {
  return { title: over.id, ...over }
}

describe('draft helpers', () => {
  it('builds a structural empty draft without presetting ability_roll', () => {
    const draft = emptyDraft('zh-CN')
    expect(draft.locale).toBe('zh-CN')
    expect(draft.name).toBe('')
    expect(draft.level).toBe(1)
    expect(draft.alignment).toBe('neutral')
    expect(draft.ability_method).toBe('standard_array')
    expect(draft.base_abilities).toEqual({})
    expect(draft.class_ref).toBe('')
    expect(draft.species_ref).toBe('')
    expect(draft.background_ref).toBe('')
    expect(draft.language_refs).toEqual(['language:common'])
    expect(draft.class_spell_choices).toEqual({})
    expect(draft.ability_roll_history).toEqual([])
    expect(draft.persona).toEqual({})
    expect(draft.features).toEqual({})
    expect(draft.choices).toEqual({})
    expect('ability_roll' in draft).toBe(false)
  })

  it('reads dotted paths and tolerates missing or non-object intermediates', () => {
    const draft = setDraftPath(emptyDraft('en'), 'class_spell_choices.cantrip_refs', ['spell:fire_bolt'])
    expect(getDraftPath(draft, 'class_spell_choices.cantrip_refs')).toEqual(['spell:fire_bolt'])
    expect(getDraftPath(draft, 'class_spell_choices.missing')).toBeUndefined()
    expect(getDraftPath(draft, 'persona.flaws')).toBeUndefined()
    const broken = { ...draft, features: 'oops' }
    expect(getDraftPath(broken, 'features.subclass_ref')).toBeUndefined()
  })

  it('writes immutably, creates intermediates, overwrites non-objects and deletes with undefined', () => {
    const base = emptyDraft('zh-CN')
    const withCantrips = setDraftPath(base, 'class_spell_choices.cantrip_refs', ['spell:light'])
    expect(base).not.toBe(withCantrips)
    expect((base.class_spell_choices as Record<string, unknown>).cantrip_refs).toBeUndefined()

    const withChoice = setDraftPath(withCantrips, 'species_choice_answers.heritage', 'darkvision')
    expect(getDraftPath(withChoice, 'species_choice_answers.heritage')).toBe('darkvision')
    expect(getDraftPath(withCantrips, 'species_choice_answers.heritage')).toBeUndefined()

    const overwritten = setDraftPath({ ...base, features: ['not', 'an', 'object'] }, 'features.subclass_ref', 'subclass:champion')
    expect(overwritten.features).toEqual({ subclass_ref: 'subclass:champion' })

    const deleted = setDraftPath(withChoice, 'species_choice_answers.heritage', undefined)
    expect(getDraftPath(deleted, 'species_choice_answers.heritage')).toBeUndefined()
    expect('heritage' in (deleted.species_choice_answers as Record<string, unknown>)).toBe(false)

    expect(() => setDraftPath(base, '', 1)).toThrow()
    expect(() => setDraftPath(base, 'a..b', 1)).toThrow()
  })

  it('maps requirement payloads to draft paths including species choice ids', () => {
    const speciesChoice = requirement({
      id: 'species_choices:heritage',
      kind: 'choice',
      payload: { draft_key: 'species_choice_answers', choice_id: 'heritage' },
    })
    expect(requirementDraftKey(speciesChoice)).toBe('species_choice_answers.heritage')
    const cantrips = requirement({
      id: 'cantrips',
      kind: 'spell',
      payload: { draft_key: 'class_spell_choices.cantrip_refs' },
    })
    expect(requirementDraftKey(cantrips)).toBe('class_spell_choices.cantrip_refs')
    expect(requirementDraftKey(requirement({ id: 'plain', kind: 'choice' }))).toBe('')

    let draft = emptyDraft('en')
    draft = setDraftPath(draft, 'class_spell_choices.cantrip_refs', ['spell:light'])
    draft = setDraftPath(draft, 'species_choice_answers.heritage', 'darkvision')
    expect(requirementSelection(cantrips, draft)).toEqual(['spell:light'])
    expect(requirementSelection(speciesChoice, draft)).toBe('darkvision')
    expect(requirementSelection(requirement({ id: 'plain', kind: 'choice' }), draft)).toBeUndefined()
  })

  it('extracts the four plan inputs exactly like the server and ignores top-level subclass_ref', () => {
    const draft = {
      class_ref: 'class:wizard',
      species_ref: '   ',
      background_ref: '',
      features: { subclass_ref: 'subclass:evoker' },
      subclass_ref: 'subclass:ignored',
      ability_method: 'rolled',
      level: 5,
    }
    const inputs = planInputs(draft)
    expect(inputs).toEqual({
      class_ref: 'class:wizard',
      species_ref: null,
      background_ref: null,
      subclass_ref: 'subclass:evoker',
    })
    expect(planInputs({ subclass_ref: 'subclass:ignored', features: {} })).toEqual({
      class_ref: null,
      species_ref: null,
      background_ref: null,
      subclass_ref: null,
    })
    expect(normalizePlanInputs({ class_ref: 'class:fighter', species_ref: null })).toEqual({
      class_ref: 'class:fighter',
      species_ref: null,
      background_ref: null,
      subclass_ref: null,
    })
    expect(samePlanInputs(inputs, { ...inputs })).toBe(true)
    expect(samePlanInputs(inputs, { ...inputs, subclass_ref: 'subclass:war' })).toBe(false)
  })

  it('maps UI locales to rule content locales', () => {
    expect(ruleContentLocale('zh-CN')).toBe('zh-CN')
    expect(ruleContentLocale('en')).toBe('en')
    expect(ruleContentLocale('ja')).toBe('en')
    expect(ruleContentLocale('de')).toBe('en')
    expect(ruleContentLocale('ru')).toBe('en')
  })

  it('deep-clones drafts so copies never share nested references', () => {
    const draft = setDraftPath(emptyDraft('en'), 'class_skill_refs', ['skill:arcana'])
    const copy = cloneDraft(draft)
    ;(copy.class_skill_refs as string[]).push('skill:history')
    expect(draft.class_skill_refs).toEqual(['skill:arcana'])
    expect(copy.class_skill_refs).toEqual(['skill:arcana', 'skill:history'])
  })
})

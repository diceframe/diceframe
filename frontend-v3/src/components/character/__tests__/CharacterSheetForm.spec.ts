import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import CharacterSheetForm from '../CharacterSheetForm.vue'

setActivePinia(createPinia())

const RT_ATTRS = [
  { key: 'ws', name: 'Weapon Skill', min: 25, max: 45, roll: '2d10+25' },
  { key: 'per', name: 'Perception', min: 25, max: 45, roll: '2d10+25' },
]
const CLASSES = ['Arch-militant', 'Astropath Transcendent']
const POOLS: Record<string, string[]> = {
  'Arch-militant': ['Common Lore', 'Dodge', 'Intimidate'],
}
const LOOKUP: Record<string, { base?: number; formula?: string }> = {
  'Common Lore': { base: 5, formula: 'int' },
  Dodge: { base: 0, formula: 'ag' },
  Intimidate: { base: 0, formula: 'fel' },
}

function baseDraft() {
  return {
    character_name: 'Test',
    race: '',
    class: '',
    level: 1,
    hp: '',
    max_hp: '',
    background: '',
    portrait: null,
    attributes: { ws: 30, per: 30, int: 33, ag: 28, fel: 31 },
    skills: [] as Array<{ name: string; value: number | string }>,
  }
}

function mountForm(extra: Record<string, unknown> = {}) {
  return mount(CharacterSheetForm, {
    props: {
      mode: 'play-free',
      ruleAttributes: RT_ATTRS,
      attributeBudget: 405,
      modelValue: baseDraft(),
      ruleClasses: CLASSES,
      skillPools: POOLS,
      skillBaseLookup: LOOKUP,
      ...extra,
    },
  })
}

function lastDraft(w: ReturnType<typeof mountForm>) {
  // defineModel + in-place nested mutation: the form mutates the parent's draft
  // object directly (no update:modelValue emit) — assert against the mutated prop.
  return w.props('modelValue') as ReturnType<typeof baseDraft>
}

describe('CharacterSheetForm — RT creation consumption', () => {
  it('renders a class picker from rule_classes', () => {
    const w = mountForm()
    const select = w.find('select')
    expect(select.exists()).toBe(true)
    const options = select.findAll('option').map(o => o.element.textContent)
    expect(options).toContain('Arch-militant')
    expect(options).toContain('Astropath Transcendent')
  })

  it('falls back to a free-text class input without rule_classes', () => {
    const w = mountForm({ ruleClasses: undefined })
    expect(w.find('select').exists()).toBe(false)
  })

  it('selecting a class fills the pool with governing-characteristic values', async () => {
    const w = mountForm()
    await w.find('select').setValue('Arch-militant')
    const draft = lastDraft(w)
    expect(draft.class).toBe('Arch-militant')
    expect(draft.skills.map(s => s.name)).toEqual(['Common Lore', 'Dodge', 'Intimidate'])
    // values mirror the engine's derived path: the governing characteristic's value
    expect(draft.skills.map(s => s.value)).toEqual([33, 28, 31])
  })

  it('the per-attribute reroll button replaces one value and keeps the rest', async () => {
    const w = mountForm()
    // attribute rows are the grids containing exactly ONE range input; their
    // trailing button is the reroll (section-level wrappers hold two rows)
    const rows = w.findAll('div').filter(
      d => d.findAll('input[type="range"]').length === 1 && d.find('button').exists(),
    )
    expect(rows.length).toBe(2)
    await rows[0]!.find('button').trigger('click')
    const draft = lastDraft(w)
    expect(draft.attributes.ws).toBeGreaterThanOrEqual(27)
    expect(draft.attributes.ws).toBeLessThanOrEqual(45)
    expect(draft.attributes.per).toBe(30) // untouched — reroll ONE, keep even if worse
  })
})

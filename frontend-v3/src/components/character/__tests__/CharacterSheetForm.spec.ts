import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import CharacterSheetForm from '../CharacterSheetForm.vue'

setActivePinia(createPinia())

const RT_KEYS = ['ws', 'bs', 's', 't', 'ag', 'int', 'per', 'wp', 'fel']
const RT_ATTRS = RT_KEYS.map(k => ({ key: k, name: k.toUpperCase(), min: 25, max: 45, roll: '2d10+25' }))
const CLASSES = ['Arch-militant', 'Astropath Transcendent']
const POOLS: Record<string, string[]> = {
  'Arch-militant': ['Common Lore', 'Dodge', 'Intimidate'],
}
const LOOKUP: Record<string, { base?: number; formula?: string }> = {
  'Common Lore': { base: 5, formula: 'int' },
  Dodge: { base: 0, formula: 'ag' },
  Intimidate: { base: 0, formula: 'fel' },
  Survival: { base: 0, formula: 's' },
}
const GEAR: Record<string, { equipment?: Array<Record<string, unknown>>; inventory?: Array<Record<string, unknown>> }> = {
  'Arch-militant': { equipment: [{ name: 'Laspistol', slot: 'base' }], inventory: [{ name: 'Rations' }] },
}
const ORIGIN: Record<string, unknown> = {
  adjacency_rule: 'Trace one continuous line.',
  home_worlds: [{
    name: 'Death World',
    characteristic_modifiers: { s: 5, t: 5, wp: -5, fel: -5 },
    starting_skills: ['Survival'],
    traits: ['Hardened'],
    wounds_modifier: '1d5+2',
    fate_points: { '1-5': 2, '6-10': 3 },
    pulls_toward: ['Arch-militant'],
  }],
  birthrights: [{ name: 'Noble Born', grants: '+10 Influence', suffers: '' }],
  lure_of_the_void: [{ name: 'Tainted', options: [{ option: 'Insane', effect: '−3 Fel or −1 Fate' }] }],
  trials_and_travails: [{ name: 'The Hand of War', traits: ['Ashes of War'] }],
  motivations: [{ name: 'Endurance', effect: '+1 Wound' }, { name: 'Fortune', effect: '+1 Fate Point' }],
  fate_point_modifiers: [{ source: 'Fortune (Motivation)', delta: 1 }, { source: 'Tainted/Insane', delta: -1 }],
  profit_factor_table_1_5: [
    { roll: '1', profit_factor: 60, ship_points: 30, reading: 'Weak vessel' },
    { roll: '2-3', profit_factor: 50, ship_points: 40, reading: 'Good ship' },
  ],
  profit_factor_modifiers: [{ source: 'Noble Born (Legacy of Wealth)', delta: 1 }],
  heirloom_items_table_1_2: [{ roll: '01-20', item: 'Archeotech Laspistol' }, { roll: '21-40', item: 'Chainsword' }],
}

function baseDraft(): {
  character_name: string
  race: string
  class: string
  level: number
  hp: string
  max_hp: string
  background: string
  portrait: null
  attributes: Record<string, number>
  skills: Array<{ name: string; value: number | string }>
  equipment?: Array<Record<string, unknown>>
  inventory?: Array<Record<string, unknown>>
  origin?: Record<string, unknown>
} {
  const attributes: Record<string, number> = {}
  for (const k of RT_KEYS) attributes[k] = 30
  return {
    character_name: 'Test',
    race: '',
    class: '',
    level: 1,
    hp: '',
    max_hp: '',
    background: '',
    portrait: null,
    attributes,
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

function selectWithOption(w: ReturnType<typeof mountForm>, optionText: string) {
  return w.findAll('select').find(
    s => s.findAll('option').some(o => o.element.textContent?.trim() === optionText),
  )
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
    expect(draft.skills.map(s => s.value)).toEqual([30, 30, 30])
  })

  it('the per-attribute reroll button replaces one value and keeps the rest', async () => {
    const w = mountForm()
    // attribute rows are the grids containing exactly ONE range input; their
    // trailing button is the reroll (section-level wrappers hold multiple rows)
    const rows = w.findAll('div').filter(
      d => d.findAll('input[type="range"]').length === 1 && d.find('button').exists(),
    )
    expect(rows.length).toBe(RT_KEYS.length)
    await rows[0]!.find('button').trigger('click')
    const draft = lastDraft(w)
    expect(draft.attributes.ws).toBeGreaterThanOrEqual(27)
    expect(draft.attributes.ws).toBeLessThanOrEqual(45)
    expect(draft.attributes.per).toBe(30) // untouched — reroll ONE, keep even if worse
  })

  it('home-world selection applies modifiers, starting skills, wounds, and the origin payload', async () => {
    const w = mountForm({ originPath: ORIGIN })
    const sel = selectWithOption(w, 'Death World')
    expect(sel).toBeTruthy()
    await sel!.setValue('Death World')
    const draft = lastDraft(w)
    // Death World: s+5 t+5 wp−5 fel−5 (30 → 35/35/25/25)
    expect(draft.attributes.s).toBe(35)
    expect(draft.attributes.t).toBe(35)
    expect(draft.attributes.wp).toBe(25)
    expect(draft.attributes.fel).toBe(25)
    // the starting skill rides along at its governing-characteristic base (s=35)
    const survival = draft.skills.find(sk => sk.name === 'Survival')
    expect(survival?.value).toBe(35)
    // wounds = 2×floor(35/10)=6 + 1d5+2 (3–7) = 9–13, written to hp/max_hp
    expect(Number(draft.hp)).toBeGreaterThanOrEqual(9)
    expect(Number(draft.hp)).toBeLessThanOrEqual(13)
    expect(draft.max_hp).toBe(draft.hp)
    // the origin payload carries for the seat/engine
    const origin = draft.origin as Record<string, unknown> | undefined
    expect(origin?.home_world).toBe('Death World')
    expect(typeof origin?.fate).toBe('number')
    expect(origin?.wounds).toBeTruthy()
  })

  it('changing the home world reverts the previous modifiers', async () => {
    const w = mountForm({
      originPath: {
        ...ORIGIN,
        home_worlds: [
          { name: 'Death World', characteristic_modifiers: { s: 5 }, starting_skills: [], wounds_modifier: '1d5', fate_points: { '1-10': 2 } },
          { name: 'Void Born', characteristic_modifiers: { ag: 5 }, starting_skills: [], wounds_modifier: '1d5', fate_points: { '1-10': 3 } },
        ],
      },
    })
    await selectWithOption(w, 'Death World')!.setValue('Death World')
    expect(lastDraft(w).attributes.s).toBe(35)
    await selectWithOption(w, 'Void Born')!.setValue('Void Born')
    const draft = lastDraft(w)
    expect(draft.attributes.s).toBe(30) // reverted
    expect(draft.attributes.ag).toBe(35) // new world applied
  })

  it('class selection grants the career starter gear', async () => {
    const w = mountForm({ classStarterItems: GEAR })
    await selectWithOption(w, 'Arch-militant')!.setValue('Arch-militant')
    const draft = lastDraft(w)
    expect(draft.equipment).toHaveLength(1)
    expect(draft.inventory).toHaveLength(1)
  })
})

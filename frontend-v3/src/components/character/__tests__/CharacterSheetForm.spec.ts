import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { reactive } from 'vue'
import CharacterSheetForm from '../CharacterSheetForm.vue'

setActivePinia(createPinia())

const RT_KEYS = ['ws', 'bs', 's', 't', 'ag', 'int', 'per', 'wp', 'fel']
const RT_NAMES: Record<string, string> = {
  ws: 'Weapon Skill', bs: 'Ballistic Skill', s: 'Strength', t: 'Toughness',
  ag: 'Agility', int: 'Intelligence', per: 'Perception', wp: 'Willpower', fel: 'Fellowship',
}
const RT_ATTRS = RT_KEYS.map(k => ({ key: k, name: RT_NAMES[k]!, min: 25, max: 45, roll: '2d10+25' }))
const CLASSES = ['Arch-militant', 'Astropath Transcendent', 'Navigator', 'Rogue Trader']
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
// The book's chart grid: six tiles per row (print order = list order), eight
// careers in the final row. Index ±1 proxies the printed adjacency.
const CAREER_ROW_ORDER = ['Astropath Transcendent', 'Arch-militant', 'Void-Master', 'Explorator', 'Missionary', 'Seneschal', 'Navigator', 'Rogue Trader']
const ORIGIN: Record<string, unknown> = {
  adjacency_rule: 'Trace one continuous line.',
  home_worlds: [
    {
      name: 'Death World',
      characteristic_modifiers: { s: 5, t: 5, wp: -5, fel: -5 },
      starting_skills: ['Survival'],
      traits: ['Hardened'],
      wounds_modifier: '1d5+2',
      fate_points: { '1-5': 2, '6-10': 3 },
      pulls_toward: ['Arch-militant'],
    },
    { name: 'Void Born', characteristic_modifiers: { ag: 5 }, starting_skills: [], traits: [], wounds_modifier: '1d5', fate_points: { '1-5': 3, '6-10': 4 }, pulls_toward: ['Void-Master'] },
    { name: 'Forge World', characteristic_modifiers: {}, starting_skills: [], traits: [], wounds_modifier: '1d5+1', fate_points: { '1-5': 2, '6-9': 3, '10': 4 }, pulls_toward: [] },
    { name: 'Hive World', characteristic_modifiers: {}, starting_skills: [], traits: [], wounds_modifier: '1d5', fate_points: { '1-5': 2, '6-10': 3 }, pulls_toward: [] },
    { name: 'Imperial World', characteristic_modifiers: {}, starting_skills: [], traits: [], wounds_modifier: '1d5', fate_points: { '1-5': 2, '6-10': 3 }, pulls_toward: [] },
    { name: 'Noble Born', characteristic_modifiers: {}, starting_skills: [], traits: [], wounds_modifier: '1d5', fate_points: { '1-5': 2, '6-10': 3 }, pulls_toward: [] },
  ],
  birthrights: ['Scavenger', 'Scapegrace', 'Stubjack', 'Child of the Creed', 'Savant', 'Vaunted']
    .map(name => ({ name, grants: '+10 Influence', suffers: '' })),
  lure_of_the_void: [
    { name: 'Tainted', options: [{ option: 'Mutant', effect: '−3 Fel' }, { option: 'Insane', effect: '−3 Fel or −1 Fate' }, { option: 'Deviant Philosophy', effect: '−3 Fel' }] },
    { name: 'Criminal', options: [{ option: 'Wanted Fugitive', effect: '' }, { option: 'Hunted by a Crime Baron', effect: '' }, { option: 'Judged and Found Wanting', effect: '' }] },
    { name: 'Renegade', options: [{ option: 'Recidivist', effect: '' }, { option: 'Free-thinker', effect: '' }, { option: 'Dark Visionary', effect: '' }] },
    { name: 'Duty Bound', options: [{ option: 'Duty to the Throne', effect: '' }, { option: 'Duty to Humanity', effect: '' }, { option: 'Duty to Your Dynasty', effect: '' }] },
    { name: 'Zealot', options: [{ option: 'Blessed Scars', effect: '' }, { option: 'Unnerving Clarity', effect: '' }, { option: 'Favoured of the Faithful', effect: '' }] },
    { name: 'Chosen by Destiny', options: [{ option: 'Seeker of Truth', effect: '' }, { option: 'Xenophile', effect: '' }, { option: 'Fated for Greatness', effect: '+1 Fate' }] },
  ],
  trials_and_travails: ['The Hand of War', 'Press-ganged', 'Calamity', 'Ship-lorn', 'Dark Voyage', 'High Vendetta']
    .map(name => ({ name, traits: [] })),
  motivations: ['Endurance', 'Fortune', 'Vengeance', 'Renown', 'Pride', 'Prestige']
    .map(name => ({ name, effect: name === 'Endurance' ? '+1 Wound' : '+1 Fate Point' })),
  career_row_order: CAREER_ROW_ORDER,
  fate_point_modifiers: [{ source: 'Fortune (Motivation)', delta: 1 }, { source: 'Tainted/Insane', delta: -1 }],
  profit_factor_table_1_5: [
    { roll: '1', profit_factor: 60, ship_points: 30, reading: 'Weak vessel' },
    { roll: '2-3', profit_factor: 50, ship_points: 40, reading: 'Good ship' },
  ],
  profit_factor_modifiers: [{ source: 'Noble Born (Legacy of Wealth)', delta: 1 }],
  heirloom_items_table_1_2: [{ roll: '01-20', item: 'Archeotech Laspistol' }, { roll: '21-40', item: 'Chainsword' }],
}

// Choice-bearing tiles: Supremely Connected's Peer factions (enumerated list),
// Scavenger's binary grants, Forge World's characteristic-of-choice bonus.
const CHOICE_ORIGIN: Record<string, unknown> = {
  ...ORIGIN,
  home_worlds: [
    { name: 'Death World', characteristic_modifiers: { s: 5 }, starting_skills: [], traits: ['Hardened — may start with Jaded or Resistance (Poisons)'], wounds_modifier: '1d5', fate_points: { '1-10': 2 }, pulls_toward: [] },
    { name: 'Forge World', characteristic_modifiers: {}, starting_skills: [], traits: ['Fit For Purpose — may increase one Characteristic of choice by +3'], wounds_modifier: '1d5', fate_points: { '1-10': 2 }, pulls_toward: [], grants: [{ type: 'characteristic-mod', params: { choices: [{ characteristic: 't', delta: 3 }, { characteristic: 's', delta: 3 }] }, source: 'RT Core' }] },
    { name: 'Noble Born', characteristic_modifiers: {}, starting_skills: [], traits: ['Supremely Connected — Peer (Nobility) plus one additional Peer (Academics, Adeptus Mechanicus, Military)'], wounds_modifier: '1d5', fate_points: { '1-10': 2 }, pulls_toward: [], grants: [{ type: 'choice-of-n', label: 'Supremely Connected', params: { options: ['Academics', 'Adeptus Mechanicus', 'Military'].map(subject => ({ type: 'contact', params: { kind: 'peer', subject }, source: 'RT Core' })) }, source: 'RT Core' }] },
  ],
  birthrights: [
    { name: 'Scavenger', suffers: '', grants: [{ type: 'choice-of-n', params: { options: [{ type: 'characteristic-mod', params: { characteristic: 'wp', delta: 3 }, source: 'RT Core' }, { type: 'characteristic-mod', params: { characteristic: 'ag', delta: 3 }, source: 'RT Core' }] }, source: 'RT Core' }] },
  ],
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
      // reactive like the app's formDraft ref — the origin child publishes onto
      // the shared draft in place, and the form's computeds must re-evaluate.
      modelValue: reactive(baseDraft()),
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

function optionDisabled(sel: ReturnType<typeof selectWithOption>, index: number): boolean {
  return (sel!.findAll('option')[index]!.element as HTMLOptionElement).disabled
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
    // the origin payload carries for the seat/engine — and the trace DECIDES
    // the origin/identity field (draft.race)
    const origin = draft.origin as Record<string, unknown> | undefined
    expect(origin?.home_world).toBe('Death World')
    expect(typeof origin?.fate).toBe('number')
    expect(origin?.wounds).toBeTruthy()
    expect(draft.race).toBe('Death World')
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

  it('constrains each row to tiles adjacent to the previous pick', async () => {
    const w = mountForm({ originPath: ORIGIN })
    await selectWithOption(w, 'Death World')!.setValue('Death World')
    // Death World is tile 0 → only Scavenger (0) + Scapegrace (1) adjacent;
    // options = [placeholder, Scavenger, Scapegrace, Stubjack, …]
    const birth = selectWithOption(w, 'Scavenger')!
    expect(optionDisabled(birth, 1)).toBe(false)
    expect(optionDisabled(birth, 2)).toBe(false)
    expect(optionDisabled(birth, 3)).toBe(true)
    expect(optionDisabled(birth, 6)).toBe(true)
  })

  it('GM variants lift the adjacency constraint', async () => {
    const w = mountForm({ originPath: ORIGIN })
    await selectWithOption(w, 'Death World')!.setValue('Death World')
    await w.find('[role="switch"]').trigger('click')
    const birth = selectWithOption(w, 'Scavenger')!
    expect(optionDisabled(birth, 3)).toBe(false)
    expect(optionDisabled(birth, 6)).toBe(false)
  })

  it('changing an earlier row cascade-clears the downstream picks', async () => {
    const w = mountForm({ originPath: ORIGIN })
    await selectWithOption(w, 'Death World')!.setValue('Death World')
    await selectWithOption(w, 'Scavenger')!.setValue('Scavenger')
    expect((lastDraft(w).origin as Record<string, unknown>)?.birthright).toBe('Scavenger')
    await selectWithOption(w, 'Void Born')!.setValue('Void Born')
    const origin = lastDraft(w).origin as Record<string, unknown>
    expect(origin?.birthright ?? null).toBeNull()
    expect(selectWithOption(w, 'Scavenger')!.element.value).toBe('')
  })

  it('the motivation pick publishes adjacent careers; the class picker constrains', async () => {
    const w = mountForm({ originPath: ORIGIN })
    // a full index-0 trace: every tile adjacent to the previous
    await selectWithOption(w, 'Death World')!.setValue('Death World')
    await selectWithOption(w, 'Scavenger')!.setValue('Scavenger')
    await selectWithOption(w, 'Tainted: Mutant')!.setValue('Tainted: Mutant')
    await selectWithOption(w, 'The Hand of War')!.setValue('The Hand of War')
    await selectWithOption(w, 'Endurance')!.setValue('Endurance')
    const origin = lastDraft(w).origin as Record<string, unknown>
    expect(origin?.trace_complete).toBe(true)
    // the five tiles compose the origin/identity field (draft.race)
    const derived = 'Death World · Scavenger · Tainted: Mutant · The Hand of War · Endurance'
    expect(origin?.derived_identity).toBe(derived)
    expect(lastDraft(w).race).toBe(derived)
    // Motivation tile 0 (Endurance) → career tiles 0–1 adjacent to it
    expect(origin?.adjacent_careers).toEqual(['Astropath Transcendent', 'Arch-militant'])
    // the form's class picker: Navigator (career tile 6) disabled, adjacent enabled
    const classSel = w.find('select')
    const navOpt = classSel.findAll('option').find(o => o.element.textContent?.trim() === 'Navigator')
    const amOpt = classSel.findAll('option').find(o => o.element.textContent?.trim() === 'Arch-militant')
    expect((navOpt!.element as HTMLOptionElement).disabled).toBe(true)
    expect((amOpt!.element as HTMLOptionElement).disabled).toBe(false)
  })

  it('choice-bearing tiles prompt for a selection and record the pick', async () => {
    const w = mountForm({ originPath: CHOICE_ORIGIN })
    await selectWithOption(w, 'Noble Born')!.setValue('Noble Born')
    // the Supremely Connected choice renders with the enumerated Peer factions
    const peerSel = selectWithOption(w, 'Military')
    expect(peerSel).toBeTruthy()
    await peerSel!.setValue('Military')
    const origin = lastDraft(w).origin as Record<string, unknown>
    const choices = origin?.choices as Record<string, { label: string; pick: string }>
    const picks = Object.values(choices)
    expect(picks).toHaveLength(1)
    expect(picks[0]!.pick).toBe('Military')
    expect(picks[0]!.label).toContain('Supremely Connected')
  })

  it('a mechanical choice (+3 Agility) applies to the attribute', async () => {
    const w = mountForm({ originPath: CHOICE_ORIGIN })
    await selectWithOption(w, 'Death World')!.setValue('Death World')
    await selectWithOption(w, 'Scavenger')!.setValue('Scavenger')
    const agSel = selectWithOption(w, '+3 Agility')
    expect(agSel).toBeTruthy()
    await agSel!.setValue('+3 Agility')
    const draft = lastDraft(w)
    expect(draft.attributes.ag).toBe(33) // 30 + 3
    expect(draft.attributes.wp).toBe(30) // the other option untouched
  })

  it('a characteristic-of-choice pick applies its flat bonus', async () => {
    const w = mountForm({ originPath: CHOICE_ORIGIN })
    await selectWithOption(w, 'Forge World')!.setValue('Forge World')
    const tSel = selectWithOption(w, 'Toughness')
    expect(tSel).toBeTruthy()
    await tSel!.setValue('Toughness')
    expect(lastDraft(w).attributes.t).toBe(33)
  })

  it('the book package fills skills with descriptors and governing values', async () => {
    const w = mountForm({
      startingSkillsBook: {
        'Arch-militant': 'Command (Fel), Common Lore (Imperium) (Int), Speak Language (High Gothic, Low Gothic) (Int)',
      },
    })
    await w.find('select').setValue('Arch-militant')
    const draft = lastDraft(w)
    expect(draft.skills.map(s => s.name)).toEqual([
      'Command',
      'Common Lore (Imperium)',
      'Speak Language (High Gothic)',
      'Speak Language (Low Gothic)',
    ])
    // values = the governing characteristics (all 30 in the fixture)
    expect(draft.skills.every(s => s.value === 30)).toBe(true)
  })

  it('re-fills a hydrated seat whose book package is incomplete', () => {
    // hydrateDraftFromSeat restores the class + whatever skills the seat saved;
    // the fill only ever ran on a USER class-change, so a restored seat kept a
    // stale/partial package. The form's watch must re-apply it on mount.
    const w = mountForm({
      modelValue: reactive({
        ...baseDraft(),
        class: 'Rogue Trader',
        skills: [{ name: 'Literacy', value: 28 }],
      }),
      startingSkillsBook: {
        'Rogue Trader': 'Command (Fel), Commerce (Fel), Charm (Fel), Common Lore (Imperium) (Int), Evaluate (Int), Literacy (Int), Scholastic Lore (Astromancy) (Int), Speak Language (High Gothic, Low Gothic) (Int)',
      },
    })
    const names = lastDraft(w).skills.map(s => s.name)
    expect(names).toContain('Command')
    expect(names).toContain('Commerce')
    expect(names).toContain('Charm')
    expect(names).toContain('Evaluate')
    expect(names).toContain('Literacy')
    expect(names).toContain('Speak Language (High Gothic)')
  })

  it('leaves a complete package alone — curated additions survive', () => {
    const w = mountForm({
      modelValue: reactive({
        ...baseDraft(),
        class: 'Rogue Trader',
        skills: [
          { name: 'Command', value: 30 }, { name: 'Commerce', value: 30 }, { name: 'Charm', value: 30 },
          { name: 'Common Lore (Imperium)', value: 30 }, { name: 'Evaluate', value: 30 }, { name: 'Literacy', value: 30 },
          { name: 'Scholastic Lore (Astromancy)', value: 30 }, { name: 'Speak Language (High Gothic)', value: 30 },
          { name: 'Speak Language (Low Gothic)', value: 30 },
          { name: 'Survival', value: 30 },
        ],
      }),
      startingSkillsBook: {
        'Rogue Trader': 'Command (Fel), Commerce (Fel), Charm (Fel), Common Lore (Imperium) (Int), Evaluate (Int), Literacy (Int), Scholastic Lore (Astromancy) (Int), Speak Language (High Gothic, Low Gothic) (Int)',
      },
    })
    const names = lastDraft(w).skills.map(s => s.name)
    expect(names).toContain('Survival')
    expect(names).toContain('Command')
    expect(names.length).toBe(10)
  })

  it('a class the trace no longer reaches is cleared (GM variants off)', async () => {
    const w = mountForm({ originPath: ORIGIN })
    await w.find('select').setValue('Arch-militant')
    // Pride is motivation tile 4 → grid tiles 4–5 (Missionary/Seneschal)
    await selectWithOption(w, 'Pride')!.setValue('Pride')
    expect(lastDraft(w).class).toBe('')
  })

  it('GM variants lift the career constraint — an off-trace class survives', async () => {
    const w = mountForm({ originPath: ORIGIN })
    await w.find('select').setValue('Arch-militant')
    await w.find('[role="switch"]').trigger('click')
    await selectWithOption(w, 'Pride')!.setValue('Pride')
    expect(lastDraft(w).class).toBe('Arch-militant')
  })

  it('Prestige reaches Rogue Trader — the own-column career connects from the final motivation', async () => {
    const w = mountForm({ originPath: ORIGIN })
    await selectWithOption(w, 'Prestige')!.setValue('Prestige')
    const origin = lastDraft(w).origin as Record<string, unknown>
    // grid (Seneschal/Navigator) + the own-column Rogue Trader from Prestige alone
    expect(origin?.adjacent_careers).toEqual(['Seneschal', 'Navigator', 'Rogue Trader'])
    // …and Rogue Trader is now selectable in the class picker
    const rtOpt = w.find('select').findAll('option').find(o => o.element.textContent?.trim() === 'Rogue Trader')
    expect(rtOpt).toBeTruthy()
    expect((rtOpt!.element as HTMLOptionElement).disabled).toBe(false)
  })
})

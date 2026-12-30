import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { reactive } from 'vue'
import { i18n } from '@/lib/i18n'
import CombatActionDock from '../CombatActionDock.vue'
import type { GridCombat } from '../useGridCombat'
import type {
  RulesetCombatAction,
  RulesetCombatSpell,
  RulesetSceneObject,
} from '@/features/rulesets/contracts/playContract'

function stubGrid(): GridCombat {
  return reactive({
    isGrid: false,
    board: null,
    cellSize: 5,
    diagonalRule: {},
    selectedCell: null,
    reachable: new Set<string>(),
    canMove: false,
    placementArmed: false,
    canPlace: false,
    placingOrigin: false,
    originPoint: null,
    overlay: null,
    rangeCells: null,
    rangeGates: false,
    chooseCell: () => {},
    chooseOrigin: () => {},
    stageMove: () => {},
    clearSelection: () => {},
  }) as unknown as GridCombat
}

const ANIMATE_DEAD: RulesetCombatSpell = {
  spell_ref: 'spell:animate_dead',
  name: 'Animate Dead',
  level: 3,
  mode: 'summon',
  target_scope: 'self',
  target_side: 'ally',
  available_slot_levels: [3, 4],
  summon_kind: 'remains',
  summon_forms: [
    { id: 'skeleton', name: 'Skeleton', remains_kind: 'bones' },
    { id: 'zombie', name: 'Zombie', remains_kind: 'corpse' },
  ],
  summon_control: { cost: 'bonus_action', range_ft: 60, hours: 24 },
  summon_counts: {
    animate: { base: 1, per_slot: 2 },
    reassert: { base: 4, per_slot: 2 },
  },
}

const OWN_SUMMONS = [1, 2, 3, 4].map(index => ({
  actor_id: `summon:animate_dead:u1:${index}`,
  name: `Zombie ${index}`,
  kind: 'summon',
  side: 'party',
  hp: 15,
  max_hp: 15,
  owner_actor_id: 'player:u1',
  source_spell_ref: 'spell:animate_dead',
}))

const CAST_ACTION: RulesetCombatAction = {
  type: 'cast_spell',
  actor_id: 'player:u1',
  expected_version: 3,
  spells: [ANIMATE_DEAD],
  targets: [
    { actor_id: 'player:u1', name: 'Hero', kind: 'player', side: 'party', hp: 20, max_hp: 20 },
    { actor_id: 'enemy:goblin-1', name: 'Goblin', kind: 'enemy', hp: 0, max_hp: 7 },
    ...OWN_SUMMONS,
    {
      actor_id: 'summon:create_undead:u1:1', name: 'Ghoul', kind: 'summon', side: 'party', hp: 20, max_hp: 20,
      owner_actor_id: 'player:u1', source_spell_ref: 'spell:create_undead',
    },
    {
      actor_id: 'summon:animate_dead:u2:1', name: 'Ally Zombie', kind: 'summon', side: 'party', hp: 15, max_hp: 15,
      owner_actor_id: 'player:u2', source_spell_ref: 'spell:animate_dead',
    },
  ],
}

const REMAINS: RulesetSceneObject = {
  id: 'remains:enemy:goblin-1',
  kind: 'remains.corpse',
  location: { position: 10 },
  size: 'small',
  attrs: { creature_type: 'humanoid' },
}

const EXTRA_OBJECTS: RulesetSceneObject[] = [
  { id: 'remains:bones-1', kind: 'remains.bones', location: { position: 11 }, size: 'small', attrs: { creature_type: 'humanoid' } },
  { id: 'remains:other-1', kind: 'remains.other', location: { position: 12 }, size: 'small', attrs: {} },
  { id: 'remains:large-1', kind: 'remains.corpse', location: { position: 13 }, size: 'large', attrs: { creature_type: 'humanoid' } },
  { id: 'remains:beast-1', kind: 'remains.corpse', location: { position: 14 }, size: 'medium', attrs: { creature_type: 'beast' } },
]

function mountSpellDock(sceneObjects: RulesetSceneObject[], spell = ANIMATE_DEAD) {
  i18n.global.locale.value = 'zh-CN'
  return mount(CombatActionDock, {
    global: { plugins: [i18n] },
    props: {
      gameKey: 'g1',
      stateVersion: 3,
      actions: [{ ...CAST_ACTION, spells: [spell] }],
      currentActor: { actor_id: 'player:u1', name: 'Hero', kind: 'player', hp: 20, max_hp: 20 },
      economy: { action: true, bonus_action: true, movement: 30 },
      tokens: [],
      grid: stubGrid(),
      sceneObjects,
      targetId: '',
      distanceToTarget: 0,
      tab: 'spell',
      spellRef: '',
      castOriginId: '',
    },
  })
}

const optionValues = (wrapper: ReturnType<typeof mountSpellDock>, index: number) =>
  wrapper.get(`[data-testid="spell-target-${index}"]`)
    .findAll('option')
    .map(option => option.attributes('value'))

const castButton = (wrapper: ReturnType<typeof mountSpellDock>) =>
  wrapper.findAll('button').find(button => button.text().includes('施放法术'))!

describe('CombatSpellPane remains summon contract (S0-SUMMON S5 + GAP-92 residual)', () => {
  it('animates filtered scene objects in animate mode without summon_form', async () => {
    const wrapper = mountSpellDock([REMAINS, ...EXTRA_OBJECTS])
    expect((wrapper.get('[data-testid="remains-mode-select"]').element as HTMLSelectElement).value).toBe('animate')
    expect(optionValues(wrapper, 0)).toEqual([
      '',
      'remains:enemy:goblin-1',
      'remains:bones-1',
    ])
    expect(wrapper.find('[data-testid="summon-form-select"]').exists()).toBe(false)
    expect((wrapper.get('[data-testid="spell-target-0"]').element as HTMLSelectElement).value)
      .toBe('remains:enemy:goblin-1')

    await castButton(wrapper).trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'cast_spell',
      actor_id: 'player:u1',
      spell_ref: 'spell:animate_dead',
      slot_level: 3,
      target_id: 'player:u1',
      summon_remains: ['remains:enemy:goblin-1'],
    })
    wrapper.unmount()
  })

  it('switches to reassert mode with its own 4-slot limit and filtered servant candidates', async () => {
    const wrapper = mountSpellDock([REMAINS])
    expect(wrapper.find('[data-testid="spell-target-1"]').exists()).toBe(false)
    await wrapper.get('[data-testid="remains-mode-select"]').setValue('reassert')
    expect(wrapper.find('[data-testid="spell-target-1"]').exists()).toBe(false)
    expect(optionValues(wrapper, 0)).toEqual([
      '',
      ...OWN_SUMMONS.map(row => row.actor_id),
    ])

    const four = wrapper.findAll('button').find(button => button.text().trim() === '4')!
    await four.trigger('click')
    expect(wrapper.find('[data-testid="spell-target-3"]').exists()).toBe(true)
    for (let index = 0; index < OWN_SUMMONS.length; index += 1) {
      await wrapper.get(`[data-testid="spell-target-${index}"]`).setValue(OWN_SUMMONS[index]!.actor_id)
    }
    await castButton(wrapper).trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'cast_spell',
      actor_id: 'player:u1',
      spell_ref: 'spell:animate_dead',
      slot_level: 3,
      target_id: 'player:u1',
      summon_reassert: OWN_SUMMONS.map(row => row.actor_id),
    })

    // Switching back to animate resets selection to a single slot and no reassert ids.
    await wrapper.get('[data-testid="remains-mode-select"]').setValue('animate')
    expect(wrapper.find('[data-testid="spell-target-1"]').exists()).toBe(false)
    expect((wrapper.get('[data-testid="spell-target-0"]').element as HTMLSelectElement).value).toBe('')
    await wrapper.get('[data-testid="spell-target-0"]').setValue('remains:enemy:goblin-1')
    await castButton(wrapper).trigger('click')
    expect(wrapper.emitted('stage')?.[1]?.[0]).toMatchObject({
      summon_remains: ['remains:enemy:goblin-1'],
    })
    expect((wrapper.emitted('stage')?.[1]?.[0] as Record<string, unknown>).summon_reassert).toBeUndefined()
    wrapper.unmount()
  })

  it('keeps create_undead restricted to corpse remains and gentle repose broad remains', async () => {
    const createUndead: RulesetCombatSpell = {
      ...ANIMATE_DEAD,
      spell_ref: 'spell:create_undead',
      name: 'Create Undead',
      level: 6,
      summon_forms: [{ id: 'ghoul', name: 'Ghoul', remains_kind: 'corpse' }],
      summon_counts: { animate: { base: 3, per_slot: 1 }, reassert: { base: 3, per_slot: 1 } },
    }
    const wrapper = mountSpellDock([REMAINS, ...EXTRA_OBJECTS], createUndead)
    expect(optionValues(wrapper, 0)).toEqual(['', 'remains:enemy:goblin-1'])
    wrapper.unmount()

    const preserveWrapper = mountSpellDock([REMAINS, ...EXTRA_OBJECTS], {
      spell_ref: 'spell:gentle_repose',
      name: 'Gentle Repose',
      level: 2,
      mode: 'preserve',
      target_side: 'ally',
      available_slot_levels: [2],
    })
    expect(optionValues(preserveWrapper, 0)).toEqual([
      '',
      REMAINS.id,
      ...EXTRA_OBJECTS.map(item => item.id),
    ])
    preserveWrapper.unmount()
  })
})

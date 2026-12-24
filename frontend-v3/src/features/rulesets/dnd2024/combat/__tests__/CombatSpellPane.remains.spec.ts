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

const CAST_ACTION: RulesetCombatAction = {
  type: 'cast_spell',
  actor_id: 'player:u1',
  expected_version: 3,
  spells: [ANIMATE_DEAD],
  targets: [
    { actor_id: 'player:u1', name: 'Hero', kind: 'player', side: 'party', hp: 20, max_hp: 20 },
    { actor_id: 'enemy:goblin-1', name: 'Goblin', kind: 'enemy', hp: 0, max_hp: 7 },
    { actor_id: 'summon:animate_dead:u1:1', name: 'Zombie', kind: 'summon', side: 'party', hp: 15, max_hp: 15 },
  ],
}

const REMAINS: RulesetSceneObject = {
  id: 'remains:enemy:goblin-1',
  kind: 'remains.corpse',
  location: { position: 10 },
  size: 'small',
  attrs: { creature_type: 'humanoid' },
}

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

describe('CombatSpellPane remains summon contract (S0-SUMMON S5)', () => {
  it('animates a projected scene object by id without sending a summon_form', async () => {
    const wrapper = mountSpellDock([REMAINS])
    const select = wrapper.get('[data-testid="spell-target-0"]')
    expect(select.findAll('option').map(o => o.attributes('value'))).toEqual([
      '',
      'remains:enemy:goblin-1',
      'summon:animate_dead:u1:1',
    ])
    expect(select.findAll('option')[1]!.text()).toContain('尸体 · enemy:goblin-1')
    expect(select.findAll('option')[1]!.text()).not.toContain('HP')
    // The backend derives the form from the remains kind; no form picker.
    expect(wrapper.find('[data-testid="summon-form-select"]').exists()).toBe(false)
    expect((select.element as HTMLSelectElement).value).toBe('remains:enemy:goblin-1')

    const cast = wrapper.findAll('button').find(b => b.text().includes('施放法术'))
    expect(cast).toBeTruthy()
    await cast!.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'cast_spell',
      actor_id: 'player:u1',
      spell_ref: 'spell:animate_dead',
      slot_level: 3,
      target_id: 'player:u1',
      summon_remains: ['remains:enemy:goblin-1'],
    })
    const payload = wrapper.emitted('stage')?.[0]?.[0] as Record<string, unknown>
    expect(payload.summon_form).toBeUndefined()
    wrapper.unmount()
  })

  it('keeps reassert control on the summoned undead actor id', async () => {
    const wrapper = mountSpellDock([REMAINS])
    await wrapper.get('[data-testid="spell-target-0"]').setValue('summon:animate_dead:u1:1')
    const cast = wrapper.findAll('button').find(b => b.text().includes('施放法术'))
    expect(cast).toBeTruthy()
    await cast!.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'cast_spell',
      actor_id: 'player:u1',
      spell_ref: 'spell:animate_dead',
      slot_level: 3,
      target_id: 'player:u1',
      summon_reassert: ['summon:animate_dead:u1:1'],
    })
    wrapper.unmount()
  })
})


it('casts a preserve spell using the remaining scene object instead of a creature', async () => {
  const wrapper = mountSpellDock([REMAINS], {
    spell_ref: 'spell:gentle_repose',
    name: 'Gentle Repose',
    level: 2,
    mode: 'preserve',
    target_side: 'ally',
    available_slot_levels: [2],
  })
  try {
    const select = wrapper.get('[data-testid="spell-target-0"]')
    expect(select.findAll('option').map(option => option.attributes('value'))).toEqual([
      '', REMAINS.id,
    ])
    const cast = wrapper.findAll('button').find(button => button.text().includes('施放法术'))
    await cast!.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'cast_spell',
      actor_id: 'player:u1',
      spell_ref: 'spell:gentle_repose',
      slot_level: 2,
      preserve_remains: REMAINS.id,
    })
  } finally {
    wrapper.unmount()
  }
})

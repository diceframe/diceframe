import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { reactive } from 'vue'
import { i18n } from '@/lib/i18n'
import CombatSpellPane from '../CombatSpellPane.vue'
import type { GridCombat } from '../useGridCombat'
import type {
  RulesetCombatAction,
  RulesetCombatActor,
  RulesetCombatSpell,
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

const ACTOR: RulesetCombatActor = {
  actor_id: 'player:u1', name: 'Hero', kind: 'player', side: 'party', hp: 20, max_hp: 20,
}

const LIGHT: RulesetCombatSpell = {
  spell_ref: 'spell:light',
  name: 'Light',
  level: 0,
  casting_time: 'Action',
  available_slot_levels: [0],
  mode: 'adjudication',
  adjudication: true,
  needs_gm_reply: false,
  target_kind: 'object',
  required_targets: true,
  target_side: 'ally',
  target_count: 1,
  description: 'You touch one object and cause it to shed bright light.',
  school: 'evocation',
  duration: '1 hour',
  range_text: 'Touch',
  components: ['V', 'M'],
  material_text: 'a firefly or phosphorescent moss',
  concentration: false,
}

const DETECT_MAGIC: RulesetCombatSpell = {
  spell_ref: 'spell:detect_magic',
  name: 'Detect Magic',
  level: 1,
  casting_time: 'Action or Ritual',
  available_slot_levels: [1, 2],
  mode: 'adjudication',
  adjudication: true,
  needs_gm_reply: true,
  target_kind: 'self',
  required_targets: false,
  target_side: 'ally',
  target_count: 1,
  description: 'For the duration, you sense the presence of magic.',
  school: 'divination',
  duration: 'Concentration, up to 10 minutes',
  range_text: 'Self',
  components: ['V', 'S'],
  material_text: '',
  concentration: true,
}

function mountPane(spell: RulesetCombatSpell) {
  i18n.global.locale.value = 'zh-CN'
  const action: RulesetCombatAction = {
    type: 'cast_spell',
    actor_id: 'player:u1',
    expected_version: 3,
    spells: [spell],
    targets: [ACTOR],
  }
  return mount(CombatSpellPane, {
    global: { plugins: [i18n] },
    props: {
      gameKey: 'g1',
      stateVersion: 3,
      spellAction: action,
      currentActor: ACTOR,
      tokens: [],
      grid: stubGrid(),
      busy: false,
      spellRef: spell.spell_ref,
      castOriginId: '',
    },
  })
}

describe('CombatSpellPane adjudication spells', () => {
  it('shows the printed spell text and requires an object declaration before casting', async () => {
    const wrapper = mountPane(LIGHT)
    expect(wrapper.find('[data-testid="field-spell-text"]').exists()).toBe(true)
    const text = wrapper.text()
    expect(text).toContain('Light')
    expect(text).toContain('You touch one object and cause it to shed bright light.')
    expect(text).toContain('自动结算')
    expect(text).not.toContain('提交后由 GM 用自己的话答复')
    expect(wrapper.find('[data-testid="combat-adjudication-declaration"]').exists()).toBe(true)

    const cast = wrapper.findAll('button').find(button => button.text().includes('施放法术'))
    expect(cast).toBeTruthy()
    expect(cast!.attributes('disabled')).toBeDefined()

    await wrapper.find('[data-testid="combat-adjudication-declaration"]').setValue('staff')
    expect(cast!.attributes('disabled')).toBeUndefined()
    await cast!.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'cast_spell',
      actor_id: 'player:u1',
      spell_ref: 'spell:light',
      slot_level: 0,
      declarations: [{ kind: 'object', label: 'staff' }],
    })
    wrapper.unmount()
  })

  it('casts a self adjudication spell directly without declarations or target selection', async () => {
    const wrapper = mountPane(DETECT_MAGIC)
    expect(wrapper.find('[data-testid="combat-adjudication-declaration"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="spell-target-0"]').exists()).toBe(false)
    const cast = wrapper.findAll('button').find(button => button.text().includes('施放法术'))
    expect(cast).toBeTruthy()
    expect(cast!.attributes('disabled')).toBeUndefined()
    await cast!.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'cast_spell',
      actor_id: 'player:u1',
      spell_ref: 'spell:detect_magic',
      slot_level: 1,
    })
    wrapper.unmount()
  })

  it('passes the chosen casting_time_mode for mode-bearing combat adjudication spells', async () => {
    const plantGrowth: RulesetCombatSpell = {
      ...LIGHT,
      spell_ref: 'spell:plant_growth',
      name: 'Plant Growth',
      level: 3,
      casting_time: 'Action (Overgrowth) or 8 hours (Enrichment)',
      available_slot_levels: [3],
      casting_time_modes: [{ id: 'overgrowth', casting_time: 'Action', time_cost_seconds: 6 }],
    }
    const wrapper = mountPane(plantGrowth)
    const modeSelect = wrapper.get('[data-testid="combat-casting-time-mode"]')
    expect((modeSelect.element as HTMLSelectElement).value).toBe('overgrowth')

    await wrapper.get('[data-testid="combat-adjudication-declaration"]').setValue('the clearing')
    const cast = wrapper.findAll('button').find(button => button.text().includes('施放法术'))!
    expect(cast.attributes('disabled')).toBeUndefined()
    await cast.trigger('click')
    expect(wrapper.emitted('stage')?.[0]?.[0]).toEqual({
      type: 'cast_spell',
      actor_id: 'player:u1',
      spell_ref: 'spell:plant_growth',
      slot_level: 3,
      declarations: [{ kind: 'object', label: 'the clearing' }],
      casting_time_mode: 'overgrowth',
    })
    wrapper.unmount()
  })
})

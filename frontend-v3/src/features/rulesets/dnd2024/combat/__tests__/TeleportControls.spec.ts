import { computed, nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import { i18n } from '@/lib/i18n'
import TeleportControls from '../TeleportControls.vue'
import type { RulesetCombatActor, RulesetCombatSpell } from '@/features/rulesets/contracts/playContract'
import { useTeleportCast } from '../useTeleportCast'

const ALLY = 'player:ally'
const BARD = 'player:bard'
const CELLS = ['1,1', '2,2', '3,3', '4,4']

function makeSpell(overrides: Partial<RulesetCombatSpell> = {}): RulesetCombatSpell {
  return {
    spell_ref: 'spell:dimension_door',
    name: 'Dimension Door',
    level: 4,
    mode: 'teleport',
    available_slot_levels: [4],
    range: 500,
    range_base: 500,
    range_scope: { kind: 'cells', cells: CELLS },
    companions: { max: 1, within_ft: 5, arrival_ft: 5 },
    failed_arrival: { damage: '4d6', damage_type: 'force' },
    teleport_companions: [ALLY],
    ...overrides,
  }
}

const TARGETS: RulesetCombatActor[] = [
  { actor_id: 'player:gm', name: 'Guardian', kind: 'player', side: 'party' },
  { actor_id: ALLY, name: 'Ally', kind: 'player', side: 'party' },
  { actor_id: BARD, name: 'Bard', kind: 'player', side: 'party' },
  { actor_id: 'enemy:goblin-1', name: 'Goblin', kind: 'enemy', side: 'enemy' },
]

function setup(initial: RulesetCombatSpell = makeSpell(), grid = true) {
  const spell = ref<RulesetCombatSpell>(initial)
  const gridRef = ref(grid)
  const teleport = useTeleportCast({
    spell,
    grid: gridRef,
    rangeBase: computed(() => Number(spell.value?.range_base ?? spell.value?.range ?? 0)),
  })
  return { spell, gridRef, teleport }
}

describe('TeleportControls', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  function mountControls(options: {
    spell?: RulesetCombatSpell
    grid?: boolean
    targets?: RulesetCombatActor[]
    previewError?: string
    previewPending?: boolean
  } = {}) {
    const state = setup(options.spell ?? makeSpell(), options.grid ?? true)
    const wrapper = mount(TeleportControls, {
      global: { plugins: [i18n] },
      props: {
        spell: state.spell.value,
        grid: state.gridRef.value,
        teleport: state.teleport,
        targets: options.targets ?? TARGETS,
        previewError: options.previewError,
        previewPending: options.previewPending,
      },
    })
    return { ...state, wrapper }
  }

  it('renders nothing outside a teleport card', () => {
    const { wrapper } = mountControls({ spell: { spell_ref: 'spell:shield', name: 'Shield', mode: 'buff', available_slot_levels: [1] } })
    expect(wrapper.find('[data-testid="combat-teleport-controls"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows the destination hint, the chosen cell, clear and the companion arming banner', async () => {
    const { wrapper, teleport } = mountControls()

    expect(wrapper.get('[data-testid="teleport-destination-row"]').text())
      .toContain('在棋盘上点一格作为落点')
    expect(wrapper.find('[data-testid="teleport-destination"]').exists()).toBe(false)

    teleport.pick({ x: 2, y: 2 })
    await nextTick()
    expect(wrapper.get('[data-testid="teleport-destination"]').text()).toBe('2, 2')

    await wrapper.get('[data-testid="teleport-clear"]').trigger('click')
    await nextTick()
    expect(wrapper.find('[data-testid="teleport-destination"]').exists()).toBe(false)
    expect(teleport.cell).toBeNull()

    teleport.addPassenger(ALLY)
    await nextTick()
    await wrapper.get('[data-testid="teleport-pick-passenger-cell"]').trigger('click')
    await nextTick()
    expect(wrapper.get('[data-testid="teleport-arm-hint"]').text()).toContain('正在为 Ally 选落点')
    expect(teleport.armed).toBe(ALLY)

    await wrapper.get('[data-testid="teleport-arm-cancel"]').trigger('click')
    await nextTick()
    expect(wrapper.find('[data-testid="teleport-arm-hint"]').exists()).toBe(false)
    expect(teleport.armed).toBe('caster')
    wrapper.unmount()
  })

  it('lists only projected companions, gates the add button and stops at max', async () => {
    const { wrapper, teleport } = mountControls()

    const select = () => wrapper.get('[data-testid="teleport-companion-select"]')
    expect(select().findAll('option').map(option => option.attributes('value'))).toEqual(['', ALLY])
    expect(select().findAll('option').map(option => option.text())).toEqual(['选择同行者', 'Ally'])
    expect(wrapper.get('[data-testid="teleport-add-companion"]').attributes('disabled')).toBeDefined()

    await select().setValue(ALLY)
    expect(wrapper.get('[data-testid="teleport-add-companion"]').attributes('disabled')).toBeUndefined()
    await wrapper.get('[data-testid="teleport-add-companion"]').trigger('click')
    await nextTick()

    const row = wrapper.get('[data-testid="teleport-passenger"]')
    expect(row.attributes('data-passenger')).toBe(ALLY)
    expect(wrapper.get('[data-testid="teleport-passenger-pending"]').text()).toBe('待选落点')
    expect(wrapper.find('[data-testid="teleport-pick-passenger-cell"]').exists()).toBe(true)
    // 已满员（max 1）：不再给下拉，也不显示"没有同伴"。
    expect(wrapper.find('[data-testid="teleport-companion-select"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-no-companion"]').exists()).toBe(false)

    await wrapper.get('[data-testid="teleport-remove-passenger"]').trigger('click')
    await nextTick()
    expect(wrapper.find('[data-testid="teleport-passenger"]').exists()).toBe(false)
    expect(teleport.usablePassengers).toEqual([])
    expect(wrapper.find('[data-testid="teleport-companion-select"]').exists()).toBe(true)
    wrapper.unmount()

    const empty = mountControls({ spell: makeSpell({ teleport_companions: [] }) })
    expect(empty.wrapper.get('[data-testid="teleport-no-companion"]').text()).toBe('附近没有可带的同伴')
    expect(empty.wrapper.find('[data-testid="teleport-companion-select"]').exists()).toBe(false)
    empty.wrapper.unmount()
  })

  it('keeps the theater distance input, hides the grid warning, and drops cell controls', async () => {
    const { wrapper, teleport } = mountControls({ grid: false })

    expect(wrapper.find('[data-testid="teleport-distance-input"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="teleport-distance-hint"]').text()).toContain('±500')
    expect(wrapper.find('[data-testid="teleport-failed-arrival"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-companions"]').exists()).toBe(true)

    teleport.addPassenger(ALLY)
    await nextTick()
    expect(wrapper.get('[data-testid="teleport-passenger"]').attributes('data-passenger')).toBe(ALLY)
    expect(wrapper.find('[data-testid="teleport-pick-passenger-cell"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-passenger-pending"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-destination-row"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('warns about a blocked arrival on grid with the localized damage type', () => {
    const { wrapper } = mountControls({ grid: true })
    const warning = wrapper.get('[data-testid="teleport-failed-arrival"]')
    expect(warning.text()).toContain('4d6')
    expect(warning.text()).toContain('力场')
    expect(warning.text()).not.toContain('force')
    wrapper.unmount()
  })

  it('shows the pending marker and the mapped preview error', async () => {
    const mapped = '这个格子已被其他生物占据，无法在那里落地。'
    const { wrapper } = mountControls({ previewPending: true, previewError: mapped })

    expect(wrapper.find('[data-testid="teleport-preview-error"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="teleport-preview-error"]').attributes('role')).toBe('alert')
    expect(wrapper.get('[data-testid="teleport-preview-error"]').text()).toBe(mapped)
    expect(wrapper.get('[role="status"]').text()).toBe('…')

    await wrapper.setProps({ previewPending: false, previewError: '' })
    await nextTick()
    expect(wrapper.find('[data-testid="teleport-preview-error"]').exists()).toBe(false)
    expect(wrapper.find('[role="status"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('sanitizes the passenger rows when the spell row refreshes', async () => {
    const { wrapper, spell, teleport } = mountControls({
      spell: makeSpell({
        companions: { max: 2, within_ft: 5, arrival_ft: 5 },
        teleport_companions: [ALLY, BARD],
      }),
    })

    teleport.addPassenger(ALLY)
    teleport.addPassenger(BARD)
    await nextTick()
    expect(wrapper.findAll('[data-testid="teleport-passenger"]').map(row => row.attributes('data-passenger')))
      .toEqual([ALLY, BARD])

    const next = makeSpell({
      companions: { max: 2, within_ft: 5, arrival_ft: 5 },
      teleport_companions: [BARD],
    })
    spell.value = next
    await wrapper.setProps({ spell: next })
    await nextTick()
    expect(teleport.usablePassengers.map(item => item.actorId)).toEqual([BARD])
    expect(wrapper.findAll('[data-testid="teleport-passenger"]').map(row => row.attributes('data-passenger')))
      .toEqual([BARD])

    const none = makeSpell({
      companions: { max: 2, within_ft: 5, arrival_ft: 5 },
      teleport_companions: [],
    })
    spell.value = none
    await wrapper.setProps({ spell: none })
    await nextTick()
    expect(wrapper.find('[data-testid="teleport-passenger"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-no-companion"]').exists()).toBe(true)
    wrapper.unmount()
  })
})

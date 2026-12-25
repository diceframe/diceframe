import { beforeEach, describe, expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'
import LegendaryActionWindow from '../LegendaryActionWindow.vue'
import SpellPlacementPanel from '../SpellPlacementPanel.vue'
import type { GridCombat } from '../useGridCombat'
import type { RulesetCombatAction } from '@/features/rulesets/contracts/playContract'
import { i18n } from '@/lib/i18n'

const WINDOW_ID = 'legendary-window:player:gm:0:1'
const TARGETS = [
  { actor_id: 'player:gm', name: 'Arden', kind: 'player', side: 'party', hp: 12, max_hp: 12 },
  { actor_id: 'player:dead', name: 'Fallen', kind: 'player', side: 'party', hp: 0, max_hp: 12, is_dead: true },
  { actor_id: 'player:rogue', name: 'Pip', kind: 'player', side: 'party', hp: 9, max_hp: 9 },
]

function stubGrid(overrides: Record<string, unknown> = {}): GridCombat {
  const grid: Record<string, unknown> = {
    isGrid: false,
    aimFrom: null,
    canPlace: false,
    placingOrigin: false,
    originPoint: null,
  }
  grid.beginPlacement = () => { grid.placingOrigin = true }
  grid.clearPlacement = () => { grid.placingOrigin = false; grid.originPoint = null }
  Object.assign(grid, overrides)
  return reactive(grid) as unknown as GridCombat
}

function attackRow(overrides: Record<string, unknown> = {}) {
  return {
    type: 'legendary_action',
    expected_version: 4,
    window_id: WINDOW_ID,
    actor_id: 'enemy:dragon-1',
    actor_name: 'Adult Black Dragon',
    option_id: 'pounce',
    label: 'Pounce',
    cost: 1,
    available: true,
    blocked_reason: '',
    uses_left: 3,
    effect_kind: 'attack',
    targets: TARGETS,
    attack_ids: ['rend-0'],
    ...overrides,
  }
}

function saveRow(overrides: Record<string, unknown> = {}) {
  return attackRow({
    option_id: 'thunder',
    label: 'Thunderclap',
    effect_kind: 'save_action',
    attack_ids: undefined,
    area: { shape: 'sphere', size_ft: 10 },
    max_targets: 4,
    ...overrides,
  })
}

function spellRow(overrides: Record<string, unknown> = {}) {
  return attackRow({
    option_id: 'cast',
    label: 'Spellcasting',
    effect_kind: 'spellcasting',
    attack_ids: undefined,
    spell: 'hold_monster',
    spell_ref: 'spell:hold_monster',
    spell_id: 'hold_monster',
    mode: 'saving_throw',
    target_side: 'enemy',
    target_count: 1,
    repeat_targets: false,
    ...overrides,
  })
}

function skipRow() {
  return {
    type: 'legendary_action.skip',
    expected_version: 4,
    window_id: WINDOW_ID,
    label: 'Skip legendary actions',
  }
}

function mountWindow(
  actions: Record<string, unknown>[],
  grid: GridCombat = stubGrid(),
  props: Record<string, unknown> = {},
) {
  return mount(LegendaryActionWindow, {
    props: {
      actions: actions as unknown as RulesetCombatAction[],
      grid,
      tokens: [],
      isGm: true,
      busy: false,
      ...props,
    },
  })
}

async function openOption(
  wrapper: ReturnType<typeof mountWindow>,
  optionId: string,
) {
  await wrapper
    .find(`[data-testid="legendary-option"][data-option-id="${optionId}"]`)
    .trigger('click')
  await flushPromises()
}

describe('LegendaryActionWindow', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('renders nothing when there is no window or the viewer is not the GM', () => {
    expect(mountWindow([]).find('[data-testid="legendary-action-window"]').exists()).toBe(false)
    const nonGm = mountWindow([attackRow(), skipRow()], stubGrid(), { isGm: false })
    expect(nonGm.find('[data-testid="legendary-action-window"]').exists()).toBe(false)
    expect(nonGm.find('[data-testid="legendary-skip"]').exists()).toBe(false)
  })

  it('groups options per creature and localizes every blocked reason', async () => {
    const actions = [
      attackRow(),
      attackRow({ option_id: 'tail', label: 'Tail Attack', available: false, blocked_reason: 'not_automated' }),
      attackRow({ option_id: 'bite', label: 'Bite', available: false, blocked_reason: 'option_spent' }),
      attackRow({ option_id: 'claw', label: 'Claw', available: false, blocked_reason: 'insufficient_uses' }),
      attackRow({ option_id: 'wing', label: 'Wing', available: false, blocked_reason: 'no_legal_target' }),
      attackRow({ option_id: 'odd', label: 'Odd', available: false, blocked_reason: 'custom_blocker' }),
      attackRow({
        actor_id: 'enemy:drake-2', actor_name: 'Young Red Dragon', option_id: 'cast',
        label: 'Spellcasting', uses_left: 2, available: false, blocked_reason: 'missing_save_dc',
      }),
      attackRow({
        actor_id: 'enemy:drake-2', actor_name: 'Young Red Dragon', option_id: 'bolt',
        label: 'Bolt', uses_left: 2, available: false, blocked_reason: 'missing_attack_bonus',
      }),
      skipRow(),
    ]
    const wrapper = mountWindow(actions)

    expect(wrapper.find('[data-testid="legendary-action-window"]').text()).toContain('传奇动作窗口')
    const groups = wrapper.findAll('[data-testid="legendary-group"]')
    expect(groups).toHaveLength(2)
    expect(groups[0]!.text()).toContain('Adult Black Dragon')
    expect(groups[0]!.text()).toContain('剩余 3 次')
    expect(groups[1]!.text()).toContain('Young Red Dragon')
    expect(groups[1]!.text()).toContain('剩余 2 次')
    expect(groups[0]!.text()).toContain('消耗 1 次')

    const reason = (optionId: string) => wrapper
      .find(`[data-testid="legendary-blocked"][data-option-id="${optionId}"]`)
      .text()
    expect(reason('tail')).toBe('尚未接入自动结算')
    expect(reason('bite')).toBe('本轮已使用，需等到该生物下回合开始')
    expect(reason('claw')).toBe('剩余次数不足')
    expect(reason('wing')).toBe('当前没有合法目标或落点')
    expect(reason('odd')).toBe('custom_blocker')
    expect(reason('cast')).toBe('未声明法术豁免 DC')
    expect(reason('bolt')).toBe('未声明法术攻击加值')
    expect(
      wrapper.find('[data-testid="legendary-option"][data-option-id="tail"]').attributes('disabled'),
    ).toBeDefined()
    expect(
      wrapper.find('[data-testid="legendary-option"][data-option-id="pounce"]').attributes('disabled'),
    ).toBeUndefined()

    await wrapper.find('[data-testid="legendary-skip"]').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toEqual({
      type: 'legendary_action.skip', window_id: WINDOW_ID,
    })
  })

  it('submits an attack with the chosen target and attack id, excluding dead targets', async () => {
    const wrapper = mountWindow([attackRow({ attack_ids: ['rend-0', 'bite-0'] })])
    await openOption(wrapper, 'pounce')

    const targetOptions = wrapper
      .findAll('[data-testid="legendary-target"] option')
      .map(option => option.attributes('value'))
    expect(targetOptions).toEqual(['player:gm', 'player:rogue'])

    await wrapper.find('[data-testid="legendary-attack"]').setValue('bite-0')
    await wrapper.find('[data-testid="legendary-target"]').setValue('player:rogue')
    await wrapper.find('[data-testid="legendary-submit"]').trigger('click')

    expect(wrapper.emitted('submit')?.[0]?.[0]).toEqual({
      type: 'legendary_action',
      window_id: WINDOW_ID,
      actor_id: 'enemy:dragon-1',
      option_id: 'pounce',
      attack_id: 'bite-0',
      target_id: 'player:rogue',
    })
  })

  it('requires a displacement distance in theater mode and sends the right key', async () => {
    const grid = stubGrid()
    const move = attackRow({
      displacement: { kind: 'move', fraction: 'half', provokes: true },
    })
    const teleport = attackRow({
      option_id: 'flicker', label: 'Flicker',
      displacement: { kind: 'teleport', up_to_ft: 60, provokes: false },
    })
    const wrapper = mountWindow([move, teleport], grid)
    await openOption(wrapper, 'pounce')

    const submit = () => wrapper.find('[data-testid="legendary-submit"]')
    expect(submit().attributes('disabled')).toBeDefined()
    await wrapper.find('[data-testid="legendary-distance"]').setValue('15')
    await flushPromises()
    expect(submit().attributes('disabled')).toBeUndefined()
    await submit().trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toMatchObject({ distance: 15 })

    await openOption(wrapper, 'flicker')
    expect(submit().attributes('disabled')).toBeDefined()
    await wrapper.find('[data-testid="legendary-distance"]').setValue('-30')
    await flushPromises()
    await submit().trigger('click')
    expect(wrapper.emitted('submit')?.[1]?.[0]).toMatchObject({ teleport_distance: -30 })

    // "up to half its Speed" includes staying put (0 feet).
    await openOption(wrapper, 'pounce')
    expect(submit().attributes('disabled')).toBeDefined()
    await wrapper.find('[data-testid="legendary-distance"]').setValue('0')
    await flushPromises()
    expect(submit().attributes('disabled')).toBeUndefined()
    await submit().trigger('click')
    expect(wrapper.emitted('submit')?.[2]?.[0]).toMatchObject({ distance: 0 })
  })

  it('arms grid cell placement for an attacking displacement and submits target_cell', async () => {
    const grid = stubGrid({ isGrid: true })
    const wrapper = mountWindow([
      attackRow({ displacement: { kind: 'move', fraction: 'half', provokes: true } }),
    ], grid)
    await openOption(wrapper, 'pounce')

    const placed = wrapper.emitted('placeable-change')
    expect(placed?.at(-1)?.[0]).toEqual({ shape: 'cell', cell_only: true })
    await wrapper.find('[data-testid="legendary-pick-cell"]').trigger('click')
    expect((grid as unknown as { placingOrigin: boolean }).placingOrigin).toBe(true)
    Object.assign(grid, { originPoint: { x: 2.5, y: 3.5 } })
    await flushPromises()
    expect(wrapper.find('[data-testid="legendary-cell"]').text()).toContain('(2, 3)')
    await wrapper.find('[data-testid="legendary-submit"]').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toEqual({
      type: 'legendary_action',
      window_id: WINDOW_ID,
      actor_id: 'enemy:dragon-1',
      option_id: 'pounce',
      attack_id: 'rend-0',
      target_id: 'player:gm',
      target_cell: { x: 2, y: 3 },
    })
  })

  it('supports a self-scoped spellcasting displacement in theater and grid modes', async () => {
    const cloaked = spellRow({
      option_id: 'cloaked-flight',
      label: 'Cloaked Flight',
      spell: 'invisibility',
      spell_ref: 'spell:invisibility',
      spell_id: 'invisibility',
      mode: 'buff',
      target_side: 'self',
      target_scope: 'self',
      target_count: 1,
      displacement: { kind: 'move', fraction: 'half', provokes: true },
    })
    const theater = stubGrid()
    const wrapper = mountWindow([cloaked], theater)
    await openOption(wrapper, 'cloaked-flight')

    const submit = () => wrapper.find('[data-testid="legendary-submit"]')
    expect(submit().attributes('disabled')).toBeDefined()
    await wrapper.find('[data-testid="legendary-distance"]').setValue('40')
    await flushPromises()
    expect(submit().attributes('disabled')).toBeUndefined()
    await submit().trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toEqual({
      type: 'legendary_action',
      window_id: WINDOW_ID,
      actor_id: 'enemy:dragon-1',
      option_id: 'cloaked-flight',
      distance: 40,
    })

    const grid = stubGrid({ isGrid: true })
    const gridWrapper = mountWindow([cloaked], grid)
    await openOption(gridWrapper, 'cloaked-flight')
    expect(gridWrapper.emitted('placeable-change')?.at(-1)?.[0]).toEqual({
      shape: 'cell', cell_only: true,
    })
    await gridWrapper.find('[data-testid="legendary-pick-cell"]').trigger('click')
    Object.assign(grid, { originPoint: { x: 4.5, y: 2.5 } })
    await flushPromises()
    await gridWrapper.find('[data-testid="legendary-submit"]').trigger('click')
    expect(gridWrapper.emitted('submit')?.[0]?.[0]).toEqual({
      type: 'legendary_action',
      window_id: WINDOW_ID,
      actor_id: 'enemy:dragon-1',
      option_id: 'cloaked-flight',
      target_cell: { x: 4, y: 2 },
    })
  })

  it('submits save_action targets and respects the area target limit', async () => {
    const wrapper = mountWindow([saveRow()])
    await openOption(wrapper, 'thunder')

    const panel = wrapper.findComponent(SpellPlacementPanel)
    expect(panel.exists()).toBe(true)
    expect(panel.props('targetLimit')).toBe(4)
    await wrapper.find('[data-testid="spell-target-0"]').setValue('player:rogue')
    await wrapper.find('[data-testid="legendary-submit"]').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toEqual({
      type: 'legendary_action',
      window_id: WINDOW_ID,
      actor_id: 'enemy:dragon-1',
      option_id: 'thunder',
      target_ids: ['player:rogue'],
    })

    panel.vm.$emit('update:targets', ['player:gm', 'player:rogue'])
    panel.vm.$emit('update:targetCount', 2)
    await flushPromises()
    await wrapper.find('[data-testid="legendary-submit"]').trigger('click')
    expect(wrapper.emitted('submit')?.[1]?.[0]).toMatchObject({
      target_ids: ['player:gm', 'player:rogue'],
    })
  })

  it('submits spellcasting targets and area geometry without spellcasting action fields', async () => {
    const grid = stubGrid({ isGrid: true })
    const wrapper = mountWindow([
      spellRow(),
      spellRow({
        option_id: 'blast', spell: 'fireball', spell_ref: 'spell:fireball',
        spell_id: 'fireball', mode: 'area', shape: 'sphere', origin_mode: 'center',
        area_aim: 'point', size_ft: 20,
      }),
    ], grid)
    await openOption(wrapper, 'cast')
    await wrapper.find('[data-testid="legendary-submit"]').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toEqual({
      type: 'legendary_action',
      window_id: WINDOW_ID,
      actor_id: 'enemy:dragon-1',
      option_id: 'cast',
      target_ids: ['player:gm'],
    })

    await openOption(wrapper, 'blast')
    expect(wrapper.emitted('placeable-change')?.at(-1)?.[0]).toMatchObject({
      shape: 'sphere', size_ft: 20, area_aim: 'point',
    })
    Object.assign(grid, { originPoint: { x: 2.5, y: 2.5 } })
    await flushPromises()
    await wrapper.find('[data-testid="legendary-submit"]').trigger('click')
    expect(wrapper.emitted('submit')?.[1]?.[0]).toEqual({
      type: 'legendary_action',
      window_id: WINDOW_ID,
      actor_id: 'enemy:dragon-1',
      option_id: 'blast',
      area_origin: { x: 2.5, y: 2.5 },
    })
  })


  it('replaces the placements across option switches and clears it for a non-placeable option', async () => {
    const grid = stubGrid({ isGrid: true })
    const wrapper = mountWindow([
      spellRow({
        option_id: 'blast', spell: 'fireball', spell_ref: 'spell:fireball',
        spell_id: 'fireball', mode: 'area', shape: 'sphere', origin_mode: 'center',
        area_aim: 'point', size_ft: 20,
      }),
      attackRow({ displacement: { kind: 'move', fraction: 'half', provokes: true } }),
      saveRow(),
    ], grid)
    await openOption(wrapper, 'pounce')
    expect(wrapper.emitted('placeable-change')?.at(-1)?.[0]).toEqual({ shape: 'cell', cell_only: true })
    await openOption(wrapper, 'blast')
    expect(wrapper.emitted('placeable-change')?.at(-1)?.[0]).toMatchObject({ shape: 'sphere' })
    await openOption(wrapper, 'thunder')
    expect(wrapper.emitted('placeable-change')?.at(-1)?.[0]).toBeNull()
  })

  it('clears placement and announces null when the window closes', async () => {
    const grid = stubGrid({ isGrid: true })
    const wrapper = mountWindow([
      spellRow({
        mode: 'area', shape: 'sphere', origin_mode: 'center', area_aim: 'point', size_ft: 20,
      }),
    ], grid)
    await openOption(wrapper, 'cast')
    expect(wrapper.emitted('placeable-change')?.at(-1)?.[0]).toMatchObject({ shape: 'sphere' })
    await wrapper.setProps({ actions: [] as unknown as RulesetCombatAction[] })
    await flushPromises()
    expect(wrapper.emitted('placeable-change')?.at(-1)?.[0]).toBeNull()
    expect(wrapper.find('[data-testid="legendary-action-window"]').exists()).toBe(false)
  })
})

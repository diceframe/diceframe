import { flushPromises, mount } from '@vue/test-utils'
import { ref } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { i18n } from '../src/i18n'

const mocks = vi.hoisted(() => ({
  fetch: vi.fn(), submit: vi.fn(), decide: vi.fn(), plan: vi.fn(), api: vi.fn(),
  preview: vi.fn(), locale: 'en',
}))

vi.mock('../src/api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../src/api/client')>()),
  api: mocks.api,
}))
vi.mock('../src/features/rulesets/dnd2024/api', () => ({
  fetchRulesetAvailableActions: mocks.fetch,
  submitRulesetIntent: mocks.submit,
  previewRulesetCast: mocks.preview,
  resolveRulesetDecision: mocks.decide,
  planRulesetTemporaryEncounter: mocks.plan,
}))
vi.mock('../src/composables/useLocale', () => ({
  useLocale: () => ({
    locale: ref(mocks.locale),
    t: (key: string, params?: Record<string, unknown>) => i18n.global.t(key as never, params as never),
  }),
}))

import Dnd2024CombatPanel from '../src/features/rulesets/dnd2024/combat/Dnd2024CombatPanel.vue'

function gridResponse(
  withBoard = true, spells: Array<Record<string, unknown>> = [], diagonal: string | null = null,
) {
  const board = {
    id: 'scene:chapel', width: 10, height: 10, cell_size: 5, distance_metric: 'dnd2024',
    walls: [{ x0: 4.5, y0: 0, x1: 4.5, y1: 4 }],
  }
  return {
    ok: true,
    game_key: 'web|combat|bot',
    rule_id: 'dnd2024_srd',
    ruleset_runtime: {
      id: 'core:dnd2024', version: 1, requested_minimum_version: 1,
      capabilities: { experience_profile: 'dnd2024', authoritative_intents: true, deterministic_combat: true, versioned_state: true },
    },
    gameplay: {
      state_schema_version: 1,
      state_version: 1,
      encounter_presets: [],
      encounter_access: { mode: 'sandbox', status: 'active', can_start: false, unprepared: false, catalog: 'bundle' },
      combat: {
        status: 'active', round: 1, turn_index: 0,
        current_actor_id: 'player:gm',
        initiative: ['player:gm', 'enemy:goblin-1'],
        position_mode: 'grid',
        ...(withBoard ? { board } : {}),
        spatial_position: {
          'player:gm': { x: 0, y: 0, footprint: { w: 1, h: 1 } },
          'enemy:goblin-1': { x: 6, y: 6, footprint: { w: 1, h: 1 } },
        },
        economy: { action: 1, bonus_action: 1, movement: 30, reaction: 1 },
        reactions: {}, pending_decisions: [],
        mode: 'sandbox', adventure_binding: null,
        actors: [
          {
            actor_id: 'player:gm', kind: 'player', name: 'Guardian', hp: 12, max_hp: 12, position: 0,
            armor_class: 16, conditions: {},
            spatial_position: { x: 0, y: 0, footprint: { w: 1, h: 1 } }, position_authority: 'combat',
          },
          {
            actor_id: 'enemy:goblin-1', kind: 'enemy', name: 'Goblin', hp: 7, max_hp: 7, position: 0,
            armor_class: 12, conditions: {},
            spatial_position: { x: 6, y: 6, footprint: { w: 1, h: 1 } }, position_authority: 'combat',
          },
        ],
      },
    },
    available_actions: [{
      type: 'move', label: 'Move', actor_id: 'player:gm', expected_version: 1, movement_remaining: 30,
      // The table rule travels with the budget, so the board never guesses it.
      ...(diagonal ? { diagonal_mode: diagonal, diagonal_steps: 0 } : {}),
    }, {
      type: 'end_turn', label: 'End Turn', actor_id: 'player:gm', expected_version: 1,
    }, ...(spells.length ? [{
      type: 'cast_spell', label: 'Cast', actor_id: 'player:gm', expected_version: 1, spells,
      targets: [{ actor_id: 'enemy:goblin-1', name: 'Goblin', kind: 'enemy', side: 'enemy', position: 0, hp: 7, max_hp: 7 }],
    }] : [])],
  }
}

const FIREBALL = {
  spell_ref: 'spell:fireball', name: 'Fireball', level: 3, casting_time: 'Action', range: 150,
  mode: 'area', available_slot_levels: [3], target_side: 'enemy', target_count: 1,
  shape: 'sphere', origin_mode: 'center', size_ft: 20, chosen_subject: false,
  area_anchor: 'target',
}

// 会转的区域（S0-GEO5）：服务端用 `area_aim: 'angle'` 说明这一次点棋盘给的是
// 朝向而不是落点，源点仍在施法者身上（`area_anchor: 'self'`）。
const CONE = {
  spell_ref: 'spell:burning_hands', name: 'Burning Hands', level: 1, casting_time: 'Action',
  range: 15, mode: 'area', available_slot_levels: [1], target_side: 'enemy', target_count: 1,
  shape: 'cone', origin_mode: 'center', size_ft: 15, chosen_subject: false,
  area_anchor: 'self', area_aim: 'angle',
}

const CUBE_FACE = {
  spell_ref: 'spell:thunderwave', name: 'Thunderwave', level: 1, casting_time: 'Action',
  range: 15, mode: 'area', available_slot_levels: [1], target_side: 'enemy', target_count: 1,
  shape: 'cube', origin_mode: 'face', size_ft: 15, chosen_subject: false,
  area_anchor: 'self', area_aim: 'angle',
}

// 同一个形状、同一环阶，唯一的区别是结算规则里的 `subject: chosen`。
const SLEEP = {
  spell_ref: 'spell:sleep', name: 'Sleep', level: 1, casting_time: 'Action', range: 60,
  mode: 'area', available_slot_levels: [1], target_side: 'enemy', target_count: 1,
  shape: 'sphere', origin_mode: 'center', size_ft: 5, chosen_subject: true,
  area_anchor: 'target',
}

async function mountPanel(data: unknown) {
  mocks.fetch.mockResolvedValue(data)
  const wrapper = mount(Dnd2024CombatPanel, {
    props: { gameKey: 'web|combat|bot', actorId: 'gm', isGm: true },
  })
  await flushPromises()
  return wrapper
}

describe('D&D 2024 grid combat panel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.api.mockRejectedValue(new Error('no portraits'))
    mocks.submit.mockResolvedValue(gridResponse())
    mocks.preview.mockResolvedValue({
      ok: true, preview: true, version: 1, result: { affected: ['enemy:goblin-1'] },
    })
  })

  it('renders the grid board instead of the theater track when the server declares grid', async () => {
    const wrapper = await mountPanel(gridResponse())
    expect(wrapper.find('[data-testid="grid-board"]').exists()).toBe(true)
    expect(wrapper.find('.stage-scroll').exists()).toBe(false)
    expect(wrapper.findAll('.grid-token')).toHaveLength(2)
    wrapper.unmount()
  })

  it('falls back to the roster when grid is declared without a board (no fake map)', async () => {
    const wrapper = await mountPanel(gridResponse(false))
    expect(wrapper.find('[data-testid="grid-board"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="battlefield-roster"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('stages a target_cell move intent (never a distance) from a reachable cell', async () => {
    const wrapper = await mountPanel(gridResponse())
    await wrapper.get('[data-cell="2,0"]').trigger('click')
    await flushPromises()

    // The move dock shows the chosen cell, not a theater distance input.
    expect(wrapper.find('.mode-panel[data-mode="move"] input[type="number"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="grid-move-cell"]').text()).toContain('2, 0')

    await wrapper.get('.dock-confirm').trigger('click')
    await flushPromises()
    expect(wrapper.get('.confirm-card code').text()).toContain('2, 0')

    await wrapper.get('.confirm-card .combat-primary').trigger('click')
    await flushPromises()

    expect(mocks.submit).toHaveBeenCalledTimes(1)
    const payload = mocks.submit.mock.calls[0]![1] as Record<string, unknown>
    expect(payload.type).toBe('move')
    expect(payload.actor_id).toBe('player:gm')
    expect(payload.target_cell).toEqual({ x: 2, y: 0 })
    expect(payload.distance).toBeUndefined()
    wrapper.unmount()
  })

  it('draws reachable cells by what the move costs, not by the ruler', async () => {
    // Same board, same budget: the default reaches (5,5) for 25 ft, while a
    // 10-ft diagonal makes the same five steps cost 50. The two projected
    // fields are the only difference, so this one case fails both when the
    // server stops sending them and when the board goes back to a radius.
    const flat = await mountPanel(gridResponse())
    expect(flat.find('[data-cell="2,2"]').exists()).toBe(true)
    expect(flat.find('[data-cell="5,5"]').exists()).toBe(true)

    const steep = await mountPanel(gridResponse(true, [], 'steep'))
    expect(steep.find('[data-cell="2,2"]').exists()).toBe(true)
    expect(steep.find('[data-cell="5,5"]').exists()).toBe(false)

    flat.unmount()
    steep.unmount()
  })

  it('does not stage a move when no cell has been chosen', async () => {
    const wrapper = await mountPanel(gridResponse())
    await wrapper.get('#dock-tab-move').trigger('click')
    const confirm = wrapper.get('.dock-confirm')
    expect(confirm.attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })
  // ---- S0-GEO4 step 2: the player picks where the area lands --------------

  it('stages the point the player picked instead of aiming at a creature', async () => {
    const wrapper = await mountPanel(gridResponse(true, [FIREBALL]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')

    // 一整块板都能落点：点空地（没有 token 的格子）也要能选中。
    await wrapper.get('[data-place-cell="4,4"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="combat-spell-origin"]').text()).toContain('4.5')

    await wrapper.get('.dock-confirm').trigger('click')
    await flushPromises()
    await wrapper.get('.confirm-card .combat-primary').trigger('click')
    await flushPromises()

    const payload = mocks.submit.mock.calls[0]![1] as Record<string, unknown>
    expect(payload.type).toBe('cast_spell')
    expect(payload.area_origin).toEqual({ x: 4.5, y: 4.5 })
    // 火球罩住谁由几何决定，点中的生物不该被当成锚点发出去。
    expect(payload.target_id).toBeUndefined()
    expect(payload.target_ids).toBeUndefined()
    expect(payload.direction_deg).toBeUndefined()
    wrapper.unmount()
  })

  it('takes the grid intersection when the player holds Shift', async () => {
    const wrapper = await mountPanel(gridResponse(true, [FIREBALL]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')
    await wrapper.get('[data-place-cell="4,4"]').trigger('click', { shiftKey: true })
    await flushPromises()

    expect(wrapper.get('[data-testid="combat-spell-origin"]').text()).toContain('4, 4')
    await wrapper.get('.dock-confirm').trigger('click')
    await flushPromises()
    await wrapper.get('.confirm-card .combat-primary').trigger('click')
    await flushPromises()

    const payload = mocks.submit.mock.calls[0]![1] as Record<string, unknown>
    expect(payload.area_origin).toEqual({ x: 4, y: 4 })
    wrapper.unmount()
  })

  it('drops the origin when the player switches spell', async () => {
    const wrapper = await mountPanel(gridResponse(true, [FIREBALL, SLEEP]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')
    await wrapper.get('[data-place-cell="4,4"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="combat-spell-origin"]').exists()).toBe(true)

    // 换法术就是换一个形状，上一个法术的落点不能跟着走：它可能落在新法术的
    // 射程外，也可能让玩家以为球已经放在那里了。
    const cards = wrapper.findAll('.quick-card')
    expect(cards).toHaveLength(2)
    await cards[1]!.trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="combat-spell-origin"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('still names the creatures for an area that only affects the chosen', async () => {
    const wrapper = await mountPanel(gridResponse(true, [SLEEP]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')
    await wrapper.get('[data-place-cell="5,5"]').trigger('click')
    await flushPromises()

    await wrapper.get('.dock-confirm').trigger('click')
    await flushPromises()
    await wrapper.get('.confirm-card .combat-primary').trigger('click')
    await flushPromises()

    const payload = mocks.submit.mock.calls[0]![1] as Record<string, unknown>
    expect(payload.area_origin).toEqual({ x: 5.5, y: 5.5 })
    // 睡眠术是 "of your choice"：圈定了谁不重要，重要的是你点了谁。
    expect(payload.target_id).toBe('enemy:goblin-1')
    wrapper.unmount()
  })

  it('names the creature a point-less cast centers on, and previews that cast', async () => {
    const wrapper = await mountPanel(gridResponse(true, [FIREBALL]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await settlePreview()

    // G4-4：没有落点也能施放，球落在第一个被选者身上。卡片不说，玩家会以为
    // 自己放在空地，实际球贴着那只怪。
    expect(wrapper.get('[data-testid="combat-spell-anchor"]').text()).toContain('Goblin')
    // 这条回落同样"是一次施放"，所以也预览——步 3 的门槛是"有落点才问"。
    const intent = mocks.preview.mock.calls.at(-1)![1] as Record<string, unknown>
    expect(intent.preview).toBe(true)
    expect(intent.area_origin).toBeUndefined()
    expect(intent.target_id).toBe('enemy:goblin-1')
    expect(wrapper.get('[data-testid="combat-spell-preview"]').text()).toContain('Goblin')

    // 选了落点，球心就由落点决定：回落那句话必须消失，否则两种说法同时在场。
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')
    await wrapper.get('[data-place-cell="4,4"]').trigger('click')
    await settlePreview()
    expect(wrapper.find('[data-testid="combat-spell-anchor"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('offers no point picker on the one-dimensional track', async () => {
    const data = gridResponse(true, [FIREBALL]) as any
    data.gameplay.combat.position_mode = 'theater'
    const wrapper = await mountPanel(data)
    await wrapper.get('[data-tile="spell"]').trigger('click')

    // G4-6：二维的点在一维里是假精度；服务端也会拒绝，UI 不该给出一个必然
    // 被拒的入口。卡片上留一句说明。
    expect(wrapper.find('[data-testid="combat-spell-place"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="combat-spell-place-theater"]').text()).toContain('no origin')
    wrapper.unmount()
  })

  // ---- S0-GEO4 step 3: who the cast would touch, before committing -------

  /** 预览有 250ms 防抖：等它越过窗口，再把响应刷回来。 */
  async function settlePreview(): Promise<void> {
    await flushPromises()
    await new Promise(resolve => setTimeout(resolve, 300))
    await flushPromises()
  }

  it('rings the creatures the dry-run says the area would hit', async () => {
    const wrapper = await mountPanel(gridResponse(true, [FIREBALL]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')
    await wrapper.get('[data-place-cell="4,4"]').trigger('click')
    await settlePreview()

    // 预览走的是提交同一个载荷，只是多一个 `preview`：否则"预览的这次施放"
    // 和"能提交的那次"就不是同一个意图。
    expect(mocks.preview).toHaveBeenCalled()
    const intent = mocks.preview.mock.calls.at(-1)![1] as Record<string, unknown>
    expect(intent.type).toBe('cast_spell')
    expect(intent.area_origin).toEqual({ x: 4.5, y: 4.5 })
    expect(intent.preview).toBe(true)

    expect(wrapper.find('[data-token="enemy:goblin-1"] .grid-token-preview-ring').exists()).toBe(true)
    expect(wrapper.get('[data-testid="combat-spell-preview"]').text()).toContain('Would hit')
    expect(wrapper.get('[data-testid="combat-spell-preview"]').text()).toContain('Goblin')
    wrapper.unmount()
  })

  it('does not ring anyone when the dry-run names nobody', async () => {
    mocks.preview.mockResolvedValue({ ok: true, preview: true, version: 1, result: { affected: [] } })
    const wrapper = await mountPanel(gridResponse(true, [FIREBALL]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')
    await wrapper.get('[data-place-cell="2,2"]').trigger('click')
    await settlePreview()

    expect(wrapper.find('.grid-token-preview-ring').exists()).toBe(false)
    expect(wrapper.get('[data-testid="combat-spell-preview-none"]').text()).toContain('Nothing is inside')
    wrapper.unmount()
  })

  it('drops a preview computed against a state version the fight has left behind', async () => {
    mocks.preview.mockResolvedValue({
      ok: true, preview: true, version: 99, result: { affected: ['enemy:goblin-1'] },
    })
    const wrapper = await mountPanel(gridResponse(true, [FIREBALL]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')
    await wrapper.get('[data-place-cell="4,4"]').trigger('click')
    await settlePreview()

    // 名单是对旧局面算的：画上去就等于告诉玩家"这一球现在还会罩住它"。
    expect(wrapper.find('.grid-token-preview-ring').exists()).toBe(false)
    expect(wrapper.find('[data-testid="combat-spell-preview"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('says why the point would be refused instead of showing an empty area', async () => {
    mocks.preview.mockRejectedValue(
      new Error('area_origin is 200 ft away; the spell reaches 150 ft'),
    )
    const wrapper = await mountPanel(gridResponse(true, [FIREBALL]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')
    await wrapper.get('[data-place-cell="9,9"]').trigger('click')
    await settlePreview()

    expect(wrapper.get('[data-testid="combat-spell-preview-error"]').text()).toContain('200 ft away')
    expect(wrapper.find('.grid-token-preview-ring').exists()).toBe(false)
    wrapper.unmount()
  })

  it('asks a new question when the player switches spell', async () => {
    const wrapper = await mountPanel(gridResponse(true, [FIREBALL, SLEEP]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')
    await wrapper.get('[data-place-cell="4,4"]').trigger('click')
    await settlePreview()
    expect(wrapper.find('[data-testid="combat-spell-origin"]').exists()).toBe(true)

    const cards = wrapper.findAll('.quick-card')
    await cards[1]!.trigger('click')
    await settlePreview()

    // 换法术清掉落点：上一个法术的落点不能跟着走。
    expect(wrapper.find('[data-testid="combat-spell-origin"]').exists()).toBe(false)
    // 步 4 之后"没有落点"不等于"没有问题"：回落让新法术同样可预览，所以这里
    // 要断言换了一条问题，而不是没有答案。
    const intent = mocks.preview.mock.calls.at(-1)![1] as Record<string, unknown>
    expect(intent.spell_ref).toBe('spell:sleep')
    expect(intent.area_origin).toBeUndefined()
    wrapper.unmount()
  })

  // ---- S0-GEO5: cones and lines are aimed, not placed ---------------------

  it('aims a cone by clicking a cell and sends the angle, not an origin', async () => {
    const wrapper = await mountPanel(gridResponse(true, [CONE]))
    await wrapper.get('[data-tile="spell"]').trigger('click')

    // 会转的法术那一行说的是"选朝向"，不是"选落点"。
    const place = wrapper.get('[data-testid="combat-spell-place"]')
    expect(place.text()).toContain('direction')

    await place.trigger('click')
    // 施法者在 (0,0)，点 (3,0) 的格心：朝向是 0°（+x），模板画成三角形。
    await wrapper.get('[data-place-cell="3,0"]').trigger('click')
    await settlePreview()
    expect(wrapper.findAll('.grid-placement-area polygon')).toHaveLength(1)
    expect(wrapper.get('[data-testid="combat-spell-origin"]').text()).toContain('Aim')

    await wrapper.get('.dock-confirm').trigger('click')
    await flushPromises()
    await wrapper.get('.confirm-card .combat-primary').trigger('click')
    await flushPromises()

    const payload = mocks.submit.mock.calls[0]![1] as Record<string, unknown>
    expect(payload.type).toBe('cast_spell')
    expect(payload.direction_deg).toBe(0)
    // 锥的顶点在施法者身上：没有落点，也没有被点名的目标。
    expect(payload.area_origin).toBeUndefined()
    expect(payload.target_id).toBeUndefined()
    expect(payload.target_ids).toBeUndefined()

    // 预览问的是同一个问题：角度一样，且同样没有落点。
    const preview = mocks.preview.mock.calls.at(-1)![1] as Record<string, unknown>
    expect(preview.direction_deg).toBe(0)
    expect(preview.area_origin).toBeUndefined()
    wrapper.unmount()
  })

  it('lets a face cube be aimed at empty floor instead of at a creature', async () => {
    // 贴面立方以前只能"点一个生物当准星"（`facingDegrees`）。棋盘上点一格也应当
    // 成立——那才允许朝空地放，而空地正是锥/线最常用的方向。
    const wrapper = await mountPanel(gridResponse(true, [CUBE_FACE]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')
    await wrapper.get('[data-place-cell="0,3"]').trigger('click')
    await settlePreview()

    await wrapper.get('.dock-confirm').trigger('click')
    await flushPromises()
    await wrapper.get('.confirm-card .combat-primary').trigger('click')
    await flushPromises()

    const payload = mocks.submit.mock.calls[0]![1] as Record<string, unknown>
    // 施法者在 (0,0)，点 (0,3) 的格心：+y 方向 90°。
    expect(payload.direction_deg).toBe(90)
    expect(payload.area_origin).toBeUndefined()
    expect(payload.target_ids).toBeUndefined()
    wrapper.unmount()
  })

  // ---- S0-GEO14: the server's range scope lights the cells and gates clicks --

  it('gates point placement by the declared range scope', async () => {
    const ranged = {
      ...FIREBALL,
      range_scope: { kind: 'cells', cells: ['0,0', '1,0', '4,4'], reach_ft: 60, long_reach_ft: 0 },
    }
    const wrapper = await mountPanel(gridResponse(true, [ranged]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')

    // 范围画在板上，格子来自服务端，不由前端按尺寸/形状重算。
    expect(
      wrapper.findAll('[data-range-cell]').map(cell => cell.attributes('data-range-cell')).sort(),
    ).toEqual(['0,0', '1,0', '4,4'])

    // 射程外：灰掉，点了也不落点。
    const far = wrapper.get('[data-place-cell="9,9"]')
    expect(far.classes()).toContain('grid-placement-cell-disabled')
    await far.trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="combat-spell-origin"]').exists()).toBe(false)

    // 射程内照常落点。
    await wrapper.get('[data-place-cell="4,4"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="combat-spell-origin"]').text()).toContain('4.5')
    wrapper.unmount()
  })

  it('never gates a turned area by its range scope', async () => {
    const ranged = {
      ...CONE,
      range_scope: { kind: 'cells', cells: ['2,0'], reach_ft: 15, long_reach_ft: 0 },
    }
    const wrapper = await mountPanel(gridResponse(true, [ranged]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')

    // 转向形状点的是朝向，不是落点：整块板都是方向选择器，不能被射程格锁死。
    expect(wrapper.findAll('[data-range-cell]')).toHaveLength(1)
    expect(wrapper.get('[data-place-cell="9,9"]').classes()).not.toContain('grid-placement-cell-disabled')
    expect(wrapper.findAll('.grid-placement-cell-disabled')).toHaveLength(0)

    await wrapper.get('[data-place-cell="3,0"]').trigger('click')
    await settlePreview()
    expect(wrapper.findAll('.grid-placement-area polygon')).toHaveLength(1)
    expect(wrapper.get('[data-testid="combat-spell-origin"]').text()).toContain('Aim')
    wrapper.unmount()
  })

  // ---- S0-F42: casting from the creature linked by Gaze of Two Minds -------

  function borrowedOriginResponse(
    spells: Array<Record<string, unknown>>,
    origins: Array<Record<string, unknown>> = [{
      actor_id: 'player:ally', name: 'Ally', range_ft: 60, available: true, blocked_reason: '',
    }],
  ) {
    const data = gridResponse(true, spells) as any
    const row = data.available_actions.find((entry: any) => entry.type === 'cast_spell')
    row.origins = origins
    data.gameplay.combat.actors.push({
      actor_id: 'player:ally', kind: 'player', name: 'Ally', hp: 12, max_hp: 12, position: 0,
      armor_class: 15, conditions: {},
      spatial_position: { x: 8, y: 8, footprint: { w: 1, h: 1 } }, position_authority: 'combat',
    })
    data.gameplay.combat.spatial_position['player:ally'] = { x: 8, y: 8, footprint: { w: 1, h: 1 } }
    return data
  }

  it('lights the borrowed origin scope and sends origin_actor_id with the cast', async () => {
    const own = { kind: 'cells', cells: ['0,0'], reach_ft: 150, long_reach_ft: 0 }
    const borrowed = { kind: 'cells', cells: ['8,8', '9,9'], reach_ft: 150, long_reach_ft: 0 }
    const data = borrowedOriginResponse([{
      ...FIREBALL, range_scope: own,
      origin_range_scopes: { 'player:ally': borrowed },
    }])
    const wrapper = await mountPanel(data)
    await wrapper.get('[data-tile="spell"]').trigger('click')

    const origin = wrapper.get('[data-testid="combat-cast-origin-select"]')
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')
    expect(
      wrapper.findAll('[data-range-cell]').map(cell => cell.attributes('data-range-cell')),
    ).toEqual(['0,0'])

    // 选链接生物：旧落点作废（换源点就是换范围），重新进入落点后亮的是服务端按
    // 它位置算的那份 scope。
    await origin.setValue('player:ally')
    await flushPromises()
    expect(wrapper.find('[data-testid="combat-spell-place-hint"]').exists()).toBe(false)
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')
    expect(
      wrapper.findAll('[data-range-cell]').map(cell => cell.attributes('data-range-cell')).sort(),
    ).toEqual(['8,8', '9,9'])

    await wrapper.get('[data-place-cell="9,9"]').trigger('click')
    await settlePreview()
    await wrapper.get('.dock-confirm').trigger('click')
    await flushPromises()
    await wrapper.get('.confirm-card .combat-primary').trigger('click')
    await flushPromises()

    const payload = mocks.submit.mock.calls[0]![1] as Record<string, unknown>
    expect(payload.type).toBe('cast_spell')
    expect(payload.origin_actor_id).toBe('player:ally')
    expect(payload.area_origin).toEqual({ x: 9.5, y: 9.5 })
    // 预览走的是同一个载荷，也带着同一个源点。
    expect((mocks.preview.mock.calls.at(-1)![1] as Record<string, unknown>).origin_actor_id)
      .toBe('player:ally')
    wrapper.unmount()
  })

  it('aims a turned area from the borrowed origin token, not the caster', async () => {
    const wrapper = await mountPanel(borrowedOriginResponse([CONE]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-testid="combat-cast-origin-select"]').setValue('player:ally')
    await flushPromises()
    await wrapper.get('[data-testid="combat-spell-place"]').trigger('click')
    // 盟友在 (8,8)，点 (8,3) 的格心：从盟友量是 -y 方向 -90°。
    await wrapper.get('[data-place-cell="8,3"]').trigger('click')
    await settlePreview()
    expect(wrapper.findAll('.grid-placement-area polygon')).toHaveLength(1)

    await wrapper.get('.dock-confirm').trigger('click')
    await flushPromises()
    await wrapper.get('.confirm-card .combat-primary').trigger('click')
    await flushPromises()
    const payload = mocks.submit.mock.calls[0]![1] as Record<string, unknown>
    expect(payload.direction_deg).toBe(-90)
    expect(payload.origin_actor_id).toBe('player:ally')
    wrapper.unmount()
  })

  it('keeps a blocked origin visible but unpickable and resets on spell change', async () => {
    const blocked = [{
      actor_id: 'player:ally', name: 'Ally', range_ft: 60, available: false,
      blocked_reason: 'the linked creature is more than 60 feet away',
    }]
    const wrapper = await mountPanel(borrowedOriginResponse([FIREBALL, SLEEP], blocked))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    expect(wrapper.get('[data-testid="combat-cast-origin-blocked"]').text())
      .toContain('more than 60 feet away')
    expect(wrapper.findAll('[data-testid="combat-cast-origin-select"] option')[1]!.attributes('disabled'))
      .toBeDefined()

    // 可用时选中，换法术回到自己：上一个法术的源点不能跟着走。
    wrapper.unmount()
    const usable = await mountPanel(borrowedOriginResponse([FIREBALL, SLEEP]))
    await usable.get('[data-tile="spell"]').trigger('click')
    await usable.get('[data-testid="combat-cast-origin-select"]').setValue('player:ally')
    await flushPromises()
    await usable.findAll('.quick-card')[1]!.trigger('click')
    await flushPromises()
    expect((usable.get('[data-testid="combat-cast-origin-select"]').element as HTMLSelectElement).value)
      .toBe('')
    usable.unmount()
  })

  // ---- S0-MV S3-FE: teleport destinations, companions and the board picker ---

  const ALLY = 'player:ally'
  const DIMENSION_DOOR = {
    spell_ref: 'spell:dimension_door', name: 'Dimension Door', level: 4, casting_time: 'Action',
    mode: 'teleport', range: 500, range_base: 500, available_slot_levels: [4],
    target_scope: 'self', target_side: 'ally', target_count: 1,
    companions: { max: 1, within_ft: 5, arrival_ft: 5 },
    failed_arrival: { damage: '4d6', damage_type: 'force' },
    teleport_companions: [ALLY],
  }
  const MISTY_STEP = {
    spell_ref: 'spell:misty_step', name: 'Misty Step', level: 2, casting_time: 'Bonus Action',
    mode: 'teleport', range: 30, range_base: 30, available_slot_levels: [2],
    target_scope: 'self', target_side: 'ally', target_count: 1,
  }

  function boardCells(except: string[] = [], radius = 9): string[] {
    const out: string[] = []
    for (let y = 0; y <= radius; y += 1) {
      for (let x = 0; x <= radius; x += 1) {
        const key = `${x},${y}`
        if (!except.includes(key)) out.push(key)
      }
    }
    return out
  }

  function gridTeleportResponse(
    spells: Array<Record<string, unknown>>, positionMode = 'grid',
  ) {
    const data = gridResponse(true) as any
    data.gameplay.combat.position_mode = positionMode
    data.gameplay.combat.actors.push({
      actor_id: ALLY, kind: 'player', name: 'Ally', hp: 12, max_hp: 12, position: 0,
      armor_class: 15, conditions: {},
      spatial_position: { x: 1, y: 0, footprint: { w: 1, h: 1 } }, position_authority: 'combat',
    })
    data.gameplay.combat.spatial_position[ALLY] = { x: 1, y: 0, footprint: { w: 1, h: 1 } }
    data.gameplay.combat.initiative.splice(1, 0, ALLY)
    data.available_actions.push({
      type: 'cast_spell', label: 'Cast', actor_id: 'player:gm', expected_version: 1, spells,
      targets: [
        { actor_id: 'player:gm', name: 'Guardian', kind: 'player', side: 'party', position: 0, hp: 12, max_hp: 12 },
        { actor_id: ALLY, name: 'Ally', kind: 'player', side: 'party', position: 0, hp: 12, max_hp: 12 },
        { actor_id: 'enemy:goblin-1', name: 'Goblin', kind: 'enemy', side: 'enemy', position: 0, hp: 7, max_hp: 7 },
      ],
    })
    return data
  }

  it('casts a grid teleport from board clicks, with companions and a chosen destination', async () => {
    const spell = {
      ...DIMENSION_DOOR,
      range_scope: { kind: 'cells', cells: boardCells(['0,0']), reach_ft: 500, long_reach_ft: 0 },
    }
    const wrapper = await mountPanel(gridTeleportResponse([spell]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await flushPromises()

    // 卡面打开就是传送控件；未选落点时不能提交。
    expect(wrapper.find('[data-testid="combat-teleport-controls"]').exists()).toBe(true)
    expect(wrapper.get('.dock-confirm').attributes('disabled')).toBeDefined()

    // 直接点棋盘格即设目的地（不需要先点按钮）。
    await wrapper.get('[data-teleport-pick-cell="6,5"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="teleport-destination"]').text()).toBe('6, 5')
    expect(wrapper.find('[data-teleport-cell="caster"]').exists()).toBe(true)
    expect(wrapper.get('.dock-confirm').attributes('disabled')).toBeUndefined()

    // 同行者下拉只列服务端投影的候选（ally 在 5 尺内，goblin 不在）。
    const select = wrapper.get('[data-testid="teleport-companion-select"]')
    expect(select.findAll('option').map(option => option.attributes('value'))).toEqual(['', ALLY])
    expect(select.findAll('option').map(option => option.text())).toContain('Ally')
    expect(select.findAll('option').map(option => option.text())).not.toContain('Goblin')
    await select.setValue(ALLY)
    await wrapper.get('[data-testid="teleport-add-companion"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="teleport-passenger"]').attributes('data-passenger')).toBe(ALLY)
    // 同行者已选但没有落点格 → 仍不能提交。
    expect(wrapper.find('[data-testid="teleport-passenger-pending"]').exists()).toBe(true)
    expect(wrapper.get('.dock-confirm').attributes('disabled')).toBeDefined()

    await wrapper.get('[data-testid="teleport-pick-passenger-cell"]').trigger('click')
    expect(wrapper.get('[data-testid="teleport-arm-hint"]').text()).toContain('Ally')
    await wrapper.get('[data-teleport-pick-cell="7,5"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="teleport-passenger-cell"]').text()).toBe('7, 5')
    expect(wrapper.find('[data-testid="teleport-arm-hint"]').exists()).toBe(false)
    expect(wrapper.find('[data-teleport-cell="player:ally"]').exists()).toBe(true)
    expect(wrapper.get('.dock-confirm').attributes('disabled')).toBeUndefined()

    await settlePreview()
    const preview = mocks.preview.mock.calls.at(-1)![1] as Record<string, unknown>
    expect(preview).toMatchObject({
      type: 'cast_spell', spell_ref: 'spell:dimension_door',
      target_cell: { x: 6, y: 5 },
      teleport_passengers: [{ actor_id: ALLY, target_cell: { x: 7, y: 5 } }],
    })
    expect(Object.hasOwn(preview, 'teleport_distance')).toBe(false)

    await wrapper.get('.dock-confirm').trigger('click')
    await flushPromises()
    await wrapper.get('.confirm-card .combat-primary').trigger('click')
    await flushPromises()
    const sent = mocks.submit.mock.calls[0]![1] as Record<string, unknown>
    expect(sent).toMatchObject({
      type: 'cast_spell', target_cell: { x: 6, y: 5 },
      teleport_passengers: [{ actor_id: ALLY, target_cell: { x: 7, y: 5 } }],
    })
    expect(Object.hasOwn(sent, 'teleport_distance')).toBe(false)
    wrapper.unmount()
  })

  it('gates grid teleport clicks by the range scope and localizes a refused preview', async () => {
    mocks.locale = 'zh-CN'
    i18n.global.locale.value = 'zh-CN'
    const spell = {
      ...MISTY_STEP,
      range_scope: { kind: 'cells', cells: boardCells(['0,0'], 6), reach_ft: 30, long_reach_ft: 0 },
    }
    const wrapper = await mountPanel(gridTeleportResponse([spell]))
    await wrapper.get('#dock-tab-bonus').trigger('click')
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await flushPromises()
    // 没有 companions 声明：不出现同行者区，也没有失败落点警示。
    expect(wrapper.find('[data-testid="teleport-companions"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-failed-arrival"]').exists()).toBe(false)

    // 30 尺外（x=7）的格：点击被消费，但不落点、也不触发移动落点。
    await wrapper.get('[data-teleport-pick-cell="7,1"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="teleport-destination"]').exists()).toBe(false)
    expect(wrapper.get('.dock-confirm').attributes('disabled')).toBeDefined()

    // 30 尺的边界格（6,1）可以作为目的地；服务端以 ok:false 拒绝时显示中文。
    mocks.preview.mockResolvedValue({
      ok: false, preview: true, version: 1, error: 'another creature occupies that cell',
    })
    await wrapper.get('[data-teleport-pick-cell="6,1"]').trigger('click')
    await settlePreview()
    expect(wrapper.get('[data-testid="teleport-destination"]').text()).toBe('6, 1')
    // 已选合法落点后再点射程外格：点击被消费，原落点不能被改掉。
    await wrapper.get('[data-teleport-pick-cell="7,1"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="teleport-destination"]').text()).toBe('6, 1')
    const error = wrapper.get('[data-testid="teleport-preview-error"]')
    expect(error.text()).toContain('占据')
    expect(error.text()).not.toContain('another creature')
    expect(wrapper.find('[data-testid="teleport-failed-arrival"]').exists()).toBe(false)
    wrapper.unmount()
    mocks.locale = 'en'
    i18n.global.locale.value = 'en'
  })

  it('gates grid teleport landing cells by the borrowed origin scope', async () => {
    const own = { kind: 'cells', cells: ['1,0'], reach_ft: 500, long_reach_ft: 0 }
    const borrowed = { kind: 'cells', cells: ['8,8', '9,9'], reach_ft: 500, long_reach_ft: 0 }
    const data = gridTeleportResponse([{
      ...DIMENSION_DOOR, range_scope: own,
      origin_range_scopes: { [ALLY]: borrowed },
    }])
    const castAction = data.available_actions.find(
      (entry: any) => entry.type === 'cast_spell' && entry.spells?.length,
    )
    castAction.origins = [{
      actor_id: ALLY, name: 'Ally', range_ft: 60, available: true, blocked_reason: '',
    }]
    const wrapper = await mountPanel(data)
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await flushPromises()

    // 自己施法：只认施法者的 scope，点借来源点范围内的格不落点。
    await wrapper.get('[data-teleport-pick-cell="8,8"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="teleport-destination"]').exists()).toBe(false)
    await wrapper.get('[data-teleport-pick-cell="1,0"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="teleport-destination"]').text()).toBe('1, 0')

    // 换源点：旧落点作废；之后按借来的 scope 选格。
    await wrapper.get('[data-testid="combat-cast-origin-select"]').setValue(ALLY)
    await flushPromises()
    expect(wrapper.find('[data-testid="teleport-destination"]').exists()).toBe(false)
    await wrapper.get('[data-teleport-pick-cell="8,8"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="teleport-destination"]').text()).toBe('8, 8')

    await settlePreview()
    const preview = mocks.preview.mock.calls.at(-1)![1] as Record<string, unknown>
    expect(preview).toMatchObject({
      type: 'cast_spell', target_cell: { x: 8, y: 8 }, origin_actor_id: ALLY,
    })
    wrapper.unmount()
  })

  it('warns on grid that a blocked landing hurts every traveller (4d6 force)', async () => {
    mocks.locale = 'zh-CN'
    i18n.global.locale.value = 'zh-CN'
    const spell = {
      ...DIMENSION_DOOR,
      range_scope: { kind: 'cells', cells: boardCells(['0,0']), reach_ft: 500, long_reach_ft: 0 },
    }
    const wrapper = await mountPanel(gridTeleportResponse([spell]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await flushPromises()
    const warning = wrapper.get('[data-testid="teleport-failed-arrival"]')
    expect(warning.text()).toContain('4d6')
    expect(warning.text()).toContain('力场')
    wrapper.unmount()
    mocks.locale = 'en'
    i18n.global.locale.value = 'en'
  })

  it('keeps a valid teleport selection across a refresh and converges when the row drops it', async () => {
    const spell = {
      ...DIMENSION_DOOR,
      range_scope: { kind: 'cells', cells: boardCells(['0,0']), reach_ft: 500, long_reach_ft: 0 },
    }
    const wrapper = await mountPanel(gridTeleportResponse([spell]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-teleport-pick-cell="6,5"]').trigger('click')
    await wrapper.get('[data-testid="teleport-companion-select"]').setValue(ALLY)
    await wrapper.get('[data-testid="teleport-add-companion"]').trigger('click')
    await wrapper.get('[data-testid="teleport-pick-passenger-cell"]').trigger('click')
    await wrapper.get('[data-teleport-pick-cell="7,5"]').trigger('click')
    await flushPromises()
    await settlePreview()
    expect(wrapper.get('[data-testid="teleport-destination"]').text()).toBe('6, 5')
    expect(wrapper.get('.dock-confirm').attributes('disabled')).toBeUndefined()

    // 同一 selectedSpellRef 刷新、仍然合法：不清空玩家已经选好的目的地与同伴。
    mocks.fetch.mockResolvedValue(gridTeleportResponse([{ ...spell }]))
    await wrapper.setProps({ refreshKey: 1 })
    await flushPromises()
    expect(wrapper.get('[data-testid="teleport-destination"]').text()).toBe('6, 5')
    expect(wrapper.get('[data-testid="teleport-passenger"]').attributes('data-passenger')).toBe(ALLY)
    expect(wrapper.get('.dock-confirm').attributes('disabled')).toBeUndefined()

    // 刷新把目的地格挤出射程：读侧立即失效，确认禁用，预览不拿旧落点再问。
    const previewCalls = mocks.preview.mock.calls.length
    const shifted = {
      ...spell,
      range_scope: {
        kind: 'cells', cells: boardCells(['0,0', '6,5']), reach_ft: 500, long_reach_ft: 0,
      },
    }
    mocks.fetch.mockResolvedValue(gridTeleportResponse([shifted]))
    await wrapper.setProps({ refreshKey: 2 })
    await flushPromises()
    expect(wrapper.find('[data-testid="teleport-destination"]').exists()).toBe(false)
    expect(wrapper.find('[data-teleport-cell="caster"]').exists()).toBe(false)
    expect(wrapper.get('.dock-confirm').attributes('disabled')).toBeDefined()
    // 同行者仍在候选与射程内：保留。
    expect(wrapper.get('[data-testid="teleport-passenger"]').attributes('data-passenger')).toBe(ALLY)
    await settlePreview()
    expect(mocks.preview.mock.calls.length).toBe(previewCalls)

    // 刷新把 ally 移出候选：同行者行与标记立即消失。
    const dropped = { ...shifted, teleport_companions: [] }
    mocks.fetch.mockResolvedValue(gridTeleportResponse([dropped]))
    await wrapper.setProps({ refreshKey: 3 })
    await flushPromises()
    expect(wrapper.find('[data-testid="teleport-passenger"]').exists()).toBe(false)
    expect(wrapper.find('[data-teleport-cell="player:ally"]').exists()).toBe(false)
    expect(wrapper.get('.dock-confirm').attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('clears a half-finished teleport when the cast row vanishes or the card closes', async () => {
    const spell = {
      ...DIMENSION_DOOR,
      range_scope: { kind: 'cells', cells: boardCells(['0,0']), reach_ft: 500, long_reach_ft: 0 },
    }
    const wrapper = await mountPanel(gridTeleportResponse([spell]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-teleport-pick-cell="6,5"]').trigger('click')
    await wrapper.get('[data-testid="teleport-companion-select"]').setValue(ALLY)
    await wrapper.get('[data-testid="teleport-add-companion"]').trigger('click')
    await wrapper.get('[data-testid="teleport-pick-passenger-cell"]').trigger('click')
    await wrapper.get('[data-teleport-pick-cell="7,5"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="teleport-destination"]').text()).toBe('6, 5')
    expect(wrapper.find('[data-testid="teleport-passenger"]').exists()).toBe(true)

    // 动作已花/传回空列表：施法行消失，半成品选择必须清空。
    mocks.fetch.mockResolvedValue(gridResponse(true))
    await wrapper.setProps({ refreshKey: 1 })
    await flushPromises()
    expect(wrapper.find('[data-testid="combat-teleport-controls"]').exists()).toBe(false)
    expect(wrapper.find('.dock-confirm').exists()).toBe(false)

    // 法术行回来：卡片是全新初始状态，没有上次的目的地/同行者残留。
    mocks.fetch.mockResolvedValue(gridTeleportResponse([spell]))
    await wrapper.setProps({ refreshKey: 2 })
    await flushPromises()
    expect(wrapper.find('[data-testid="teleport-destination"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-passenger"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-arm-hint"]').exists()).toBe(false)
    expect(wrapper.get('.dock-confirm').attributes('disabled')).toBeDefined()

    // 再选一次后离开卡面（切标签）也清空。
    await wrapper.get('[data-teleport-pick-cell="6,5"]').trigger('click')
    expect(wrapper.find('[data-testid="teleport-destination"]').exists()).toBe(true)
    await wrapper.get('#dock-tab-move').trigger('click')
    await wrapper.get('#dock-tab-action').trigger('click')
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="teleport-destination"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('drops a stale preview answer and ignores arming when deciding whether to ask again', async () => {
    const spell = {
      ...DIMENSION_DOOR,
      range_scope: { kind: 'cells', cells: boardCells(['0,0']), reach_ft: 500, long_reach_ft: 0 },
    }
    const wrapper = await mountPanel(gridTeleportResponse([spell]))
    await wrapper.get('[data-tile="spell"]').trigger('click')

    const pending: Array<{ intent: Record<string, unknown>; resolve: (value: Record<string, unknown>) => void }> = []
    mocks.preview.mockImplementation((_key: string, intent: Record<string, unknown>) => (
      new Promise(resolve => pending.push({ intent, resolve }))
    ))

    await wrapper.get('[data-teleport-pick-cell="6,5"]').trigger('click')
    await settlePreview()
    expect(pending).toHaveLength(1)
    expect(pending[0]!.intent.target_cell).toEqual({ x: 6, y: 5 })

    await wrapper.get('[data-teleport-pick-cell="2,2"]').trigger('click')
    await settlePreview()
    expect(pending).toHaveLength(2)
    expect(pending[1]!.intent.target_cell).toEqual({ x: 2, y: 2 })

    // 旧落点（6,5）的答案后到：不闪错误、不覆盖新问题。
    pending[0]!.resolve({ ok: false, preview: true, version: 1, error: 'another creature occupies that cell' })
    await flushPromises()
    expect(wrapper.find('[data-testid="teleport-preview-error"]').exists()).toBe(false)
    pending[1]!.resolve({ ok: true, preview: true, version: 1, result: { affected: ['enemy:goblin-1'] } })
    await flushPromises()
    expect(wrapper.find('[data-testid="teleport-preview-error"]').exists()).toBe(false)
    expect(wrapper.find('[data-token="enemy:goblin-1"] .grid-token-preview-ring').exists()).toBe(true)

    // 接下来用默认立即应答的预览，数调用次数。
    mocks.preview.mockReset().mockResolvedValue({
      ok: true, preview: true, version: 1, result: { affected: [] },
    })
    await wrapper.get('[data-testid="teleport-companion-select"]').setValue(ALLY)
    await wrapper.get('[data-testid="teleport-add-companion"]').trigger('click')
    await wrapper.get('[data-testid="teleport-pick-passenger-cell"]').trigger('click')
    await wrapper.get('[data-teleport-pick-cell="7,5"]').trigger('click')
    await settlePreview()
    const count = mocks.preview.mock.calls.length

    // 切换 arming（为同伴选落点 / 取消）不改变 payload，也不额外触发预览。
    await wrapper.get('[data-testid="teleport-pick-passenger-cell"]').trigger('click')
    await wrapper.get('[data-testid="teleport-arm-cancel"]').trigger('click')
    await settlePreview()
    expect(mocks.preview.mock.calls.length).toBe(count)

    // 改同伴落点（替换条目）会触发新的预览问题。
    await wrapper.get('[data-testid="teleport-pick-passenger-cell"]').trigger('click')
    await wrapper.get('[data-teleport-pick-cell="8,5"]').trigger('click')
    await settlePreview()
    expect(mocks.preview.mock.calls.length).toBe(count + 1)
    expect((mocks.preview.mock.calls.at(-1)![1] as Record<string, unknown>).teleport_passengers)
      .toEqual([{ actor_id: ALLY, target_cell: { x: 8, y: 5 } }])
    wrapper.unmount()
  })

  it('submits the current payload while a preview is pending and only sends one intent', async () => {
    const spell = {
      ...DIMENSION_DOOR,
      range_scope: { kind: 'cells', cells: boardCells(['0,0']), reach_ft: 500, long_reach_ft: 0 },
    }
    const wrapper = await mountPanel(gridTeleportResponse([spell]))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    // 预览永远不回：提交不能被预览阻塞。
    mocks.preview.mockImplementation(() => new Promise(() => {}))
    await wrapper.get('[data-teleport-pick-cell="6,5"]').trigger('click')
    await settlePreview()

    const pending: Array<(value: unknown) => void> = []
    mocks.submit.mockImplementation(() => new Promise(resolve => pending.push(resolve)))
    await wrapper.get('.dock-confirm').trigger('click')
    await flushPromises()
    await wrapper.get('.confirm-card .combat-primary').trigger('click')
    await wrapper.get('.confirm-card .combat-primary').trigger('click')
    await flushPromises()
    expect(mocks.submit).toHaveBeenCalledTimes(1)
    expect(mocks.submit.mock.calls[0]![1]).toMatchObject({
      type: 'cast_spell', target_cell: { x: 6, y: 5 },
    })
    pending[0]!(gridTeleportResponse([spell]))
    await flushPromises()
    wrapper.unmount()
  })

  it('clears the teleport selections when the battlefield flips from theater to grid', async () => {
    const spell = {
      ...DIMENSION_DOOR,
      range_scope: { kind: 'cells', cells: boardCells(['0,0']), reach_ft: 500, long_reach_ft: 0 },
    }
    const wrapper = await mountPanel(gridTeleportResponse([spell], 'theater'))
    await wrapper.get('[data-tile="spell"]').trigger('click')
    await wrapper.get('[data-testid="teleport-distance-input"]').setValue('-30')
    await wrapper.get('[data-testid="teleport-companion-select"]').setValue(ALLY)
    await wrapper.get('[data-testid="teleport-add-companion"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="teleport-passenger"]').exists()).toBe(true)

    // 服务端推进成 grid：theater 的距离与同伴选择不能带进棋盘卡。
    mocks.fetch.mockResolvedValue(gridTeleportResponse([spell], 'grid'))
    await wrapper.setProps({ refreshKey: 1 })
    await flushPromises()
    expect(wrapper.find('[data-testid="teleport-distance-input"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-destination"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-passenger"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="teleport-arm-hint"]').exists()).toBe(false)
    expect(wrapper.get('.dock-confirm').attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })
})

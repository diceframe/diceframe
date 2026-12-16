import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../src/i18n'
import type { RulesetGameplayScene } from '../src/api/types'

/**
 * 开放场景卡片（S10 片 ①）。
 *
 * 断言只落在三件事上：卡片显示的是服务端投影原样（玩家视图没有元数值）；
 * 「进入战斗」提交的是同一份 staged 阵容与被硬门同源的预算结果；
 * 「发起检定」只是预填既有 `manual_rolls` 创建接口，不自算 DC/结算。
 */
const mocks = vi.hoisted(() => ({
  submitRulesetIntent: vi.fn(),
  createManualRollRequest: vi.fn(),
  resumeTravel: vi.fn(),
  revokeScene: vi.fn(),
  replaceScene: vi.fn(),
}))

vi.mock('@/api/rulesets', () => ({ submitRulesetIntent: mocks.submitRulesetIntent }))
vi.mock('@/api/travel', () => ({
  resumeTravel: mocks.resumeTravel,
  revokeScene: mocks.revokeScene,
  replaceScene: mocks.replaceScene,
}))
vi.mock('@/features/play/manual-rolls/api', () => ({ createManualRollRequest: mocks.createManualRollRequest }))
vi.mock('@/features/play/manual-rolls/useManualRolls', () => ({ createOperationId: () => 'op-1' }))
vi.mock('@/api/client', () => ({
  errorMessage: (cause: unknown) => (cause instanceof Error ? cause.message : String(cause)),
}))

import SceneCard from '../src/features/play/surface/SceneCard.vue'

const LOCATIONS = [
  { id: 'pier', name: '码头' },
  { id: 'beacon', name: '灯塔' },
  { id: 'mill', name: '磨坊' },
]
const PLAYERS = [
  { user_id: 'u1', character_name: '布林' },
  { user_id: 'u2', character_name: '卡拉' },
]

function gmScene(overrides: Partial<RulesetGameplayScene> = {}): RulesetGameplayScene {
  return {
    occurrence_id: 'random:0:0:wolf_carcass',
    source: 'random:wolf_carcass',
    id: 'wolf_carcass',
    premise: 'A carcass has dragged them out of the treeline.',
    status: 'open',
    present: [{ creature_id: 'wolf', count: 2, name: 'Wolf' }],
    at_ref: 'beacon',
    at: 150,
    remaining_minutes: 150,
    destination: 'mill',
    edge: { from: 'beacon', to: 'mill', walked_miles: 0.5, walked_minutes: 30 },
    title: '2 × Wolf',
    roster: [{ name: 'Wolf', cr: '1/4', count: 2 }],
    enemies: [{ id: 'wolf-1' }, { id: 'wolf-2' }],
    difficulty: {
      source: 'wilderness',
      declared_difficulty: '',
      difficulty: 'low',
      xp: 100,
      thresholds: { low: 100, moderate: 200, high: 300 },
      blocked: false,
      reasons: [],
      unpriced: [],
      roster: [{ name: 'Wolf', cr: '1/4', count: 2 }],
    },
    ...overrides,
  }
}

function playerScene(): RulesetGameplayScene {
  return {
    occurrence_id: 'random:0:0:wolf_carcass',
    source: 'random:wolf_carcass',
    id: 'wolf_carcass',
    premise: 'A carcass has dragged them out of the treeline.',
    status: 'open',
    present: [{ creature_id: 'wolf', count: 2, name: 'Wolf' }],
    at_ref: 'beacon',
    at: 150,
    remaining_minutes: 150,
    destination: 'mill',
  }
}

function mountCard(props: Record<string, unknown> = {}) {
  return mount(SceneCard, {
    props: {
      gameKey: 'g1',
      scene: gmScene(),
      isGm: true,
      locations: LOCATIONS,
      players: PLAYERS,
      runId: 'run-1',
      stateVersion: 4,
      ...props,
    },
    global: { plugins: [i18n] },
  })
}

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  mocks.submitRulesetIntent.mockReset()
  mocks.createManualRollRequest.mockReset()
  mocks.resumeTravel.mockReset()
  mocks.revokeScene.mockReset()
  mocks.replaceScene.mockReset()
  mocks.submitRulesetIntent.mockResolvedValue({ ok: true })
  mocks.createManualRollRequest.mockResolvedValue({ ok: true, request: {} })
  mocks.resumeTravel.mockResolvedValue({ ok: true })
  mocks.revokeScene.mockResolvedValue({ ok: true })
  mocks.replaceScene.mockResolvedValue({ ok: true })
})

describe('SceneCard', () => {
  it('GM 视图展示开场、在场者、停点与相对难度', () => {
    const wrapper = mountCard()

    expect(wrapper.text()).toContain('A carcass has dragged them out of the treeline.')
    expect(wrapper.get('[data-testid="scene-card-present"]').text()).toContain('2 × Wolf')
    expect(wrapper.text()).toContain('灯塔')
    expect(wrapper.text()).toContain('还有 150 分钟脚程')
    expect(wrapper.text()).toContain('已走进此段 0.5 英里')
    expect(wrapper.get('[data-testid="scene-card-difficulty"]').text()).toContain('相对难度')
    expect(wrapper.get('[data-testid="scene-card-difficulty"]').text()).toContain('低')
    expect(wrapper.text()).toContain('100 XP')
    expect(wrapper.find('[data-testid="scene-card-start-combat"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="scene-card-request-check"]').exists()).toBe(true)
  })

  it('玩家视图没有难度、XP 与 GM 按钮', () => {
    const wrapper = mountCard({ scene: playerScene(), isGm: false })

    expect(wrapper.text()).toContain('A carcass has dragged them out of the treeline.')
    expect(wrapper.text()).toContain('2 × Wolf')
    expect(wrapper.text()).not.toContain('相对难度')
    expect(wrapper.text()).not.toContain('XP')
    expect(wrapper.find('[data-testid="scene-card-difficulty"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="scene-card-start-combat"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="scene-card-request-check"]').exists()).toBe(false)
  })

  it('不在场者时不给开战按钮，但非战斗场景仍可发起检定', () => {
    const wrapper = mountCard({
      scene: gmScene({ present: [], title: undefined, roster: undefined, enemies: undefined, difficulty: null }),
    })

    expect(wrapper.find('[data-testid="scene-card-start-combat"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="scene-card-difficulty"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="scene-card-request-check"]').exists()).toBe(true)
  })

  it('超预算时开战按钮禁用并显示原因', () => {
    const wrapper = mountCard({
      scene: gmScene({
        difficulty: {
          source: 'wilderness',
          declared_difficulty: '',
          difficulty: 'beyond',
          xp: 4400,
          thresholds: { low: 100, moderate: 200, high: 300 },
          blocked: true,
          reasons: ['roster costs 4400 xp, over the 300 xp budget'],
          unpriced: [],
          roster: [{ name: 'Brown Bear', cr: '1', count: 40 }],
        },
      }),
    })

    const button = wrapper.get('[data-testid="scene-card-start-combat"]')
    expect(button.attributes('disabled')).toBeDefined()
    expect(wrapper.get('[data-testid="scene-card-blocked"]').text()).toContain('over the 300 xp budget')
  })

  it('无法定价时说明白，不读成便宜', () => {
    const wrapper = mountCard({
      scene: gmScene({
        present: [{ creature_id: 'not-a-monster', count: 1, name: 'not-a-monster' }],
        title: undefined,
        roster: undefined,
        enemies: undefined,
        difficulty: {
          source: 'wilderness',
          declared_difficulty: '',
          difficulty: '',
          xp: 0,
          thresholds: {},
          blocked: false,
          reasons: [],
          unpriced: ['not-a-monster'],
          roster: [{ name: 'not-a-monster', cr: '', count: 1 }],
        },
      }),
    })

    expect(wrapper.get('[data-testid="scene-card-difficulty"]').text()).toContain('无法定价')
    expect(wrapper.get('[data-testid="scene-card-unpriced"]').text()).toContain('not-a-monster')
    expect(wrapper.find('[data-testid="scene-card-blocked"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="scene-card-start-combat"]').exists()).toBe(false)
  })

  it('已有待确认请求时不另开第二条确认路径', () => {
    const wrapper = mountCard({ encounterPending: true })

    expect(wrapper.find('[data-testid="scene-card-start-combat"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="scene-card-pending"]').exists()).toBe(true)
  })

  it('进入战斗提交同一份服务端阵容与场景身份', async () => {
    const wrapper = mountCard()

    await wrapper.get('[data-testid="scene-card-start-combat"]').trigger('click')
    await flushPromises()

    expect(mocks.submitRulesetIntent).toHaveBeenCalledTimes(1)
    const [gameKey, intent] = mocks.submitRulesetIntent.mock.calls[0] as [string, Record<string, unknown>]
    expect(gameKey).toBe('g1')
    expect(intent).toMatchObject({
      type: 'combat.start',
      expected_version: 4,
      mode: 'sandbox',
      enemies: [{ id: 'wolf-1' }, { id: 'wolf-2' }],
      encounter_instance_id: 'wilderness:random:0:0:wolf_carcass',
    })
    expect(wrapper.emitted('started')).toBeTruthy()
  })

  it('GM 显式续走调用专用旅行续走端点并通知刷新', async () => {
    const wrapper = mountCard()

    await wrapper.get('[data-testid="scene-card-resume"]').trigger('click')
    await flushPromises()

    expect(mocks.resumeTravel).toHaveBeenCalledTimes(1)
    expect(mocks.resumeTravel).toHaveBeenCalledWith('g1', {})
    expect(wrapper.emitted('resumed')).toBeTruthy()
  })

  it('玩家视图没有继续旅行按钮；续走被拒时显示原因', async () => {
    const player = mountCard({ scene: playerScene(), isGm: false })
    expect(player.find('[data-testid="scene-card-resume"]').exists()).toBe(false)

    mocks.resumeTravel.mockResolvedValue({ ok: false, error: 'halt_stale' })
    const gm = mountCard()
    await gm.get('[data-testid="scene-card-resume"]').trigger('click')
    await flushPromises()

    expect(gm.text()).toContain('halt_stale')
    expect(gm.emitted('resumed')).toBeFalsy()
  })

  it('GM 撤销只送原 occurrence 与原因，成功后通知刷新', async () => {
    const wrapper = mountCard()

    await wrapper.get('[data-testid="scene-card-reason"]').setValue('table clears it')
    await wrapper.get('[data-testid="scene-card-revoke"]').trigger('click')
    await flushPromises()

    expect(mocks.revokeScene).toHaveBeenCalledTimes(1)
    expect(mocks.revokeScene).toHaveBeenCalledWith('g1', {
      occurrence_id: 'random:0:0:wolf_carcass',
      reason: 'table clears it',
    })
    expect(mocks.replaceScene).not.toHaveBeenCalled()
    expect(wrapper.emitted('revoked')).toBeTruthy()
    expect(wrapper.emitted('replaced')).toBeFalsy()
  })

  it('GM 替换不带原因时省略 reason，成功后通知刷新', async () => {
    const wrapper = mountCard()

    await wrapper.get('[data-testid="scene-card-replace"]').trigger('click')
    await flushPromises()

    expect(mocks.replaceScene).toHaveBeenCalledTimes(1)
    expect(mocks.replaceScene).toHaveBeenCalledWith('g1', {
      occurrence_id: 'random:0:0:wolf_carcass',
    })
    expect(mocks.revokeScene).not.toHaveBeenCalled()
    expect(wrapper.emitted('replaced')).toBeTruthy()
    expect(wrapper.emitted('revoked')).toBeFalsy()
  })

  it('玩家视图与非随机场景没有撤销与替换按钮', () => {
    const player = mountCard({ scene: playerScene(), isGm: false })
    expect(player.find('[data-testid="scene-card-revoke"]').exists()).toBe(false)
    expect(player.find('[data-testid="scene-card-replace"]').exists()).toBe(false)
    expect(player.find('[data-testid="scene-card-reason"]').exists()).toBe(false)

    const authored = mountCard({
      scene: gmScene({ occurrence_id: 'adventure:gate', source: 'adventure:gate' }),
    })
    expect(authored.find('[data-testid="scene-card-revoke"]').exists()).toBe(false)
    expect(authored.find('[data-testid="scene-card-replace"]').exists()).toBe(false)
    expect(authored.find('[data-testid="scene-card-resume"]').exists()).toBe(true)
  })

  it('撤销或替换被拒时显示原因且不触发刷新', async () => {
    mocks.replaceScene.mockResolvedValue({ ok: false, error: 'table has no replacement row' })

    const wrapper = mountCard()
    await wrapper.get('[data-testid="scene-card-replace"]').trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('table has no replacement row')
    expect(wrapper.emitted('replaced')).toBeFalsy()
  })

  it('发起检定只预填既有 manual_rolls 创建接口', async () => {
    const wrapper = mountCard()

    await wrapper.get('[data-testid="scene-card-request-check"]').trigger('click')
    await wrapper.get('[data-testid="scene-card-check-kind"]').setValue('skill:survival')
    await wrapper.get('[data-testid="scene-card-check-dc"]').setValue('14')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(mocks.createManualRollRequest).toHaveBeenCalledTimes(1)
    const [gameKey, body] = mocks.createManualRollRequest.mock.calls[0] as [string, Record<string, unknown>]
    expect(gameKey).toBe('g1')
    expect(body).toMatchObject({
      operation_id: 'op-1',
      run_id: 'run-1',
      formula: 'd20',
      label: '2 × Wolf',
      purpose: 'check',
      target: 14,
      visibility: 'party',
      target_uids: ['u1', 'u2'],
      check: { ability: '', skill: 'survival', dc: 14 },
    })
    expect(wrapper.text()).toContain('检定请求已发出')
    expect(wrapper.emitted('requested')).toBeTruthy()
  })

  it('高危玩家视图显示世界内预警，普通场景不带预警', () => {
    const warned = mountCard({
      scene: {
        ...playerScene(),
        present: [{ creature_id: 'wolf', count: 6, name: 'Wolf' }],
        warning: { cues: [{ name: 'Wolf', count: 6 }] },
      },
      isGm: false,
    })
    expect(warned.get('[data-testid="scene-card-warning"]').attributes('role')).toBe('note')
    expect(warned.get('[data-testid="scene-card-warning"]').text()).toContain('6 × Wolf')
    expect(warned.text()).not.toContain('XP')
    expect(warned.find('[data-testid="scene-card-difficulty"]').exists()).toBe(false)

    const ordinary = mountCard({ scene: playerScene(), isGm: false })
    expect(ordinary.find('[data-testid="scene-card-warning"]').exists()).toBe(false)
  })
})
